"""Application metrics through the OpenTelemetry API.

Without an SDK provider (the default), every instrument is a no-op, so recording costs
nothing and needs no configuration. ``telemetry.start_telemetry`` installs the provider.
Labels are low-cardinality facts about a run, never its content.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

from opentelemetry import metrics

from vantage_point.observability.logs import LOGGER_NAME, configure_logging, event

if TYPE_CHECKING:  # pragma: no cover
    from vantage_point.agent.loop import AgentResult
    from vantage_point.contracts import User


@lru_cache(maxsize=1)
def _instruments() -> dict:
    meter = metrics.get_meter("vantage_point")
    return {
        "asks": meter.create_counter("vp_ask_requests", unit="1", description="Answered asks"),
        "duration": meter.create_histogram(
            "vp_ask_duration", unit="s", description="Wall time of one ask"
        ),
        "llm_calls": meter.create_counter("vp_llm_calls", unit="1", description="Model calls"),
        "tokens": meter.create_counter("vp_llm_tokens", unit="1", description="Model tokens"),
        "tool_calls": meter.create_counter("vp_tool_calls", unit="1", description="Tool calls"),
        "blocked": meter.create_counter(
            "vp_blocked", unit="1", description="Questions stopped by the input screen"
        ),
        "citations": meter.create_histogram(
            "vp_citations", unit="1", description="Citations per answered question"
        ),
    }


def record_run(user: User, result: AgentResult, provider: str) -> None:
    """Record one agent run: counters, histograms and one logfmt event. No content."""
    answer = result.answer
    labels = {
        "persona": answer.persona.value,
        "status": answer.status,
        "guardrails": "on" if answer.guardrails_enabled else "off",
    }
    inst = _instruments()
    inst["asks"].add(1, labels)
    inst["duration"].record(result.latency_ms / 1000, labels)
    if result.llm_calls:
        inst["llm_calls"].add(result.llm_calls, {"provider": provider})
        inst["tokens"].add(result.prompt_tokens, {"provider": provider, "direction": "input"})
        inst["tokens"].add(result.completion_tokens, {"provider": provider, "direction": "output"})
    for step in result.steps:
        inst["tool_calls"].add(1, {"tool": step.tool, "ok": "true" if step.ok else "false"})
    if result.blocked_by:
        inst["blocked"].add(1, {"reason": result.blocked_by})
    if answer.status == "answered":
        inst["citations"].record(len(answer.citations), {"persona": answer.persona.value})
    event(
        configure_logging(),
        "info",
        "ask",
        persona=answer.persona.value,
        status=answer.status,
        guardrails=labels["guardrails"],
        provider=provider,
        llm_calls=result.llm_calls,
        tool_calls=len(result.steps),
        tool_errors=sum(not s.ok for s in result.steps),
        citations=len(answer.citations),
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        latency_ms=round(result.latency_ms),
        blocked_by=result.blocked_by,
        docs_cited=",".join(sorted({c.doc_id for c in answer.citations})) or None,
    )


__all__ = ["LOGGER_NAME", "record_run"]
