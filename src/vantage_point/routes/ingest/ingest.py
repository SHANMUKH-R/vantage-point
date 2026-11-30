"""Ingest the server-configured dataset; filesystem paths are not client-controlled."""

from fastapi import APIRouter

from vantage_point.db.repository import Repository
from vantage_point.dependency_injectors import AppConfigDep, DbPoolDep
from vantage_point.ingest.service import IngestResult, ingest_corpus

router = APIRouter(tags=["ingest"])


@router.post("/ingest", response_model=IngestResult)
def ingest(config: AppConfigDep, pool: DbPoolDep) -> IngestResult:
    with pool.connection() as connection:
        result = ingest_corpus(config.data_dir, Repository(connection))
    return result
