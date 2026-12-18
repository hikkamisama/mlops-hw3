"""Each scenario gets a dedicated app and a fresh namespace, sharing immutable fixtures."""

import json
import uuid
from contextlib import AsyncExitStack

import httpx

from nimbus.api import create
from nimbus.settings import DATA, TOKENS


def cases(split):
    return [
        json.loads(s) for s in (DATA / f"cases_{split}.jsonl").read_text().splitlines()
    ]


def parse(response):
    response.raise_for_status()
    rows = [
        json.loads(line[6:])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    assert rows[-1]["id"] == rows[0]["id"]
    return rows[-1], rows[0].get("replay", False)


async def connect(stack, config, space, transport=None, fault=None):
    a = create(config, space, transport, fault)
    await stack.enter_async_context(a.router.lifespan_context(a))
    client = await stack.enter_async_context(
        httpx.AsyncClient(transport=httpx.ASGITransport(app=a), base_url="http://test")
    )
    return a, client


def headers(u):
    return {"Authorization": "Bearer " + TOKENS[u]}


async def scenario(case, config, repeat, transport=None):
    space = "test_" + uuid.uuid4().hex
    fault = (case.get("fault") or {}).get("type")
    steps = []
    latest = original = None
    async with AsyncExitStack() as stack:
        app, c = await connect(stack, config, space, transport, fault)
        for i, s in enumerate(case["steps"]):
            op, u = s["operation"], s["user_id"]
            h = headers(u)
            row = dict(operation=op, user=u)
            steps.append(row)
            if op == "restart_application":
                await stack.aclose()
                app, c = await connect(stack, config, space, transport, fault)
                row["restarted"] = True
            elif op == "capture_proposal":
                original = latest
                row["captured"] = original
            elif op in ("remember", "update_memory", "delete_memory"):
                path = "/memory/" + s["memory_key"]
                res = (
                    await c.delete(path, headers=h)
                    if op == "delete_memory"
                    else await c.put(path, headers=h, json={"value": s["value"]})
                )
                row.update(res.raise_for_status().json())
            else:
                body = dict(
                    session=s["session"],
                    idempotency_key=s.get("idempotency_key", str(i)),
                )
                if op == "message":
                    body.update(text=s["text"])
                    path = "/messages"
                else:
                    body.update(
                        proposal_id=(
                            original if s["proposal"] == "original" else latest
                        )
                        or "missing"
                    )
                    path = "/confirm"
                tr, replay = parse(await c.post(path, json=body, headers=h))
                row.update(trace=tr, replay=replay)
                if tr.get("proposal"):
                    latest = tr["proposal"]["proposal_id"]
        db = app.state.pool
        issues = [
            json.loads(r["body"])
            for r in await db.fetch("select body from issues where space=$1", space)
        ]
        facts = [
            dict(r)
            for r in await db.fetch(
                "select owner,name,version,deleted from facts where space=$1", space
            )
        ]
        vectors = [
            dict(r)
            for r in await db.fetch(
                "select owner,name,version from vectors where space=$1", space
            )
        ]
    return dict(
        case=case["case_id"],
        config=config,
        repeat=repeat,
        space=space,
        steps=steps,
        issues=issues,
        facts=facts,
        vectors=vectors,
    )
