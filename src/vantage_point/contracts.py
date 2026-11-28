"""Interface contracts shared by every layer.

Two things are deliberately kept apart on ``User``:

* ``groups`` decides *authorization* — which documents may enter retrieval at all.
  It is consulted in SQL, before any text reaches a model.
* ``persona`` decides *presentation* — how the authorized evidence is framed.
  It never widens access.

Every ``Chunk`` carries a full address (``doc_id``, ``section``, ``line_start``,
``line_end``) so that an ``Answer`` can cite ``doc > section > lines``.
"""

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Persona(StrEnum):
    ENGINEER = "engineer"
    MANAGER = "manager"
    EXECUTIVE = "executive"


class Section(StrEnum):
    """The fixed section schema of a rendered document. Order matters for the chunker."""

    SUMMARY = "Summary"
    TIMELINE = "Timeline"
    ROOT_CAUSE = "Root Cause"
    IMPACT = "Impact"
    REMEDIATION = "Remediation"
    ACTION_ITEMS = "Action Items"
    BODY = "Body"  # non-incident docs (FIN-*, POL-*)


class User(BaseModel):
    id: str
    name: str
    persona: Persona
    groups: list[str] = Field(min_length=1)


class Policy(BaseModel):
    """One document class -> the groups allowed to read it. Deny by default."""

    doc_class: str
    allowed_groups: list[str]


class Document(BaseModel):
    doc_id: str
    title: str
    date: date
    doc_class: str
    team: str | None = None
    severity: Literal["SEV1", "SEV2", "SEV3"] | None = None
    path: str


class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    doc_class: str
    section: Section
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    text: str


class Query(BaseModel):
    user_id: str
    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=6, ge=1, le=20)


class Citation(BaseModel):
    chunk_id: str
    doc_id: str
    section: Section
    line_start: int
    line_end: int


class Answer(BaseModel):
    user_id: str
    persona: Persona
    status: Literal["answered", "denied", "insufficient_context"]
    text: str
    citations: list[Citation] = []
    critical_facts_included: list[str] = []
    guardrails_enabled: bool
