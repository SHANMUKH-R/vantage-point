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

.PHONY: serve
# API + chat UI at http://127.0.0.1:8000 (needs `make up`; POST /ingest once).
serve: ; uv run uvicorn vantage_point.main:app --port 8000

.PHONY: demo-tools demo-personas demo-security demo-record
# Presentation demo (needs `make up`, an ingested corpus and ANTHROPIC_API_KEY). See demo/README.md.
demo-tools:    ; uv run python -m demo.demo tools
demo-personas: ; uv run python -m demo.demo personas "What happened with INC-0003 and is the fix finished?"
demo-security: ; uv run python -m demo.demo security --both --extra
demo-record:   ; uv run python -m demo.demo record

.PHONY: present build-recorded
# The presentation page (presentation/README.md). Live against a local backend: open it with ?api=http://localhost:8000
present:        ; python3 -m http.server 8796 --bind 127.0.0.1 --directory presentation
build-recorded: ; uv run python presentation/build_recorded.py
