"""Milestone 7 on a real replay: tools, automatic alert explanations and /ask (FakeLLM only)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.helpers.stream import replay

from xtactician.api.app import create_app
from xtactician.config import Settings, get_settings
from xtactician.detectors.base import Alert
from xtactician.generation.alert_worker import AlertWorker, answers_key
from xtactician.generation.llm import FakeLLMClient, LLMUnavailable
from xtactician.replay.controller import MAX_SPEED
from xtactician.services import build_match_services
from xtactician.stores.hot import HotKeys, HotStore, redis_client

pytestmark = [pytest.mark.integration, pytest.mark.requires_data]
MATCH = 3754251  # West Ham 2-0 Liverpool (dev split)


@pytest.fixture(scope="module")
def settings(real_data_dir: Path) -> Settings:
    return get_settings().model_copy(update={"embedder": "hash", "llm_provider": "fake"})


@pytest.fixture(scope="module")
def replayed(settings: Settings) -> Iterator[dict[str, Any]]:
    """Full max-speed replay with an alert worker listening from the start."""
    r = redis_client(settings.redis_url)
    HotStore(r).reset(MATCH)  # no stale alerts from earlier runs for catch_up to pick up
    r.delete(answers_key(MATCH))
    svc = build_match_services(settings, MATCH, llm=FakeLLMClient(), embedder=None, client=r)
    worker = AlertWorker(svc)
    ready = threading.Event()
    t = threading.Thread(target=worker.run, args=(ready,), daemon=True)
    t.start()
    ready.wait(5)
    run = replay(settings, MATCH, MAX_SPEED)
    alerts = [Alert.model_validate_json(v) for v in run.snapshot[HotKeys(MATCH).alerts].values()]
    deadline = time.time() + 60
    want = {a.id.encode() for a in alerts}
    while not want <= set(r.hkeys(answers_key(MATCH))) and time.time() < deadline:
        time.sleep(0.2)
    worker.stop()
    t.join(5)
    answers = {k.decode(): json.loads(v) for k, v in r.hgetall(answers_key(MATCH)).items()}
    yield {"alerts": alerts, "answers": answers, "svc": svc, "snapshot": run.snapshot}


def test_every_alert_gets_a_point_in_time_explanation(replayed: dict[str, Any]) -> None:
    alerts: list[Alert] = replayed["alerts"]
    answers = replayed["answers"]
    svc = replayed["svc"]
    assert len(alerts) >= 3 and set(answers) == {a.id for a in alerts}
    for a in alerts:
        ans = answers[a.id]["answer"]
        rec = answers[a.id]["record"]
        assert ans["as_of_minute"] == round(a.match_second / 60, 1)
        st = svc.env.hot.state(MATCH, as_of_second=a.match_second)
        assert ans["state_version"] == st.state_version
        assert rec["outcome"] == "verified" and rec["context_tokens"] <= 2500
        assert rec["fact_refs"][0].endswith(f"|state|v{st.state_version}")
        for c in ans["citations"]:
            if c["source"] == "hot":
                assert c["match_minute"] <= ans["as_of_minute"] + 1e-9, (a.id, c)
            else:
                assert c["match_date"] < svc.match_date.isoformat()
        assert (
            a.id in [c["id"] for c in ans["citations"]] or rec["fact_refs"]
        )  # evidence was in context


def _client(settings: Settings, llm: FakeLLMClient) -> TestClient:
    return TestClient(create_app(settings, llm=llm))


def test_ask_returns_verified_answer_with_resolvable_citations(
    settings: Settings, replayed: dict[str, Any]
) -> None:
    c = _client(settings, FakeLLMClient())
    resp = c.post(
        f"/api/matches/{MATCH}/ask",
        json={"question": "Should Liverpool make a substitution to freshen up?"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    ans, rec = body["answer"], body["record"]
    assert rec["outcome"] == "verified" and not ans["degraded"]
    assert "get_bench" in " ".join(rec["tool_calls"])  # substitution wording pulls the bench
    store = HotStore(redis_client(settings.redis_url))
    snap = store.snapshot(MATCH)
    clock = json.loads(snap[HotKeys(MATCH).clock])
    assert ans["as_of_minute"] == round(clock["match_second"] / 60, 1)
    for cit in ans["citations"]:
        if cit["source"] == "hot" and "|w" in cit["id"]:
            _, wid, metric = cit["id"].split("|", 2)
            assert metric in snap[HotKeys(MATCH).window(wid)]


def test_ask_falls_back_on_injected_429(settings: Settings, replayed: dict[str, Any]) -> None:
    c = _client(settings, FakeLLMClient([LLMUnavailable("rate_limited", "429")]))
    t0 = time.monotonic()
    resp = c.post(f"/api/matches/{MATCH}/ask", json={"question": "How is West Ham pressing?"})
    assert time.monotonic() - t0 < 3.0
    body = resp.json()
    assert body["answer"]["degraded"] and body["record"]["fallback_reason"] == "llm rate_limited"


def test_ask_validates_inputs(settings: Settings, replayed: dict[str, Any]) -> None:
    c = _client(settings, FakeLLMClient())
    assert (
        c.post(f"/api/matches/{MATCH}/ask", json={"question": "x", "team_id": 1}).status_code == 422
    )
    assert c.post("/api/matches/1/ask", json={"question": "x"}).status_code == 404
