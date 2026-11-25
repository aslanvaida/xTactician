"""CLI: replay a match onto Redpanda.

uv run python -m xtactician.replay --match-id 3754251 --speed 20
uv run python -m xtactician.replay --match-id 3754251 --speed max
"""

from __future__ import annotations

import argparse
import sys

from xtactician.config import get_settings
from xtactician.data.loaders import load_events
from xtactician.data.match_context import find_match
from xtactician.replay.controller import MAX_SPEED, ReplayController, stamp
from xtactician.replay.kafka import KafkaPublisher, prepare_run
from xtactician.replay.messages import topic_for
from xtactician.stores.hot import RunRegistry, redis_client


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--match-id", type=int, required=True)
    ap.add_argument("--speed", default="20", help="multiplier, or 'max'")
    ap.add_argument(
        "--until-minute", type=float, default=None, help="stop at this match-clock minute"
    )
    ap.add_argument(
        "--allow-train", action="store_true", help="allow replaying an xT training match"
    )
    args = ap.parse_args(argv)
    s = get_settings()
    m = find_match(s, args.match_id)
    split = s.splits.split_of(m.match_week)
    if split == "train" and not args.allow_train:
        sys.exit(
            f"match {m.match_id} is in the xT training split (week {m.match_week}); "
            "pass --allow-train to replay it anyway"
        )
    speed = MAX_SPEED if args.speed == "max" else float(args.speed)
    until = None if args.until_minute is None else args.until_minute * 60
    events = stamp(load_events(s.data_dir, m.match_id), until)
    topic = topic_for(s.stream.topic_prefix, m.match_id)
    offsets = prepare_run(s.kafka_bootstrap, [topic, topic_for(s.stream.dlq_prefix, m.match_id)])
    RunRegistry(redis_client(s.redis_url)).set(m.match_id, offsets)
    ctl = ReplayController(KafkaPublisher(s.kafka_bootstrap), topic, m.match_id, events, speed)
    teams = f"{m.home_team.name} v {m.away_team.name}"
    print(f"replaying {teams} ({m.match_id}, {split}) at {args.speed}x: {len(events)} events")
    ctl.run()
    print(f"published {ctl.published} events")


if __name__ == "__main__":
    main()
