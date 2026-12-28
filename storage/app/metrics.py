from prometheus_client import Histogram, Counter, Gauge

latency = Histogram(
    "sales_request_seconds", "Logical query duration", ["engine", "outcome"]
)
fallback = Counter("sales_fallback_total", "Dependency failure", ["service"])
age = Gauge(
    "sales_snapshot_age_seconds",
    "Age of last successful snapshot, -1 if invalid",
    ["entity"],
)
pending = Gauge("sales_pending_changes", "Committed changes awaiting replication")
