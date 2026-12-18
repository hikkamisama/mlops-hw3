import asyncio
from contextlib import AsyncExitStack

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from evaluation.scenarios import connect, parse
from nimbus.observability import tracing
from tests.fakes import ask, call, llm, space


def test_trace_tree(monkeypatch):
    exporter = InMemorySpanExporter()
    sdk = TracerProvider()
    sdk.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(tracing, "provider", lambda: sdk)

    async def run():
        async with AsyncExitStack() as stack:
            _, client = await connect(
                stack, "baseline", space(), llm([call("get_account")], errors=[429])
            )
            return parse(await ask(client, text="private-message"))[0]

    result = asyncio.run(run())
    spans = exporter.get_finished_spans()
    parent = next(s for s in spans if s.parent is None)
    assert parent.attributes["request_id"] == result["id"]
    assert {f"{s.context.trace_id:032x}" for s in spans} == {result["otel_trace_id"]}
    assert [s.name for s in spans] == [
        "pgvector.memory",
        "postgres.history",
        "llm.plan",
        "llm.plan",
        "tool.get_account",
        "llm.answer",
        "sse.text",
        "postgres.persist",
        "agent.message",
    ]
    assert all(s.parent.span_id == parent.context.span_id for s in spans if s.parent)
    assert [e.name for e in parent.events] == ["first_text"]
    assert all("private-message" not in s.to_json() for s in spans)
    sdk.shutdown()
