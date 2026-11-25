"""Claim verification (invariant 3). Pure.

* **Numbers.** Every number token in the answer's text fields must match a number in
  the context the model was given, within the rounding the answer uses: a claim written
  with d decimals matches context value v when |claim - v| <= 0.5 * 10^-d.
* **Names.** Capitalised tokens that look like proper nouns (any capitalised token not
  at the start of a sentence, plus sentence-initial tokens that are known player or team
  names) must appear in the context text. Known player names must also be in this
  match's squad.
* **Citations.** Every cited key must exist in the context.
* **Causal language** (invariant 6) is rejected.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from xtactician.generation.schema import LLMDraft
from xtactician.retrieval.facts import Context

NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?")
WORD = re.compile(r"[A-ZÀ-Þ][\w'\u2019\-]*", re.UNICODE)
CAUSAL = re.compile(
    r"\b(caus(e|es|ed|ing)|led to|leads to|resulted in|results in|because of|due to|thanks to|"
    r"responsible for|made them)\b",
    re.IGNORECASE,
)
ALWAYS_OK = frozenset({"PPDA", "xT", "SD", "LLM", "Template", "Alert", "FLANK_OVERLOAD_RISK", "I"})


@dataclass(slots=True)
class Verification:
    ok: bool
    unverified_numbers: list[str] = field(default_factory=list[str])
    unverified_names: list[str] = field(default_factory=list[str])
    unknown_citations: list[str] = field(default_factory=list[str])
    causal_phrases: list[str] = field(default_factory=list[str])
    illegal_substitution: str | None = None

    def problems(self) -> list[str]:
        out: list[str] = []
        if self.unverified_numbers:
            out.append(f"numbers not in the facts: {', '.join(self.unverified_numbers)}")
        if self.unverified_names:
            out.append(f"names not in the facts: {', '.join(self.unverified_names)}")
        if self.unknown_citations:
            out.append(f"unknown fact keys: {', '.join(self.unknown_citations)}")
        if self.causal_phrases:
            out.append(f"causal language: {', '.join(self.causal_phrases)}")
        if self.illegal_substitution:
            out.append(f"illegal substitution: {self.illegal_substitution}")
        return out


def _decimals(tok: str) -> int:
    return len(tok.split(".", 1)[1]) if "." in tok else 0


def context_numbers(text: str) -> list[float]:
    return [float(t) for t in NUMBER.findall(text)]


def number_ok(tok: str, values: Iterable[float]) -> bool:
    x = float(tok)
    tol = 0.5 * 10 ** (-_decimals(tok)) + 1e-9
    return any(abs(x - v) <= tol for v in values)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;:])\s+", text) if s]


def name_candidates(text: str, known: frozenset[str]) -> list[str]:
    """Proper-noun-like tokens: non-initial capitalised words, or initial known names."""
    out: list[str] = []
    for sent in _sentences(text):
        words = WORD.findall(sent)
        stripped = sent.lstrip("\"'([ ")
        for w in words:
            initial = stripped.startswith(w)
            if w in ALWAYS_OK:
                continue
            if not initial or w in known:
                out.append(w)
    return out


def verify_text(text: str, ctx: Context, known_name_tokens: frozenset[str]) -> Verification:
    corpus = ctx.text_corpus()
    values = context_numbers(corpus)
    corpus_words = set(WORD.findall(corpus))
    squad_tokens = {tok for n in ctx.squad_names for tok in WORD.findall(n)}
    v = Verification(ok=True)
    for tok in NUMBER.findall(text):
        if not number_ok(tok, values):
            v.unverified_numbers.append(tok)
    for w in name_candidates(text, known_name_tokens):
        not_in_context = w not in corpus_words
        other_player = w in known_name_tokens and w not in squad_tokens  # outside this squad
        if not_in_context or other_player:
            v.unverified_names.append(w)
    v.causal_phrases = [m.group(0) for m in CAUSAL.finditer(text)]
    v.ok = not (v.unverified_numbers or v.unverified_names or v.causal_phrases)
    return v


def verify_draft(draft: LLMDraft, ctx: Context, known_name_tokens: frozenset[str]) -> Verification:
    fields = [
        draft.observation,
        draft.historical_precedent or "",
        draft.recommended_adjustment or "",
    ]
    sub = draft.recommended_substitution
    if sub is not None:
        fields.append(f"Substitution for {sub.team}: {sub.player_off} off, {sub.player_on} on.")
    v = verify_text("\n".join(fields), ctx, known_name_tokens)
    keys = ctx.keys()
    v.unknown_citations = [k for k in draft.cited_facts if k not in keys]
    v.ok = v.ok and not v.unknown_citations
    return v
