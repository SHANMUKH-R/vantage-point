# Vantage Point

## Run the API

Requires Python 3.12+ and uv. From the repository root:

```sh
cp .env.example .env
uv sync
uv run uvicorn main:app --reload
```

Visit http://127.0.0.1:8000/docs for interactive API documentation or
http://127.0.0.1:8000/health for process health. Health does not check Postgres.

## Structure

```text
main.py                         # App factory, lifespan, ASGI entry point (not installed)
src/vantage_point/
├── dependency_injectors.py      # Startup initializer and AppConfigDep alias
├── appconfig/
│   ├── __init__.py
│   └── app_config.py            # Typed configuration and app.state accessor
└── routes/
    ├── __init__.py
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

`GUARDRAILS` is available in both states for future application logic; the template
does not implement RAG or authorization. Add database pools and other shared
resources around the lifespan's `yield`, with cleanup in `finally`.

## Checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest tests/test_app.py tests/test_settings.py tests/test_smoke.py -q
```

The full suite (`uv run pytest -q`) also requires Postgres with pgvector; start it
with `make up`.
