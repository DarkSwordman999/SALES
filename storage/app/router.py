import hashlib
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache

import redis
from clickhouse_connect.driver.exceptions import ClickHouseError
from urllib3.exceptions import HTTPError

from .db import ch, pg
from .ir import Query, Refund, Sale
from .metrics import fallback, latency
from .registry import physical_mappings
from .security import production, secret
from .translators import clickhouse, postgres

log = logging.getLogger("sales.router")
log.setLevel(logging.INFO)
cache = redis.Redis.from_url(
    os.getenv("REDIS_URL", "redis://redis"),
    password=secret("redis_password") if production() else None,
    socket_connect_timeout=0.3,
    socket_timeout=0.3,
)
ttl = int(os.getenv("TTL", "30"))
threshold = int(os.getenv("SCAN_ROWS", "10000"))


@lru_cache(maxsize=512)
def local(key):
    return {}


def normalize(k, v, q):
    if v is None:
        return None
    if k == "metric" and q.aggregate == "avg":
        return round(float(v), 6)
    if isinstance(v, Decimal):
        return (
            format(v, ".4f")
            if k == "amount" or (k == "metric" and q.field == "amount")
            else int(v)
        )
    if isinstance(v, datetime):
        return (
            v.replace(tzinfo=v.tzinfo or timezone.utc)
            .astimezone(timezone.utc)
            .isoformat()
        )
    return v.isoformat() if hasattr(v, "isoformat") else v


def execute(q, engine, p):
    if engine == "clickhouse":
        with ch() as c:
            sql, args = clickhouse(q)
            rows = c.query(
                sql,
                parameters=args,
                settings={"max_execution_time": 15, "max_memory_usage": 536870912},
            ).named_results()
    else:
        cur = p.execute(*postgres(q))
        rows = [dict(zip([d.name for d in cur.description], r)) for r in cur]
    return [{k: normalize(k, v, q) for k, v in row.items()} for row in rows]


def query(logical_query):
    if isinstance(logical_query, dict) and "operation" in logical_query:
        logical_query = (
            Sale if logical_query["operation"] == "sell" else Refund
        ).model_validate(logical_query)
    write = isinstance(logical_query, (Sale, Refund))
    q = logical_query if write else Query.model_validate(logical_query)
    outcome = "error"
    t = time.perf_counter()
    uid = str(uuid.uuid4())
    engine = "postgres"
    reason = "transaction" if write or q.transaction else "projection"
    try:
        with pg() as p:
            if write:
                if isinstance(q, Sale):
                    cur = p.execute(
                        "SELECT sales_operations.record_sale(%s,%s,%s,%s,%s)",
                        (
                            q.store_id,
                            q.product_id,
                            q.terminal_id,
                            q.receipt_no,
                            q.quantity,
                        ),
                    )
                    row = {
                        "unit_price": str(cur.fetchone()[0]),
                        "sale_id": p.execute(
                            "SELECT currval(pg_get_serial_sequence('sales_operations.sale','sale_id'))"
                        ).fetchone()[0],
                    }
                else:
                    row = {
                        "refunded": p.execute(
                            "SELECT bridge.refund(%s)", (q.sale_id,)
                        ).fetchone()[0]
                    }
                outcome = "ok"
                return dict(query_id=uid, engine=engine, reason=reason, rows=[row])
            m = physical_mappings[q.table]
            key = None
            hit = None
            if q.aggregate and not q.transaction:
                reason = "canonical only"
                if m.ch:
                    p.execute("SELECT pg_advisory_xact_lock_shared(80317)")
                    state = p.execute(
                        "SELECT generation FROM bridge.state WHERE name=%s AND checked>clock_timestamp()-%s*interval '1 second'",
                        (q.table, m.sla),
                    ).fetchone()
                    reason = "unverified or stale replica"
                    if state:
                        if ttl > 0:
                            key = (
                                "sales:"
                                + str(state[0])
                                + ":"
                                + hashlib.sha256(
                                    q.model_dump_json().encode()
                                ).hexdigest()
                            )
                            try:
                                hit = cache.get(key)
                            except redis.RedisError:
                                fallback.labels("redis").inc()
                                item = local(key)
                                if item.get("expires", 0) > time.monotonic():
                                    hit = item["data"]
                        if hit is None:
                            sql, args = postgres(q)
                            scan = (
                                sql.split(" FROM ", 1)[1]
                                .split(" GROUP BY ")[0]
                                .split(" ORDER BY ")[0]
                                .split(" LIMIT ")[0]
                            )
                            estimate = p.execute(
                                "EXPLAIN (FORMAT JSON) SELECT * FROM " + scan, args
                            ).fetchone()[0][0]["Plan"]["Plan Rows"]
                            reason = f"estimate={estimate} threshold={threshold}"
                            if estimate >= threshold:
                                engine = "clickhouse"
            if hit is not None:
                engine, reason = "cache", "aggregate TTL hit"
                rows = json.loads(hit)
            else:
                try:
                    rows = execute(q, engine, p)
                except (ClickHouseError, HTTPError, OSError):
                    if engine != "clickhouse":
                        raise
                    fallback.labels("clickhouse").inc()
                    engine, reason, key = "postgres", "ClickHouse unavailable", None
                    rows = execute(q, engine, p)
                if key:
                    data = json.dumps(rows)
                    try:
                        cache.setex(key, ttl, data)
                    except redis.RedisError:
                        local(key).update(data=data, expires=time.monotonic() + ttl)
            outcome = "ok"
            return dict(query_id=uid, engine=engine, reason=reason, rows=rows)
    finally:
        latency.labels(engine, outcome).observe(time.perf_counter() - t)
        log.info(
            json.dumps(
                dict(
                    query_id=uid,
                    engine=engine,
                    outcome=outcome,
                    reason=reason,
                    latency_ms=(time.perf_counter() - t) * 1000,
                )
            )
        )
