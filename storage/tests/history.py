"""Disposable Compose demo only. Replay public Mendeley rows, preserving absolute amounts."""

import gzip, io
from tests.fixture import FIXTURE
import csv, hashlib, os, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter
from app.db import pg
from app.router import query
from app.sync import run

SHA = "98789ecbc547bb6d5dd649490ac007fc2242cf7f1b966f68558e00a5537bbd63"


def prepare(file):
    data = gzip.decompress(file.read_bytes())
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Unexpected sales CSV")
    with pg() as p, io.StringIO(data.decode("utf8")) as stream:
        p.execute(
            "CREATE TEMP TABLE raw(id serial, shop text,sku text, sold date, amount numeric, refunded bool)"
        )
        with p.cursor().copy(
            "COPY raw(shop,sku,sold,amount,refunded) FROM STDIN"
        ) as cp:
            for row in csv.DictReader(stream):
                cp.write_row(
                    [
                        row[key]
                        for key in (
                            "Store",
                            "Product No",
                            "Transaction Date",
                            "Sales Amount",
                            "Is Return",
                        )
                    ]
                )
        p.execute("""CREATE TEMP TABLE replay AS SELECT id, 1000+dense_rank() OVER(ORDER BY shop) AS s,
        1000+dense_rank() OVER(ORDER BY sku) AS k,sold,abs(amount) price,refunded FROM raw""")
        assert p.execute(
            "SELECT count(*),count(distinct s),count(distinct k) FROM replay"
        ).fetchone() == (125751, 40, 2326)
        p.execute(
            """INSERT INTO public."МАГАЗИН" ("код","название") SELECT DISTINCT s,'S'||s FROM replay"""
        )
        p.execute(
            """INSERT INTO public."ТОВАР" ("код","наименование") SELECT DISTINCT k,'P'||k FROM replay"""
        )
        p.execute(
            "INSERT INTO sales_operations.stock SELECT DISTINCT s,k,0,0 FROM replay"
        )
        p.commit()
        for i in range(16):
            p.execute(
                """INSERT INTO sales_operations.sale(store_id,product_id,terminal_id,receipt_no,quantity,unit_price,sold_at,is_return)
              SELECT s,k,%s,id::text,1,price,sold,refunded FROM replay""",
                (f"history-{i}",),
            )
            p.commit()
            if i in (0, 15):
                p.execute("ANALYZE sales_operations.sale")
                p.commit()
                yield (i + 1) * 125751


def exercise(n):
    start = perf_counter()
    totals = run("sync-full")
    elapsed = perf_counter() - start
    q = dict(
        table="sale",
        filters=[dict(field="store_id", op=">", value=1000)],
        aggregate="sum",
        field="amount",
        group_by=["store_id", "is_return"],
        order_by=["store_id", "is_return"],
    )
    ref = query(dict(q, transaction=True))["rows"]
    assert (
        sum(r["metric"] for r in query(dict(q, aggregate="count", field="*"))["rows"])
        == n
    )

    def once(i):
        # The limit changes the cache key but is always above the group count.
        start = perf_counter()
        response = query(dict(q, limit=100 + i))
        assert response["engine"] == "clickhouse" and response["rows"] == ref
        return (perf_counter() - start) * 1000

    start = perf_counter()
    with ThreadPoolExecutor(4) as pool:
        timings = list(pool.map(once, range(40)))
    rate = 40 / (perf_counter() - start)
    return f"|{n}|{totals['sale']['rows']}|{elapsed:.3f}|{median(timings):.2f}|{quantiles(timings, n=100, method='inclusive')[94]:.2f}|{rate:.2f}|"


if __name__ == "__main__":
    if os.getenv("BENCH_DEMO") != "1" or os.getenv("INTERVAL") != "0":
        sys.exit("Disposable demo only")
    lines = [
        "# Retail Transactions and Stocks Data · Jimmy Smith · CC BY 4.0",
        "https://doi.org/10.17632/27x8mjm8k4.1",
        "",
        "|Источник × повторы, строк|Всего чеков|Снимок, с|p50, мс|p95, мс|Запросов/с|",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for count in prepare(FIXTURE):
        lines.append(exercise(count))
        print(lines[-1], flush=True)
    Path("docs/history-results.md").write_text("\n".join(lines) + "\n", encoding="utf8")
