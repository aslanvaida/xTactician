"""Live view of a match for the dashboard: one JSON snapshot built from hot-state reads."""

from __future__ import annotations

import json
from typing import Any

from xtactician.data.pitch import CHANNELS
from xtactician.generation.alert_worker import answers_key
from xtactician.services import MatchServices

TEAM_KEYS = ("xt_gen_total", "xt_conc_total", "ppda", "pressures_per_min", "def_height_m_proxy")


def snapshot(sv: MatchServices, *, controller: Any = None, max_alerts: int = 20) -> dict[str, Any]:
    mid = sv.match.match_id
    hot = sv.env.hot
    clock = hot.clock(mid)
    now = clock[0] if clock else 0.0
    st = hot.state(mid, as_of_second=now) if clock else None
    teams: list[dict[str, Any]] = []
    for team in (sv.match.home, sv.match.away):
        entry: dict[str, Any] = {"team_id": team.team_id, "name": team.name, "windows": {}}
        if st is not None:
            score = dict(st.score)
            sq = next(s for s in st.squads if s.team_id == team.team_id)
            entry.update(
                goals=score[team.team_id],
                subs_remaining=sq.subs_remaining,
                sent_off=len(sq.sent_off),
            )
        for size in (5, 15):
            wid = hot.latest_window_id(mid, size, as_of_second=now) if clock else None
            if wid is None:
                continue
            rows = hot.window(mid, wid)

            def val(
                metric: str, rows: dict[str, Any] = rows, tid: int = team.team_id
            ) -> float | None:
                r = rows.get(f"team:{tid}:{metric}")
                return None if r is None else r["v"]

            entry["windows"][f"w{size:02d}"] = {
                "window_id": wid,
                **{k: val(k) for k in TEAM_KEYS},
                "xt_conc_by_channel": {c.value: val(f"xt_conc:{c.value}") for c in CHANNELS},
            }
        teams.append(entry)
    answers = sv.redis.hgetall(answers_key(mid))
    alerts = sorted(
        (json.loads(v) for v in answers.values()),  # pyright: ignore[reportUnknownArgumentType, reportAttributeAccessIssue]
        key=lambda p: p["alert"]["match_second"],
    )[-max_alerts:]
    out: dict[str, Any] = {
        "match_id": mid,
        "title": f"{sv.match.home.name} v {sv.match.away.name}",
        "match_date": sv.match_date.isoformat(),
        "match_second": now,
        "minute": int(now // 60),
        "period": st.period if st else 0,
        "state_version": st.state_version if st else 0,
        "teams": teams,
        "alerts": alerts,
    }
    if controller is not None:
        out["replay"] = {
            "position": controller.position,
            "epoch": controller.epoch,
            "published": controller.published,
        }
    return out
