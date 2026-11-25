"""CLI: consume one match topic into the hot store.

uv run python -m xtactician.stream --match-id 3754251
"""

from __future__ import annotations

import argparse
import json

from xtactician.config import get_settings
from xtactician.data.match_context import load_context
from xtactician.replay.messages import topic_for
from xtactician.stores.hot import HotStore, redis_client
from xtactician.stream.consumer import MatchConsumer
from xtactician.stream.processor import StreamProcessor, engine_config
from xtactician.xt.artifact import load_artifact


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--match-id", type=int, required=True)
    ap.add_argument("--idle-timeout", type=float, default=60.0)
    args = ap.parse_args(argv)
    s = get_settings()
    ctx = load_context(s, args.match_id)
    grid = load_artifact(s.xt_artifact).to_grid()
    consumer = MatchConsumer(
        bootstrap=s.kafka_bootstrap,
        topic=topic_for(s.stream.topic_prefix, args.match_id),
        dlq_topic=topic_for(s.stream.dlq_prefix, args.match_id),
        processor=StreamProcessor(ctx, grid, engine_config(s.stream)),
        store=HotStore(redis_client(s.redis_url), s.stream.hot_retention_seconds),
        batch=s.stream.consumer_batch,
        freshness_log=s.stream.freshness_log_dir / f"{args.match_id}.jsonl",
    )
    stats = consumer.run(idle_timeout_s=args.idle_timeout)
    print(json.dumps(stats.summary(), indent=1))


if __name__ == "__main__":
    main()
