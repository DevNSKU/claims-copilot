RUN = uv run --locked --no-build
PORT ?= 8000

.PHONY: dev test lint up docs

dev:
	docker compose up -d --wait db
	$(RUN) alembic upgrade head
	$(RUN) python -m claims_copilot.seed
	$(RUN) fastapi dev src/claims_copilot/main.py --port $(PORT)

test:
	$(RUN) pytest -rs

lint:
	$(RUN) ruff check
	$(RUN) ruff format --check
	$(RUN) mypy src tests scripts

up:
	docker compose up -d --build --wait

docs:
	$(RUN) python scripts/write_docs.py
