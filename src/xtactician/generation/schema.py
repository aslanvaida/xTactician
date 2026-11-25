"""Output schemas. ``LLMDraft`` is what the model writes. ``TacticalAnswer`` is what users get.

The model never sets system fields (as_of, state_version, citations' provenance,
degraded). The orchestrator fills those from the context it actually passed.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

Confidence = Literal["low", "medium", "high"]


class SubstitutionSuggestion(BaseModel):
    team: str = Field(description="Team name exactly as written in the facts")
    player_off: str = Field(description="Player on the pitch, name exactly as in the facts")
    player_on: str = Field(description="Available substitute, name exactly as in the facts")


class LLMDraft(BaseModel):
    observation: str
    historical_precedent: str | None
    recommended_adjustment: str | None
    recommended_substitution: SubstitutionSuggestion | None
    cited_facts: list[str] = Field(description="Keys of the facts used, e.g. ['F1', 'F4']")
    confidence: Confidence
    insufficient_evidence: bool


class Citation(BaseModel):
    source: Literal["hot", "cold"]
    id: str  # metric row id / summary id / alert id / cold row id
    match_id: int
    match_minute: float | None  # hot citations
    match_date: date | None  # cold citations


class TacticalAnswer(BaseModel):
    observation: str
    historical_precedent: str | None
    recommended_adjustment: str | None
    citations: list[Citation]
    as_of_minute: float
    state_version: int
    confidence: Confidence
    insufficient_evidence: bool
    degraded: bool = False  # True when served from the template fallback
    recommended_substitution: SubstitutionSuggestion | None = None


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """A JSON schema for structured outputs, with every object closed and all fields required.

    Pydantic's schema is adapted: ``$ref`` is inlined, titles and defaults are dropped,
    and objects get ``additionalProperties: false`` with every property required (optional
    fields stay nullable).
    """
    raw = model.model_json_schema()
    defs: dict[str, Any] = raw.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            d: dict[str, Any] = node  # pyright: ignore[reportUnknownVariableType]
            if "$ref" in d:
                return walk(defs[str(d["$ref"]).rsplit("/", 1)[-1]])
            out = {k: walk(v) for k, v in d.items() if k not in ("title", "default")}
            if out.get("type") == "object" and "properties" in out:
                out["additionalProperties"] = False
                out["required"] = list(out["properties"])
            return out
        if isinstance(node, list):
            return [walk(x) for x in node]  # pyright: ignore[reportUnknownVariableType]
        return node

    return walk(raw)
