"""Host-side driver. Only target this run's disposable Compose project."""

import json
import os
import subprocess
import uuid
from pathlib import Path

if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    dc = ["docker", "compose", "-p", "sales-ha-" + uuid.uuid4().hex[:12]]

    def compose(*args):
        subprocess.run([*dc, *args], check=True, timeout=360)

    try:
        compose("up", "--build", "-d")
        report = None
        with subprocess.Popen(
            [
                *dc,
                "exec",
                "-T",
                "-e",
                "SOAK_MINUTES=" + os.getenv("SOAK_MINUTES", "0"),
                "client",
                "python",
                "-u",
                "-m",
                "ha.load",
            ],
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as proc:
            for line in proc.stdout:
                print(line, end="", flush=True)
                if line.startswith("CONTROL "):
                    _, action, service = line.split()
                    assert action in {"kill", "start"}
                    assert service in {"pg1", "pg2", "pg3", "api1"}
                    compose(action, service)
                    proc.stdin.write("done\n")
                    proc.stdin.flush()
                elif line.startswith("REPORT "):
                    report = json.loads(line[7:])
        if proc.returncode or not report:
            raise RuntimeError("Cluster test failed")
        Path("results.json").write_text(json.dumps(report, indent=2) + "\n")
    except Exception:
        compose("logs", "--tail", "30")
        raise
    finally:
        compose("down", "-v")
