"""Runtime credentials are mounted files, never command-line arguments."""

import os
import secrets
from pathlib import Path
from fastapi import HTTPException


def production():
    mode = os.getenv("SALES_MODE", "demo")
    if mode not in ("demo", "production"):
        raise RuntimeError("Unknown SALES_MODE")
    return mode == "production"


def secret(name, default=""):
    if not production():
        return os.getenv(name, default)
    value = (Path("/run/secrets") / name).read_text(encoding="utf-8").strip()
    if not value.isascii() or not value.isprintable() or len(value) < 32:
        raise RuntimeError(f"Invalid secret file: {name}")
    return value


def tokens():
    values = {scope: secret(scope + "_token") for scope in ("read", "write", "monitor")}
    if len(set(values.values())) != len(values):
        raise RuntimeError("Tokens must differ")
    return values


def check(header, scope):
    if production():
        expected = tokens()[scope]
    elif scope == "write":
        expected = os.getenv("SALES_TOKEN")
    else:
        return
    if expected and not secrets.compare_digest(
        (header or "").encode(), ("Bearer " + expected).encode()
    ):
        raise HTTPException(
            401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"}
        )
