// LedgerFlow close desk: hash router and page shell. Views live in js/.
import {
  h, api, apiOptional, apiBase, setApiBase, ApiError, normaliseRuns, rememberedRun, rememberRun, link, leave,
} from './js/lib.js';
import { mountCharts, rethemeCharts } from './js/charts.js';
import { reveal, readingProgress, themeToggle } from './js/motion.js';
import { dashboard, boxView, transactions, sourceView } from './js/views.js';
import { queueView } from './js/queue.js';
import { reportView, agentView } from './js/report.js';
import { sidequestsView } from './js/sidequests.js';

const ROUTES = {
  '': dashboard, queue: queueView, box: boxView, transactions, source: sourceView, report: reportView, agent: agentView, sidequests: sidequestsView,
};
const DEFAULT_RUN = 'q3';
const SITE_TITLE = 'Keane & Keith';

const view = document.getElementById('view');
const live = document.getElementById('live');
const nav = document.getElementById('nav');

let runs = null;
let renderToken = 0;
let firstRender = true;

function announce(text) {
  live.textContent = '';
  window.setTimeout(() => { live.textContent = text; }, 50);
}

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, '');
  const cut = raw.indexOf('?');
  const path = cut === -1 ? raw : raw.slice(0, cut);
  const query = new URLSearchParams(cut === -1 ? '' : raw.slice(cut + 1));
  const parts = path.split('/').filter(Boolean).map((p) => {
    try { return decodeURIComponent(p); } catch { return p; }
  });
  return { parts, query };
}

function pickRun(query) {
  const wanted = query.get('run') || rememberedRun() || DEFAULT_RUN;
  if (!runs?.length) return wanted;
  return runs.some((r) => r.key === wanted) ? wanted : (runs.find((r) => r.key === DEFAULT_RUN) || runs[0]).key;
}

function setRun(key) {
  rememberRun(key);
  const { parts, query } = parseHash();
  query.set('run', key);
  const next = link(parts.join('/'), Object.fromEntries(query));
  if (next === location.hash) render(); else location.hash = next;
}

function updateNav(route, run) {
  for (const a of nav.querySelectorAll('a[data-route]')) {
    const target = a.dataset.route;
    a.setAttribute('href', link(target, { run }));
    if (target === route) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
}

function errorState(error) {
  const unreachable = error instanceof ApiError && error.status === 0;
  const input = h('input', { type: 'url', value: apiBase(), 'aria-label': 'API address', required: true });
  const problem = h('p', { class: 'err', role: 'alert' });
  return h('section', { class: 'state', role: 'alert' },
    h('p', { class: 'eyebrow' }, unreachable ? 'API not reachable' : 'The API returned an error'),
    h('h1', null, unreachable ? 'No figures to show' : 'That request failed'),
    h('p', null, unreachable
      ? ['This desk shows only what the LedgerFlow API computes, and it could not reach one at ', h('code', null, apiBase()), '. Nothing on this page is placeholder data.']
      : ['The API at ', h('code', null, apiBase()), ' answered ', h('code', null, error?.path || ''), ' with: ', error?.message || 'an unknown error', '.']),
    unreachable ? h('p', null, 'Start the backend API, or check that it allows this page\'s origin (CORS). If the API lives elsewhere, set its address here or open this page with ',
      h('code', null, '?api=https://your-api-host'), '. A page served over https can only call an https API (or localhost).') : null,
    h('form', {
      onsubmit: (e) => {
        e.preventDefault();
        if (!setApiBase(input.value)) problem.textContent = 'Enter a full address starting with http:// or https://';
      },
    }, input, h('button', { type: 'submit' }, 'Use this API'),
    h('button', { type: 'button', class: 'quiet', onclick: () => render() }, 'Try again')),
    problem);
}

async function render() {
  const token = ++renderToken;
  const { parts, query } = parseHash();
  const route = parts[0] || '';
  const handler = ROUTES[route];
  view.setAttribute('aria-busy', 'true');

  try {
    if (!runs) runs = normaliseRuns(await api('/api/runs'));
    if (token !== renderToken) return;
    const run = pickRun(query);
    rememberRun(run);
    updateNav(route, run);

    if (!handler) {
      document.title = `Not found · ${SITE_TITLE}`;
      view.replaceChildren(h('section', { class: 'state quiet' }, h('h1', null, 'No such page'),
        h('p', null, h('a', { href: link('', { run }) }, 'Back to the return'))));
      return;
    }
    if (firstRender) view.replaceChildren(h('p', { class: 'state quiet' }, 'Reading from the API…'));
    const ctx = { run, runs, runSpec: runs.find((r) => r.key === run), parts, query, announce, setRun };
    const page = await handler(ctx);
    if (token !== renderToken) return;

    document.title = `${page.title || 'Larkhall close'} · ${SITE_TITLE}`;
    leave();
    view.replaceChildren();
    if (page.crumbs) view.append(h('nav', { class: 'crumbs', 'aria-label': 'Location' }, page.crumbs));
    for (const node of [page.node].flat(Infinity)) if (node) view.append(node);
    page.after?.(view);
    page.mount?.(view, ctx);
    mountCharts(view);
    reveal(view);
    updateProgress();
    if (!firstRender) {
      if (!page.after) window.scrollTo(0, 0);
      view.focus({ preventScroll: true });
    }
  } catch (error) {
    if (token !== renderToken) return;
    document.title = `Problem · ${SITE_TITLE}`;
    leave();
    view.replaceChildren(errorState(error));
  } finally {
    if (token === renderToken) {
      view.removeAttribute('aria-busy');
      firstRender = false;
    }
  }
}

function drawApiLine() {
  const line = document.getElementById('apiline');
  const input = h('input', { type: 'url', value: apiBase(), 'aria-label': 'API address', required: true });
  const problem = h('span', { class: 'err', role: 'alert' });
  const form = h('form', {
    class: 'apiform', hidden: true,
    onsubmit: (e) => {
      e.preventDefault();
      if (!setApiBase(input.value)) problem.textContent = 'Enter a full address starting with http:// or https://';
    },
  }, input, h('button', { type: 'submit' }, 'Save and reload'),
  h('button', { type: 'button', class: 'quiet', onclick: () => setApiBase(null) }, 'Use the default'), problem);
  const toggle = h('button', {
    type: 'button', class: 'quiet', 'aria-expanded': 'false',
    onclick: () => {
      form.hidden = !form.hidden;
      toggle.setAttribute('aria-expanded', String(!form.hidden));
      if (!form.hidden) input.focus();
    },
  }, 'change');
  line.replaceChildren('API: ', h('code', null, apiBase()), toggle, form);
}

async function revealAgentLink() {
  try {
    const status = await apiOptional('/api/agent/status');
    if (status !== null) nav.querySelector('a[data-route="agent"]').hidden = false;
  } catch { /* API unreachable: the main view already says so */ }
}

const updateProgress = readingProgress();
themeToggle(document.getElementById('theme-toggle'), rethemeCharts);
window.addEventListener('hashchange', render);
drawApiLine();
render();
revealAgentLink();
