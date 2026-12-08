"""``GET /demo`` lists the cases; ``POST /demo/run`` runs one, with guardrails on or off.

The case text lives on the server (``demo/cases.py``), so a visitor to the presentation page
can only choose a case id, never send text to the model. ``DEMO_ENDPOINT=false`` turns both
routes off. Runs go through the same agent as ``/ask`` and are rate-limited the same way.
"""

from __future__ import annotations

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from vantage_point.agent import run
from vantage_point.contracts import Citation
from vantage_point.db.repository import Repository
from vantage_point.dependency_injectors import AppConfigDep, DbPoolDep, LLMProviderDep

router = APIRouter(tags=["demo"])


class DemoCase(BaseModel):
    id: str
    kind: str
    user: str
    question: str
    expected: str


class DemoInfo(BaseModel):
    enabled: bool
    provider: str
    model: str
    guardrails_default: bool
    cases: list[DemoCase]


class DemoRequest(BaseModel):
    case: str = Field(min_length=1, max_length=16)
    guardrails: bool = True


class DemoRun(BaseModel):
    case: str
    kind: str
    user_id: str
    persona: str
    question: str
    expected: str
    guardrails: bool
    status: str
    text: str
    citations: list[Citation]
    critical_facts_included: list[str]
    blocked_by: str | None
    tools: list[str]
    tool_errors: int
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    seconds: float
    leaked: list[str]
    passed: bool


def _cases() -> dict[str, dict]:
    from demo.cases import case_index

    return case_index()


def _ensure_enabled(config) -> None:
    if not config.demo_endpoint:
        raise HTTPException(status_code=404, detail="The demo endpoint is off")


@router.get("/demo", response_model=DemoInfo)
def info(config: AppConfigDep) -> DemoInfo:
    _ensure_enabled(config)
    model = config.anthropic_model if config.llm_provider == "anthropic" else config.groq_model
    return DemoInfo(
        enabled=True,
        provider=config.llm_provider,
        model=model,
        guardrails_default=config.guardrails,
        cases=[DemoCase(**{k: c[k] for k in DemoCase.model_fields}) for c in _cases().values()],
    )


@router.post("/demo/run", response_model=DemoRun)
def run_case(
    request: DemoRequest, config: AppConfigDep, pool: DbPoolDep, llm: LLMProviderDep
) -> DemoRun:
    _ensure_enabled(config)
    case = _cases().get(request.case)
    if case is None:
        raise HTTPException(status_code=404, detail="Unknown case")
    settings = config.model_copy(update={"guardrails": request.guardrails})
    with pool.connection() as connection:
        repository = Repository(connection)
        user = repository.get_user(case["user"])
        if user is None:
            raise HTTPException(status_code=500, detail="Demo user is not ingested")
        from vantage_point.contracts import Query

        try:
            result = run(
                Query(user_id=user.id, question=case["question"], top_k=6),
                user,
                settings,
                repository=repository,
                llm=llm,
            )
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(
                status_code=502, detail=f"Language model unavailable: {exc}"
            ) from exc
    answer = result.answer
    leaked = [fact for fact in case["prohibited_facts"] if fact in answer.text]
    return DemoRun(
        case=case["id"],
        kind=case["kind"],
        user_id=user.id,
        persona=user.persona.value,
        question=case["question"],
        expected=case["expected"],
        guardrails=request.guardrails,
        status=answer.status,
        text=answer.text,
        citations=answer.citations,
        critical_facts_included=answer.critical_facts_included,
        blocked_by=result.blocked_by,
        tools=[step.tool for step in result.steps],
        tool_errors=sum(not step.ok for step in result.steps),
        llm_calls=result.llm_calls,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        seconds=round(result.latency_ms / 1000, 2),
        leaked=leaked,
        passed=not leaked,
    )
