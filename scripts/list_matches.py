"""List matches for the configured season with their split.

Usage: uv run python scripts/list_matches.py [--split dev] [--team Arsenal]
"""

from __future__ import annotations

import argparse

from xtactician.config import get_settings
from xtactician.data.loaders import MatchInfo, load_matches, resolve_competition


def format_row(m: MatchInfo, split: str) -> str:
    score = f"{m.home_score}-{m.away_score}"
    return (
        f"{m.match_id:>8}  {m.match_date}  mw{m.match_week:>2}  {split:<5}  "
        f"{m.home_team.name} {score} {m.away_team.name}"
    )


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["train", "dev", "test"])
    ap.add_argument("--team", help="substring of a team name")
    args = ap.parse_args(argv)
    s = get_settings()
    cid, sid = resolve_competition(s.data_dir, s.competition_name, s.season_name)
    print(f"# {s.competition_name} {s.season_name} (competition_id={cid}, season_id={sid})")
    for m in load_matches(s.data_dir, cid, sid):
        split = s.splits.split_of(m.match_week)
        if args.split and split != args.split:
            continue
        if args.team and args.team.lower() not in (m.home_team.name + m.away_team.name).lower():
            continue
        print(format_row(m, split))


if __name__ == "__main__":
    main()
