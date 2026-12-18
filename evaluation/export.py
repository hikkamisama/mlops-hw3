"""Validate the full local runs and export the measurements used for release."""

import argparse
import csv
import json
from pathlib import Path

from nimbus.settings import CONFIG

from .checks import check, check_models


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def measurements(traces):
    calls = [call for t in traces for call in t["llm"]]
    return dict(
        calls=len(calls),
        input_tokens=sum((x["usage"] or {}).get("prompt_tokens", 0) for x in calls),
        output_tokens=sum(
            (x["usage"] or {}).get("completion_tokens", 0) for x in calls
        ),
        usd=round(sum(x["cost"] or 0 for x in calls), 8),
        missing_cost=sum(x["cost"] is None for x in calls),
        http429=sum(x.get("http") == 429 for x in calls),
        retries=sum(
            any(x["attempt"] for x in t["llm"])
            or any(len(x.get("attempts", [])) > 1 for x in t["tools"])
            for t in traces
        ),
    )


def attempts(source):
    with (source / "review.tsv").open() as file:
        review = {r["case"]: r for r in csv.DictReader(file, delimiter="\t")}
    for cfg, model in CONFIG["models"].items():
        rows = list(
            map(json.loads, (source / cfg / "results.jsonl").read_text().splitlines())
        )
        assert len({r["space"] for r in rows}) == len(rows)
        for row in sorted(rows, key=lambda r: (r["case"], r["repeat"])):
            assert row["config"] == cfg
            marks = review[row["case"]][cfg[0] + str(row["repeat"])]
            assert len(marks) == 3 and set(marks) <= {"0", "1"}
            checks = check(row, marks)
            traces = [
                s["trace"] for s in row["steps"] if "trace" in s and not s["replay"]
            ]
            check_models(traces, cfg)
            yield dict(
                config=cfg,
                **checks,
                request_ids=" ".join(t["id"] for t in traces),
                outcomes=" ".join(t["state"] for t in traces),
                ttft_ms=" ".join(
                    str(t["ttft"]) for t in traces if t["ttft"] is not None
                ),
                duration_ms=" ".join(str(t["ms"]) for t in traces),
                **measurements(traces),
                model=model,
                **traces[0]["version"],
            )


def load_rows(source):
    for level in (1, 4, 8):
        directory = source / f"load-{level}"
        summary = json.loads((directory / "summary.json").read_text())
        cfg = summary["config"]
        rows = list(map(json.loads, (directory / "raw.jsonl").read_text().splitlines()))
        traces = [r["trace"] for r in rows if "trace" in r]
        check_models(traces, cfg)
        assert summary["parallel"] == level
        assert summary["success"] == sum(r["ok"] for r in rows if not r["warmup"])
        for row in sorted(rows, key=lambda r: r["i"]):
            t = row.get("trace")
            yield dict(
                config=cfg,
                parallel=level,
                i=row["i"],
                warmup=row["warmup"],
                question=row["question"],
                ok=row["ok"],
                ttft_ms=row["ttft"],
                duration_ms=row["ms"],
                elapsed_s=summary["elapsed"],
                request_id=t["id"] if t else "",
                chars=len(t["answer"]) if t else 0,
                **measurements([t] if t else []),
                model=CONFIG["models"][cfg],
                **traces[0]["version"],
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_csv(args.output / "attempts.csv", list(attempts(args.source)))
    write_csv(args.output / "load.csv", list(load_rows(args.source)))
