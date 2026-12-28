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
    if interval > 0:
        scheduler.add_job(run, "interval", seconds=interval, max_instances=1)
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown()


app = FastAPI(lifespan=lifespan)


@app.post("/query")
def dispatch(q: Query | Sale | Refund):
    try:
        return query(q)
    except (IntegrityError, errors.RaiseException) as e:
        raise HTTPException(409, "Receipt conflict or insufficient stock") from e


@app.post("/sync")
def sync(mode: Literal["sync-full", "sync-inc", "verify"] = "sync-inc"):
    return run(mode)


@app.get("/health")
def health():
    with pg() as p, ch() as c:
        p.execute("SELECT 1")
        c.command("SELECT 1")
    return {"ok": True}
