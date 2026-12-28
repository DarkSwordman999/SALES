#!/bin/bash
set -euo pipefail
api=http://127.0.0.1:8000
query() {
  curl -fsS --max-time 25 -H 'Content-Type: application/json' -d "$1" "$api/query"
}
docker compose stop redis
q='{"table":"sale","aggregate":"max","field":"amount","limit":19}'
query "$q" | grep '"engine":"clickhouse"'
query "$q" | grep '"engine":"cache"'
docker compose start redis
docker compose stop clickhouse
query '{"table":"sale","aggregate":"count","limit":17}' | grep '"engine":"postgres"'
docker compose up -d --wait clickhouse
docker compose stop postgres
test "$(curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{"table":"stock"}' "$api/query")" = 503
docker compose up -d --wait postgres
curl -fsS "$api/health"
curl -fsS "$api/metrics" | grep 'sales_pending_changes '
docker compose exec -T app python -m app verify
curl -fsS -u admin:local-demo http://localhost:3000/api/dashboards/uid/sales | grep -q 'sales_request_seconds'
# Require a fresh successful scrape after recovery, not a pre-outage sample.
python - <<'PY'
import json
import time
import urllib.parse
import urllib.request

recovered = time.time()
deadline = time.monotonic() + 30
query = 'timestamp(up{job="sales"} == 1)'
url = "http://localhost:9090/api/v1/query?" + urllib.parse.urlencode({"query": query})
while time.monotonic() < deadline:
    with urllib.request.urlopen(url, timeout=3) as response:
        samples = json.load(response)["data"]["result"]
    if any(float(sample["value"][1]) >= recovered for sample in samples):
        break
    time.sleep(1)
else:
    raise SystemExit(f"No successful SALES scrape after recovery: {samples}")
PY
