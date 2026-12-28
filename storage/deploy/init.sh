#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p .runtime
chmod 700 .runtime
cd .runtime
for name in grafana_password pg_root pg_api pg_sync ch_root ch_api ch_sync redis_password read_token write_token monitor_token; do
  if [[ ! -e "$name" ]]; then openssl rand -hex 32 > "$name"; fi
  test -s "$name"
  chmod 444 "$name"
done
if [[ "${1:-}" == --ci && ! -e tls_key && ! -e tls_cert ]]; then
  openssl req -x509 -newkey rsa:3072 -nodes -days 2 -subj /CN=localhost \
    -addext subjectAltName=DNS:localhost -keyout tls_key -out tls_cert 2>/dev/null
fi
test -s tls_key && test -s tls_cert || { echo "Install tls_cert and tls_key in deploy/.runtime before starting" >&2; exit 1; }
openssl x509 -in tls_cert -checkend 3600 -noout
diff <(openssl x509 -in tls_cert -pubkey -noout) <(openssl pkey -in tls_key -pubout)
chmod 444 tls_cert tls_key
