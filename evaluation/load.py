import asyncio
import json
import math
import socket
import time
import uuid

import httpx
import uvicorn

from nimbus.api import create
from nimbus.settings import dumps

from .scenarios import cases, headers


def percentile(values, q):
    return sorted(values)[math.ceil(len(values) * q) - 1] if values else None


async def load(args, out):
    questions = [cases("dev")[i]["steps"][0]["text"] for i in [0, 1, 6, 7, 9]]

    app = create(args.config, "test_" + uuid.uuid4().hex)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    serve = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:
        if serve.done():
            await serve
        await asyncio.sleep(0.05)
    sem = asyncio.Semaphore(args.concurrency)
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:" + str(sock.getsockname()[1]), timeout=45
    ) as c:

        async def send(i):
            async with sem:
                t = time.monotonic()
                row = dict(
                    i=i, warmup=i < 0, ttft=None, question=questions[i % 5], ok=False
                )
                try:
                    async with c.stream(
                        "POST",
                        "/messages",
                        headers=headers("alice"),
                        json=dict(
                            session="load" + str(i),
                            idempotency_key=str(i),
                            text=row["question"],
                        ),
                    ) as res:
                        res.raise_for_status()
                        async for line in res.aiter_lines():
                            if line.startswith("event: "):
                                typ = line[7:]
                            if not line.startswith("data: "):
                                continue
                            data = json.loads(line[6:])
                            if typ == "text" and data.strip() and row["ttft"] is None:
                                row["ttft"] = round((time.monotonic() - t) * 1000, 2)
                            if typ == "end":
                                row.update(trace=data, ok=data["state"] == "completed")
                except httpx.HTTPError as e:
                    row["error"] = type(e).__name__
                row["ms"] = round((time.monotonic() - t) * 1000, 2)
                with (out / "raw.jsonl").open("a") as f:
                    print(dumps(row), file=f)
                return row

        try:
            await send(-1)
            t = time.monotonic()
            rows = await asyncio.gather(*(send(i) for i in range(30)))
            elapsed = time.monotonic() - t
            summary = dict(
                config=args.config,
                parallel=args.concurrency,
                elapsed=elapsed,
                rps=len(rows) / elapsed,
                success=sum(r["ok"] for r in rows),
            )
            for field in ("ttft", "ms"):
                summary[field] = [
                    percentile([r[field] for r in rows if r[field] is not None], q)
                    for q in (0.5, 0.95)
                ]
            print(summary, flush=True)
            (out / "summary.json").write_text(dumps(summary))
        finally:
            server.should_exit = True
            await serve
