"""Answer generation: one structured LLM call, verified, with one repair and a fallback.

Flow (all within ``budget_s``, 3 s by default):

1. If the context is marked insufficient (nothing measured yet), return a template
   answer with ``insufficient_evidence: true``. No LLM call is made.
2. Call the LLM with timeout ``min(llm_timeout_s, remaining - reserve)``.
3. Verify numbers, names, citations, causal language and substitution legality. If
   everything passes, compose the ``TacticalAnswer``.
4. Otherwise, if there is time left, make **one** repair call that lists the failing
   claims, and verify again.
5. Otherwise, or on any LLM failure (429, 5xx, timeout, refusal, bad output), serve a
   template answer built from the facts with ``degraded: true``.

Every outcome is logged and returned in a ``GenerationRecord`` (for Langfuse in M8).
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from xtactician.features.context import MatchContext
from xtactician.features.state import GameStateSnapshot
from xtactician.generation.legality import check_substitution
from xtactician.generation.llm import LLMClient, LLMResult, LLMUnavailable
from xtactician.generation.prompts import Prompt, load_prompt
from xtactician.generation.schema import Citation, LLMDraft, TacticalAnswer
from xtactician.generation.verifier import WORD, Verification, verify_draft, verify_text
from xtactician.observability.tracing import tracer
from xtactician.retrieval.facts import Context, estimate_tokens

log = logging.getLogger("xtactician.generation")
Kind = Literal["alert", "ask"]
CONTEXT_BUDGET_TOKENS = 2500


@dataclass(slots=True)
class Attempt:
    kind: Literal["initial", "repair"]
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    error: str | None = None
    verified: bool | None = None
    problems: list[str] = field(default_factory=list[str])


@dataclass(slots=True)
class GenerationRecord:
    kind: Kind
    prompt_id: str
    context_tokens: int
    fact_refs: list[str]
    tool_calls: list[str]
    attempts: list[Attempt] = field(default_factory=list[Attempt])
    outcome: Literal["verified", "repaired", "fallback", "insufficient"] = "fallback"
    fallback_reason: str | None = None
    total_ms: float = 0.0


@dataclass(slots=True)
class Outcome:
    answer: TacticalAnswer
    record: GenerationRecord


def _citations(ctx: Context, keys: list[str]) -> list[Citation]:
    facts = ctx.keys()
    out: list[Citation] = []
    for k in dict.fromkeys(keys):
        f = facts.get(k)
        if f is not None:
            out.append(Citation(source=f.source, id=f.ref, match_id=f.match_id,
                                match_minute=f.match_minute, match_date=f.match_date))  # fmt: skip
    return out


def _template(ctx: Context, *, insufficient: bool) -> tuple[str, list[str]]:
    """Observation text from the highest-priority facts, quoted verbatim."""
    if insufficient or not ctx.facts:
        return ("Not enough has been measured at this point in the match to answer.", [])
    keys = ctx.keys()
    ranked = sorted(keys, key=lambda k: (keys[k].priority, int(k[1:])))[:3]
    ranked.sort(key=lambda k: int(k[1:]))
    return (" ".join(keys[k].text for k in ranked), ranked)


class Generator:
    def __init__(
        self,
        llm: LLMClient,
        *,
        prompt: Prompt | None = None,
        budget_s: float = 3.0,
        llm_timeout_s: float = 2.0,
        reserve_s: float = 0.3,
        known_name_tokens: frozenset[str] = frozenset(),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.llm = llm
        self.prompt = prompt or load_prompt()
        self.budget_s = budget_s
        self.llm_timeout_s = llm_timeout_s
        self.reserve_s = reserve_s
        self.known = known_name_tokens
        self.clock = clock

    @staticmethod
    def name_tokens(names: frozenset[str]) -> frozenset[str]:
        return frozenset(tok for n in names for tok in WORD.findall(n))

    def _user(self, ctx: Context, request: str) -> str:
        return f"{ctx.render()}\n\nRequest: {request}"

    def _check(
        self, draft: LLMDraft, ctx: Context, match: MatchContext, state: GameStateSnapshot | None
    ) -> Verification:
        v = verify_draft(draft, ctx, self.known)
        if draft.recommended_substitution is not None:
            reason = (
                "no game state"
                if state is None
                else check_substitution(match, state, draft.recommended_substitution)
            )
            if reason is not None:
                v.illegal_substitution = reason
                v.ok = False
        if draft.insufficient_evidence and (
            draft.recommended_adjustment or draft.recommended_substitution
        ):
            v.ok = False
            v.illegal_substitution = (
                v.illegal_substitution or "a recommendation was given with insufficient_evidence"
            )
        return v

    def run(
        self,
        kind: Kind,
        request: str,
        ctx: Context,
        match: MatchContext,
        state: GameStateSnapshot | None,
    ) -> Outcome:
        with tracer().start_as_current_span("generate.answer") as sp:
            out = self._run(kind, request, ctx, match, state)
            r = out.record
            sp.set_attributes(
                {
                    "xt.kind": kind,
                    "xt.outcome": r.outcome,
                    "xt.fallback_reason": r.fallback_reason or "",
                    "xt.context_tokens": r.context_tokens,
                    "xt.tool_calls": json.dumps(r.tool_calls),
                    "xt.fact_refs": json.dumps(r.fact_refs),
                    "xt.prompt_id": r.prompt_id,
                    "xt.degraded": out.answer.degraded,
                    "langfuse.session.id": f"match-{match.match_id}",
                }
            )
            return out

    def _run(
        self,
        kind: Kind,
        request: str,
        ctx: Context,
        match: MatchContext,
        state: GameStateSnapshot | None,
    ) -> Outcome:
        t0 = self.clock()
        fixed = estimate_tokens(self.prompt.text) + estimate_tokens(f"\n\nRequest: {request}")
        used = ctx.trim_to(CONTEXT_BUDGET_TOKENS, fixed)
        rec = GenerationRecord(
            kind, self.prompt.id, used, [f.ref for f in ctx.facts], list(ctx.tool_calls)
        )

        def finish(answer: TacticalAnswer, outcome: str, reason: str | None = None) -> Outcome:
            rec.outcome = outcome  # type: ignore[assignment]
            rec.fallback_reason = reason
            rec.total_ms = (self.clock() - t0) * 1000
            log.info("generation %s outcome=%s reason=%s attempts=%s", kind, outcome, reason,
                     [(a.kind, a.verified, a.error, a.problems) for a in rec.attempts])  # fmt: skip
            return Outcome(answer, rec)

        if ctx.insufficient:
            return finish(
                self.template(ctx, insufficient=True), "insufficient", "nothing measured yet"
            )

        user = self._user(ctx, request)
        for attempt_kind in ("initial", "repair"):
            remaining = self.budget_s - (self.clock() - t0) - self.reserve_s
            if attempt_kind == "repair" and remaining < 0.8:
                return finish(self.template(ctx), "fallback", "no time left for repair")
            att = Attempt(attempt_kind)  # type: ignore[arg-type]
            rec.attempts.append(att)
            with tracer().start_as_current_span("llm.generate") as sp:
                sp.set_attributes(self._generation_attrs(attempt_kind, user))
                try:
                    res: LLMResult = self.llm.generate(
                        self.prompt.text,
                        user,
                        timeout_s=max(0.1, min(self.llm_timeout_s, remaining)),
                    )
                except LLMUnavailable as exc:
                    att.error = exc.reason
                    sp.set_attribute("langfuse.observation.level", "WARNING")
                    sp.set_attribute("langfuse.observation.status_message", f"llm {exc.reason}")
                    return finish(self.template(ctx), "fallback", f"llm {exc.reason}")
                att.model, att.latency_ms = res.model, res.latency_ms
                att.input_tokens, att.output_tokens = res.input_tokens, res.output_tokens
                v = self._check(res.draft, ctx, match, state)
                att.verified, att.problems = v.ok, v.problems()
                sp.set_attributes(
                    {
                        "langfuse.observation.model.name": res.model,
                        "langfuse.observation.output": res.raw_text,
                        "langfuse.observation.usage_details": json.dumps(
                            {"input": res.input_tokens, "output": res.output_tokens}
                        ),
                        "langfuse.observation.metadata.verified": v.ok,
                        "langfuse.observation.metadata.problems": json.dumps(att.problems),
                        "langfuse.observation.metadata.latency_ms": res.latency_ms,
                    }
                )
            if v.ok:
                return finish(
                    self.compose(res.draft, ctx),
                    "verified" if attempt_kind == "initial" else "repaired",
                )
            user = (
                f"{self._user(ctx, request)}\n\nYour previous answer failed verification: "
                + "; ".join(v.problems())
                + ". Rewrite it using only the facts above, copying numbers and names exactly."
            )
        return finish(self.template(ctx), "fallback", "verification failed after repair")

    def _generation_attrs(self, attempt: str, user: str) -> dict[str, str | int | float | bool]:
        name, _, ver = self.prompt.version.rpartition("-v")
        return {
            "langfuse.observation.type": "generation",
            "langfuse.observation.model.name": self.llm.model,
            "langfuse.observation.input": user,
            "langfuse.observation.prompt.name": name or self.prompt.version,
            "langfuse.observation.prompt.version": int(ver) if ver.isdigit() else 1,
            "langfuse.observation.metadata.prompt_id": self.prompt.id,
            "langfuse.observation.metadata.attempt": attempt,
        }

    def compose(self, d: LLMDraft, ctx: Context) -> TacticalAnswer:
        return TacticalAnswer(
            observation=d.observation,
            historical_precedent=d.historical_precedent,
            recommended_adjustment=d.recommended_adjustment,
            recommended_substitution=d.recommended_substitution,
            citations=_citations(ctx, d.cited_facts),
            as_of_minute=ctx.as_of_minute,
            state_version=ctx.state_version,
            confidence=d.confidence,
            insufficient_evidence=d.insufficient_evidence,
        )

    def template(self, ctx: Context, *, insufficient: bool = False) -> TacticalAnswer:
        text, keys = _template(ctx, insufficient=insufficient)
        v = verify_text(text, ctx, self.known)
        if not v.ok:  # should never happen: the text is copied from facts
            log.error("template answer failed verification: %s", v.problems())
            text, keys = ("Live metrics are temporarily unavailable.", [])
        return TacticalAnswer(
            observation=text,
            historical_precedent=None,
            recommended_adjustment=None,
            citations=_citations(ctx, keys),
            as_of_minute=ctx.as_of_minute,
            state_version=ctx.state_version,
            confidence="low",
            insufficient_evidence=insufficient,
            degraded=not insufficient,
        )
