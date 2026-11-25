"""CLI: consume one match topic into the hot store.

uv run python -m xtactician.stream --match-id 3754251
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from xtactician.config import get_settings
from xtactician.data.match_context import find_match, load_context
from xtactician.detectors.baselines import flank_baselines
from xtactician.replay.messages import topic_for
from xtactician.stores.cold import ColdStore, make_engine
from xtactician.stores.hot import HotStore, RunRegistry, redis_client
from xtactician.stream.consumer import MatchConsumer
from xtactician.stream.processor import StreamProcessor, engine_config, flank_factory
from xtactician.xt.artifact import load_artifact


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--match-id", type=int, required=True)
    ap.add_argument("--idle-timeout", type=float, default=60.0)
    ap.add_argument(
        "--wait-for-run", type=float, default=60.0, help="seconds to wait for a replay run"
    )
    args = ap.parse_args(argv)
    s = get_settings()
    ctx = load_context(s, args.match_id)
    grid = load_artifact(s.xt_artifact).to_grid()
    client = redis_client(s.redis_url)
    match = find_match(s, args.match_id)
    baselines = flank_baselines(
        ColdStore(make_engine(s.postgres_dsn)), ctx.team_ids, match.match_date
    )
    detectors = flank_factory(args.match_id, baselines, s.detectors)
    topic = topic_for(s.stream.topic_prefix, args.match_id)
    deadline = time.monotonic() + args.wait_for_run
    while (run := RunRegistry(client).get(args.match_id)) is None or topic not in run:
        if time.monotonic() > deadline:
            sys.exit(
                f"no replay run registered for match {args.match_id}; start `make replay` first"
            )
        time.sleep(0.5)
    consumer = MatchConsumer(
        bootstrap=s.kafka_bootstrap,
        topic=topic,
        start_offset=run[topic],
        dlq_topic=topic_for(s.stream.dlq_prefix, args.match_id),
        processor=StreamProcessor(ctx, grid, engine_config(s.stream), detectors),
        store=HotStore(client, s.stream.hot_retention_seconds),
        batch=s.stream.consumer_batch,
        freshness_log=s.stream.freshness_log_dir / f"{args.match_id}.jsonl",
    )
    stats = consumer.run(idle_timeout_s=args.idle_timeout)
    print(json.dumps(stats.summary(), indent=1))


if __name__ == "__main__":
    main()
