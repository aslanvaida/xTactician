"""Per-match service wiring shared by the API and the alert worker."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import redis

from xtactician.config import Settings
from xtactician.data.match_context import find_match, load_context
from xtactician.embeddings import BgeEmbedder, Embedder, HashEmbedder
from xtactician.features.context import MatchContext
from xtactician.generation.chaos import ChaosLLMClient
from xtactician.generation.llm import AnthropicClient, FakeLLMClient, LLMClient
from xtactician.generation.orchestrator import Generator
from xtactician.retrieval.tools import ToolEnv
from xtactician.stores.cold import AsOf, ColdStore, make_engine
from xtactician.stores.hot import HotReader, redis_client


def make_llm(s: Settings) -> LLMClient:
    inner: LLMClient = (
        FakeLLMClient()
        if s.llm_provider == "fake"
        else AnthropicClient(s.llm_model, effort=s.llm_effort)
    )
    return ChaosLLMClient(inner) if s.dev_chaos else inner


def make_embedder(s: Settings) -> Embedder:
    return BgeEmbedder() if s.embedder == "bge" else HashEmbedder()


@dataclass(slots=True)
class MatchServices:
    match: MatchContext
    match_date: date
    env: ToolEnv
    generator: Generator
    redis: redis.Redis


def build_match_services(
    s: Settings,
    match_id: int,
    *,
    llm: LLMClient,
    embedder: Embedder | None,
    cold: ColdStore | None = None,
    client: redis.Redis | None = None,
) -> MatchServices:
    m = find_match(s, match_id)
    ctx = load_context(s, match_id)
    r = client or redis_client(s.redis_url)
    cold = cold or ColdStore(make_engine(s.postgres_dsn))
    env = ToolEnv(ctx=ctx, match_date=m.match_date, hot=HotReader(r), cold=cold, embedder=embedder)
    names = cold.player_names(as_of=AsOf(m.match_date)) | {
        p.name for t in (ctx.home, ctx.away) for p in t.roster
    }
    gen = Generator(
        llm,
        budget_s=s.answer_budget_s,
        llm_timeout_s=s.llm_timeout_s,
        known_name_tokens=Generator.name_tokens(frozenset(names)),
    )
    return MatchServices(ctx, m.match_date, env, gen, r)
