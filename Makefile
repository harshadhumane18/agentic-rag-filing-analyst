SHELL := /bin/bash
.DEFAULT_GOAL := help
BACKEND := backend
ENV_FILE := .env
# Batch LLM jobs wait out free-tier per-minute limits (Groq: 8K tokens/min) instead of failing over.
BATCH_RETRY_WAIT_S := 65

help: ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-22s %s\n", $$1, $$2}'

web-dev: ## Run the frontend in dev mode against the local API (http://localhost:3000)
	cd frontend && API_URL=http://localhost:8000 npm run dev

web-test: ## Frontend lint, typecheck and unit tests
	cd frontend && npm run lint && npm run typecheck && npm test

e2e: ## Browser smoke test against the running stack (needs make up; uses the seeded demo password)
	set -a; source $(ENV_FILE); set +a; cd frontend && E2E_PASSWORD=$$SEED_DEMO_PASSWORD npx playwright test

up-gpu: ## Like `up`, but the ingestion worker embeds on the NVIDIA GPU
	docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build --wait db api worker calc web

ollama-gpu: ## Start the local LLM on the GPU and pull its model (free, no quota)
	docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile ollama up -d ollama
	docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile ollama exec -T ollama ollama pull qwen2.5:7b-instruct

up-observability: ## Start the Phoenix trace UI (http://localhost:6006) and send api/worker traces to it
	docker compose --profile observability up -d --wait phoenix
	FA_OTEL_EXPORTER_OTLP_ENDPOINT=http://phoenix:6006/v1/traces docker compose up -d --wait api worker

up: ## Build and start db, migrations, api, worker, calculator sandbox and web; seed demo world; ingest a 3-company sample
	docker compose up -d --build --wait db api worker calc web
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

eval-retrieval: ## Retrieval-only eval (no LLM)
	docker compose run --rm worker python -m filing_analyst.scripts.evals run --tier retrieval

eval-record-smoke: ## Record smoke-gate LLM fixtures + baseline (real providers, keys from .env)
	set -a; source $(ENV_FILE); set +a; cd $(BACKEND) && FA_LLM_MAX_RETRY_WAIT_S=$(BATCH_RETRY_WAIT_S) SMOKE_PINS="$(SMOKE_PINS)" SMOKE_TEAM_PINS="$(SMOKE_TEAM_PINS)" uv run pytest -s --record tests/integration/test_smoke_gate.py::test_smoke_gate

eval-smoke: ## Smoke eval (20 questions)
	docker compose run --rm -e FA_LLM_MAX_RETRY_WAIT_S=$(BATCH_RETRY_WAIT_S) worker python -m filing_analyst.scripts.evals run --tier smoke

eval-full: ## Full eval; resume with RUN=<id>
	docker compose run --rm -e FA_LLM_MAX_RETRY_WAIT_S=$(BATCH_RETRY_WAIT_S) worker python -m filing_analyst.scripts.evals run --tier full $(if $(RUN),--run-id $(RUN),)

eval-report: ## Write the report for RUN=<id> to docs/reports/eval/
	mkdir -p docs/reports/eval && docker compose run --rm -T worker python -m filing_analyst.scripts.evals report --run-id $(RUN) > docs/reports/eval/$(shell date +%F)-$(RUN).md

load: ## Load test: 30 concurrent /ask against the run caps (scripted LLM) — numbers for docs/reports/load.md
	cd backend && uv run pytest -s -m perf tests/integration/agent/test_load.py

eval-retrieval-latency: ## Retrieval latency budget (p95 < 1.5 s) — run on an idle machine
	cd backend && uv run pytest -s -m perf tests/integration/retrieval/test_retriever.py

security-report: ## Run the security suites (CALC_CONTAINER=1 also checks the live calc container) and write docs/reports/security.md
	cd backend && SECURITY_RESULTS=/tmp/fa-security-probes.json uv run pytest -q tests/security
	cd backend && uv run python -m filing_analyst.scripts.security report --probes /tmp/fa-security-probes.json > ../docs/reports/security.md

eval-followups: ## Follow-up rewriting eval (M7); MODEL=ollama/qwen2.5:7b-instruct to pin a model
	mkdir -p docs/reports/eval && docker compose run --rm -T worker python -m filing_analyst.scripts.evals followups $(if $(MODEL),--model $(MODEL),) > docs/reports/eval/followups.md

eval-nli: ## NLI threshold calibration → docs/reports/eval/nli-calibration.md; BUILD=1 rebuilds the set with the local model (runs on the host: the set is committed)
	set -a; source $(ENV_FILE); set +a; llm_cfg=$$(mktemp --suffix=.yaml); \
	sed 's|http://ollama:11434|http://localhost:11434|' $(BACKEND)/config/llm.yaml > $$llm_cfg; \
	cd $(BACKEND) && FA_DB_WORKER_URL=$${FA_DB_WORKER_URL/@db:/@localhost:} \
	FA_DB_APP_URL_EVAL=$${FA_DB_APP_URL_EVAL/@db:/@localhost:} FA_LLM_CONFIG_PATH=$$llm_cfg \
	uv run python -m filing_analyst.scripts.evals nli-calibrate $(if $(BUILD),--build --model ollama/qwen2.5:7b-instruct,) > ../docs/reports/eval/nli-calibration.md; \
	status=$$?; rm -f $$llm_cfg; exit $$status

eval-failures: ## Failure analysis of eval RUN=<id> → docs/reports/eval/failure-analysis.md
	docker compose run --rm -T worker python -m filing_analyst.scripts.evals failures --run-id $(RUN) > docs/reports/eval/failure-analysis.md
