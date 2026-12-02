# Vantage Point

## Run the API

Requires Python 3.12+ and uv. From the repository root:

```sh
cp .env.example .env
uv sync
uv run uvicorn vantage_point.main:app --reload
```

Visit http://127.0.0.1:8000/docs for interactive API documentation or
http://127.0.0.1:8000/health for process health. Health does not check Postgres.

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
    └── test_app/
        ├── __init__.py          # Exports the feature router
        └── health.py            # GET /health using injected configuration
ui/app.py                       # Streamlit demo against the API
.claude/skills/vantage-point/   # SKILL.md: how the agent works and how to extend it
docs/adr/                       # Architecture decisions
```

`AppConfig` extends Pydantic's `BaseSettings` (a `BaseModel` subclass). The lifespan
handler loads and validates settings once per application startup, before requests
are served, and stores them on `app.state.app_config`. Importing the app does not
read configuration. Missing `DATABASE_URL` or invalid values prevent startup.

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
verification are a second layer and are known to be imperfect. Out of scope: PII scanning,
rate limiting, an identity provider (users are rows in `org.yaml`), and `/ingest` is
unauthenticated because the corpus is server-configured, not client-supplied.

## Evaluation

```sh
make up
uv run uvicorn vantage_point.main:app &      # once, then POST /ingest
make eval                                    # Groq; A vs C; guardrails on and off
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

## Demo UI

```sh
make ui        # Streamlit at http://localhost:8501, API_URL defaults to http://127.0.0.1:8000
```

Pick a user, ask a question, see status, answer and citations. "Ask as all three" shows the
engineer, manager and executive answers side by side, including what each one is denied.

`Repository` takes a psycopg connection; use it within `pool.connection()` to own the
transaction. Its `search_chunks(groups, embedding, k)` joins policies and filters
group overlap in SQL before ordering and limiting results. Missing policies and empty
permissions deny access. `GUARDRAILS` does not disable SQL authorization.

## Checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest tests/test_app.py tests/test_settings.py tests/test_smoke.py \
  tests/test_agent.py tests/test_eval.py tests/test_llm.py tests/test_routes.py -q
```

The full suite (`uv run pytest -q`) also requires Postgres with pgvector; start it
with `make up`.
