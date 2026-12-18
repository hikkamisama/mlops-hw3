import asyncio
import json
import re
import time
import uuid

import anyio
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from .agent.turn import Turn
from .observability import tracing
from .providers.openrouter import Stop, ms
from .settings import KEY, LIMITS, TOKENS, digest, dumps
from .storage import dialog


def event(name, data):
    return f"event: {name}\ndata: {dumps(data)}\n\n"


def scrub(data, provider_key):
    text = dumps(data)
    for secret in [KEY, provider_key, *TOKENS.values()]:
        if secret and len(secret) > 6:
            text = text.replace(secret, "[secret]")
    return re.sub(r"(?i)(?:Bearer |OAuth |y0_|sk-)[a-zA-Z0-9._-]{8,}", "[secret]", text)


class ManagedStream(StreamingResponse):
    """Own the connection even if the client drops before reading the first byte."""

    def __init__(self, body, cleanup):
        super().__init__(
            body,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )
        self.cleanup = cleanup

    async def __call__(self, *args):
        try:
            await super().__call__(*args)
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await self.body_iterator.aclose()
                finally:
                    await self.cleanup()


async def run(s, space, fault, body, owner, confirming):
    config = s.config
    start = time.monotonic()
    db = await s.pool.acquire(timeout=4)
    rid = uuid.uuid4().hex
    fp = digest(body.model_dump_json().encode())
    trace = dict(
        id=rid,
        config=config,
        version=s.version,
        tools=[],
        llm=[],
        state="running",
        answer="",
        ttft=None,
    )
    try:
        # One connection holds both locks until the stream ends. Pool reset releases them.
        for lock in [("session", body.session), ("key", body.idempotency_key)]:
            if not await db.fetchval(
                "select pg_try_advisory_lock(hashtextextended($1,0))",
                dumps([space, owner, lock]),
            ):
                raise HTTPException(409, "busy")
        old = await db.fetchrow(
            "select * from requests where space=$1 and owner=$2 and idem=$3",
            space,
            owner,
            body.idempotency_key,
        )
        if old:
            if old["fingerprint"] != fp:
                raise HTTPException(409, "key_conflict")
            if old["trace"]:
                cached = json.loads(old["trace"])
                if cached["state"] == "completed" or not confirming:
                    await s.pool.release(db)
                    return StreamingResponse(
                        iter(
                            [
                                event("start", {"id": old["id"], "replay": True}),
                                event("text", cached["answer"]),
                                event("end", cached),
                            ]
                        ),
                        media_type="text/event-stream",
                    )
            if not confirming:
                raise HTTPException(409, "interrupted_use_new_key")
            rid = trace["id"] = old["id"]
            trace["previous"] = json.loads(old["trace"]) if old["trace"] else None
            await db.execute(
                "update requests set state='running',trace=null,config=$1 where id=$2",
                config,
                rid,
            )
        else:
            await db.execute(
                "insert into requests(id,space,owner,session,idem,fingerprint,state,config) values($1,$2,$3,$4,$5,$6,'running',$7)",
                rid,
                space,
                owner,
                body.session,
                body.idempotency_key,
                fp,
                config,
            )
    except BaseException:
        await s.pool.release(db)
        raise
    root = tracing.start(
        "agent.confirm" if confirming else "agent.message",
        request_id=rid,
        config=config,
        model=s.llm.model,
        code=s.version["code"],
    )
    trace["otel_trace_id"] = f"{root.get_span_context().trace_id:032x}"
    turn = Turn(s, db, space, owner, body, trace, root, fault)
    finished = False

    async def save(state):
        nonlocal finished
        tick = time.monotonic()
        with tracing.stage("postgres.persist", root):
            async with db.transaction():
                if state == "completed":
                    await dialog.commit(
                        db, turn.keys, body, trace, turn.draft, turn.epoch
                    )
                trace.update(state=state, ms=ms(start), persist_ms=ms(tick))
                await db.execute(
                    "update requests set state=$2, trace=$3 where id=$1",
                    rid,
                    state,
                    scrub(trace, s.llm.key),
                )
        finished = True

    async def cleanup():
        try:
            if not finished:
                await save("cancelled")
        finally:
            tracing.finish(
                root, trace["state"], ttft_ms=trace["ttft"], error=trace.get("error")
            )
            await s.pool.release(db)

    async def stream():
        yield event("start", {"id": rid, "config": config})
        try:
            async with asyncio.timeout_at(start + LIMITS["deadline"]), s.slots:
                transfer = None
                source = turn.confirm() if confirming else turn.answer()
                try:
                    async for part in source:
                        if part.strip() and trace["ttft"] is None:
                            trace["ttft"] = ms(start)
                            transfer = tracing.start("sse.text", root)
                            root.add_event("first_text")
                        trace["answer"] += part
                        yield event("text", part)
                finally:
                    if transfer:
                        tracing.finish(transfer, "ok", chars=len(trace["answer"]))
                    await source.aclose()
            await save("completed")
        except Exception as exc:
            trace["error"] = (
                str(exc)
                if isinstance(exc, Stop)
                else "invalid_command"
                if isinstance(exc, ValidationError)
                else type(exc).__name__
            )
            await save(
                "limited"
                if trace["error"].startswith("limit") or isinstance(exc, TimeoutError)
                else "error"
            )
        yield event("end", json.loads(scrub(trace, s.llm.key)))

    return ManagedStream(stream(), cleanup)
