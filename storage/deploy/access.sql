-- Dedicated SALES database only: deny implicit PUBLIC privileges.
REVOKE CONNECT, TEMPORARY ON DATABASE sales FROM PUBLIC;
GRANT CONNECT ON DATABASE sales TO sales_api,sales_sync;
ALTER ROLE sales_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER ROLE sales_api NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER ROLE sales_sync NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER DEFAULT PRIVILEGES FOR ROLE sales_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA bridge,sales_operations FROM PUBLIC;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA bridge,sales_operations FROM PUBLIC;
GRANT USAGE ON SCHEMA bridge,sales_operations TO sales_api;
GRANT SELECT ON bridge.sale,bridge.stock,bridge.product,bridge.store,bridge.state,bridge.pending TO sales_api;
GRANT SELECT ON SEQUENCE sales_operations.sale_sale_id_seq TO sales_api;
ALTER FUNCTION sales_operations.record_sale(integer,integer,text,text,integer)
 SECURITY DEFINER SET search_path=pg_catalog,pg_temp;
ALTER FUNCTION bridge.refund(bigint) SECURITY DEFINER SET search_path=pg_catalog,pg_temp;
GRANT EXECUTE ON FUNCTION sales_operations.record_sale(integer,integer,text,text,integer),bridge.refund(bigint) TO sales_api;
GRANT USAGE,CREATE ON SCHEMA bridge TO sales_sync;
GRANT SELECT ON ALL TABLES IN SCHEMA bridge TO sales_sync;
GRANT INSERT,UPDATE ON bridge.state,bridge.sync_runs TO sales_sync;
GRANT DELETE ON bridge.pending,bridge.deleted_sale,bridge.deleted_stock TO sales_sync;
GRANT USAGE ON SEQUENCE bridge.sync_runs_id_seq TO sales_sync;
ALTER ROLE sales_api SET statement_timeout='15s';
ALTER ROLE sales_api SET lock_timeout='3s';
ALTER ROLE sales_api SET idle_in_transaction_session_timeout='60s';
ALTER ROLE sales_sync SET statement_timeout='10min';

ALTER ROLE sales_api SET search_path=pg_catalog,pg_temp;
ALTER ROLE sales_sync SET search_path=pg_catalog,pg_temp;
ALTER ROLE sales_api SET idle_session_timeout='60s';
