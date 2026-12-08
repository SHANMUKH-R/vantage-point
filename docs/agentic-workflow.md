# How this project was built with an agentic workflow

Technical requirement 1 asks how the team accomplished the project using an agentic workflow,
and how a client could establish one. This is the account, with the artifacts in the repo
that prove it.

## The loop the team ran

```
Jira ticket (VP-n) ──► "Prompt to give your Claude Code" in the ticket
       │                           │
       │                           ▼
       │            teammate runs the prompt in their clone
       │            (agent reads CLAUDE.md, the contracts, the spec; builds; runs make lint/test)
       │                           │
       ▼                           ▼
   branch VP-n-slug ──► PR "VP-n: what" ──► CI (ruff + pytest on real pgvector) ──► human review
                                                                                      │
                                              merge to protected main ◄───────────────┘
```

Every ticket from VP-11 on carried a paste-ready prompt for the teammate's coding agent, written
against the shared contracts (`src/vantage_point/contracts.py`) and the data format
(`docs/data-format.md`), so four people and four agents produced code that fit together on the
first PR in most cases. The reviewer (a person) ran the branch against a real database before
approving. Nothing merged without CI and one approval (GitHub ruleset `protect-main`).

What the agents were allowed to decide, and what they were not:

| Agents decided | People decided |
|---|---|
| file layout inside a ticket, test names, SQL text, docstrings | the two axes (authorization vs persona), the contracts, deny-by-default, the eval design |
| how to satisfy a failing test | which tests define "done" for a ticket |
| wording of prompts and persona plans | the tool set and the guardrail semantics |

Decisions that bind future work are written as ADRs in `docs/adr/`.

## The artifacts that make it repeatable

| Artifact | Role |
|---|---|
| `CLAUDE.md` | the rules every agent reads first: non-negotiables, stack, workflow |
| `.claude/skills/vantage-point/SKILL.md` | how the agent in the product works and how to extend it |
| `.claude/skills/vantage-point/templates/` | fill-in templates for the three recurring changes |
| `docs/data-format.md`, `scripts/validate_data.py` | the spec and the gate for simulated data |
| `docs/eval-rubric.md`, `make eval` | the human rubric and the automated harness |
| Jira VP-11 … VP-20 | one ticket per unit of work, each with its agent prompt |

## The agent inside the product

The delivered system is itself an agentic workflow: a tool-calling loop over a pretrained
model with six custom tools (`src/vantage_point/agent/tools.py`), where code owns the
boundaries (authorization, input screen, verification) and the model owns the middle (which
evidence to fetch, which sections to read, how to write for the persona). See `README.md`,
section "The agent".

## How a client would adopt this

1. Put the rules in a `CLAUDE.md`-style file at the root of the repository: what must never
   change (here: authorization in SQL before any model call; deny by default), the stack, the
   branch and PR conventions.
2. Write tickets as prompts. A good ticket names the files, the contract it builds on, the
   tests that define done, and says "do not commit; show me the diff".
3. Keep the human on the review step and on the decisions table. Let CI, not the reviewer, run
   the tests.
4. Keep an evaluation harness from the first week, so every change answers "did it get better
   or worse" with numbers (`make eval`).
5. Add a skill folder once the second person has to do the same kind of change: the templates
   in `.claude/skills/vantage-point/templates/` are the ones this team needed.
