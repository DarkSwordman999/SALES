from dataclasses import dataclass


@dataclass(frozen=True)
class Mapping:
    pg: str
    ch: str | None
    fields: dict[str, str]
    key: str
    rule: str
    sla: int = 120


ids = dict(store_id="Int32", product_id="Int32")
names = dict(store_name="LowCardinality(String)", product_name="LowCardinality(String)")
common = dict(**ids, quantity="Int32", updated_at="DateTime64(6, 'UTC')", **names)
physical_mappings = {
    "sale": Mapping(
        "bridge.sale",
        "sales_flat",
        dict(
            sale_id="Int64",
            sale_date="Date",
            **common,
            amount="Decimal(24,4)",
            is_return="UInt8",
        ),
        "store_id,product_id,sale_date,sale_id",
        "versioned",
    ),
    "stock": Mapping(
        "bridge.stock", "stock_flat", common, "store_id,product_id", "versioned"
    ),
    **{
        t: Mapping(
            "bridge." + t,
            None,
            {t + "_id": "Int32", t + "_name": "String"},
            t + "_id",
            "direct",
            0,
        )
        for t in ("store", "product")
    },
}
facts = {k: v for k, v in physical_mappings.items() if v.ch}
