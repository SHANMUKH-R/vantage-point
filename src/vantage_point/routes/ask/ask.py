"""Resolve the user before delegating to the answer agent."""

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
        except NotImplementedError as exc:
            raise HTTPException(
                status_code=501, detail="The answer agent is not implemented yet"
            ) from exc
