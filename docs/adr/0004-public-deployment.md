# ADR 0004 — One Render service, hosted Postgres, spend guards at the edge

Status: accepted · Date: 2026-12-03

## Context

The demo should be reachable by the team and graders at a URL, with the same authorization
story as locally. A public URL spends the model key, and the embedding model (CPU torch +
bge-small) has a memory footprint that free tiers may not hold.

## Decision

- **One Render web service** built from `Dockerfile`, serving the API and the chat page.
  Vercel cannot run torch; splitting the UI onto a static host buys nothing but CORS.
- **Hosted Postgres with pgvector** (Supabase). The database is the authorization boundary,
  so it must be the same database the gate runs against; nothing is cached in the app.
- **Schema on every start** (`python -m vantage_point.db.migrate --ingest-if-empty`): the
  `db/init/*.sql` files are idempotent, and a failed statement stops the deploy. The corpus
  is ingested once when the `chunks` table is empty.
- **Spend guards** in `middleware.py`: per-visitor per-minute and per-day limits and a global
  daily cap on `POST /ask`, keyed by a hash of the proxy-reported address
  (`CLIENT_IP_HEADER`). In-process counters, reset on restart, documented as such.
- **`POST /ingest` needs `INGEST_TOKEN`** when one is set; **API docs off** in production;
  **security headers** and a **16 KiB body cap** on every response; **CORS** only for origins
  listed in `CORS_ALLOWED_ORIGINS`.
- **Embedding model baked into the image** (`HF_HUB_OFFLINE=1` at runtime) so a cold start
  never depends on a model download.
- **Identity is the UI's choice.** The server trusts `user_id`. A real deployment would put an
  identity provider in front and derive groups from it; the SQL gate would not change.

## Consequences

- Memory: measured at about 105 MiB after first-start ingest and one `/ask` under a hard
  512 MB limit (`docker run --memory=512m`), so the free tier holds it.
- The limiter is per instance. More than one instance needs a shared store (Postgres).
- Observability (ADR-less: `OTEL_ENABLED` gates it; nothing is exported by default).
