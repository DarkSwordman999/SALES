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
