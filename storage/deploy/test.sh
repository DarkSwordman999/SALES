#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
dc() { docker compose "$@"; }
export SCAN_ROWS=0
bash init.sh --ci
dc build migrate
dc up -d --wait --wait-timeout 200
dc exec -T postgres psql -v ON_ERROR_STOP=1 -U postgres sales <<'SQL'
INSERT INTO "МАГАЗИН" VALUES(1,'Москва');
INSERT INTO "ТОВАР" VALUES(1,'Чай');
INSERT INTO sales_operations.stock(store_id,product_id,on_hand,unit_price) VALUES(1,1,3,12.34);
SQL
url=https://localhost:8443
http() { curl --cacert .runtime/tls_cert -sS --max-time 30 "$@"; }
http -f "$url/ready"
for endpoint in metrics docs sync openapi.json; do
  test "$(http -o /dev/null -w '%{http_code}' "$url/$endpoint")" = 404
done
sale='{"operation":"sell","store_id":1,"product_id":1,"terminal_id":"ci","receipt_no":"A1","quantity":1}'
report='{"table":"sale","aggregate":"sum","field":"amount"}'
post() {
  local key="$1" data="$2" expected="$3" status
  status=$(http -o .runtime/response -w '%{http_code}' -H "Authorization: Bearer $key" -H 'Content-Type: application/json' --data "$data" "$url/query")
  if [[ "$status" != "$expected" ]]; then echo "HTTP $status expected $expected"; cat .runtime/response; return 1; fi
}
readkey=$(cat .runtime/read_token)
writekey=$(cat .runtime/write_token)
post invalid "$report" 401
post "$readkey" "$sale" 401
post "$writekey" "$report" 401
post "$writekey" "$sale" 200
post "$writekey" "$sale" 409
dc exec -T worker python -m app sync-inc
post "$readkey" "$report" 200
grep -q '"engine":"clickhouse"' .runtime/response
grep -q '12.3400' .runtime/response
post "$readkey" "$report" 200
grep -q '"engine":"cache"' .runtime/response
dc exec -T api python - <<'PY'
from app.db import pg
from pathlib import Path
assert not Path('/run/secrets/pg_root').exists()
with pg() as p:
    assert not p.execute("select has_table_privilege(current_user,'sales_operations.sale','UPDATE')").fetchone()[0]
    assert not p.execute("select has_schema_privilege(current_user,'bridge','CREATE')").fetchone()[0]
PY
dc run --no-deps --rm migrate
dc exec -T worker python -m app verify
