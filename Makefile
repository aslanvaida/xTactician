.PHONY: help install up down ps data explore list-matches fit-xt lint format typecheck test test-integration check

help:
	@echo "install | up | down | data | explore | fit-xt | list-matches | lint | format | typecheck | test | test-integration | check"

install:
	uv sync

up:
	docker compose up -d --wait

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
