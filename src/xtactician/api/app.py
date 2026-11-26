"""FastAPI application: ask, live snapshot, SSE event stream, replay controls, dashboard.

* ``POST /api/matches/{id}/ask``: a verified answer as of the current match clock.
* ``GET  /api/matches/{id}/snapshot``: clock, score, live metrics and explained alerts.
* ``GET  /api/matches/{id}/events``: SSE. ``alert`` and ``answer`` events as they are
  generated, plus a ``tick`` snapshot every second. Delivering an alert closes its trace
  with an ``sse.deliver`` span and records detector-to-delivery latency.
* ``POST /api/matches/{id}/control``: pause, resume, speed or seek, when the demo runner
  registered a replay controller.
* ``GET  /api/metrics``: delivery latency and answer outcomes. ``/`` serves the dashboard.
"""

# redis-py ships incomplete type hints (see stores/hot.py)
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Literal

import redis.asyncio as aioredis
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from xtactician.api.live import snapshot
from xtactician.config import Settings, get_settings
from xtactician.embeddings import Embedder
from xtactician.generation.alert_worker import events_channel, record_json
from xtactician.generation.llm import LLMClient
from xtactician.observability.tracing import context_from_carrier, current_carrier, tracer
from xtactician.retrieval.tools import plan_for_question
from xtactician.services import MatchServices, build_match_services, make_embedder, make_llm

WEB_DIR = Path(__file__).resolve().parents[3] / "web" / "dist"  # built UI, committed (ADR-017)


class AskRequest(BaseModel):
    question: str
    team_id: int | None = None


class ControlRequest(BaseModel):
    action: Literal["pause", "resume", "speed", "seek"]
    value: float | None = None


def answers_log_key(match_id: int) -> str:
    return f"xtgen:{match_id}:answers"


def _pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(q * len(s)))], 1)


def create_app(
    settings: Settings | None = None,
    *,
    llm: LLMClient | None = None,
    embedder: Embedder | None = None,
    controllers: dict[int, Any] | None = None,
    services: dict[int, MatchServices] | None = None,
    delivery_log: Path | None = None,
) -> FastAPI:
    s = settings or get_settings()
    app = FastAPI(title="xTactician")
    svcs: dict[int, MatchServices] = services if services is not None else {}
    ctls: dict[int, Any] = controllers if controllers is not None else {}
    shared: dict[str, Any] = {"llm": llm, "embedder": embedder}
    delivery_ms: list[float] = []
    outcomes: dict[str, int] = {}

    def svc(match_id: int) -> MatchServices:
        if match_id not in svcs:
            if shared["llm"] is None:
                shared["llm"] = make_llm(s)
            if shared["embedder"] is None:
                shared["embedder"] = make_embedder(s)
            try:
                svcs[match_id] = build_match_services(
                    s, match_id, llm=shared["llm"], embedder=shared["embedder"]
                )
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
        return svcs[match_id]

    app.state.services = svcs
    app.state.delivery_ms = delivery_ms
    app.state.outcomes = outcomes

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/metrics")
    def metrics() -> dict[str, Any]:
        return {
            "alerts_delivered": len(delivery_ms),
            "delivery_p50_ms": _pct(delivery_ms, 0.5),
            "delivery_p95_ms": _pct(delivery_ms, 0.95),
            "answer_outcomes": outcomes,
        }

    @app.get("/api/matches/{match_id}/snapshot")
    def get_snapshot(match_id: int) -> dict[str, Any]:
        return snapshot(svc(match_id), controller=ctls.get(match_id))

    @app.post("/api/matches/{match_id}/ask")
    def ask(match_id: int, req: AskRequest) -> dict[str, Any]:
        sv = svc(match_id)
        clock = sv.env.hot.clock(match_id)
        if clock is None:
            raise HTTPException(409, "match is not being replayed (no hot state)")
        as_of = clock[0]
        if req.team_id is not None and req.team_id not in sv.match.team_ids:
            raise HTTPException(422, "team_id is not in this match")
        with tracer().start_as_current_span("ask") as span:
            span.set_attributes(
                {
                    "xt.match_id": match_id,
                    "langfuse.trace.name": "ask",
                    "langfuse.session.id": f"match-{match_id}",
                }
            )
            with tracer().start_as_current_span("retrieval.plan") as sp:
                ctx = plan_for_question(
                    sv.env, req.question, as_of_second=as_of, team_id=req.team_id
                )
                sp.set_attributes(
                    {"xt.tool_calls": json.dumps(ctx.tool_calls), "xt.facts": len(ctx.facts)}
                )
            st = sv.env.hot.state(match_id, as_of_second=as_of)
            outcome = sv.generator.run("ask", req.question, ctx, sv.match, st)
            body = {
                "type": "answer",
                "question": req.question,
                "answer": json.loads(outcome.answer.model_dump_json()),
                "record": record_json(outcome),
            }
            outcomes[outcome.record.outcome] = outcomes.get(outcome.record.outcome, 0) + 1
            sv.redis.rpush(answers_log_key(match_id), json.dumps(body))
            sv.redis.publish(
                events_channel(match_id), json.dumps({**body, "trace": current_carrier()})
            )
        return body

    @app.post("/api/matches/{match_id}/control")
    def control(match_id: int, req: ControlRequest) -> dict[str, Any]:
        ctl = ctls.get(match_id)
        if ctl is None:
            raise HTTPException(409, "no replay controller for this match in this process")
        if req.action == "pause":
            ctl.pause()
        elif req.action == "resume":
            ctl.resume()
        elif req.action == "speed":
            ctl.set_speed(float("inf") if not req.value else req.value)
        else:
            ctl.seek((req.value or 0.0) * 60)
        return {"ok": True, "action": req.action}

    @app.get("/api/matches/{match_id}/events")
    async def events(match_id: int) -> EventSourceResponse:
        sv = svc(match_id)
        r = aioredis.from_url(s.redis_url)
        ps = r.pubsub()
        await ps.subscribe(events_channel(match_id))

        async def gen():  # type: ignore[no-untyped-def]
            last_tick = 0.0
            try:
                while True:
                    msg = await ps.get_message(ignore_subscribe_messages=True, timeout=0.5)
                    if msg is not None and msg.get("type") == "message":
                        env = json.loads(msg["data"])  # pyright: ignore[reportArgumentType]
                        kind = env.get("type", "answer")
                        if kind == "alert":
                            with tracer().start_as_current_span(
                                "sse.deliver", context=context_from_carrier(env.get("trace"))
                            ) as sp:
                                fired = env.get("fired_ns")
                                if fired:
                                    ms = (time.time_ns() - int(fired)) / 1e6
                                    delivery_ms.append(ms)
                                    sp.set_attribute("xt.delivery_ms", ms)
                                    if delivery_log is not None:
                                        with delivery_log.open("a") as f:
                                            f.write(
                                                json.dumps(
                                                    {
                                                        "alert_id": env["alert"]["id"],
                                                        "delivery_ms": ms,
                                                    }
                                                )
                                                + "\n"
                                            )
                                outcomes[env["record"]["outcome"]] = (
                                    outcomes.get(env["record"]["outcome"], 0) + 1
                                )
                        env.pop("trace", None)
                        env.pop("fired_ns", None)
                        yield {"event": kind, "data": json.dumps(env)}
                    if time.monotonic() - last_tick >= 1.0:
                        last_tick = time.monotonic()
                        snap = await asyncio.to_thread(
                            snapshot, sv, controller=ctls.get(match_id), max_alerts=0
                        )
                        yield {"event": "tick", "data": json.dumps(snap)}
            finally:
                await ps.unsubscribe()
                await ps.aclose()
                await r.aclose()

        return EventSourceResponse(gen())

    if WEB_DIR.exists():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
