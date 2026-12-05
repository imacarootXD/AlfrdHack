// Shared helpers: safe DOM building, API access, formatting. No innerHTML anywhere.

const STORAGE_API = 'ledgerflow.api';
const STORAGE_RUN = 'ledgerflow.run';
const DEFAULT_API = 'http://127.0.0.1:8000';

export const BOX_NAMES = {
  box1: 'VAT due on sales', box2: 'VAT due on acquisitions', box3: 'Total VAT due',
  box4: 'VAT reclaimed on purchases', box5: 'Net VAT', box6: 'Sales excluding VAT',
  box7: 'Purchases excluding VAT', box8: 'Supplies to EU', box9: 'Acquisitions from EU',
};
export const CHOICE_WORDS = { approve: 'Approved', reject: 'Rejected', ask: 'Sent back with a question' };

/** Build an element. Children are text or nodes; strings always become text nodes. */
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key.startsWith('on') && typeof value === 'function') el.addEventListener(key.slice(2), value);
    else if (value === true) el.setAttribute(key, '');
    else el.setAttribute(key, String(value));
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    if (Array.isArray(child)) append(el, child);
    else el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

// ---------- API base ----------

function cleanBase(value) {
  if (typeof value !== 'string' || !value.trim()) return null;
  try {
    const url = new URL(value.trim());
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
    return (url.origin + url.pathname).replace(/\/+$/, '');
  } catch {
    return null;
  }
}

function stored(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function store(key, value) {
  try {
    if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value);
  } catch { /* private mode: the setting lasts for this page only */ }
}

let apiBaseValue = null;

/** ?api= (saved) -> localStorage -> window.LEDGERFLOW_API -> default. */
export function apiBase() {
  if (apiBaseValue) return apiBaseValue;
  const fromQuery = cleanBase(new URLSearchParams(location.search).get('api'));
  if (fromQuery) store(STORAGE_API, fromQuery);
  apiBaseValue = fromQuery || cleanBase(stored(STORAGE_API)) || cleanBase(window.LEDGERFLOW_API) || DEFAULT_API;
  return apiBaseValue;
}

/** Returns false when the address is not a usable http(s) URL. Pass null to go back to the default. */
export function setApiBase(value) {
  if (value === null) {
    store(STORAGE_API, null);
  } else {
    const clean = cleanBase(value);
    if (!clean) return false;
    store(STORAGE_API, clean);
  }
  const url = new URL(location.href);
  url.searchParams.delete('api');
  history.replaceState(null, '', url.toString());
  location.reload();
  return true;
}

export class ApiError extends Error {
  constructor(message, status, path) {
    super(message);
    this.status = status; // 0 = could not reach the server at all
    this.path = path;
  }
}

export async function api(path, options) {
  let response;
  try {
    response = await fetch(apiBase() + path, { headers: { Accept: 'application/json' }, ...options });
  } catch (cause) {
    throw new ApiError(`Could not reach the API (${cause?.message || 'network error'})`, 0, path);
  }
  if (!response.ok) {
    let detail = '';
    try {
      const body = await response.json();
      detail = typeof body?.detail === 'string' ? body.detail : (body?.error || body?.message || '');
    } catch { /* not JSON */ }
    throw new ApiError(`${response.status} ${response.statusText}${detail ? ': ' + detail : ''}`, response.status, path);
  }
  try {
    return await response.json();
  } catch {
    throw new ApiError('The API answered, but not with JSON', response.status, path);
  }
}

export function postJson(path, body) {
  return api(path, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body ?? {}),
  });
}

/** Like api(), but a missing optional endpoint gives null instead of an error. */
export async function apiOptional(path) {
  try {
    return await api(path);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 405 || error.status === 501)) return null;
    throw error;
  }
}

export function rawUrl(file) {
  return `${apiBase()}/api/raw?file=${encodeURIComponent(file)}`;
}

// ---------- runs ----------

export function rememberedRun() { return stored(STORAGE_RUN); }
export function rememberRun(key) { store(STORAGE_RUN, key); }

/** /api/runs may be a list or an object keyed by run. */
export function normaliseRuns(data) {
  const list = Array.isArray(data) ? data
    : Array.isArray(data?.runs) ? data.runs
    : Object.entries(data?.runs || data || {}).map(([key, spec]) => ({ key, ...(spec || {}) }));
  return list
    .map((r) => ({ key: r.key ?? r.id ?? r.run, label: r.label ?? r.key, hint: r.hint ?? '', period: r.period ?? '' }))
    .filter((r) => typeof r.key === 'string');
}

// ---------- formatting ----------

const GBP = new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' });
const WHOLE = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 });

export function money(value) {
  const n = toNumber(value);
  return n === null ? '—' : GBP.format(n);
}

/** Boxes 6 and 7: whole pounds, pence dropped. */
export function wholePounds(value) {
  const n = toNumber(value);
  return n === null ? '—' : '£' + WHOLE.format(Math.trunc(n));
}

export function toNumber(value) {
  if (value === null || value === undefined || value === '') return null;
  const n = typeof value === 'number' ? value : Number(String(value).replace(/[£,\s]/g, ''));
  return Number.isFinite(n) ? n : null;
}

export function boxValue(box, value) {
  return box === 'box6' || box === 'box7' ? wholePounds(value) : money(value);
}

export function shortDate(value) {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
}

export function dateTime(value) {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
}

export function plural(n, word) { return `${n} ${word}${n === 1 ? '' : 's'}`; }

// ---------- links ----------

export function link(path, params) {
  const query = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== null && v !== undefined && v !== '') query.set(k, v);
  }
  const qs = query.toString();
  return `#/${path}${qs ? '?' + qs : ''}`;
}

const SOURCE_KEYS = ['file', 'row', 'row_to', 'page', 'line', 'filter'];

export function asSource(source) {
  if (!source) return null;
  if (typeof source === 'string') return { file: source };
  return typeof source.file === 'string' ? source : null;
}

export function sourceLabel(source) {
  const name = String(source.file).split('/').pop();
  if (source.row !== undefined && source.row !== null) {
    return `${name}, row ${source.row}${source.row_to ? ` to ${source.row_to}` : ''}`;
  }
  if (source.line !== undefined && source.line !== null) return `${name}, page ${source.page ?? 1} line ${source.line}`;
  if (source.page !== undefined && source.page !== null) return `${name}, page ${source.page}`;
  return name;
}

/** A chip that opens the source viewer in a side tab, so the queue keeps its place. */
export function sourceChip(raw, label) {
  const source = asSource(raw);
  if (!source) return null;
  return h('a', { href: sourceHref(source), target: 'source', rel: 'noopener' }, label || sourceLabel(source));
}

/** The hash link the source viewer answers to; charts use the same link as the evidence chips. */
export function sourceHref(raw) {
  const source = asSource(raw);
  if (!source) return null;
  const params = Object.fromEntries(SOURCE_KEYS.filter((k) => source[k] !== undefined && source[k] !== null).map((k) => [k, source[k]]));
  return link('source', params);
}

// ---------- page lifecycle ----------

const leaveCallbacks = [];
/** Register clean-up (chart disposal, key listeners) to run when the current page is replaced. */
export function onLeave(fn) { leaveCallbacks.push(fn); }
export function leave() {
  for (const fn of leaveCallbacks.splice(0)) {
    try { fn(); } catch { /* one failed clean-up must not block the next page */ }
  }
}

export function sourceChips(sources, limit = 14) {
  const list = (Array.isArray(sources) ? sources : []).map(asSource).filter(Boolean);
  const chips = list.slice(0, limit).map((s) => sourceChip(s));
  if (list.length > limit) chips.push(h('span', null, `and ${list.length - limit} more`));
  return chips;
}

/** Render any JSON value as inert text structure (for shapes we do not know in advance). */
export function renderValue(value) {
  if (value === null || value === undefined || value === '') return h('span', null, '—');
  if (Array.isArray(value)) {
    if (!value.length) return h('span', null, 'none');
    return h('ul', { class: 'plain' }, value.map((item) => h('li', null, renderValue(item))));
  }
  if (typeof value === 'object') {
    return h('dl', { class: 'kv' }, Object.entries(value).map(([k, v]) => [
      h('dt', null, k.replace(/_/g, ' ')), h('dd', null, renderValue(v)),
    ]));
  }
  return h('span', null, String(value));
}

export function isDecided(flag) { return Boolean(flag?.decision && flag.decision.choice); }

const SEVERITY_ORDER = { high: 0, medium: 1, low: 2 };
export function sortFlags(flags) {
  return [...flags].sort((a, b) =>
    (isDecided(a) - isDecided(b)) || ((SEVERITY_ORDER[a.severity] ?? 1) - (SEVERITY_ORDER[b.severity] ?? 1)));
}
