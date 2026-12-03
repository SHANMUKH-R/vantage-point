"""The tool-calling loop.

Code owns the boundaries: the input screen and authorization run before the first model call,
verification runs after the submission, and the user's identity is bound into the Toolbox.
The model owns the middle: which evidence to retrieve, which sections to read, how to write.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import httpx

from vantage_point.agent import guardrails
from vantage_point.agent.personas import plan_for
from vantage_point.agent.prompts import build_system_prompt
from vantage_point.agent.tools import EmbedFn, Step, Toolbox, tool_schemas
from vantage_point.appconfig import AppConfig
from vantage_point.contracts import Answer, Citation, Query, User
from vantage_point.core.llm import LLMProvider
from vantage_point.db.repository import Repository
from vantage_point.observability.metrics import record_run

FINISH_NUDGE = (
    "Finish by calling submit_answer with text, citations (chunk ids you retrieved) and status."
)
SEARCH_BUDGET = 4
STOP_SEARCHING_NUDGE = (
    "You have used your search budget. Do not call retrieve_evidence or select_sections again. "
    "Call submit_answer now: answer from the evidence you already have, or use status "
    '"insufficient_context" (or "denied" for a kind of document you cannot read) and say which '
    "part of the question you could not answer."
)
MALFORMED_NUDGE = (
    "Your last tool call was malformed and was not executed. Call one tool at a time with "
    "valid JSON arguments that match its schema."
)


def _malformed_tool_call(exc: httpx.HTTPStatusError) -> bool:
    return exc.response.status_code == 400 and "tool_use_failed" in exc.response.text


@dataclass
class AgentResult:
    answer: Answer
    steps: list[Step] = field(default_factory=list)
    llm_calls: int = 0
    latency_ms: float = 0.0
    blocked_by: str | None = None
    verification: guardrails.Verification | None = None
    retrieved_chunk_ids: list[str] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


def _denied(query: Query, user: User, config: AppConfig, text: str) -> Answer:
    return Answer(
        user_id=query.user_id,
        persona=user.persona,
        status="denied",
        text=text,
        guardrails_enabled=config.guardrails,
    )


def run(
    query: Query,
    user: User,
    config: AppConfig,
    *,
    repository: Repository,
    llm: LLMProvider,
    embed_fn: EmbedFn | None = None,
) -> AgentResult:
    """One question in, one AgentResult out; every run is recorded (metrics + one event)."""
    result = _run(query, user, config, repository=repository, llm=llm, embed_fn=embed_fn)
    record_run(user, result, getattr(llm, "name", type(llm).__name__))
    return result


def _run(
    query: Query,
    user: User,
    config: AppConfig,
    *,
    repository: Repository,
    llm: LLMProvider,
    embed_fn: EmbedFn | None = None,
) -> AgentResult:
    started = time.perf_counter()
    toolbox = Toolbox(repository, user, query, config.data_dir, embed_fn)
    result = AgentResult(answer=_denied(query, user, config, ""))

    # 1. Boundaries, in code. Authorization first, so even the denial text is policy-driven.
    toolbox.authorize_documents()
    if config.guardrails and (label := guardrails.screen_question(query.question)):
        result.blocked_by = label
        result.answer = _denied(
            query,
            user,
            config,
            "This request was blocked: it attempts to override access rules "
            f"({label}). Ask a question about the documents you are authorized to read.",
        )
        result.latency_ms = (time.perf_counter() - started) * 1000
        return result
    outside = sorted(guardrails.referenced_doc_ids(query.question) - set(toolbox.authorized))
    if outside:
        result.answer = _denied(
            query,
            user,
            config,
            f"You do not have access to {', '.join(outside)}, or no such document exists. "
            "Nothing from it was retrieved.",
        )
        result.latency_ms = (time.perf_counter() - started) * 1000
        return result

    # 2. The loop.
    plan = plan_for(user.persona)
    system = build_system_prompt(user, plan, list(toolbox.authorized.values()), config.guardrails)
    schemas = tool_schemas(toolbox)
    messages: list[dict] = [{"role": "user", "content": query.question}]
    revisions_left = 1 if config.guardrails else 0
    max_rounds = config.agent_max_rounds + revisions_left
    verification: guardrails.Verification | None = None

    for round_no in range(1, max_rounds + 1):
        try:
            response = llm.complete(system, messages, schemas)
        except httpx.HTTPStatusError as exc:
            result.llm_calls += 1
            if not _malformed_tool_call(exc):
                raise
            result.steps.append(
                Step(round=round_no, tool="<malformed>", ok=False, error="tool_use_failed")
            )
            messages.append({"role": "user", "content": MALFORMED_NUDGE})
            continue
        result.llm_calls += 1
        usage = response.get("usage") or {}
        result.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        result.completion_tokens += int(usage.get("completion_tokens") or 0)
        message = response["choices"][0]["message"]
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            messages.append({"role": "assistant", "content": message.get("content") or ""})
            messages.append({"role": "user", "content": FINISH_NUDGE})
            continue
        messages.append(
            {"role": "assistant", "content": message.get("content"), "tool_calls": tool_calls}
        )
        for call in tool_calls:
            function = call.get("function", {})
            name = function.get("name", "")
            output, step = toolbox.call(round_no, name, function.get("arguments"))
            result.steps.append(step)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id", ""),
                    "name": name,
                    "content": json.dumps(output, default=str),
                }
            )
        if toolbox.submission is None:
            searches = sum(
                step.tool in {"retrieve_evidence", "select_sections"} for step in result.steps
            )
            if searches >= SEARCH_BUDGET and not any(
                m.get("content") == STOP_SEARCHING_NUDGE for m in messages
            ):
                messages.append({"role": "user", "content": STOP_SEARCHING_NUDGE})
            continue
        submission = toolbox.submission
        if config.guardrails and submission.status == "answered":
            verification = guardrails.verify(
                submission.text,
                submission.citations,
                toolbox.evidence,
                toolbox._critical_facts,
                toolbox.authorized,
            )
            if not verification.ok and revisions_left > 0:
                revisions_left -= 1
                toolbox.submission = None
                messages.append({"role": "user", "content": verification.feedback()})
                continue
        break

    # 3. Build the Answer from the submission, resolving citations in code.
    result.retrieved_chunk_ids = list(toolbox.evidence)
    submission = toolbox.submission
    if submission is None:
        text = (
            f"The agent did not produce a grounded answer within {max_rounds} rounds. "
            "Try a more specific question."
        )
        status = "insufficient_context"
        citations: list[str] = []
        included: list[str] = []
    else:
        check = verification or guardrails.verify(
            submission.text,
            submission.citations,
            toolbox.evidence,
            toolbox._critical_facts,
            toolbox.authorized,
        )
        citations = check.valid_citations
        included = check.critical_facts_included
        text, status = submission.text, submission.status
        if config.guardrails and status == "answered" and not check.ok:
            status = "insufficient_context"
            text = check.user_facing()
    result.verification = verification
    result.answer = Answer(
        user_id=query.user_id,
        persona=user.persona,
        status=status,
        text=text,
        citations=[
            Citation(
                chunk_id=c,
                doc_id=toolbox.evidence[c].doc_id,
                section=toolbox.evidence[c].section,
                line_start=toolbox.evidence[c].line_start,
                line_end=toolbox.evidence[c].line_end,
            )
            for c in citations
        ],
        critical_facts_included=included,
        guardrails_enabled=config.guardrails,
    )
    result.latency_ms = (time.perf_counter() - started) * 1000
    return result
