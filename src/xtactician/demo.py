"""End-to-end demo: API + UI (web/dist) + replay sessions, all traced, in one process.

    uv run python -m xtactician.demo                       # lobby at http://127.0.0.1:8000
    uv run python -m xtactician.demo --match-id 3754251    # and autostart that replay
    uv run python -m xtactician.demo --match-id 3754251 --speed 20 --exit-when-done

Interactive mode keeps the replay alive after full time so the UI can seek back.
``--exit-when-done`` attaches its own SSE client (so delivery latency is measured and
``sse.deliver`` closes each alert's trace), waits for full time, and writes
``docs/results/demo-{match}-{speed}.json``.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from xtactician.api.app import create_app
from xtactician.config import get_settings
from xtactician.data.match_context import find_match
from xtactician.embeddings import BgeEmbedder, Embedder, HashEmbedder
from xtactician.generation.alert_worker import answers_key
from xtactician.observability.tracing import setup_tracing
from xtactician.replay.controller import MAX_SPEED
from xtactician.services import make_llm
from xtactician.session import SessionManager, build_session
from xtactician.stores.cold import ColdStore, make_engine
from xtactician.stores.hot import HotKeys, redis_client


def _pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(q * len(s)))], 1)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--match-id", type=int, default=None)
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
    speed = MAX_SPEED if args.speed == "max" else float(args.speed)
    provider = setup_tracing(s, "xtactician-demo")
    r = redis_client(s.redis_url)
    cold = ColdStore(make_engine(s.postgres_dsn))
    llm = make_llm(s)
    embedder: Embedder = BgeEmbedder() if s.embedder == "bge" else HashEmbedder()
    embedder.embed_query("warm-up")  # load the model now, not inside the first alert's explanation
    manager = SessionManager(s, llm=llm, embedder=embedder, cold=cold, client=r)

    delivery_log = Path("logs") / "delivery.jsonl"
    delivery_log.parent.mkdir(parents=True, exist_ok=True)
    delivery_log.write_text("")
    app = create_app(s, llm=llm, embedder=embedder, sessions=manager, delivery_log=delivery_log)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning")
    )
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    base = f"http://127.0.0.1:{args.port}"

    if not args.exit_when_done:
        if args.match_id is not None:
            app.state.cx.register(manager.start(args.match_id, speed=speed))
            print(f"replaying {args.match_id} at {args.speed}x")
        print(f"xTactician: {base}/  (llm={llm.model}). Ctrl-C to stop.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            if manager.current is not None:
                manager.current.stop()
            provider.shutdown()
        return

    # --- headless measured run -----------------------------------------------------------------
    match_id = args.match_id or 3754251
    m = find_match(s, match_id)
    sess = build_session(s, match_id, speed=speed, llm=llm, embedder=embedder, cold=cold, client=r)
    app.state.cx.register(sess)
    sse_seen: list[str] = []

    def listen() -> None:
        with (
            httpx.Client(timeout=None) as c,
            c.stream("GET", f"{base}/api/matches/{match_id}/events") as resp,
        ):
            for line in resp.iter_lines():
                if line.startswith("event: alert"):
                    sse_seen.append(line)

    threading.Thread(target=listen, daemon=True).start()
    time.sleep(0.5)
    sess.start(interactive=False, run_controller=False)
    t0 = time.monotonic()
    sess.ctl.run()
    sess.threads[0].join()
    wall = time.monotonic() - t0
    st = sess.stats["s"]
    n_alerts = r.hlen(HotKeys(match_id).alerts)
    deadline = time.monotonic() + 60
    while (
        r.hlen(answers_key(match_id)) < n_alerts or len(sse_seen) < n_alerts
    ) and time.monotonic() < deadline:
        time.sleep(0.2)

    answers = [json.loads(v) for v in r.hgetall(answers_key(match_id)).values()]
    attempts = [a for p in answers for a in p["record"]["attempts"]]
    first = [a for a in attempts if a["kind"] == "initial" and a["verified"] is not None]
    outcomes: dict[str, int] = {}
    for p in answers:
        outcomes[p["record"]["outcome"]] = outcomes.get(p["record"]["outcome"], 0) + 1
    delivery = [json.loads(x)["delivery_ms"] for x in delivery_log.read_text().splitlines() if x]
    llm_lat = [a["latency_ms"] for a in attempts if a["latency_ms"]]
    results = {
        "match_id": match_id,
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
    out = args.results_dir / f"demo-{match_id}-{label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=1) + "\n")
    print(json.dumps(results, indent=1))
    print(f"results: {out}")
    server.should_exit = True
    sess.stop()
    provider.shutdown()


if __name__ == "__main__":
    main()
