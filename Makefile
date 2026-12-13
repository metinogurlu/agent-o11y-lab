# Local and CI entry points. `make verify` is what CI runs.
UV_RUN := uv run --locked

.PHONY: verify lint fmt test check-ignore hooks

verify: lint test check-ignore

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

hooks:
	$(UV_RUN) pre-commit install
