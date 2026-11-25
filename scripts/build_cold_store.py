"""Migrate Postgres and load the season into the cold store.

Usage: uv run python scripts/build_cold_store.py [--embedder bge|hash] [--limit N]
Idempotent: each match's rows are replaced in one transaction.
"""

from __future__ import annotations

import argparse
import time

from xtactician.config import get_settings
from xtactician.embeddings import BgeEmbedder, Embedder, HashEmbedder
from xtactician.stores.cold import make_engine
from xtactician.stores.cold_build import build, migrate


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--embedder", choices=["bge", "hash"], default="bge")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    s = get_settings()
    migrate(s.postgres_dsn)
    embedder: Embedder = BgeEmbedder() if args.embedder == "bge" else HashEmbedder()
    seen: list[int] = []

    def keep(_: object) -> bool:
        seen.append(1)
        return args.limit is None or len(seen) <= args.limit

    def progress(i: int, n: int) -> None:
        if i % 50 == 0 or i == n:
            print(f"  {i}/{n} matches")

    t0 = time.monotonic()
    n = build(s, make_engine(s.postgres_dsn), embedder, match_filter=keep, progress=progress)
    print(f"loaded {n} matches with {embedder.model_name} in {time.monotonic() - t0:.0f} s")


if __name__ == "__main__":
    main()
