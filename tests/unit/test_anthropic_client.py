"""The real AnthropicClient against a mocked HTTP transport (no network, no API key)."""

import json
import time
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import pytest
from tests.helpers.generation import context, match, state

from xtactician.generation.llm import AnthropicClient, LLMUnavailable
from xtactician.generation.orchestrator import Generator

GOOD = {
    "observation": "Arsenal conceded 0.214 xT down their left flank over match-minutes 37-47.",
    "historical_precedent": None, "recommended_adjustment": None, "recommended_substitution": None,
    "cited_facts": ["F2"], "confidence": "medium", "insufficient_evidence": False,
}  # fmt: skip


def client(handler: Callable[[httpx2.Request], httpx2.Response]) -> AnthropicClient:
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return AnthropicClient(
        "claude-haiku-5-5",
        client=anthropic.Anthropic(api_key="test-key", max_retries=0, http_client=http),
    )


def message(text: str, stop: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}], "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 812, "output_tokens": 64},
    }  # fmt: skip


def test_success_sends_structured_output_request() -> None:
    seen: dict[str, Any] = {}

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.update(json.loads(req.content))
        return httpx2.Response(200, json=message(json.dumps(GOOD)))

    res = client(handler).generate("sys", "user", timeout_s=2.0)
    assert res.draft.cited_facts == ["F2"] and (res.input_tokens, res.output_tokens) == (812, 64)
    assert seen["model"] == "claude-haiku-5-5"
    assert seen["output_config"]["effort"] == "low"
    assert seen["output_config"]["format"]["type"] == "json_schema"
    assert seen["output_config"]["format"]["schema"]["additionalProperties"] is False


def _err(status: int) -> Callable[[httpx2.Request], httpx2.Response]:
    body = {
        "type": "error",
        "error": {"type": "rate_limit_error" if status == 429 else "api_error", "message": "x"},
    }
    return lambda req: httpx2.Response(status, json=body)


@pytest.mark.parametrize(
    ("status", "reason"), [(429, "rate_limited"), (504, "server_error"), (500, "server_error")]
)
def test_http_errors_map_to_unavailable(status: int, reason: str) -> None:
    with pytest.raises(LLMUnavailable) as e:
        client(_err(status)).generate("sys", "user", timeout_s=2.0)
    assert e.value.reason == reason


def test_timeout_maps_to_unavailable() -> None:
    def handler(req: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=req)

    with pytest.raises(LLMUnavailable) as e:
        client(handler).generate("sys", "user", timeout_s=2.0)
    assert e.value.reason == "timeout"


@pytest.mark.parametrize(
    ("text", "stop", "reason"),
    [
        ("{}", "refusal", "refusal"),
        ('{"observation": 1}', "end_turn", "bad_output"),
        ("", "max_tokens", "bad_output"),
    ],
)
def test_unusable_responses(text: str, stop: str, reason: str) -> None:
    with pytest.raises(LLMUnavailable) as e:
        client(lambda req: httpx2.Response(200, json=message(text, stop))).generate(
            "s", "u", timeout_s=2.0
        )
    assert e.value.reason == reason


def test_injected_429_end_to_end_serves_fallback_within_3s() -> None:
    t0 = time.monotonic()
    o = Generator(client(_err(429))).run("alert", "Explain.", context(), match(), state())
    assert time.monotonic() - t0 < 3.0
    assert o.answer.degraded and o.record.fallback_reason == "llm rate_limited"
