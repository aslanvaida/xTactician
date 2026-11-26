"""Trace propagation through Kafka headers, and the Langfuse attributes on LLM spans."""

import json
from pathlib import Path
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan
from tests.helpers.generation import context, draft, match, state
from tests.helpers.synthetic import MATCH_ID, match_events

from xtactician.generation.llm import FakeLLMClient
from xtactician.generation.orchestrator import Generator
from xtactician.observability.tracing import (
    JsonlSpanExporter,
    context_from_carrier,
    context_from_headers,
    current_carrier,
    inject_headers,
    tracer,
)
from xtactician.replay.controller import MAX_SPEED, ReplayController, stamp
from xtactician.replay.messages import Headers


def by_name(spans: Any, name: str) -> list[ReadableSpan]:
    return [s for s in spans.get_finished_spans() if s.name == name]


def test_kafka_header_propagation_keeps_the_trace(spans: Any) -> None:
    headers: Headers = [("kind", b"event")]
    with tracer().start_as_current_span("replay.publish") as parent:
        inject_headers(headers)
        trace_id = parent.get_span_context().trace_id
    assert any(k == "traceparent" for k, _ in headers)
    with tracer().start_as_current_span(
        "stream.process", context=context_from_headers(headers)
    ) as child:
        assert child.get_span_context().trace_id == trace_id
    (proc,) = by_name(spans, "stream.process")
    assert proc.parent is not None and proc.parent.span_id == parent.get_span_context().span_id


def test_redis_envelope_propagation(spans: Any) -> None:
    with tracer().start_as_current_span("alert.persist") as a:
        carrier = current_carrier()
    with tracer().start_as_current_span(
        "alert.explain", context=context_from_carrier(json.loads(json.dumps(carrier)))
    ) as b:
        assert b.get_span_context().trace_id == a.get_span_context().trace_id


def test_producer_starts_one_trace_per_event_and_injects_headers(spans: Any) -> None:
    class Pub:
        def __init__(self) -> None:
            self.headers: list[Headers] = []

        def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
            self.headers.append(headers)

        def flush(self) -> None: ...

    pub = Pub()
    ReplayController(pub, "t", MATCH_ID, stamp(match_events()), MAX_SPEED).run()
    published = by_name(spans, "replay.publish")
    assert len(published) == len(match_events())
    assert len({s.get_span_context().trace_id for s in published}) == len(published)
    event_headers = [h for h in pub.headers if dict(h).get("kind") == b"event"]
    assert all("traceparent" in dict(h) for h in event_headers)
    assert (
        published[0].attributes
        and published[0].attributes["langfuse.session.id"] == f"match-{MATCH_ID}"
    )


def test_llm_span_carries_langfuse_generation_attributes(spans: Any) -> None:
    good = draft("Arsenal conceded 0.214 xT down their left flank.", cited=["F2"])
    Generator(FakeLLMClient([good])).run("alert", "Explain.", context(), match(), state())
    (gen,) = by_name(spans, "llm.generate")
    a = dict(gen.attributes or {})
    assert a["langfuse.observation.type"] == "generation"
    assert a["langfuse.observation.model.name"] == "fake-llm"
    assert (
        a["langfuse.observation.prompt.name"] == "tactical"
        and a["langfuse.observation.prompt.version"] == 1
    )
    assert json.loads(str(a["langfuse.observation.usage_details"])).keys() == {"input", "output"}
    assert a["langfuse.observation.metadata.verified"] is True
    assert "[F2]" in str(a["langfuse.observation.input"])
    (root,) = by_name(spans, "generate.answer")
    assert dict(root.attributes or {})["xt.outcome"] == "verified"
    assert gen.parent is not None and gen.parent.span_id == root.get_span_context().span_id


def test_jsonl_exporter_writes_spans(spans: Any, tmp_path: Path) -> None:
    with tracer().start_as_current_span("x") as s:
        s.set_attribute("xt.k", 1)
    exp = JsonlSpanExporter(tmp_path / "t.jsonl")
    exp.export(spans.get_finished_spans())
    rec = json.loads((tmp_path / "t.jsonl").read_text().splitlines()[0])
    assert rec["name"] == "x" and rec["attributes"]["xt.k"] == 1 and len(rec["trace_id"]) == 32
