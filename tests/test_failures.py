import asyncio
from contextlib import AsyncExitStack

import httpx
import pytest

from evaluation.scenarios import connect, headers, parse
from nimbus.storage import memory
from tests.fakes import ask, call, llm, run, space


@pytest.mark.parametrize("error", [429, 503, "timeout"])
def test_recovery(error):
    async def check():
        async with AsyncExitStack() as stack:
            _, c = await connect(stack, "baseline", space(), llm([], errors=[error]))
            t, _ = parse(await ask(c))
            assert (
                t["state"] == "completed"
                and t["llm"][1]["attempt"] == 1
                and t["ttft"] >= 250
            )

    asyncio.run(check())


@run
async def test_exhaustion_and_partial():
    for model in [
        llm([], errors=[429, 500]),
        llm([], partial=True),
        llm([call("get_account")] * 2),
    ]:
        async with AsyncExitStack() as stack:
            _, c = await connect(stack, "baseline", space(), model)
            t, _ = parse(await ask(c))
            assert t["state"] in ("limited", "error") and len(t["llm"]) <= 2
            assert (await c.get("/history/s", headers=headers("alice"))).json() == []
            replay, flag = parse(await ask(c))
            assert flag and replay == t
            assert (await ask(c, "изменение")).status_code == 409


def test_unavailable(monkeypatch):
    async def check():
        async with AsyncExitStack() as stack:
            app, c = await connect(
                stack, "baseline", space(), llm([call("get_account")])
            )

            async def fail(*args, **kwargs):
                raise httpx.ConnectError("offline")

            monkeypatch.setattr(app.state.domain, "request", fail)
            t, _ = parse(await ask(c))
            assert (
                t["error"] == "tool_unavailable" and len(t["tools"][0]["attempts"]) == 2
            )
            monkeypatch.setattr(memory, "vector", fail)
            t, _ = parse(await ask(c, key="failure"))
            assert t["state"] == "error" and not t["llm"]

    asyncio.run(check())


@run
async def test_disconnect_and_busy():
    gate = asyncio.Event()

    async def slow(req):
        gate.set()
        await asyncio.sleep(10)

    async with AsyncExitStack() as stack:
        app, c = await connect(stack, "baseline", space(), httpx.MockTransport(slow))
        first = asyncio.create_task(ask(c))
        await asyncio.wait_for(gate.wait(), 3)
        assert (await ask(c, key="two")).status_code == 409
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        rows = (await c.get("/requests", headers=headers("alice"))).json()
        assert rows[0]["state"] == "cancelled"
        assert not (await c.get("/history/s", headers=headers("alice"))).json()
