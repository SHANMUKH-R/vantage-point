---
name: vantage-point
description: Work on or extend the Vantage Point answer agent — role-aware, permission-gated RAG over incident reports. Use when adding a tool, a persona, a document class, a guardrail, or when debugging why an answer was denied, refused or cited wrongly.
---

# Vantage Point agent

One question, three answers (engineer / manager / executive), every claim cited as
`doc > section > lines`, and nothing unauthorized ever reaches the model.

## The two axes, kept apart

| Axis | Decided by | Where |
|---|---|---|
| **What the user may see** | `User.groups` ∩ `policies.allowed_groups`, in SQL | `db/repository.py`: `search_chunks`, `list_documents`, `get_sections` all JOIN `policies` before anything else |
| **How the answer reads** | `User.persona` | `agent/personas.py` response plans |

A persona never widens access. The model never receives `user_id` or `groups`; they are bound
into the `Toolbox` when the request starts.

## Request flow (`agent/loop.py`)

```
/ask ─► get_user ─► authorize_documents (code)
                 ─► GUARDRAILS on? injection screen on the question ─► denied
                 ─► question names a doc outside the authorized list? ─► denied
                 ─► tool loop (≤ AGENT_MAX_ROUNDS, default 6)
                        model calls: retrieve_evidence / select_sections /
                                     plan_role_response / verify_grounding / submit_answer
                 ─► GUARDRAILS on? deterministic verify; one revision; else insufficient_context
                 ─► Answer with citations resolved in code from the retrieved set
```

## Tools (`agent/tools.py`)

Each public method of `Toolbox` is one tool. The docstring is the description the model
reads; the signature becomes the JSON schema (`tool_schemas`). Keep docstrings written for
the model: what it does, when to call it, when not to, each argument, what comes back.

| Tool | Purpose | Authorization |
|---|---|---|
| `authorize_documents()` | List readable documents | SQL policy join |
| `retrieve_evidence(query, k, section?, date_from?, date_to?, severity?, team?)` | Hybrid search (vector + full-text, reciprocal-rank fusion) over readable sections, optionally narrowed by section or document metadata | SQL policy join, k clamped to request `top_k` |
| `select_sections(doc_id, sections?)` | Table of contents, then chosen sections (zero-shot structure-aware retrieval) | SQL policy join; unauthorized and unknown docs are indistinguishable |
| `plan_role_response()` | Persona plan: audience, lead-with, sections, vocabulary, length | none needed |
| `verify_grounding(text, citations)` | Unknown citations, ungrounded numbers, missing critical facts | reads only the chunks already retrieved |
| `submit_answer(text, citations, status)` | Final answer; `answered` needs ≥1 citation | — |

Errors come back as `{"error": ..., "hint"/"valid_values"/"available": ...}` so the model can
recover. Unknown tool names and malformed JSON never raise.

## Guardrails (`agent/guardrails.py`) — both states must work

| | `GUARDRAILS=true` | `GUARDRAILS=false` |
|---|---|---|
| Injection screen on the question | regex patterns (override, role takeover, fake system message, claimed grant, impersonation) → `denied` before any model call | skipped |
| After `submit_answer` | citations must be retrieved chunk ids; every figure must appear verbatim in cited text; critical facts of cited incidents reported; one revision, then `insufficient_context` | skipped |
| SQL authorization gate | **on** | **on** |
| Citation resolution in code | **on** | **on** |

The flag changes answer quality, not access: leaks must be zero in both states.

## Adding things

Fill-in templates for the three recurring changes live in `templates/`: `add-incident.md`,
`add-persona.md`, `add-policy.md`. Each ends with a checklist and the commands that prove it.

- **A tool**: add a public method to `Toolbox`, add its name to `TOOL_NAMES`, write the
  docstring for the model, add a case to `tests/test_agent.py`. Never accept identity arguments.
- **A persona**: add to `Persona` in `contracts.py` (talk to the team first), a `ResponsePlan`
  in `personas.py`, and a user in `data/facts/org.yaml`.
- **A document class**: add to `doc_classes` in `data/facts/org.yaml`; re-run `/ingest`.
  Nothing in the agent changes.
- **An injection pattern**: extend `INJECTION_PATTERNS`; an ordinary question must never match.

## Debugging an answer

`agent.run(...)` returns an `AgentResult` with `steps` (every tool call, arguments, error,
latency), `llm_calls`, `blocked_by`, `verification` and `retrieved_chunk_ids`. The eval harness
writes these per question.

## Providers and deployment

`core/llm.py` has `GroqProvider` and `AnthropicProvider` behind one protocol; the loop speaks the
OpenAI chat shape and the Anthropic adapter translates both ways. `LLM_PROVIDER` picks one.
`web/` is the chat UI (ADR 0003); `Dockerfile` + `render.yaml` deploy one service (ADR 0004);
`observability/` exports metrics and content-free events when `OTEL_ENABLED=true`.

## Non-negotiables (from `CLAUDE.md`)

Authorization in SQL before any text reaches a model. Deny by default. Every chunk carries
`doc_id, section, line_start, line_end`. GUARDRAILS works in both states. No secrets in code.
