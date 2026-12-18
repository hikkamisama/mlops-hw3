import os
from contextlib import contextmanager
from functools import lru_cache

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


@lru_cache
def provider():
    exporter = OTLPSpanExporter(
        endpoint=os.getenv(
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://127.0.0.1:4318/v1/traces"
        ),
        timeout=2,
    )
    sdk = TracerProvider(resource=Resource.create({"service.name": "nimbus-agent"}))
    sdk.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=500))
    return sdk


def start(name, parent=None, **attributes):
    return (
        provider()
        .get_tracer("nimbus")
        .start_span(
            name,
            context=trace.set_span_in_context(parent) if parent else None,
            attributes=attributes,
        )
    )


def finish(span, state, **metrics):
    span.set_attribute("state", state)
    span.set_attributes({k: v for k, v in metrics.items() if v is not None})
    if state not in ("completed", "ok", "denied"):
        span.set_status(trace.StatusCode.ERROR)
    span.end()


@contextmanager
def stage(name, parent):
    operation = start(name, parent)
    try:
        yield operation
    except BaseException:
        finish(operation, "error")
        raise
    else:
        finish(operation, "ok")
