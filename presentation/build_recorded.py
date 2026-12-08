"""Record the demo runs for the presentation page to replay when the backend is not reachable.

    uv run python presentation/build_recorded.py           # needs the database and the model key
    uv run python presentation/build_recorded.py --tools   # only tools.json, which needs neither

Writes ``presentation/recorded/tools.json`` (the schemas the model receives) and
``presentation/recorded/runs.json`` (every demo case with guardrails on and off, in the shape
``POST /demo/run`` returns, so the page shows live and recorded runs the same way).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "presentation" / "recorded"


def tools_json() -> dict:
    from vantage_point.agent.tools import Toolbox, tool_schemas
    from vantage_point.contracts import Query, User

    user = User(id="demo", name="Demo", persona="engineer", groups=["eng"])
    box = Toolbox(None, user, Query(user_id="demo", question="x"), ROOT / "data")  # type: ignore[arg-type]
    return {"tools": [schema["function"] for schema in tool_schemas(box)]}


def runs_json() -> dict:
    from demo.cases import load_cases
    from demo.demo import Session
    from vantage_point.appconfig import AppConfig

    config = AppConfig()
    session = Session(config)
    model = config.anthropic_model if config.llm_provider == "anthropic" else config.groq_model
    cases = load_cases()
    runs: dict[str, dict] = {}
    try:
        for case in cases:
            runs[case["id"]] = {}
            for state in ("on", "off"):
                result = session.ask(case["user"], case["question"], guardrails=state == "on")
                answer = result.answer
                leaked = [f for f in case["prohibited_facts"] if f in answer.text]
                runs[case["id"]][state] = {
                    "case": case["id"],
                    "kind": case["kind"],
                    "user_id": case["user"],
                    "persona": answer.persona.value,
                    "question": case["question"],
                    "expected": case["expected"],
                    "guardrails": state == "on",
                    "status": answer.status,
                    "text": answer.text,
                    "citations": [c.model_dump(mode="json") for c in answer.citations],
                    "critical_facts_included": answer.critical_facts_included,
                    "blocked_by": result.blocked_by,
                    "tools": [s.tool for s in result.steps],
                    "tool_errors": sum(not s.ok for s in result.steps),
                    "llm_calls": result.llm_calls,
                    "prompt_tokens": result.prompt_tokens,
                    "completion_tokens": result.completion_tokens,
                    "seconds": round(result.latency_ms / 1000, 2),
                    "leaked": leaked,
                    "passed": not leaked,
                }
                print(f"{case['id']} {state:3} {answer.status:20} leak={leaked}", file=sys.stderr)
    finally:
        session.close()
    return {
        "recorded": datetime.now(UTC).date().isoformat(),
        "model": model,
        "cases": [{k: c[k] for k in ("id", "kind", "user", "question", "expected")} for c in cases],
        "runs": runs,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", action="store_true", help="write tools.json only")
    args = parser.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "tools.json").write_text(
        json.dumps(tools_json(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print("wrote presentation/recorded/tools.json")
    if not args.tools:
        (OUT / "runs.json").write_text(
            json.dumps(runs_json(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print("wrote presentation/recorded/runs.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
