"""Per-match runtime for the API: the event log plus in-process folds of the pure engine.

The hot store keeps only the last 15 match-minutes, and the UI also needs the whole
match so far (timelines), recent raw events (pitch marks), squad minutes and a
fingerprint it can recompute. All of these come from folding the **same**
``StreamProcessor`` (engine plus detectors) over the events up to the current replay
position. That is the consumer's code path, so the values equal what the hot store held
(tested).

Every public method takes ``until``, which callers clamp to the replay position (frontend
rule 1). Nothing here writes to the hot store.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from xtactician.api.models import (
    Fingerprint,
    History,
    HistoryMinute,
    HistoryTeamMinute,
    RecentEvent,
    Squad,
    SquadPlayer,
    SquadTeam,
    StateMark,
)
from xtactician.data.clock import assign_match_seconds, display_minute
from xtactician.data.pitch import CHANNELS
from xtactician.detectors.base import Alert
from xtactician.features.context import MatchContext
from xtactician.features.engine import FeatureEngine
from xtactician.features.events import CARD_RED, NormEvent, normalize
from xtactician.features.outputs import MetricRow, WindowSummary
from xtactician.features.state import GameStateSnapshot
from xtactician.replay.messages import EventMessage
from xtactician.stores.hot import HotKeys, row_value
from xtactician.stream.processor import DetectorFactory, StreamOutput, StreamProcessor
from xtactician.xt.model import XTGrid

MARK_TYPES = frozenset(
    {
        "Pass",
        "Carry",
        "Shot",
        "Pressure",
        "Duel",
        "Interception",
        "Ball Recovery",
        "Clearance",
        "Foul Committed",
        "Dribble",
        "Block",
        "Goal Keeper",
        "Miscontrol",
        "Dispossessed",
    }
)
RETENTION_S = 900


@dataclass(slots=True)
class Fold:
    outputs: list[StreamOutput]
    engine: FeatureEngine
    until: float


def _ch(rows: Mapping[str, MetricRow], team: int, name: str) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for c in CHANNELS:
        r = rows.get(f"team:{team}:{name}:{c.value}")
        out[c.value] = None if r is None else r.value
    return out


def _v(rows: Mapping[str, MetricRow], team: int, name: str) -> float | None:
    r = rows.get(f"team:{team}:{name}")
    return None if r is None else r.value


def canonical_sha(
    windows: Mapping[str, Mapping[str, str]],
    alerts: Mapping[str, str],
    summaries: Mapping[str, str],
    states: Mapping[str, str],
) -> str:
    body = json.dumps(
        {
            "windows": {w: dict(sorted(m.items())) for w, m in sorted(windows.items())},
            "alerts": dict(sorted(alerts.items())),
            "summaries": dict(sorted(summaries.items())),
            "states": dict(sorted(states.items())),
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(body.encode()).hexdigest()


class MatchRuntime:
    def __init__(
        self,
        ctx: MatchContext,
        grid: XTGrid,
        raw_events: Sequence[Mapping[str, Any]],
        detectors: DetectorFactory,
        *,
        engine_config: Any = None,
    ) -> None:
        self.ctx = ctx
        self.grid = grid
        self.raw = list(raw_events)
        secs = assign_match_seconds(self.raw)
        self.seconds = secs
        self.events: list[NormEvent] = [
            normalize(r, s) for r, s in zip(self.raw, secs, strict=True)
        ]
        self.detectors = detectors
        self.engine_config = engine_config
        self.duration = secs[-1] if secs else 0.0
        self._cache: OrderedDict[int, Fold] = OrderedDict()
        self._lock = threading.Lock()

    # --- prefix folds ----------------------------------------------------------------------

    def prefix_len(self, until: float) -> int:
        """Number of events with ``match_second <= until`` (what the consumer has applied)."""
        return bisect.bisect_right(self.seconds, until)

    def fold(self, until: float) -> Fold:
        n = self.prefix_len(until)
        with self._lock:
            hit = self._cache.get(n)
            if hit is not None:
                self._cache.move_to_end(n)
                return hit
        proc = StreamProcessor(self.ctx, self.grid, self.engine_config, self.detectors)
        outputs: list[StreamOutput] = []
        mid = self.ctx.match_id
        for i in range(n):
            outputs += proc.handle(EventMessage(mid, 0, self.seconds[i], self.raw[i], 0)).outputs
        assert proc.engine is not None or n == 0
        fold = Fold(outputs, proc.engine or FeatureEngine(self.ctx, self.grid), until)
        with self._lock:
            self._cache[n] = fold
            while len(self._cache) > 6:
                self._cache.popitem(last=False)
        return fold

    # --- views -----------------------------------------------------------------------------

    def display_minute(self, until: float) -> tuple[str, int]:
        n = self.prefix_len(until)
        if n == 0:
            return "1'", 0
        e = self.events[n - 1]
        return display_minute(e.period, e.minute), e.period

    def recent_events(self, until: float, limit: int = 40) -> list[RecentEvent]:
        n = self.prefix_len(until)
        out: list[RecentEvent] = []
        for e in reversed(self.events[:n]):
            if e.type not in MARK_TYPES or e.location is None:
                continue
            out.append(
                RecentEvent(
                    index=e.index,
                    match_second=e.match_second,
                    minute=e.minute,
                    type=e.type,
                    team_id=e.team_id,
                    player=e.player_name,
                    x=e.location[0],
                    y=e.location[1],
                )
            )
            if len(out) >= limit:
                break
        out.reverse()
        return out

    def history(self, until: float, *, clamped: bool, window_min: int = 5) -> History:
        fold = self.fold(until)
        by_window: dict[str, dict[str, MetricRow]] = {}
        for o in fold.outputs:
            if isinstance(o, MetricRow) and o.scope == "team" and o.window_size_min == window_min:
                by_window.setdefault(o.window_id, {})[o.metric] = o
        minutes: list[HistoryMinute] = []
        for wid, rows in by_window.items():
            any_row = next(iter(rows.values()))
            teams: dict[str, HistoryTeamMinute] = {}
            for t in self.ctx.team_ids:
                teams[str(t)] = HistoryTeamMinute(
                    xt_gen_total=_v(rows, t, "xt_gen_total"),
                    xt_conc_total=_v(rows, t, "xt_conc_total"),
                    xt_gen_by_channel=_ch(rows, t, "xt_gen"),
                    xt_conc_by_channel=_ch(rows, t, "xt_conc"),
                    ppda=_v(rows, t, "ppda"),
                    ppda_passes=_v(rows, t, "ppda_passes"),
                    ppda_def_actions=_v(rows, t, "ppda_def_actions"),
                    pressures_per_min=_v(rows, t, "pressures_per_min"),
                    def_height_m_proxy=_v(rows, t, "def_height_m_proxy"),
                    def_height_n=_v(rows, t, "def_height_n"),
                )
            minutes.append(
                HistoryMinute(
                    minute=int(-(-any_row.window_end // 60)),
                    window_id=wid,
                    window_start=any_row.window_start,
                    window_end=any_row.window_end,
                    teams=teams,
                )
            )
        minutes.sort(key=lambda m: m.window_end)
        marks = [
            StateMark(match_second=o.match_second, state_version=o.state_version, reason=o.reason)
            for o in fold.outputs
            if isinstance(o, GameStateSnapshot)
        ]
        return History(
            match_id=self.ctx.match_id,
            until=until,
            clamped=clamped,
            window_min=window_min,
            minutes=minutes,
            state_marks=marks,
        )

    def squad(self, until: float, w15_rows: Mapping[str, Mapping[str, Any]] | None) -> Squad:
        fold = self.fold(until)
        st = fold.engine.state
        n = self.prefix_len(until)
        exits: dict[int, float] = {}
        for e in self.events[:n]:
            if e.type == "Substitution" and e.player_id is not None:
                exits[e.player_id] = e.match_second
            if e.card in CARD_RED and e.player_id is not None:
                exits.setdefault(e.player_id, e.match_second)
        teams: list[SquadTeam] = []
        for t in self.ctx.team_ids:
            sq = st.squads[t]
            players: list[SquadPlayer] = []
            for p in self.ctx.team(t).roster:
                pid = p.player_id
                if pid in sq.sent_off:
                    status = "sent_off"
                elif pid in sq.on_pitch:
                    status = "on_pitch"
                elif pid in sq.subbed_off:
                    status = "subbed_off"
                elif pid in sq.bench():
                    status = "bench"
                else:
                    continue
                entry = st.entry_second.get(pid)
                played = 0.0 if entry is None else (exits.get(pid, until) - entry) / 60
                fr = (w15_rows or {}).get(f"player:{pid}:fatigue_ratio")
                act = (w15_rows or {}).get(f"player:{pid}:actions")
                players.append(
                    SquadPlayer(
                        player_id=pid,
                        name=p.name,
                        status=status,
                        minutes_played=round(max(0.0, played), 1),  # type: ignore[arg-type]
                        yellow_cards=st.yellows.get(pid, 0),
                        sent_off=pid in st.reds,
                        fatigue_ratio=None if fr is None else fr.get("v"),
                        actions_15=None if act is None else act.get("v"),
                    )
                )
            teams.append(
                SquadTeam(
                    team_id=t,
                    name=self.ctx.team(t).name,
                    subs_used=sq.subs_used,
                    subs_remaining=max(0, 3 - sq.subs_used),
                    bench_is_approximate=self.ctx.bench_is_approximate,
                    players=players,
                )
            )
        return Squad(
            match_id=self.ctx.match_id, match_second=until, state_version=st.version, teams=teams
        )

    # --- determinism fingerprint ------------------------------------------------------------

    @staticmethod
    def select_canonical(
        boundary: float,
        windows: Mapping[str, Mapping[str, str]],
        window_ends: Mapping[str, float],
        alerts: Mapping[str, str],
        alert_secs: Mapping[str, float],
        summaries: Mapping[str, str],
        summary_ends: Mapping[str, float],
        states: Mapping[str, str],
        state_secs: Mapping[str, float],
    ) -> tuple[dict[str, Mapping[str, str]], dict[str, str], dict[str, str], dict[str, str]]:
        w = {
            k: v for k, v in windows.items() if boundary - RETENTION_S <= window_ends[k] <= boundary
        }
        a = {k: v for k, v in alerts.items() if alert_secs[k] <= boundary}
        s = {k: v for k, v in summaries.items() if summary_ends[k] <= boundary}
        st = {k: v for k, v in states.items() if state_secs[k] < boundary}
        return w, a, s, st

    def fingerprint_from_outputs(
        self, outputs: Sequence[StreamOutput], boundary: float
    ) -> tuple[str, int]:
        windows: dict[str, dict[str, str]] = {}
        ends: dict[str, float] = {}
        alerts: dict[str, str] = {}
        asecs: dict[str, float] = {}
        sums: dict[str, str] = {}
        sends: dict[str, float] = {}
        states: dict[str, str] = {}
        ssecs: dict[str, float] = {}
        for o in outputs:
            if isinstance(o, MetricRow):
                windows.setdefault(o.window_id, {})[o.metric] = row_value(o)
                ends[o.window_id] = o.window_end
            elif isinstance(o, Alert):
                alerts[o.id], asecs[o.id] = o.model_dump_json(), o.match_second
            elif isinstance(o, WindowSummary):
                sums[o.id], sends[o.id] = o.model_dump_json(), o.window_end
            else:
                states[str(o.state_version)], ssecs[str(o.state_version)] = (
                    o.model_dump_json(),
                    o.match_second,
                )
        w, a, s, st = self.select_canonical(
            boundary, windows, ends, alerts, asecs, sums, sends, states, ssecs
        )
        return canonical_sha(w, a, s, st), len(w)

    def fingerprint_recomputed(self, until: float, boundary: int) -> Fingerprint:
        t0 = time.monotonic()
        # a fresh, uncached fold: the point is to recompute from scratch
        proc = StreamProcessor(self.ctx, self.grid, self.engine_config, self.detectors)
        outputs: list[StreamOutput] = []
        for i in range(self.prefix_len(until)):
            outputs += proc.handle(
                EventMessage(self.ctx.match_id, 0, self.seconds[i], self.raw[i], 0)
            ).outputs
        sha, n = self.fingerprint_from_outputs(outputs, boundary)
        return Fingerprint(
            match_id=self.ctx.match_id,
            at_boundary=boundary,
            sha256=sha,
            n_windows=n,
            source="recomputed",
            available=True,
            elapsed_ms=round((time.monotonic() - t0) * 1000, 1),
        )


def live_fingerprint(r: Any, match_id: int) -> Fingerprint:
    """Fingerprint of the live hot store at its newest window boundary.

    Only the newest boundary is comparable: eviction keeps exactly the windows that end in
    ``[newest - 900, newest]``. The read retries if the stream advances mid-read.
    """
    k = HotKeys(match_id)
    for _ in range(5):
        win = r.zrange(k.windows, 0, -1, withscores=True)
        if not win:
            return Fingerprint(
                match_id=match_id,
                at_boundary=0,
                sha256=None,
                n_windows=0,
                source="live",
                available=False,
                note="no closed windows yet",
            )
        ends = {m.decode(): float(sc) for m, sc in win}
        boundary = max(ends.values())
        windows = {
            w: {f.decode(): v.decode() for f, v in r.hgetall(k.window(w)).items()} for w in ends
        }
        alerts = {a.decode(): v.decode() for a, v in r.hgetall(k.alerts).items()}
        asecs = {a.decode(): float(sc) for a, sc in r.zrange(k.alert_idx, 0, -1, withscores=True)}
        sums = {a.decode(): v.decode() for a, v in r.hgetall(k.summaries).items()}
        sends = {a.decode(): float(sc) for a, sc in r.zrange(k.summary_idx, 0, -1, withscores=True)}
        states = {a.decode(): v.decode() for a, v in r.hgetall(k.state_log).items()}
        ssecs = {key: json.loads(v)["match_second"] for key, v in states.items()}
        again = r.zrange(k.windows, -1, -1, withscores=True)
        if again and float(again[0][1]) == boundary and all(a in asecs for a in alerts):
            w, a, s, st = MatchRuntime.select_canonical(
                boundary, windows, ends, alerts, asecs, sums, sends, states, ssecs
            )
            return Fingerprint(
                match_id=match_id,
                at_boundary=int(boundary),
                sha256=canonical_sha(w, a, s, st),
                n_windows=len(w),
                source="live",
                available=True,
            )
    return Fingerprint(
        match_id=match_id,
        at_boundary=0,
        sha256=None,
        n_windows=0,
        source="live",
        available=False,
        note="stream advanced during the read; pause the replay to compare",
    )
