import argparse
from .db import init
from .sync import run

parser = argparse.ArgumentParser()
parser.add_argument(
    "command", choices=["init-db", "sync-full", "sync-inc", "verify", "benchmark"]
)
cmd = parser.parse_args().command
if cmd == "init-db":
    init()
elif cmd == "benchmark":
    from .benchmark import benchmark

    benchmark()
else:
    print(run(cmd))
