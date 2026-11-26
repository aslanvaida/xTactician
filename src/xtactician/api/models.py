"""API response and SSE payload models (docs/FRONTEND_API.md). These are what the generated
TypeScript types are built from (`make web-types`).

SSE payloads are not HTTP responses, so FastAPI would not include them in the schema on
its own. ``sse_components()`` returns their JSON schemas and ``api.app`` adds them to
``components.schemas`` in a custom ``openapi()``. They appear as ``SSETick``,
``SSEAlert``, ``SSEAnswer`` and ``SSEReset``.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from xtactician.detectors.base import Alert
from xtactician.generation.schema import SubstitutionSuggestion, TacticalAnswer
from xtactician.stores.cold import (
    ChannelBaseline,
    NarrativeHit,
    PlayerSeasonToDate,
    TeamMatchRow,
    TeamSeasonToDate,
)

Split = Literal["train", "dev", "test"]
ReplayStatus = Literal["idle", "playing", "paused", "seeking", "finished"]


class TeamRefOut(BaseModel):
    id: int
    name: str


class MatchListItem(BaseModel):
    """Lobby row. Deliberately has no score or result fields (frontend rule 1)."""

    match_id: int
    match_date: date
    match_week: int
    home_team: TeamRefOut
    away_team: TeamRefOut
    split: Split
    selectable: bool
    disabled_reason: str | None = None


class AttemptOut(BaseModel):
    kind: str
    model: str | None
    input_tokens: int
    output_tokens: int
    latency_ms: float
    error: str | None
    verified: bool | None
    problems: list[str]


class GenerationRecordOut(BaseModel):
    kind: str
    prompt_id: str
    context_tokens: int
    fact_refs: list[str]
    tool_calls: list[str]
    outcome: Literal["verified", "repaired", "fallback", "insufficient"]
    fallback_reason: str | None
    total_ms: float
    attempts: list[AttemptOut]
    trace_id: str | None = None


class SSEAlert(BaseModel):
    type: Literal["alert"] = "alert"
    alert: Alert
    answer: TacticalAnswer
    record: GenerationRecordOut


class SSEAnswer(BaseModel):
    type: Literal["answer"] = "answer"
    question: str
    answer: TacticalAnswer
    record: GenerationRecordOut


class SSEReset(BaseModel):
    type: Literal["reset"] = "reset"
    epoch: int


class WindowView(BaseModel):
    window_id: str
    window_start: float
    window_end: float
    xt_gen_total: float | None
    xt_conc_total: float | None
    ppda: float | None
    ppda_passes: float | None
    ppda_def_actions: float | None
    pressures_per_min: float | None
    def_height_m_proxy: float | None
    def_height_n: float | None
    xt_conc_by_channel: dict[str, float | None]
    xt_gen_by_channel: dict[str, float | None]
    prog_by_channel: dict[str, float | None]


class TeamView(BaseModel):
    team_id: int
    name: str
    side: Literal["home", "away"]
    goals: int | None = None
    subs_remaining: int | None = None
    sent_off: int | None = None
    windows: dict[str, WindowView]


class ReplayView(BaseModel):
    status: ReplayStatus
    speed: float | None  # None = max
    position: float
    epoch: int
    published: int
    duration: float


class LastEvent(BaseModel):
    index: int
    match_second: float
    producer_ts_ns: int
    written_ts_ns: int


class RecentEvent(BaseModel):
    index: int
    match_second: float
    minute: int
    type: str
    team_id: int
    player: str | None
    x: float | None  # in the acting team's frame (attacking towards x = 120)
    y: float | None


class Snapshot(BaseModel):
    match_id: int
    title: str
    match_date: date
    match_week: int
    match_second: float
    minute: int
    display_minute: str
    period: int
    state_version: int
    state_reason: str | None
    teams: list[TeamView]
    alerts: list[SSEAlert]
    replay: ReplayView | None = None
    llm: dict[str, Any]
    server_ts_ns: int
    last_event: LastEvent | None = None
    recent_events: list[RecentEvent] = []


class SSETick(Snapshot):
    """The 1 s ``tick`` event: a ``Snapshot`` without the alert history."""


class HistoryTeamMinute(BaseModel):
    xt_gen_total: float | None
    xt_conc_total: float | None
    xt_gen_by_channel: dict[str, float | None]
    xt_conc_by_channel: dict[str, float | None]
    ppda: float | None
    ppda_passes: float | None
    ppda_def_actions: float | None
    pressures_per_min: float | None
    def_height_m_proxy: float | None
    def_height_n: float | None


class HistoryMinute(BaseModel):
    minute: int
    window_id: str
    window_start: float
    window_end: float
    teams: dict[str, HistoryTeamMinute]  # team_id (as a string key) -> metrics


class StateMark(BaseModel):
    match_second: float
    state_version: int
    reason: str


class History(BaseModel):
    match_id: int
    until: float
    clamped: bool
    window_min: int
    minutes: list[HistoryMinute]
    state_marks: list[StateMark]


class SquadPlayer(BaseModel):
    player_id: int
    name: str
    status: Literal["on_pitch", "bench", "subbed_off", "sent_off"]
    minutes_played: float
    yellow_cards: int
    sent_off: bool
    fatigue_ratio: float | None  # action-rate decay proxy; None until enough data
    actions_15: float | None


class SquadTeam(BaseModel):
    team_id: int
    name: str
    subs_used: int
    subs_remaining: int
    bench_is_approximate: bool
    players: list[SquadPlayer]


class Squad(BaseModel):
    match_id: int
    match_second: float
    state_version: int
    teams: list[SquadTeam]


class SummaryOut(BaseModel):
    id: str
    window_start: float
    window_end: float
    state_version: int
    text: str
    source_row_ids: list[str]


class ColdTeam(BaseModel):
    team_id: int
    as_of: date
    as_of_clamped: bool
    boundary_note: str
    season: TeamSeasonToDate
    recent: list[TeamMatchRow]
    baselines: list[ChannelBaseline]


class ColdPlayer(BaseModel):
    as_of: date
    as_of_clamped: bool
    player: PlayerSeasonToDate


class SearchHit(NarrativeHit, frozen=True):
    similarity: float


class ColdSearch(BaseModel):
    as_of: date
    as_of_clamped: bool
    query: str
    hits: list[SearchHit]
    note: str


class EvidenceWindow(BaseModel):
    start: float
    end: float
    size_min: int


class EvidenceMatch(BaseModel):
    match_id: int
    match_date: date | None


class EvidenceOut(BaseModel):
    id: str
    store: Literal["hot", "cold"]
    kind: str
    label: str
    keys: dict[str, str]
    value: float | None = None
    text: str | None = None
    window: EvidenceWindow | None = None
    match: EvidenceMatch | None = None
    as_of: str
    available: bool
    note: str | None = None
    details: dict[str, Any] = {}


class SpanOut(BaseModel):
    span_id: str
    parent_id: str | None
    name: str
    start_ns: int
    duration_ms: float
    attributes: dict[str, Any]


class TraceOut(BaseModel):
    trace_id: str
    spans: list[SpanOut]
    langfuse_url: str | None


class XTGridOut(BaseModel):
    model_version: str
    content_hash: str
    n_x: int
    n_y: int
    grid: list[float]
    training_match_weeks: tuple[int, int]
    n_training_matches: int


class LatencyStats(BaseModel):
    p50_ms: float | None
    p95_ms: float | None
    n: int
    histogram: list[tuple[float, int]] = []  # (bucket upper bound ms, count)


class OutcomeLogItem(BaseModel):
    kind: str
    outcome: str
    fallback_reason: str | None
    ref: str  # alert id, or "ask:{n}"
    as_of_minute: float
    degraded: bool


class SystemMetrics(BaseModel):
    freshness: LatencyStats
    events_per_sec: float | None
    delivery: LatencyStats
    verifier: dict[str, int]
    recent_outcomes: list[OutcomeLogItem]
    dlq: int
    cache: str
    llm: dict[str, Any]
    chaos_enabled: bool


class Fingerprint(BaseModel):
    match_id: int
    at_boundary: int
    sha256: str | None
    n_windows: int
    source: Literal["live", "recomputed"]
    available: bool
    note: str | None = None
    elapsed_ms: float | None = None


class FingerprintRequest(BaseModel):
    at: int


class ChaosRequest(BaseModel):
    mode: Literal["429", "504", "timeout", "off"]


class ChaosState(BaseModel):
    mode: Literal["429", "504", "timeout", "off"]


class AskRequest(BaseModel):
    question: str
    team_id: int | None = None


class ControlRequest(BaseModel):
    action: Literal["pause", "resume", "speed", "seek"]
    value: float | None = None


class SessionRequest(BaseModel):
    speed: float | None = 20.0  # None = max
    paused: bool = False


class SessionOut(BaseModel):
    match_id: int | None
    status: ReplayStatus | None
    can_start: bool


class ControlResult(BaseModel):
    ok: bool
    action: str
    status: ReplayStatus


def sse_components() -> dict[str, Any]:
    """JSON schemas for SSE payloads, for components.schemas (see module docstring)."""
    from pydantic.json_schema import models_json_schema

    _, top = models_json_schema(
        [(m, "serialization") for m in (SSETick, SSEAlert, SSEAnswer, SSEReset)],
        ref_template="#/components/schemas/{model}",
    )
    return dict(top.get("$defs", {}))


_ = SubstitutionSuggestion  # re-exported through TacticalAnswer
