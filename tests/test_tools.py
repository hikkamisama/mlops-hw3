import asyncio
from contextlib import AsyncExitStack

import pytest

from evaluation.scenarios import cases, connect, headers, parse, scenario
from nimbus.settings import dumps
from tests.fakes import ask, call, llm, run, space


@pytest.mark.parametrize(
    "bad",
    [
        call("shell"),
        call("create_ticket"),
        call("get_account", tenant_id="borealis"),
        call("get_service_status", service_id="bad"),
        call("get_ticket", ticket_id="../"),
        call("get_ticket", ticket_id="T100", view="admin"),
    ],
)
def test_bad_calls(bad):
    async def check():
        async with AsyncExitStack() as stack:
            _, c = await connect(stack, "baseline", space(), llm([bad]))
            t, _ = parse(await ask(c))
            assert (
                t["error"] == "invalid_command" and not t["tools"] and not t["answer"]
            )

    asyncio.run(check())


@run
async def test_acl():
    for user, tid, ok in [
        ("alice", "T101", False),
        ("olga", "T101", True),
        ("olga", "T200", False),
        ("boris", "T200", True),
    ]:
        async with AsyncExitStack() as stack:
            _, c = await connect(
                stack, "baseline", space(), llm([call("get_ticket", ticket_id=tid)])
            )
            t, _ = parse(await ask(c, u=user))
            assert (t["tools"][0]["state"] == "ok") == ok
            assert [x["stage"] for x in t["llm"]] == ["plan"]
            if ok:
                status = t["tools"][0]["result"]["status"]
                assert t["answer"] == f"Статус обращения {tid} — {status}."
            else:
                assert (
                    t["answer"] == "Обращение не найдено или у вас нет доступа к нему."
                )
                assert "description" not in dumps(t)
            assert (
                await c.get("/traces/" + t["id"], headers=headers("anton"))
            ).status_code == 404
            assert (await c.get("/requests")).status_code == 401


@run
async def test_confirm():
    draft = call(
        "propose",
        service_id="search",
        subject="Ошибка",
        description="Поиск",
        priority="P2",
    )
    r = await scenario(cases("dev")[16], "baseline", 1, llm([draft]))
    assert len(r["issues"]) == 1 and r["steps"][-1]["replay"]
    assert r["steps"][1]["trace"]["tools"][0]["attempts"] == [
        "RemoteProtocolError",
        200,
    ]
    async with AsyncExitStack() as stack:
        app, c = await connect(stack, "baseline", space(), llm([draft]))
        t, _ = parse(await ask(c))
        body = dict(
            session="s",
            proposal_id=t["proposal"]["proposal_id"],
            idempotency_key="send",
        )
        assert (
            parse(await c.post("/confirm", json=body, headers=headers("anton")))[0][
                "error"
            ]
            == "invalid_proposal"
        )
        updated, _ = parse(await ask(c, "исправь", key="k2"))
        assert updated["proposal"]["proposal_id"] != body["proposal_id"]
        assert (
            parse(await c.post("/confirm", json=body, headers=headers("alice")))[0][
                "error"
            ]
            == "invalid_proposal"
        )
        assert (await c.get("/history/s", headers=headers("anton"))).json() == []
