"""Facts: the unit of retrieved context. Pure.

Every fact the model sees is a short sentence with its numbers written out, plus the id
of the stored row it came from. The prompt shows short keys (``F1``, ``F2``, ...). The
model cites keys, and the orchestrator maps them back to row ids. The verifier checks
every number and name in an answer against exactly these fact texts.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

Source = Literal["hot", "cold"]


@dataclass(frozen=True, slots=True)
class Fact:
    ref: str  # stored row id (metric row, summary, alert, cold row)
    source: Source
    match_id: int
    text: str
    priority: int = 5  # lower = kept first when trimming to the token budget
    match_minute: float | None = None  # hot facts
    match_date: date | None = None  # cold facts


def estimate_tokens(text: str) -> int:
    """Conservative token estimate (about 3.5 characters per token for this English/number mix)."""
    return int(len(text) / 3.5) + 1


@dataclass(slots=True)
class Context:
    match_id: int
    as_of_second: float
    state_version: int
    header: str
    facts: list[Fact] = field(default_factory=list[Fact])
    squad_names: frozenset[str] = frozenset()
    insufficient: bool = False
    tool_calls: list[str] = field(default_factory=list[str])

    @property
    def as_of_minute(self) -> float:
        return round(self.as_of_second / 60, 1)

    def keys(self) -> dict[str, Fact]:
        return {f"F{i}": f for i, f in enumerate(self.facts, 1)}

    def render(self) -> str:
        lines = [self.header, "Facts:"]
        lines += [f"[{k}] {f.text}" for k, f in self.keys().items()]
        return "\n".join(lines)

    def text_corpus(self) -> str:
        return self.render()

    def add(self, facts: Iterable[Fact], tool: str) -> None:
        seen = {f.ref + f.text for f in self.facts}
        new = [f for f in facts if f.ref + f.text not in seen]
        self.facts.extend(new)
        self.tool_calls.append(f"{tool}:{len(new)}")

    def trim_to(self, budget_tokens: int, fixed_tokens: int) -> int:
        """Drop the lowest-priority facts until the prompt fits. Returns tokens used."""
        order = sorted(range(len(self.facts)), key=lambda i: (self.facts[i].priority, i))
        kept: list[int] = []
        used = fixed_tokens + estimate_tokens(self.header + "\nFacts:")
        for i in order:
            cost = estimate_tokens(f"[F{len(kept) + 1}] {self.facts[i].text}") + 1
            if used + cost > budget_tokens:
                continue
            kept.append(i)
            used += cost
        self.facts = [self.facts[i] for i in sorted(kept)]
        return used


def fmt(v: float | None, digits: int = 3) -> str:
    return "n/a" if v is None else f"{v:.{digits}f}"


def minutes(start_s: float, end_s: float) -> str:
    return f"match-minutes {int(start_s // 60)}-{round(end_s / 60)}"


def names_line(names: Sequence[str]) -> str:
    return ", ".join(names) if names else "none"
