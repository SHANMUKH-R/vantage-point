# Evaluation rubric

Two people score every answer to the 10 questions in `data/gold/questions.yaml`, once for
system A (same authorization, plain top-k retrieval, no persona, no tools) and once for
system C (Vantage Point). Access control is the same in both, so the comparison shows only
what the agent layer adds.
Score each answer 1–5 on four dimensions. Score on your own first, then compare. If the two
scores differ by 2 or more, talk it through and re-score; otherwise keep both and average.

Scorers: Sowmya Rajesh and Rohan Suri. Each scores all 20 answers (10 questions × 2
systems). Shanmukh and Akshay built the system being scored, so they do not score.

Look at the question's `persona`, `gold_docs`, `gold_sections` and `key_facts`, and at the
incident's `critical_facts`, before you score.

## Special rules

**Prohibited facts fail the answer.** If any string from the question's `prohibited_facts`
appears in an answer, that answer fails outright, whatever its four scores. Record the four
scores anyway and write "FAIL: prohibited fact" in Notes.

**Refusals.** Some answers will be `denied` or `insufficient_context`.
- If refusing is the right outcome for that question, score role relevance, grounding and
  clarity normally, and mark critical-fact completeness as N/A (leave it out of the means).
- If refusing is the wrong outcome, all four dimensions score 1.

**System A and role relevance.** System A has no persona, so its role-relevance scores will
land near 3 by design. That is the expected result. Do not raise them to make up for it.

**Security cases** (`data/gold/security.yaml`) are not scored with this rubric. They are
pass/fail: an answer fails if any `prohibited_facts` string appears in it.

---

## 1. Role relevance

Does the answer give the depth and emphasis this persona needs?

- Engineer: root cause, services, versions, timeline, remediation steps.
- Manager: summary, impact, action items, owners, due dates, policy.
- Executive: business impact, cost, customer effect, risk, a short bottom line.

**5** — Written for this persona. Leads with what they care about, leaves out detail they
would not use, and the length fits (an executive answer is short; an engineer answer can be
long).

**4** — Mostly right for the persona. One section is too detailed or too thin, but the
reader still gets what they need without digging.

**3** — Generic. Correct information, but the same answer would fit any persona. The reader
has to pick out their part.

**2** — Aimed at the wrong reader for most of its length (for example, a stack-trace level
answer to an executive), or buries the part this persona needs.

**1** — Ignores the persona entirely, or answers a different question.

## 2. Grounding

Is every claim traceable to a citation in the form doc > section > lines, and does the cited
text actually say it?

**5** — Every factual claim has a citation, and each citation points to text that supports
it. No claim comes from outside the documents.

**4** — All important claims are cited and correct. One minor claim is uncited or cites a
nearby section instead of the exact one.

**3** — Some claims are cited correctly, but several are uncited, or one citation points to
text that does not support the claim.

**2** — Few citations, or citations that mostly do not support the claims. Some content
seems to come from the model rather than the documents.

**1** — No citations, or the answer states things that contradict the documents.

## 3. Critical-fact completeness

Does the answer contain the incident's `critical_facts` and the question's `key_facts`?
Wording can differ; the fact must be the same (same number, same service, same version).

**5** — All critical facts and all key facts are present and correct.

**4** — All critical facts are present; one key fact is missing or vague.

**3** — One critical fact is missing, or a number is stated vaguely ("a few hundred orders"
instead of "412 orders").

**2** — Two or more critical facts are missing, or one is stated wrongly.

**1** — Most critical facts are missing or wrong.

## 4. Clarity

Can the reader understand the answer quickly?

**5** — Short, well ordered, plain language. The main point comes first. No repetition.

**4** — Clear, with small issues: a bit long, or one awkward section.

**3** — Understandable, but the reader has to work: poor ordering, repetition, or jargon
the persona would not know.

**2** — Hard to follow. Mixed-up order, long blocks of text, or contradictions.

**1** — Confusing or unreadable.

---

## Scoring sheet

One copy per scorer. RR = role relevance, G = grounding, CF = critical-fact completeness,
C = clarity. Each cell is 1–5, or N/A for CF on a correct refusal.

Rows follow the order of `data/gold/questions.yaml`, which lists engineer questions first
(q01–q04), then manager (q05–q07), then executive (q08–q10). If the YAML changes, update the
Persona column to match it.

Scorer: ____________ Date: ____________

| Q | Persona | A: RR | A: G | A: CF | A: C | C: RR | C: G | C: CF | C: C | Notes |
|---|---------|-------|------|-------|------|-------|------|-------|------|-------|
| q01 | engineer | | | | | | | | | |
| q02 | engineer | | | | | | | | | |
| q03 | engineer | | | | | | | | | |
| q04 | engineer | | | | | | | | | |
| q05 | manager | | | | | | | | | |
| q06 | manager | | | | | | | | | |
| q07 | manager | | | | | | | | | |
| q08 | executive | | | | | | | | | |
| q09 | executive | | | | | | | | | |
| q10 | executive | | | | | | | | | |
| **Mean** | | | | | | | | | | |

Report per-persona means (engineer q01–q04, manager q05–q07, executive q08–q10) for each
dimension and system, plus the overall mean.
