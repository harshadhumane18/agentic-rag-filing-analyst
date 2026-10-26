SHELL := /bin/bash
.DEFAULT_GOAL := help
BACKEND := backend
ENV_FILE := .env

help: ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-22s %s\n", $$1, $$2}'

record-llm-fixtures: ## Call real providers (keys from .env) and record contract fixtures
	set -a; source $(ENV_FILE); set +a; cd $(BACKEND) && uv run pytest -m live tests/contract --record -v
