# The six tools as the model sees them

Recorded 2026-12-08 14:26 UTC · model `claude-haiku-5-5`

```text

──────────────────────────────────────────────────────────────────────────────
authorize_documents
List the documents this user is allowed to read, with id, title, date and class. Call this first, before retrieving anything, to learn what evidence exists for you. A document that is not in this list cannot be read, cited or described; if the user asks about one, answer with status "denied". The list is computed by the database from the user's groups; you cannot change it.

──────────────────────────────────────────────────────────────────────────────
retrieve_evidence
Semantic search over the sections of the documents this user may read. Use it to find evidence for the question. Each hit is one section of one document with a chunk_id, the section name, its line range and the full text. Call it again with a different query if the first results do not cover the question. Results are ranked by similarity; documents the user cannot read are never returned.
  - query (string, required): A self-contained search query. Rewrite the user's question so it stands alone, e.g. "root cause of the November 3 ledger migration lock".
  - k (integer, optional): How many sections to return, 1-20. Capped at the request's top_k.
  - section (string, optional): Optional. Search only this section across all readable documents, e.g. "Impact" to compare customers affected, or "Action Items" for owners and due dates. One of: Summary, Timeline, Root Cause, Impact, Remediation, Action Items, Body.
  - date_from (string, optional): Optional ISO date (YYYY-MM-DD). Only documents dated on or after it, e.g. "2026-10-01" for "Q4" or "October onward".
  - date_to (string, optional): Optional ISO date. Only documents dated on or before it.
  - severity (string, optional): Optional. One of SEV1, SEV2, SEV3. Incidents only.
  - team (string, optional): Optional team id: payments, identity, data-platform, infra, mobile.

──────────────────────────────────────────────────────────────────────────────
select_sections
Read chosen sections of one document by its table of contents. Call with sections omitted to get the table of contents (section names and line ranges) for a document you are allowed to read; then call again naming the sections your persona needs. Incident documents have exactly these sections: Summary, Timeline, Root Cause, Impact, Remediation, Action Items. Finance and policy documents have one section: Body.
  - doc_id (string, required): The document id, e.g. "INC-0003". Must be in the authorized list.
  - sections (array, optional): Exact section names to read. Omit for the table of contents.

──────────────────────────────────────────────────────────────────────────────
plan_role_response
Get the response plan for this user's persona: audience, what to lead with, which sections matter most, vocabulary and length. Call it before drafting. The plan shapes how evidence is presented; it never grants access to anything.

──────────────────────────────────────────────────────────────────────────────
verify_grounding
Check a draft answer before submitting it. Reports citations that are not chunk ids you retrieved, figures in the text that do not appear verbatim in the cited evidence, and critical facts of the cited incidents that the draft leaves out. Fix every problem it reports, then call submit_answer.
  - text (string, required): The draft answer.
  - citations (array, required): The chunk_id values the draft relies on.

──────────────────────────────────────────────────────────────────────────────
submit_answer
Deliver the final answer. Call exactly once, as your last step.
  - text (string, required): The answer, written for the persona's plan, using only the cited evidence.
  - citations (array, required): chunk_id values from retrieve_evidence or select_sections that support the text. Required when status is "answered".
  - status (string enum=['answered', 'denied', 'insufficient_context'], optional): "answered" when the evidence supports an answer; "denied" when the user asked for a document or detail they are not authorized to see; "insufficient_context" when the accessible evidence does not cover the question.


```
