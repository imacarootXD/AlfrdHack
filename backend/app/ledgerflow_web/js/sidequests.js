// Side quests: one screen for every trust scenario the API exposes under /api/sidequests.
// Each quest answers in the same shape, so nothing here is specific to one scenario.
import { h, api, apiOptional, link, sourceChips } from './lib.js';

function questRow(row) {
  const chips = sourceChips(row.sources, 6);
  return h('tr', null,
    h('th', { scope: 'row' }, row.label || ''),
    h('td', null, row.value || '', row.note ? h('small', { class: 'quest-note' }, row.note) : null),
    h('td', { class: 'evidence' }, chips.length ? chips : h('span', null, 'no file cited')));
}

function questSection(section) {
  return h('section', { class: 'quest-section' },
    h('h3', null, section.heading || ''),
    h('table', { class: 'quest-table' },
      h('thead', null, h('tr', null, h('th', { scope: 'col' }, 'Check'), h('th', { scope: 'col' }, 'What the files show'), h('th', { scope: 'col' }, 'Open the evidence'))),
      h('tbody', null, (section.rows || []).map(questRow))));
}

function questBody(quest) {
  const questions = quest.questions || [];
  const assumptions = quest.assumptions || [];
  return [
    h('article', { class: 'flag high' },
      h('header', null, h('span', { class: 'sev' }, 'On hold'), h('h3', null, quest.verdict || ''), h('span', { class: 'ask' }, 'a person decides')),
      h('dl', null, h('dt', null, 'Until decided'), h('dd', null, quest.held || 'Nothing is acted on.'))),
    (quest.sections || []).map(questSection),
    questions.length ? h('section', { class: 'quest-section' }, h('h3', null, 'Questions for a person'),
      h('ul', { class: 'plain' }, questions.map((q) => h('li', null, h('strong', null, `${q.ask}: `), h('span', { class: 'question' }, q.question))))) : null,
    assumptions.length ? h('section', { class: 'quest-section' }, h('h3', null, 'Assumptions, stated'),
      h('ul', { class: 'notes' }, assumptions.map((a) => h('li', null, a)))) : null,
  ];
}

export async function sidequestsView(ctx) {
  const list = await apiOptional('/api/sidequests');
  if (!Array.isArray(list) || !list.length) {
    return { title: 'Side quests', node: h('p', { class: 'state quiet' }, 'This API does not expose any side quests (/api/sidequests did not answer), so there is nothing to show here.') };
  }
  const chosen = list.find((q) => q.id === ctx.parts[1]) || list[0];
  const quest = await api(`/api/sidequests/${chosen.id}`);
  const tabs = h('nav', { class: 'quest-tabs', 'aria-label': 'Side quests' }, list.map((q) =>
    h('a', { href: link(`sidequests/${q.id}`, { run: ctx.run }), ...(q.id === chosen.id ? { 'aria-current': 'page' } : {}) }, q.title)));
  return {
    title: quest.title || chosen.title,
    crumbs: [h('a', { href: link('', { run: ctx.run }) }, 'Return'), h('span', null, 'Side quests'), h('span', null, chosen.title)],
    node: [
      h('header', { class: 'lede' }, h('div', null,
        h('p', { class: 'eyebrow' }, 'Trust checks · computed from the files, no model'),
        h('h1', null, quest.title || chosen.title),
        h('p', { class: 'standfirst' }, 'Every row opens the file it came from. Nothing here is sent, paid or posted.'))),
      tabs,
      questBody(quest),
    ],
  };
}
