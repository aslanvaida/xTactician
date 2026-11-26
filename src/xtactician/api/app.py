"""FastAPI application (docs/FRONTEND_API.md).

Every time-dependent endpoint clamps to the current replay position, taken from the hot
clock written by the consumer (frontend rule 1). No endpoint writes to the hot store.
The UI bundle in ``web/dist`` is served at ``/``.
"""

# redis-py ships incomplete type hints (see stores/hot.py)
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Annotated, Any

import redis.asyncio as aioredis
from fastapi import FastAPI, HTTPException, Query
from fastapi.openapi.utils import get_openapi
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

from xtactician.api.live import FreshnessMonitor, snapshot
from xtactician.api.models import (
    AskRequest,
    ChaosRequest,
    ChaosState,
    ColdPlayer,
    ColdSearch,
    ColdTeam,
    ControlRequest,
    ControlResult,
    EvidenceMatch,
    EvidenceOut,
    EvidenceWindow,
    Fingerprint,
    FingerprintRequest,
    History,
    LatencyStats,
    MatchListItem,
    OutcomeLogItem,
    SearchHit,
    SessionOut,
    SessionRequest,
    Snapshot,
    SpanOut,
    Squad,
    SSEAnswer,
    SummaryOut,
    SystemMetrics,
    TeamRefOut,
    TraceOut,
    XTGridOut,
    sse_components,
)
from xtactician.api.recap import Recap, build_recap
from xtactician.api.runtime import MatchRuntime, live_fingerprint
from xtactician.config import Settings, get_settings
from xtactician.data.loaders import MatchInfo, load_events, load_matches, resolve_competition
from xtactician.data.pitch import CHANNELS
from xtactician.detectors.base import Alert
from xtactician.detectors.baselines import flank_baselines
from xtactician.embeddings import Embedder
from xtactician.features.outputs import MetricRow, WindowSummary
from xtactician.features.state import GameStateSnapshot
from xtactician.generation.alert_worker import answers_key, events_channel, record_json
from xtactician.generation.chaos import ChaosLLMClient
from xtactician.generation.llm import FakeLLMClient, LLMClient
from xtactician.observability.tracing import context_from_carrier, current_carrier, tracer
from xtactician.retrieval.tools import plan_for_question
from xtactician.services import MatchServices, build_match_services, make_embedder, make_llm
from xtactician.stores.cold import AsOf
from xtactician.stores.hot import alert_channel
from xtactician.stream.processor import engine_config, flank_factory
from xtactician.xt.artifact import load_artifact

AsOfDate = Annotated[
    date, Query(description="as-of date (required); clamped to the replayed match's date")
]
WEB_DIR = Path(__file__).resolve().parents[3] / "web" / "dist"  # built UI, committed (ADR-017)
BUCKETS_MS = (10, 25, 50, 100, 250, 500, 1000, 2000, 5000)


def answers_log_key(match_id: int) -> str:
    return f"xtgen:{match_id}:answers"


def _pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(q * len(s)))], 1)


def _stats(xs: list[float]) -> LatencyStats:
    hist: list[tuple[float, int]] = []
    lo = 0.0
    for hi in (*BUCKETS_MS, float("inf")):
        hist.append((hi if hi != float("inf") else -1.0, sum(1 for x in xs if lo <= x < hi)))
        lo = hi
    return LatencyStats(p50_ms=_pct(xs, 0.5), p95_ms=_pct(xs, 0.95), n=len(xs), histogram=hist)


@dataclass
class AppCtx:
    s: Settings
    svcs: dict[int, MatchServices]
    ctls: dict[int, Any]
    llm: LLMClient | None
    embedder: Embedder | None
    delivery_log: Path | None
    sessions: Any = None  # xtactician.session.SessionManager (demo process only)
    runtimes: dict[int, MatchRuntime] = field(default_factory=dict[int, MatchRuntime])
    monitors: dict[int, FreshnessMonitor] = field(default_factory=dict[int, FreshnessMonitor])
    delivery_ms: deque[float] = field(default_factory=lambda: deque[float](maxlen=2000))
    _matches: dict[int, MatchInfo] | None = None

    def register(self, session: Any) -> None:
        """Expose a replay session's controller and services to the endpoints."""
        self.ctls[session.match_id] = session.ctl
        self.svcs[session.match_id] = session.svc

    def matches(self) -> dict[int, MatchInfo]:
        if self._matches is None:
            cid, sid = resolve_competition(
                self.s.data_dir, self.s.competition_name, self.s.season_name
            )
            self._matches = {m.match_id: m for m in load_matches(self.s.data_dir, cid, sid)}
        return self._matches

    def match(self, match_id: int) -> MatchInfo:
        m = self.matches().get(match_id)
        if m is None:
            raise HTTPException(404, f"unknown match {match_id}")
        return m

    def svc(self, match_id: int) -> MatchServices:
        if match_id not in self.svcs:
            self.match(match_id)
            if self.llm is None:
                self.llm = make_llm(self.s)
            if self.embedder is None:
                self.embedder = make_embedder(self.s)
            self.svcs[match_id] = build_match_services(
                self.s, match_id, llm=self.llm, embedder=self.embedder
            )
        return self.svcs[match_id]

    def runtime(self, match_id: int) -> MatchRuntime:
        if match_id not in self.runtimes:
            sv = self.svc(match_id)
            m = self.match(match_id)
            baselines = flank_baselines(sv.env.cold, sv.match.team_ids, m.match_date)
            grid = load_artifact(self.s.xt_artifact).to_grid()
            self.runtimes[match_id] = MatchRuntime(
                sv.match,
                grid,
                load_events(self.s.data_dir, match_id),
                flank_factory(match_id, baselines, self.s.detectors),
                engine_config=engine_config(self.s.stream),
            )
        return self.runtimes[match_id]

    def monitor(self, match_id: int) -> FreshnessMonitor:
        if match_id not in self.monitors:
            self.monitors[match_id] = FreshnessMonitor(self.svc(match_id).redis, match_id)
        return self.monitors[match_id]

    def clock(self, match_id: int) -> float:
        """The current replay position: the hot clock written by the consumer, else 0."""
        c = self.svc(match_id).env.hot.clock(match_id)
        return c[0] if c else 0.0

    def as_of(self, match_id: int, requested: date) -> tuple[date, bool]:
        """Clamp a cold-store as_of date to the replayed match's date (no later)."""
        d = self.match(match_id).match_date
        return (d, True) if requested > d else (requested, False)

    def llm_info(self) -> dict[str, Any]:
        llm = self.llm
        inner = llm.inner if isinstance(llm, ChaosLLMClient) else llm
        fake = isinstance(inner, FakeLLMClient) or (inner is None and self.s.llm_provider == "fake")
        return {
            "mode": "fake" if fake else "anthropic",
            "model": "deterministic fake" if fake else (inner.model if inner else self.s.llm_model),
            "chaos": llm.mode if isinstance(llm, ChaosLLMClient) else None,
        }

    def outcomes(self, match_id: int) -> list[dict[str, Any]]:
        r = self.svc(match_id).redis
        alerts = [json.loads(v) for v in r.hgetall(answers_key(match_id)).values()]
        asks = [json.loads(v) for v in r.lrange(answers_log_key(match_id), 0, -1)]
        for i, a in enumerate(asks):
            a["_ref"] = f"ask:{i}"
        for a in alerts:
            a["_ref"] = a["alert"]["id"]
        return alerts + asks


def create_app(
    settings: Settings | None = None,
    *,
    llm: LLMClient | None = None,
    embedder: Embedder | None = None,
    controllers: dict[int, Any] | None = None,
    services: dict[int, MatchServices] | None = None,
    delivery_log: Path | None = None,
    sessions: Any = None,
) -> FastAPI:
    s = settings or get_settings()
    app = FastAPI(title="xTactician", version="0.9.0")
    cx = AppCtx(
        s,
        services if services is not None else {},
        controllers if controllers is not None else {},
        llm,
        embedder,
        delivery_log,
    )
    cx.sessions = sessions
    app.state.cx = cx

    # --- meta --------------------------------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/matches", response_model=list[MatchListItem])
    def list_matches() -> list[MatchListItem]:
        out: list[MatchListItem] = []
        for m in sorted(cx.matches().values(), key=lambda m: (m.match_date, m.match_id)):
            split = s.splits.split_of(m.match_week)
            out.append(
                MatchListItem(
                    match_id=m.match_id,
                    match_date=m.match_date,
                    match_week=m.match_week,
                    home_team=TeamRefOut(id=m.home_team.id, name=m.home_team.name),
                    away_team=TeamRefOut(id=m.away_team.id, name=m.away_team.name),
                    split=split,
                    selectable=split != "train",
                    disabled_reason=(
                        "The xT grid was fitted on match weeks 1-19, so replaying these would "
                        "be in-sample (ADR-008)."
                    )
                    if split == "train"
                    else None,
                )
            )
        return out

    @app.get("/api/xt/grid", response_model=XTGridOut)
    def xt_grid() -> XTGridOut:
        a = cx_artifact()
        weeks = a.training_match_weeks
        return XTGridOut(
            model_version=a.model_version,
            content_hash=a.content_hash,
            n_x=a.n_x,
            n_y=a.n_y,
            grid=a.grid,
            training_match_weeks=(min(weeks), max(weeks)),
            n_training_matches=len(a.training_match_ids),
        )

    def cx_artifact():  # type: ignore[no-untyped-def]
        return load_artifact(s.xt_artifact)

    # --- live match ----------------------------------------------------------------------------

    def snap(match_id: int, *, max_alerts: int = 20) -> Snapshot:
        sv = cx.svc(match_id)
        return snapshot(
            sv,
            cx.runtime(match_id),
            match_week=cx.match(match_id).match_week,
            controller=cx.ctls.get(match_id),
            monitor=cx.monitor(match_id),
            llm=cx.llm_info(),
            max_alerts=max_alerts,
        )

    @app.get("/api/matches/{match_id}/snapshot", response_model=Snapshot)
    def get_snapshot(match_id: int) -> Snapshot:
        return snap(match_id)

    @app.get("/api/matches/{match_id}/history", response_model=History)
    def history(match_id: int, until: float | None = None) -> History:
        clock = cx.clock(match_id)
        eff = clock if until is None else min(until, clock)
        return cx.runtime(match_id).history(eff, clamped=until is not None and until > clock)

    @app.get("/api/matches/{match_id}/squad", response_model=Squad)
    def squad(match_id: int) -> Squad:
        sv = cx.svc(match_id)
        clock = cx.clock(match_id)
        wid = sv.env.hot.latest_window_id(match_id, 15, as_of_second=clock)
        rows = sv.env.hot.window(match_id, wid) if wid else None
        return cx.runtime(match_id).squad(clock, rows)

    @app.get("/api/matches/{match_id}/summaries", response_model=list[SummaryOut])
    def summaries(match_id: int) -> list[SummaryOut]:
        clock = cx.clock(match_id)
        out = cx.svc(match_id).env.hot.summaries(match_id, as_of_second=clock, last_n=1000)
        return [
            SummaryOut(
                id=x.id,
                window_start=x.window_start,
                window_end=x.window_end,
                state_version=x.state_version,
                text=x.text,
                source_row_ids=list(x.source_row_ids),
            )
            for x in out
        ]

    @app.get("/api/matches/{match_id}/recap", response_model=Recap)
    def recap(match_id: int) -> Recap:
        """Full-time recap; unavailable until the replay reaches the final whistle (rule 1)."""
        rt = cx.runtime(match_id)
        clock = cx.clock(match_id)
        fold = rt.fold(clock)
        alerts = [o for o in fold.outputs if isinstance(o, Alert)]
        return build_recap(rt.ctx, rt.events, alerts, until=clock, match_end=rt.duration)

    @app.get("/api/matches/{match_id}/fingerprint", response_model=Fingerprint)
    def fingerprint(match_id: int) -> Fingerprint:
        return live_fingerprint(cx.svc(match_id).redis, match_id)

    @app.post("/api/matches/{match_id}/fingerprint/recompute", response_model=Fingerprint)
    def fingerprint_recompute(match_id: int, req: FingerprintRequest) -> Fingerprint:
        clock = cx.clock(match_id)
        if req.at > clock + 60:
            raise HTTPException(422, "boundary is after the current replay position")
        return cx.runtime(match_id).fingerprint_recomputed(clock, req.at)

    @app.post("/api/matches/{match_id}/ask", response_model=SSEAnswer)
    def ask(match_id: int, req: AskRequest) -> SSEAnswer:
        sv = cx.svc(match_id)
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
            trace_id = (
                format(span.get_span_context().trace_id, "032x")
                if span.get_span_context().is_valid
                else None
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
                "record": {**record_json(outcome), "trace_id": trace_id},
            }
            sv.redis.rpush(answers_log_key(match_id), json.dumps(body))
            sv.redis.publish(
                events_channel(match_id), json.dumps({**body, "trace": current_carrier()})
            )
        return SSEAnswer.model_validate(body)

    @app.get("/api/session", response_model=SessionOut)
    def current_session() -> SessionOut:
        cur = cx.sessions.current if cx.sessions is not None else None
        if cur is None:
            return SessionOut(match_id=None, status=None, can_start=cx.sessions is not None)
        return SessionOut(match_id=cur.match_id, status=cur.ctl.status, can_start=True)

    @app.post("/api/matches/{match_id}/session", response_model=SessionOut)
    def start_session(match_id: int, req: SessionRequest) -> SessionOut:
        if cx.sessions is None:
            raise HTTPException(409, "this process cannot start replays (run `make demo`)")
        m = cx.match(match_id)
        if s.splits.split_of(m.match_week) == "train":
            raise HTTPException(
                403, "training match: the xT grid was fitted on weeks 1-19 (ADR-008)"
            )
        sess = cx.sessions.start(
            match_id, speed=float("inf") if req.speed is None else req.speed, paused=req.paused
        )
        cx.register(sess)
        return SessionOut(match_id=match_id, status=sess.ctl.status, can_start=True)

    @app.post("/api/matches/{match_id}/control", response_model=ControlResult)
    def control(match_id: int, req: ControlRequest) -> ControlResult:
        ctl = cx.ctls.get(match_id)
        if ctl is None:
            raise HTTPException(409, "no replay controller for this match in this process")
        if req.action == "pause":
            ctl.pause()
        elif req.action == "resume":
            ctl.resume()
        elif req.action == "speed":
            ctl.set_speed(float("inf") if not req.value else req.value)
        else:
            ctl.seek(max(0.0, req.value or 0.0))  # match seconds
        return ControlResult(ok=True, action=req.action, status=ctl.status)

    @app.get("/api/matches/{match_id}/events")
    async def events(match_id: int) -> EventSourceResponse:
        cx.svc(match_id)
        cx.monitor(match_id)
        r = aioredis.from_url(s.redis_url)
        ps = r.pubsub()
        await ps.subscribe(events_channel(match_id), alert_channel(match_id))
        ev_chan = events_channel(match_id).encode()

        async def gen() -> AsyncIterator[dict[str, str]]:
            last_tick = 0.0
            try:
                while True:
                    msg = await ps.get_message(ignore_subscribe_messages=True, timeout=0.25)
                    if msg is not None and msg.get("type") == "message":
                        env = json.loads(msg["data"])  # pyright: ignore[reportArgumentType]
                        if msg["channel"] != ev_chan:
                            if "reset" in env:  # hot state rebuilt from kick-off (start or seek)
                                yield {
                                    "event": "reset",
                                    "data": json.dumps({"type": "reset", "epoch": env["reset"]}),
                                }
                            continue
                        kind = env.get("type", "answer")
                        if kind == "alert":
                            with tracer().start_as_current_span(
                                "sse.deliver", context=context_from_carrier(env.get("trace"))
                            ) as sp:
                                fired = env.get("fired_ns")
                                if fired:
                                    ms = (time.time_ns() - int(fired)) / 1e6
                                    cx.delivery_ms.append(ms)
                                    sp.set_attribute("xt.delivery_ms", ms)
                                    if cx.delivery_log is not None:
                                        with cx.delivery_log.open("a") as f:
                                            f.write(
                                                json.dumps(
                                                    {
                                                        "alert_id": env["alert"]["id"],
                                                        "delivery_ms": ms,
                                                    }
                                                )
                                                + "\n"
                                            )
                        env.pop("trace", None)
                        env.pop("fired_ns", None)
                        yield {"event": kind, "data": json.dumps(env)}
                    if time.monotonic() - last_tick >= 1.0:
                        last_tick = time.monotonic()
                        tick = await asyncio.to_thread(snap, match_id, max_alerts=0)
                        yield {"event": "tick", "data": tick.model_dump_json()}
            finally:
                await ps.unsubscribe()
                await ps.aclose()
                await r.aclose()

        return EventSourceResponse(gen())

    # --- cold store (as-of, clamped to the replayed match's date) -----------------------------

    @app.get("/api/cold/team/{team_id}", response_model=ColdTeam)
    def cold_team(team_id: int, match_id: int, as_of: AsOfDate) -> ColdTeam:
        sv = cx.svc(match_id)
        if team_id not in sv.match.team_ids:
            raise HTTPException(422, "team is not in the replayed match")
        d, clamped = cx.as_of(match_id, as_of)
        a = AsOf(d)
        cold = sv.env.cold
        season = cold.team_season_to_date(team_id, as_of=a)
        return ColdTeam(
            team_id=team_id,
            as_of=d,
            as_of_clamped=clamped,
            boundary_note=(
                f"Showing {season.n_matches} matches before {d.strftime('%-d %b %Y')}; "
                "nothing on or after this date."
            ),
            season=season,
            recent=cold.team_recent_matches(team_id, as_of=a, limit=6),
            baselines=[cold.channel_baseline(team_id, c.value, as_of=a) for c in CHANNELS],
        )

    @app.get("/api/cold/player/{player_id}", response_model=ColdPlayer)
    def cold_player(player_id: int, match_id: int, as_of: AsOfDate) -> ColdPlayer:
        d, clamped = cx.as_of(match_id, as_of)
        return ColdPlayer(
            as_of=d,
            as_of_clamped=clamped,
            player=cx.svc(match_id).env.cold.player_season_to_date(player_id, as_of=AsOf(d)),
        )

    @app.get("/api/cold/search", response_model=ColdSearch)
    def cold_search(
        q: str, match_id: int, as_of: AsOfDate, team_id: int | None = None, k: int = 5
    ) -> ColdSearch:
        sv = cx.svc(match_id)
        d, clamped = cx.as_of(match_id, as_of)
        emb = sv.env.embedder
        if emb is None:
            raise HTTPException(503, "no embedder configured")
        hits = sv.env.cold.search_narratives(
            emb.embed_query(q),
            as_of=AsOf(d),
            k=max(1, min(k, 20)),
            team_ids=[team_id] if team_id else None,
        )
        return ColdSearch(
            as_of=d,
            as_of_clamped=clamped,
            query=q,
            hits=[SearchHit(**h.model_dump(), similarity=round(1 - h.distance, 4)) for h in hits],
            note=(
                f"Embedder: {emb.model_name}. Phase 1 ranking is weak on templated text; "
                "a reranker arrives in Phase 2."
            ),
        )

    # --- evidence (citation resolution) --------------------------------------------------------

    @app.get("/api/evidence/{citation_id:path}", response_model=EvidenceOut)
    def evidence(citation_id: str, match_id: int) -> EvidenceOut:
        return resolve_evidence(cx, match_id, citation_id)

    # --- observability ------------------------------------------------------------------------

    @app.get("/api/traces/{trace_id}", response_model=TraceOut)
    def get_trace(trace_id: str) -> TraceOut:
        spans: list[SpanOut] = []
        if s.trace_dir.exists():
            for f in sorted(s.trace_dir.glob("*.jsonl")):
                with f.open(encoding="utf-8") as fh:
                    for line in fh:
                        if trace_id not in line:
                            continue
                        rec = json.loads(line)
                        if rec["trace_id"] != trace_id:
                            continue
                        spans.append(
                            SpanOut(
                                span_id=rec["span_id"],
                                parent_id=rec["parent_id"],
                                name=rec["name"],
                                start_ns=rec["start_ns"],
                                duration_ms=round((rec["end_ns"] - rec["start_ns"]) / 1e6, 3),
                                attributes={
                                    k: v
                                    for k, v in rec["attributes"].items()
                                    if not k.startswith("langfuse.observation.input")
                                },
                            )
                        )
        spans.sort(key=lambda x: x.start_ns)
        url = None
        if s.langfuse_public_key:
            url = f"{s.langfuse_host.rstrip('/')}/project/{s.langfuse_project_id}/traces/{trace_id}"
        return TraceOut(trace_id=trace_id, spans=spans, langfuse_url=url)

    @app.get("/api/system/metrics", response_model=SystemMetrics)
    def system_metrics(match_id: int) -> SystemMetrics:
        mon = cx.monitor(match_id)
        items = cx.outcomes(match_id)
        counts = {"verified": 0, "repaired": 0, "fallback": 0, "insufficient": 0}
        log: list[OutcomeLogItem] = []
        for it in items:
            rec = it["record"]
            counts[rec["outcome"]] = counts.get(rec["outcome"], 0) + 1
            log.append(
                OutcomeLogItem(
                    kind=rec["kind"],
                    outcome=rec["outcome"],
                    fallback_reason=rec.get("fallback_reason"),
                    ref=it["_ref"],
                    as_of_minute=it["answer"]["as_of_minute"],
                    degraded=it["answer"]["degraded"],
                )
            )
        log.sort(key=lambda x: x.as_of_minute)
        return SystemMetrics(
            freshness=_stats(list(mon.samples)),
            events_per_sec=mon.events_per_sec(),
            delivery=_stats(list(cx.delivery_ms)),
            verifier=counts,
            recent_outcomes=log[-30:],
            dlq=mon.dlq,
            cache="not built yet (Phase 2)",
            llm=cx.llm_info(),
            chaos_enabled=s.dev_chaos,
        )

    @app.post("/api/dev/chaos/llm", response_model=ChaosState)
    def chaos(req: ChaosRequest) -> ChaosState:
        if not s.dev_chaos:
            raise HTTPException(404, "Not Found")
        if cx.llm is None:
            cx.llm = make_llm(s)
        if not isinstance(cx.llm, ChaosLLMClient):
            raise HTTPException(409, "the LLM client in this process is not chaos-enabled")
        cx.llm.arm(req.mode)
        return ChaosState(mode=req.mode)

    # --- OpenAPI: add SSE payload models as components (docs/FRONTEND_API.md section C) --------

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
        comps = schema.setdefault("components", {}).setdefault("schemas", {})
        for name, body in sse_components().items():
            comps.setdefault(name, body)
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]

    if WEB_DIR.exists():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


# --- evidence resolution -------------------------------------------------------------------


def _hot_evidence(cx: AppCtx, match_id: int, cid: str, clock: float) -> EvidenceOut:
    fold = cx.runtime(match_id).fold(clock)
    as_of = f"match_second {clock:.0f}"
    parts = cid.split("|")
    if len(parts) >= 3 and parts[1] == "state":
        version = int(parts[2].lstrip("v"))
        snap = next(
            (
                o
                for o in fold.outputs
                if isinstance(o, GameStateSnapshot) and o.state_version == version
            ),
            None,
        )
        if snap is None:
            return EvidenceOut(
                id=cid,
                store="hot",
                kind="state",
                label="Game state",
                keys={"state_version": str(version)},
                as_of=as_of,
                available=False,
                note="not reached at the current replay position",
            )
        return EvidenceOut(
            id=cid,
            store="hot",
            kind="state",
            label=f"Game state v{version} ({snap.reason})",
            keys={"state_version": str(version), "reason": snap.reason},
            window=EvidenceWindow(start=snap.match_second, end=snap.match_second, size_min=0),
            as_of=as_of,
            available=True,
            details=json.loads(snap.model_dump_json()),
        )
    for o in fold.outputs:
        if isinstance(o, MetricRow) and o.id == cid:
            return EvidenceOut(
                id=cid,
                store="hot",
                kind="metric_row",
                label=f"{o.name}{' · ' + o.channel if o.channel else ''}",
                keys={
                    "match_id": str(o.match_id),
                    "window_id": o.window_id,
                    "metric": o.metric,
                    "team_id": str(o.team_id),
                },
                value=o.value,
                window=EvidenceWindow(
                    start=o.window_start, end=o.window_end, size_min=o.window_size_min
                ),
                match=EvidenceMatch(match_id=o.match_id, match_date=cx.match(match_id).match_date),
                as_of=as_of,
                available=True,
                details={
                    "state_version": o.state_version,
                    "scope": o.scope,
                    "player_id": o.player_id,
                },
            )
        if isinstance(o, WindowSummary) and o.id == cid:
            return EvidenceOut(
                id=cid,
                store="hot",
                kind="summary",
                label="Window summary (template)",
                keys={"id": o.id},
                text=o.text,
                window=EvidenceWindow(start=o.window_start, end=o.window_end, size_min=5),
                as_of=as_of,
                available=True,
                details={"source_row_ids": list(o.source_row_ids)},
            )
        if isinstance(o, Alert) and o.id == cid:
            ev = o.evidence
            return EvidenceOut(
                id=cid,
                store="hot",
                kind="alert",
                label=f"{o.type} · {o.channel}",
                keys={"id": o.id},
                value=ev.value,
                window=EvidenceWindow(start=ev.window_start, end=ev.window_end, size_min=10),
                as_of=as_of,
                available=True,
                details=json.loads(o.model_dump_json()),
            )
    return EvidenceOut(
        id=cid,
        store="hot",
        kind="unknown",
        label="Hot row",
        keys={"id": cid},
        as_of=as_of,
        available=False,
        note="no such row at or before the current replay position",
    )


def _cold_evidence(cx: AppCtx, match_id: int, cid: str) -> EvidenceOut:
    d = cx.match(match_id).match_date
    a = AsOf(d)
    cold = cx.svc(match_id).env.cold
    kind, _, rest = cid.partition(":")
    p = rest.split(":")
    na = EvidenceOut(
        id=cid,
        store="cold",
        kind=kind,
        label=kind,
        keys={"id": cid},
        as_of=d.isoformat(),
        available=False,
        note="no such row before the replayed match date",
    )
    if kind == "tms" and len(p) == 2:
        row = cold.team_match_row(int(p[0]), int(p[1]), as_of=a)
        if row is None:
            return na
        return EvidenceOut(
            id=cid,
            store="cold",
            kind="team_match",
            label=f"{row.team_name} v {row.opponent_name}",
            keys={"match_id": p[0], "team_id": p[1]},
            value=row.xt_conc_total,
            match=EvidenceMatch(match_id=row.match_id, match_date=row.match_date),
            as_of=d.isoformat(),
            available=True,
            details=json.loads(row.model_dump_json()),
        )
    if kind == "sub" and len(p) == 3:
        sub = cold.substitution_row(int(p[0]), int(p[1]), int(p[2]), as_of=a)
        if sub is None:
            return na
        return EvidenceOut(
            id=cid,
            store="cold",
            kind="substitution",
            label=f"Substitution {sub.minute}'",
            keys={"match_id": p[0], "team_id": p[1], "seq": p[2]},
            match=EvidenceMatch(match_id=sub.match_id, match_date=sub.match_date),
            as_of=d.isoformat(),
            available=True,
            details=json.loads(sub.model_dump_json()),
        )
    if kind == "card" and len(p) >= 2:
        card = cold.card_row(int(p[0]), ":".join(p[1:]), as_of=a)
        if card is None:
            return na
        return EvidenceOut(
            id=cid,
            store="cold",
            kind="card",
            label=card.card,
            keys={"match_id": p[0]},
            match=EvidenceMatch(match_id=card.match_id, match_date=card.match_date),
            as_of=d.isoformat(),
            available=True,
            details=json.loads(card.model_dump_json()),
        )
    if kind == "narr":
        hit = cold.narrative(cid, as_of=a)
        if hit is None:
            return na
        return EvidenceOut(
            id=cid,
            store="cold",
            kind="narrative",
            label="Match narrative (template)",
            keys={"id": cid},
            text=hit.text,
            match=EvidenceMatch(match_id=hit.match_id, match_date=hit.match_date),
            as_of=d.isoformat(),
            available=True,
            details={"source_row_ids": list(hit.source_row_ids)},
        )
    if kind in ("std", "subs") and p:
        team = int(p[0])
        std = cold.team_season_to_date(team, as_of=a)
        return EvidenceOut(
            id=cid,
            store="cold",
            kind="season_to_date",
            label=f"Season to date ({std.n_matches} matches)",
            keys={"team_id": p[0]},
            value=std.ppda,
            as_of=d.isoformat(),
            available=std.n_matches > 0,
            details=json.loads(std.model_dump_json()),
        )
    return na


def resolve_evidence(cx: AppCtx, match_id: int, cid: str) -> EvidenceOut:
    if ":" in cid.split("|", 1)[0] and not cid.split("|", 1)[0].isdigit():
        return _cold_evidence(cx, match_id, cid)
    if not cid.startswith(f"{match_id}|"):
        raise HTTPException(422, "hot citation for a different match")
    return _hot_evidence(cx, match_id, cid, cx.clock(match_id))
