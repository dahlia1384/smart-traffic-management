.PHONY: install test lint demo cities figures serve docker

install:  ## create .venv and install with dev + figure tools
	python -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -e ".[dev,figures]"

test:
	.venv/bin/pytest -q

lint:
	.venv/bin/ruff check src tests scripts

demo:  ## synthetic demo city (no network access needed)
	.venv/bin/smart-traffic demo

cities:  ## build every city shown in the README from OpenStreetMap (~45 min)
	.venv/bin/python scripts/build_cities.py

figures:  ## regenerate docs/figures from data/cities
	.venv/bin/python scripts/make_figures.py

serve:
	.venv/bin/smart-traffic serve --reload

docker:
	docker compose up --build
