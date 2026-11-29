"""Section-addressed chunker.

A rendered document (see ``docs/data-format.md``) is split into exactly one ``Chunk`` per
H2 section. Every chunk records the 1-based line range of its body, so an answer can cite
``doc > section > lines`` and a reader can open the file and find the exact text.

Decisions, in order of how often they will be questioned:

* Front matter becomes the ``Document``; it is never a chunk. ``classification`` maps to
  ``Document.doc_class`` because authorization is by class.
* A chunk's text starts on the first line after its heading and ends on the last non-blank
  line before the next heading. Heading and surrounding blank lines are excluded, so every
  cited line is text, and the heading is not repeated into every embedding.
* Text is the verbatim file lines joined by ``\\n``. ``line_end - line_start + 1`` always equals
  the number of lines in ``text``.
* Malformed documents are rejected with ``ChunkError``, never repaired. The validator already
  enforces the schema, and a silently reordered section would produce wrong citations.
* No sub-splitting. The largest section in the dataset is under 2,000 characters, well inside
  the embedding model's 512-token window.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from vantage_point.contracts import Chunk, Document, Section

INCIDENT_SECTIONS: tuple[Section, ...] = (
    Section.SUMMARY,
    Section.TIMELINE,
    Section.ROOT_CAUSE,
    Section.IMPACT,
    Section.REMEDIATION,
    Section.ACTION_ITEMS,
)
ADJACENT_SECTIONS: tuple[Section, ...] = (Section.BODY,)

_FENCE = "---"
_H2 = re.compile(r"^## (.+?)\s*$")


class ChunkError(ValueError):
    """The document does not follow the fixed section schema."""


def expected_sections(doc_id: str) -> tuple[Section, ...]:
    """Incident docs (INC-*) carry the six incident sections; everything else a single Body."""
    return INCIDENT_SECTIONS if doc_id.startswith("INC-") else ADJACENT_SECTIONS


def section_slug(section: Section) -> str:
    return section.value.lower().replace(" ", "-")


def _parse_front_matter(lines: list[str], path: Path) -> tuple[dict[str, str], int]:
    """Return (fields, index of the first line after the closing fence)."""
    if not lines or lines[0].strip() != _FENCE:
        raise ChunkError(f"{path.name}: missing front matter (line 1 must be '---')")
    fields: dict[str, str] = {}
    for i in range(1, len(lines)):
        if lines[i].strip() == _FENCE:
            return fields, i + 1
        key, sep, value = lines[i].partition(":")
        if not sep:
            raise ChunkError(f"{path.name}: bad front matter line {i + 1}: {lines[i]!r}")
        fields[key.strip()] = value.strip()
    raise ChunkError(f"{path.name}: front matter never closed")


def _document(fields: dict[str, str], path: Path) -> Document:
    try:
        return Document(
            doc_id=fields["doc_id"],
            title=fields["title"],
            date=date.fromisoformat(fields["date"]),
            doc_class=fields["classification"],
            team=fields.get("team") or None,
            severity=fields.get("severity") or None,  # type: ignore[arg-type]
            path=str(path),
        )
    except KeyError as e:
        raise ChunkError(f"{path.name}: front matter missing {e.args[0]!r}") from None
    except ValueError as e:  # bad date or pydantic validation
        raise ChunkError(f"{path.name}: invalid front matter: {e}") from None


def _body_range(lines: list[str], start: int, end: int) -> tuple[int, int] | None:
    """Trim blank lines off both ends of lines[start:end]. Return 0-based (first, last) or None."""
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return (start, end - 1) if start < end else None


def parse_document(path: str | Path) -> tuple[Document, list[Chunk]]:
    """Parse one rendered Markdown file into its Document and one Chunk per section."""
    path = Path(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    fields, body_start = _parse_front_matter(lines, path)
    doc = _document(fields, path)

    headings: list[tuple[int, str]] = [
        (i, m.group(1)) for i in range(body_start, len(lines)) if (m := _H2.match(lines[i]))
    ]
    found = [name for _, name in headings]
    wanted = [s.value for s in expected_sections(doc.doc_id)]
    if found != wanted:
        raise ChunkError(f"{path.name}: sections {found} != required {wanted}")

    chunks: list[Chunk] = []
    for n, (heading_idx, name) in enumerate(headings):
        next_heading = headings[n + 1][0] if n + 1 < len(headings) else len(lines)
        span = _body_range(lines, heading_idx + 1, next_heading)
        if span is None:
            raise ChunkError(f"{path.name}: section '{name}' is empty")
        first, last = span
        section = Section(name)
        chunks.append(
            Chunk(
                chunk_id=f"{doc.doc_id}:{section_slug(section)}",
                doc_id=doc.doc_id,
                doc_class=doc.doc_class,
                section=section,
                line_start=first + 1,
                line_end=last + 1,
                text="\n".join(lines[first : last + 1]),
            )
        )
    return doc, chunks


def chunk_document(path: str | Path) -> list[Chunk]:
    """The shape the /ingest route calls: just the chunks."""
    return parse_document(path)[1]
