# ADR 0002 — A thin tool-calling loop, no agent framework

Status: accepted · Date: 2026-11-02 (recorded 2026-12-02)

## Context

The course asks for an agentic workflow with custom tools, a pluggable pretrained model and a
guardrails flag that works in both states. The team had five weeks part-time and four people.

## Options

1. **LangGraph / LangChain agents.** Rich, but the abstractions hide the request the model
   sees, make the tool loop hard to test deterministically, and pull in a large dependency
   tree for six tools.
2. **PydanticAI.** Lighter and typed, but still a framework between us and the chat API, with
   its own ideas about tool results and retries.
3. **Our own loop over an `LLMProvider` protocol.** One method, `complete(system, messages,
   tools) -> dict`, in OpenAI chat-completions shape. The loop is ~150 lines
   (`agent/loop.py`); tools are plain methods whose docstrings become the schema
   (`agent/tools.py`).

## Decision

Option 3. Code owns the boundaries (authorization, input screen, verification, citation
resolution); the model owns the middle (which evidence to fetch, which sections to read, how to
write). Providers are swappable by implementing one method: Groq today, anything
OpenAI-compatible or a scripted fake in tests tomorrow.

## Consequences

- Every behaviour is unit-tested with a scripted provider: unknown tools, malformed arguments,
  round caps, revision on failed verification, both guardrail states.
- No streaming, no parallel tool execution, no memory across requests. None is needed for
  the deliverable.
- Adding a tool is one method plus one name in `TOOL_NAMES`; see
  `.claude/skills/vantage-point/SKILL.md`.
