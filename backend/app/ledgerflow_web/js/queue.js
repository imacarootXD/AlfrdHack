// Review queue: the questions the agent has not guessed, and Fiona's decisions on them.
import {
  h, api, postJson, CHOICE_WORDS, dateTime, link, sourceChip, sourceChips, isDecided, sortFlags, plural,
} from './lib.js';

const NOTE_MAX = 500;

export async function queueView(ctx) {
  const data = await api(`/api/run/${ctx.run}/flags`);
  let flags = Array.isArray(data) ? data : (data?.flags || []);

  const severities = [...new Set(flags.map((f) => f.severity).filter(Boolean))];
  const people = [...new Set(flags.map((f) => f.ask).filter(Boolean))].sort();
  const severitySelect = h('select', null, h('option', { value: '' }, 'All severities'),
    ['high', 'medium', 'low'].filter((s) => severities.includes(s)).concat(severities.filter((s) => !['high', 'medium', 'low'].includes(s)))
      .map((s) => h('option', { value: s }, s)));
  const personSelect = h('select', null, h('option', { value: '' }, 'Everyone'), people.map((p) => h('option', { value: p }, p)));
  const stateSelect = h('select', null, h('option', { value: '' }, 'Open and decided'),
    h('option', { value: 'open' }, 'Open only'), h('option', { value: 'done' }, 'Decided only'));
  const tally = h('p', { class: 'tally', role: 'status' });
  const list = h('div', { class: 'queue' });

  async function decide(flag, choice, note) {
    const updated = await postJson(`/api/run/${ctx.run}/flags/${encodeURIComponent(flag.id)}/decision`, { choice, note });
    const saved = updated?.flag || updated;
    if (!saved || saved.id !== flag.id) throw new Error('The API saved the decision but did not return the flag.');
    flags = flags.map((f) => (f.id === flag.id ? saved : f));
    draw();
    const word = choice === 'reopen' ? 'Reopened' : (CHOICE_WORDS[saved.decision?.choice] || 'Saved');
    ctx.announce(`${word}: ${saved.title}`);
    document.getElementById(`f-${saved.id}`)?.focus();
  }

  function draw() {
    const shown = sortFlags(flags).filter((f) =>
      (!severitySelect.value || f.severity === severitySelect.value) &&
      (!personSelect.value || f.ask === personSelect.value) &&
      (!stateSelect.value || (stateSelect.value === 'open') === !isDecided(f)));
    list.replaceChildren(...shown.map((f) => flagCard(f, { onDecide: decide })));
    if (!shown.length) {
      list.append(h('p', { class: 'state quiet' }, flags.length ? 'No questions match these filters.' : 'The agent raised no questions for this run.'));
    }
    const open = flags.filter((f) => !isDecided(f)).length;
    tally.replaceChildren(h('strong', null, String(open)), ` open · ${flags.length - open} decided · showing ${shown.length}`);
  }
  for (const control of [severitySelect, personSelect, stateSelect]) control.addEventListener('input', draw);
  draw();

  return {
    title: 'Review queue · Larkhall',
    crumbs: [h('a', { href: link('', { run: ctx.run }) }, `Larkhall · ${ctx.runSpec?.label || ctx.run}`), h('span', null, 'Review queue')],
    node: [
      h('section', { class: 'lede' }, h('div', null,
        h('p', { class: 'eyebrow' }, `Review desk · ${ctx.runSpec?.label || ctx.run}`),
        h('h1', null, 'Questions for a person'),
        h('p', { class: 'standfirst' }, 'The agent has not guessed any of these. Each one holds a figure out of the return until someone decides.'))),
      h('form', { class: 'filters', onsubmit: (e) => e.preventDefault(), 'aria-label': 'Filter questions' },
        h('label', null, 'Severity', severitySelect), h('label', null, 'For', personSelect),
        h('label', null, 'State', stateSelect), tally),
      list,
    ],
  };
}

/** One flag. `onDecide(flag, choice, note)` must return a promise; leave it out for a read-only card. */
export function flagCard(flag, { onDecide, extra } = {}) {
  const decided = isDecided(flag);
  const replies = Array.isArray(flag.replies) ? flag.replies : [];
  return h('article', {
    class: `flag ${flag.severity || ''}${decided ? ' done' : ''}`, id: `f-${flag.id}`, tabindex: '-1',
    'aria-label': flag.title,
  },
    h('header', null,
      h('span', { class: 'sev' }, flag.severity || 'flag'),
      h('h3', null, flag.title),
      flag.ask ? h('span', { class: 'ask' }, `for ${flag.ask}`) : null),
    flag.why ? h('p', { class: 'why' }, flag.why) : null,
    extra || null,
    h('dl', null,
      flag.rule ? [h('dt', null, 'Rule'), h('dd', null, flag.rule)] : null,
      flag.held ? [h('dt', null, 'Until decided'), h('dd', null, flag.held)] : null,
      flag.question ? [h('dt', null, 'Question'), h('dd', { class: 'question' }, flag.question)] : null,
      flag.sources?.length ? [h('dt', null, 'Evidence'), h('dd', { class: 'evidence' }, sourceChips(flag.sources))] : null),
    replies.map(replyBlock),
    onDecide ? (decided ? decidedForm(flag, onDecide) : decideForm(flag, onDecide)) : decidedLine(flag));
}

function replyBlock(reply) {
  return h('blockquote', { class: 'reply' },
    h('p', null, `“${reply.text ?? ''}”`),
    h('footer', null, [reply.who, reply.channel, dateTime(reply.when)].filter(Boolean).join(', '),
      reply.source ? [' · ', sourceChip(reply.source)] : null,
      reply.attachment_source ? [' · ', sourceChip(reply.attachment_source, `photo ${reply.attachment || ''}`.trim())] : null));
}

function decisionText(flag) {
  const d = flag.decision || {};
  return [h('strong', null, CHOICE_WORDS[d.choice] || d.choice || 'Decided'),
    d.by ? ` by ${d.by}` : '', d.at ? `, ${dateTime(d.at)}` : '', d.note ? `: “${d.note}”` : ''];
}

function decidedLine(flag) {
  return isDecided(flag) ? h('div', { class: 'decided' }, h('p', null, decisionText(flag))) : null;
}

function guarded(form, error, action) {
  return async () => {
    const buttons = [...form.querySelectorAll('button')];
    buttons.forEach((b) => { b.disabled = true; });
    error.textContent = '';
    try {
      await action();
    } catch (cause) {
      error.textContent = `Not saved: ${cause?.message || 'unknown error'}. Nothing has changed; try again.`;
      buttons.forEach((b) => { b.disabled = false; });
    }
  };
}

function decideForm(flag, onDecide) {
  const note = h('input', { name: 'note', maxlength: String(NOTE_MAX), placeholder: 'optional, saved with the decision' });
  const error = h('p', { class: 'err', role: 'alert' });
  const form = h('form', { class: 'decide', onsubmit: (e) => e.preventDefault() });
  const button = (choice, label, cls) => h('button', {
    type: 'button', class: cls, onclick: (e) => guarded(form, error, () => onDecide(flag, choice, note.value.trim()))(e),
  }, label);
  form.append(h('label', null, 'Note ', note),
    button('approve', "Approve the agent's treatment"),
    button('reject', 'Reject', 'no'),
    button('ask', `Ask ${flag.ask || 'the client'}`, 'quiet'),
    error);
  return form;
}

function decidedForm(flag, onDecide) {
  const error = h('p', { class: 'err', role: 'alert' });
  const form = h('form', { class: 'decided', onsubmit: (e) => e.preventDefault() });
  form.append(h('p', null, decisionText(flag)),
    h('button', { type: 'button', class: 'quiet', onclick: (e) => guarded(form, error, () => onDecide(flag, 'reopen', ''))(e) }, 'Reopen'),
    error);
  return form;
}

export function openSummary(flags) {
  const open = flags.filter((f) => !isDecided(f)).length;
  return `${open} of ${plural(flags.length, 'question')} open`;
}
