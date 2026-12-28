"""Sustained uncached aggregate replay against a fixed PostgreSQL reference."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median, quantiles
from time import monotonic

from app.router import query, ttl
from app.sync import run

from tests.history import FIXTURE, prepare


def exercise(minutes):
    if (
        os.getenv("BENCH_DEMO") != "1"
        or os.getenv("INTERVAL") != "0"
        or ttl != 0
        or not 1 <= minutes <= 240
    ):
        raise ValueError("Requires disposable demo, manual refresh and disabled cache")
    sizes = list(prepare(FIXTURE))
    if sizes != [125751, 2012016]:
        raise ValueError("Unexpected history count")
    run("sync-full")
    aggregate = {
        "table": "sale",
        "filters": [{"field": "store_id", "op": ">", "value": 1000}],
        "aggregate": "sum",
        "field": "amount",
        "group_by": ["store_id", "is_return"],
        "order_by": ["store_id", "is_return"],
    }
    reference = query({**aggregate, "transaction": True})["rows"]
    counts = query({**aggregate, "aggregate": "count", "field": "*"})["rows"]
    if not reference or sum(row["metric"] for row in counts) != sizes[-1]:
        raise ValueError("Unexpected analytical sample")

    def read_until(deadline):
        samples = []
        while monotonic() < deadline:
            start = monotonic()
            result = query(aggregate)
            end = monotonic()
            if result["engine"] != "clickhouse" or result["rows"] != reference:
                raise RuntimeError("Unexpected route or result")
            samples.append((end - start) * 1000)
        return samples

    def summary(values):
        return {
            "queries": len(values),
            "p50_ms": round(median(values), 2),
            "p95_ms": round(quantiles(values, n=100, method="inclusive")[94], 2),
        }

    windows = []
    timings = []
    start = monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i in range(minutes):
            deadline = start + 60 * (i + 1)
            readers = [pool.submit(read_until, deadline) for _ in range(4)]
            # Keep the 120-second freshness check enabled. Readers share the
            # advisory lock with each other and wait during a refresh.
            if i:
                run("sync-inc")
            samples = [v for job in readers for v in job.result()]
            windows.append(summary(samples))
            timings.extend(samples)
            print(windows[-1], flush=True)
    elapsed = monotonic() - start
    run("verify")
    return {
        **summary(timings),
        "duration_s": round(elapsed, 2),
        "rows": sizes[-1],
        "queries_per_s": round(len(timings) / elapsed, 2),
        "groups": len(reference),
        "minutes": minutes,
        "windows": windows,
    }


if __name__ == "__main__":
    report = exercise(int(os.environ["SOAK_MINUTES"]))
    Path("docs/analytics-soak.json").write_text(json.dumps(report, indent=2) + "\n")
