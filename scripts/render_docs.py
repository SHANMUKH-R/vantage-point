"""Render data/docs/*.md from the fact files in data/facts/.

Facts are authored once in YAML and every document is generated from them, so documents never
disagree with each other. Output is deterministic: running this twice gives identical files.
Section names and order come from docs/data-format.md; the chunker splits on them.

Usage: uv run python scripts/render_docs.py
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
FACTS = ROOT / "data" / "facts"
DOCS = ROOT / "data" / "docs"

INCIDENT_SECTIONS = ("Summary", "Timeline", "Root Cause", "Impact", "Remediation", "Action Items")
ADJACENT_SECTIONS = ("Body",)
PERSON_ID = re.compile(r"\bp\d{2}\b")  # person ids like p01; write latency percentiles as P99


def load_facts() -> tuple[dict, list[dict], list[dict]]:
    """Return (org, incidents, adjacent) as parsed from data/facts/."""

    def load(name: str):
        return yaml.safe_load((FACTS / name).read_text(encoding="utf-8"))

    return load("org.yaml"), load("incidents.yaml"), load("adjacent.yaml")


def prose(text: str) -> str:
    """Collapse a folded YAML paragraph onto one line, so one paragraph is one line."""
    return " ".join(str(text).split())


def front_matter(fields: dict) -> list[str]:
    return ["---", *(f"{key}: {value}" for key, value in fields.items()), "---", ""]


def render_incident(incident: dict, people: dict[str, str]) -> str:
    def with_names(text: str) -> str:
        return PERSON_ID.sub(lambda m: people.get(m.group(), m.group()), text)

    impact = incident["impact"]
    impact_lines = [
        f"- Duration: {incident['duration_min']} minutes",
        f"- Services: {', '.join(incident['services'])}",
        f"- Customers affected: {impact['customers_affected']:,}",
        f"- Orders failed: {impact['orders_failed']:,}",
    ]
    if "revenue_at_risk_usd" in impact:
        impact_lines.append(f"- Revenue at risk: ${impact['revenue_at_risk_usd']:,}")
    impact_lines.append(f"- SLA breached: {'yes' if impact['sla_breached'] else 'no'}")

    summary = [prose(incident["summary"])]
    if incident.get("related"):
        summary += ["", f"Related incidents: {', '.join(incident['related'])}."]

    lines = front_matter(
        {
            "doc_id": incident["id"],
            "title": incident["title"],
            "date": incident["date"],
            "severity": incident["severity"],
            "team": incident["team"],
            "classification": incident["classification"],
        }
    )
    lines += [f"# {incident['id']} — {incident['title']}", ""]
    lines += ["## Summary", *summary, ""]
    lines += ["## Timeline"]
    lines += [f"- {e['t']} UTC — {with_names(e['event'])}" for e in incident["timeline"]]
    lines += ["", "## Root Cause", prose(incident["root_cause"]), ""]
    lines += ["## Impact", *impact_lines, ""]
    lines += ["## Remediation", *(f"- {step}" for step in incident["remediation"]), ""]
    lines += ["## Action Items"]
    lines += [
        f"- [{a['status']}] {a['item']} — {people[a['owner']]} — due {a['due']}"
        for a in incident["action_items"]
    ]
    return "\n".join(lines) + "\n"


def render_adjacent(doc: dict) -> str:
    lines = front_matter(
        {
            "doc_id": doc["id"],
            "title": doc["title"],
            "date": doc["date"],
            "classification": doc["classification"],
        }
    )
    lines += [f"# {doc['id']} — {doc['title']}", ""]
    lines += ["## Body", *(f"- {point}" for point in doc["body_points"])]
    return "\n".join(lines) + "\n"


def render_all(org: dict, incidents: list[dict], adjacent: list[dict]) -> dict[str, str]:
    """Return {file name: content} for every document, without touching disk."""
    people = {p["id"]: p["name"] for p in org["people"]}
    docs = {f"{i['id']}.md": render_incident(i, people) for i in incidents}
    docs |= {f"{d['id']}.md": render_adjacent(d) for d in adjacent}
    return dict(sorted(docs.items()))


def write_docs(docs: dict[str, str]) -> int:
    """Write docs to data/docs/, removing stale ones. Returns how many files changed."""
    DOCS.mkdir(parents=True, exist_ok=True)
    changed = 0
    for stale in sorted(set(p.name for p in DOCS.glob("*.md")) - docs.keys()):
        (DOCS / stale).unlink()
        changed += 1
    for name, content in docs.items():
        path = DOCS / name
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8", newline="\n")
            changed += 1
    return changed


def main() -> None:
    docs = render_all(*load_facts())
    changed = write_docs(docs)
    print(f"Rendered {len(docs)} documents to {DOCS.relative_to(ROOT)}/ ({changed} changed).")


if __name__ == "__main__":
    main()
