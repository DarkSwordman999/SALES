from .registry import physical_mappings
from .ir import cast


def postgres(q):
    return compile_query(q, False)


def clickhouse(q):
    return compile_query(q, True)


def compile_query(q, ch):
    m = physical_mappings[q.table]
    if ch and not m.ch:
        raise ValueError("No replica")
    quote = "`" if ch else '"'

    def col(k):
        return quote + k + quote

    source = m.ch + " FINAL" if ch else m.pg
    where = ["_is_deleted=0"] if ch else []
    params = {}
    for i, f in enumerate(q.filters):
        if f.value is None:
            where.append(
                col(f.field) + (" IS NULL" if f.op == "is_null" else " IS NOT NULL")
            )
        else:
            k = f"v{i}"
            v = cast(f)
            arg = f"%({k})s"
            if ch and f.field == "updated_at":
                v = v.strftime("%Y-%m-%d %H:%M:%S.%f")
                arg = f"toDateTime64({arg},6,'UTC')"
            if ch and f.field == "amount":
                v = format(v, "f")
                arg = f"toDecimal128({arg},4)"
            params[k] = v
            where.append(f"{col(f.field)} {f.op} {arg}")
    cols = [col(k) for k in (q.group_by if q.aggregate else q.select or m.fields)]
    if q.aggregate:
        fn = q.aggregate
        arg = "*" if q.field == "*" else col(q.field)
        if ch and fn != "count":
            fn += "OrNull"
        cols.append(f"{fn}({arg}) AS metric")
    sql = f"SELECT {','.join(cols)} FROM {source}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if q.group_by:
        sql += " GROUP BY " + ",".join(map(col, q.group_by))
    if q.order_by:
        sql += " ORDER BY " + ",".join(
            col(k.removeprefix("-"))
            + (" DESC" if k.startswith("-") else " ASC")
            + " NULLS LAST"
            for k in q.order_by
        )
    return sql + f" LIMIT {q.limit}", params
