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
    assert router.cache.ping()
    run("sync-full")
    with pg() as p:
        p.execute(
            "UPDATE sales_operations.stock SET on_hand=10 WHERE store_id=1 AND product_id=1"
        )
        for i in range(3):
            p.execute(
                "SELECT sales_operations.record_sale(1,1,'test',gen_random_uuid()::text,1)"
            )
    run()
    with pg() as p:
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
    assert list(router.cache.scan_iter(match="sales:*"))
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
    for filters in [
        [dict(field="sale_date", op=">=", value="2000-01-01")],
        [dict(field="amount", op=">", value="12.0000")],
        [dict(field="quantity", op="is_null")],
        [dict(field="updated_at", op=">", value="2000-01-01T00:00:00Z")],
    ]:
        spec = dict(table="sale", aggregate="sum", field="amount", filters=filters)
        actual = router.query(spec)
        assert actual["engine"] == "clickhouse"
        assert actual["rows"] == router.query(dict(spec, transaction=True))["rows"]
    run("verify")


@pytest.mark.skipif(not os.getenv("TEST_PG"), reason="demo only")
def test_api_write():
    import uuid
    from fastapi.testclient import TestClient
    from app.api import app

    client = TestClient(app)
    req = dict(
        operation="sell",
        store_id=1,
        product_id=1,
        terminal_id="api",
        receipt_no=str(uuid.uuid4()),
        quantity=1,
    )
    response = client.post("/query", json=req)
    assert response.status_code == 200, response.text
    sale = response.json()["rows"][0]["sale_id"]
    assert client.post("/query", json=req).status_code == 409
    for expected in [True, False]:
        assert client.post(
            "/query", json=dict(operation="refund", sale_id=sale)
        ).json()["rows"] == [dict(refunded=expected)]
    assert (
        client.post("/query", json=dict(table="sale", select=["unknown"])).status_code
        == 422
    )


@pytest.mark.skipif(not os.getenv("TEST_PG"), reason="demo only")
def test_local_cache(monkeypatch):
    from unittest.mock import Mock
    from redis import ConnectionError

    monkeypatch.setattr(
        router,
        "cache",
        Mock(
            get=Mock(side_effect=ConnectionError),
            setex=Mock(side_effect=ConnectionError),
        ),
    )
    monkeypatch.setattr(router, "threshold", 10**12)
    if os.getenv("TEST_CH"):
        run("sync-inc")
    with pg() as p:
        p.execute(
            "UPDATE bridge.state SET generation=gen_random_uuid(),checked=now() WHERE name='sale'"
        )
        existing = p.execute("SELECT 1 FROM bridge.state WHERE name='sale'").fetchone()
        if not existing:
            p.execute(
                "INSERT INTO bridge.state VALUES('sale',0,now(),gen_random_uuid())"
            )
    try:
        q = dict(table="sale", aggregate="count")
        assert router.query(q)["engine"] == "postgres"
        assert router.query(q)["engine"] == "cache"
    finally:
        with pg() as p:
            if not existing:
                p.execute("DELETE FROM bridge.state WHERE name='sale'")
            else:
                p.execute(
                    "UPDATE bridge.state SET generation=gen_random_uuid() WHERE name='sale'"
                )
