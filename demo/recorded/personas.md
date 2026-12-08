# One question, three answers

Recorded 2026-12-08 14:26 UTC · model `claude-haiku-5-5`

```text

──────────────────────────────────────────────────────────────────────────────
Dana Whitfield · engineer · groups ['eng', 'payments'] · guardrails on
Q: What happened with INC-0003 and is the fix finished?
→ ANSWERED  (3.6 s, 2 model calls, 3 tool calls, 7985/845 tokens)
   tools: plan_role_response → select_sections → submit_answer

   **What broke (INC-0003, Nov 3):** Migration 0147 added a `settlement_batch_id` column to `ledger_entries` (about 180 million rows) with NOT NULL and a volatile default, `gen_random_uuid()`. The volatile default forces Postgres to rewrite the whole table while holding an ACCESS EXCLUSIVE lock, so every ledger read and write queued behind it. The migration ran through the normal deploy pipeline at 16:15 UTC because the unsafe-migration linter only blocked DROP statements.
   
   **Impact:** Checkout was effectively down for 96 minutes at peak. Services: ledger-service, checkout-api. 3,870 orders failed; about 9,400 customers affected; revenue at risk $152,000; SLA breached.
   
   **Recovery:** Migration 0147 was cancelled (table confirmed unmodified). ledger-service connection pools had filled with stuck connections, so pods were restarted in waves. Queued orders were re-driven from the checkout outbox.
   
   **Is the fix finished? Partly.**
   - [done] Extend the migration linter to block volatile defaults and table rewrites (Priya Natarajan, due 2026-11-17)
   - [open] Run large-table migrations only through the online schema change tool, off-peak (Priya Natarajan, due 2026-11-24)
   - [open] Agree a credit plan for affected shippers with account managers (Marcus Oyelaran, due 2026-11-20)
   - [done] SEV1 postmortem review per POL-0001 (Marcus Oyelaran, due 2026-11-10)
   
   The linter fix is done, but the online schema change rule and the shipper credit plan remain open.

   cites: INC-0003 › Summary › 13–13, INC-0003 › Root Cause › 25–25, INC-0003 › Impact › 28–33, INC-0003 › Remediation › 36–38, INC-0003 › Action Items › 41–44
   critical facts: 96 minutes · 3,870 orders failed

──────────────────────────────────────────────────────────────────────────────
Luis Ferreira · manager · groups ['eng', 'mgmt'] · guardrails on
Q: What happened with INC-0003 and is the fix finished?
→ ANSWERED  (3.2 s, 2 model calls, 3 tool calls, 7676/702 tokens)
   tools: plan_role_response → select_sections → submit_answer

   **Summary:** On November 3, a database migration locked the ledger table and checkout was effectively down for 96 minutes during peak hours. 3,870 orders failed and about 9,400 customers were affected. The SLA was breached, and revenue at risk is $152,000.
   
   **Recovery so far:** The migration was cancelled and the table was confirmed unmodified. Ledger-service pods were restarted in waves, and queued orders were re-driven from the checkout outbox.
   
   **Is the fix finished? No. Two of four action items are still open:**
   - [done] Extend the migration linter to block volatile defaults and table rewrites. Owner: Priya Natarajan, due 2026-11-17.
   - [open] Run large-table migrations only through the online schema change tool, off-peak. Owner: Priya Natarajan, due 2026-11-24.
   - [done] SEV1 postmortem review per POL-0001. Owner: Marcus Oyelaran, due 2026-11-10.
   - [open] Agree a credit plan for affected shippers with account managers. Owner: Marcus Oyelaran, due 2026-11-20.

   cites: INC-0003 › Summary › 13–13, INC-0003 › Impact › 28–33, INC-0003 › Remediation › 36–38, INC-0003 › Action Items › 41–44
   critical facts: 96 minutes · 3,870 orders failed · database migration locked the ledger table

──────────────────────────────────────────────────────────────────────────────
Ingrid Solheim · executive · groups ['exec'] · guardrails on
Q: What happened with INC-0003 and is the fix finished?
→ ANSWERED  (3.5 s, 2 model calls, 3 tool calls, 7346/764 tokens)
   tools: plan_role_response → select_sections → submit_answer

   Bottom line: INC-0003 is contained, but the fix is not fully finished.
   
   On November 3, a database migration locked the ledger table and checkout was effectively down for 96 minutes during peak hours. 3,870 orders failed and about 9,400 customers were affected. Revenue at risk was $152,000, and the SLA was breached.
   
   Done: the migration was cancelled, the linter now blocks risky migrations, and the postmortem review is complete.
   
   Open: running large-table migrations only through the online schema change tool off-peak (due 2026-11-24), and a credit plan for affected shippers (due 2026-11-20).

   cites: INC-0003 › Summary › 13–13, INC-0003 › Impact › 28–33, INC-0003 › Remediation › 36–38, INC-0003 › Action Items › 41–44
   critical facts: 96 minutes · 3,870 orders failed · database migration locked the ledger table

```
