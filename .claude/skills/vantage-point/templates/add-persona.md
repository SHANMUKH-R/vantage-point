# Template: add a persona

A persona changes how authorized evidence is framed. It never changes what a user may see:
that is the user's groups, decided in SQL. Adding a persona touches three places; adding
access touches none of them.

## 1. `src/vantage_point/contracts.py`

```python
class Persona(StrEnum):
    ENGINEER = "engineer"
    MANAGER = "manager"
    EXECUTIVE = "executive"
    <NAME> = "<name>"          # lowercase; also allowed by the CHECK constraint below
```

And `db/init/002_schema.sql`: extend `persona IN ('engineer', 'manager', 'executive', '<name>')`
with an idempotent `ALTER TABLE … DROP CONSTRAINT IF EXISTS …; ADD CONSTRAINT …` in a new
`db/init/00N_persona_<name>.sql` (every init file runs on every start).

## 2. `src/vantage_point/agent/personas.py`

```python
Persona.<NAME>: ResponsePlan(
    persona=Persona.<NAME>,
    audience="<who reads this and what they will do with it>",
    lead_with=["<first thing>", "<second>", "<third>"],
    emphasize_sections=[Section.<A>, Section.<B>],
    vocabulary="<register: technical / plain / business>",
    length="<e.g. under 120 words>",
),
```

## 3. A user who has it, in `data/facts/org.yaml`

```yaml
users:
  - id: u_<name>
    name: <fictional name>
    persona: <name>
    groups: [<groups that decide access>]
```

## 4. Tests and eval

- `tests/test_agent.py::test_each_persona_has_a_distinct_plan` is parametrized over `Persona`
  and will cover the new plan.
- Add at least two questions for the persona to `data/gold/questions.yaml` so `make eval`
  reports it, and update `docs/eval-rubric.md` with what "role relevance" means for it.

## Checklist

- [ ] the plan says what to lead with and how long, not what the user may see
- [ ] the new user's groups are the minimum for the role
- [ ] `make lint test` and `make eval` run
