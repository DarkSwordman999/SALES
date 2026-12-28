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
