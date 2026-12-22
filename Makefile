.PHONY: install lint format test up down status

install:
	uv sync --extra dev

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .
	uv run ruff check --fix .

test:
	uv run pytest -m "not network and not docker"

up:
	docker compose up -d --wait

down:
	docker compose down

status:
	docker compose ps
