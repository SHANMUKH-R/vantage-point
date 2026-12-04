# ADR 0003 — The demo UI is a static chat page served by the API, not Streamlit

Status: accepted · Date: 2026-12-03 · Supersedes the "Streamlit" line of ADR context in `CLAUDE.md`

## Context

Vantage Point's point is that one question gets three answers depending on who asks, with the
denials visible. The Streamlit page (VP-18) showed this but as a form: pick a user, press Ask.
The deployment target is one Render web service, and the team wants the hosted demo to feel
like a chat product: a persistent thread, a persona switcher, citations you can open.

## Options

1. **Keep Streamlit.** A second process to deploy, no control over the content-security policy,
   and every interaction re-runs the script; a thread with evidence panels fights the model.
2. **A React or Vue app.** A build step, a node toolchain in CI and the Docker image, for three
   screens.
3. **Three static files** (`web/index.html`, `app.js`, `styles.css`) served by FastAPI with a
   strict CSP, DOM built with `textContent`, state in `localStorage`.

## Decision

Option 3. The thread is **display only**: it never goes back to the server, so an answer one
persona received can never become model context for another. `/ask` stays stateless. Citation
chips call `GET /evidence/{chunk_id}?user_id=…`, which runs the same policy join as retrieval
and returns 404 for unauthorized and unknown ids alike. `/users` lists the demo accounts;
`/capabilities` exposes provider, model and the guardrails flag, nothing secret.

## Consequences

- No build step; the Docker image copies `web/` next to the package.
- The CSP (`default-src 'none'; script-src 'self'; connect-src 'self'; …`) means the page
  cannot load third-party scripts or fonts, by design.
- Persona selection is a UI choice standing in for an identity provider; the server trusts the
  `user_id` it is given. That is the demo's boundary and is stated in the README.
- `streamlit` is no longer a dependency.
