"""Select four Jaeger traces, live or from a local run archive."""

import argparse
import json
from pathlib import Path

import httpx

from .export import write_csv


def select(source):
    attempts = {
        row["case"]: row
        for row in map(
            json.loads, (source / "candidate/results.jsonl").read_text().splitlines()
        )
        if row["repeat"] == 1
    }
    for case, step in [("eval-01", 0), ("eval-10", 0), ("eval-17", 1)]:
        yield case, attempts[case]["steps"][step]["trace"]
    yield "limit", json.loads((source / "offline.json").read_text())[1]["trace"]


def spans(source):
    for case, trace in select(source):
        trace_id = trace["otel_trace_id"]
        saved = source / "traces" / f"{case}.json"
        if saved.exists():
            response = json.loads(saved.read_text())
        else:
            response = (
                httpx.get(f"http://127.0.0.1:16686/api/traces/{trace_id}")
                .raise_for_status()
                .json()
            )
        rows = response["data"][0]["spans"]
        for span in sorted(rows, key=lambda s: s["startTime"]):
            assert span["traceID"] == trace_id
            tags = {tag["key"]: tag["value"] for tag in span["tags"]}
            parent = next(
                (r["spanID"] for r in span["references"] if r["refType"] == "CHILD_OF"),
                "",
            )
            if not parent:
                assert (
                    tags["request_id"] == trace["id"]
                    and tags["state"] == trace["state"]
                )
            yield dict(
                case=case,
                request_id=trace["id"],
                trace_id=trace_id,
                span_id=span["spanID"],
                parent_id=parent,
                stage=span["operationName"],
                start_us=span["startTime"],
                duration_us=span["duration"],
                **{
                    key: tags.get(key)
                    for key in (
                        "state",
                        "model",
                        "attempt",
                        "attempts",
                        "hits",
                        "http_status",
                        "ttft_ms",
                        "input_tokens",
                        "output_tokens",
                        "cost",
                        "error",
                    )
                },
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_csv(args.output / "traces.csv", list(spans(args.source)))
