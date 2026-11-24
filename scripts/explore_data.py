"""Milestone 0 data exploration. Prints evidence for docs/DATA_NOTES.md.

Usage: uv run python scripts/explore_data.py [--data-dir data/raw]
"""

from __future__ import annotations

import argparse
import collections
import itertools
import json
import statistics
from pathlib import Path


def ts_seconds(ts: str) -> float:
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def load(p: Path) -> list[dict]:
    with p.open() as f:
        return json.load(f)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data/raw")
    args = ap.parse_args()
    root = Path(args.data_dir)
    matches = load(root / "matches/2/27.json")
    by_id = {m["match_id"]: m for m in matches}

    # --- 0. matchweek vs date ordering
    print("== 0. matchweek vs date ==")
    mw_dates: dict[int, list[str]] = collections.defaultdict(list)
    for m in matches:
        mw_dates[m["match_week"]].append(m["match_date"])
    for w in sorted(mw_dates):
        ds = sorted(mw_dates[w])
        print(f"mw{w:2d}: {ds[0]} .. {ds[-1]}")
    late = [m for m in matches if m["match_week"] <= 19 and m["match_date"] >= min(mw_dates[20])]
    print(
        "mw<=19 matches played on/after earliest mw20 date:",
        [(m["match_id"], m["match_week"], m["match_date"]) for m in late],
    )
    early = [
        m
        for m in matches
        if m["match_week"] >= 25
        and m["match_date"] <= max(d for w in range(1, 20) for d in mw_dates[w])
    ]
    print(
        "mw>=25 matches played on/before latest mw<=19 date:",
        [(m["match_id"], m["match_week"], m["match_date"]) for m in early],
    )

    counts = []
    max_p1_minute = (0, None)
    inversions = 0
    p2_ts_start = []
    periods = collections.Counter()
    type_counter: collections.Counter[str] = collections.Counter()
    lb_y: dict[str, list[float]] = collections.defaultdict(list)
    shot_x = []
    gk_x = []
    lineup_stats = collections.Counter()
    card_sources: collections.Counter[str] = collections.Counter()
    card_values: collections.Counter[str] = collections.Counter()
    second_yellow_examples = []
    subs_examples = []
    shift_examples = []
    duration_s = []
    minute_mismatch = 0
    sub_counts = collections.Counter()
    lineup_card_mismatch = 0
    for mid in by_id:
        ev = load(root / f"events/{mid}.json")
        lu = load(root / f"lineups/{mid}.json")
        counts.append(len(ev))
        # ordering
        keys = [(e["period"], ts_seconds(e["timestamp"]), e["index"]) for e in ev]
        for a, b in itertools.pairwise(keys):
            if (a[0], a[1]) > (b[0], b[1]):
                inversions += 1
        idx = [e["index"] for e in ev]
        assert idx == sorted(idx), mid
        for e in ev:
            periods[e["period"]] += 1
            type_counter[e["type"]["name"]] += 1
            # minute consistency: minute == period_base + floor(ts/60)
            base = {1: 0, 2: 45, 3: 90, 4: 105, 5: 120}[e["period"]]
            if e["minute"] != base + int(ts_seconds(e["timestamp"]) // 60):
                minute_mismatch += 1
            if e["period"] == 1 and e["minute"] > max_p1_minute[0]:
                max_p1_minute = (e["minute"], mid)
            pos = (e.get("position") or {}).get("name")
            loc = e.get("location")
            if loc and pos in ("Left Back", "Right Back", "Left Wing", "Right Wing"):
                lb_y[pos].append(loc[1])
            if e["type"]["name"] == "Shot" and loc:
                shot_x.append(loc[0])
            if e["type"]["name"] == "Goal Keeper" and loc:
                gk_x.append(loc[0])
            for src in ("foul_committed", "bad_behaviour"):
                c = (e.get(src) or {}).get("card")
                if c:
                    card_sources[src] += 1
                    card_values[c["name"]] += 1
                    if c["name"] == "Second Yellow" and len(second_yellow_examples) < 3:
                        second_yellow_examples.append((mid, e["minute"], e["player"]["name"], src))
            if e["type"]["name"] == "Substitution":
                sub_counts[(mid, e["team"]["id"])] += 1
                if len(subs_examples) < 1:
                    subs_examples.append(
                        {k: e[k] for k in ("period", "minute", "team", "player", "substitution")}
                    )
            if e["type"]["name"] == "Tactical Shift" and len(shift_examples) < 1:
                shift_examples.append({k: e[k] for k in ("period", "minute", "team", "tactics")})
        p2 = [ts_seconds(e["timestamp"]) for e in ev if e["period"] == 2]
        p2_ts_start.append(min(p2))
        ends = {
            e["period"]: ts_seconds(e["timestamp"]) for e in ev if e["type"]["name"] == "Half End"
        }
        duration_s.append(sum(ends.values()))
        # lineups
        used = {e["player"]["id"] for e in ev if e.get("player")}
        subs_on = {
            e["substitution"]["replacement"]["id"]
            for e in ev
            if e["type"]["name"] == "Substitution"
        }
        lineup_cards = 0
        for team in lu:
            n = len(team["lineup"])
            lineup_stats[f"size={n}"] += 1
            no_pos = [p for p in team["lineup"] if not p["positions"]]
            lineup_stats[f"no_positions={len(no_pos)}"] += 1
            for p in no_pos:
                if p["player_id"] in used:
                    lineup_stats["no_position_but_has_events"] += 1
            for p in team["lineup"]:
                lineup_cards += len(p["cards"])
                if p["player_id"] in subs_on and not p["positions"]:
                    lineup_stats["sub_on_without_position"] += 1
        ev_cards = sum(
            1
            for e in ev
            for s in ("foul_committed", "bad_behaviour")
            if (e.get(s) or {}).get("card")
        )
        if ev_cards != lineup_cards:
            lineup_card_mismatch += 1

    print("\n== 1. ordering ==")
    print("periods:", dict(periods))
    print("max first-half minute:", max_p1_minute)
    print("(period,timestamp) inversions vs file/index order:", inversions)
    print("min period-2 timestamp across matches (s):", min(p2_ts_start), "max:", max(p2_ts_start))
    print("events where minute != period_base + floor(timestamp/60):", minute_mismatch)

    print("\n== 2. orientation ==")
    for pos, ys in sorted(lb_y.items()):
        print(f"{pos}: n={len(ys)} mean_y={statistics.mean(ys):.1f}")
    print(
        f"shots: n={len(shot_x)} mean_x={statistics.mean(shot_x):.1f} frac x>60={sum(x > 60 for x in shot_x) / len(shot_x):.3f}"
    )
    print(
        f"goalkeeper events: n={len(gk_x)} mean_x={statistics.mean(gk_x):.1f} frac x<60={sum(x < 60 for x in gk_x) / len(gk_x):.3f}"
    )

    print("\n== 3. lineups ==")
    print(dict(lineup_stats))

    print("\n== 4. cards ==")
    print("sources:", dict(card_sources), "values:", dict(card_values))
    print("second yellow examples:", second_yellow_examples)
    print("matches where event-card count != lineup-card count:", lineup_card_mismatch)

    print("\n== 5. substitution / tactical shift ==")
    print(json.dumps(subs_examples[0])[:600])
    print(json.dumps(shift_examples[0])[:400], "...")
    print(
        "subs per team-match distribution:",
        sorted(collections.Counter(sub_counts.values()).items()),
    )

    print("\n== 6. volume ==")
    print(
        f"events/match: min={min(counts)} median={statistics.median(counts)} max={max(counts)} total={sum(counts)}"
    )
    print(
        f"match duration (sum of Half End timestamps, s): median={statistics.median(duration_s):.0f}"
    )
    print(
        f"events/sec at 1x: median={statistics.median(c / d for c, d in zip(counts, duration_s, strict=True)):.2f}"
    )
    print("type counts (season):", type_counter.most_common())


if __name__ == "__main__":
    main()
