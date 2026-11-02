.PHONY: lint fmt test
lint: ; uv run ruff check . && uv run ruff format --check .
fmt:  ; uv run ruff format . && uv run ruff check --fix .
test: ; uv run pytest -q

.PHONY: up down psql
up:   ; docker compose up -d --wait
down: ; docker compose down
psql: ; docker compose exec db psql -U vp