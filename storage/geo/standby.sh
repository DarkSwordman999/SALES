#!/usr/bin/env bash
set -euo pipefail
# Never initialize an empty primary if the copy failed or the volume is wrong.
[[ -s "$PGDATA/PG_VERSION" && ( -f "$PGDATA/standby.signal" || -f "$PGDATA/.sales-promoted" ) ]] || {
    echo 'Verified seed or promotion marker required' >&2
    exit 1
}
exec docker-entrypoint.sh "$@"
