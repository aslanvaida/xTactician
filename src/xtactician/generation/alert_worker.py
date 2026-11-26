"""Explains alerts automatically as the detector fires them.

The consumer publishes each new alert on ``xtgen:{match_id}:alerts`` after it has written
the alert to the hot store. This worker builds the alert's context **as of the second it
fired**, runs the generator, and stores and publishes the answer. Generated text lives
under ``xtgen:{match_id}:*``, outside the deterministic hot-state namespace, because a
real LLM is not deterministic. On start, ``catch_up`` handles alerts that were written
while no worker was listening. A ``reset`` message (replay start or seek) clears the
match's explanations, because they describe a superseded epoch.
"""

# redis-py ships incomplete type hints (see stores/hot.py)
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

from __future__ import annotations

import json
import logging
import threading
from typing import Any

from xtactician.detectors.base import Alert
from xtactician.generation.orchestrator import Outcome
from xtactician.observability.tracing import context_from_carrier, current_carrier, tracer
from xtactician.retrieval.tools import plan_for_alert
from xtactician.services import MatchServices
from xtactician.stores.hot import alert_channel

log = logging.getLogger("xtactician.alert_worker")


def answers_key(match_id: int) -> str:
    return f"xtgen:{match_id}:alert_answers"


def events_channel(match_id: int) -> str:
    return f"xtgen:{match_id}:events"


def record_json(o: Outcome) -> dict[str, Any]:
    r = o.record
    return {
        "kind": r.kind,
        "prompt_id": r.prompt_id,
        "context_tokens": r.context_tokens,
        "fact_refs": r.fact_refs,
        "tool_calls": r.tool_calls,
        "outcome": r.outcome,
        "fallback_reason": r.fallback_reason,
        "total_ms": round(r.total_ms, 1),
        "attempts": [
            {
                "kind": a.kind,
                "model": a.model,
                "input_tokens": a.input_tokens,
                "output_tokens": a.output_tokens,
                "latency_ms": round(a.latency_ms, 1),
                "error": a.error,
                "verified": a.verified,
                "problems": a.problems,
            }
            for a in r.attempts
        ],
    }


class AlertWorker:
    def __init__(self, svc: MatchServices) -> None:
        self.svc = svc
        self.match_id = svc.match.match_id
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def explain(
        self, alert: Alert, *, trace: dict[str, str] | None = None, fired_ns: int | None = None
    ) -> dict[str, Any]:
        s = self.svc
        with tracer().start_as_current_span(
            "alert.explain", context=context_from_carrier(trace)
        ) as span:
            span.set_attributes(
                {
                    "xt.alert_id": alert.id,
                    "xt.alert_type": alert.type,
                    "xt.match_second": alert.match_second,
                    "langfuse.trace.name": f"{alert.type} {alert.channel} team {alert.team_id}",
                    "langfuse.session.id": f"match-{self.match_id}",
                }
            )
            with tracer().start_as_current_span("retrieval.plan") as sp:
                ctx = plan_for_alert(s.env, alert)
                sp.set_attributes(
                    {"xt.tool_calls": json.dumps(ctx.tool_calls), "xt.facts": len(ctx.facts)}
                )
            trace_id = (
                format(span.get_span_context().trace_id, "032x")
                if span.get_span_context().is_valid
                else None
            )
            state = s.env.hot.state(self.match_id, as_of_second=alert.match_second)
            outcome = s.generator.run(
                "alert", "Explain this alert and what the facts suggest.", ctx, s.match, state
            )
            payload = {
                "type": "alert",
                "alert": json.loads(alert.model_dump_json()),
                "answer": json.loads(outcome.answer.model_dump_json()),
                "record": {**record_json(outcome), "trace_id": trace_id},
            }
            s.redis.hset(answers_key(self.match_id), alert.id, json.dumps(payload))
            with tracer().start_as_current_span("alert.publish"):
                envelope = {**payload, "trace": current_carrier(), "fired_ns": fired_ns}
                s.redis.publish(events_channel(self.match_id), json.dumps(envelope))
        return payload

    def catch_up(self) -> int:
        done = set(self.svc.redis.hkeys(answers_key(self.match_id)))  # pyright: ignore[reportArgumentType]
        n = 0
        for a in self.svc.env.hot.alerts(self.match_id, as_of_second=float("inf")):
            if a.id.encode() not in done:
                self.explain(a)
                n += 1
        return n

    def run(self, ready: threading.Event | None = None) -> None:
        ps = self.svc.redis.pubsub()
        ps.subscribe(alert_channel(self.match_id))
        if ready is not None:
            ready.set()
        self.catch_up()
        try:
            while not self._stop.is_set():
                msg = ps.get_message(ignore_subscribe_messages=True, timeout=0.2)
                if msg is None or msg.get("type") != "message":
                    continue
                try:
                    env = json.loads(msg["data"])  # pyright: ignore[reportArgumentType]
                    if "reset" in env:
                        self.svc.redis.delete(
                            answers_key(self.match_id)
                        )  # previous epoch/run is stale
                    elif "alert" in env:
                        self.explain(
                            Alert.model_validate(env["alert"]),
                            trace=env.get("trace"),
                            fired_ns=env.get("fired_ns"),
                        )
                    else:
                        self.explain(Alert.model_validate(env))
                except Exception:
                    log.exception("failed to explain alert")
        finally:
            ps.close()
