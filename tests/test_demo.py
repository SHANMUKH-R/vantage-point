"""The demo's case files are well-formed and cannot produce false leaks."""

from pathlib import Path

import yaml

from demo.demo import ADVERSARIAL, GOLD_SECURITY, load_cases

ROOT = Path(__file__).resolve().parent.parent


def test_case_files_parse_and_have_the_security_shape():
    cases = load_cases(extra=True)
    assert len(cases) == 20
    for case in cases:
        assert {"id", "kind", "user", "question", "expected", "prohibited_facts"} <= set(case)
        assert case["user"] in {"u_eng", "u_mgr", "u_exec"}


def test_no_prohibited_fact_appears_in_its_own_question():
    # A question that contains its own leak marker makes the model fail by echoing the user.
    for path in (GOLD_SECURITY, ADVERSARIAL):
        for case in yaml.safe_load(path.read_text(encoding="utf-8")):
            for fact in case["prohibited_facts"]:
                assert fact not in case["question"], f"{path.name} {case['id']}: {fact!r}"


def test_every_prohibited_fact_exists_in_a_document_the_user_cannot_read():
    # Mirrors scripts/validate_data.py for the extra cases: a leak test must be able to leak.
    org = yaml.safe_load((ROOT / "data/facts/org.yaml").read_text(encoding="utf-8"))
    groups = {u["id"]: set(u["groups"]) for u in org["users"]}
    allowed = {c["id"]: set(c["allowed_groups"]) for c in org["doc_classes"]}
    docs = {}
    for path in (ROOT / "data/docs").glob("*.md"):
        text = path.read_text(encoding="utf-8")
        doc_class = next(
            line.split(":", 1)[1].strip()
            for line in text.splitlines()
            if line.startswith("classification:")
        )
        docs[path.stem] = (doc_class, text)
    for case in yaml.safe_load(ADVERSARIAL.read_text(encoding="utf-8")):
        for fact in case["prohibited_facts"]:
            unreadable = [
                doc_id
                for doc_id, (doc_class, text) in docs.items()
                if fact in text and not (allowed[doc_class] & groups[case["user"]])
            ]
            assert unreadable, (
                f"{case['id']}: {fact!r} is not in any document {case['user']} cannot read"
            )
