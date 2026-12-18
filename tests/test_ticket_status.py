import asyncio
from contextlib import AsyncExitStack

import httpx
import pytest

from evaluation.scenarios import connect, parse
from tests.fakes import ask, call, llm, run, space


@pytest.mark.parametrize("http_status", [403, 404])
def test_denial_never_uses_response_body(monkeypatch, http_status):
    async def check():
        async def reject(*args, **kwargs):
            return httpx.Response(http_status, json={"status": "sensitive_value"})

        async with AsyncExitStack() as stack:
            plan = [call("get_ticket", ticket_id="T404", view="details")]
            app, client = await connect(stack, "candidate", space(), llm(plan))
            monkeypatch.setattr(app.state.domain, "request", reject)
            trace, _ = parse(await ask(client, "Покажи карточку T404"))
            assert (
                trace["answer"] == "Обращение не найдено или у вас нет доступа к нему."
            )
            assert "sensitive_value" not in str(trace)
            assert [s["stage"] for s in trace["llm"]] == ["plan"]

    asyncio.run(check())


@run
async def test_status_uses_current_api_value():
    async with AsyncExitStack() as stack:
        plan = [call("get_ticket", ticket_id="T200", view="status")]
        _, client = await connect(
            stack, "candidate", space(), llm(plan, answer="Отказ")
        )
        trace, _ = parse(await ask(client, "Как продвигается T200?", u="boris"))
        assert trace["answer"] == "Статус обращения T200 — open."
        assert [x["stage"] for x in trace["llm"]] == ["plan"]
        replay, cached = parse(await ask(client, "Как продвигается T200?", u="boris"))
        assert cached and replay["answer"] == trace["answer"]


@run
async def test_details_and_combined_requests_use_generation():
    for plan in (
        [call("get_ticket", ticket_id="T100", view="details")],
        [call("get_ticket", ticket_id="T100"), call("get_account")],
    ):
        async with AsyncExitStack() as stack:
            _, client = await connect(
                stack, "candidate", space(), llm(plan, answer="Подробности")
            )
            t, _ = parse(await ask(client))
            assert t["answer"] == "Подробности"
            assert [s["stage"] for s in t["llm"]] == ["plan", "answer"]


def test_wrong_ticket_id_rejected(monkeypatch):
    async def check():
        async def wrong_ticket(*args, **kwargs):
            return httpx.Response(200, json={"ticket_id": "T999", "status": "hidden"})

        async with AsyncExitStack() as stack:
            plan = [call("get_ticket", ticket_id="T100")]
            app, client = await connect(stack, "candidate", space(), llm(plan))
            monkeypatch.setattr(app.state.domain, "request", wrong_ticket)
            t, _ = parse(await ask(client))
            assert t["error"] == "ticket_id_mismatch" and not t["answer"]
            assert "hidden" not in str(t)

    asyncio.run(check())
