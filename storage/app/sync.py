import os
from .db import pg, ch
from .registry import facts


def checks(m):
    return "count(*),coalesce(sum(quantity),0)" + (
        ",coalesce(sum(amount),0)" if "amount" in m.fields else ""
    )


def verify(p, c, m):
    src = p.execute(f"SELECT {checks(m)} FROM {m.pg}").fetchone()
    dst = c.query(f"SELECT {checks(m)} FROM {m.ch} FINAL WHERE _is_deleted=0").first_row
    if src != dst:
        raise ValueError(f"{m.ch}: PostgreSQL {src}, ClickHouse {dst}")
    return src


def load(c, m, source, mark):
    args = [
        os.getenv("PGHOST", "postgres") + ":" + os.getenv("PGPORT", "5432"),
        os.getenv("PGDATABASE", "sales"),
        source,
        os.getenv("PGUSER", "postgres"),
        os.getenv("PGPASSWORD", "demo"),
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


def run(mode="sync-inc"):
    import logging

    results = {}
    with pg() as p, ch() as c:
        p.execute("SELECT pg_advisory_xact_lock(80317)")
        p.execute(
            'LOCK TABLE sales_operations.stock,sales_operations.sale,public."МАГАЗИН",public."ТОВАР" IN SHARE MODE'
        )
        with pg() as reset:
            if mode != "verify":
                reset.execute("UPDATE bridge.state SET checked=NULL")
        for name, m in facts.items():
            with pg() as log:
                rid = log.execute(
                    "INSERT INTO bridge.sync_runs(table_name,status) VALUES(%s,'running') RETURNING id",
                    (name,),
                ).fetchone()[0]
            rows = 0
            status = "failed"
            detail = mode
            try:
                state = p.execute(
                    "SELECT mark FROM bridge.state WHERE name=%s", (name,)
                ).fetchone()
                if mode != "verify":
                    full = mode == "sync-full" or not state
                    mark = 0 if full else state[0]
                    source = name if full else "delta_" + name
                    rows, high = p.execute(
                        f"SELECT count(*),max(_version) FROM bridge.{source} WHERE _version>%s",
                        (mark,),
                    ).fetchone()
                    if full:
                        c.command(f"TRUNCATE TABLE {m.ch}")
                        high = p.execute(
                            f"SELECT max(_version) FROM bridge.delta_{name}"
                        ).fetchone()[0]
                    if rows:
                        load(c, m, source, mark)
                    p.execute(
                        """INSERT INTO bridge.state VALUES(%s,%s,clock_timestamp(),gen_random_uuid())
                     ON CONFLICT(name) DO UPDATE SET mark=excluded.mark,checked=excluded.checked,generation=excluded.generation""",
                        (name, high or mark),
                    )
                results[name] = dict(rows=rows, totals=verify(p, c, m))
                status = "ok"
            except Exception as e:
                detail = str(e) if isinstance(e, ValueError) else type(e).__name__
                logging.error("sync %s %s", name, detail)
                if mode == "verify":
                    with pg() as reset:
                        reset.execute(
                            "UPDATE bridge.state SET checked=NULL WHERE name=%s",
                            (name,),
                        )
                raise
            finally:
                with pg() as log:
                    log.execute(
                        "UPDATE bridge.sync_runs SET rows=%s,status=%s,detail=%s,finished_at=clock_timestamp() WHERE id=%s",
                        (rows, status, detail, rid),
                    )
    return results
