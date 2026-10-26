SHELL := /bin/bash
.DEFAULT_GOAL := help
BACKEND := backend
ENV_FILE := .env

help: ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-22s %s\n", $$1, $$2}'

up-gpu: ## Like `up`, but the ingestion worker embeds on the NVIDIA GPU
	docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build --wait db api worker

up: ## Build and start db, migrations, api and worker; seed demo world; ingest a 3-company sample
	docker compose up -d --build --wait db api worker
	docker compose run --rm migrate python -m filing_analyst.scripts.seed
	docker compose run --rm worker python -m filing_analyst.scripts.ingest sample

down: ## Stop the stack (keeps data volumes)
	docker compose down

logs: ## Follow api and worker logs
	docker compose logs -f api worker

ingest-all: ## Enqueue the full corpus (32 companies, FY2022-FY2024)
	docker compose run --rm worker python -m filing_analyst.scripts.ingest all

ingest-status: ## Job counts and corpus totals
	docker compose run --rm worker python -m filing_analyst.scripts.ingest status

seed: ## Re-run the idempotent demo seed
	docker compose run --rm migrate python -m filing_analyst.scripts.seed

test: ## Run the backend test suite (Docker needed for Postgres testcontainers)
	cd $(BACKEND) && uv run pytest

lint: ## Format check, lint, type-check
	cd $(BACKEND) && uv run ruff format --check . && uv run ruff check . && uv run mypy

ci: lint test ## Everything CI runs locally

record-llm-fixtures: ## Call real providers (keys from .env) and record contract fixtures
	set -a; source $(ENV_FILE); set +a; cd $(BACKEND) && uv run pytest -m live tests/contract --record -v

validate-manifest: ## Check config/corpus.yaml against SEC
	set -a; source $(ENV_FILE); set +a; cd $(BACKEND) && FA_DATA_DIR=../data uv run python -m filing_analyst.scripts.ingest validate-manifest

validate-manifest-write: ## Resolve tickers via SEC and (re)write config/corpus.yaml
	set -a; source $(ENV_FILE); set +a; cd $(BACKEND) && FA_DATA_DIR=../data uv run python -m filing_analyst.scripts.ingest validate-manifest --write

fetch-sec-fixtures: ## Record trimmed SEC test fixtures (needs SEC_USER_AGENT)
	set -a; source $(ENV_FILE); set +a; cd $(BACKEND) && FA_DATA_DIR=../data uv run python -m filing_analyst.scripts.ingest fetch-fixtures
