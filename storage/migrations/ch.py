def ddl(m):
    cols = ", ".join(f"{k} {v}" for k, v in m.fields.items())
    partition = "PARTITION BY toYYYYMM(sale_date)" if "sale_date" in m.fields else ""
    return f"""CREATE TABLE IF NOT EXISTS {m.ch}
    ({cols}, _version UInt64, _is_deleted UInt8)
    ENGINE=ReplacingMergeTree(_version) {partition} ORDER BY ({m.key})"""
