import asyncio
import json
import uuid

import httpx

from evaluation.scenarios import headers
from nimbus.settings import dumps


def space():
    return "test_" + uuid.uuid4().hex


def call(name, **args):
    return {"name": name, "args": args}


def llm(calls, errors=None, answer="ответ", partial=False):
    failures = list(errors or [])

    async def handle(req):
        assert req.url.path.endswith("/chat/completions")
        if failures:
            err = failures.pop(0)
            if err == "timeout":
                raise httpx.ReadTimeout("fixture")
            return httpx.Response(err)
        planning = "response_format" in json.loads(req.content)
        text = dumps(dict(calls=calls)) if planning else answer
        body = "data: " + dumps({"choices": [{"delta": {"content": text}}]}) + "\n\n"
        if planning or not partial:
            body += "data: [DONE]\n\n"
        return httpx.Response(200, text=body)

    return httpx.MockTransport(handle)


async def ask(c, text="вопрос", u="alice", session="s", key="k"):
    return await c.post(
        "/messages",
        json=dict(session=session, text=text, idempotency_key=key),
        headers=headers(u),
    )


def run(fn):
    def wrapper(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))

    return wrapper
