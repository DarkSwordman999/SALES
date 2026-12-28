import pytest
from app.ir import Query
from app.translators import postgres, clickhouse


@pytest.mark.parametrize("op", ["sum", "avg", "min", "max", "count"])
def test_translation(op):
    q = Query(
        table="sale",
        aggregate=op,
        field="amount",
        group_by=["store_id"],
        order_by=["-metric"],
        filters=[dict(field="sale_date", value="2026-01-01")],
    )
    assert "FINAL" in clickhouse(q)[0]
    assert '"store_id"' in postgres(q)[0]
    assert "2026" not in postgres(q)[0]


@pytest.mark.parametrize(
    "bad",
    [
        dict(select=["*"]),
        dict(order_by=["sale_id;"]),
        dict(aggregate="avg", field="store_name"),
        dict(filters=[dict(field="quantity", value=None)]),
    ],
)
def test_bad(bad):
    with pytest.raises(ValueError):
        Query(table="sale", **bad)
