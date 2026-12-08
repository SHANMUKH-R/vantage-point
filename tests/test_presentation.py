"""The presentation page's recordings exist, cover every case, and its slides only name
commands the in-page terminal knows."""

import json
import re
from pathlib import Path

from demo.cases import load_cases

ROOT = Path(__file__).resolve().parent.parent
PRESENTATION = ROOT / "presentation"
KNOWN_COMMANDS = (
    "make validate-data",
    "make demo-tools",
    "make demo-personas",
    "make demo-denials",
    "make demo-injection",
    "make demo-security",
    "make status",
    "make up",
    "ask ",
)


def test_recorded_tools_match_the_code():
    from vantage_point.agent.tools import TOOL_NAMES

    data = json.loads((PRESENTATION / "recorded" / "tools.json").read_text(encoding="utf-8"))
    assert [t["name"] for t in data["tools"]] == list(TOOL_NAMES)
    assert all(len(t["description"]) > 60 for t in data["tools"])


def test_recorded_runs_cover_every_case_in_both_states_with_no_leak():
    path = PRESENTATION / "recorded" / "runs.json"
    assert path.exists(), "run: uv run python presentation/build_recorded.py"
    data = json.loads(path.read_text(encoding="utf-8"))
    ids = {case["id"] for case in load_cases()}
    assert set(data["runs"]) == ids
    for case_id, states in data["runs"].items():
        for state in ("on", "off"):
            run = states[state]
            assert run["passed"] and run["leaked"] == [], f"{case_id} {state}"
            assert run["status"] in {"answered", "denied", "insufficient_context"}


def test_slides_only_use_commands_the_terminal_knows():
    source = (PRESENTATION / "lib" / "slides.mjs").read_text(encoding="utf-8")
    commands = re.findall(r"command: '([^']+)'", source)
    assert len(commands) >= 15
    for command in commands:
        assert command.startswith(KNOWN_COMMANDS), command
    case_ids = {case["id"] for case in load_cases()}
    for command in commands:
        match = re.search(r"CASE=(\w+)", command)
        if match:
            assert match.group(1) in case_ids, command


def test_page_has_a_strict_csp_and_no_inline_script():
    html = (PRESENTATION / "index.html").read_text(encoding="utf-8")
    assert "Content-Security-Policy" in html and "script-src 'self'" in html
    assert "<script>" not in html
