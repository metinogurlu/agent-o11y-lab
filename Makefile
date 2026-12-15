# Local and CI entry points. `make verify` is what CI runs.
UV_RUN := uv run --locked

.PHONY: verify lint fmt test check-ignore check-datasets hooks up down status logs selftest dashboards check-dashboards verify-images

verify: lint test check-ignore check-datasets

lint:
	$(UV_RUN) ruff check .
	$(UV_RUN) ruff format --check .

fmt:
	$(UV_RUN) ruff check --fix .
	$(UV_RUN) ruff format .

test:
	$(UV_RUN) pytest

check-ignore:
	scripts/check-ignore.sh

check-datasets:
	scripts/check-datasets.sh

hooks:
	$(UV_RUN) pre-commit install

# --- Telemetry stack (Collector -> ClickHouse -> Grafana) ---
COMPOSE_DIR := deploy/compose
COMPOSE := docker compose -f $(COMPOSE_DIR)/docker-compose.yml --env-file $(COMPOSE_DIR)/.env

$(COMPOSE_DIR)/.env:
	@echo "missing $(COMPOSE_DIR)/.env: cp $(COMPOSE_DIR)/.env.example $(COMPOSE_DIR)/.env and set passwords" >&2; exit 1

up: $(COMPOSE_DIR)/.env
	@mkdir -p data/clickhouse data/grafana
	$(COMPOSE) up -d --wait --wait-timeout 240
	@scripts/stack-status.sh wait

down:
	$(COMPOSE) down

status: $(COMPOSE_DIR)/.env
	@scripts/stack-status.sh

logs:
	$(COMPOSE) logs -f --tail=100

selftest: $(COMPOSE_DIR)/.env
	scripts/telemetry-selftest.sh

# Regenerate dashboard JSON from the SQL snippets; check every panel query against a running stack.
dashboards:
	python3 scripts/build-dashboards.py

check-dashboards:
	python3 scripts/check-dashboards.py --range 6h

# Check the cosign signature of the digest-pinned LiteLLM image (needs network + cosign).
verify-images:
	scripts/verify-images.sh
