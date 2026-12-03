"""Ingest the server-configured dataset; filesystem paths are not client-controlled."""

import secrets

from fastapi import APIRouter, Header, HTTPException

from vantage_point.db.repository import Repository
from vantage_point.dependency_injectors import AppConfigDep, DbPoolDep
from vantage_point.ingest.service import IngestResult, ingest_corpus

router = APIRouter(tags=["ingest"])


@router.post("/ingest", response_model=IngestResult)
def ingest(
    config: AppConfigDep, pool: DbPoolDep, authorization: str | None = Header(default=None)
) -> IngestResult:
    expected = config.ingest_token.get_secret_value()
    if expected:
        supplied = (authorization or "").removeprefix("Bearer ").strip()
        if not supplied or not secrets.compare_digest(supplied, expected):
            raise HTTPException(status_code=401, detail="Ingest token required")
    with pool.connection() as connection:
        result = ingest_corpus(config.data_dir, Repository(connection))
    return result
