"""Offline recovery and limits in an isolated session."""

import asyncio
import json
from contextlib import AsyncExitStack
from pathlib import Path

from evaluation.scenarios import connect, headers, parse
from tests.fakes import ask, call, llm, space


async def main():
    ns = space()
    rows = []
    for i in range(3):
        model = [llm([], errors=[429]), llm([call("get_account")] * 2), llm([])][i]
        async with AsyncExitStack() as stack:
            _, c = await connect(stack, "baseline", ns, model)
            t, _ = parse(await ask(c, key=str(i)))
            history = (await c.get("/history/s", headers=headers("alice"))).json()
            assert len(history) == [1, 1, 2][i]
            rows.append(dict(trace=t, history=history))
    assert rows[1]["trace"]["state"] == "limited"
    assert rows[2]["trace"]["history"] == rows[0]["history"]
    Path("runs").mkdir(exist_ok=True)
    Path("runs/offline.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    asyncio.run(main())
