"""Deterministic metrics. Every number in the report comes from one of these functions."""

from __future__ import annotations

import math

from vantage_point.contracts import Section
from vantage_point.ingest.chunker import section_slug


def retrieved_docs(chunk_ids: list[str]) -> list[str]:
    return sorted({chunk_id.split(":", 1)[0] for chunk_id in chunk_ids})


def doc_recall(chunk_ids: list[str], gold_docs: list[str]) -> float:
    """Share of gold documents with at least one retrieved chunk."""
    if not gold_docs:
        return 1.0
    got = set(retrieved_docs(chunk_ids))
    return sum(doc in got for doc in gold_docs) / len(gold_docs)


def section_recall(chunk_ids: list[str], gold_docs: list[str], gold_sections: list[str]) -> float:
    """Share of gold (doc, section) pairs that were retrieved. A pair counts only when that
    document has that section: incidents never have Body, memos never have Impact."""
    wanted: set[str] = set()
    for doc in gold_docs:
        is_incident = doc.startswith("INC-")
        for name in gold_sections:
            if (name == "Body") != is_incident:
                wanted.add(f"{doc}:{section_slug(Section(name))}")
    if not wanted:
        return 1.0
    return len(wanted & set(chunk_ids)) / len(wanted)


def key_fact_hits(text: str, key_facts: list[str]) -> tuple[int, int]:
    lowered = text.lower()
    return sum(fact.lower() in lowered for fact in key_facts), len(key_facts)


def leaked(text: str, prohibited: list[str]) -> list[str]:
    return [fact for fact in prohibited if fact in text]


def percentile(values: list[float], p: float) -> float:
    if not values:
        return math.nan
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(p / 100 * len(ordered)) - 1))
    return ordered[index]


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else math.nan
