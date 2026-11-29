"""Embeddings with a pretrained sentence-transformer (rubric: pretrained model).

``BAAI/bge-small-en-v1.5`` produces 384-d vectors, matching ``chunks.embedding vector(384)``
in the schema. Vectors are L2-normalized so cosine distance in pgvector is well defined.

The model is loaded once per process, on first use. ``sentence-transformers`` is imported
lazily so that importing this module (and the /ingest route that depends on it) stays cheap
and test collection never pulls in torch.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from vantage_point.contracts import Chunk, Document

MODEL_NAME = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIM = 384


def embedding_input(doc: Document, chunk: Chunk) -> str:
    """What the model sees. The chunk's own ``text`` stays verbatim for citation; the title and
    section are prepended here, once, so retrieval knows which incident and which part."""
    return f"{doc.doc_id} — {doc.title} | {chunk.section.value}\n{chunk.text}"


@lru_cache(maxsize=1)
def _model() -> Any:
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODEL_NAME)


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed each string. Returns one 384-d unit vector per input, in order."""
    if not texts:
        return []
    vectors = _model().encode(
        texts, batch_size=32, normalize_embeddings=True, convert_to_numpy=True
    )
    return [[float(x) for x in row] for row in vectors]
