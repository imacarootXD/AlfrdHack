// Quarterly report (printable) and the AI agent panel.
import {
  h, api, apiOptional, postJson, BOX_NAMES, CHOICE_WORDS, boxValue, shortDate, dateTime, link,
  isDecided, sortFlags, renderValue, plural,
} from './lib.js';
import { flagCard } from './queue.js';

const REPORT_BOXES = ['box1', 'box2', 'box3', 'box4', 'box5', 'box6', 'box7', 'box8', 'box9'];

// ---------- #/report ----------

export async function reportView(ctx) {
  const base = `/api/run/${ctx.run}`;
  const [ret, flagData, history, messageData] = await Promise.all([
    api(`${base}/return`), api(`${base}/flags`), apiOptional(`${base}/history`), apiOptional(`${base}/message`),
  ]);
  const flags = sortFlags(Array.isArray(flagData) ? flagData : (flagData?.flags || []));
  const open = flags.filter((f) => !isDecided(f));
  const decided = flags.filter(isDecided);
  const held = open.filter((f) => f.held);
  const boxes = ret?.boxes || {};
  const obligation = ret?.obligation || {};
  const due = obligation.due ?? ret?.due;
  const spec = ctx.runSpec || {};
  const message = typeof messageData === 'string' ? messageData : messageData?.message;
  const trail = Array.isArray(history) ? history : (history?.history || history?.entries || null);
  const titles = new Map(flags.map((f) => [f.id, f.title]));

  return {
    title: `Quarterly report · Larkhall · ${spec.label || ctx.run}`,
    crumbs: [h('a', { href: link('', { run: ctx.run }) }, `Larkhall · ${spec.label || ctx.run}`), h('span', null, 'Report')],
    node: [
      h('div', { class: 'toolbar no-print' },
        h('button', { type: 'button', onclick: () => window.print() }, 'Print this report'),
        h('span', { class: 'fine' }, 'Built now from the API; decisions made in the review queue appear here on reload.')),
      h('article', { class: 'report' },
        h('p', { class: 'eyebrow' }, `Keane & Keith · VAT return ${spec.period || ''} · ${open.length ? 'draft, questions open' : 'all questions decided'}`),
        h('h1', null, 'Larkhall Coffee Roasters'),
        h('p', { class: 'standfirst' }, `${spec.label || ctx.run}. `,
          obligation.status === 'F' ? `Filed ${shortDate(obligation.received)}. ` : due ? `Due to HMRC by ${shortDate(due)}. ` : '',
          `${open.length} of ${plural(flags.length, 'question')} still open.`),

        h('h2', null, 'The return'),
        h('table', null,
          h('thead', null, h('tr', null, h('th', { scope: 'col' }, 'Box'), h('th', { scope: 'col' }, 'What'), h('th', { scope: 'col', class: 'r' }, 'Amount'))),
          h('tbody', null, REPORT_BOXES.filter((b) => boxes[b] !== undefined).map((b) => h('tr', null,
            h('td', null, b.slice(3)),
            h('td', null, b === 'box5' ? `${BOX_NAMES[b]} (${boxes.box5_direction ?? ret?.direction ?? 'net'})` : BOX_NAMES[b]),
            h('td', { class: 'r' }, boxValue(b, boxes[b])))))),

        h('h2', null, `Held pending decisions (${held.length})`),
        held.length ? h('ul', { class: 'plain' }, held.map((f) => h('li', null, h('strong', null, f.title), ': ', f.held)))
          : h('p', { class: 'fine' }, 'Nothing is being held out of the return.'),

        h('h2', null, `Decisions taken (${decided.length})`),
        decided.length ? h('table', null,
          h('thead', null, h('tr', null, ['Question', 'Decision', 'By', 'When', 'Note'].map((t) => h('th', { scope: 'col' }, t)))),
          h('tbody', null, decided.map((f) => h('tr', null,
            h('td', null, f.title), h('td', null, CHOICE_WORDS[f.decision.choice] || f.decision.choice),
            h('td', null, f.decision.by || '—'), h('td', null, dateTime(f.decision.at) || '—'), h('td', null, f.decision.note || '—')))))
          : h('p', { class: 'fine' }, 'No decisions have been recorded yet.'),

        h('h2', null, 'Audit trail'),
        trail === null ? h('p', { class: 'fine' }, 'This API does not serve an audit trail (/history did not answer).')
          : trail.length ? h('ul', { class: 'plain' }, trail.map((entry) => h('li', null, historyLine(entry, titles))))
          : h('p', { class: 'fine' }, 'The audit trail is empty.'),

        h('h2', null, `Open questions (${open.length})`),
        open.length ? h('ol', { class: 'plain' }, open.map((f) => h('li', null,
          h('strong', null, f.title), f.ask ? ` (for ${f.ask}, ${f.severity || 'unrated'})` : '', f.question ? [h('br'), f.question] : null)))
          : h('p', { class: 'fine' }, 'None.'),

        message ? h('section', { class: 'message' },
          h('h2', null, 'Message to the client ', h('small', null, 'drafted from the open questions; not sent')),
          h('pre', null, message)) : null,

        h('p', { class: 'fine' }, `Printed ${dateTime(new Date().toISOString())}. Figures computed by the LedgerFlow agent from the client's raw files; synthetic data (Alfrd, CC BY 4.0).`)),
    ],
  };
}

const HISTORY_KNOWN = ['at', 'when', 'timestamp', 'by', 'who', 'choice', 'action', 'event', 'flag_id', 'id', 'title', 'note', 'run'];

function historyLine(entry, titles) {
  if (entry === null || typeof entry !== 'object') return String(entry);
  const when = entry.at ?? entry.when ?? entry.timestamp;
  const who = entry.by ?? entry.who;
  const action = entry.choice ?? entry.action ?? entry.event;
  const title = entry.title ?? titles.get(entry.flag_id ?? entry.id) ?? entry.flag_id;
  const rest = Object.fromEntries(Object.entries(entry).filter(([k, v]) => !HISTORY_KNOWN.includes(k) && v !== null && v !== ''));
  return [
    [dateTime(when), who, action === 'reopen' ? 'Reopened' : (CHOICE_WORDS[action] || action)].filter(Boolean).join(' · '),
    title ? ['. ', h('strong', null, String(title))] : null,
    entry.note ? `: “${entry.note}”` : null,
    Object.keys(rest).length ? renderValue(rest) : null,
  ];
}

// ---------- #/agent ----------

export async function agentView(ctx) {
  const status = await apiOptional('/api/agent/status');
  if (status === null) {
    return { title: 'AI agent', node: h('p', { class: 'state quiet' }, 'This API does not expose the AI agent endpoints (/api/agent/status did not answer), so there is nothing to show here.') };
  }
  const memory = await apiOptional('/api/agent/memory/larkhall').catch(() => null);
  const result = h('div', { 'aria-live': 'polite' });
  const error = h('p', { class: 'err', role: 'alert' });
  const runButton = h('button', { type: 'button', onclick: runAgent }, `Run the agent on ${ctx.runSpec?.label || ctx.run}`);

  async function runAgent() {
    runButton.disabled = true;
    error.textContent = '';
    result.replaceChildren(h('p', { class: 'state quiet' }, 'The agent is reading the folders…'));
    try {
      const out = await postJson(`/api/agent/run/${ctx.run}`, {});
      result.replaceChildren(...agentResult(out));
      ctx.announce('The agent run finished.');
    } catch (cause) {
      result.replaceChildren();
      error.textContent = `The agent run failed: ${cause?.message || 'unknown error'}`;
    } finally {
      runButton.disabled = false;
    }
  }

  return {
    title: 'AI agent · Larkhall',
    crumbs: [h('a', { href: link('', { run: ctx.run }) }, `Larkhall · ${ctx.runSpec?.label || ctx.run}`), h('span', null, 'AI agent')],
    node: [
      h('section', { class: 'lede' }, h('div', null,
        h('p', { class: 'eyebrow' }, 'AI agent'),
        h('h1', null, 'What the agent did'),
        h('p', { class: 'standfirst' }, 'The agent sorts new files, ranks the questions and explains them. It never decides one; that stays with Fiona.'))),
      h('h2', null, 'Status'),
      statusBlock(status),
      h('div', { class: 'toolbar' }, runButton), error, result,
      h('h2', null, 'Remembered about Larkhall ', h('small', null, 'facts carried between runs')),
      memory === null ? h('p', { class: 'fine' }, 'The memory endpoint did not answer.') : memoryBlock(memory),
    ],
  };
}

function onOff(value) {
  if (value === true) return 'on';
  if (value === false || value === null || value === undefined) return 'off';
  if (typeof value === 'object' && 'enabled' in value) {
    return `${value.enabled ? 'on' : 'off'}${value.project ? ` (project ${value.project})` : ''}`;
  }
  return typeof value === 'object' ? renderValue(value) : String(value);
}

function memoryBlock(memory) {
  if (!memory || typeof memory !== 'object' || Array.isArray(memory)) return renderValue(memory);
  const facts = Array.isArray(memory.facts) ? memory.facts : [];
  const episodes = Array.isArray(memory.episodes) ? memory.episodes : null;
  return [
    h('h3', null, `Facts (${facts.length})`),
    facts.length ? h('ul', { class: 'plain' }, facts.map((f) => h('li', null, f && typeof f === 'object' && f.statement
      ? [f.statement, h('br'), h('small', { class: 'fine' }, [f.kind, f.decided_at ? dateTime(f.decided_at) : null,
        f.times_decided ? `decided ${f.times_decided}x` : null].filter(Boolean).join(' · '))]
      : renderValue(f))))
      : h('p', { class: 'fine' }, 'No client facts have been learned yet.'),
    episodes ? [
      h('h3', null, `Past decisions it can draw on (${episodes.length})`),
      episodes.length ? h('ul', { class: 'plain' }, episodes.map((e) => h('li', null,
        [dateTime(e.time ?? e.at), e.by, CHOICE_WORDS[e.choice] || e.choice, e.run_key].filter(Boolean).join(' · '),
        e.title ? ['. ', h('strong', null, e.title)] : null, e.note ? `: “${e.note}”` : null)))
        : h('p', { class: 'fine' }, 'None yet.'),
    ] : null,
  ];
}

function statusBlock(status) {
  const known = ['mode', 'tracing'];
  const rest = Object.entries(status || {}).filter(([k]) => !known.includes(k));
  return h('dl', { class: 'kv' },
    h('dt', null, 'Mode'), h('dd', null, modeWords(status?.mode ?? (status?.llm ? 'llm' : undefined))),
    h('dt', null, 'Tracing'), h('dd', null, onOff(status?.tracing)),
    rest.map(([k, v]) => [h('dt', null, k.replace(/_/g, ' ')), h('dd', null, renderValue(v))]));
}

function modeWords(mode) {
  if (mode === undefined || mode === null) return 'not reported';
  const text = String(mode);
  if (/llm/i.test(text)) return `${text} (a language model writes the explanations)`;
  if (/rule/i.test(text)) return `${text} (fixed rules only, no language model)`;
  return text;
}

function agentResult(out) {
  const files = Array.isArray(out?.new_files) ? out.new_files : [];
  const queue = Array.isArray(out?.queue) ? out.queue : [];
  return [
    h('h2', null, 'This run'),
    h('dl', { class: 'kv' },
      h('dt', null, 'Mode'), h('dd', null, modeWords(out?.mode)),
      h('dt', null, 'Tracing'), h('dd', null, onOff(out?.tracing)),
      out?.thread_id ? [h('dt', null, 'Thread'), h('dd', { class: 'mono' }, out.thread_id)] : null),
    h('h2', null, `New files detected (${files.length})`),
    files.length ? h('div', { class: 'xscroll' }, h('table', null,
      h('thead', null, h('tr', null, h('th', { scope: 'col' }, 'File'), h('th', { scope: 'col' }, 'Read as'))),
      h('tbody', null, files.map((f) => h('tr', null,
        h('td', { class: 'mono' }, typeof f === 'string' ? f : (f.file ?? f.path ?? '—'), f?.changed ? ' (changed)' : null),
        h('td', null, typeof f === 'string' ? '—' : (f.class ?? f.classification ?? f.kind ?? '—')))))))
      : h('p', { class: 'fine' }, 'No new files in this run.'),
    h('h2', null, `Prioritised queue (${queue.length}) `, h('small', null, 'decide these in the review queue')),
    queue.length ? queue.map((f) => flagCard(f, { extra: agentNotes(f) })) : h('p', { class: 'fine' }, 'The agent returned an empty queue.'),
  ];
}

function agentNotes(flag) {
  const part = (label, value) => (value === null || value === undefined || value === '' ? null
    : h('div', { class: 'agentnote' }, h('strong', null, label), typeof value === 'object' ? renderValue(value) : String(value)));
  const priority = flag.priority;
  const explanation = flag.explanation;
  return [
    part('Priority', priority && typeof priority === 'object' && priority.score !== undefined
      ? `${priority.score}${Object.entries(priority).filter(([k, v]) => k !== 'score' && typeof v === 'number').map(([k, v]) => ` · ${k} ${v}`).join('')}`
      : priority),
    part(`Agent explanation${explanation?.mode ? ` (${explanation.mode})` : ''}`,
      explanation && typeof explanation === 'object' && explanation.explanation ? explanation.explanation : explanation),
    part('Next action', explanation?.next_action),
    part('Suggested from memory', flag.suggestion),
  ];
}


