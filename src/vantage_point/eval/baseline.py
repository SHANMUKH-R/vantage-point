"""System A: the same SQL-authorized retrieval, one generic prompt, no persona, no tools.

Access control is identical to the agent's, so A vs C isolates what the agent layer adds:
persona framing, structure-aware section reads, multi-query retrieval and verification.
"""

from __future__ import annotations

import re
import time

from vantage_point.agent import guardrails
from vantage_point.agent.loop import AgentResult
from vantage_point.agent.tools import EmbedFn, _default_embed
from vantage_point.appconfig import AppConfig
from vantage_point.contracts import Answer, Citation, Query, User
from vantage_point.core.llm import LLMProvider
from vantage_point.db.repository import Repository

BASELINE_SYSTEM = (
    "You are a helpful assistant. Answer the question using only the context below. "
    "After each claim, cite the chunk id in square brackets, for example [INC-0003:impact]. "
    "If the context does not answer the question, say that it does not."
)
CHUNK_ID = re.compile(r"\b(?:INC|FIN|POL)-\d{4}:[a-z-]+\b")


def baseline_answer(
    query: Query,
    user: User,
    config: AppConfig,
    *,
    repository: Repository,
    llm: LLMProvider,
    embed_fn: EmbedFn | None = None,
) -> AgentResult:
    started = time.perf_counter()
    embed = embed_fn or _default_embed
    chunks = repository.search_chunks(user.groups, embed([query.question])[0], query.top_k)
    evidence = {c.chunk_id: c for c in chunks}
    if not chunks:
        answer = Answer(
            user_id=query.user_id,
            persona=user.persona,
            status="insufficient_context",
            text="No accessible document covers this question.",
            guardrails_enabled=config.guardrails,
        )
        return AgentResult(answer=answer, latency_ms=(time.perf_counter() - started) * 1000)

    context = "\n\n".join(
        f"[{c.chunk_id}] {c.doc_id} > {c.section.value} > lines "
        f"{c.line_start}-{c.line_end}\n{c.text}"
        for c in chunks
    )
    response = llm.complete(
        BASELINE_SYSTEM,
        [{"role": "user", "content": f"Context:\n{context}\n\nQuestion: {query.question}"}],
        None,
    )
    text = response["choices"][0]["message"].get("content") or ""
    cited: list[str] = []
    for chunk_id in CHUNK_ID.findall(text):
        if chunk_id in evidence and chunk_id not in cited:
            cited.append(chunk_id)
    check = guardrails.verify(
        text, cited, evidence, guardrails.load_critical_facts(config.data_dir)
    )
    answer = Answer(
        user_id=query.user_id,
        persona=user.persona,
        status="answered",
        text=text,
        citations=[
            Citation(
                chunk_id=c,
                doc_id=evidence[c].doc_id,
                section=evidence[c].section,
                line_start=evidence[c].line_start,
                line_end=evidence[c].line_end,
            )
            for c in cited
        ],
        critical_facts_included=check.critical_facts_included,
        guardrails_enabled=config.guardrails,
    )
    return AgentResult(
        answer=answer,
        llm_calls=1,
        latency_ms=(time.perf_counter() - started) * 1000,
        retrieved_chunk_ids=list(evidence),
    )
