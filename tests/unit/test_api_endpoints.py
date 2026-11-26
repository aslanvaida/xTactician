"""F1 endpoints that need no services: match list, xT grid, traces, chaos flag."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.helpers.generation import context, draft, match, state

from xtactician.api.app import create_app
from xtactician.config import get_settings
from xtactician.generation.chaos import ChaosLLMClient
from xtactician.generation.llm import FakeLLMClient, LLMUnavailable
from xtactician.generation.orchestrator import Generator

FORBIDDEN = {"home_score", "away_score", "score", "result", "goals", "winner", "outcome"}


def _keys(obj: Any) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _keys(v)}
    return set()


@pytest.mark.requires_data
def test_match_list_has_no_scores_and_disables_training_matches(real_data_dir: Path) -> None:
    body = TestClient(create_app(get_settings())).get("/api/matches").json()
    assert len(body) == 380
    assert not (_keys(body) & FORBIDDEN)
    train = [m for m in body if m["split"] == "train"]
    assert len(train) == 190 and all(
        not m["selectable"] and "ADR-008" in m["disabled_reason"] for m in train
    )
    assert all(m["selectable"] for m in body if m["split"] in ("dev", "test"))
    assert [m["match_date"] for m in body] == sorted(m["match_date"] for m in body)


def test_xt_grid_endpoint() -> None:
    b = TestClient(create_app(get_settings())).get("/api/xt/grid").json()
    assert (b["n_x"], b["n_y"], len(b["grid"])) == (12, 8, 96)
    assert b["training_match_weeks"] == [1, 19] and b["n_training_matches"] == 190
    assert len(b["content_hash"]) == 16


def test_trace_endpoint_reads_jsonl(tmp_path: Path) -> None:
    tdir = tmp_path / "traces"
    tdir.mkdir()
    spans = [
        {
            "trace_id": "a" * 32,
            "span_id": "2",
            "parent_id": "1",
            "name": "llm.generate",
            "start_ns": 2_000_000,
            "end_ns": 5_000_000,
            "attributes": {
                "langfuse.observation.type": "generation",
                "langfuse.observation.input": "big prompt",
            },
        },
        {
            "trace_id": "a" * 32,
            "span_id": "1",
            "parent_id": None,
            "name": "replay.publish",
            "start_ns": 1_000_000,
            "end_ns": 1_500_000,
            "attributes": {},
        },
        {
            "trace_id": "b" * 32,
            "span_id": "9",
            "parent_id": None,
            "name": "other",
            "start_ns": 0,
            "end_ns": 1,
            "attributes": {},
        },
    ]
    (tdir / "x.jsonl").write_text("\n".join(json.dumps(s) for s in spans) + "\n")
    s = get_settings().model_copy(
        update={"trace_dir": tdir, "langfuse_public_key": "pk", "langfuse_secret_key": "sk"}
    )
    b = TestClient(create_app(s)).get(f"/api/traces/{'a' * 32}").json()
    assert [x["name"] for x in b["spans"]] == ["replay.publish", "llm.generate"]
    assert b["spans"][1]["duration_ms"] == 3.0
    assert "langfuse.observation.input" not in b["spans"][1]["attributes"]  # prompts are not echoed
    assert b["langfuse_url"].endswith(f"/traces/{'a' * 32}")


def test_chaos_endpoint_is_404_unless_enabled() -> None:
    off = TestClient(create_app(get_settings().model_copy(update={"dev_chaos": False})))
    assert off.post("/api/dev/chaos/llm", json={"mode": "429"}).status_code == 404
    chaos = ChaosLLMClient(FakeLLMClient())
    on = TestClient(create_app(get_settings().model_copy(update={"dev_chaos": True}), llm=chaos))
    assert on.post("/api/dev/chaos/llm", json={"mode": "504"}).json() == {"mode": "504"}
    assert chaos.mode == "504"
    assert on.post("/api/dev/chaos/llm", json={"mode": "bogus"}).status_code == 422


@pytest.mark.parametrize(("mode", "reason"), [("429", "rate_limited"), ("504", "server_error")])
def test_chaos_fails_exactly_the_next_call(mode: str, reason: str) -> None:
    chaos = ChaosLLMClient(FakeLLMClient())
    chaos.arm(mode)  # type: ignore[arg-type]
    with pytest.raises(LLMUnavailable) as e:
        chaos.generate("s", "u", timeout_s=2.0)
    assert e.value.reason == reason and chaos.mode == "off"
    good = draft("Arsenal conceded 0.214 xT down their left flank.", cited=["F2"])
    chaos2 = ChaosLLMClient(FakeLLMClient([good, good]))
    chaos2.arm(mode)  # type: ignore[arg-type]
    first = Generator(chaos2).run("ask", "q", context(), match(), state())
    second = Generator(chaos2).run("ask", "q", context(), match(), state())
    assert first.answer.degraded and first.record.fallback_reason == f"llm {reason}"
    assert not second.answer.degraded


def test_openapi_includes_sse_payload_components() -> None:
    schema = create_app(get_settings()).openapi()
    comps = schema["components"]["schemas"]
    for name in (
        "SSETick",
        "SSEAlert",
        "SSEAnswer",
        "SSEReset",
        "MatchListItem",
        "History",
        "EvidenceOut",
    ):
        assert name in comps, name
    assert "home_score" not in json.dumps(comps["MatchListItem"])
