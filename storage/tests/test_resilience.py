import os
import pytest
from app.db import pg
from app.sync import run
from app.api import authorize
from fastapi import HTTPException


def test_access(monkeypatch):
    monkeypatch.setenv("SALES_TOKEN", "only-for-tests")
    for value in (None, "Bearer bad"):
        with pytest.raises(HTTPException):
            authorize(value)
    authorize("Bearer only-for-tests")


@pytest.mark.skipif(not os.getenv("TEST_CH"), reason="compose only")
def test_late_commit():
    run()
    with pg() as sale:
        sale.execute(
            "SELECT sales_operations.record_sale(1,1,'late',gen_random_uuid()::text,1)"
        )
        with pg() as newer:
            newer.execute(
                "UPDATE sales_operations.sale SET quantity=quantity WHERE sale_id=1"
            )
        assert run()["sale"]["rows"] == 1
    result = run()
    assert result["sale"]["rows"] == result["stock"]["rows"] == 1
    assert run()["sale"]["rows"] == 0
    run("verify")


def test_api_token(monkeypatch):
    from app.api import app
    from fastapi.testclient import TestClient

    monkeypatch.setenv("SALES_TOKEN", "protected")
    client = TestClient(app)
    assert client.post("/sync").status_code == 401
    assert (
        client.post("/query", json={"operation": "refund", "sale_id": 1}).status_code
        == 401
    )


@pytest.mark.skipif(not os.getenv("TEST_CH"), reason="compose only")
def test_recovery(monkeypatch):
    from app import sync

    with pg() as p:
        p.execute(
            "UPDATE sales_operations.stock SET on_hand=on_hand+1 WHERE store_id=1 AND product_id=1"
        )
        if os.getenv("BRIDGE_READER"):
            assert not p.execute(
                "SELECT has_table_privilege(%s,'sales_operations.sale','SELECT')",
                (os.environ["BRIDGE_READER"],),
            ).fetchone()[0]

    def fail(*args):
        raise RuntimeError("interrupted batch")

    with monkeypatch.context() as patch:
        patch.setattr(sync, "load", fail)
        with pytest.raises(RuntimeError):
            run()
    with pg() as p:
        assert p.execute(
            "SELECT count(*) FROM bridge.state WHERE checked IS NOT NULL"
        ).fetchone() == (0,)
    assert run()["sale"]["rows"] > 0
    run("verify")
