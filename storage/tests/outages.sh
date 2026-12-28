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
curl -fsSG http://localhost:9090/api/v1/query --data-urlencode 'query=up{job="sales"}' | python -c 'import json,sys; assert json.load(sys.stdin)["data"]["result"][0]["value"][1]=="1"'
