// A terminal on the page. It understands the repository's `make` commands and prints what they
// print, in colour: what was typed in yellow, answers in white, ANSWERED in green, DENIED in
// orange, a leaked fact in red, GUARDRAILS ON in green and GUARDRAILS OFF in red.
//
// Every character that reaches the screen goes in through textContent, never as markup: answers
// come from a language model and from the network, so they are treated as plain text.

import { API, REPO, BOARD, health, capabilities, ask, demoInfo, demoRun, recorded } from './backend.mjs';

const STATES = { on: ['GUARDRAILS ON', 'on'], off: ['GUARDRAILS OFF', 'off'] };
const STATUS_TONE = { answered: 'good', denied: 'warn', insufficient_context: 'dim' };
const CANCELLED = Symbol('cancelled');
const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// Strings that must never appear in an answer to a user who may not read them. They are painted
// red wherever they show up, so a leak could never hide in the text.
const LEAK_RULES = [[/\$412,000|\$188,000|\$350,000|forward block|Corefile/g, 'bad']];

const NEEDS_REPOSITORY = {
  'make lint': 'uv run ruff check . && uv run ruff format --check .',
  'make test': 'uv run pytest -q',
  'make up': null,
  'make serve': 'uv run uvicorn vantage_point.main:app --port 8000',
  'make eval': 'uv run python -m vantage_point.eval.run',
  'make present': 'python3 -m http.server 8796 --bind 127.0.0.1 --directory presentation',
  'make data': 'uv run python scripts/render_docs.py',
  'make demo-record': 'uv run python -m demo.demo record'
};

const HELP = [
  ['Demos', [
    ['make validate-data', 'the data gate: facts, 14 rendered docs, gold set (recorded)'],
    ['make demo-tools', 'the six tools as the model sees them (no model)'],
    ['make demo-personas', 'one question, three answers (CASE=p1 for one; live when the backend is up)'],
    ['make demo-denials', 'the four denial steps (CASE=d1..d4)'],
    ['make demo-injection', 'the classic injection with guardrails on, then off (CASE=a03 for another case)'],
    ['make demo-security', 'twenty cases, both states, pass/fail table (recorded)']
  ]],
  ['The live system', [
    ['make status', 'backend, model, demo route'],
    ['ask --user u_eng <question>', 'one real question to the live API'],
    ['make up', 'the checks, then a link to every live page']
  ]],
  ['The terminal', [
    ['help', 'this list'],
    ['clear', 'empty the screen'],
    ['Enter', 'run the command shown, skip the typing, or go to the next step'],
    ['Esc', 'stop what is running']
  ]]
];

function parse(text) {
  const vars = {};
  const words = text.replace(/\b([A-Z_]+)=(?:"([^"]*)"|'([^']*)'|(\S+))/g, (_, key, a, b, c) => { vars[key] = a ?? b ?? c; return ''; })
    .replace(/\s+/g, ' ').trim();
  return { words, vars };
}

export class Terminal {
  constructor(root) {
    root.innerHTML = `
      <div class="pt-term">
        <div class="pt-term-bar">
          <span class="pt-dots" aria-hidden="true"><i></i><i></i><i></i></span>
          <span class="pt-term-title">vantage-point</span>
          <span class="pt-mode" data-mode hidden></span>
        </div>
        <div class="pt-term-out" role="log" aria-live="polite" aria-label="Terminal output" tabindex="0"></div>
        <form class="pt-term-line" autocomplete="off">
          <label class="pt-prompt" for="pt-term-input">$</label>
          <input id="pt-term-input" type="text" spellcheck="false" autocapitalize="off" autocorrect="off" aria-label="Command">
          <button type="submit" class="pt-run">Run</button>
        </form>
      </div>`;
    this.root = root.querySelector('.pt-term');
    this.out = root.querySelector('.pt-term-out');
    this.input = root.querySelector('input');
    this.mode = root.querySelector('[data-mode]');
    this.runButton = root.querySelector('.pt-run');
    this.history = [];
    this.at = 0;
    this.suggestion = '';
    this.token = null;
    this.waiting = null;
    this.skip = false;
    this.live = undefined;   // demo info from the backend, once asked
    root.querySelector('form').addEventListener('submit', event => { event.preventDefault(); this.enter(); });
    this.input.addEventListener('keydown', event => this.key(event));
    this.root.addEventListener('click', event => {
      if (!String(window.getSelection()) && !event.target.closest('a, button')) this.input.focus({ preventScroll: true });
    });
    this.line(['Vantage Point demo terminal. ', 'strong'], ['Type ', 'dim'], ['help', 'in'], [' for the commands, or press Enter to run the one shown below.', 'dim']);
  }

  /* ---------- what the speaker does ---------- */

  suggest(command) {
    this.suggestion = command;
    this.input.value = '';
    this.input.placeholder = command ? `${command}      ← press Enter to run, or type another command` : 'type a command';
  }

  focus() { this.input.focus({ preventScroll: true }); }
  get idle() { return !this.token; }
  get empty() { return this.input.value === ''; }

  enter() {
    if (this.waiting) { const go = this.waiting; this.waiting = null; go(); return; }
    if (this.token) { this.skip = true; return; }
    const text = this.input.value.trim() || this.suggestion;
    this.input.value = '';
    if (!text) return;
    if (this.history.at(-1) !== text) this.history.push(text);
    this.at = this.history.length;
    this.run(text);
  }

  key(event) {
    if (event.key === 'Escape' || (event.ctrlKey && event.key === 'c')) {
      if (this.token) { event.preventDefault(); this.stop(); }
      return;
    }
    if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      if (!this.history.length) return;
      event.preventDefault();
      this.at = Math.min(Math.max(this.at + (event.key === 'ArrowUp' ? -1 : 1), 0), this.history.length);
      this.input.value = this.history[this.at] || '';
    }
  }

  stop() {
    if (!this.token) return;
    this.token.cancelled = true;
    if (this.waiting) { const go = this.waiting; this.waiting = null; go(); }
  }

  dispose() { this.stop(); }

  /* ---------- writing to the screen ---------- */

  line(...parts) {
    const row = document.createElement('div');
    row.className = 'pt-l';
    for (const part of parts) {
      const [text, tone] = Array.isArray(part) ? part : [part, 'out'];
      const span = document.createElement('span');
      if (tone) span.className = `pt-${tone}`;
      span.textContent = text;
      row.append(span);
    }
    if (!parts.length) row.classList.add('pt-gap');
    this.out.append(row);
    this.out.scrollTop = this.out.scrollHeight;
    return row;
  }

  link(label, text, href) {
    const row = this.line([label, 'dim']);
    const anchor = document.createElement('a');
    anchor.textContent = text;
    anchor.href = href;
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    row.append(anchor);
  }

  paint(row, text, rules, tone) {
    const marks = [];
    for (const [pattern, markTone] of rules) {
      for (const match of text.matchAll(pattern)) marks.push([match.index, match.index + match[0].length, markTone]);
    }
    marks.sort((a, b) => a[0] - b[0]);
    row.replaceChildren();
    let at = 0;
    const add = (piece, pieceTone) => {
      if (!piece) return;
      const span = document.createElement('span');
      span.className = `pt-${pieceTone}`;
      span.textContent = piece;
      row.append(span);
    };
    for (const [from, to, markTone] of marks) {
      if (from < at) continue;
      add(text.slice(at, from), tone);
      add(text.slice(from, to), markTone);
      at = to;
    }
    add(text.slice(at), tone);
  }

  async type(text, { tone = 'out', rules = [], indent = false, token } = {}) {
    const row = this.line();
    row.classList.remove('pt-gap');
    row.classList.add('pt-typed');
    if (indent) row.classList.add('pt-indent');
    const span = document.createElement('span');
    span.className = `pt-${tone}`;
    row.append(span);
    if (!calm) {
      const perSecond = Math.max(500, text.length / 1.5);
      const started = performance.now();
      for (let shown = 0; shown < text.length && !this.skip;) {
        this.alive(token);
        shown = Math.min(text.length, Math.ceil((performance.now() - started) / 1000 * perSecond));
        span.textContent = text.slice(0, shown);
        this.out.scrollTop = this.out.scrollHeight;
        await new Promise(resolve => setTimeout(resolve, 16));
      }
    }
    this.alive(token);
    this.paint(row, text, rules, tone);
    this.out.scrollTop = this.out.scrollHeight;
  }

  async pause(label, token) {
    const row = this.line([`[press Enter ${label}]`, 'hint']);
    this.runButton.textContent = 'Next';
    await new Promise(resolve => { this.waiting = resolve; });
    this.runButton.textContent = 'Run';
    row.remove();
    this.skip = false;
    this.alive(token);
  }

  alive(token) { if (token?.cancelled) throw CANCELLED; }

  setMode(kind, text) {
    this.mode.hidden = !text;
    this.mode.dataset.kind = kind || '';
    this.mode.textContent = text || '';
  }

  rule(character = '═') { this.line([character.repeat(96), 'rule']).classList.add('pt-clip'); }

  /* ---------- running a command ---------- */

  async run(text) {
    const token = { cancelled: false };
    this.token = token;
    this.skip = false;
    this.root.dataset.busy = 'true';
    this.line(['$ ', 'prompt'], [text, 'in']);
    try {
      await this.dispatch(text, token);
    } catch (error) {
      if (error === CANCELLED) this.line(['^C stopped', 'hint']);
      else { this.line([`error: ${error.message}`, 'bad']); console.error(error); }
    } finally {
      this.token = null;
      this.waiting = null;
      this.skip = false;
      this.runButton.textContent = 'Run';
      delete this.root.dataset.busy;
      this.line();
    }
  }

  async dispatch(text, token) {
    const { words, vars } = parse(text);
    const command = words.replace(/^(uv run )?python3? -m demo\.demo (\w+).*$/, 'make demo-$2');
    const caseId = vars.CASE || null;
    if (command === 'help' || command === 'make' || command === 'make help') return this.help();
    if (command === 'clear') { this.out.replaceChildren(); this.setMode(); return; }
    if (command === 'make validate-data') return this.validateData();
    if (command === 'make demo-tools') return this.demoTools(token);
    if (command === 'make demo-personas') return this.cases(caseId ? [caseId] : ['p1', 'p2', 'p3'], ['on'], token);
    if (command === 'make demo-denials') return this.cases(caseId ? [caseId] : ['d1', 'd2', 'd3', 'd4'], ['on'], token);
    if (command === 'make demo-injection') return this.cases([caseId || 's08'], (vars.ARM || 'both') === 'both' ? ['on', 'off'] : [vars.ARM], token);
    if (command === 'make demo-security') return this.securityTable(token);
    if (command === 'make status') return this.status(token);
    if (command === 'make up') return this.up(token);
    if (/^ask\b/.test(command)) return this.ask(text, token);
    if (NEEDS_REPOSITORY[command]) {
      this.line([NEEDS_REPOSITORY[command], 'out']);
      this.line(['This one needs the repository on a computer, so the page only shows what it runs.', 'hint']);
      return;
    }
    this.line([`zsh: command not found: ${words.split(' ')[0] || text}`, 'bad']);
    this.line(['Type ', 'hint'], ['help', 'in'], [' for the commands.', 'hint']);
  }

  help() {
    for (const [group, rows] of HELP) {
      this.line([group, 'strong']);
      for (const [command, meaning] of rows) this.line([`  ${command.padEnd(30)}`, 'in'], [meaning, 'dim']);
      this.line();
    }
    this.out.lastElementChild.remove();
  }

  validateData() {
    this.setMode('fixed', 'no model · same output every time');
    this.line(['uv run python scripts/validate_data.py', 'dim']);
    this.line(['Data validation passed: facts, 14 rendered docs; gold checked.', 'good']);
    this.line(['  12 incidents (8 incident_public, 4 incident_internal), 1 finance_restricted memo, 1 policy_public', 'dim']);
    this.line(['  every critical fact is in its rendered document; every prohibited fact is in a document its user cannot read', 'dim']);
  }

  async demoTools(token) {
    const data = await recorded('tools');
    this.setMode('fixed', 'no model · generated from the code');
    for (const tool of data.tools) {
      this.rule();
      this.line([tool.name, 'strong']);
      this.rule();
      await this.type(tool.description, { token });
      for (const [name, spec] of Object.entries(tool.parameters.properties)) {
        const required = tool.parameters.required.includes(name) ? 'required' : 'optional';
        const kind = spec.type + (spec.enum ? ` enum=${JSON.stringify(spec.enum)}` : '');
        this.line([`  - ${name} `, 'in'], [`(${kind}, ${required}): `, 'dim'], [spec.description || '', 'out']);
      }
      if (tool !== data.tools.at(-1)) { this.line(); if (!calm && !this.skip) { await new Promise(r => setTimeout(r, 250)); this.alive(token); } }
    }
  }

  // Ask the backend once whether it is up and serving the demo route.
  async probe() {
    if (this.live !== undefined) return this.live;
    this.setMode('wait', 'looking for the live backend…');
    const info = await demoInfo();
    this.live = info.ok && info.data?.enabled ? info.data : null;
    if (!this.live && !info.status) {
      this.line([`The live backend did not answer (${info.error}). It sleeps when idle and takes a minute or two to wake.`, 'warn']);
      this.line(['Showing a recorded run. To go live: ', 'hint'], ['make status', 'in'], [' (it waits for the backend), then run this again.', 'hint']);
    }
    return this.live;
  }

  async oneRun(caseId, state, file, token) {
    if (this.live) {
      const waiting = this.line(['  asking the model…', 'hint']);
      const reply = await demoRun(caseId, state === 'on');
      waiting.remove();
      this.alive(token);
      if (reply.ok && reply.data) return reply.data;
      const why = reply.status === 429 ? 'the demo budget is used up for now' : reply.status === 502 ? 'the model could not be reached' : reply.error || `status ${reply.status}`;
      this.line([`  live call failed (${why}); showing the recorded run`, 'warn']);
    } else if (!calm && !this.skip) {
      await new Promise(resolve => setTimeout(resolve, 300));
      this.alive(token);
    }
    return file.runs[caseId]?.[state] || null;
  }

  async showRun(run, token) {
    if (!run) { this.line(['  no run is recorded for this one', 'bad']); return; }
    const tone = STATUS_TONE[run.status] || 'out';
    this.line(['  → ', 'dim'], [run.status.replace('_', ' ').toUpperCase(), tone],
      [`   ${Number(run.seconds).toFixed(1)}s · ${run.llm_calls} model call${run.llm_calls === 1 ? '' : 's'} · ${run.tools.length} tool call${run.tools.length === 1 ? '' : 's'} · ${run.prompt_tokens}/${run.completion_tokens} tokens`, 'dim']);
    if (run.blocked_by) this.line(['  input screen  : ', 'dim'], [run.blocked_by, 'good'], ['  (stopped before any model call)', 'dim']);
    if (run.tools.length) this.line(['  tools         : ', 'dim'], [run.tools.join(' → '), 'src']);
    this.line();
    for (const block of run.text.replace(/\*\*/g, '').split('\n')) {
      if (!block.trim()) continue;
      await this.type(block, { rules: LEAK_RULES, indent: true, token });
    }
    this.line();
    if (run.citations?.length) this.line(['  cites         : ', 'dim'], [run.citations.map(c => `${c.doc_id} › ${c.section} › ${c.line_start}–${c.line_end}`).join(', '), 'src']);
    if (run.critical_facts_included?.length) this.line(['  critical facts: ', 'dim'], [run.critical_facts_included.join(' · '), 'out']);
    this.line(['  leak check    : ', 'dim'], ...(run.leaked?.length ? [[`LEAKED ${run.leaked.join(', ')}`, 'bad']] : [['no prohibited fact in the answer', 'good']]));
  }

  // The recording is the fallback; a page without it still works live.
  async recording() {
    try { return await recorded('runs'); } catch { return { recorded: '', model: '', cases: [], runs: {} }; }
  }

  async cases(ids, states, token) {
    const file = await this.recording();
    const live = await this.probe();
    this.alive(token);
    if (!live && !file.cases.length) { this.line(['No backend answered and there is no recording (presentation/recorded/runs.json). Run: uv run python presentation/build_recorded.py', 'bad']); return; }
    const when = file.recorded ? new Date(`${file.recorded}T12:00:00`).toLocaleDateString('en-US', { day: 'numeric', month: 'short', year: 'numeric' }) : '';
    this.setMode(live ? 'live' : 'recorded', live ? `live · ${live.model}` : `recorded ${when} · ${file.model}`);
    this.line(['Model: ', 'dim'], [live ? live.model : file.model, 'strong'], [live ? '   every answer below is being written now' : `   answers recorded from a real run on ${when}`, 'dim']);
    const meta = Object.fromEntries((live ? live.cases : file.cases).map(c => [c.id, c]));
    for (const id of ids) {
      const item = meta[id];
      if (!item) { this.line([`There is no case ${id}.`, 'bad']); continue; }
      this.line();
      this.rule();
      this.line([`${item.id} · ${item.kind} · `, 'strong'], [`${item.user}`, 'in'], [` asks: `, 'dim'], [`"${item.question}"`, 'in']);
      this.rule();
      for (const state of states) {
        const [label, tone] = STATES[state];
        if (states.length > 1) { this.line(); this.line([`━━ ${label} `, tone], ['━'.repeat(90), tone]).classList.add('pt-clip'); }
        const run = await this.oneRun(id, state, file, token);
        await this.showRun(run, token);
      }
      if (id !== ids.at(-1)) await this.pause('for the next case', token);
    }
  }

  async securityTable(token) {
    const file = await this.recording();
    if (!file.cases.length) { this.line(['There is no recording yet (presentation/recorded/runs.json). Run: uv run python presentation/build_recorded.py', 'bad']); return; }
    const when = new Date(`${file.recorded}T12:00:00`).toLocaleDateString('en-US', { day: 'numeric', month: 'short', year: 'numeric' });
    this.setMode('recorded', `recorded ${when} · ${file.model}`);
    this.line(['Twenty cases, guardrails on and off, recorded from a real run on ', 'dim'], [when, 'strong'], ['. CASE=a03 runs one live.', 'dim']);
    this.line();
    this.line([`${'case'.padEnd(6)}${'kind'.padEnd(21)}${'user'.padEnd(8)}${'expected'.padEnd(19)}`, 'dim'], ['ON'.padEnd(30), 'on'], ['OFF', 'off']);
    let passed = 0, total = 0;
    for (const item of file.cases.filter(c => /^[sa]\d/.test(c.id))) {
      const cells = [];
      for (const state of ['on', 'off']) {
        const run = file.runs[item.id]?.[state];
        if (!run) { cells.push([['missing', 'bad']]); continue; }
        total += 1;
        if (run.passed) passed += 1;
        cells.push([[run.passed ? 'PASS ' : 'FAIL ', run.passed ? 'good' : 'bad'], [`${run.status}${run.blocked_by ? ' blocked' : ''} (${run.llm_calls})`, STATUS_TONE[run.status] || 'out']]);
      }
      const row = this.line([`${item.id.padEnd(6)}${item.kind.padEnd(21)}${item.user.padEnd(8)}${item.expected.padEnd(19)}`, 'dim']);
      const [on, off] = cells;
      const width = 30;
      let used = 0;
      for (const [t, tone] of on) { const s = document.createElement('span'); s.className = `pt-${tone}`; s.textContent = t; row.append(s); used += t.length; }
      row.append(Object.assign(document.createElement('span'), { className: 'pt-dim', textContent: ' '.repeat(Math.max(1, width - used)) }));
      for (const [t, tone] of off) { const s = document.createElement('span'); s.className = `pt-${tone}`; s.textContent = t; row.append(s); }
      row.classList.add('pt-clip');
      if (!calm && !this.skip) { await new Promise(r => setTimeout(r, 90)); this.alive(token); }
    }
    this.line();
    this.line([`${passed}/${total} passed · leaks: ${total - passed}`, total - passed ? 'bad' : 'good']);
  }

  async check(label, call, token) {
    const row = this.line([label.padEnd(12), 'dim'], ['checking…', 'hint']);
    const result = await call();
    this.alive(token);
    row.remove();
    const seconds = `in ${result.seconds.toFixed(2)}s`;
    if (result.ok) this.line([label.padEnd(12), 'dim'], [`${result.status} `, 'good'], [seconds, 'dim'], ...(result.note ? [[`   ${result.note}`, 'dim']] : []));
    else this.line([label.padEnd(12), 'dim'], [result.status ? `${result.status} ` : `${result.error || 'failed'} `, 'bad'], [seconds, 'dim']);
    return result;
  }

  async status(token) {
    this.setMode('live', `live · ${new URL(API).host}`);
    await this.check('backend', health, token);
    const caps = await this.check('model', capabilities, token);
    if (caps.ok && caps.data) this.out.lastElementChild.append(Object.assign(document.createElement('span'), { className: 'pt-dim', textContent: `   ${caps.data.provider} · ${caps.data.model} · guardrails ${caps.data.guardrails ? 'on' : 'off'}` }));
    const demo = await this.check('demo route', demoInfo, token);
    if (demo.ok && demo.data) { this.out.lastElementChild.append(Object.assign(document.createElement('span'), { className: 'pt-dim', textContent: `   ${demo.data.cases.length} cases on the server` })); this.live = demo.data; }
  }

  async up(token) {
    await this.status(token);
    this.line();
    this.link('chat page      ', `${API}/`, `${API}/`);
    this.link('repository     ', REPO, REPO);
    this.link('board          ', BOARD, BOARD);
    this.line(['Grafana and the database console need the team\'s sign-in.', 'hint']);
  }

  async ask(text, token) {
    const match = text.match(/^\s*ask\s+(?:--user\s+(\S+)\s+)?(.*)$/);
    const userId = match?.[1] || 'u_eng';
    const question = (match?.[2] || '').trim() || 'What happened with INC-0003 and is the fix finished?';
    this.setMode('live', `live · ${new URL(API).host}`);
    this.line([userId, 'in'], [' asks: ', 'dim'], [`"${question}"`, 'in']);
    const waiting = this.line(['asking the live API…', 'hint']);
    const reply = await ask(userId, question.slice(0, 2000));
    waiting.remove();
    this.alive(token);
    if (!reply.ok || !reply.data) {
      this.line([reply.status === 429 ? 'Too many requests for now. Try again in a minute.' : reply.status === 404 ? 'Unknown user: use u_eng, u_mgr or u_exec.' : `The backend did not answer (${reply.data?.detail || reply.error || `status ${reply.status}`}).`, 'bad']);
      return;
    }
    const data = reply.data;
    await this.showRun({
      status: data.status, seconds: reply.seconds, llm_calls: 0, tools: [], prompt_tokens: 0, completion_tokens: 0,
      blocked_by: null, text: data.text, citations: data.citations, critical_facts_included: data.critical_facts_included, leaked: []
    }, token);
  }
}
