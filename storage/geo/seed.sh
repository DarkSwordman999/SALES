#!/usr/bin/env bash
set -euo pipefail
# Run once, with the destination database stopped and a new Docker volume.
[[ ! -e "$PGDATA/PG_VERSION" && -z "$(ls -A "$PGDATA")" ]] || {
    echo 'Refusing to overwrite an existing data directory' >&2
    exit 1
}
chown postgres:postgres "$PGDATA"
chmod 700 "$PGDATA"
gosu postgres bash -euo pipefail -c '
    age -d -i /identity /import/base.tar.gz.age | tar -xzf - -C "$PGDATA"
    pg_verifybackup "$PGDATA"
    touch "$PGDATA/standby.signal"
'
