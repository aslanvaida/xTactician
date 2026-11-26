"""M9 / F1 backend additions against a real 20-minute replay of dev match 3754251.

These cover the leakage tests the brief requires (history, cold, evidence and snapshot all
clamp to the replay position or the match date), plus history matching the hot store,
fingerprints, the SSE reset event and freshness metrics.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.helpers.stream import TEST_DETECTORS, replay

from xtactician.api.app import create_app
from xtactician.api.runtime import MatchRuntime, live_fingerprint
from xtactician.config import get_settings
from xtactician.data.loaders import load_events
from xtactician.data.match_context import find_match, load_context
from xtactician.detectors.baselines import flank_baselines
from xtactician.generation.chaos import ChaosLLMClient
from xtactician.generation.llm import FakeLLMClient
from xtactician.replay.controller import MAX_SPEED
from xtactician.stores.cold import ColdStore, make_engine
from xtactician.stores.hot import HotKeys, alert_channel, redis_client
from xtactician.stream.processor import engine_config, flank_factory
from xtactician.xt.artifact import load_artifact

pytestmark = [pytest.mark.integration, pytest.mark.requires_data]
MATCH = 3754251  # West Ham v Liverpool, 2016-01-02 (dev)
UNTIL = 1200.0


@pytest.fixture(scope="module")
def setup(real_data_dir: Path) -> Iterator[dict[str, Any]]:
    s = get_settings().model_copy(
        update={"embedder": "hash", "llm_provider": "fake", "dev_chaos": True}
    )
    chaos = ChaosLLMClient(FakeLLMClient())
    app = create_app(s, llm=chaos)
    client = TestClient(app)
    client.get(
        f"/api/system/metrics?match_id={MATCH}"
    )  # start the freshness monitor before the replay
    run = replay(s, MATCH, MAX_SPEED, until_second=UNTIL)
    time.sleep(0.5)
    clock = json.loads(run.snapshot[HotKeys(MATCH).clock])["match_second"]
    yield {"s": s, "client": client, "run": run, "clock": clock, "chaos": chaos, "app": app}


def test_history_is_clamped_to_the_replay_position(setup: dict[str, Any]) -> None:
    c, clock = setup["client"], setup["clock"]
    h = c.get(f"/api/matches/{MATCH}/history?until=99999").json()
    assert h["clamped"] is True and h["until"] == clock
    assert h["minutes"] and all(m["window_end"] <= clock for m in h["minutes"])
    assert all(mark["match_second"] <= clock for mark in h["state_marks"])
    h10 = c.get(f"/api/matches/{MATCH}/history?until=600").json()
    assert h10["clamped"] is False and max(m["window_end"] for m in h10["minutes"]) <= 600


def test_history_equals_what_the_hot_store_holds(setup: dict[str, Any]) -> None:
    """Minutes 0-20 from the in-process fold equal the hot store's w05 rows."""
    snap, c = setup["run"].snapshot, setup["client"]
    h = c.get(f"/api/matches/{MATCH}/history").json()
    by_wid = {m["window_id"]: m for m in h["minutes"]}
    compared = 0
    for key, rows in snap.items():
        if not key.startswith(f"xt:{MATCH}:win:w05-"):
            continue
        wid = key.rsplit(":", 1)[1]
        assert wid in by_wid, wid
        for metric, raw in rows.items():
            parts = metric.split(":")
            if parts[0] != "team" or parts[2] not in (
                "ppda",
                "pressures_per_min",
                "xt_conc_total",
                "def_height_m_proxy",
            ):
                continue
            assert by_wid[wid]["teams"][parts[1]][parts[2]] == json.loads(raw)["v"], (wid, metric)
            compared += 1
    assert compared >= 100


def test_snapshot_and_squad_never_exceed_the_clock(setup: dict[str, Any]) -> None:
    c, clock = setup["client"], setup["clock"]
    snap = c.get(f"/api/matches/{MATCH}/snapshot").json()
    assert snap["match_second"] == clock and snap["display_minute"] == "20'"
    assert all(e["match_second"] <= clock for e in snap["recent_events"]) and snap["recent_events"]
    assert all(a["alert"]["match_second"] <= clock for a in snap["alerts"])
    assert "home_score" not in json.dumps(snap) and snap["llm"]["mode"] == "fake"
    for t in snap["teams"]:
        assert t["windows"]["w05"]["window_end"] <= clock
    sq = c.get(f"/api/matches/{MATCH}/squad").json()
    for t in sq["teams"]:
        on = [p for p in t["players"] if p["status"] == "on_pitch"]
        assert len(on) == 11 and t["subs_remaining"] == 3 and not t["bench_is_approximate"]
        assert all(p["minutes_played"] <= clock / 60 + 0.1 for p in t["players"])
    summaries = c.get(f"/api/matches/{MATCH}/summaries").json()
    assert summaries and all(x["window_end"] <= clock for x in summaries)


def test_cold_endpoints_require_and_clamp_as_of(setup: dict[str, Any]) -> None:
    c = setup["client"]
    match_date = find_match(setup["s"], MATCH).match_date
    home = load_context(setup["s"], MATCH).home.team_id
    assert c.get(f"/api/cold/team/{home}?match_id={MATCH}").status_code == 422  # as_of is required
    later = (match_date + timedelta(days=90)).isoformat()
    b = c.get(f"/api/cold/team/{home}?match_id={MATCH}&as_of={later}").json()
    assert b["as_of"] == match_date.isoformat() and b["as_of_clamped"] is True
    assert "nothing on or after" in b["boundary_note"]
    assert all(date.fromisoformat(r["match_date"]) < match_date for r in b["recent"])
    assert len(b["baselines"]) == 5 and all(
        len(x["values"]) == x["n_segments"] for x in b["baselines"]
    )
    early = c.get(f"/api/cold/team/{home}?match_id={MATCH}&as_of=2015-10-01").json()
    assert (
        early["as_of_clamped"] is False and early["season"]["n_matches"] < b["season"]["n_matches"]
    )
    hits = c.get(f"/api/cold/search?q=conceded+down+the+left&match_id={MATCH}&as_of={later}").json()
    assert hits["as_of_clamped"] and all(
        date.fromisoformat(h["match_date"]) < match_date for h in hits["hits"]
    )
    assert "reranker" in hits["note"]


def test_detector_baseline_matches_the_scouting_distribution(setup: dict[str, Any]) -> None:
    s = setup["s"]
    m = find_match(s, MATCH)
    ctx = load_context(s, MATCH)
    det = flank_baselines(ColdStore(make_engine(s.postgres_dsn)), ctx.team_ids, m.match_date)
    b = (
        setup["client"]
        .get(f"/api/cold/team/{ctx.away.team_id}?match_id={MATCH}&as_of={m.match_date}")
        .json()
    )
    for x in b["baselines"]:
        d = det[(ctx.away.team_id, x["channel"])]
        assert (round(x["mean"], 9), x["n_segments"]) == (round(d.mean, 9), d.n_segments)


def test_evidence_resolves_hot_and_cold_rows_without_leaking(setup: dict[str, Any]) -> None:
    c, snap, clock = setup["client"], setup["run"].snapshot, setup["clock"]
    wid_key = next(k for k in snap if k.startswith(f"xt:{MATCH}:win:w05-"))
    wid = wid_key.rsplit(":", 1)[1]
    metric = next(m for m in snap[wid_key] if m.endswith(":ppda_passes"))
    ev = c.get(f"/api/evidence/{MATCH}|{wid}|{metric}?match_id={MATCH}").json()
    assert ev["available"] and ev["value"] == json.loads(snap[wid_key][metric])["v"]
    future = c.get(f"/api/evidence/{MATCH}|w05-05400|{metric}?match_id={MATCH}").json()
    assert future["available"] is False  # minute 90 has not been reached
    ctx = load_context(setup["s"], MATCH)
    earlier = c.get(f"/api/cold/team/{ctx.home.team_id}?match_id={MATCH}&as_of=2016-01-02").json()[
        "recent"
    ][0]
    row = c.get(
        f"/api/evidence/tms:{earlier['match_id']}:{ctx.home.team_id}?match_id={MATCH}"
    ).json()
    assert row["available"] and row["store"] == "cold"
    same_day = c.get(f"/api/evidence/tms:{MATCH}:{ctx.home.team_id}?match_id={MATCH}").json()
    assert same_day["available"] is False  # the replayed match itself is never a cold row
    assert clock < 5400


def test_live_and_recomputed_fingerprints_match(setup: dict[str, Any]) -> None:
    s = setup["s"]
    r = redis_client(s.redis_url)
    live = live_fingerprint(r, MATCH)
    assert live.available and live.sha256
    m = find_match(s, MATCH)
    ctx = load_context(s, MATCH)
    baselines = flank_baselines(ColdStore(make_engine(s.postgres_dsn)), ctx.team_ids, m.match_date)
    rt = MatchRuntime(ctx, load_artifact(s.xt_artifact).to_grid(), load_events(s.data_dir, MATCH),
                      flank_factory(MATCH, baselines, TEST_DETECTORS), engine_config=engine_config(s.stream))  # fmt: skip
    again = rt.fingerprint_recomputed(setup["clock"], live.at_boundary)
    assert again.sha256 == live.sha256 and again.n_windows == live.n_windows
    api = setup["client"].get(f"/api/matches/{MATCH}/fingerprint").json()
    assert api["sha256"] == live.sha256


def test_sse_forwards_reset(setup: dict[str, Any]) -> None:
    c = setup["client"]
    r = redis_client(setup["s"].redis_url)
    seen: list[str] = []

    def publish_later() -> None:
        time.sleep(1.0)
        r.publish(alert_channel(MATCH), json.dumps({"reset": 7}))

    threading.Thread(target=publish_later, daemon=True).start()
    with c.stream("GET", f"/api/matches/{MATCH}/events") as resp:
        for line in resp.iter_lines():
            seen.append(line)
            if line.startswith("data:") and '"type":"reset"' in line.replace(" ", ""):
                break
            if len(seen) > 200:
                break
    assert "event: tick" in seen and "event: reset" in seen


def test_system_metrics_and_chaos_fallback(setup: dict[str, Any]) -> None:
    c = setup["client"]
    m = c.get(f"/api/system/metrics?match_id={MATCH}").json()
    assert m["freshness"]["n"] > 0 and m["freshness"]["p95_ms"] is not None
    assert m["llm"]["mode"] == "fake" and m["chaos_enabled"] and m["cache"].startswith("not built")
    assert c.post("/api/dev/chaos/llm", json={"mode": "429"}).status_code == 200
    t0 = time.monotonic()
    ans = c.post(
        f"/api/matches/{MATCH}/ask", json={"question": "How is Liverpool pressing?"}
    ).json()
    assert time.monotonic() - t0 < 3.0
    assert ans["answer"]["degraded"] and ans["record"]["fallback_reason"] == "llm rate_limited"
    after = c.get(f"/api/system/metrics?match_id={MATCH}").json()
    assert after["verifier"]["fallback"] >= 1


def test_recap_is_unavailable_before_full_time(setup: dict[str, Any]) -> None:
    r = setup["client"].get(f"/api/matches/{MATCH}/recap").json()
    assert r["available"] is False and r["items"] == [] and r["until"] < r["match_end"]


def test_recap_at_full_time(setup: dict[str, Any]) -> None:
    """Runs last: replays the whole match (replacing the 20-minute state)."""
    s = setup["s"]
    replay(s, MATCH, MAX_SPEED)
    r = setup["client"].get(f"/api/matches/{MATCH}/recap").json()
    assert r["available"] is True and "Weak labels" in r["weak_label_note"]
    assert len(r["items"]) == r["summary"]["n_alerts"] >= 1
    for it in r["items"]:
        a = it["alert"]["match_second"]
        assert all(
            a < f["match_second"] <= a + 600 and f["match_second"] <= r["match_end"]
            for f in it["follow"]
        )
        assert it["base_rate_shot_in_channel"] is None or 0 <= it["base_rate_shot_in_channel"] <= 1
