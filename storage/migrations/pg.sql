CREATE SCHEMA IF NOT EXISTS bridge;
CREATE SEQUENCE IF NOT EXISTS bridge.rev;
ALTER TABLE sales_operations.sale
 ADD COLUMN IF NOT EXISTS sale_id bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
 ADD COLUMN IF NOT EXISTS is_return boolean NOT NULL DEFAULT false,
 ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 ADD COLUMN IF NOT EXISTS revision bigint NOT NULL DEFAULT nextval('bridge.rev');
ALTER TABLE sales_operations.stock
 ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 ADD COLUMN IF NOT EXISTS revision bigint NOT NULL DEFAULT nextval('bridge.rev');
CREATE OR REPLACE VIEW bridge.store AS
 SELECT "код" store_id, coalesce("название",'')::text store_name FROM public."МАГАЗИН";
CREATE OR REPLACE VIEW bridge.product AS
 SELECT "код" product_id, coalesce("наименование",'')::text product_name FROM public."ТОВАР";
CREATE OR REPLACE VIEW bridge.sale AS
 SELECT sale_id,(sold_at AT TIME ZONE 'UTC')::date sale_date,store_id,product_id,
 quantity,updated_at,store_name,product_name,(quantity*unit_price)::numeric(24,4) amount,
 is_return::int is_return,revision AS _version,0 AS _is_deleted
 FROM sales_operations.sale JOIN bridge.store USING(store_id) JOIN bridge.product USING(product_id);
CREATE OR REPLACE VIEW bridge.stock AS
 SELECT store_id,product_id,on_hand quantity,updated_at,store_name,product_name,
 revision AS _version,0 AS _is_deleted FROM sales_operations.stock
 JOIN bridge.store USING(store_id) JOIN bridge.product USING(product_id);
CREATE TABLE IF NOT EXISTS bridge.sync_runs(
 id bigserial PRIMARY KEY,engine text DEFAULT 'clickhouse',table_name text,
 started_at timestamptz DEFAULT clock_timestamp(),finished_at timestamptz,
 rows bigint,status text,detail text);
CREATE TABLE IF NOT EXISTS bridge.state(
 name text PRIMARY KEY,mark bigint,checked timestamptz,generation uuid);

CREATE TABLE IF NOT EXISTS bridge.deleted_sale AS SELECT * FROM bridge.sale WITH NO DATA;
CREATE TABLE IF NOT EXISTS bridge.deleted_stock AS SELECT * FROM bridge.stock WITH NO DATA;
CREATE OR REPLACE VIEW bridge.delta_sale AS SELECT * FROM bridge.sale UNION ALL SELECT * FROM bridge.deleted_sale;
CREATE OR REPLACE VIEW bridge.delta_stock AS SELECT * FROM bridge.stock UNION ALL SELECT * FROM bridge.deleted_stock;

CREATE OR REPLACE FUNCTION bridge.capture() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN
  IF TG_TABLE_NAME='sale' THEN
   INSERT INTO bridge.deleted_sale SELECT sale_id,sale_date,store_id,product_id,quantity,
     updated_at,store_name,product_name,amount,is_return,nextval('bridge.rev'),1
     FROM bridge.sale WHERE sale_id=OLD.sale_id;
  ELSE
   INSERT INTO bridge.deleted_stock SELECT store_id,product_id,quantity,updated_at,store_name,
     product_name,nextval('bridge.rev'),1 FROM bridge.stock
     WHERE store_id=OLD.store_id AND product_id=OLD.product_id;
  END IF;
  RETURN OLD;
 END IF;
 IF TG_OP='UPDATE' THEN
  IF (OLD.store_id,OLD.product_id) IS DISTINCT FROM (NEW.store_id,NEW.product_id) THEN
   RAISE EXCEPTION 'Immutable stock key';
  END IF;
  IF TG_TABLE_NAME='sale' THEN
   IF (OLD.sale_id,OLD.sold_at) IS DISTINCT FROM (NEW.sale_id,NEW.sold_at) THEN
    RAISE EXCEPTION 'Immutable receipt identity';
   END IF;
  END IF;
 END IF;
 NEW.updated_at=clock_timestamp();
 NEW.revision=nextval('bridge.rev');
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER capture BEFORE INSERT OR UPDATE OR DELETE ON sales_operations.sale
 FOR EACH ROW EXECUTE FUNCTION bridge.capture();
CREATE OR REPLACE TRIGGER capture BEFORE INSERT OR UPDATE OR DELETE ON sales_operations.stock
 FOR EACH ROW EXECUTE FUNCTION bridge.capture();
CREATE OR REPLACE FUNCTION bridge.rename_dimension() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE col text;
BEGIN
 col=CASE WHEN TG_TABLE_NAME='МАГАЗИН' THEN 'store_id' ELSE 'product_id' END;
 EXECUTE format('UPDATE sales_operations.stock SET on_hand=on_hand WHERE %I=$1',col) USING NEW."код";
 EXECUTE format('UPDATE sales_operations.sale SET quantity=quantity WHERE %I=$1',col) USING NEW."код";
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER bridge_rename AFTER UPDATE OF "название" ON public."МАГАЗИН"
 FOR EACH ROW EXECUTE FUNCTION bridge.rename_dimension();
CREATE OR REPLACE TRIGGER bridge_rename AFTER UPDATE OF "наименование" ON public."ТОВАР"
 FOR EACH ROW EXECUTE FUNCTION bridge.rename_dimension();

CREATE OR REPLACE FUNCTION bridge.refund(id bigint) RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE r sales_operations.sale%ROWTYPE;
BEGIN
 UPDATE sales_operations.sale SET is_return=true WHERE sale_id=id AND NOT is_return RETURNING * INTO r;
 IF NOT FOUND THEN RETURN false; END IF;
 UPDATE sales_operations.stock SET on_hand=on_hand+r.quantity
 WHERE store_id=r.store_id AND product_id=r.product_id;
 RETURN true;
END $$;

-- Install once on upgrades: existing replicas must take a baseline snapshot.
DO $$
BEGIN
 IF to_regclass('bridge.pending') IS NULL THEN
  CREATE TABLE bridge.pending(revision bigint PRIMARY KEY);
  UPDATE bridge.state SET checked=NULL;
 END IF;
END $$;
CREATE OR REPLACE FUNCTION bridge.enqueue() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_SCHEMA='bridge' THEN
  INSERT INTO bridge.pending VALUES(NEW._version);
 ELSE
  INSERT INTO bridge.pending VALUES(NEW.revision);
 END IF;
 RETURN NULL;
END $$;
CREATE OR REPLACE TRIGGER enqueue AFTER INSERT OR UPDATE ON sales_operations.sale
 FOR EACH ROW EXECUTE FUNCTION bridge.enqueue();
CREATE OR REPLACE TRIGGER enqueue AFTER INSERT OR UPDATE ON sales_operations.stock
 FOR EACH ROW EXECUTE FUNCTION bridge.enqueue();
CREATE OR REPLACE TRIGGER enqueue AFTER INSERT ON bridge.deleted_sale
 FOR EACH ROW EXECUTE FUNCTION bridge.enqueue();
CREATE OR REPLACE TRIGGER enqueue AFTER INSERT ON bridge.deleted_stock
 FOR EACH ROW EXECUTE FUNCTION bridge.enqueue();
CREATE INDEX IF NOT EXISTS sale_revision_idx ON sales_operations.sale(revision);
CREATE INDEX IF NOT EXISTS stock_revision_idx ON sales_operations.stock(revision);
