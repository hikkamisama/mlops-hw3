"""Private service. Agent authentication and end-user authorization are independent."""

import json
import secrets
import uuid
from contextlib import asynccontextmanager

import asyncpg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from .contracts import Account, Proposal, Service, Slug, Status, Ticket
from .settings import DATA, DSN, IDENTITIES, KEY, authenticate, dumps


@asynccontextmanager
async def lifespan(app):
    async with asyncpg.create_pool(DSN, min_size=1, max_size=12) as pool:
        app.state.db = pool
        await pool.execute("""
        CREATE TABLE IF NOT EXISTS fixture(id int primary key, body jsonb not null);
        CREATE TABLE IF NOT EXISTS issues(
          space text, owner text, proposal text, body jsonb not null,
          primary key(space,owner,proposal));
        """)
        yield


def trusted(request: Request):
    if not KEY or not secrets.compare_digest(request.headers.get("x-key", ""), KEY):
        raise HTTPException(403)


app = FastAPI(lifespan=lifespan, dependencies=[Depends(trusted)])


@app.get("/health")
async def health():
    return {"seeded": await app.state.db.fetchval("select exists(select from fixture)")}


@app.post("/seed")
async def seed():
    await app.state.db.execute(
        "insert into fixture values (1,$1) on conflict(id) do update set body=excluded.body",
        (DATA / "service_state.json").read_text(),
    )
    return await health()


async def context(request: Request):
    user = authenticate(request.headers.get("authorization", ""))
    identity = IDENTITIES[user]
    body = await app.state.db.fetchval("select body from fixture where id=1")
    if not body:
        raise HTTPException(503)
    state = json.loads(body)
    account = next(
        x for x in state["accounts"] if x["tenant_id"] == identity["tenant_id"]
    )
    return identity, account, state


@app.get("/account", response_model=Account)
async def account(ctx=Depends(context)):
    return ctx[1]


@app.get("/status/{service}", response_model=Status)
async def status(service: Service, ctx=Depends(context)):
    for row in ctx[2]["service_statuses"]:
        if row["service_id"] == service and row["region"] == ctx[1]["region"]:
            return row
    raise HTTPException(404)


@app.get("/{space}/ticket/{tid}", response_model=Ticket)
async def ticket(space: Slug, tid: Slug, ctx=Depends(context)):
    who, _, state = ctx
    extra = await app.state.db.fetch(
        """select body from issues where space=$1 and body->>'ticket_id'=$2""",
        space,
        tid,
    )
    for row in state["tickets"] + [json.loads(x["body"]) for x in extra]:
        if (
            row["ticket_id"] == tid
            and row["tenant_id"] == who["tenant_id"]
            and (row["user_id"] == who["user_id"] or who["role"] == "operator")
        ):
            return row
    raise HTTPException(404, "unavailable")


@app.post("/{space}/tickets", response_model=Ticket)
async def create(
    space: Slug, proposal: Proposal, request: Request, ctx=Depends(context)
):
    who = ctx[0]
    draft = proposal.model_dump(exclude={"proposal_id"})
    issue = Ticket(
        **draft,
        user_id=who["user_id"],
        tenant_id=who["tenant_id"],
        status="open",
        ticket_id="T" + uuid.uuid4().hex[:16].upper(),
    ).model_dump()
    keys = (space, who["user_id"], proposal.proposal_id)
    async with app.state.db.acquire() as db:
        inserted = await db.fetchval(
            "insert into issues values ($1,$2,$3,$4) on conflict do nothing returning true",
            *keys,
            dumps(issue),
        )
        stored = json.loads(
            await db.fetchval(
                "select body from issues where space=$1 and owner=$2 and proposal=$3",
                *keys,
            )
        )
    if any(stored[k] != v for k, v in draft.items()):
        raise HTTPException(409)
    if (
        inserted
        and space.startswith("test_")
        and request.headers.get("x-fault") == "lost_write_response_once"
    ):
        return StreamingResponse(iter([b""]), headers={"Content-Length": "10"})
    return stored
