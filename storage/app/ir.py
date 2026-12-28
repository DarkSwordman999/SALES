from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .registry import physical_mappings


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=256)


class Filter(Strict):
    field: str
    op: Literal["=", "!=", ">", "<", ">=", "<=", "is_null", "not_null"] = "="
    value: str | int | None = None


class Query(Strict):
    table: Literal["sale", "stock", "store", "product"]
    select: list[str] = Field(default_factory=list, max_length=16)
    filters: list[Filter] = Field(default_factory=list, max_length=32)
    aggregate: Literal["sum", "count", "min", "max", "avg"] | None = None
    field: str = "*"
    group_by: list[str] = Field(default_factory=list, max_length=16)
    order_by: list[str] = Field(default_factory=list, max_length=16)
    limit: int = Field(default=1000, ge=1, le=10000)
    transaction: bool = False

    @model_validator(mode="after")
    def check(self):
        fields = physical_mappings[self.table].fields
        if self.aggregate:
            if self.select or (
                self.field not in fields
                and (self.field != "*" or self.aggregate != "count")
            ):
                raise ValueError("Invalid aggregate")
            if self.aggregate != "count" and self.field not in ("amount", "quantity"):
                raise ValueError("Expected amount or quantity")
            output = self.group_by + ["metric"]
        else:
            if self.group_by or self.field != "*":
                raise ValueError("Aggregate required")
            output = self.select or list(fields)
        if set(self.select + self.group_by) - fields.keys() or len(set(output)) != len(
            output
        ):
            raise ValueError("Unknown or duplicate column")
        if len({k.removeprefix("-") for k in self.order_by}) != len(self.order_by):
            raise ValueError("Duplicate sort column")
        if any(k.removeprefix("-") not in output for k in self.order_by):
            raise ValueError("Order by output fields only")
        for f in self.filters:
            if f.field not in fields or (f.value is None) != (
                f.op in ("is_null", "not_null")
            ):
                raise ValueError("Invalid filter")
            if f.value is not None:
                try:
                    cast(f)
                except (ArithmeticError, OverflowError, ValueError) as e:
                    raise ValueError("Invalid value") from e
        return self


def cast(f):
    v = f.value
    if f.field == "sale_date":
        return date.fromisoformat(str(v))
    if f.field == "updated_at":
        t = datetime.fromisoformat(str(v))
        if not t.tzinfo:
            raise ValueError("UTC offset required")
        return t.astimezone(timezone.utc)
    if f.field == "amount":
        x = Decimal(v)
        if not x.is_finite() or abs(x) >= 10**20 or x.as_tuple().exponent < -4:
            raise ValueError()
        return x
    if f.field.endswith("_name"):
        return str(v)
    n = int(v)
    # Match the physical types before a request reaches either database.
    lo, hi = (
        (-(2**63), 2**63 - 1)
        if f.field == "sale_id"
        else (0, 1)
        if f.field == "is_return"
        else (-(2**31), 2**31 - 1)
    )
    if not lo <= n <= hi:
        raise ValueError("Integer out of range")
    return n


class Sale(Strict):
    operation: Literal["sell"]
    store_id: int = Field(ge=-(2**31), le=2**31 - 1)
    product_id: int = Field(ge=-(2**31), le=2**31 - 1)
    terminal_id: str = Field(min_length=1, max_length=128)
    receipt_no: str = Field(min_length=1, max_length=128)
    quantity: int = Field(gt=0, le=2**31 - 1)


class Refund(Strict):
    operation: Literal["refund"]
    sale_id: int = Field(gt=0, le=2**63 - 1)
