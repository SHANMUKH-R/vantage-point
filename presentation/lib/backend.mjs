// Where the live system is, and the few calls this page makes to it.
//
// Opened from this computer with `?api=http://localhost:8000`, the page talks to a backend running
// here; only a local address is accepted. Otherwise it talks to the hosted backend.

export const REPO = 'https://github.com/SHANMUKH-R/vantage-point';
export const BOARD = 'https://shanmukhr.atlassian.net/jira/software/projects/VP/boards';
const HOSTED = 'https://vantage-point.onrender.com';

function apiBase() {
  const wanted = new URLSearchParams(location.search).get('api');
  if (wanted) {
    try {
      const url = new URL(wanted);
      if (['localhost', '127.0.0.1'].includes(url.hostname) && url.protocol === 'http:') return url.origin;
    } catch { /* not an address: use the hosted backend */ }
  }
  return HOSTED;
}

export const API = apiBase();

async function request(path, { method = 'GET', body, timeoutMs = 30000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const started = performance.now();
  try {
    const response = await fetch(`${API}${path}`, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
      cache: 'no-store'
    });
    let data = null;
    try { data = await response.json(); } catch { /* not JSON */ }
    return { ok: response.ok, status: response.status, seconds: (performance.now() - started) / 1000, data };
  } catch (error) {
    return { ok: false, status: 0, seconds: (performance.now() - started) / 1000, data: null, error: error.name === 'AbortError' ? 'timed out' : 'not reachable' };
  } finally {
    clearTimeout(timer);
  }
}

export const health = () => request('/health', { timeoutMs: 150000 });
// The free host sleeps when idle and takes a minute or more to wake. Start waking it as the page opens.
export const wake = () => { fetch(`${API}/health`, { mode: 'no-cors', cache: 'no-store' }).catch(() => {}); };
export const capabilities = () => request('/capabilities', { timeoutMs: 10000 });
export const users = () => request('/users', { timeoutMs: 10000 });
export const ask = (userId, question) => request('/ask', { method: 'POST', body: { user_id: userId, question, top_k: 6 }, timeoutMs: 120000 });
// The demo route takes a case id and a flag, never text: the cases live on the server.
export const demoInfo = () => request('/demo', { timeoutMs: 8000 });
export const demoRun = (caseId, guardrails) => request('/demo/run', { method: 'POST', body: { case: caseId, guardrails }, timeoutMs: 120000 });

export async function recorded(name) {
  const response = await fetch(new URL(`../recorded/${name}.json`, import.meta.url), { cache: 'no-cache' });
  if (!response.ok) throw new Error(`recorded/${name}.json is missing`);
  return response.json();
}
