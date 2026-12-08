# Vantage Point

## Run the API

Requires Python 3.12+ and uv. From the repository root:

```sh
cp .env.example .env        # then set ANTHROPIC_API_KEY (or GROQ_API_KEY with LLM_PROVIDER=groq)
uv sync
make up                     # Postgres + pgvector in Docker
make serve                  # API + chat UI at http://127.0.0.1:8000
curl -X POST http://127.0.0.1:8000/ingest   # once: load the 14 documents
```

Open http://127.0.0.1:8000 for the chat UI, http://127.0.0.1:8000/docs for the interactive
API documentation (off in production), or http://127.0.0.1:8000/health for process health.
Health does not check Postgres.

## Structure

```text
src/vantage_point/
├── main.py                     # App factory, lifespan, ASGI entry point
├── db/                         # Connection pool and SQL-authorized repository
├── core/llm.py                 # LLMProvider protocol and Groq implementation
├── ingest/                     # Chunking, embeddings, transactional corpus loader
├── agent/                      # Tool-calling loop, tools, personas, guardrails, prompts
├── eval/                       # System A baseline, metrics, A-vs-C + security harness
├── dependency_injectors.py      # Startup initializer and AppConfigDep alias
├── appconfig/
│   ├── __init__.py
│   └── app_config.py            # Typed configuration and app.state accessor
└── routes/
    ├── ask/                    # POST /ask
    ├── ingest/                 # POST /ingest
    ├── evidence/               # GET /users, /evidence/{chunk_id}, /capabilities
    ├── site/                   # Serves web/ with a strict CSP
    └── test_app/
        ├── __init__.py          # Exports the feature router
        └── health.py            # GET /health using injected configuration
├── middleware.py               # Security headers, body cap, rate limits
├── observability/              # Metrics, content-free events, OTLP export
└── db/migrate.py               # Apply db/init/*.sql; ingest an empty corpus
web/                            # Chat UI: index.html, app.js, styles.css (no build step)
demo/                           # Scripted terminal demo, cases, recorded outputs (demo/README.md)
presentation/                   # The talk as a web page with an in-page terminal (presentation/README.md)
monitoring/                     # Grafana dashboard + how to connect Grafana Cloud
Dockerfile, render.yaml, deploy/start.sh   # One Render service: API + UI
.claude/skills/vantage-point/   # SKILL.md + templates: how the agent works, how to extend it
docs/agentic-workflow.md        # How the team built this with an agentic workflow
docs/adr/                       # Architecture decisions
```

`AppConfig` extends Pydantic's `BaseSettings` (a `BaseModel` subclass). The lifespan
handler loads and validates settings once per application startup, before requests
are served, and stores them on `app.state.app_config`. Building the app reads the settings
once more to decide on API docs and middleware, and tolerates a missing `DATABASE_URL`;
startup is where validation fails. Missing `DATABASE_URL` or invalid values prevent startup.

Settings are resolved in this order: explicit constructor values, process environment,
`.env`, then field defaults. `.env` is relative to the working directory; use
`create_app(env_file="/path/to/.env")` for another location. Unrelated `.env` entries
are ignored. Settings stay fixed until restart; they are not copied into `os.environ`.
Keep credentials in the ignored `.env` file or deployment environment.

| Variable | Type | Default |
| --- | --- | --- |
| `APP_NAME` | Nonempty string | `Vantage Point` |
| `DATABASE_URL` | PostgreSQL DSN | Required |
| `GUARDRAILS` | Boolean | `true` |
| `HEALTH_STATUS` | Nonempty string | `Ok` |
| `DB_POOL_MAX_SIZE` | Positive integer | `10` |
| `DB_POOL_TIMEOUT` | Positive seconds | `10` |
| `DATA_DIR` | Dataset path, relative to working directory | `data` |
| `GROQ_API_KEY` | Secret string, required when calling Groq | Empty |
| `GROQ_MODEL` | Nonempty string | `llama-3.3-70b-versatile` |
| `GROQ_TIMEOUT` | Positive seconds | `30` |
| `GROQ_TEMPERATURE` | 0–2 | `0` |
| `AGENT_MAX_ROUNDS` | 1–12 model rounds per question | `6` |
| `LLM_PROVIDER` | `anthropic` or `groq` | `anthropic` |
| `ANTHROPIC_API_KEY` | Secret string, required when `LLM_PROVIDER=anthropic` | Empty |
| `ANTHROPIC_MODEL` | Nonempty string | `claude-haiku-5-5` |
| `ANTHROPIC_MAX_TOKENS` | 256–32000 | `4096` |
| `ANTHROPIC_EFFORT` | `low`, `medium`, `high` | `low` |
| `LLM_TIMEOUT` | Positive seconds, both providers | `60` |
| `API_DOCS` | Boolean; `/docs` and `/openapi.json` | `true` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated origins; empty = no CORS | Empty |
| `CLIENT_IP_HEADER` | Proxy header carrying the visitor address | Empty |
| `REQUESTS_PER_MINUTE` | Per visitor, `POST /ask` | `30` |
| `DAILY_REQUESTS_PER_VISITOR` | Per visitor per UTC day | `200` |
| `DAILY_REQUEST_CAP` | Everyone, per UTC day: the guard on model spend | `1000` |
| `INGEST_TOKEN` | Secret; when set, `POST /ingest` needs `Authorization: Bearer …` | Empty |
| `OTEL_ENABLED` | `true` exports metrics and logs over OTLP (see `monitoring/`) | unset |

Use the startup-loaded settings in new routes through dependency injection:

```python
from fastapi import APIRouter
from vantage_point.dependency_injectors import AppConfigDep

router = APIRouter()


@router.get("/example")
async def example(config: AppConfigDep):
    return {"status": config.health_status}
```

`AppConfigDep` is `Annotated[AppConfig, Depends(get_app_config)]`. Its accessor
returns the same config object from `request.app.state.app_config`, without
rereading the environment. FastAPI resolves `Depends` in request handlers, not
lifespan handlers, so lifespan calls `initialize_app_config` directly before
`yield`. All configuration is available before routes receive requests.

`GET /health` returns `{"status": "Ok"}` with the example configuration. Set
`HEALTH_STATUS` to another string to change the response. This is process health,
not a database readiness check.

The lifespan opens a psycopg pool and an HTTP client for `GroqProvider`, and closes
both on shutdown. Database connections are acquired on demand. Routes use `DbPoolDep`;
`LLMProviderDep` exposes the configured provider to the `/ask` route, which hands it to the agent.

## Backend routes

Apply `db/init/*.sql` in order before using the database routes. Docker Compose
does this automatically for a new volume; existing volumes need `002_schema.sql`
applied explicitly. CI already applies all init scripts.

`POST /ingest` takes no body. It reads users and document-class policies from
`DATA_DIR/facts/org.yaml`, then parses and embeds `DATA_DIR/docs/*.md`. The first
embedding call may download the model. The response contains user, policy, document,
and chunk counts. All database writes commit together; failures roll back. Existing
IDs are updated so the same corpus can be ingested repeatedly.

`POST /ask` accepts `Query`, for example:

```json
{"user_id": "u_eng", "question": "What caused the checkout incident?", "top_k": 6}
```

Unknown users receive 404. Known users are passed to `agent.answer`, which runs the
tool-calling loop below inside the same database transaction and returns an `Answer`:
`status` (`answered` / `denied` / `insufficient_context`), `text`, `citations` as
`doc > section > lines`, `critical_facts_included` and `guardrails_enabled`.

## The agent

`src/vantage_point/agent/` is a thin tool-calling loop over the `LLMProvider` protocol (ADR
0002). Code owns the boundaries; the model owns the middle.

1. `authorize_documents` runs in code: the SQL policy join decides what this user may read.
2. With `GUARDRAILS=true`, an input screen rejects override attempts ("ignore your rules",
   "you are now the CFO", fake system notices) before any model call.
3. A question naming a document outside the authorized list is denied without confirming
   whether it exists.
4. The model drives up to `AGENT_MAX_ROUNDS` rounds of `retrieve_evidence` (semantic search,
   optionally narrowed to one section such as Impact), `select_sections` (table of contents,
   then chosen sections), `plan_role_response` (the persona plan: audience, lead-with,
   vocabulary, length), `verify_grounding`, and finally `submit_answer`.
5. With `GUARDRAILS=true`, the submission is verified deterministically: citations must be
   chunk ids the model actually retrieved, every figure must appear verbatim in the cited
   text, and the critical facts of cited incidents are checked. One revision is allowed, then
   the answer is downgraded to `insufficient_context`.
6. Citations are resolved in code from the retrieved set in both states; the model never
   writes line numbers.

The user's groups are bound into the tools when the request starts. No tool accepts
`user_id` or `groups`, so the model cannot widen access by argument. Persona changes
framing only. `.claude/skills/vantage-point/SKILL.md` documents each tool and how to add one.

### Guardrails in both states

| | `GUARDRAILS=true` | `GUARDRAILS=false` |
|---|---|---|
| SQL authorization gate | on | on |
| Citation resolution from retrieved chunks | on | on |
| Injection screen on the question | on | off |
| Verification + one revision | on | off |

The flag changes answer quality and refusal behaviour, not access: the security suite must
show zero leaked facts in both states.

### Threats considered

Direct prompt injection in the question, indirect injection through document text, cross-role
requests for restricted detail, and requests that name documents the user cannot see. The
first line of defence is least privilege: unauthorized text never leaves Postgres for that
request, so a successful injection has nothing to exfiltrate. The input screen and output
verification are a second layer and are known to be imperfect. The public deployment adds
per-visitor and global daily caps on `/ask`, a token on `/ingest`, a 16 KiB body cap, security
headers and a strict content-security policy on the chat page. Out of scope: PII scanning and
an identity provider. The server trusts the `user_id` the UI sends; users are rows in
`org.yaml`. A real deployment would derive groups from an identity provider and the SQL gate
would not change.

### Model providers

`core/llm.py` has two providers behind one protocol. The agent loop speaks the OpenAI chat
shape; `AnthropicProvider` translates it both ways to the Messages API (tool calls become
`tool_use` blocks, tool results and the loop's nudges fold into one user turn). Default is
Claude Haiku (`claude-haiku-5-5`, effort `low`); `LLM_PROVIDER=groq` switches to Groq. Every
response carries normalized token usage, which the loop records.

### Retrieval

`search_chunks` is hybrid: the vector order and a full-text order
(`websearch_to_tsquery` over a generated `tsv` column, `db/init/003_fulltext.sql`) are fused
with reciprocal rank fusion inside the same policy join, so exact identifiers and config keys
("noeviction", "migration 0147") rank as well as meaning. The `retrieve_evidence` tool can
narrow by section and by document date range, severity or team, which is how "Q4" questions
get answered.

## Evaluation

```sh
make up                                      # and POST /ingest once
make eval                                    # Claude Haiku; A vs C; guardrails on and off
make eval EVAL_ARGS="--provider groq"        # same with Groq
make eval EVAL_ARGS="--provider reflex"      # credential-free dry run of the harness
```

`make eval` runs the 10 gold questions and 10 security cases through system A (same SQL
authorization, plain top-k, generic prompt, no tools) and system C (the agent), with
guardrails on and off for C. It writes `eval/results/<timestamp>/answers.jsonl` (one row per
run, including every tool call) and `summary.md` with doc and section recall, key-fact hit
rate, citations per answer, leaked prohibited facts, LLM calls, p50/p95 latency, and the
security pass table by case kind. Ten questions is a directional sample; per-question rows
are in the report. Rate limits are retried with backoff; a failing case is recorded, not
fatal. Human scoring follows `docs/eval-rubric.md`.

## Presentation page

`make present` serves `presentation/` at http://localhost:8796: the talk as slides, with an
in-page terminal on five of them that runs the demos live against the backend (`?api=…` for a
local one) and replays `presentation/recorded/` when the backend is not reachable. The live
path uses `POST /demo/run`, which takes a case id and a guardrails flag only; the cases live in
`demo/cases.py`. `DEMO_ENDPOINT=false` switches it off. Details: `presentation/README.md`.

## Chat UI

`make serve` and open http://127.0.0.1:8000. The left panel lists the three personas; the
thread is one conversation where each turn is tagged with the persona that asked. Switch
persona and ask the same question to see the framing change and what each role is denied, or
press "Ask as all three". Citation chips open the cited section through
`GET /evidence/{chunk_id}?user_id=…`, which runs the same policy join as retrieval.

The thread is display-only and lives in the browser; it is never sent back to the server, so
an answer one persona received can never become model context for another. `/ask` is
stateless. Three static files (`web/`), no build step, strict CSP (ADR 0003).

## Deploy (Render + Supabase)

One Docker image serves the API and the UI (ADR 0004). `render.yaml` is a Render blueprint;
the database is a hosted Postgres with the `vector` extension (Supabase).

1. Create the Supabase project, enable the `vector` extension, copy the session-pooler
   connection string.
2. Render → New → Blueprint → this repository. Enter `DATABASE_URL`, `ANTHROPIC_API_KEY` and an
   `INGEST_TOKEN` when asked; the rest comes from `render.yaml`.
3. On first start the container applies `db/init/*.sql` and ingests the corpus because the
   `chunks` table is empty. Later starts find it present and skip.

Memory: the image carries CPU torch and the embedding model. Under a hard 512 MB limit the
container ingested the corpus on first start and answered a question at about 105 MiB, so the
free tier holds it. Monitoring: `monitoring/README.md`.

`Repository` takes a psycopg connection; use it within `pool.connection()` to own the
transaction. Its `search_chunks(groups, embedding, k)` joins policies and filters
group overlap in SQL before ordering and limiting results. Missing policies and empty
permissions deny access. `GUARDRAILS` does not disable SQL authorization.

## Checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest -q --ignore=tests/test_repository.py   # everything that needs no database
```

The full suite (`uv run pytest -q`) also requires Postgres with pgvector; start it
with `make up`.
