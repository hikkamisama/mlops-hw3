"""Manage just the local loopback worker with graceful shutdown."""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PID = Path(".cache/worker.pid")


def stop():
    if not PID.exists():
        return
    pid = int(PID.read_text())

    def alive():
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True
        )
        return "uvicorn nimbus.api:app" in result.stdout and "55330" in result.stdout

    if alive():
        os.kill(pid, 15)
        for _ in range(400):
            if not alive():
                break
            time.sleep(0.1)
        else:
            raise SystemExit("Worker is still draining")
    PID.unlink(missing_ok=True)


stop()
if sys.argv[1] == "start":
    with Path(".cache/agent.log").open("ab") as log:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "nimbus.api:app",
                "--host",
                "127.0.0.1",
                "--port",
                "55330",
                "--no-access-log",
            ],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
        )
    PID.write_text(str(proc.pid))
    for _ in range(100):
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(
                "http://127.0.0.1:55330/health", timeout=2
            ) as res:
                info = json.load(res)
                print(
                    f"Агент запущен · CONFIG={info['config']} · модель {info['model']}"
                )
                print("Документация API — http://127.0.0.1:55330/docs")
                if not info["domain"]["seeded"] or not info["documents"]:
                    print("Для загрузки учебных данных выполните make seed.")
                break
        except OSError:
            time.sleep(0.2)
    if proc.poll() is not None or _ == 99:
        raise SystemExit("Check .cache/agent.log")
