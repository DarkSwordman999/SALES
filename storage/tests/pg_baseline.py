"""Run against the isolated SALES demo only. All synthetic rows roll back."""

from app.db import pg
from app.benchmark import measure
from app.router import execute, Query
from statistics import median, quantiles
import uuid
import os

if __name__ == "__main__":
    if os.getenv("BENCH_DEMO") != "1":
        raise SystemExit("Set BENCH_DEMO=1 for disposable demo only")
    with pg() as p:
        p.execute(
            """INSERT INTO sales_operations.sale(store_id,product_id,terminal_id,receipt_no,quantity,unit_price)
        SELECT 1,1,%s,i::text,1+i%%5,12.34 FROM generate_series(1,200000) i""",
            (str(uuid.uuid4()),),
        )
        p.execute("ANALYZE sales_operations.sale")
        print(
            p.execute(
                "SELECT count(*),pg_total_relation_size('sales_operations.sale') FROM bridge.sale"
            ).fetchone()
        )
        for op in ("sum", "avg", "count"):
            q = Query(
                table="sale",
                aggregate=op,
                field="amount",
                group_by=["store_id"],
                order_by=["store_id"],
            )

            def sample():
                return execute(q, "postgres", p)

            print(op, sample())
            times = [measure(sample)[0] * 1000 for _ in range(30)]
            print(median(times), quantiles(times, n=100, method="inclusive")[94])
        p.rollback()
