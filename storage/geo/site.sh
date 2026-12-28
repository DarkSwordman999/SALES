#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../deploy"
umask 077
role=${1:?primary or standby}
shift
[[ $role == primary || $role == standby ]]
dc() { docker compose -f compose.yml -f "../geo/$role.yml" "$@"; }
sql() { dc exec -T postgres psql -X -U postgres -d sales -Atq -v ON_ERROR_STOP=1 "$@"; }

case "$role:$1" in
    primary:init)
        grep -Eq '^age1[a-z0-9]+$' .runtime/recipient
        chmod 444 .runtime/recipient
        # The parent directory is operator-only. PostgreSQL writes encrypted files here.
        chmod 700 .runtime
        mkdir -m 1733 .runtime/geo-out
        dc up -d --build --wait --wait-timeout 180 postgres
        ;;
    primary:base)
        dest=.runtime/geo-out/base.tar.gz.age
        [[ ! -e $dest ]]
        tmp=$(mktemp .runtime/.base-XXXXXXXX)
        trap 'rm -f -- "$tmp"' EXIT
        dc exec -T -u postgres postgres bash -euo pipefail -c '
            d=$(mktemp -d)
            trap '\''rm -rf -- "$d"'\'' EXIT
            pg_basebackup -U postgres -h /var/run/postgresql -D "$d" -c fast -X stream
            tar -czf - -C "$d" . | age -R /recipient
        ' > "$tmp"
        test -s "$tmp"
        chmod 444 "$tmp"
        ln "$tmp" "$dest"
        ;;
    primary:checkpoint)
        # Quiesce writers before calling this for a planned handover.
        id=$(sql -c 'SELECT system_identifier FROM pg_control_system()')
        lsn=$(sql -c 'SELECT pg_current_wal_flush_lsn()')
        file=$(sql -c "SELECT pg_walfile_name('$lsn'::pg_lsn)")
        sql -c 'SELECT pg_switch_wal()' >/dev/null
        for _ in {1..90}; do
            if [[ -s .runtime/geo-out/$file.age ]]; then
                printf '%s %s\n' "$id" "$lsn"
                exit 0
            fi
            sleep 1
        done
        echo 'WAL archive did not reach checkpoint' >&2
        exit 1
        ;;
    standby:seed)
        test -s .runtime/identity
        test -s .runtime/geo-in/base.tar.gz.age
        chmod 700 .runtime
        chmod 444 .runtime/identity
        chmod 755 .runtime/geo-in
        chmod 444 .runtime/geo-in/*.age
        dc build postgres
        dc run --no-deps --rm --entrypoint seed.sh postgres
        dc up -d --wait --wait-timeout 180 postgres
        [[ $(sql -c 'SELECT pg_is_in_recovery()') == t ]]
        ;;
    standby:check|standby:promote)
        id=${2:?source system identifier required}
        lsn=${3:?source WAL position required}
        [[ $id =~ ^[0-9]+$ && $lsn =~ ^[0-9A-F]+/[0-9A-F]+$ ]]
        [[ $(sql -c 'SELECT system_identifier FROM pg_control_system()') == "$id" ]]
        [[ $(sql -c "SELECT pg_is_in_recovery() AND pg_last_wal_replay_lsn() >= '$lsn'::pg_lsn") == t ]] || {
            echo 'Standby has not replayed the requested checkpoint' >&2
            exit 1
        }
        if [[ $1 == promote ]]; then
            [[ ${4:-} == "--fenced=$id@$lsn" ]] || {
                echo 'Isolate the old primary and confirm the exact checkpoint' >&2
                exit 1
            }
            [[ $(sql -c 'SELECT pg_promote(true, 60)') == t ]]
            dc exec -T -u postgres postgres sh -ec 'touch "$PGDATA/.sales-promoted"'
            # The secondary has its own secrets and empty analytical services.
            sql <<'SQL'
UPDATE bridge.state SET checked=NULL;
DO $rotate$
BEGIN
    EXECUTE format('ALTER ROLE postgres PASSWORD %L', btrim(pg_read_file('/run/secrets/pg_root'), E'\n\r '));
END $rotate$;
SQL
        fi
        ;;
    *:compose) shift; dc "$@" ;;
    *:sql) shift; sql "$@" ;;
    *) echo 'Unknown site command' >&2; exit 2 ;;
esac
