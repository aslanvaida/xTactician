import time

import pytest
from tests.helpers.generation import context, draft, match, state

from xtactician.generation.llm import FakeLLMClient, LLMUnavailable
from xtactician.generation.orchestrator import CONTEXT_BUDGET_TOKENS, Generator
from xtactician.generation.schema import SubstitutionSuggestion as Sub
from xtactician.retrieval.facts import Fact, estimate_tokens

GOOD = draft(
    "Arsenal conceded 0.214 xT down their left flank over match-minutes 37-47 (z = 6.5).",
    cited=["F2", "F3"],
)
BAD = draft("Arsenal conceded 0.512 xT, so Lionel Messi should come on.", cited=["F2"])


def run(llm: FakeLLMClient, **kw: object):  # type: ignore[no-untyped-def]
    gen = Generator(llm, **kw)  # type: ignore[arg-type]
    return gen.run("alert", "Explain this alert.", context(), match(), state())


def test_verified_answer_composes_citations_and_system_fields() -> None:
    o = run(FakeLLMClient([GOOD]))
    a = o.answer
    assert o.record.outcome == "verified" and not a.degraded
    assert (a.as_of_minute, a.state_version) == (47.0, 7)
    assert [c.id for c in a.citations] == ["999|alert", "999|w15-02820|team:2:ppda"]
    assert all(c.source == "hot" and c.match_minute == 47.0 for c in a.citations)


def test_one_repair_attempt_with_the_failing_claims() -> None:
    llm = FakeLLMClient([BAD, GOOD])
    o = run(llm)
    assert o.record.outcome == "repaired" and not o.answer.degraded
    repair_prompt = llm.calls[1][1]
    assert (
        "0.512" in repair_prompt
        and "Messi" in repair_prompt
        and "failed verification" in repair_prompt
    )


def test_two_failures_serve_verified_template() -> None:
    o = run(FakeLLMClient([BAD, BAD]))
    assert o.record.outcome == "fallback" and o.answer.degraded
    assert "0.214" in o.answer.observation and "Messi" not in o.answer.observation
    assert [a.verified for a in o.record.attempts] == [False, False]


@pytest.mark.parametrize("reason", ["rate_limited", "server_error", "refusal", "bad_output"])
def test_llm_failure_serves_fallback_fast(reason: str) -> None:
    t0 = time.monotonic()
    o = run(FakeLLMClient([LLMUnavailable(reason)]))
    assert time.monotonic() - t0 < 3.0
    assert o.answer.degraded and o.record.fallback_reason == f"llm {reason}"
    assert o.answer.citations  # the template still cites its facts


def test_slow_llm_times_out_and_fallback_within_three_seconds() -> None:
    t0 = time.monotonic()
    o = run(FakeLLMClient(delay_s=10.0), llm_timeout_s=2.0, budget_s=3.0)
    elapsed = time.monotonic() - t0
    assert 1.9 < elapsed < 3.0, elapsed
    assert o.answer.degraded and o.record.fallback_reason == "llm timeout"


def test_illegal_substitution_triggers_repair_then_fallback() -> None:
    illegal = draft(
        "Arsenal conceded 0.214 xT down their left flank.",
        adjustment="Arsenal could add a fresh full-back.",
        sub=Sub(team="Arsenal", player_off="Nacho Monreal", player_on="Calum Chambers"),
    )
    o = run(FakeLLMClient([illegal, illegal]))
    assert o.record.outcome == "fallback"
    assert any("already been used" in p for a in o.record.attempts for p in a.problems)
    assert o.answer.recommended_substitution is None


def test_legal_substitution_passes_through() -> None:
    legal = draft(
        "Arsenal conceded 0.214 xT down their left flank.",
        cited=["F2", "F5"],
        adjustment="One association to consider is fresh legs on that flank.",
        sub=Sub(team="Arsenal", player_off="Nacho Monreal", player_on="Kieran Gibbs"),
    )
    o = run(FakeLLMClient([legal]))
    assert o.record.outcome == "verified" and o.answer.recommended_substitution is not None


def test_insufficient_context_skips_llm() -> None:
    llm = FakeLLMClient()
    ctx = context()
    ctx.insufficient = True
    o = Generator(llm).run("ask", "How are they pressing?", ctx, match(), state())
    assert llm.calls == [] and o.answer.insufficient_evidence and not o.answer.degraded


def test_context_budget_is_enforced() -> None:
    ctx = context()
    ctx.add(
        [
            Fact(f"r{i}", "hot", 999, f"Padding fact number {i} with value {i}.{i}.", 6)
            for i in range(500)
        ],
        "pad",
    )
    llm = FakeLLMClient()
    gen = Generator(llm)
    o = gen.run("ask", "What is happening?", ctx, match(), state())
    assert o.record.context_tokens <= CONTEXT_BUDGET_TOKENS
    system, user = llm.calls[0]
    assert estimate_tokens(system) + estimate_tokens(user) <= CONTEXT_BUDGET_TOKENS + 10
    assert "Alert FLANK_OVERLOAD_RISK" in user  # high-priority facts survive trimming
