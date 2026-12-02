.PHONY: lint fmt test
lint: ; uv run ruff check . && uv run ruff format --check .
fmt:  ; uv run ruff format . && uv run ruff check --fix .
test: ; uv run pytest -q

.PHONY: up down psql
up:   ; docker compose up -d --wait
down: ; docker compose down
psql: ; docker compose exec db psql -U vp

.PHONY: data validate-data
data:          ; uv run python scripts/render_docs.py
validate-data: ; uv run python scripts/validate_data.py

.PHONY: eval
# EVAL_ARGS="--provider reflex" for a credential-free dry run; default is Groq, A vs C, guardrails on and off.
eval: ; uv run python -m vantage_point.eval.run $(EVAL_ARGS)

.PHONY: ui
# Streamlit demo against the API at API_URL (default http://127.0.0.1:8000).
ui: ; uv run streamlit run ui/app.py
