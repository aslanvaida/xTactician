"""Tracing setup and W3C context propagation across Kafka headers and Redis messages.

Without ``setup_tracing`` the OpenTelemetry API is a no-op, which is how the unit tests
and the pure modules run.

Span names, in order for an alert-producing event:

    replay.publish -> stream.process -> alert.persist -> alert.explain
        -> retrieval.plan -> llm.generate (a Langfuse generation) -> alert.publish -> sse.deliver

Langfuse reads OTLP at ``{host}/api/public/otel/v1/traces`` with Basic auth
(``public:secret``) and maps ``langfuse.*`` / ``gen_ai.*`` attributes. Checked against the
Langfuse docs on 2026-11-25 (ADR-016).
"""

from __future__ import annotations

import base64
import json
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import propagate, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)

from xtactician.config import Settings

TRACER = "xtactician"


def tracer() -> trace.Tracer:
    return trace.get_tracer(TRACER)


class JsonlSpanExporter(SpanExporter):
    """Writes one JSON object per finished span. Used for offline trace inspection."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            for s in spans:
                ctx = s.get_span_context()
                assert ctx is not None
                f.write(
                    json.dumps(
                        {
                            "trace_id": f"{ctx.trace_id:032x}",
                            "span_id": f"{ctx.span_id:016x}",
                            "parent_id": f"{s.parent.span_id:016x}" if s.parent else None,
                            "name": s.name,
                            "start_ns": s.start_time,
                            "end_ns": s.end_time,
                            "attributes": {k: v for k, v in (s.attributes or {}).items()},
                        },
                        default=str,
                    )
                    + "\n"
                )
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None


def setup_tracing(
    settings: Settings, service: str, *, extra: Sequence[SpanExporter] = ()
) -> TracerProvider:
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    provider.add_span_processor(
        BatchSpanProcessor(JsonlSpanExporter(settings.trace_dir / f"{service}.jsonl"))
    )
    if settings.langfuse_public_key and settings.langfuse_secret_key:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        auth = base64.b64encode(
            f"{settings.langfuse_public_key}:{settings.langfuse_secret_key}".encode()
        ).decode()
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(
                    endpoint=f"{settings.langfuse_host.rstrip('/')}/api/public/otel/v1/traces",
                    headers={"Authorization": f"Basic {auth}", "x-langfuse-ingestion-version": "4"},
                )
            )
        )
    for exporter in extra:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return provider


# --- propagation ---------------------------------------------------------------------------


def inject_headers(headers: list[tuple[str, str | bytes | None]]) -> None:
    """Append W3C ``traceparent`` (and ``tracestate``) to a Kafka header list."""
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    headers.extend((k, v.encode()) for k, v in carrier.items())


def context_from_headers(
    headers: Sequence[tuple[str, str | bytes | None]] | None,
) -> otel_context.Context:
    carrier = {
        k: (v.decode() if isinstance(v, bytes) else v) for k, v in headers or () if v is not None
    }
    return propagate.extract(carrier)


def current_carrier() -> dict[str, str]:
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier


def context_from_carrier(carrier: Mapping[str, Any] | None) -> otel_context.Context:
    return propagate.extract({k: str(v) for k, v in (carrier or {}).items()})
