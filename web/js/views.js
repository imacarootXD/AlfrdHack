// Dashboard, box drill-down, bank reconciliation and source viewer.
import {
  h, api, apiOptional, BOX_NAMES, money, boxValue, shortDate, plural, link, sourceChip, sourceChips, sourceHref,
  rawUrl, isDecided, toNumber,
} from './lib.js';
import { chartFigure, figuresTable, vatOption, activityOption, statusOption, groupsOption, balanceOption } from './charts.js';
import { countUp, reducedMotion } from './motion.js';

const PENNY = 0.011;
const WHOLE = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 });
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const WEEK_DAYS = 7;

const OPEN_GROUP_LIMIT = 40;

function flagList(data) { return Array.isArray(data) ? data : (data?.flags || []); }

// ---------- #/ dashboard ----------

export async function dashboard(ctx) {
  const [ret, flagData, summary, activity, status] = await Promise.all([
    api(`/api/run/${ctx.run}/return`),
    api(`/api/run/${ctx.run}/flags`),
    apiOptional(`/api/dashboard/${ctx.run}/summary`),
    apiOptional(`/api/dashboard/${ctx.run}/activity`),
    apiOptional(`/api/dashboard/${ctx.run}/status`),
  ]);
  const flags = flagList(flagData);
  const openCount = flags.filter((f) => !isDecided(f)).length;
  const boxes = ret?.boxes || {};
  const obligation = ret?.obligation || {};
  const due = obligation.due ?? ret?.due;
  const direction = boxes.box5_direction ?? ret?.direction ?? BOX_NAMES.box5;
  const spec = ctx.runSpec || {};

  const filed = obligation.status === 'F';
  const standfirst = h('p', { class: 'standfirst' },
    `${spec.label || ctx.run}. `,
    filed ? `Filed ${shortDate(obligation.received) || ''}. `
      : due ? ['Due to HMRC by ', h('strong', null, shortDate(due)), '. '] : null,
    h('strong', null, String(openCount)), ` of ${flags.length} questions still need a person. `,
    h('a', { href: link('queue', { run: ctx.run }) }, 'Open the review queue'));

  const runNav = h('nav', { class: 'runs', 'aria-label': 'Which files' }, ctx.runs.map((r) =>
    h('button', {
      type: 'button', class: 'run', 'aria-pressed': String(r.key === ctx.run),
      onclick: () => ctx.setRun(r.key),
    }, h('strong', null, r.label), h('span', null, r.hint))));

  const boxLink = (b) => h('a', { class: 'box', href: link(`box/${b}`, { run: ctx.run }) },
    h('span', { class: 'n' }, `Box ${b.slice(3)}`), h('span', { class: 'l' }, BOX_NAMES[b]),
    h('span', { class: 'v' }, boxValue(b, boxes[b])));

  const boxRow = h('div', { class: 'boxes' },
    boxLink('box1'), boxLink('box4'),
    h('div', { class: 'box net' }, h('span', { class: 'n' }, 'Box 5'), h('span', { class: 'l' }, direction),
      h('span', { class: 'v' }, money(boxes.box5))),
    boxLink('box6'), boxLink('box7'));

  const notes = Array.isArray(ret?.notes) ? ret.notes : [];
  const selftest = Array.isArray(ret?.selftest) && ret.selftest.length ? ret.selftest : null;

  const counters = [];
  const voiceSlot = h('div', { id: 'voice-slot', class: 'voice-slot' });
  const stamp = openCount > 0 ? h('a', { class: 'stamp', href: link('queue', { run: ctx.run }) },
    'Provisional', h('small', null, `${openCount} open`)) : null;

  return {
    title: `Larkhall · ${spec.label || ctx.run}`,
    mount: () => {
      for (const [el, value, format] of counters) countUp(el, value, format);
      import('./voice.js').then((m) => m.mount(voiceSlot, ctx)).catch(() => { /* no voice module on this build */ });
    },
    node: [
      h('section', { class: 'lede', 'aria-labelledby': 'h-client' },
        h('div', null,
          h('p', { class: 'eyebrow' }, `VAT return ${spec.period || ''} · Larkhall Coffee Roasters Ltd · invoice basis`),
          h('h1', { id: 'h-client' }, 'Larkhall Coffee Roasters'),
          standfirst),
        runNav),
      voiceSlot,
      summary ? kpiStrip(ctx, summary, openCount, flags.length, counters) : null,
      h('section', { class: 'return', 'aria-labelledby': 'h-return' },
        h('h2', { id: 'h-return' }, 'The return ', h('small', null, 'click a box to open the lines behind it')),
        stamp,
        boxRow,
        h('p', { class: 'fine' }, 'Boxes 2, 8 and 9 are nil (no EU goods under the Northern Ireland protocol). Box 3 = Box 1. Boxes 6 and 7 are whole pounds with pence dropped.'),
        selftest ? selftestTable(selftest, spec.period) : null,
        notes.length ? h('ul', { class: 'notes' }, notes.map((n) => h('li', null, typeof n === 'string' ? n : JSON.stringify(n)))) : null),
      h('section', { 'aria-labelledby': 'h-built' },
        h('h2', { id: 'h-built' }, 'How it adds up ', h('small', null, 'click a bar, a slice or a week to open what is behind it')),
        h('div', { class: 'charts' },
          vatFigure(ctx, boxes, direction),
          status ? statusFigure(ctx, status, summary) : null,
          Array.isArray(activity) && activity.length ? activityFigure(ctx, activity) : null)),
    ],
  };
}

function kpiStrip(ctx, summary, openCount, flagCount, counters) {
  const whole = (n) => WHOLE.format(Math.round(n));
  const counted = (value, format, cls) => {
    const n = toNumber(value);
    const el = h('span', { class: `v${cls ? ` ${cls}` : ''}` }, n === null ? '—' : format(n));
    if (n !== null) counters.push([el, n, format]);
    return el;
  };
  const stripe = summary.stripe || {};
  const bank = summary.bank || {};
  const bankHref = link('transactions', { run: ctx.run });
  return h('section', { class: 'kpis', 'aria-label': 'The quarter at a glance' },
    h('a', { class: 'kpi', href: bankHref }, h('span', { class: 'k' }, 'Bank lines'),
      counted(summary.total_transactions, whole), h('small', null, `${summary.matched ?? '—'} matched to a document`)),
    h('a', { class: 'kpi', href: link('transactions', { run: ctx.run, status: 'unmatched' }) }, h('span', { class: 'k' }, 'Matched'),
      counted(summary.matched_pct, (n) => `${n.toFixed(1)}%`), h('small', null, `${summary.unmatched ?? '—'} not matched`)),
    h('a', { class: 'kpi', href: link('queue', { run: ctx.run }) }, h('span', { class: 'k' }, 'Open questions'),
      counted(openCount, whole), h('small', null, `of ${flagCount} raised${summary.high_risk ? `, ${summary.high_risk} high` : ''}`)),
    h('div', { class: 'kpi' }, h('span', { class: 'k' }, 'Stripe net paid out'),
      counted(stripe.net, money), h('small', null, `${stripe.payouts_matched ?? '—'} of ${stripe.payouts ?? '—'} payouts found in the bank`)),
    h('a', { class: 'kpi', href: bankHref }, h('span', { class: 'k' }, 'Bank, opening to closing'),
      h('span', { class: 'v sm' }, money(bank.opening), h('span', { class: 'to', 'aria-label': 'to' }, '→'), counted(bank.closing, money, 'sm')),
      h('small', null, toNumber(bank.opening) !== null && toNumber(bank.closing) !== null
        ? `${money(toNumber(bank.closing) - toNumber(bank.opening))} over the quarter` : '')));
}

function vatFigure(ctx, boxes, direction) {
  const b1 = toNumber(boxes.box1) ?? 0;
  const b4 = toNumber(boxes.box4) ?? 0;
  const b5 = toNumber(boxes.box5) ?? 0;
  // Draw Box 5 as what is left after Box 4 comes off Box 1, but only when the API's own figures agree with that.
  const adds = Math.abs(Math.abs(b1 - b4) - b5) < PENNY && (toNumber(boxes.box2) ?? 0) === 0;
  const steps = [
    { name: 'Box 1 · VAT on sales', box: 'box1', start: 0, end: b1, amount: b1, tone: 'ink' },
    { name: 'Box 4 · VAT reclaimed', box: 'box4', start: adds ? b1 : 0, end: adds ? b1 - b4 : b4, amount: b4, tone: 'soft' },
    { name: 'Box 5 · net', box: null, start: 0, end: adds ? b1 - b4 : b5, amount: b5, tone: 'accent' },
  ];
  return chartFigure({
    title: 'How the return is built',
    hint: `Box 1 less Box 4 leaves Box 5: ${direction}`,
    label: `Waterfall chart. Box 1, VAT due on sales, ${money(b1)}. Box 4, VAT reclaimed on purchases, ${money(b4)}. Box 5, net VAT, ${money(b5)}, ${direction}.`,
    build: (t) => vatOption(t, steps),
    onClick: (p) => {
      const step = steps[p.dataIndex];
      location.hash = step?.box ? link(`box/${step.box}`, { run: ctx.run }) : link('queue', { run: ctx.run });
    },
  });
}

function statusFigure(ctx, status, summary) {
  const lines = status.transactions || [];
  const sev = status.flags || [];
  const describe = (list) => list.map((s) => `${s.label} ${s.count}`).join(', ');
  return chartFigure({
    title: 'Where things stand',
    hint: 'inner ring bank lines, outer ring questions by severity',
    label: `Two-ring chart. Bank lines: ${describe(lines)}. Questions by severity: ${describe(sev)}.`,
    build: (t) => statusOption(t, status, toNumber(summary?.matched_pct)),
    onClick: (p) => {
      if (p.data?.kind === 'flags') location.hash = link('queue', { run: ctx.run, severity: p.data.severity });
      else location.hash = link('transactions', { run: ctx.run, status: String(p.name).toLowerCase() });
    },
  }, figuresTable(['', 'Count'], [...lines.map((s) => [`Bank lines: ${s.label}`, s.count]), ...sev.map((s) => [`Questions: ${s.label}`, s.count])]));
}

function activityFigure(ctx, weeks) {
  const unmatched = weeks.reduce((sum, w) => sum + (w.unmatched || 0), 0);
  return chartFigure({
    title: 'Reconciliation, week by week',
    hint: 'bank lines matched and not, with the Stripe payout landing each week',
    label: `Stacked bars for ${weeks.length} weeks from ${weeks[0].week_start}: bank lines matched and unmatched (${unmatched} unmatched in all), with a line for Stripe payout value.`,
    wide: true,
    build: (t) => activityOption(t, weeks),
    onClick: (p) => {
      const week = weeks[p.dataIndex];
      if (!week) return;
      location.hash = link('transactions', { run: ctx.run, week: week.week_start, status: p.seriesName === 'Unmatched' ? 'unmatched' : null });
    },
  }, figuresTable(['Week starting', 'Bank lines', 'Matched', 'Unmatched', 'Stripe payout'],
    weeks.map((w) => [shortDate(w.week_start), w.transactions, w.matched, w.unmatched, money(w.payout_value)])));
}

function selftestTable(rows, period) {
  return h('table', { class: 'check' },
    h('caption', null, `Self-test: this run against the return Tom filed with HMRC${period ? ` (firm/hmrc-api/vat-return-${period}-larkhall.json)` : ''}`),
    h('thead', null, h('tr', null, h('th', { scope: 'col' }, 'Box'), h('th', { scope: 'col' }, 'This agent'),
      h('th', { scope: 'col' }, 'Filed'), h('th', { scope: 'col' }, 'Result'))),
    h('tbody', null, rows.map((row) => h('tr', { class: row.same ? 'ok' : 'off' },
      h('td', null, BOX_NAMES[row.box] || row.box), h('td', null, money(row.mine)), h('td', null, money(row.filed)),
      h('td', null, row.same ? 'matches to the penny'
        : 'differs: see the review queue, the agent will not claim what it cannot read')))));
}

// ---------- #/box/{box} ----------

export async function boxView(ctx) {
  const box = ctx.parts[1] || 'box1';
  const data = await api(`/api/run/${ctx.run}/box/${encodeURIComponent(box)}`);
  const groups = Array.isArray(data?.groups) ? data.groups : [];
  const name = data?.name || BOX_NAMES[box] || box;
  const lineCount = groups.reduce((sum, g) => sum + (g.count ?? g.entries?.length ?? 0), 0);
  const total = toNumber(data?.total);
  const final = toNumber(data?.final);

  return {
    title: `Box ${box.slice(3)} · Larkhall`,
    crumbs: [h('a', { href: link('', { run: ctx.run }) }, `Larkhall · ${ctx.runSpec?.label || ctx.run}`), h('span', null, `Box ${box.slice(3)}`)],
    node: [
      h('section', { class: 'lede' }, h('div', null,
        h('p', { class: 'eyebrow' }, `Box ${box.slice(3)} · ${name}`),
        h('h1', null, money(data?.total)),
        h('p', { class: 'standfirst' },
          final !== null && final !== total ? `Reported as ${boxValue(box, final)} (pence dropped). ` : null,
          `The sum of ${plural(lineCount, 'line')}, each opening to the file and row it came from.`))),
      groups.length > 1 ? chartFigure({
        title: 'What makes up this box',
        hint: 'click a bar to open its lines below',
        label: `Bar chart of Box ${box.slice(3)} by group: ${groups.map((g) => `${g.group ?? 'Other'} ${money(g.amount)}`).join('; ')}.`,
        size: groups.length > 5 ? 'chart-l' : 'chart-s',
        build: (t) => groupsOption(t, groups),
        onClick: (p) => openGroup(p.dataIndex),
      }) : null,
      groups.length ? groups.map((g, i) => groupBlock(g, box, i))
        : h('p', { class: 'state quiet' }, 'The API returned no lines for this box.'),
    ],
  };
}

function openGroup(index) {
  const block = document.getElementById(`g-${index}`);
  if (!block) return;
  block.open = true;
  block.scrollIntoView({ behavior: reducedMotion() ? 'auto' : 'smooth', block: 'start' });
  block.querySelector('summary')?.focus({ preventScroll: true });
}

function groupBlock(group, box, index) {
  const entries = Array.isArray(group.entries) ? group.entries : [];
  const count = group.count ?? entries.length;
  return h('details', { class: 'group', id: `g-${index}`, open: count <= OPEN_GROUP_LIMIT },
    h('summary', null, h('span', null, group.group ?? 'Other'), h('span', { class: 'count' }, plural(count, 'line')),
      h('span', { class: 'v' }, money(group.amount))),
    h('table', null,
      h('thead', null, h('tr', null, h('th', { scope: 'col' }, 'Date'), h('th', { scope: 'col' }, 'What'),
        h('th', { scope: 'col', class: 'r' }, 'Amount'), h('th', { scope: 'col' }, 'Source'))),
      h('tbody', null, entries.map((e) => h('tr', null,
        h('td', null, shortDate(e.date)),
        h('td', null, e.label, e.note ? [h('br'), h('small', null, e.note)] : null),
        h('td', { class: 'r' }, money(e.amount ?? e[box])),
        h('td', { class: 'evidence' }, sourceChips(e.sources, 6)))))));
}

// ---------- #/transactions ----------

export async function transactions(ctx) {
  const data = await api(`/api/run/${ctx.run}/transactions`);
  const rows = Array.isArray(data) ? data : (data?.transactions || []);
  const statuses = [...new Set(rows.map((r) => r.status).filter(Boolean))].sort();
  const types = [...new Set(rows.map((r) => r.type).filter(Boolean))].sort();

  const tally = h('p', { class: 'tally', role: 'status' });
  const tbody = h('tbody');
  const statusSelect = selectOf('All statuses', statuses);
  const typeSelect = selectOf('All types', types);
  const search = h('input', { type: 'search', placeholder: 'description, id or matched item' });

  const haystack = (r) => [r.description, r.transaction_id, r.matched_to, r.bank_type, r.type].join(' ').toLowerCase();

  // Filters a chart on the dashboard can hand over: ?status=unmatched and ?week=2026-10-19.
  const askedStatus = ctx.query.get('status');
  if (statuses.includes(askedStatus)) statusSelect.value = askedStatus;
  const week = ISO_DATE.test(ctx.query.get('week') || '') ? ctx.query.get('week') : null;
  const weekEnd = week ? isoPlusDays(week, WEEK_DAYS) : null;
  const inWeek = (r) => !week || (String(r.date) >= week && String(r.date) < weekEnd);

  function draw() {
    const needle = search.value.trim().toLowerCase();
    const shown = rows.filter((r) => inWeek(r) &&
      (!statusSelect.value || r.status === statusSelect.value) &&
      (!typeSelect.value || r.type === typeSelect.value) &&
      (!needle || haystack(r).includes(needle)));
    tbody.replaceChildren(...shown.map(txRow));
    if (!shown.length) tbody.append(h('tr', null, h('td', { colspan: '7' }, 'No bank lines match these filters.')));
    tally.replaceChildren(`showing ${shown.length} of ${rows.length}`);
  }
  for (const control of [statusSelect, typeSelect, search]) control.addEventListener('input', draw);
  draw();

  const matched = rows.filter((r) => r.status === 'matched').length;
  const byStatus = statuses.map((s) => `${s} ${rows.filter((r) => r.status === s).length}`).join(' · ');

  return {
    title: 'Bank reconciliation · Larkhall',
    crumbs: [h('a', { href: link('', { run: ctx.run }) }, `Larkhall · ${ctx.runSpec?.label || ctx.run}`), h('span', null, 'Bank')],
    node: [
      h('section', { class: 'lede' }, h('div', null,
        h('p', { class: 'eyebrow' }, 'Bank reconciliation'),
        h('h1', null, `${matched} of ${rows.length} matched`),
        h('p', { class: 'standfirst' }, `${plural(rows.length - matched, 'bank line')} not matched to a document. `,
          byStatus ? `By status: ${byStatus}.` : null))),
      balanceFigure(rows),
      h('form', { class: 'filters', onsubmit: (e) => e.preventDefault(), 'aria-label': 'Filter bank lines' },
        h('label', null, 'Status', statusSelect), h('label', null, 'Type', typeSelect),
        h('label', { class: 'grow' }, 'Search', search),
        week ? h('span', { class: 'chipline' }, `Week of ${shortDate(week)} · `, h('a', { href: link('transactions', { run: ctx.run }) }, 'show the whole quarter')) : null,
        tally),
      h('div', { class: 'xscroll' }, h('table', null,
        h('thead', null, h('tr', null, ['Date', 'Type', 'Description'].map((t) => h('th', { scope: 'col' }, t)),
          h('th', { scope: 'col', class: 'r' }, 'Amount'), h('th', { scope: 'col' }, 'Status'),
          h('th', { scope: 'col' }, 'Matched to'), h('th', { scope: 'col' }, 'Source'))),
        tbody)),
    ],
  };
}

function isoPlusDays(iso, days) {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** Closing balance per day (the last bank line of each day, in file order), unmatched lines marked. */
function balanceFigure(rows) {
  const closing = new Map();
  for (const r of rows) {
    const balance = toNumber(r.balance);
    if (r.date && balance !== null) closing.set(r.date, balance);
  }
  const days = [...closing.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1));
  if (days.length < 2) return null;
  const unmatched = rows.filter((r) => r.status === 'unmatched' && r.date && toNumber(r.balance) !== null);
  const low = days.reduce((min, d) => (d[1] < min[1] ? d : min));
  return chartFigure({
    title: 'Bank balance across the quarter',
    hint: unmatched.length ? `${plural(unmatched.length, 'unmatched line')} marked; click a mark to open the bank file at that row` : 'closing balance each day',
    label: `Line chart of the daily closing bank balance from ${days[0][0]} (${money(days[0][1])}) to ${days.at(-1)[0]} (${money(days.at(-1)[1])}), lowest ${money(low[1])} on ${low[0]}. ${unmatched.length} unmatched lines are marked: ${unmatched.map((r) => `${r.date} ${money(r.amount)}`).join(', ')}.`,
    build: (t) => balanceOption(t, days, unmatched),
    onClick: (p) => {
      const row = p.data?.row;
      if (!row?.source_file) return;
      const href = sourceHref({ file: row.source_file, row: row.source_row ?? undefined });
      if (!window.open(href, 'source')) location.hash = href;
    },
  });
}

function selectOf(allLabel, values) {
  return h('select', null, h('option', { value: '' }, allLabel), values.map((v) => h('option', { value: v }, v.replace(/_/g, ' '))));
}

function txRow(r) {
  const amount = toNumber(r.amount);
  const source = r.source_file ? { file: r.source_file, row: r.source_row ?? undefined } : null;
  const statusClass = r.status === 'matched' ? 'ok' : r.status === 'unmatched' ? 'bad' : '';
  return h('tr', null,
    h('td', { class: 'mono' }, r.date),
    h('td', null, String(r.type ?? '').replace(/_/g, ' '), r.bank_type ? [h('br'), h('small', null, r.bank_type)] : null),
    h('td', null, r.description, r.transaction_id ? [h('br'), h('small', { class: 'mono' }, r.transaction_id)] : null),
    h('td', { class: `r${amount !== null && amount < 0 ? ' neg' : ''}` }, money(r.amount),
      r.currency && r.currency !== 'GBP' ? ` ${r.currency}` : null),
    h('td', null, h('span', { class: `pill ${statusClass}` }, String(r.status ?? 'unknown').replace(/_/g, ' '))),
    h('td', null, r.matched_to || '—'),
    h('td', { class: 'evidence' }, source ? sourceChip(source) : null));
}

// ---------- #/source?file=... ----------

export async function sourceView(ctx) {
  const file = ctx.query.get('file');
  if (!file) {
    return { title: 'Source file', node: h('p', { class: 'state' }, 'No file was named. Open a source from an evidence chip.') };
  }
  const params = new URLSearchParams();
  for (const key of ['file', 'row', 'row_to', 'page', 'line', 'filter']) {
    if (ctx.query.get(key)) params.set(key, ctx.query.get(key));
  }
  const view = await api(`/api/source?${params}`);
  const name = String(view?.file || file);
  const raw = rawUrl(name);
  const needle = view?.needle ?? ctx.query.get('filter');

  return {
    title: name.split('/').pop(),
    crumbs: [h('a', { href: link('', { run: ctx.run }) }, 'Larkhall'), h('span', null, 'Source file')],
    after: (root) => root.querySelector('[data-hit]')?.scrollIntoView({ block: 'center' }),
    node: [
      h('section', { class: 'lede' }, h('div', null,
        h('p', { class: 'eyebrow' }, 'Untouched source file'),
        h('h1', { class: 'path' }, name),
        h('p', { class: 'standfirst' }, h('a', { href: raw, target: '_blank', rel: 'noopener noreferrer' }, 'Open the original file'),
          needle ? ` · highlighting rows matching “${needle}”` : null))),
      sourceBody(view, raw, name),
    ],
  };
}

function hitAttrs(hit) { return hit ? { class: 'hit', 'data-hit': true } : {}; }

function sourceBody(view, raw, name) {
  const lines = Array.isArray(view?.lines) ? view.lines : [];
  switch (view?.kind) {
    case 'csv':
      return h('div', { class: 'scroll', tabindex: '0', role: 'region', 'aria-label': 'File rows' }, h('table', { class: 'sheet' },
        h('thead', null, h('tr', null, h('th', { scope: 'col' }, '#'), (view.header || []).map((c) => h('th', { scope: 'col' }, c)))),
        h('tbody', null, (view.rows || []).map((r) => h('tr', hitAttrs(r.hit),
          h('td', null, r.n), (r.cells || []).map((c) => h('td', null, c)))))));
    case 'pdf':
      return h('div', { class: 'split' },
        h('ol', { class: 'lines', tabindex: '0', 'aria-label': 'Text extracted from the PDF' }, lines.map((l) =>
          h('li', hitAttrs(l.hit), h('span', null, `p${l.page ?? 1} l${l.n}`), l.text))),
        h('iframe', { title: 'Original PDF', src: raw, loading: 'lazy' }));
    case 'eml': {
      const headers = Array.isArray(view.headers) ? view.headers : Object.entries(view.headers || {});
      return [
        h('dl', { class: 'mail' }, headers.filter(([, v]) => v).map(([k, v]) => [h('dt', null, k), h('dd', null, String(v))])),
        h('pre', { class: 'body' }, view.body ?? ''),
      ];
    }
    case 'image':
      return h('img', { class: 'photo', src: raw, alt: `Photo: ${name.split('/').pop()}` });
    case 'text':
      return h('ol', { class: 'lines wide', tabindex: '0', 'aria-label': 'File lines' }, lines.map((l) =>
        h('li', hitAttrs(l.hit), h('span', null, l.n), l.text)));
    default:
      return h('p', { class: 'state quiet' }, 'No inline viewer for this file type. Use the link above.');
  }
}
