#!/usr/bin/env bash
# Synthetic data only. The two jobs have distinct kernels, volumes and secrets.
set -euo pipefail
cd "$(dirname "$0")/../deploy"
[[ ${GITHUB_ACTIONS:-} == true && ${COMPOSE_PROJECT_NAME:-} =~ ^geo-(a|b)-[0-9]+-[0-9]+$ ]]
a() { bash ../geo/site.sh primary "$@"; }
b() { bash ../geo/site.sh standby "$@"; }
kernel() { sha256sum /proc/sys/kernel/random/boot_id | cut -d' ' -f1; }
transport="$RUNNER_TEMP/transfer"
mkdir -p "$transport"
pack() {
    local dir="$transport/$1"
    mkdir "$dir"
    a checkpoint > "$dir/position"
    a sql -c "COPY (SELECT * FROM sales_operations.sale ORDER BY sale_id) TO STDOUT" | sha256sum > "$dir/receipts"
    cp .runtime/geo-out/????????????????????????.age "$dir/"
}
replay() {
    local dir="$transport/$1" id lsn
    read -r id lsn < "$dir/position"
    if b check "$id" "$lsn"; then echo 'Missing WAL accepted' >&2; exit 1; fi
    if [[ $1 == live ]]; then
        bash ../geo/ci-ssh.sh
    else
        bash ../geo/receive.sh --local "$dir"
    fi
    bash ../geo/receive.sh --local "$dir"
    for _ in {1..60}; do
        if b check "$id" "$lsn"; then break; fi
        sleep 2
    done
    b check "$id" "$lsn"
    if b check 0 "$lsn"; then echo 'Wrong primary ID accepted' >&2; exit 1; fi
    if b promote "$id" "$lsn"; then echo 'Unfenced promotion accepted' >&2; exit 1; fi
    b sql -c "COPY (SELECT * FROM sales_operations.sale ORDER BY sale_id) TO STDOUT" | sha256sum -c "$dir/receipts"
}
case "$1" in
    key)
        bash init.sh --ci
        age-keygen -o .runtime/identity
        age-keygen -y .runtime/identity > "$transport/recipient"
        ;;
    init)
        bash init.sh --ci
        cp "$transport/recipient" .runtime/recipient
        a init
        a compose build migrate
        a compose up -d --wait clickhouse
        a compose run --rm --no-deps migrate
        a sql <<'SQL'
INSERT INTO "МАГАЗИН" VALUES(1,'Москва');
INSERT INTO "ТОВАР" VALUES(1,'Чай');
INSERT INTO sales_operations.stock(store_id, product_id, on_hand, unit_price) VALUES(1,1,10000,12.34);
SELECT sales_operations.record_sale(1,1,'origin','before',1);
SQL
        a base
        cp .runtime/geo-out/base.tar.gz.age "$transport/"
        kernel > "$transport/kernel"
        ;;
    seed)
        [[ $(kernel) != "$(cat "$transport/kernel")" ]]
        bash ../geo/receive.sh --local "$transport"
        b seed
        b compose build migrate
        b compose up -d --wait clickhouse redis
        [[ $(b sql -c 'SELECT count(*) FROM sales_operations.sale') == 1 ]]
        if b sql -c "SELECT sales_operations.record_sale(1,1,'b','premature',1)" 2>.runtime/error; then
            echo 'Standby accepted a write' >&2
            exit 1
        fi
        grep -q 'read-only' .runtime/error
        echo 'read-only' > "$transport/ready"
        ;;
    live)
        # Transactions generated only after B can read the original receipt.
        a sql <<'SQL'
DO $$
BEGIN
    FOR i IN 1..5000 LOOP
        PERFORM sales_operations.record_sale(1,1,'origin',i::text,1);
    END LOOP;
END $$;
SQL
        pack live
        ;;
    follow)
        replay live
        [[ $(b sql -c 'SELECT count(*) FROM sales_operations.sale') == 5001 ]]
        [[ $(b sql -c 'SELECT on_hand FROM sales_operations.stock') == 4999 ]]
        echo 'caught up' > "$transport/following"
        ;;
    ship)
        # A is still writable after B acknowledges the first WAL shipment.
        [[ $(a sql -c "SELECT bridge.refund(sale_id) FROM sales_operations.sale WHERE receipt_no='before'") == t ]]
        pack wal
        date +%s > "$transport/wal/stopped"
        a compose stop postgres
        test -z "$(a compose ps -q --status running postgres)"
        ;;
    recover)
        read -r id lsn < "$transport/wal/position"
        replay wal
        [[ $(b sql -c 'SELECT on_hand FROM sales_operations.stock') == 5000 ]]
        [[ $(b sql -c 'SELECT count(*) FROM sales_operations.sale WHERE is_return') == 1 ]]
        b promote "$id" "$lsn" "--fenced=$id@$lsn"
        b compose restart postgres
        b compose up -d --wait postgres
        [[ $(b sql -c 'SELECT pg_is_in_recovery()') == f ]]
        b compose up -d --wait --wait-timeout 200 edge worker
        sale='{"operation":"sell","store_id":1,"product_id":1,"terminal_id":"reserve","receipt_no":"B1","quantity":1}'
        curl --fail --silent --show-error --cacert .runtime/tls_cert -H "Authorization: Bearer $(cat .runtime/write_token)" \
          -H 'Content-Type: application/json' --data "$sale" https://localhost:8443/query
        [[ $(b sql -c 'SELECT on_hand FROM sales_operations.stock') == 4999 ]]
        elapsed=$(($(date +%s) - $(cat "$transport/wal/stopped")))
        b compose exec -T worker python -m app sync-full
        b compose exec -T worker python -m app verify
        printf '{"different_kernels":true,"online_replay":true,"base_rows":1,"wal_sales":5000,"refunds":1,"matched_rows":5001,"stock_after_new_sale":4999,"stop_to_checked_sale_s":%s}\n' "$elapsed" | tee "$transport/result.json"
        ;;
    *) exit 2 ;;
esac
