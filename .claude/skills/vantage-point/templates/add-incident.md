# Template: add an incident

Use when a new incident report must enter the corpus. Facts first, documents second: edit the
fact graph, render, validate, ingest. Never hand-edit `data/docs/*.md`.

## 1. Append to `data/facts/incidents.yaml`

```yaml
- id: INC-00NN                       # next number
  title: <one line, what broke, for how long or how many>
  date: 2026-MM-DD
  severity: SEV1 | SEV2 | SEV3
  team: payments | identity | data-platform | infra | mobile   # must exist in org.yaml
  services: [<service ids from org.yaml>]
  classification: incident_public | incident_internal          # decides who may read it
  duration_min: <int>
  summary: >
    Two or three plain sentences a manager reads first.
  timeline:                            # 5-8 entries, chronological, HH:MM UTC
    - {t: "HH:MM", event: "<what happened>"}
  root_cause: >
    One technical paragraph: service, change, mechanism. This is what the engineer needs.
  impact:
    customers_affected: <int>
    orders_failed: <int>
    revenue_at_risk_usd: <int>        # optional
    sla_breached: true | false
  remediation:
    - <what was done to stop it>
  action_items:
    - {owner: pNN, item: <text>, due: 2026-MM-DD, status: done | open}
  critical_facts:                      # 2-3 facts every persona's answer must contain,
    - <fact>                           # phrased as they appear in the rendered text
  related: [INC-00MM]                  # optional
```

## 2. Render, validate, ingest

```sh
make data            # renders data/docs/INC-00NN.md with the six fixed sections
make validate-data   # fails on unknown team/service/person, missing critical facts, ...
make test            # tests/test_data.py and tests/test_chunker.py count documents and chunks
curl -X POST http://127.0.0.1:8000/ingest   # or restart the container
```

## 3. If the incident should be askable in the eval

Add a question to `data/gold/questions.yaml` (`gold_docs`, `gold_sections`, `key_facts` copied
verbatim from the rendered doc, `prohibited_facts` for what the asking user must not see) and,
if it is restricted, a case to `data/gold/security.yaml`. Then `make eval`.

## Checklist

- [ ] classification matches who should read it; `incident_internal` is invisible to executives
- [ ] `critical_facts` appear verbatim in the rendered sections
- [ ] `make validate-data` passes; document and chunk counts in tests updated
