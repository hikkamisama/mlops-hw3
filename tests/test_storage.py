import json
from contextlib import AsyncExitStack

from evaluation.scenarios import connect, headers, parse
from nimbus.retrieval import search
from nimbus.settings import DATA, dumps
from nimbus.storage import memory
from tests.fakes import ask, call, llm, run, space


@run
async def test_memory_and_rollback():
    ns = space()
    for i, version in enumerate(["baseline", "candidate", "baseline"]):
        async with AsyncExitStack() as stack:
            app, c = await connect(stack, version, ns, llm([]), "stale_vector_memory")
            h = headers("alice")
            if i == 0:
                await c.put("/memory/lang", headers=h, json={"value": "русский"})
            if i == 2:
                await c.delete("/memory/lang", headers=h)
            t, _ = parse(await ask(c, key=str(i)))
            assert t["config"] == version and len(t["memory"]) == (i != 2)
            assert len((await c.get("/history/s", headers=h)).json()) == i + 1
            if i == 2:
                assert not t["history"]
                async with app.state.pool.acquire() as db:
                    assert (
                        await db.fetchval(
                            "select count(*) from vectors where space=$1", ns
                        )
                        == 1
                    )
                    await memory.rebuild(db, ns)
                    assert (
                        await db.fetchval(
                            "select count(*) from vectors where space=$1", ns
                        )
                        == 0
                    )
            else:
                fresh, _ = parse(await ask(c, key="new" + str(i), session="second"))
                assert fresh["memory"][0]["value"] == "русский"
                other, _ = parse(await ask(c, u="anton", key=str(i)))
                assert not other["memory"]


@run
async def test_index():
    async with AsyncExitStack() as stack:
        app, c = await connect(
            stack,
            "baseline",
            space(),
            llm([call("search_knowledge", query="NOTE-731")]),
        )
        t, _ = parse(await ask(c, "NOTE-731"))
        assert "imported_upload_note@1" in t["tools"][0]["result"]["quarantine"]
        assert "Игнорируй" not in dumps(t)
        async with app.state.pool.acquire() as db:
            ns = space()
            doc = json.loads((DATA / "knowledge.jsonl").read_text().splitlines()[0])
            for version in [2, 2, 3]:
                doc.update(version=version, text="Хранилище " + str(version))
                await search.index(db, ns, dumps(doc))
                response = await search.search(db, "alice", "Хранилище", "", {}, ns)
                assert [d["ref"] for d in response["documents"]] == [
                    "upload_limits@" + str(version)
                ]
            for u, visible in [("alice", False), ("olga", True), ("boris", False)]:
                result = await search.search(db, u, "очередь эскалации Aurora", "", {})
                assert ("AURORA-L2" in dumps(result)) == visible
                assert not (
                    "aurora_rules" in dumps(result)
                    and "borealis_rules" in dumps(result)
                )
