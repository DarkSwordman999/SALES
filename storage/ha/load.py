"""Run inside the isolated client container. One attempt per receipt."""

import collections
import concurrent.futures
import itertools
import json
import math
import os
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.db import init, pg
from app.sync import run
from psycopg import OperationalError


def topology(expected):
    with pg() as db:
        db.execute("SET statement_timeout = '4s'")
        rows = db.execute(
            "SELECT application_name, sync_state FROM pg_stat_replication "
            "WHERE state='streaming'"
        ).fetchall()
        address = db.execute("SELECT host(inet_server_addr())").fetchone()[0]
        if len(rows) == expected and any(s == "sync" for _, s in rows):
            for node in ("pg1", "pg2", "pg3"):
                try:
                    if socket.gethostbyname(node) == address:
                        return node
                except socket.gaierror:
                    # Docker DNS drops the stopped primary during the drill.
                    continue


def wait_cluster(expected):
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        try:
            name = topology(expected)
            if name in {"pg1", "pg2", "pg3"}:
                return name
        except (OperationalError, OSError) as exc:
            print("Waiting for primary:", type(exc).__name__, flush=True)
        time.sleep(2)
    raise RuntimeError("Missing primary or streaming synchronous standby")


def wait_apis():
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        backends = set()
        try:
            for _ in range(4):
                with urllib.request.urlopen(
                    "http://postgres:8080/ready", timeout=3
                ) as r:
                    backends.add(r.headers["X-Backend"])
            if backends == {"api1", "api2"}:
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError("Both API backends must serve traffic through HAProxy")


def signal(action, name):
    print("CONTROL", action, name, flush=True)
    if input() != "done":
        raise RuntimeError("Fault injection failed")


def sell(i):
    payload = {
        "operation": "sell",
        "store_id": 1,
        "product_id": 1,
        "terminal_id": "failover",
        "receipt_no": str(i),
        "quantity": 1,
    }
    start = time.monotonic()
    try:
        req = urllib.request.Request(
            "http://postgres:8080/query",
            json.dumps(payload).encode(),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            sale_id = json.load(response)["rows"][0]["sale_id"]
            backend = response.headers["X-Backend"]
        status = "ok"
    except urllib.error.HTTPError as error:
        if error.code not in (502, 503, 504):
            raise
        status, backend, sale_id = str(error.code), None, None
    except (OSError, urllib.error.URLError) as error:
        status, backend, sale_id = type(error).__name__, None, None
    end = time.monotonic()
    time.sleep(0.04)
    return str(i), sale_id, backend, status, end, (end - start) * 1000


def phase(seconds, fault=None, *, soak=False):
    start = time.monotonic()
    records = []

    def worker():
        while time.monotonic() - start < seconds:
            records.append(sell(next(numbers)))

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        tasks = [pool.submit(worker) for _ in range(4)]
        if fault:
            time.sleep(2)
            cut = time.monotonic()
            signal("kill", fault)
            resumed = time.monotonic()
        for task in tasks:
            task.result()
    duration = time.monotonic() - start
    ok = [r for r in records if r[3] == "ok"]
    assert ok
    latencies = sorted(r[5] for r in ok)
    stats = {
        "duration_s": round(duration, 3),
        "attempts": len(records),
        "confirmed": len(ok),
        "errors": dict(collections.Counter(r[3] for r in records if r[3] != "ok")),
        "confirmed_per_s": round(len(ok) / duration, 2),
        "p95_ms": round(latencies[math.ceil(0.95 * len(ok)) - 1], 2),
        "backends": sorted({r[2] for r in ok}),
    }
    if fault:
        before = max(r[4] for r in ok if r[4] < cut)
        after = min(r[4] for r in ok if r[4] - r[5] / 1000 >= resumed)
        stats["gap_s"] = round(after - before, 3)
    elif not soak:
        assert len(ok) == len(records)
    confirmed.update({r[0]: r[1] for r in ok})
    print(json.dumps(stats), flush=True)
    return stats


def audit():
    with pg() as db:
        actual = dict(
            db.execute(
                "SELECT receipt_no, sale_id FROM sales_operations.sale "
                "WHERE terminal_id='failover'"
            ).fetchall()
        )
        stock = db.execute("SELECT on_hand FROM sales_operations.stock").fetchone()[0]
        assert confirmed.items() <= actual.items(), (
            "Missing or changed acknowledged sale"
        )
        assert stock == initial_stock - len(actual), "Incorrect stock"
        return len(actual)


numbers = itertools.count()
confirmed = {}

minutes = int(os.getenv("SOAK_MINUTES", "0"))
if not 0 <= minutes <= 240:
    raise ValueError("Invalid duration")
initial_stock = 100000 + minutes * 6000
old = wait_cluster(2)
with pg() as db:
    db.autocommit = True
    for script in sorted(Path("demo").glob("*.sql")):
        db.execute(script.read_text())
    db.execute("UPDATE sales_operations.stock SET on_hand=%s", (initial_stock,))
init()
run("sync-full")
wait_apis()
if minutes:
    windows = []
    for minute in range(minutes):
        sample = phase(60, soak=True)
        windows.append(sample)
        if sample["backends"] != ["api1", "api2"]:
            raise RuntimeError("Missing API in minute " + str(minute + 1))
    assert wait_cluster(2) == old
    written = audit()
    run("sync-inc")
    run("verify")
    attempts = sum(w["attempts"] for w in windows)
    report = {
        "minutes": minutes,
        "windows": windows,
        "attempts": attempts,
        "confirmed": len(confirmed),
        "committed": written,
        "initial_stock": initial_stock,
        "final_stock": initial_stock - written,
        "duration_s": round(sum(w["duration_s"] for w in windows), 3),
    }
    print("REPORT", json.dumps(report), flush=True)
    if attempts != len(confirmed) or written != attempts:
        raise RuntimeError("Soak test had failed or ambiguous sales")
    raise SystemExit(0)

baseline = phase(10)
assert baseline["backends"] == ["api1", "api2"]
api = phase(10, "api1")
db_test = phase(60, old)
new = wait_cluster(1)
assert new != old and db_test["backends"] == ["api2"]
total = audit()
run("sync-inc")
run("verify")
signal("start", old)
assert wait_cluster(2) == new
signal("start", "api1")
wait_apis()
rejoined = phase(10)
assert rejoined["backends"] == ["api1", "api2"]
total = audit()
run("sync-inc")
run("verify")
print(
    "REPORT",
    json.dumps(
        {
            "primary_before": old,
            "primary_after": new,
            "baseline": baseline,
            "api_loss": api,
            "primary_loss": db_test,
            "recovered": rejoined,
            "acknowledged": len(confirmed),
            "committed": total,
            "uncertain_commits": total - len(confirmed),
            "missing": 0,
            "stock": 100000 - total,
        }
    ),
    flush=True,
)
