"""Resolve the user before delegating to the answer agent."""

import httpx
from fastapi import APIRouter, HTTPException

from vantage_point import agent
from vantage_point.contracts import Answer, Query
from vantage_point.db.repository import Repository
from vantage_point.dependency_injectors import AppConfigDep, DbPoolDep, LLMProviderDep

router = APIRouter(tags=["ask"])


@router.post("/ask", response_model=Answer)
def ask(query: Query, config: AppConfigDep, pool: DbPoolDep, llm: LLMProviderDep) -> Answer:
    with pool.connection() as connection:
        repository = Repository(connection)
        user = repository.get_user(query.user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="Unknown user")
        try:
            return agent.answer(query, user, config, repository=repository, llm=llm)
        except (httpx.HTTPError, ValueError) as exc:
            # Authorization already happened in SQL; only the model call can fail here.
            raise HTTPException(
                status_code=502, detail=f"Language model unavailable: {exc}"
            ) from exc
