#!/usr/bin/env bash
# Restore only into a NEW database. Never overwrite an existing destination.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
: "${AGE_IDENTITY:?path to age identity required}"
file=${1:?absolute path to encrypted dump required}
[[ "$file" = /* && "$file" = *.dump.age ]]
(cd "$(dirname "$file")" && sha256sum --check --status "${file##*/}.sha256")
pg() { docker compose exec -T postgres "$@"; }
db="sales_drill_$(openssl rand -hex 8)"
pg createdb -U postgres -T template0 "$db"
trap 'pg dropdb -U postgres "$db"' EXIT
age -d -i "$AGE_IDENTITY" "$file" | pg pg_restore --exit-on-error --single-transaction -U postgres -d "$db"
pg psql -X -v ON_ERROR_STOP=1 -At -U postgres "$db" <<'SQL'
DO $$
BEGIN
 IF EXISTS(SELECT 1 FROM bridge.stock WHERE quantity<0) OR
    (SELECT count(*) FROM bridge.sale)<>(SELECT count(*) FROM sales_operations.sale) OR
    (SELECT count(*) FROM bridge.stock)<>(SELECT count(*) FROM sales_operations.stock)
 THEN RAISE EXCEPTION 'Invalid restored facts'; END IF;
END $$;
SELECT count(*),coalesce(sum(amount),0) FROM bridge.sale;
SELECT count(*),coalesce(sum(quantity),0) FROM bridge.stock;
SQL
