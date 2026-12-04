# ADR 0001 — Authorization happens in SQL, before retrieval

Status: accepted · Date: 2026-11-02 (recorded 2026-12-02)

## Context

The system answers questions over documents with different sensitivity (public incidents,
internal incidents, a restricted finance memo). Users have groups; document classes have
allowed groups. A language model will write the answers. The question was where to enforce
who may see what.

## Options

1. **Filter after retrieval, in Python.** Retrieve top-k over everything, drop unauthorized
   chunks before prompting. Simple, but unauthorized text sits in process memory on every
   request, k is consumed by rows the user cannot see, and one missed branch leaks.
2. **Ask the model to respect access rules.** Put the policy in the prompt. Prompt injection
   defeats it by design; the security cases in `data/gold/security.yaml` exist to show this.
3. **Filter in SQL, before ranking.** `search_chunks`, `list_documents` and `get_sections` all
   `JOIN policies ON doc_class` and `WHERE allowed_groups && user_groups` before `ORDER BY
   embedding <=> query LIMIT k`. A class with no policy row matches nothing.

## Decision

Option 3. Unauthorized text never leaves the database for that request. Deny by default:
missing policy, empty group list or an unknown document all return zero rows and are
indistinguishable to the caller. The agent and the baseline share the same repository
methods, so the evaluation isolates the agent layer rather than access control.

## Consequences

- The vector index is post-filtered by Postgres (HNSW candidates, then the join). On 74
  chunks this is irrelevant; at scale, recall under restrictive filters needs `ef_search`
  tuning or a partitioned index. Documented, not solved.
- Identity must be bound server-side. Tools never accept `user_id` or `groups` as arguments.
- Persona is a presentation concern only (`agent/personas.py`) and can never widen access.
- Changing this needs a new ADR.
