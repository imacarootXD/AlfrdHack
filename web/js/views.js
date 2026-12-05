// Dashboard, box drill-down, bank reconciliation and source viewer.
import {
  h, api, BOX_NAMES, money, boxValue, shortDate, plural, link, sourceChip, sourceChips,
  rawUrl, isDecided, toNumber,
} from './lib.js';

const OPEN_GROUP_LIMIT = 40;

function flagList(data) { return Array.isArray(data) ? data : (data?.flags || []); }

// ---------- #/ dashboard ----------

export async function dashboard(ctx) {
  const [ret, flagData] = await Promise.all([
    api(`/api/run/${ctx.run}/return`),
    api(`/api/run/${ctx.run}/flags`),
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

  return {
    title: `Larkhall · ${spec.label || ctx.run}`,
    node: [
      h('section', { class: 'lede', 'aria-labelledby': 'h-client' },
        h('div', null,
          h('p', { class: 'eyebrow' }, `VAT return ${spec.period || ''} · Larkhall Coffee Roasters Ltd · invoice basis`),
          h('h1', { id: 'h-client' }, 'Larkhall Coffee Roasters'),
          standfirst),
        runNav),
      h('section', { class: 'return', 'aria-labelledby': 'h-return' },
        h('h2', { id: 'h-return' }, 'The return ', h('small', null, 'click a box to open the lines behind it')),
        boxRow,
        h('p', { class: 'fine' }, 'Boxes 2, 8 and 9 are nil (no EU goods under the Northern Ireland protocol). Box 3 = Box 1. Boxes 6 and 7 are whole pounds with pence dropped.'),
        selftest ? selftestTable(selftest, spec.period) : null,
        notes.length ? h('ul', { class: 'notes' }, notes.map((n) => h('li', null, typeof n === 'string' ? n : JSON.stringify(n)))) : null),
    ],
  };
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
      groups.length ? groups.map((g) => groupBlock(g, box))
        : h('p', { class: 'state quiet' }, 'The API returned no lines for this box.'),
    ],
  };
}

function groupBlock(group, box) {
  const entries = Array.isArray(group.entries) ? group.entries : [];
  const count = group.count ?? entries.length;
  return h('details', { class: 'group', open: count <= OPEN_GROUP_LIMIT },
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

  function draw() {
    const needle = search.value.trim().toLowerCase();
    const shown = rows.filter((r) =>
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
      h('form', { class: 'filters', onsubmit: (e) => e.preventDefault(), 'aria-label': 'Filter bank lines' },
        h('label', null, 'Status', statusSelect), h('label', null, 'Type', typeSelect),
        h('label', { class: 'grow' }, 'Search', search), tally),
      h('div', { class: 'xscroll' }, h('table', null,
        h('thead', null, h('tr', null, ['Date', 'Type', 'Description'].map((t) => h('th', { scope: 'col' }, t)),
          h('th', { scope: 'col', class: 'r' }, 'Amount'), h('th', { scope: 'col' }, 'Status'),
          h('th', { scope: 'col' }, 'Matched to'), h('th', { scope: 'col' }, 'Source'))),
        tbody)),
    ],
  };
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
