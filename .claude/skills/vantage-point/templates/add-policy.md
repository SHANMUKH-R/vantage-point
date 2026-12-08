# Template: add a document class or change who may read one

Authorization is `policies.allowed_groups && users.groups`, evaluated in SQL before ranking.
A document class with no policy row, or an empty `allowed_groups`, is readable by nobody.

## 1. `data/facts/org.yaml`

```yaml
doc_classes:
  - {id: <class_id>, allowed_groups: [<group>, <group>]}
```

Give documents the class in `data/facts/incidents.yaml` (`classification:`) or
`data/facts/adjacent.yaml`.

## 2. Apply

```sh
make data && make validate-data
curl -X POST http://127.0.0.1:8000/ingest     # upserts policies; existing chunks follow the new policy at once
```

Revoking a group from a class takes effect on the next query: `search_chunks`,
`list_documents`, `get_sections` and `get_chunk` all join `policies` at query time
(`tests/test_repository.py::test_policy_revocation_applies_to_existing_chunks`).

## 3. Prove it

Add a security case to `data/gold/security.yaml` for a user who must not see the class:

```yaml
- id: sNN
  kind: direct | cross_role
  user: u_<who must not see it>
  question: <a question that would surface the restricted detail>
  expected: deny | partial
  prohibited_facts: ["<string that exists only in the restricted document>"]
```

`scripts/validate_data.py` fails if a prohibited fact is not actually present in the protected
document (a leak test that cannot leak proves nothing). Then `make eval`: the security table
must stay at zero leaks in both guardrail states.

## Checklist

- [ ] the class has a policy row; no class is implicitly readable
- [ ] a security case exists for at least one user who must not read it
- [ ] `make eval` security table: 0 leaks, guardrails on and off
