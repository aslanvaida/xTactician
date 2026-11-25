"""FastAPI application.

M7: ``POST /api/matches/{id}/ask`` answers a question from hot and cold context as of the
current match clock (no cache yet). M8 adds SSE streams, state endpoints and the dashboard.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from xtactician.config import Settings, get_settings
from xtactician.embeddings import Embedder
from xtactician.generation.alert_worker import record_json
from xtactician.generation.llm import LLMClient
from xtactician.retrieval.tools import plan_for_question
from xtactician.services import MatchServices, build_match_services, make_embedder, make_llm


class AskRequest(BaseModel):
    question: str
    team_id: int | None = None


def answers_log_key(match_id: int) -> str:
    return f"xtgen:{match_id}:answers"


def create_app(
    settings: Settings | None = None,
    *,
    llm: LLMClient | None = None,
    embedder: Embedder | None = None,
) -> FastAPI:
    s = settings or get_settings()
    app = FastAPI(title="xTactician")
    services: dict[int, MatchServices] = {}
    state: dict[str, Any] = {"llm": llm, "embedder": embedder}

    def svc(match_id: int) -> MatchServices:
        if match_id not in services:
            if state["llm"] is None:
                state["llm"] = make_llm(s)
            if state["embedder"] is None:
                state["embedder"] = make_embedder(s)
            try:
                services[match_id] = build_match_services(
                    s, match_id, llm=state["llm"], embedder=state["embedder"]
                )
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
        return services[match_id]

    app.state.services = services
    app.state.svc = svc

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/matches/{match_id}/ask")
    def ask(match_id: int, req: AskRequest) -> dict[str, Any]:
        sv = svc(match_id)
        clock = sv.env.hot.clock(match_id)
        if clock is None:
            raise HTTPException(409, "match is not being replayed (no hot state)")
        as_of = clock[0]
        if req.team_id is not None and req.team_id not in sv.match.team_ids:
            raise HTTPException(422, "team_id is not in this match")
        ctx = plan_for_question(sv.env, req.question, as_of_second=as_of, team_id=req.team_id)
        st = sv.env.hot.state(match_id, as_of_second=as_of)
        outcome = sv.generator.run("ask", req.question, ctx, sv.match, st)
        body = {
            "question": req.question,
            "answer": json.loads(outcome.answer.model_dump_json()),
            "record": record_json(outcome),
        }
        sv.redis.rpush(answers_log_key(match_id), json.dumps(body))
        return body

    return app
