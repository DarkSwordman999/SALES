import os
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
import psycopg
from app.db import pg
from app import router
from app.sync import run


@pytest.mark.skipif(not os.getenv("TEST_PG"), reason="demo only")
def test_registers():
    with pg() as p:
        p.execute(
            "UPDATE sales_operations.stock SET on_hand=1 WHERE store_id=1 AND product_id=1"
        )
    barrier = Barrier(2)

    def sell(i):
        barrier.wait(timeout=10)
        try:
            with pg() as p:
                p.execute(
                    "SELECT sales_operations.record_sale(1,1,%s,gen_random_uuid()::text,1)",
                    (str(i),),
                )
                return p.execute(
                    "SELECT currval(pg_get_serial_sequence('sales_operations.sale','sale_id'))"
                ).fetchone()[0]
        except psycopg.errors.RaiseException:
            return None

    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(sell, [1, 2]))
        assert ids.count(None) == 1

        def refund(i):
            barrier.wait(timeout=10)
            with pg() as p:
                return p.execute(
                    "SELECT bridge.refund(%s)", (next(filter(bool, ids)),)
                ).fetchone()[0]

        assert sorted(pool.map(refund, [1, 2])) == [False, True]
    with pg() as p:
        assert p.execute(
            "SELECT quantity FROM bridge.stock WHERE store_id=1 AND product_id=1"
        ).fetchone() == (1,)


@pytest.mark.skipif(not os.getenv("TEST_CH"), reason="compose only")
def test_pipeline(caplog, monkeypatch):
    monkeypatch.setattr(router, "threshold", 0)
    run("sync-full")
    with pg() as p:
        p.execute(
            "UPDATE sales_operations.stock SET on_hand=10 WHERE store_id=1 AND product_id=1"
        )
        for i in range(3):
            p.execute(
                "SELECT sales_operations.record_sale(1,1,'test',gen_random_uuid()::text,1)"
            )
        p.execute("SELECT bridge.refund(max(sale_id)) FROM bridge.sale")
        p.execute(
            "DELETE FROM sales_operations.sale WHERE sale_id=(SELECT max(sale_id)-1 FROM bridge.sale)"
        )
    first = run()
    second = run()
    for t in first:
        assert first[t]["totals"] == second[t]["totals"]
        assert second[t]["rows"] == 0
    q = dict(
        table="sale",
        aggregate="sum",
        field="amount",
        group_by=["is_return"],
        order_by=["is_return"],
    )
    caplog.clear()
    a = router.query(q)
    b = router.query(q)
    router.query(dict(table="sale", filters=[dict(field="sale_id", value=1)]))
    assert [
        json.loads(r.message)["engine"]
        for r in caplog.records
        if r.name == "sales.router"
    ] == ["clickhouse", "cache", "postgres"]
    assert a["rows"] == b["rows"] == router.query(dict(q, transaction=True))["rows"]
    for table in ("sale", "stock"):
        for op in ("min", "max", "avg", "sum", "count"):
            spec = dict(table=table, aggregate=op, field="quantity")
            assert (
                router.query(spec)["rows"]
                == router.query(dict(spec, transaction=True))["rows"]
            )
    run("verify")
