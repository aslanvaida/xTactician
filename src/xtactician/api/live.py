"""Live view helpers: the typed snapshot and the in-memory freshness monitor.

Everything is read as of the current hot clock (frontend rule 1). Wall-clock latency
samples arrive over pub/sub from the consumer and live only in memory here (CLAUDE.md
frontend rule 8).
"""

# redis-py ships incomplete type hints (see stores/hot.py)
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

from __future__ import annotations

import json
import threading
import time
from collections import deque
from typing import Any

import redis

from xtactician.api.models import LastEvent, ReplayView, Snapshot, SSEAlert, TeamView, WindowView
from xtactician.api.runtime import MatchRuntime
from xtactician.data.pitch import CHANNELS
from xtactician.generation.alert_worker import answers_key
from xtactician.services import MatchServices
from xtactician.stores.hot import freshness_channel


class FreshnessMonitor:
    """Subscribes to a match's freshness channel; keeps rolling samples in memory."""

    def __init__(self, client: redis.Redis, match_id: int, maxlen: int = 5000) -> None:
        self.match_id = match_id
        self.samples: deque[float] = deque(maxlen=maxlen)
        self.marks: deque[tuple[float, int]] = deque(maxlen=200)  # (wall s, events_total)
        self.last_event: dict[str, Any] | None = None
        self.dlq = 0
        self._ps = client.pubsub()
        self._ps.subscribe(freshness_channel(match_id))
        self._stop = threading.Event()
        threading.Thread(target=self._run, daemon=True, name=f"freshness-{match_id}").start()

    def _run(self) -> None:
        while not self._stop.is_set():
            msg = self._ps.get_message(ignore_subscribe_messages=True, timeout=0.5)
            if msg is None or msg.get("type") != "message":
                continue
            body = json.loads(msg["data"])  # pyright: ignore[reportArgumentType]
            self.samples.extend(float(x) for x in body.get("samples", []))
            self.last_event = body.get("last_event")
            self.dlq = int(body.get("dlq", 0))
            self.marks.append((time.monotonic(), int(body.get("events_total", 0))))

    def events_per_sec(self, window_s: float = 10.0) -> float | None:
        if len(self.marks) < 2:
            return None
        now = time.monotonic()
        recent = [m for m in self.marks if now - m[0] <= window_s] or list(self.marks)[-2:]
        if len(recent) < 2:
            return None
        (t0, n0), (t1, n1) = recent[0], recent[-1]
        if t1 <= t0 or n1 < n0:
            return None
        return round((n1 - n0) / (t1 - t0), 2)

    def stop(self) -> None:
        self._stop.set()


def _window(rows: dict[str, Any], team: int, wid: str) -> WindowView:
    def v(metric: str) -> float | None:
        r = rows.get(f"team:{team}:{metric}")
        return None if r is None else r["v"]

    any_row = next(iter(rows.values()))
    return WindowView(
        window_id=wid,
        window_start=any_row["ws"],
        window_end=any_row["we"],
        xt_gen_total=v("xt_gen_total"),
        xt_conc_total=v("xt_conc_total"),
        ppda=v("ppda"),
        ppda_passes=v("ppda_passes"),
        ppda_def_actions=v("ppda_def_actions"),
        pressures_per_min=v("pressures_per_min"),
        def_height_m_proxy=v("def_height_m_proxy"),
        def_height_n=v("def_height_n"),
        xt_conc_by_channel={c.value: v(f"xt_conc:{c.value}") for c in CHANNELS},
        xt_gen_by_channel={c.value: v(f"xt_gen:{c.value}") for c in CHANNELS},
        prog_by_channel={
            c.value: (
                None
                if v(f"prog_passes:{c.value}") is None
                else (v(f"prog_passes:{c.value}") or 0.0) + (v(f"prog_carries:{c.value}") or 0.0)
            )
            for c in CHANNELS
        },
    )


def snapshot(
    sv: MatchServices,
    rt: MatchRuntime,
    *,
    match_week: int,
    controller: Any = None,
    monitor: FreshnessMonitor | None = None,
    llm: dict[str, Any],
    max_alerts: int = 20,
) -> Snapshot:
    mid = sv.match.match_id
    hot = sv.env.hot
    clock = hot.clock(mid)
    now = clock[0] if clock else 0.0
    st = hot.state(mid, as_of_second=now) if clock else None
    teams: list[TeamView] = []
    for side, team in (("home", sv.match.home), ("away", sv.match.away)):
        tv = TeamView(team_id=team.team_id, name=team.name, side=side, windows={})  # type: ignore[arg-type]
        if st is not None:
            score = dict(st.score)
            sq = next(s for s in st.squads if s.team_id == team.team_id)
            tv.goals, tv.subs_remaining, tv.sent_off = (
                score[team.team_id],
                sq.subs_remaining,
                len(sq.sent_off),
            )
        for size in (5, 15):
            wid = hot.latest_window_id(mid, size, as_of_second=now) if clock else None
            if wid is not None:
                rows = hot.window(mid, wid)
                if rows:
                    tv.windows[f"w{size:02d}"] = _window(rows, team.team_id, wid)
        teams.append(tv)
    alerts: list[SSEAlert] = []
    if max_alerts:
        raw = [json.loads(v) for v in sv.redis.hgetall(answers_key(mid)).values()]
        raw = [p for p in raw if p["alert"]["match_second"] <= now]
        raw.sort(key=lambda p: p["alert"]["match_second"])
        alerts = [SSEAlert.model_validate(p) for p in raw[-max_alerts:]]
    shown, period = rt.display_minute(now)
    replay = None
    if controller is not None:
        speed = controller.speed
        replay = ReplayView(
            status=controller.status,
            speed=None if speed == float("inf") else speed,
            position=controller.position,
            epoch=controller.epoch,
            published=controller.published,
            duration=rt.duration,
        )
    last = monitor.last_event if monitor is not None else None
    return Snapshot(
        match_id=mid,
        title=f"{sv.match.home.name} v {sv.match.away.name}",
        match_date=sv.match_date,
        match_week=match_week,
        match_second=now,
        minute=int(now // 60),
        display_minute=shown,
        period=st.period if st else period,
        state_version=st.state_version if st else 0,
        state_reason=st.reason if st else None,
        teams=teams,
        alerts=alerts,
        replay=replay,
        llm=llm,
        server_ts_ns=time.time_ns(),
        last_event=LastEvent.model_validate(last) if last else None,
        recent_events=rt.recent_events(now) if clock else [],
    )
