#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${GITHUB_ACTIONS:-}" != true || ! "${COMPOSE_PROJECT_NAME:-}" =~ ^sales-ci-[0-9]+-[0-9]+$ || -e .runtime ]]; then
  echo "Disposable GitHub Actions checkout required" >&2
  exit 1
fi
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
post "$readkey" '{"table":"sale","select":["PRIVATE_MARKER"]}' 422
! grep -q PRIVATE_MARKER .runtime/response
post "$readkey" '{"table":"sale","limit":100000}' 422
http -D - -o /dev/null "$url/ready" | grep -iq '^x-frame-options: DENY'
http -D - -o /dev/null "$url/ready" | grep -iq '^content-security-policy:'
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
import urllib.request,urllib.error
try:
    urllib.request.urlopen("http://127.0.0.1:8000/metrics")
except urllib.error.HTTPError as error:
    assert error.code==401
else:
    raise AssertionError("Anonymous metrics access")
from app.security import secret
try:
    secret("missing_password","demo")
except FileNotFoundError:
    pass
else:
    raise AssertionError("Unexpected fallback to demo password")
with pg() as p:
    assert not p.execute("select has_table_privilege(current_user,'sales_operations.sale','UPDATE')").fetchone()[0]
    assert not p.execute("select has_schema_privilege(current_user,'bridge','CREATE')").fetchone()[0]
    assert not p.execute("select has_database_privilege(current_user,current_database(),'TEMP')").fetchone()[0]
    assert p.execute("select rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls from pg_roles where rolname=current_user").fetchone() == (False,)
    assert p.execute("show search_path").fetchone()[0] == "pg_catalog, pg_temp"
    assert not p.execute("select has_function_privilege(current_user,'bridge.capture()','EXECUTE')").fetchone()[0]

PY
dc run --no-deps --rm migrate
dc exec -T worker python -m app verify
post "$writekey" '{"operation":"refund","sale_id":1}' 200
grep -q '"refunded":true' .runtime/response
post "$writekey" '{"operation":"refund","sale_id":1}' 200
grep -q '"refunded":false' .runtime/response
dc exec -T worker python -m app sync-inc
dc exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
dc exec -T api python - <<'PY'
import json,time,urllib.request
for _ in range(30):
    data=json.load(urllib.request.urlopen('http://prometheus:9090/api/v1/query?query=up',timeout=5))
    if any(v['metric'].get('job')=='sales' and v['value'][1]=='1' for v in data['data']['result']):break
    time.sleep(2)
else: raise RuntimeError("Prometheus cannot scrape SALES")
PY
curl -fsS -u "admin:$(cat .runtime/grafana_password)" http://127.0.0.1:3001/api/dashboards/uid/sales > /dev/null
export BACKUP_DIR="$PWD/.runtime/backups" AGE_IDENTITY="$PWD/.runtime/test.agekey"
age-keygen -o "$AGE_IDENTITY"
AGE_RECIPIENT=$(age-keygen -y "$AGE_IDENTITY")
export AGE_RECIPIENT
dump=$(bash backup.sh)
result=$(bash restore-check.sh "$dump")
echo "$result"
grep -Fxq '1|12.3400' <<<"$result"
grep -Fxq '1|3' <<<"$result"
printf 'damaged' >> "$dump"
if bash restore-check.sh "$dump"; then echo 'Damaged backup accepted'; exit 1; fi
