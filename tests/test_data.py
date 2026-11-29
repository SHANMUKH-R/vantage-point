import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import render_docs  # noqa: E402
import validate_data  # noqa: E402


def test_committed_data_passes_validation():
    assert validate_data.validate() == []


def test_render_is_idempotent_and_matches_committed_docs():
    facts = render_docs.load_facts()
    first, second = render_docs.render_all(*facts), render_docs.render_all(*facts)
    assert first == second
    for name, content in first.items():
        assert (render_docs.DOCS / name).read_text(encoding="utf-8") == content


def test_validator_catches_broken_references():
    org, incidents, _ = render_docs.load_facts()
    broken = copy.deepcopy(incidents)
    broken[0]["team"] = "no-such-team"
    broken[1]["related"] = ["INC-9999"]
    broken[2]["action_items"][0]["owner"] = "p99"
    errors = validate_data.check_incidents(broken, org)
    assert any("unknown team" in e for e in errors)
    assert any("INC-9999 does not exist" in e for e in errors)
    assert any("owner 'p99' is unknown" in e for e in errors)


def test_restricted_finance_figures_only_in_the_finance_memo():
    facts = render_docs.load_facts()
    docs = render_docs.render_all(*facts)
    for name, text in docs.items():
        if name != "FIN-0001.md":
            for figure in ("$412,000", "$188,000", "$350,000"):
                assert figure not in text, f"{figure} leaked into {name}"


def test_validator_enforces_persona_traps():
    org, _, _ = render_docs.load_facts()
    leaky = copy.deepcopy(org)
    next(u for u in leaky["users"] if u["id"] == "u_exec")["groups"] = ["exec", "mgmt"]
    assert any("can read incident_internal" in e for e in validate_data.check_org(leaky))
