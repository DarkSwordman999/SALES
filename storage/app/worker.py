"""Single purpose process for production. Advisory locks serialize recovery."""

import logging, os, time
from pathlib import Path
from .sync import run


def main():
    interval = int(os.getenv("INTERVAL", "60"))
    if not 5 <= interval <= 3600:
        raise ValueError("Invalid sync interval")
    while True:
        try:
            run()
            Path("/tmp/last-success").touch()
        except Exception as exc:
            logging.error("sync failed: %s", type(exc).__name__)
        time.sleep(interval)


if __name__ == "__main__":
    main()
