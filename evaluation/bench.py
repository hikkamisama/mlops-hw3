import argparse
import asyncio
import time
from pathlib import Path

from nimbus.settings import dumps

from .load import load
from .scenarios import cases, scenario


async def evaluate(args, out):
    inputs = cases(args.split)
    if args.split == "eval":
        inputs += cases("extra")
    sem = asyncio.Semaphore(4)

    async def one(case, r):
        async with sem:
            row = await scenario(case, args.config, r)
            with (out / "results.jsonl").open("a") as f:
                print(dumps(row), file=f)
            print(
                row["case"],
                r,
                [
                    (s["trace"]["state"], s["trace"].get("error"))
                    for s in row["steps"]
                    if "trace" in s
                ],
                flush=True,
            )

    await asyncio.gather(*(one(c, r + 1) for r in range(args.repeats) for c in inputs))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["dev", "eval", "load"])
    parser.add_argument("config", choices=["baseline", "candidate"])
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--out")
    args = parser.parse_args()
    out = Path(args.out or f"runs/{args.split}-{args.config}-{time.time_ns()}")
    out.mkdir(exist_ok=False, parents=True)
    print(out, flush=True)
    asyncio.run(load(args, out) if args.split == "load" else evaluate(args, out))
