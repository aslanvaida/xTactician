.PHONY: help install up down ps data explore list-matches fit-xt replay consume cold-store demo demo-check up-observability lint format typecheck test test-integration check

help:
	@echo "install | up | down | data | explore | fit-xt | cold-store | demo | demo-check | up-observability | replay | consume | list-matches | lint | format | typecheck | test | test-integration | check"

install:
	uv sync

up-observability:
	docker compose --profile observability up -d --wait

up:
	docker compose up -d --wait
	@# fail loudly instead of silently auto-creating a deleted topic (ADR-011)
	docker compose exec -T redpanda rpk cluster config set auto_create_topics_enabled false

down:
	docker compose down

ps:
	docker compose ps

data:
	uv run python scripts/download_data.py

explore:
	uv run python scripts/explore_data.py

fit-xt:
	uv run python scripts/fit_xt.py

cold-store:
	uv run python scripts/build_cold_store.py

MATCH_ID ?= 3754251
SPEED ?= 20

LLM ?= $(if $(ANTHROPIC_API_KEY),anthropic,fake)

demo:
	uv run python -m xtactician.demo --match-id $(MATCH_ID) --speed $(SPEED) --llm $(LLM)

demo-check:
	uv run python -m xtactician.demo --match-id $(MATCH_ID) --speed $(SPEED) --llm $(LLM) --exit-when-done

replay:
	uv run python -m xtactician.replay --match-id $(MATCH_ID) --speed $(SPEED)

consume:
	uv run python -m xtactician.stream --match-id $(MATCH_ID)

list-matches:
	uv run python scripts/list_matches.py $(ARGS)

lint:
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts

format:
	uv run ruff format src tests scripts
	uv run ruff check --fix src tests scripts

typecheck:
	uv run pyright

test:
	uv run pytest

test-integration:
	uv run pytest -m integration

check: lint typecheck test
