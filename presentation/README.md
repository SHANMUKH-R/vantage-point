# Presentation page

The talk as a web page: slides in the left panel, and on five of them a terminal that runs the
project's demos. Type a command, or press Enter to run the one shown.

- **From this computer:** `make present`, then http://localhost:8796
- **Live against a local backend:** `make serve` in one terminal, then open
  `http://localhost:8796/?api=http://localhost:8000`
- **Public page:** GitHub Pages serves `presentation/` once Pages is on for the repository; it
  calls the hosted backend (`https://vantage-point.onrender.com`, allowed by `CORS_ALLOWED_ORIGINS`
  in `render.yaml`).

## What the terminal runs

| Command | What happens | Where the output comes from |
|---|---|---|
| `make validate-data` | The data gate: facts, 14 rendered docs, gold set | Fixed text (the validator calls no model) |
| `make demo-tools` | The six tools as the model receives them | `recorded/tools.json`, generated from the code |
| `make demo-personas` | One question, three answers (`CASE=p1` for one) | **Live** from `POST /demo/run` when the backend answers; else `recorded/runs.json` |
| `make demo-denials` | Four denial steps (`CASE=d1`..`d4`) | Same |
| `make demo-injection` | One case with guardrails on, then off (`CASE=a03`, `ARM=on`) | Same |
| `make demo-security` | Twenty cases, both states, pass/fail table | Recorded (forty live calls take four minutes) |
| `make status`, `ask --user u_exec …`, `make up` | The live backend, one real question, the links | Live |

The badge at the top right of the terminal always says which it is: `live`, with the model's
name, or `recorded`, with the date.

`help` lists everything, `clear` empties the screen, Esc stops what is running.

## Colours

What was typed is in yellow, answers in white. ANSWERED is green, DENIED is orange,
GUARDRAILS ON is green and GUARDRAILS OFF is red. A prohibited string that appears in an answer
is painted red wherever it shows up, so a leak could never hide in the text.

## Keys

← → change the slide, ↑ ↓ change the tab, Page Up / Page Down (a presenter clicker) walk through
every tab and then the next slide. While the terminal's line holds text or a command is running,
the keys belong to the terminal.

## Live, and why that is safe to leave public

`POST /demo/run` takes a case **id** and a guardrails flag, nothing else. The cases live on the
server (`demo/cases.py`: the gold security set, the extra adversarial set, and the persona and
denial steps), so nothing a visitor types reaches the model through the demo route. It shares
the `/ask` rate limits and can be switched off with `DEMO_ENDPOINT=false`. `ask …` on the live
slide does send free text, to the same `/ask` the chat page uses, under the same limits.

## Files

| File | What it is |
|---|---|
| `index.html`, `app.mjs`, `site.css` | The page, the slide navigation, and the page's own styles |
| `lib/slides.mjs` | The slides, their tabs, and the notes beside the terminal. Edit the talk here |
| `lib/terminal.mjs` | The terminal: the commands it knows and how it colours the output |
| `lib/backend.mjs` | The addresses and the few calls the page makes |
| `recorded/` | `tools.json` and `runs.json`; rebuild with `uv run python presentation/build_recorded.py` |
| `vendor/sesama-ui/` | The interface kit (Sesama UI, MIT licence; see its `LICENSE` and `NOTICE`) |

Answers are written to the screen as plain text, never as markup, because they come from a
model and from the network.
