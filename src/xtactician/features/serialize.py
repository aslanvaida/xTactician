"""Template window summaries (Phase 1: no LLM). Built only from metric rows and game state.

Every number in ``text`` is a rounded copy of a cited metric row value or of the score,
so the claim verifier (M7) can resolve each one.
"""

from __future__ import annotations

from xtactician.features.context import MatchContext
from xtactician.features.outputs import MetricRow, WindowSummary

CHANNEL_LABEL = {
    "left": "left flank",
    "left_half_space": "left half-space",
    "centre": "centre",
    "right_half_space": "right half-space",
    "right": "right flank",
}


def _fmt(v: float | None, digits: int) -> str:
    return "n/a" if v is None else f"{v:.{digits}f}"


def build_summary(
    ctx: MatchContext,
    rows: dict[str, MetricRow],
    window_id: str,
    window_start: float,
    window_end: float,
    state_version: int,
    score: tuple[tuple[int, int], ...],
) -> WindowSummary:
    """One- or two-sentence summary of a 5-minute window. ``rows`` is keyed by metric."""
    used: list[str] = []

    def row(team: int, name: str, ch: str | None = None) -> MetricRow:
        key = f"team:{team}:{name}" + (f":{ch}" if ch else "")
        r = rows[key]
        used.append(r.id)
        return r

    parts: list[str] = []
    for team in ctx.team_ids:
        name = ctx.team(team).name
        total = row(team, "xt_gen_total").value or 0.0
        best = max(
            (row(team, "xt_gen", c) for c in CHANNEL_LABEL),
            key=lambda r: (r.value or 0.0, r.channel or ""),
        )
        if (best.value or 0.0) > 0:
            where = f"most via the {CHANNEL_LABEL[best.channel or '']} ({_fmt(best.value, 3)})"
        else:
            where = "no channel adding threat"
        parts.append(f"{name} generated {total:.3f} xT, {where}")
    press: list[str] = []
    for team in ctx.team_ids:
        ppm = row(team, "pressures_per_min").value
        ppda = row(team, "ppda").value
        press.append(f"{ctx.team(team).name} {_fmt(ppm, 1)} pressures/min (PPDA {_fmt(ppda, 1)})")
    (h, hs), (a, as_) = score
    m0, m1 = int(window_start // 60), round(window_end / 60)
    text = (
        f"Match-clock minutes {m0}-{m1}: {parts[0]}; {parts[1]}. "
        f"Pressing: {press[0]}, {press[1]}; score {ctx.team(h).name} {hs}-{as_} {ctx.team(a).name}."
    )
    return WindowSummary(
        id=f"{ctx.match_id}|{window_id}|summary",
        match_id=ctx.match_id,
        window_start=window_start,
        window_end=window_end,
        state_version=state_version,
        score=score,
        text=text,
        source_row_ids=tuple(dict.fromkeys(used)),
    )
