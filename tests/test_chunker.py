"""Chunker contract: one Chunk per H2 section, 1-based line ranges, strict section schema.

INC-0001.md is used as the fixture because its line numbers are known (see data/docs).
"""

from datetime import date
from pathlib import Path

import pytest

from vantage_point.contracts import Section
from vantage_point.ingest.chunker import ChunkError, chunk_document, parse_document

DOCS = Path(__file__).resolve().parent.parent / "data" / "docs"
INC = DOCS / "INC-0001.md"


def test_front_matter_becomes_document_not_a_chunk():
    doc, chunks = parse_document(INC)
    assert doc.doc_id == "INC-0001"
    assert doc.title == "Checkout API returned 5xx for 23% of requests"
    assert doc.date == date(2026, 9, 14)
    assert doc.doc_class == "incident_internal"  # front matter key is `classification`
    assert doc.team == "payments"
    assert doc.severity == "SEV2"
    assert doc.path.endswith("INC-0001.md")
    assert all("doc_id:" not in c.text for c in chunks)


def test_incident_has_exactly_six_sections_in_schema_order():
    chunks = chunk_document(INC)
    assert [c.section for c in chunks] == [
        Section.SUMMARY,
        Section.TIMELINE,
        Section.ROOT_CAUSE,
        Section.IMPACT,
        Section.REMEDIATION,
        Section.ACTION_ITEMS,
    ]


def test_line_ranges_exclude_heading_and_blank_lines():
    by_section = {c.section: c for c in chunk_document(INC)}
    expected = {
        Section.SUMMARY: (13, 13),
        Section.TIMELINE: (16, 21),
        Section.ROOT_CAUSE: (24, 24),
        Section.IMPACT: (27, 32),
        Section.REMEDIATION: (35, 37),
        Section.ACTION_ITEMS: (40, 42),
    }
    assert {s: (c.line_start, c.line_end) for s, c in by_section.items()} == expected


def test_text_is_the_verbatim_body_lines():
    lines = INC.read_text(encoding="utf-8").splitlines()
    for c in chunk_document(INC):
        assert c.text == "\n".join(lines[c.line_start - 1 : c.line_end])
        assert not c.text.startswith("## ")
        assert c.text == c.text.strip()
        assert c.text.count("\n") + 1 == c.line_end - c.line_start + 1


def test_chunk_ids_and_doc_class_are_stable():
    chunks = chunk_document(INC)
    assert [c.chunk_id for c in chunks] == [
        "INC-0001:summary",
        "INC-0001:timeline",
        "INC-0001:root-cause",
        "INC-0001:impact",
        "INC-0001:remediation",
        "INC-0001:action-items",
    ]
    assert {c.doc_id for c in chunks} == {"INC-0001"}
    assert {c.doc_class for c in chunks} == {"incident_internal"}


def test_non_incident_doc_is_a_single_body_chunk():
    doc, chunks = parse_document(DOCS / "FIN-0001.md")
    assert doc.severity is None and doc.team is None
    assert doc.doc_class == "finance_restricted"
    assert len(chunks) == 1
    assert chunks[0].section == Section.BODY
    assert (chunks[0].line_start, chunks[0].line_end) == (11, 13)
    assert "$412,000" in chunks[0].text


def test_every_rendered_doc_parses_and_no_section_needs_splitting():
    paths = sorted(DOCS.glob("*.md"))
    assert len(paths) == 14
    for path in paths:
        _, chunks = parse_document(path)
        assert chunks, path.name
        for c in chunks:
            assert len(c.text) < 2000, f"{c.chunk_id} is {len(c.text)} chars"


def _write(tmp_path: Path, body: str, doc_id: str = "INC-9999") -> Path:
    fm = (
        f"---\ndoc_id: {doc_id}\ntitle: T\ndate: 2026-09-01\nseverity: SEV3\n"
        f"team: payments\nclassification: incident_public\n---\n\n# {doc_id} — T\n\n"
    )
    path = tmp_path / f"{doc_id}.md"
    path.write_text(fm + body, encoding="utf-8")
    return path


FULL = (
    "## Summary\ns\n\n## Timeline\n- t\n\n## Root Cause\nr\n\n"
    "## Impact\n- i\n\n## Remediation\n- m\n\n## Action Items\n- a\n"
)


def test_minimal_valid_incident_parses(tmp_path):
    assert len(chunk_document(_write(tmp_path, FULL))) == 6


@pytest.mark.parametrize(
    "body, reason",
    [
        (FULL.replace("## Impact\n- i\n\n", ""), "missing section"),
        (
            FULL.replace(
                "## Root Cause\nr\n\n## Impact\n- i\n\n", "## Impact\n- i\n\n## Root Cause\nr\n\n"
            ),
            "out of order",
        ),
        (FULL + "\n## Lessons\n- l\n", "unknown heading"),
        (FULL + "\n## Summary\nagain\n", "duplicate heading"),
        (FULL.replace("## Summary\ns\n\n", "## Summary\n\n"), "empty section"),
        ("## Body\n- b\n", "incident with Body only"),
    ],
)
def test_malformed_docs_are_rejected_not_repaired(tmp_path, body, reason):
    with pytest.raises(ChunkError):
        chunk_document(_write(tmp_path, body))


def test_missing_front_matter_is_rejected(tmp_path):
    path = tmp_path / "INC-0000.md"
    path.write_text("# no front matter\n\n" + FULL, encoding="utf-8")
    with pytest.raises(ChunkError):
        chunk_document(path)
