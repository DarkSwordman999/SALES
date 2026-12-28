from .security import production
import os
from .db import pg, ch
from .registry import facts


def checks(m):
    return "count(*),coalesce(sum(quantity),0)" + (
        ",coalesce(sum(amount),0)" if "amount" in m.fields else ""
    )


def verify(p, c, m, expected=None):
    src = expected or p.execute(f"SELECT {checks(m)} FROM {m.pg}").fetchone()
    dst = c.query(f"SELECT {checks(m)} FROM {m.ch} FINAL WHERE _is_deleted=0").first_row
    if src != dst:
        raise ValueError(f"{m.ch}: PostgreSQL {src}, ClickHouse {dst}")
    return src


def load(c, m, source, mark):
    if production():
        # Stream staged rows. No PostgreSQL credentials in ClickHouse SQL or logs.
        columns = list(m.fields) + ["_version", "_is_deleted"]
        with pg() as p, p.cursor(name="sales_batch") as cursor:
            cursor.execute(f"SELECT {','.join(columns)} FROM bridge.{source}")
            while chunk := cursor.fetchmany(25000):
                c.insert(m.ch, chunk, column_names=columns)
        return
    args = [
        os.getenv("PGHOST", "postgres") + ":" + os.getenv("PGPORT", "5432"),
        os.getenv("PGDATABASE", "sales"),
        source,
        os.getenv("BRIDGE_READER", os.getenv("PGUSER", "postgres")),
        os.getenv("BRIDGE_READER_PASSWORD", os.getenv("PGPASSWORD", "demo")),
        "bridge",
    ]
    params = {f"a{i}": v for i, v in enumerate(args)}
    call = ",".join(f"%({k})s" for k in params)
    fields = ",".join(m.fields)
    c.command(
        f"""INSERT INTO {m.ch} SELECT {fields},_version,_is_deleted
        FROM postgresql({call}) WHERE _version > {int(mark)}""",
        parameters=params,
    )


def stage(mode):
    # The outbox and the batch are read from exactly the same MVCC snapshot.
    with pg() as p:
        p.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        stamp = p.execute("SELECT transaction_timestamp()").fetchone()[0]
        ready = dict(
            p.execute("SELECT name,mark FROM bridge.state WHERE checked IS NOT NULL")
        )
        full = mode == "sync-full" or not facts.keys() <= ready.keys()
        batch = {}
        for name, m in facts.items():
            totals = p.execute(f"SELECT {checks(m)} FROM {m.pg}").fetchone()
            rows = 0
            mark = ready.get(name, 0)
            if mode != "verify":
                source = (
                    m.pg
                    if full
                    else f"bridge.delta_{name} d JOIN bridge.pending q ON d._version=q.revision"
                )
                p.execute(f"DROP TABLE IF EXISTS bridge.batch_{name}")
                p.execute(
                    f"CREATE UNLOGGED TABLE bridge.batch_{name} AS SELECT * FROM {source}"
                )
                if os.getenv("BRIDGE_READER"):
                    from psycopg import sql

                    reader = sql.Identifier(os.environ["BRIDGE_READER"])
                    p.execute(
                        sql.SQL("GRANT USAGE ON SCHEMA bridge TO {}").format(reader)
                    )
                    p.execute(
                        sql.SQL("GRANT SELECT ON bridge.{} TO {}").format(
                            sql.Identifier("batch_" + name), reader
                        )
                    )
                rows, high = p.execute(
                    f"SELECT count(*),max(_version) FROM bridge.batch_{name}"
                ).fetchone()
                mark = max(mark, high or 0)
            batch[name] = (totals, rows, mark)
        if mode != "verify":
            # A crash after commit leaves both replicas invalid. Next run rebuilds.
            p.execute("UPDATE bridge.state SET checked=NULL")
            p.execute("DELETE FROM bridge.pending")
            for name in facts:
                p.execute(f"DELETE FROM bridge.deleted_{name}")
        return stamp, full, batch


def run(mode="sync-inc"):
    import logging

    if mode not in ("sync-inc", "sync-full", "verify"):
        raise ValueError("Invalid mode")
    results = {}
    with pg() as p:
        p.autocommit = True
        p.execute("SELECT pg_advisory_lock(80317)")
        ids = {
            name: p.execute(
                "INSERT INTO bridge.sync_runs(table_name,status) VALUES(%s,'running') RETURNING id",
                (name,),
            ).fetchone()[0]
            for name in facts
        }
        status = "failed"
        detail = mode
        try:
            with ch() as c:
                stamp, full, batch = stage(mode)
                for name, m in facts.items():
                    expected, rows, mark = batch[name]
                    if mode != "verify":
                        if full:
                            c.command(f"TRUNCATE TABLE {m.ch}")
                        if rows:
                            load(c, m, "batch_" + name, 0)
                    results[name] = dict(rows=rows, totals=verify(p, c, m, expected))
                if mode != "verify":
                    with p.transaction():
                        for name, (_, _, mark) in batch.items():
                            p.execute(
                                """INSERT INTO bridge.state VALUES(%s,%s,%s,gen_random_uuid())
                            ON CONFLICT(name) DO UPDATE SET mark=excluded.mark,checked=excluded.checked,generation=excluded.generation""",
                                (name, mark, stamp),
                            )
                            p.execute(f"DROP TABLE bridge.batch_{name}")
            status = "ok"
        except Exception as e:
            detail = str(e) if isinstance(e, ValueError) else type(e).__name__
            logging.error("sync %s", detail)
            p.execute("UPDATE bridge.state SET checked=NULL")
            raise
        finally:
            for name, rid in ids.items():
                p.execute(
                    "UPDATE bridge.sync_runs SET rows=%s,status=%s,detail=%s,finished_at=clock_timestamp() WHERE id=%s",
                    (results.get(name, {}).get("rows", 0), status, detail, rid),
                )
    return results
