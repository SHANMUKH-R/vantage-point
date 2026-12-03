# Vantage Point — rules for humans and agents
Vantage Point: role-aware, permission-gated RAG over production incident reports.
Same question -> engineer / manager / executive answers; every claim cited to doc > section > lines.

## Stack (change only with an ADR in docs/adr/)
FastAPI · Postgres + pgvector · pluggable LLM behind core/llm.py (Claude Haiku default, Groq) · static chat UI in web/ (ADR 0003) · Render + Supabase (ADR 0004) · OpenTelemetry → Grafana · uv · ruff · pytest

## Non-negotiables
- Authorization happens in SQL, before any text reaches an LLM. Never filter after.
- Deny by default. Missing permission = denied.
- Every chunk carries {doc_id, section, line_start, line_end}. No anonymous text.
- GUARDRAILS env flag must work in both states at all times.
- No secrets in code. .env only.
- Never name the originating company or contact in code, docs, data, or commit messages.

## Workflow
- Jira ticket first. Branch = VP-<n>-<slug>. PR title = "VP-<n>: <what>".
- Reviewer: Shanmukh <-> Akshay.