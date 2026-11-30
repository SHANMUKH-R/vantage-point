"""Load the configured corpus in one database transaction owned by the route."""

from pathlib import Path

import yaml
from pydantic import BaseModel

from vantage_point.contracts import Policy, User
from vantage_point.db.repository import Repository
from vantage_point.ingest import chunker, embed


class IngestResult(BaseModel):
    users: int
    policies: int
    documents: int
    chunks: int


def ingest_corpus(data_dir: Path, repository: Repository) -> IngestResult:
    org = yaml.safe_load((data_dir / "facts" / "org.yaml").read_text(encoding="utf-8"))
    users = [User.model_validate(row) for row in org["users"]]
    policies = [
        Policy(doc_class=row["id"], allowed_groups=row["allowed_groups"])
        for row in org["doc_classes"]
    ]
    paths = sorted((data_dir / "docs").glob("*.md"))
    if not paths:
        raise ValueError("No Markdown documents found in the configured data directory")
    for user in users:
        repository.upsert_user(user)
    for policy in policies:
        repository.upsert_policy(policy)
    count = 0
    for path in paths:
        document, _ = chunker.parse_document(path)
        chunks = chunker.chunk_document(path)
        vectors = embed.embed_texts([embed.embedding_input(document, chunk) for chunk in chunks])
        repository.upsert_document(document)
        repository.insert_chunks(chunks, vectors)
        count += len(chunks)
    return IngestResult(
        users=len(users), policies=len(policies), documents=len(paths), chunks=count
    )
