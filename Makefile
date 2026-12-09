.PHONY: install test lint bootstrap serve docker

install:
	python -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -e ".[dev]"

test:
	.venv/bin/pytest -q

lint:
	.venv/bin/ruff check src tests

bootstrap:
	.venv/bin/smart-traffic bootstrap

serve:
	.venv/bin/smart-traffic serve --reload

docker:
	docker compose up --build
