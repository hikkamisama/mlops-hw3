import asyncio
import json
import os
from contextlib import asynccontextmanager

import asyncpg
import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse

from .contracts import Confirmation, Memory, Message, Slug
from .providers.openrouter import OpenRouter
from .settings import (
    CONFIG,
    DOMAIN,
    DSN,
    KEY,
    LIMITS,
    ROOT,
    authenticate,
    versions,
)
from .storage.memory import update
from .streaming import run


def user(request: Request):
    return authenticate(request.headers.get("authorization", ""))


def create(config="baseline", space="main", transport=None, fault=None):
    if fault and not space.startswith("test_"):
        raise ValueError("isolated faults only")

    @asynccontextmanager
    async def lifespan(app):
        s = app.state
        s.config = config
        s.version = versions()
        s.llm = OpenRouter(CONFIG["models"][config], transport)
        s.slots = asyncio.Semaphore(LIMITS["parallel"])
        async with (
            asyncpg.create_pool(
                DSN, min_size=1, max_size=14, command_timeout=8
            ) as s.pool,
            httpx.AsyncClient(
                base_url=DOMAIN, headers={"x-key": KEY}, timeout=LIMITS["http_timeout"]
            ) as s.domain,
        ):
            async with s.pool.acquire() as db, db.transaction():
                await db.execute("select pg_advisory_xact_lock(335572)")
                await db.execute((ROOT / "nimbus/storage/schema.sql").read_text())
            try:
                yield
            finally:
                await s.llm.client.aclose()

    api = FastAPI(lifespan=lifespan)
    s = api.state

    @api.get("/health")
    async def health():
        count = await s.pool.fetchval("select count(*) from chunks where corpus='main'")
        info = (await s.domain.get("/health")).raise_for_status().json()
        return dict(
            config=config,
            version=s.version,
            documents=count,
            postgres=await s.pool.fetchval("show server_version"),
            pgvector=await s.pool.fetchval(
                "select extversion from pg_extension where extname='vector'"
            ),
            domain=info,
            model=s.llm.model,
            token_configured=bool(s.llm.key),
        )

    @api.put("/memory/{name}")
    @api.delete("/memory/{name}")
    async def memory(
        request: Request, name: Slug, body: Memory | None = None, owner=Depends(user)
    ):
        if request.method == "PUT" and not body:
            raise HTTPException(422)
        value = body.value if request.method == "PUT" else None
        async with s.pool.acquire() as db:
            return await update(
                db,
                space,
                owner,
                name,
                value,
                stale=fault == "stale_vector_memory" and value is None,
            )

    @api.get("/history/{session}")
    async def history(session: Slug, owner=Depends(user)):
        return [
            dict(x)
            for x in await s.pool.fetch(
                "select question,answer from turns where space=$1 and owner=$2 and session=$3 order by created",
                space,
                owner,
                session,
            )
        ]

    @api.get("/traces/{rid}")
    async def get_trace(rid: Slug, owner=Depends(user)):
        row = await s.pool.fetchrow(
            "select state,trace from requests where space=$1 and owner=$2 and id=$3",
            space,
            owner,
            rid,
        )
        if not row:
            raise HTTPException(404)
        return json.loads(row["trace"]) if row["trace"] else dict(state=row["state"])

    @api.get("/traces", response_class=HTMLResponse)
    async def viewer():
        return (ROOT / "nimbus/observability/viewer.html").read_text()

    @api.get("/requests")
    async def recent(owner=Depends(user)):
        return [
            dict(r)
            for r in await s.pool.fetch(
                "select id,session,state,created,config from requests where space=$1 and owner=$2 order by created desc limit 50",
                space,
                owner,
            )
        ]

    @api.post("/messages")
    async def message(body: Message, owner=Depends(user)):
        return await run(s, space, fault, body, owner, False)

    @api.post("/confirm")
    async def confirm(body: Confirmation, owner=Depends(user)):
        return await run(s, space, fault, body, owner, True)

    return api


app = create(os.getenv("CONFIG", "baseline"))
