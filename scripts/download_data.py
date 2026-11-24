"""Download one StatsBomb open-data season (matches, events, lineups) into data_dir.

Usage: uv run python scripts/download_data.py [--workers 16]
Data © StatsBomb, used under their open-data terms (see README).
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from xtactician.config import get_settings
from xtactician.data.loaders import resolve_competition

BASE = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"


def fetch(rel: str, dest_root: Path) -> Path:
    dest = dest_root / rel
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    with urllib.request.urlopen(f"{BASE}/{rel}", timeout=60) as r:
        tmp.write_bytes(r.read())
    json.loads(tmp.read_bytes())  # fail loudly on truncated downloads
    tmp.rename(dest)
    return dest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()
    s = get_settings()
    fetch("competitions.json", s.data_dir)
    cid, sid = resolve_competition(s.data_dir, s.competition_name, s.season_name)
    matches_path = fetch(f"matches/{cid}/{sid}.json", s.data_dir)
    ids = [m["match_id"] for m in json.loads(matches_path.read_text())]
    rels = [f"{kind}/{mid}.json" for mid in ids for kind in ("events", "lineups")]
    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(lambda r: fetch(r, s.data_dir), rels))
    print(f"competition_id={cid} season_id={sid}: {len(ids)} matches in {s.data_dir}")


if __name__ == "__main__":
    main()
