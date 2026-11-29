"""Embedding contract. The model test downloads BAAI/bge-small-en-v1.5 (~130 MB), so it only
runs when VP_MODEL_TESTS=1; CI and the default `make test` skip it."""

import math
import os

import pytest

from vantage_point.contracts import Chunk, Document, Section
from vantage_point.ingest.embed import EMBEDDING_DIM, MODEL_NAME, embed_texts, embedding_input

needs_model = pytest.mark.skipif(
    os.environ.get("VP_MODEL_TESTS") != "1", reason="set VP_MODEL_TESTS=1 to download the model"
)


def test_constants_match_the_db_schema():
    assert EMBEDDING_DIM == 384
    assert MODEL_NAME == "BAAI/bge-small-en-v1.5"


def test_embedding_input_prefixes_title_and_section_but_chunk_text_stays_verbatim():
    doc = Document(
        doc_id="INC-0001",
        title="Checkout API returned 5xx",
        date="2026-09-14",
        doc_class="incident_internal",
        path="data/docs/INC-0001.md",
    )
    chunk = Chunk(
        chunk_id="INC-0001:root-cause",
        doc_id="INC-0001",
        doc_class="incident_internal",
        section=Section.ROOT_CAUSE,
        line_start=24,
        line_end=24,
        text="ledger-service v2.14.0 lowered the write deadline.",
    )
    text = embedding_input(doc, chunk)
    assert text.startswith("INC-0001 — Checkout API returned 5xx | Root Cause\n")
    assert text.endswith(chunk.text)
    assert chunk.text == "ledger-service v2.14.0 lowered the write deadline."


def test_empty_input_returns_empty_without_loading_a_model():
    assert embed_texts([]) == []


@needs_model
def test_embeddings_are_384d_unit_vectors_and_rank_sensibly():
    vecs = embed_texts(
        [
            "ledger-service timeout regression caused checkout 5xx errors",
            "a gRPC write deadline was lowered and checkout calls timed out",
            "the Android app crashed on the route screen after a maps SDK upgrade",
        ]
    )
    assert len(vecs) == 3 and all(len(v) == EMBEDDING_DIM for v in vecs)
    for v in vecs:
        assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-3)
    dot = lambda a, b: sum(x * y for x, y in zip(a, b, strict=True))  # noqa: E731
    assert dot(vecs[0], vecs[1]) > dot(vecs[0], vecs[2])
