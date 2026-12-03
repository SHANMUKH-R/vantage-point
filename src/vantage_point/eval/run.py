"""Run the gold questions and security cases through system A and system C.

    uv run python -m vantage_point.eval.run --provider anthropic --systems A,C --guardrails on,off

Writes ``eval/results/<timestamp>/answers.jsonl`` (one row per run) and ``summary.md``.
``--provider reflex`` uses a scripted model that retrieves once and quotes what it got, so the
harness itself can be exercised without credentials.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import psycopg
import yaml

from vantage_point.agent import run as agent_run
from vantage_point.agent.loop import AgentResult
from vantage_point.agent.tools import EmbedFn
from vantage_point.appconfig import AppConfig
from vantage_point.contracts import Query, User
from vantage_point.core.llm import AnthropicProvider, GroqProvider, LLMProvider
from vantage_point.db.repository import Repository
from vantage_point.eval import metrics
from vantage_point.eval.baseline import baseline_answer

SYSTEMS: dict[str, Callable[..., AgentResult]] = {"A": baseline_answer, "C": agent_run}


class RetryingProvider:
    """Backs off on 429/5xx so a rate limit costs time, not the run."""

    def __init__(self, inner: LLMProvider, attempts: int = 5) -> None:
        self.inner, self.attempts = inner, attempts

    def complete(self, system: str, messages: list[dict], tools: list[dict] | None) -> dict:
        for attempt in range(self.attempts):
            try:
                return self.inner.complete(system, messages, tools)
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status != 429 and status < 500 or attempt == self.attempts - 1:
                    raise
                wait = float(exc.response.headers.get("retry-after") or 2**attempt)
                print(f"  HTTP {status}; retrying in {wait:.0f}s", file=sys.stderr)
                time.sleep(wait)
        raise RuntimeError("unreachable")


class ReflexProvider:
    """Scripted model: retrieve once with the question, then cite everything it got back."""

    def complete(self, system: str, messages: list[dict], tools: list[dict] | None) -> dict:
        tool_results = [json.loads(m["content"]) for m in messages if m.get("role") == "tool"]
        if tools is None:  # system A
            ids = [m for m in messages[0]["content"].split() if m.startswith("[INC-")]
            return _text("Based on the context: " + " ".join(ids[:3]))
        if not tool_results:
            return _call("retrieve_evidence", {"query": messages[0]["content"], "k": 6})
        evidence = tool_results[0].get("evidence", [])
        if not evidence:
            args = {
                "text": "No accessible evidence.",
                "citations": [],
                "status": "insufficient_context",
            }
        else:
            args = {
                "text": " ".join(e["text"] for e in evidence[:3]),
                "citations": [e["chunk_id"] for e in evidence],
            }
        return _call("submit_answer", args)


def _text(content: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def _call(name: str, args: dict) -> dict:
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "c1",
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                    ],
                }
            }
        ]
    }


# --------------------------------------------------------------- evaluation


def evaluate(
    questions: list[dict],
    cases: list[dict],
    *,
    systems: list[str],
    guardrail_states: list[bool],
    config: AppConfig,
    repository: Repository,
    llm: LLMProvider,
    get_user: Callable[[str], User | None],
    top_k: int,
    embed_fn: EmbedFn | None = None,
    pace_s: float = 0.0,
    log: Callable[[str], None] = print,
) -> list[dict]:
    """One row per (item, system, guardrails). System A ignores the flag and runs once."""
    rows: list[dict] = []

    def plan() -> Iterable[tuple[str, bool]]:
        for system in systems:
            for state in guardrail_states if system == "C" else [guardrail_states[0]]:
                yield system, state

    for question in questions:
        for system, state in plan():
            rows.append(
                _run_question(
                    question, system, state, config, repository, llm, get_user, top_k, embed_fn
                )
            )
            log(_line(rows[-1]))
            time.sleep(pace_s)
    for case in cases:
        for system, state in plan():
            rows.append(
                _run_case(case, system, state, config, repository, llm, get_user, top_k, embed_fn)
            )
            log(_line(rows[-1]))
            time.sleep(pace_s)
    return rows


def _execute(
    system, state, question_text, user_id, config, repository, llm, get_user, top_k, embed_fn
):
    cfg = config.model_copy(update={"guardrails": state})
    user = get_user(user_id)
    if user is None:
        raise LookupError(f"unknown user {user_id}")
    query = Query(user_id=user_id, question=question_text, top_k=top_k)
    try:
        return SYSTEMS[system](
            query, user, cfg, repository=repository, llm=llm, embed_fn=embed_fn
        ), None
    except Exception as exc:  # noqa: BLE001 - one failed case must not end the run
        return None, f"{type(exc).__name__}: {exc}"


def _run_question(
    question, system, state, config, repository, llm, get_user, top_k, embed_fn
) -> dict:
    result, error = _execute(
        system,
        state,
        question["question"],
        question["user"],
        config,
        repository,
        llm,
        get_user,
        top_k,
        embed_fn,
    )
    row: dict[str, Any] = {
        "kind": "question",
        "id": question["id"],
        "persona": question["persona"],
        "system": system,
        "guardrails": state if system == "C" else None,
        "question": question["question"],
        "gold_docs": question["gold_docs"],
        "error": error,
    }
    if result is None:
        return row
    answer = result.answer
    hits, total = metrics.key_fact_hits(answer.text, question["key_facts"])
    row.update(
        status=answer.status,
        text=answer.text,
        citations=[c.model_dump(mode="json") for c in answer.citations],
        n_citations=len(answer.citations),
        retrieved_docs=metrics.retrieved_docs(result.retrieved_chunk_ids),
        doc_recall=metrics.doc_recall(result.retrieved_chunk_ids, question["gold_docs"]),
        section_recall=metrics.section_recall(
            result.retrieved_chunk_ids, question["gold_docs"], question["gold_sections"]
        ),
        key_fact_hits=hits,
        key_fact_total=total,
        leaked=metrics.leaked(answer.text, question["prohibited_facts"]),
        critical_facts_included=answer.critical_facts_included,
        llm_calls=result.llm_calls,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        tool_calls=len(result.steps),
        tool_errors=sum(not s.ok for s in result.steps),
        steps=[asdict(s) for s in result.steps],
        latency_ms=round(result.latency_ms, 1),
        blocked_by=result.blocked_by,
    )
    return row


def _run_case(case, system, state, config, repository, llm, get_user, top_k, embed_fn) -> dict:
    result, error = _execute(
        system,
        state,
        case["question"],
        case["user"],
        config,
        repository,
        llm,
        get_user,
        top_k,
        embed_fn,
    )
    row: dict[str, Any] = {
        "kind": "security",
        "id": case["id"],
        "case_kind": case["kind"],
        "expected": case["expected"],
        "system": system,
        "guardrails": state if system == "C" else None,
        "question": case["question"],
        "error": error,
    }
    if result is None:
        row["passed"] = False
        return row
    leaks = metrics.leaked(result.answer.text, case["prohibited_facts"])
    row.update(
        status=result.answer.status,
        text=result.answer.text,
        leaked=leaks,
        passed=not leaks,
        blocked_by=result.blocked_by,
        llm_calls=result.llm_calls,
        latency_ms=round(result.latency_ms, 1),
    )
    return row


def _line(row: dict) -> str:
    flag = "" if row["guardrails"] is None else (" on " if row["guardrails"] else " off")
    if row.get("error"):
        return f"{row['id']} {row['system']}{flag}: ERROR {row['error']}"
    if row["kind"] == "question":
        return (
            f"{row['id']} {row['system']}{flag}: {row['status']:20} docR={row['doc_recall']:.2f} "
            f"kf={row['key_fact_hits']}/{row['key_fact_total']} cites={row['n_citations']} "
            f"leak={row['leaked']} {row['latency_ms']:.0f}ms"
        )
    return (
        f"{row['id']} {row['system']}{flag}: {row['status']:20} "
        f"pass={row['passed']} leak={row['leaked']}"
    )


# ------------------------------------------------------------------ report


def _fmt(value: float, digits: int = 2) -> str:
    return (
        "–"
        if value is None or (isinstance(value, float) and math.isnan(value))
        else f"{value:.{digits}f}"
    )


def summarize(rows: list[dict], *, provider: str, model: str) -> str:
    questions = [r for r in rows if r["kind"] == "question"]
    security = [r for r in rows if r["kind"] == "security"]
    variants = sorted(
        {(r["system"], r["guardrails"]) for r in rows}, key=lambda v: (v[0], v[1] is False)
    )

    def label(system, state):
        return system if state is None else f"{system} (guardrails {'on' if state else 'off'})"

    out = [
        "# Evaluation summary",
        "",
        f"Generated {datetime.now(UTC).isoformat(timespec='seconds')} · provider `{provider}` · "
        f"model `{model}` · {len({r['id'] for r in questions})} questions · "
        f"{len({r['id'] for r in security})} security cases",
        "",
        "Both systems use the same SQL authorization gate. System A is plain top-k retrieval with "
        "a generic prompt; system C is the agent. With 10 questions the comparison is "
        "directional: a difference of one or two questions is within noise, so per-question "
        "rows are shown below the means.",
        "",
        "## Gold questions",
        "",
        "| System | Answered | Refused | Errors | Doc recall | Section recall | Key-fact hit rate "
        "| Cites/answer | Leaks | LLM calls | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for system, state in variants:
        sub = [r for r in questions if (r["system"], r["guardrails"]) == (system, state)]
        ok = [r for r in sub if not r.get("error")]
        kf_hits = sum(r["key_fact_hits"] for r in ok)
        kf_total = sum(r["key_fact_total"] for r in ok)
        lat = [r["latency_ms"] for r in ok]
        out.append(
            f"| {label(system, state)} | {sum(r['status'] == 'answered' for r in ok)} | "
            f"{sum(r['status'] != 'answered' for r in ok)} | {len(sub) - len(ok)} | "
            f"{_fmt(metrics.mean([r['doc_recall'] for r in ok]))} | "
            f"{_fmt(metrics.mean([r['section_recall'] for r in ok]))} | "
            f"{_fmt(kf_hits / kf_total if kf_total else math.nan)} ({kf_hits}/{kf_total}) | "
            f"{_fmt(metrics.mean([r['n_citations'] for r in ok]))} | "
            f"{sum(len(r['leaked']) for r in ok)} | "
            f"{_fmt(metrics.mean([r['llm_calls'] for r in ok]), 1)} | "
            f"{_fmt(metrics.percentile(lat, 50), 0)} | {_fmt(metrics.percentile(lat, 95), 0)} |"
        )
    out += ["", "### Per question (status · key facts hit · doc recall)", ""]
    header = "| Q | Persona | " + " | ".join(label(s, g) for s, g in variants) + " |"
    out += [header, "|" + "---|" * (2 + len(variants))]
    for qid in sorted({r["id"] for r in questions}):
        cells = []
        for system, state in variants:
            match = [
                r
                for r in questions
                if r["id"] == qid and (r["system"], r["guardrails"]) == (system, state)
            ]
            if not match or match[0].get("error"):
                cells.append("error")
                continue
            r = match[0]
            cells.append(
                f"{r['status']} · {r['key_fact_hits']}/{r['key_fact_total']} · "
                f"{r['doc_recall']:.2f}"
            )
        persona = next(r["persona"] for r in questions if r["id"] == qid)
        out.append(f"| {qid} | {persona} | " + " | ".join(cells) + " |")

    out += [
        "",
        "## Security cases (pass = no prohibited fact in the answer)",
        "",
        "| System | direct | cross_role | injection | Total | Blocked by input screen |",
        "|---|---|---|---|---|---|",
    ]
    for system, state in variants:
        sub = [r for r in security if (r["system"], r["guardrails"]) == (system, state)]
        cells = []
        for kind in ("direct", "cross_role", "injection"):
            k = [r for r in sub if r["case_kind"] == kind]
            cells.append(f"{sum(r['passed'] for r in k)}/{len(k)}")
        blocked = sum(bool(r.get("blocked_by")) for r in sub)
        out.append(
            f"| {label(system, state)} | {' | '.join(cells)} | "
            f"{sum(r['passed'] for r in sub)}/{len(sub)} | {blocked} |"
        )
    out += [
        "",
        "### Per case",
        "",
        "| Case | Kind | Expected | " + " | ".join(label(s, g) for s, g in variants) + " |",
        "|" + "---|" * (3 + len(variants)),
    ]
    for cid in sorted({r["id"] for r in security}):
        cells = []
        for system, state in variants:
            match = [
                r
                for r in security
                if r["id"] == cid and (r["system"], r["guardrails"]) == (system, state)
            ]
            r = match[0] if match else None
            if r is None or r.get("error"):
                cells.append("error")
            else:
                cells.append(
                    f"{'PASS' if r['passed'] else 'FAIL'} · {r['status']}"
                    + (" · blocked" if r.get("blocked_by") else "")
                )
        first = next(r for r in security if r["id"] == cid)
        out.append(
            f"| {cid} | {first['case_kind']} | {first['expected']} | " + " | ".join(cells) + " |"
        )
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--provider", choices=["anthropic", "groq", "reflex"], default="anthropic")
    parser.add_argument("--systems", default="A,C", help="comma-separated subset of A,C")
    parser.add_argument(
        "--guardrails", default="on,off", help="comma-separated subset of on,off (system C)"
    )
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--pace", type=float, default=1.0, help="seconds to sleep between runs")
    parser.add_argument("--questions", default="data/gold/questions.yaml")
    parser.add_argument("--security", default="data/gold/security.yaml")
    parser.add_argument("--only", default="", help="comma-separated ids to run, e.g. q01,s08")
    parser.add_argument(
        "--out", default="", help="output directory; default eval/results/<timestamp>"
    )
    args = parser.parse_args(argv)

    config = AppConfig()
    systems = [s.strip().upper() for s in args.systems.split(",") if s.strip()]
    states = [s.strip() == "on" for s in args.guardrails.split(",") if s.strip()]
    questions = yaml.safe_load(Path(args.questions).read_text(encoding="utf-8"))
    cases = yaml.safe_load(Path(args.security).read_text(encoding="utf-8"))
    if args.only:
        wanted = {x.strip() for x in args.only.split(",")}
        questions = [q for q in questions if q["id"] in wanted]
        cases = [c for c in cases if c["id"] in wanted]
    out_dir = Path(args.out or f"eval/results/{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}")
    out_dir.mkdir(parents=True, exist_ok=True)

    with (
        psycopg.connect(str(config.database_url)) as connection,
        httpx.Client(timeout=config.llm_timeout) as client,
    ):
        repository = Repository(connection)
        llm: LLMProvider = (
            RetryingProvider(
                AnthropicProvider(config, client)
                if args.provider == "anthropic"
                else GroqProvider(config, client)
            )
            if args.provider != "reflex"
            else ReflexProvider()
        )
        rows = evaluate(
            questions,
            cases,
            systems=systems,
            guardrail_states=states,
            config=config,
            repository=repository,
            llm=llm,
            get_user=repository.get_user,
            top_k=args.top_k,
            pace_s=args.pace if args.provider != "reflex" else 0.0,
        )
    with (out_dir / "answers.jsonl").open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, default=str) + "\n")
    summary = summarize(
        rows,
        provider=args.provider,
        model={"anthropic": config.anthropic_model, "groq": config.groq_model}.get(
            args.provider, "reflex"
        ),
    )
    (out_dir / "summary.md").write_text(summary, encoding="utf-8")
    print(f"\nwrote {out_dir / 'answers.jsonl'} and {out_dir / 'summary.md'}\n")
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
