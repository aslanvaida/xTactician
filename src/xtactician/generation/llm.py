"""LLM clients behind one interface. Tests and CI only ever use ``FakeLLMClient``.

``AnthropicClient`` makes one Messages API call with structured output
(``output_config.format`` = the ``LLMDraft`` JSON schema) and validates the text with
Pydantic. Retries are off: the orchestrator owns the time budget, and on a 429, 5xx,
timeout, connection error, refusal or invalid output it serves the template fallback
instead of waiting.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import anthropic
from pydantic import ValidationError

from xtactician.generation.schema import LLMDraft, strict_json_schema

DRAFT_SCHEMA = strict_json_schema(LLMDraft)


class LLMUnavailable(Exception):  # noqa: N818 (domain name, not an error class hierarchy)
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class LLMResult:
    draft: LLMDraft
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    raw_text: str


class LLMClient(Protocol):
    model: str

    def generate(self, system: str, user: str, *, timeout_s: float) -> LLMResult: ...


class AnthropicClient:
    def __init__(
        self,
        model: str = "claude-haiku-5-5",
        *,
        effort: str = "low",
        max_tokens: int = 2000,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self._client = client or anthropic.Anthropic(max_retries=0)

    def generate(self, system: str, user: str, *, timeout_s: float) -> LLMResult:
        t0 = time.monotonic()
        try:
            resp: Any = self._client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": DRAFT_SCHEMA},
                },  # pyright: ignore[reportArgumentType]
                timeout=timeout_s,
            )
        except anthropic.RateLimitError as exc:
            raise LLMUnavailable("rate_limited", "429") from exc
        except anthropic.APITimeoutError as exc:
            raise LLMUnavailable("timeout", f">{timeout_s:.1f}s") from exc
        except anthropic.APIStatusError as exc:
            raise LLMUnavailable(
                "server_error" if exc.status_code >= 500 else "bad_request", str(exc.status_code)
            ) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMUnavailable("connection", type(exc).__name__) from exc
        latency = (time.monotonic() - t0) * 1000
        if resp.stop_reason == "refusal":
            raise LLMUnavailable("refusal", str(getattr(resp.stop_details, "category", "")))
        if resp.stop_reason == "max_tokens":
            raise LLMUnavailable("bad_output", "max_tokens")
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            draft = LLMDraft.model_validate_json(text)
        except ValidationError as exc:
            raise LLMUnavailable("bad_output", "schema validation failed") from exc
        return LLMResult(
            draft, self.model, resp.usage.input_tokens, resp.usage.output_tokens, latency, text
        )


Script = LLMDraft | LLMUnavailable | Callable[[str, str], LLMDraft]


@dataclass
class FakeLLMClient:
    """Deterministic stand-in. Plays ``script`` in order, then falls back to ``default_draft``.

    A script entry can be a draft, an ``LLMUnavailable`` (raised, optionally after
    ``delay_s``), or a function of (system, user).
    """

    script: Sequence[Script] = ()
    delay_s: float = 0.0
    model: str = "fake-llm"
    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def generate(self, system: str, user: str, *, timeout_s: float) -> LLMResult:
        self.calls.append((system, user))
        i = len(self.calls) - 1
        item: Script = self.script[i] if i < len(self.script) else default_draft
        if self.delay_s:
            time.sleep(min(self.delay_s, timeout_s))
            if self.delay_s > timeout_s:
                raise LLMUnavailable("timeout", f">{timeout_s:.1f}s")
        if isinstance(item, LLMUnavailable):
            raise item
        draft = item(system, user) if callable(item) else item
        text = draft.model_dump_json()
        return LLMResult(draft, self.model, len(system + user) // 4, len(text) // 4, 1.0, text)


def default_draft(system: str, user: str) -> LLMDraft:
    """Quote the first two facts verbatim and cite them. Always verifiable."""
    facts = [ln for ln in user.splitlines() if ln.startswith("[F")]
    if not facts:
        return LLMDraft(
            observation="The facts provided do not cover this question yet.",
            historical_precedent=None,
            recommended_adjustment=None,
            recommended_substitution=None,
            cited_facts=[],
            confidence="low",
            insufficient_evidence=True,
        )
    keys = [ln[1 : ln.index("]")] for ln in facts[:2]]
    text = " ".join(ln[ln.index("]") + 2 :] for ln in facts[:2])
    return LLMDraft(
        observation=text,
        historical_precedent=None,
        recommended_adjustment=None,
        recommended_substitution=None,
        cited_facts=keys,
        confidence="low",
        insufficient_evidence=False,
    )
