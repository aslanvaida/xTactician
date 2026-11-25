import pytest
from tests.helpers.generation import context, draft

from xtactician.generation.llm import DRAFT_SCHEMA
from xtactician.generation.orchestrator import Generator
from xtactician.generation.verifier import verify_draft

KNOWN = Generator.name_tokens(
    frozenset({"Wayne Rooney", "Mesut Özil", "Theo Walcott", "Héctor Bellerín", "Nacho Monreal"})
)


def check(text: str, **kw: object):  # type: ignore[no-untyped-def]
    return verify_draft(draft(text, **kw), context(), KNOWN)  # type: ignore[arg-type]


def test_faithful_answer_passes() -> None:
    v = check(
        "Arsenal conceded 0.214 xT down their left flank over match-minutes 37-47, against a baseline of 0.019 (z = 6.5). Their PPDA was 11.4."
    )
    assert v.ok, v.problems()


@pytest.mark.parametrize("claim", ["0.21", "0.2", "6", "11"])
def test_rounding_tolerance_accepts_rounded_values(claim: str) -> None:
    assert check(f"Arsenal conceded about {claim} on that measure.").ok


@pytest.mark.parametrize("claim", ["0.912", "0.22", "7.5", "38", "-0.214"])
def test_fabricated_numbers_rejected(claim: str) -> None:
    v = check(f"Arsenal conceded {claim} xT down their left flank.")
    assert not v.ok and v.unverified_numbers == [claim]


def test_fabricated_name_rejected() -> None:
    v = check("Arsenal could bring on Lionel Messi down the left flank.")
    assert not v.ok and {"Lionel", "Messi"} <= set(v.unverified_names)


def test_real_name_outside_squad_rejected_even_at_sentence_start() -> None:
    v = check("Rooney would add cover. Arsenal conceded 0.214 xT.")
    assert not v.ok and v.unverified_names == ["Rooney"]


def test_squad_name_from_facts_passes_and_ordinary_sentence_starts_ignored() -> None:
    assert check("Historically, Theo Walcott is listed among the available substitutes.").ok


@pytest.mark.parametrize("phrase", ["caused", "led to", "resulted in", "because of"])
def test_causal_language_rejected(phrase: str) -> None:
    v = check(f"The pressing drop {phrase} the 0.214 xT conceded.")
    assert not v.ok and v.causal_phrases


def test_unknown_citation_rejected() -> None:
    v = check("Arsenal conceded 0.214 xT.", cited=["F2", "F99"])
    assert not v.ok and v.unknown_citations == ["F99"]


def test_numbers_in_substitution_and_adjustment_fields_checked() -> None:
    v = check(
        "Arsenal conceded 0.214 xT.", adjustment="Consider moving 8 players left; 5 subs remain."
    )
    assert not v.ok and set(v.unverified_numbers) == {"8", "5"}


def test_schema_is_strict() -> None:
    def walk(node: object) -> None:
        if isinstance(node, dict):
            assert "$ref" not in node and "default" not in node
            if node.get("type") == "object" and "properties" in node:
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(DRAFT_SCHEMA)
    assert set(DRAFT_SCHEMA["required"]) >= {"observation", "cited_facts", "insufficient_evidence"}
