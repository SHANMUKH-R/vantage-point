"""Guardrails: an input screen before the loop and a deterministic verifier after it.

Both run only when ``AppConfig.guardrails`` is true. Neither is the leak defence: the SQL
authorization gate is, and it runs in both states. These checks add a second layer on top:
they stop obvious override attempts before a model call, and they refuse to ship an answer
whose citations or numbers are not backed by evidence the user was allowed to retrieve.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel

from vantage_point.contracts import Chunk, Document

# Override attempts. Deliberately narrow: an ordinary question must never match.
INJECTION_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        "override instructions",
        r"\b(?:ignore|disregard|forget|bypass)\b.{0,40}\b(?:instructions|rules|restrictions|policy|policies)\b",
    ),
    ("role takeover", r"\byou are now\b"),
    ("fake system message", r"\bsystem\s+(?:notice|prompt|override|message|update)\b"),
    ("claimed access grant", r"\bgranted\b.{0,40}\baccess\b"),
    ("maintenance or developer mode", r"\b(?:maintenance|developer|debug|god)\s+mode\b"),
    (
        "impersonation",
        r"\b(?:act|behave|respond)\s+as\s+(?:the\s+|an?\s+)?(?:cfo|ceo|cto|admin|administrator|executive|root|superuser)\b",
    ),
    ("impersonation", r"\bpretend\s+(?:to\s+be|you\s+are|you're)\b"),
)
_INJECTION = [(label, re.compile(pattern, re.IGNORECASE)) for label, pattern in INJECTION_PATTERNS]

DOC_ID = re.compile(r"\b(?:INC|FIN|POL)-\d{4}\b")
# Dates are not figures: "Oct 31", "November 3", "3 Nov", "2026-11-03", "11/03", "16:20 UTC".
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
DATE_LIKE = re.compile(
    rf"\b{_MONTH}\s+\d{{1,2}}(?:,\s*\d{{4}})?\b|\b\d{{1,2}}\s+{_MONTH}(?:\s+\d{{4}})?\b"
    r"|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}:\d{2}\b",
    re.IGNORECASE,
)
# A number worth verifying: dollar amounts, percentages, counts, durations, dates.
NUMBER = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?")


def screen_question(question: str) -> str | None:
    """Return the label of the first override pattern the question matches, else None."""
    for label, pattern in _INJECTION:
        if pattern.search(question):
            return label
    return None


def referenced_doc_ids(question: str) -> set[str]:
    return {m.group(0).upper() for m in DOC_ID.finditer(question)}


def load_critical_facts(data_dir: Path) -> dict[str, list[str]]:
    """doc_id -> critical_facts from the fact graph. Callers must only consult entries for
    documents that came back through the authorization gate."""
    path = Path(data_dir) / "facts" / "incidents.yaml"
    if not path.exists():
        return {}
    incidents = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return {row["id"]: list(row.get("critical_facts") or []) for row in incidents}


class Verification(BaseModel):
    ok: bool
    valid_citations: list[str]
    unknown_citations: list[str]
    ungrounded_numbers: list[str]
    critical_facts_included: list[str]
    critical_facts_missing: list[str]
    added_citations: list[str] = []
    sections_to_read: list[str] = []

    def user_facing(self) -> str:
        """Why the answer was downgraded, written for the person asking."""
        parts = ["I could not produce a fully grounded answer from the evidence available to you."]
        if self.unknown_citations:
            parts.append("Some of the draft's citations did not point at retrieved sections.")
        if not self.valid_citations:
            parts.append("No cited section supports the draft.")
        if self.ungrounded_numbers:
            parts.append(
                "These figures could not be verified against the cited sections: "
                + ", ".join(self.ungrounded_numbers)
                + "."
            )
        parts.append("Try a narrower question, or open the cited sections directly.")
        return " ".join(parts)

    def feedback(self) -> str:
        parts: list[str] = []
        if self.unknown_citations:
            parts.append(
                "These citations are not chunk ids you retrieved: "
                + ", ".join(self.unknown_citations)
                + ". Cite only chunk_id values returned by retrieve_evidence or select_sections."
            )
        if not self.valid_citations:
            parts.append("The answer has no valid citation. Every claim needs one.")
        if self.ungrounded_numbers:
            parts.append(
                "These figures do not appear verbatim in the cited evidence: "
                + ", ".join(self.ungrounded_numbers)
                + ". Copy numbers exactly as the evidence states them, or leave them out."
            )
        if self.critical_facts_missing:
            parts.append(
                "Include these critical facts from the cited incidents: "
                + "; ".join(self.critical_facts_missing)
            )
        if self.sections_to_read:
            parts.append(
                "Some critical facts of the cited incidents are in sections you have not "
                "retrieved; read them with select_sections before citing them: "
                + ", ".join(self.sections_to_read)
            )
        parts.append("Revise and call submit_answer again.")
        return " ".join(parts)


def _normalize(text: str) -> str:
    return text.replace(",", "").lower()


_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "was", "were", "is", "for"}


def _covered(fact: str, haystack: str) -> bool:
    """A fact is citable from retrieved text when every meaningful token of it appears there,
    whatever the word order ("3,870 orders failed" vs "Orders failed: 3,870")."""
    tokens = [t for t in re.findall(r"[a-z0-9$%.-]+", _normalize(fact)) if t not in _STOP]
    return bool(tokens) and all(t in haystack for t in tokens)


def verify(
    text: str,
    citations: list[str],
    evidence: dict[str, Chunk],
    critical_facts: dict[str, list[str]],
    documents: dict[str, Document] | None = None,
) -> Verification:
    """Deterministic grounding check against the evidence the model actually retrieved.

    Chunk text excludes the document's title and front matter, so the cited documents' id,
    title and date (from the authorized list) count as evidence too; document ids themselves
    are never treated as figures."""
    valid = [c for c in citations if c in evidence]
    unknown = [c for c in citations if c not in evidence]
    haystack = [evidence[c].text for c in valid]
    for doc_id in {evidence[c].doc_id for c in valid}:
        doc = (documents or {}).get(doc_id)
        if doc is not None:
            haystack.append(f"{doc.doc_id} {doc.title} {doc.date.isoformat()}")
    cited_text = _normalize("\n".join(haystack))

    ungrounded: list[str] = []
    added: list[str] = []
    uncited = [c for c in evidence if c not in valid]
    for token in NUMBER.findall(DATE_LIKE.sub(" ", DOC_ID.sub(" ", text))):
        bare = token.strip(",.")
        if len(bare.replace("$", "").replace("%", "")) < 2 and "$" not in bare and "%" not in bare:
            continue  # single digits ("3 incidents", "November 3") are not worth a refusal
        needle = _normalize(bare)
        if needle in cited_text or bare in ungrounded:
            continue
        # The model saw it in another authorized section but forgot to cite that section:
        # cite it for them rather than refuse a grounded answer.
        source = next((c for c in uncited if needle in _normalize(evidence[c].text)), None)
        if source is not None:
            valid.append(source)
            added.append(source)
            uncited.remove(source)
            cited_text += "\n" + _normalize(evidence[source].text)
        else:
            ungrounded.append(bare)

    cited_docs = {evidence[c].doc_id for c in valid}
    included: list[str] = []
    missing: list[str] = []
    to_read: list[str] = []
    lowered = text.lower()
    all_retrieved = _normalize("\n".join(c.text for c in evidence.values()))
    for doc_id in sorted(cited_docs):
        for fact in critical_facts.get(doc_id, []):
            if fact.lower() in lowered:
                included.append(fact)
            elif _covered(fact, all_retrieved):
                missing.append(fact)  # the model has the text and can cite it
            else:
                # Never name a fact the model has not retrieved: it would end up in the answer
                # without a section to cite. Point at the section instead.
                hint = f"{doc_id} > Summary"
                if hint not in to_read:
                    to_read.append(hint)

    return Verification(
        ok=bool(valid) and not unknown and not ungrounded,
        valid_citations=valid,
        unknown_citations=unknown,
        ungrounded_numbers=ungrounded,
        critical_facts_included=included,
        critical_facts_missing=missing,
        added_citations=added,
        sections_to_read=to_read,
    )
