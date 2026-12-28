from .security import production, secret
import os
from pathlib import Path
import psycopg
import clickhouse_connect
from migrations.ch import ddl
from .registry import facts


def pg():
    return psycopg.connect(
        connect_timeout=4,
        host=os.getenv("PGHOST", "postgres"),
        port=os.getenv("PGPORT", "5432"),
        dbname=os.getenv("PGDATABASE", "sales"),
        user=os.getenv("PGUSER", "postgres"),
        password=secret("PGPASSWORD", "demo"),
        options="-c timezone=UTC",
    )


def ch():
    return clickhouse_connect.get_client(
        host=os.getenv("CH_HOST", "clickhouse"),
        username=os.getenv("CH_USER", "sales"),
        password=secret("CH_PASSWORD", "demo"),
        connect_timeout=3,
        send_receive_timeout=90,
        autogenerate_session_id=False,
    )


def init():
    if production():
        raise RuntimeError("Use the migration job")
    with pg() as p:
        p.execute(Path("migrations/pg.sql").read_text(encoding="utf8"))
    with ch() as c:
        for m in facts.values():
            c.command(ddl(m))
