# One image: API + chat UI. CPU-only torch via the index pinned in pyproject.toml; the
# embedding model is baked in at build time so a cold start never waits on a download.
# The uv cache lives in a BuildKit cache mount, never in a layer.
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    HF_HOME=/app/.cache/huggingface \
    HF_HUB_OFFLINE=1 \
    TOKENIZERS_PARALLELISM=false \
    PATH="/app/.venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY web ./web
COPY db ./db
COPY data/facts ./data/facts
COPY data/docs ./data/docs
COPY scripts ./scripts
COPY demo/__init__.py demo/cases.py demo/adversarial.yaml ./demo/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# Download the embedding model into the image (offline mode is lifted for this step only).
RUN HF_HUB_OFFLINE=0 python -c "from vantage_point.ingest.embed import _model; _model()" \
    && find /app/.cache -name "*.lock" -delete

COPY deploy/start.sh ./start.sh
RUN chmod +x start.sh \
    && useradd --uid 10001 --no-create-home app \
    && chown -R app:app /app
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD python -c "import urllib.request,os,sys; sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health').status == 200 else 1)"
CMD ["./start.sh"]
