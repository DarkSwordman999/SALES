"""Initialize a dedicated cluster. Run only from the one-shot deployment job."""

from pathlib import Path
import hashlib
from psycopg import sql
from .security import production, secret
from .db import pg, ch
from .registry import facts
from migrations.ch import ddl


def apply():
    if not production():
        raise RuntimeError("Production job only")
    with pg() as p:
        p.execute("SELECT pg_advisory_xact_lock(80317)")
        for role in ("sales_owner", "sales_sync", "sales_api"):
            if not p.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)
            ).fetchone():
                p.execute(
                    sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role))
                )
            if role != "sales_owner":
                p.execute(
                    sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(secret("pg_" + role[6:]))
                    )
                )
        p.execute("GRANT CREATE ON DATABASE sales TO sales_owner")
        p.execute("GRANT CREATE ON SCHEMA public TO sales_owner")
        p.execute("SET LOCAL ROLE sales_owner")
        p.execute(Path("deploy/catalog.sql").read_text())
        if not p.execute("SELECT to_regclass('sales_operations.sale')").fetchone()[0]:
            body = Path("deploy/operations.sql").read_text().strip()
            if not body.startswith("BEGIN;") or not body.endswith("COMMIT;"):
                raise ValueError("Unexpected transaction")
            p.execute(body[6:-7])
        p.execute(Path("migrations/pg.sql").read_text())
        p.execute("RESET ROLE")
        p.execute(Path("deploy/access.sql").read_text())
    with ch() as c:
        for m in facts.values():
            c.command(ddl(m))
        for role in ("api", "sync"):
            digest = hashlib.sha256(secret("ch_" + role).encode()).hexdigest()
            c.command(
                f"CREATE USER IF NOT EXISTS sales_{role} IDENTIFIED WITH sha256_hash BY '{digest}'"
            )
            c.command(
                f"ALTER USER sales_{role} IDENTIFIED WITH sha256_hash BY '{digest}'"
            )
            for m in facts.values():
                permissions = "SELECT" if role == "api" else "SELECT,INSERT,TRUNCATE"
                c.command(f"GRANT {permissions} ON default.{m.ch} TO sales_{role}")


if __name__ == "__main__":
    apply()
