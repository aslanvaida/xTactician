"""End-to-end demo: replay -> Redpanda -> features/detectors -> Redis -> alert explanations
-> SSE dashboard, all traced. One process, so the dashboard can control the replay.

    uv run python -m xtactician.demo --match-id 3754251 --speed 20          # open the dashboard
    uv run python -m xtactician.demo --match-id 3754251 --speed 20 --exit-when-done

With ``--exit-when-done`` it attaches its own SSE client (so delivery latency is measured
and ``sse.deliver`` closes each alert's trace), waits for the full match, and writes
``docs/results/demo-{match}-{speed}.json``.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from xtactician.api.app import create_app
from xtactician.config import get_settings
from xtactician.data.loaders import load_events
from xtactician.data.match_context import find_match, load_context
from xtactician.detectors.baselines import flank_baselines
from xtactician.embeddings import BgeEmbedder, Embedder, HashEmbedder
from xtactician.generation.alert_worker import AlertWorker, answers_key
from xtactician.observability.tracing import setup_tracing
from xtactician.replay.controller import MAX_SPEED, ReplayController, stamp
from xtactician.replay.kafka import KafkaPublisher, prepare_run
from xtactician.replay.messages import topic_for
from xtactician.services import build_match_services, make_llm
from xtactician.stores.cold import ColdStore, make_engine
from xtactician.stores.hot import HotKeys, HotStore, RunRegistry, redis_client
from xtactician.stream.consumer import MatchConsumer, RunStats
from xtactician.stream.processor import StreamProcessor, engine_config, flank_factory
from xtactician.xt.artifact import load_artifact


def _pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(q * len(s)))], 1)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--match-id", type=int, default=3754251)
    ap.add_argument("--speed", default="20")
    ap.add_argument("--llm", choices=["fake", "anthropic"], default=None)
    ap.add_argument("--embedder", choices=["bge", "hash"], default=None)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--exit-when-done", action="store_true")
    ap.add_argument("--results-dir", type=Path, default=Path("docs/results"))
    args = ap.parse_args(argv)

    s = get_settings()
    updates: dict[str, Any] = {}
    if args.llm:
        updates["llm_provider"] = args.llm
    if args.embedder:
        updates["embedder"] = args.embedder
    s = s.model_copy(update=updates)
    m = find_match(s, args.match_id)
    if s.splits.split_of(m.match_week) == "train":
        sys.exit(f"match {m.match_id} is in the xT training split; pick a dev or test match")
    speed = MAX_SPEED if args.speed == "max" else float(args.speed)
    provider = setup_tracing(s, "xtactician-demo")

    r = redis_client(s.redis_url)
    store = HotStore(r, s.stream.hot_retention_seconds)
    store.reset(m.match_id)
    r.delete(answers_key(m.match_id), f"xtgen:{m.match_id}:answers")
    topic = topic_for(s.stream.topic_prefix, m.match_id)
    offsets = prepare_run(s.kafka_bootstrap, [topic, topic_for(s.stream.dlq_prefix, m.match_id)])
    RunRegistry(r).set(m.match_id, offsets)

    cold = ColdStore(make_engine(s.postgres_dsn))
    ctx = load_context(s, m.match_id)
    baselines = flank_baselines(cold, ctx.team_ids, m.match_date)
    grid = load_artifact(s.xt_artifact).to_grid()
    processor = StreamProcessor(
        ctx, grid, engine_config(s.stream), flank_factory(m.match_id, baselines, s.detectors)
    )
    log_dir = Path("logs")
    consumer = MatchConsumer(
        bootstrap=s.kafka_bootstrap,
        topic=topic,
        dlq_topic=topic_for(s.stream.dlq_prefix, m.match_id),
        processor=processor,
        store=store,
        start_offset=offsets[topic],
        batch=s.stream.consumer_batch,
        freshness_log=s.stream.freshness_log_dir / f"{m.match_id}.jsonl",
    )
    llm = make_llm(s)
    embedder: Embedder = BgeEmbedder() if s.embedder == "bge" else HashEmbedder()
    embedder.embed_query("warm-up")  # load the model now, not inside the first alert's explanation
    svc = build_match_services(s, m.match_id, llm=llm, embedder=embedder, cold=cold, client=r)
    worker = AlertWorker(svc)
    events = stamp(load_events(s.data_dir, m.match_id))
    ctl = ReplayController(KafkaPublisher(s.kafka_bootstrap), topic, m.match_id, events, speed)

    delivery_log = log_dir / f"delivery-{m.match_id}.jsonl"
    delivery_log.parent.mkdir(parents=True, exist_ok=True)
    delivery_log.write_text("")
    app = create_app(
        s,
        llm=llm,
        embedder=embedder,
        controllers={m.match_id: ctl},
        services={m.match_id: svc},
        delivery_log=delivery_log,
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning")
    )
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    base = f"http://127.0.0.1:{args.port}"
    print(
        f"dashboard: {base}/?match={m.match_id}  "
        f"({m.home_team.name} v {m.away_team.name}, {args.speed}x, llm={llm.model})"
    )

    sse_seen: list[str] = []
    if args.exit_when_done:

        def listen() -> None:
            with (
                httpx.Client(timeout=None) as c,
                c.stream("GET", f"{base}/api/matches/{m.match_id}/events") as resp,
            ):
                for line in resp.iter_lines():
                    if line.startswith("event: alert"):
                        sse_seen.append(line)

        threading.Thread(target=listen, daemon=True).start()
        time.sleep(0.5)

    stats: dict[str, RunStats] = {}
    interactive = not args.exit_when_done
    ctl.keep_alive = interactive  # after full time, keep the replay alive so the UI can seek back
    ct = threading.Thread(
        target=lambda: stats.setdefault(
            "s",
            consumer.run(stop_on_end=not interactive, idle_timeout_s=10**9 if interactive else 120),
        ),
        daemon=True,
    )
    ct.start()
    ready = threading.Event()
    threading.Thread(target=worker.run, args=(ready,), daemon=True).start()
    ready.wait(10)
    t0 = time.monotonic()
    if interactive:
        threading.Thread(target=ctl.run, daemon=True, name="replay").start()
        print("replay running; the dashboard controls pause/seek/speed. Ctrl-C to stop.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            ctl.stop()
            consumer.stop()
            worker.stop()
            provider.shutdown()
            return
    ctl.run()
    ct.join()
    wall = time.monotonic() - t0
    st = stats["s"]
    n_alerts = r.hlen(HotKeys(m.match_id).alerts)
    deadline = time.monotonic() + 60
    while (
        r.hlen(answers_key(m.match_id)) < n_alerts or len(sse_seen) < n_alerts
    ) and time.monotonic() < deadline:
        time.sleep(0.2)
        if not args.exit_when_done and r.hlen(answers_key(m.match_id)) >= n_alerts:
            break

    answers = [json.loads(v) for v in r.hgetall(answers_key(m.match_id)).values()]
    attempts = [a for p in answers for a in p["record"]["attempts"]]
    first = [a for a in attempts if a["kind"] == "initial" and a["verified"] is not None]
    outcomes: dict[str, int] = {}
    for p in answers:
        outcomes[p["record"]["outcome"]] = outcomes.get(p["record"]["outcome"], 0) + 1
    delivery = [json.loads(x)["delivery_ms"] for x in delivery_log.read_text().splitlines() if x]
    llm_lat = [a["latency_ms"] for a in attempts if a["latency_ms"]]
    results = {
        "match_id": m.match_id,
        "match": f"{m.home_team.name} {m.home_score}-{m.away_score} {m.away_team.name}",
        "speed": args.speed,
        "llm_model": llm.model,
        "embedder": embedder.model_name,
        "events": st.events,
        "wall_seconds": round(wall, 1),
        "events_per_sec": round(st.events / wall, 2) if wall else None,
        "freshness_p50_ms": _pct(st.freshness_ms, 0.5),
        "freshness_p95_ms": _pct(st.freshness_ms, 0.95),
        "alerts": n_alerts,
        "alerts_explained": len(answers),
        "answer_outcomes": outcomes,
        "verifier_first_pass_rate": round(sum(a["verified"] for a in first) / len(first), 3)
        if first
        else None,
        "delivery_p50_ms": _pct(delivery, 0.5),
        "delivery_p95_ms": _pct(delivery, 0.95),
        "alerts_delivered_sse": len(delivery),
        "llm_latency_p50_ms": _pct(llm_lat, 0.5),
        "llm_latency_p95_ms": _pct(llm_lat, 0.95),
        "dlq": st.dlq,
        "trace_file": str(s.trace_dir / "xtactician-demo.jsonl"),
        "langfuse": bool(s.langfuse_public_key),
    }
    provider.force_flush()
    label = "max" if args.speed == "max" else f"{args.speed}x"
    out = args.results_dir / f"demo-{m.match_id}-{label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=1) + "\n")
    print(json.dumps(results, indent=1))
    print(f"results: {out}")
    if args.exit_when_done:
        server.should_exit = True
        worker.stop()
        provider.shutdown()
        return
    print("replay finished; dashboard stays up. Ctrl-C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        worker.stop()
        provider.shutdown()


if __name__ == "__main__":
    main()
