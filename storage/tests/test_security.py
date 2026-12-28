"""Security regressions requiring no live storage."""

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from psycopg import errors

from app import router
from app.api import app
from app.ir import Query, Refund, Sale
from app.translators import clickhouse, postgres


@pytest.mark.parametrize(
    "value", ["x' OR 1=1 --", "x'; SELECT 1; --", "x\n[forged]", "%%_"]
)
def test_filter_values_are_parameters(value):
    q = Query(table="sale", filters=[{"field": "product_name", "value": value}])
    for compile in (postgres, clickhouse):
        statement, parameters = compile(q)
        assert value not in statement
        assert parameters == {"v0": value}


@pytest.mark.parametrize(
    "bad",
    [
        {"select": ["sale_id; SELECT 1"]},
        {"group_by": ['store_id"'], "aggregate": "count"},
        {"order_by": ["sale_id DESC"]},
        {"order_by": ["sale_id", "-sale_id"]},
        {"filters": [{"field": "sale_id", "op": "OR", "value": 1}]},
        {"filters": [{"field": "sale_id", "value": 2**63}]},
        {"filters": [{"field": "quantity", "value": 2**31}]},
        {"filters": [{"field": "is_return", "value": 2}]},
        {"limit": 100000},
    ],
)
def test_query_rejects_invalid_structure(bad):
    with pytest.raises(ValueError):
        Query(table="sale", **bad)


def test_write_bounds():
    with pytest.raises(ValueError):
        Sale(
            operation="sell",
            store_id=1,
            product_id=1,
            terminal_id="test",
            receipt_no="test",
            quantity=2**31,
        )
    with pytest.raises(ValueError):
        Refund(operation="refund", sale_id=2**63)


def test_validation_error_does_not_echo_input():
    client = TestClient(app)
    marker = "INTERNAL_DEBUG_MARKER"
    r = client.post("/query", json={"table": "sale", "select": [marker]})
    assert r.status_code == 422
    assert marker not in r.text
    assert r.json() == {"detail": "Invalid request"}


@pytest.mark.parametrize("error", [errors.QueryCanceled, errors.LockNotAvailable])
def test_timeout_does_not_expose_details(error, monkeypatch):
    def fail(q):
        raise error("internal SQL text")

    monkeypatch.setattr("app.api.query", fail)
    r = TestClient(app).post("/query", json={"table": "sale"})
    assert r.status_code == 503
    assert "internal SQL text" not in r.text


def test_audit_error_has_outcome_without_request_or_error_data(monkeypatch, caplog):
    def fail():
        raise RuntimeError("PRIVATE_SECRET")

    monkeypatch.setattr(router, "pg", fail)
    request = Query(
        table="sale", filters=[{"field": "product_name", "value": "SECRET_FILTER"}]
    )
    with pytest.raises(RuntimeError):
        router.query(request)
    record = json.loads(caplog.records[-1].message)
    assert record["outcome"] == "error"
    assert record["query_id"]
    assert "SECRET_FILTER" not in caplog.text
    assert "PRIVATE_SECRET" not in caplog.text


def test_clickhouse_budget(monkeypatch):
    client = MagicMock()
    client.query.return_value.named_results.return_value = []
    connection = MagicMock()
    connection.__enter__.return_value = client
    monkeypatch.setattr(router, "ch", lambda: connection)
    router.execute(Query(table="sale"), "clickhouse", None)
    settings = client.query.call_args.kwargs["settings"]
    assert settings == {"max_execution_time": 15, "max_memory_usage": 536870912}
