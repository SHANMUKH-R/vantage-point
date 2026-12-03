"""Read-side routes behind the same SQL gate as retrieval.

``GET /users`` lists the demo accounts the UI can act as. ``GET /evidence/{chunk_id}`` returns
one cited section for a user, or 404 whether the chunk is unknown or merely unauthorized, so
the response never confirms that a restricted document exists.
"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from vantage_point.contracts import Section, User
from vantage_point.db.repository import Repository
from vantage_point.dependency_injectors import AppConfigDep, DbPoolDep

router = APIRouter(tags=["evidence"])


class Evidence(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    date: str
    doc_class: str
    section: Section
    line_start: int
    line_end: int
    text: str


class Capabilities(BaseModel):
    """Public, non-secret facts the UI shows in its footer."""

    app_name: str
    provider: str
    model: str
    guardrails: bool


@router.get("/users", response_model=list[User])
def list_users(pool: DbPoolDep) -> list[User]:
    with pool.connection() as connection:
        return Repository(connection).list_users()


@router.get("/evidence/{chunk_id}", response_model=Evidence)
def get_evidence(
    chunk_id: str, pool: DbPoolDep, user_id: str = Query(min_length=1, max_length=64)
) -> Evidence:
    with pool.connection() as connection:
        repository = Repository(connection)
        user = repository.get_user(user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="Unknown user")
        found = repository.get_chunk(user.groups, chunk_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No such evidence for this user")
    document, chunk = found
    return Evidence(
        chunk_id=chunk.chunk_id,
        doc_id=document.doc_id,
        title=document.title,
        date=document.date.isoformat(),
        doc_class=document.doc_class,
        section=chunk.section,
        line_start=chunk.line_start,
        line_end=chunk.line_end,
        text=chunk.text,
    )


@router.get("/capabilities", response_model=Capabilities)
def capabilities(config: AppConfigDep) -> Capabilities:
    model = config.anthropic_model if config.llm_provider == "anthropic" else config.groq_model
    return Capabilities(
        app_name=config.app_name,
        provider=config.llm_provider,
        model=model,
        guardrails=config.guardrails,
    )
