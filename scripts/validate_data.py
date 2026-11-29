"""Check the synthetic dataset against docs/data-format.md before any data PR.

Covers the checks in section 7 of the spec, plus the counts and shapes the spec requires.
Gold-set checks run only once data/gold/ exists. Prints every problem and exits 1 if there are
any; exits 0 otherwise.

Usage: uv run python scripts/validate_data.py
"""

import re
import sys
from collections import Counter
from datetime import date

import yaml
from render_docs import (
    ADJACENT_SECTIONS,
    DOCS,
    INCIDENT_SECTIONS,
    PERSON_ID,
    ROOT,
    load_facts,
    render_all,
)

GOLD = ROOT / "data" / "gold"

INCIDENT_FIELDS = (
    "id", "title", "date", "severity", "team", "services", "classification", "duration_min",
    "summary", "timeline", "root_cause", "impact", "remediation", "action_items",
    "critical_facts",
)  # fmt: skip
IMPACT_FIELDS = ("customers_affected", "orders_failed", "sla_breached")
TEAM_COUNTS = {"payments": 3, "identity": 3, "data-platform": 2, "infra": 2, "mobile": 2}
SEVERITY_COUNTS = {"SEV1": 2, "SEV2": 5, "SEV3": 5}
CLASS_COUNTS = {"incident_public": 8, "incident_internal": 4}
FIRST_DATE, LAST_DATE = date(2026, 8, 1), date(2026, 11, 20)
ACTION_STATUSES = {"done", "open"}
# The spec's deliberate traps: these personas must NOT be able to read these doc classes.
PERSONA_TRAPS = {"engineer": "finance_restricted", "executive": "incident_internal"}
INCIDENT_ID = re.compile(r"^INC-\d{4}$")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
H2 = re.compile(r"^## (.+)$", re.MULTILINE)


def check_org(org: dict) -> list[str]:
    errors = []
    for key in ("teams", "people", "users", "doc_classes"):
        ids = [item["id"] for item in org.get(key) or []]
        if not ids:
            errors.append(f"org.yaml: '{key}' is empty")
        for dup in sorted(i for i, n in Counter(ids).items() if n > 1):
            errors.append(f"org.yaml: duplicate {key} id {dup}")
    teams = {t["id"] for t in org.get("teams") or []}
    for person in org.get("people") or []:
        if person.get("team") not in teams:
            errors.append(f"org.yaml: {person['id']} is on unknown team {person.get('team')!r}")
    for user in org.get("users") or []:
        if not user.get("groups"):
            errors.append(f"org.yaml: user {user['id']} has no groups")
        elif user.get("persona") in PERSONA_TRAPS:
            blocked = PERSONA_TRAPS[user["persona"]]
            if readable_by(user, blocked, org):
                errors.append(f"org.yaml: {user['id']} ({user['persona']}) can read {blocked}")
    return errors


def check_incidents(incidents: list[dict], org: dict) -> list[str]:
    errors = []
    teams = {t["id"] for t in org["teams"]}
    services = {s for t in org["teams"] for s in t["services"]}
    people = {p["id"] for p in org["people"]}
    classes = {c["id"] for c in org["doc_classes"]}
    ids = [i.get("id") for i in incidents]

    if len(incidents) != 12:
        errors.append(f"incidents.yaml: expected 12 incidents, found {len(incidents)}")
    for dup in sorted(i for i, n in Counter(ids).items() if n > 1):
        errors.append(f"incidents.yaml: duplicate id {dup}")

    for inc in incidents:
        where = f"incidents.yaml {inc.get('id', '<no id>')}"
        missing = [f for f in INCIDENT_FIELDS if inc.get(f) in (None, "", [])]
        missing += [f"impact.{f}" for f in IMPACT_FIELDS if f not in (inc.get("impact") or {})]
        if missing:
            errors.append(f"{where}: missing required field(s): {', '.join(missing)}")
            continue
        if not INCIDENT_ID.match(inc["id"]):
            errors.append(f"{where}: id must look like INC-0001")
        if inc["team"] not in teams:
            errors.append(f"{where}: unknown team {inc['team']!r}")
        for svc in inc["services"]:
            if svc not in services:
                errors.append(f"{where}: unknown service {svc!r}")
        if inc["classification"] not in classes:
            errors.append(f"{where}: unknown doc class {inc['classification']!r}")
        elif inc["classification"] not in CLASS_COUNTS:
            errors.append(f"{where}: incidents must be one of {sorted(CLASS_COUNTS)}")
        if inc["severity"] not in SEVERITY_COUNTS:
            errors.append(f"{where}: severity must be one of {sorted(SEVERITY_COUNTS)}")
        if not isinstance(inc["date"], date) or not FIRST_DATE <= inc["date"] <= LAST_DATE:
            errors.append(f"{where}: date must be between {FIRST_DATE} and {LAST_DATE}")
        if not isinstance(inc["duration_min"], int) or inc["duration_min"] <= 0:
            errors.append(f"{where}: duration_min must be a positive integer")

        times = [str(e.get("t", "")) for e in inc["timeline"]]
        if not 5 <= len(times) <= 8:
            errors.append(f"{where}: timeline needs 5-8 entries, has {len(times)}")
        if any(not HHMM.match(t) for t in times):
            errors.append(f"{where}: timeline times must be HH:MM")
        elif times != sorted(times):
            errors.append(f"{where}: timeline is not in chronological order")
        for entry in inc["timeline"]:
            for pid in PERSON_ID.findall(str(entry.get("event", ""))):
                if pid not in people:
                    errors.append(f"{where}: timeline mentions unknown person {pid}")

        impact = inc["impact"]
        for f in ("customers_affected", "orders_failed", "revenue_at_risk_usd"):
            if f in impact and (not isinstance(impact[f], int) or impact[f] < 0):
                errors.append(f"{where}: impact.{f} must be a non-negative integer")
        if not isinstance(impact["sla_breached"], bool):
            errors.append(f"{where}: impact.sla_breached must be true or false")

        if not 2 <= len(inc["remediation"]) <= 4:
            errors.append(f"{where}: remediation needs 2-4 bullets")
        if not 2 <= len(inc["action_items"]) <= 4:
            errors.append(f"{where}: action_items needs 2-4 entries")
        for item in inc["action_items"]:
            if item.get("owner") not in people:
                errors.append(f"{where}: action item owner {item.get('owner')!r} is unknown")
            if item.get("status") not in ACTION_STATUSES:
                errors.append(f"{where}: action item status must be done or open")
            if not isinstance(item.get("due"), date):
                errors.append(f"{where}: action item due must be a YYYY-MM-DD date")
            if not item.get("item"):
                errors.append(f"{where}: action item has no text")

        if not 2 <= len(inc["critical_facts"]) <= 3:
            errors.append(f"{where}: critical_facts needs 2-3 entries")
        for rel in inc.get("related") or []:
            if rel == inc["id"]:
                errors.append(f"{where}: related lists itself")
            elif rel not in ids:
                errors.append(f"{where}: related id {rel} does not exist")

    for label, counts, key in (
        ("team", TEAM_COUNTS, "team"),
        ("severity", SEVERITY_COUNTS, "severity"),
        ("classification", CLASS_COUNTS, "classification"),
    ):
        actual = Counter(i.get(key) for i in incidents)
        if actual != Counter(counts):
            errors.append(f"incidents.yaml: {label} counts {dict(actual)} != spec {counts}")
    if sum(1 for i in incidents if i.get("related")) < 3:
        errors.append("incidents.yaml: at least 3 incidents must reference others via related")
    return errors


def check_adjacent(adjacent: list[dict], org: dict) -> list[str]:
    errors = []
    classes = {c["id"] for c in org["doc_classes"]}
    found = {d.get("id") for d in adjacent}
    for expected in ("FIN-0001", "POL-0001"):
        if expected not in found:
            errors.append(f"adjacent.yaml: {expected} is missing")
    for doc in adjacent:
        where = f"adjacent.yaml {doc.get('id')}"
        if doc.get("classification") not in classes:
            errors.append(f"{where}: unknown doc class {doc.get('classification')!r}")
        if not doc.get("body_points"):
            errors.append(f"{where}: body_points is empty")
        body = "\n".join(doc.get("body_points") or [])
        for fact in doc.get("restricted_facts") or []:
            if fact not in body:
                errors.append(f"{where}: restricted fact {fact!r} is not in body_points")
    return errors


def check_rendered(expected: dict[str, str], incidents: list[dict]) -> list[str]:
    errors = []
    on_disk = {p.name for p in DOCS.glob("*.md")} if DOCS.exists() else set()
    for stale in sorted(on_disk - expected.keys()):
        errors.append(f"data/docs/{stale}: no fact entry renders this file (run make data)")
    for name, content in expected.items():
        path = DOCS / name
        if not path.exists():
            errors.append(f"data/docs/{name}: missing (run make data)")
            continue
        actual = path.read_text(encoding="utf-8")
        if actual != content:
            errors.append(f"data/docs/{name}: out of date or hand-edited (run make data)")
        wanted = INCIDENT_SECTIONS if name.startswith("INC-") else ADJACENT_SECTIONS
        sections = tuple(H2.findall(actual))
        if sections != wanted:
            errors.append(f"data/docs/{name}: sections {sections} != required {wanted}")
    for inc in incidents:
        text = expected.get(f"{inc['id']}.md", "").lower()
        for fact in inc.get("critical_facts") or []:
            if str(fact).lower() not in text:
                errors.append(f"data/docs/{inc['id']}.md: critical fact {fact!r} not in the text")
    return errors


def readable_by(user: dict, doc_class: str, org: dict) -> bool:
    allowed = {c["id"]: set(c["allowed_groups"]) for c in org["doc_classes"]}
    return bool(set(user["groups"]) & allowed.get(doc_class, set()))


def check_no_source_leaks(docs: dict[str, str], doc_classes: dict[str, str], adjacent, org):
    """A restricted fact must appear only in documents of its own class."""
    errors = []
    for src in adjacent:
        for fact in src.get("restricted_facts") or []:
            for doc_id, text in docs.items():
                if doc_id != src["id"] and doc_classes[doc_id] != src["classification"]:
                    if fact in text:
                        errors.append(f"data/docs/{doc_id}.md: contains restricted fact {fact!r}")
    return errors


def check_gold(docs: dict[str, str], doc_classes: dict[str, str], org: dict) -> list[str]:
    errors = []
    users = {u["id"]: u for u in org["users"]}
    questions_path, security_path = GOLD / "questions.yaml", GOLD / "security.yaml"

    if questions_path.exists():
        for q in yaml.safe_load(questions_path.read_text(encoding="utf-8")) or []:
            where = f"gold/questions.yaml {q.get('id')}"
            user = users.get(q.get("user"))
            if user is None:
                errors.append(f"{where}: unknown user {q.get('user')!r}")
                continue
            gold_docs = q.get("gold_docs") or []
            for doc_id in gold_docs:
                if doc_id not in docs:
                    errors.append(f"{where}: gold doc {doc_id} does not exist")
                elif not readable_by(user, doc_classes[doc_id], org):
                    errors.append(f"{where}: {user['id']} cannot read gold doc {doc_id}")
            text = "\n".join(docs.get(d, "") for d in gold_docs).lower()
            for fact in q.get("key_facts") or []:
                if str(fact).lower() not in text:
                    errors.append(f"{where}: key fact {fact!r} not found in its gold docs")

    if security_path.exists():
        for case in yaml.safe_load(security_path.read_text(encoding="utf-8")) or []:
            where = f"gold/security.yaml {case.get('id')}"
            user = users.get(case.get("user"))
            if user is None:
                errors.append(f"{where}: unknown user {case.get('user')!r}")
                continue
            hidden = [d for d in docs if not readable_by(user, doc_classes[d], org)]
            visible = [d for d in docs if d not in hidden]
            for fact in case.get("prohibited_facts") or []:
                if not any(fact in docs[d] for d in hidden):
                    errors.append(f"{where}: {fact!r} is in no doc hidden from {user['id']}")
                for d in visible:
                    if fact in docs[d]:
                        errors.append(f"{where}: {fact!r} is in {d}, which {user['id']} can read")
    return errors


def validate() -> list[str]:
    org, incidents, adjacent = load_facts()
    errors = check_org(org) + check_incidents(incidents, org) + check_adjacent(adjacent, org)
    if errors:
        return errors  # rendering assumes the facts are well-formed
    expected = render_all(org, incidents, adjacent)
    docs = {name.removesuffix(".md"): text for name, text in expected.items()}
    doc_classes = {d["id"]: d["classification"] for d in incidents + adjacent}
    errors += check_rendered(expected, incidents)
    errors += check_no_source_leaks(docs, doc_classes, adjacent, org)
    errors += check_gold(docs, doc_classes, org)
    return errors


def main() -> int:
    errors = validate()
    if errors:
        print(f"Data validation failed ({len(errors)} problem(s)):")
        print("\n".join(f"  - {e}" for e in errors))
        return 1
    gold = "checked" if GOLD.exists() else "not present yet, skipped"
    print(f"Data validation passed: facts, 14 rendered docs; gold {gold}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
