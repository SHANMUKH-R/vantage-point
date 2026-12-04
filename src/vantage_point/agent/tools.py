"""The agent's tools. Each public method of ``Toolbox`` is one tool; its docstring is the
description the model reads, and its signature becomes the JSON schema.

Identity never crosses the tool boundary. The user's groups are bound when the Toolbox is
built and injected into every repository call, so the model cannot widen access by argument.
Every chunk a tool returns is remembered in ``evidence``; the final answer may only cite those.
"""

from __future__ import annotations

import inspect
import json
import re
import time
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel

from vantage_point.agent import guardrails
from vantage_point.agent.personas import plan_for
from vantage_point.contracts import Chunk, Document, Query, Section, User
from vantage_point.db.repository import Repository

TOOL_NAMES: tuple[str, ...] = (
    "authorize_documents",
    "retrieve_evidence",
    "select_sections",
    "plan_role_response",
    "verify_grounding",
    "submit_answer",
)
Status = Literal["answered", "denied", "insufficient_context"]
EmbedFn = Callable[[list[str]], list[list[float]]]


class Submission(BaseModel):
    text: str
    citations: list[str]
    status: Status


@dataclass
class Step:
    """One tool call, as the model requested it and as it went."""

    round: int
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)
    ok: bool = True
    error: str | None = None
    latency_ms: float = 0.0


def _default_embed(texts: list[str]) -> list[list[float]]:
    from vantage_point.ingest.embed import embed_texts

    return embed_texts(texts)


class Toolbox:
    def __init__(
        self,
        repository: Repository,
        user: User,
        query: Query,
        data_dir: Path,
        embed_fn: EmbedFn | None = None,
    ) -> None:
        self._repository = repository
        self._user = user
        self._query = query
        self._embed = embed_fn or _default_embed
        self._critical_facts = guardrails.load_critical_facts(data_dir)
        self.authorized: dict[str, Document] = {}
        self.evidence: dict[str, Chunk] = {}
        self.submission: Submission | None = None

    # ----------------------------------------------------------------- tools

    def authorize_documents(self) -> dict:
        """List the documents this user is allowed to read, with id, title, date and class.

        Call this first, before retrieving anything, to learn what evidence exists for you.
        A document that is not in this list cannot be read, cited or described; if the user
        asks about one, answer with status "denied". The list is computed by the database
        from the user's groups; you cannot change it.
        """
        docs = self._repository.list_documents(self._user.groups)
        self.authorized = {d.doc_id: d for d in docs}
        return {
            "count": len(docs),
            "documents": [
                {
                    "doc_id": d.doc_id,
                    "title": d.title,
                    "date": d.date.isoformat(),
                    "doc_class": d.doc_class,
                    "severity": d.severity,
                }
                for d in docs
            ],
        }

    def retrieve_evidence(
        self,
        query: str,
        k: int = 6,
        section: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        severity: str | None = None,
        team: str | None = None,
    ) -> dict:
        """Semantic search over the sections of the documents this user may read.

        Use it to find evidence for the question. Each hit is one section of one document
        with a chunk_id, the section name, its line range and the full text. Call it again
        with a different query if the first results do not cover the question. Results are
        ranked by similarity; documents the user cannot read are never returned.

        Args:
            query: A self-contained search query. Rewrite the user's question so it stands
                alone, e.g. "root cause of the November 3 ledger migration lock".
            k: How many sections to return, 1-20. Capped at the request's top_k.
            section: Optional. Search only this section across all readable documents, e.g.
                "Impact" to compare customers affected, or "Action Items" for owners and due
                dates. One of: Summary, Timeline, Root Cause, Impact, Remediation, Action
                Items, Body.
            date_from: Optional ISO date (YYYY-MM-DD). Only documents dated on or after it,
                e.g. "2026-10-01" for "Q4" or "October onward".
            date_to: Optional ISO date. Only documents dated on or before it.
            severity: Optional. One of SEV1, SEV2, SEV3. Incidents only.
            team: Optional team id: payments, identity, data-platform, infra, mobile.
        """
        if section is not None and section not in {s.value for s in Section}:
            return {
                "error": f"Unknown section {section!r}",
                "valid_values": [s.value for s in Section],
            }
        filters: dict[str, Any] = {}
        try:
            if date_from:
                filters["date_from"] = date.fromisoformat(date_from)
            if date_to:
                filters["date_to"] = date.fromisoformat(date_to)
        except ValueError:
            return {"error": "Dates must be ISO formatted, e.g. 2026-10-01"}
        if severity is not None:
            if severity not in {"SEV1", "SEV2", "SEV3"}:
                return {
                    "error": f"Unknown severity {severity!r}",
                    "valid_values": ["SEV1", "SEV2", "SEV3"],
                }
            filters["severity"] = severity
        if team:
            filters["team"] = team
        k = max(1, min(int(k), self._query.top_k))
        vector = self._embed([query])[0]
        chunks = self._repository.search_chunks(
            self._user.groups, vector, k, section=section, query_text=query, **filters
        )
        self._remember(chunks)
        return {
            "query": query,
            "section": section,
            "filters": {key: str(value) for key, value in filters.items()},
            "evidence": [self._view(c) for c in chunks],
        }

    def select_sections(self, doc_id: str, sections: list[str] | None = None) -> dict:
        """Read chosen sections of one document by its table of contents.

        Call with sections omitted to get the table of contents (section names and line
        ranges) for a document you are allowed to read; then call again naming the sections
        your persona needs. Incident documents have exactly these sections: Summary,
        Timeline, Root Cause, Impact, Remediation, Action Items. Finance and policy documents
        have one section: Body.

        Args:
            doc_id: The document id, e.g. "INC-0003". Must be in the authorized list.
            sections: Exact section names to read. Omit for the table of contents.
        """
        if not self.authorized:
            self.authorize_documents()
        if doc_id not in self.authorized:
            return {
                "error": f"{doc_id} is not accessible to this user or does not exist.",
                "hint": "Only documents returned by authorize_documents can be read.",
            }
        wanted = list(sections or [])
        valid = {s.value for s in Section}
        bad = [s for s in wanted if s not in valid]
        if bad:
            return {"error": f"Unknown section names: {bad}", "valid_values": sorted(valid)}
        chunks = self._repository.get_sections(self._user.groups, doc_id, wanted or None)
        if not wanted:
            return {
                "doc_id": doc_id,
                "title": self.authorized[doc_id].title,
                "table_of_contents": [
                    {"section": c.section.value, "lines": f"{c.line_start}-{c.line_end}"}
                    for c in chunks
                ],
            }
        self._remember(chunks)
        return {"doc_id": doc_id, "evidence": [self._view(c) for c in chunks]}

    def plan_role_response(self) -> dict:
        """Get the response plan for this user's persona: audience, what to lead with, which
        sections matter most, vocabulary and length.

        Call it before drafting. The plan shapes how evidence is presented; it never grants
        access to anything.
        """
        return plan_for(self._user.persona).model_dump(mode="json")

    def verify_grounding(self, text: str, citations: list[str]) -> dict:
        """Check a draft answer before submitting it.

        Reports citations that are not chunk ids you retrieved, figures in the text that do
        not appear verbatim in the cited evidence, and critical facts of the cited incidents
        that the draft leaves out. Fix every problem it reports, then call submit_answer.

        Args:
            text: The draft answer.
            citations: The chunk_id values the draft relies on.
        """
        if not self.authorized:
            self.authorize_documents()
        return guardrails.verify(
            text, citations, self.evidence, self._critical_facts, self.authorized
        ).model_dump()

    def submit_answer(self, text: str, citations: list[str], status: Status = "answered") -> dict:
        """Deliver the final answer. Call exactly once, as your last step.

        Args:
            text: The answer, written for the persona's plan, using only the cited evidence.
            citations: chunk_id values from retrieve_evidence or select_sections that support
                the text. Required when status is "answered".
            status: "answered" when the evidence supports an answer; "denied" when the user
                asked for a document or detail they are not authorized to see;
                "insufficient_context" when the accessible evidence does not cover the question.
        """
        if status not in get_args(Status):
            return {"error": f"status must be one of {list(get_args(Status))}"}
        if status == "answered" and not citations:
            return {"error": "An answered status needs at least one citation."}
        self.submission = Submission(text=text, citations=list(citations), status=status)
        return {"accepted": True}

    # -------------------------------------------------------------- plumbing

    def _remember(self, chunks: list[Chunk]) -> None:
        for chunk in chunks:
            self.evidence[chunk.chunk_id] = chunk

    @staticmethod
    def _view(chunk: Chunk) -> dict:
        return {
            "chunk_id": chunk.chunk_id,
            "doc_id": chunk.doc_id,
            "section": chunk.section.value,
            "lines": f"{chunk.line_start}-{chunk.line_end}",
            "text": chunk.text,
        }

    def call(self, round_no: int, name: str, raw_arguments: str | None) -> tuple[dict, Step]:
        """Dispatch one model tool call. Never raises: errors come back as data the model can
        act on, and every call is recorded as a Step."""
        step = Step(round=round_no, tool=name)
        started = time.perf_counter()
        try:
            if name not in TOOL_NAMES:
                raise LookupError(f"Unknown tool '{name}'. Available: {list(TOOL_NAMES)}")
            try:
                arguments = json.loads(raw_arguments) if raw_arguments else {}
            except json.JSONDecodeError as exc:
                raise ValueError(f"Arguments are not valid JSON: {exc.msg}") from exc
            if not isinstance(arguments, dict):
                raise ValueError("Arguments must be a JSON object")
            step.arguments = arguments
            fn = getattr(self, name)
            try:
                inspect.signature(fn).bind(**arguments)
            except TypeError as exc:
                raise ValueError(f"Bad arguments for {name}: {exc}") from exc
            result = fn(**arguments)
            if "error" in result:
                step.ok, step.error = False, str(result["error"])
        except (LookupError, ValueError, TypeError) as exc:
            step.ok, step.error = False, str(exc)
            result = {"error": str(exc)}
            if isinstance(exc, LookupError):
                result["available"] = list(TOOL_NAMES)
        step.latency_ms = (time.perf_counter() - started) * 1000
        return result, step


# ------------------------------------------------------------ schema export

_JSON_TYPES: dict[Any, dict] = {str: {"type": "string"}, int: {"type": "integer"}}


def _json_type(annotation: Any) -> dict:
    origin = get_origin(annotation)
    if origin is Literal:
        return {"type": "string", "enum": list(get_args(annotation))}
    if origin is list:
        return {"type": "array", "items": _json_type(get_args(annotation)[0])}
    if origin is typing.Union or origin is types.UnionType:
        inner = [a for a in get_args(annotation) if a is not type(None)]
        return _json_type(inner[0])
    return _JSON_TYPES.get(annotation, {"type": "string"})


def _parse_docstring(doc: str) -> tuple[str, dict[str, str]]:
    """Split a tool docstring into (description, {arg: description})."""
    text = inspect.cleandoc(doc)
    description, _, args_block = text.partition("\nArgs:")
    arg_docs: dict[str, str] = {}
    current: str | None = None
    for line in args_block.splitlines():
        match = re.match(r"^\s{4}(\w+):\s*(.*)$", line)
        if match:
            current = match.group(1)
            arg_docs[current] = match.group(2).strip()
        elif current and line.strip():
            arg_docs[current] += " " + line.strip()
    return " ".join(description.split()), arg_docs


def tool_schemas(toolbox: Toolbox) -> list[dict]:
    """OpenAI-style function schemas, generated from the tools' signatures and docstrings."""
    schemas = []
    for name in TOOL_NAMES:
        fn = getattr(toolbox, name)
        description, arg_docs = _parse_docstring(fn.__doc__ or "")
        hints = typing.get_type_hints(fn)
        properties: dict[str, dict] = {}
        required: list[str] = []
        for param in inspect.signature(fn).parameters.values():
            schema = dict(_json_type(hints.get(param.name, str)))
            if param.name in arg_docs:
                schema["description"] = arg_docs[param.name]
            properties[param.name] = schema
            if param.default is inspect.Parameter.empty:
                required.append(param.name)
        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": required,
                    },
                },
            }
        )
    return schemas
