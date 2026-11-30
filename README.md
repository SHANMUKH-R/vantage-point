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
├── agent.py                    # Answer-agent integration stub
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
`LLMProviderDep` exposes the configured provider for future agent integration.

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

Unknown users receive 404. Known users are passed to `agent.answer(query, user, config)`.
That integration point currently raises `NotImplementedError`, surfaced as 501 until
the answer agent is supplied. The route's response model is `Answer`.

`Repository` takes a psycopg connection; use it within `pool.connection()` to own the
transaction. Its `search_chunks(groups, embedding, k)` joins policies and filters
group overlap in SQL before ordering and limiting results. Missing policies and empty
permissions deny access. `GUARDRAILS` does not disable SQL authorization.

## Checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest tests/test_app.py tests/test_settings.py tests/test_smoke.py -q
```

The full suite (`uv run pytest -q`) also requires Postgres with pgvector; start it
with `make up`.
