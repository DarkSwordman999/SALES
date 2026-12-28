from .security import production, tokens, check
from fastapi import Header, Response
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from .metrics import age, pending
from clickhouse_connect.driver.exceptions import ClickHouseError
from urllib3.exceptions import HTTPError
from contextlib import asynccontextmanager
from typing import Literal
import os, logging
from fastapi import FastAPI
from apscheduler.schedulers.background import BackgroundScheduler
from .db import pg, ch
from .router import query, Query, Sale, Refund
from fastapi import HTTPException
from psycopg import IntegrityError, errors
from .sync import run

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app):
    scheduler = BackgroundScheduler()
    interval = int(os.getenv("INTERVAL", "60"))
    if production():
        tokens()
    elif interval > 0:
        scheduler.add_job(run, "interval", seconds=interval, max_instances=1)
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown()


app = FastAPI(
    lifespan=lifespan,
    docs_url=None if production() else "/docs",
    redoc_url=None if production() else "/redoc",
    openapi_url=None if production() else "/openapi.json",
)


def authorize(header):
    check(header, "write")


async def unavailable(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Storage unavailable"})


for error in (OperationalError, ClickHouseError, HTTPError):
    app.add_exception_handler(error, unavailable)


@app.get("/metrics")
def metrics(authorization: str | None = Header(None)):
    check(authorization, "monitor")
    with pg() as p:
        pending.set(p.execute("SELECT count(*) FROM bridge.pending").fetchone()[0])
        for entity in ("sale", "stock"):
            stamp = p.execute(
                "SELECT extract(epoch from (now()-checked)) FROM bridge.state WHERE name=%s",
                (entity,),
            ).fetchone()
            age.labels(entity).set(
                float(stamp[0]) if stamp and stamp[0] is not None else -1
            )
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/query")
def dispatch(q: Query | Sale | Refund, authorization: str | None = Header(None)):
    check(authorization, "write" if isinstance(q, (Sale, Refund)) else "read")
    try:
        return query(q)
    except (IntegrityError, errors.RaiseException) as e:
        raise HTTPException(409, "Receipt conflict or insufficient stock") from e


@app.post("/sync")
def sync(
    mode: Literal["sync-full", "sync-inc", "verify"] = "sync-inc",
    authorization: str | None = Header(None),
):
    if production():
        raise HTTPException(404)
    authorize(authorization)
    return run(mode)


@app.get("/live")
def live():
    return {"ok": True}


@app.get("/ready")
def ready():
    with pg() as p:
        p.execute("SELECT 1 FROM bridge.state LIMIT 1")
    return {"ok": True}


@app.get("/health")
def health():
    with pg() as p, ch() as c:
        p.execute("SELECT 1")
        c.command("SELECT 1")
    return {"ok": True}
