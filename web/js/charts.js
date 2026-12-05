// Charts: one ECharts theme built from the page's colour tokens, lazy mounting, and the option builders.
// Every number plotted here is passed in from an API response; nothing is made up in this file.
import { h, onLeave, money, toNumber } from './lib.js';
import { reducedMotion } from './motion.js';

const THEME_NAME = 'ledger';
const SANS = '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif';
const MONO = '"Cascadia Mono", Consolas, monospace';
const SERIF = '"Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif';
const ENTRY_MS = 1100;
const TOKEN_FALLBACK = {
  paper: '#f6f2e9', sheet: '#fdfbf7', ink: '#1f232c', 'ink-soft': '#595e6a', rule: '#d8d2c4',
  roast: '#8b5a33', 'roast-wash': '#efe0cc', risk: '#b9412f', ok: '#2f7451', amber: '#c8963b',
};

const specs = new WeakMap();
const live = new Map();

/** Hex colour tokens for the current theme, read from the --hex-* custom properties. */
export function tokens() {
  const style = getComputedStyle(document.documentElement);
  const read = (name) => style.getPropertyValue(`--hex-${name}`).trim() || TOKEN_FALLBACK[name];
  return {
    paper: read('paper'), sheet: read('sheet'), ink: read('ink'), inkSoft: read('ink-soft'), rule: read('rule'),
    roast: read('roast'), roastWash: read('roast-wash'), risk: read('risk'), ok: read('ok'), amber: read('amber'),
  };
}

function themeFrom(t) {
  const axis = {
    axisLine: { lineStyle: { color: t.ink } },
    axisTick: { lineStyle: { color: t.rule } },
    axisLabel: { color: t.inkSoft, fontFamily: MONO, fontSize: 11 },
    splitLine: { lineStyle: { color: t.rule, type: 'dashed' } },
    nameTextStyle: { color: t.inkSoft, fontFamily: SANS, fontSize: 11 },
  };
  return {
    color: [t.ink, t.roast, t.inkSoft, t.rule],
    backgroundColor: 'transparent',
    textStyle: { fontFamily: SANS, color: t.ink },
    title: { textStyle: { color: t.ink, fontFamily: MONO }, subtextStyle: { color: t.inkSoft, fontFamily: SANS } },
    categoryAxis: axis, valueAxis: axis, timeAxis: axis,
    legend: { textStyle: { color: t.inkSoft, fontFamily: SANS, fontSize: 12 }, itemWidth: 14, itemHeight: 9 },
  };
}

/** Tooltips are drawn on the canvas (richText) because the page's CSP forbids inline styles. */
function tip(t, extra) {
  return {
    renderMode: 'richText', backgroundColor: t.sheet, borderColor: t.ink, borderWidth: 1, padding: [8, 12],
    textStyle: { color: t.ink, fontFamily: SANS, fontSize: 12.5 }, ...extra,
  };
}

/**
 * A figure holding a chart. `spec.build(tokens)` returns the ECharts option; `spec.onClick(params)` is optional.
 * @param {{title: string, hint?: string, label: string, size?: string, wide?: boolean, build: Function, onClick?: Function}} spec
 */
export function chartFigure(spec, ...below) {
  const slot = h('div', { class: `chart ${spec.size || ''}`.trim(), role: 'img', 'aria-label': spec.label, 'data-chart': true });
  specs.set(slot, spec);
  return h('figure', { class: `chart-fig${spec.wide ? ' wide' : ''}` },
    h('figcaption', null, h('strong', null, spec.title), spec.hint ? h('span', null, spec.hint) : null),
    slot, below);
}

function start(slot) {
  const spec = specs.get(slot);
  if (!spec || live.has(slot)) return;
  if (!window.echarts) {
    slot.replaceChildren(h('p', { class: 'chart-note' }, 'The chart library did not load. The same figures are in the table on this page.'));
    return;
  }
  const t = tokens();
  window.echarts.registerTheme(THEME_NAME, themeFrom(t));
  const chart = window.echarts.init(slot, THEME_NAME, { renderer: 'canvas' });
  chart.setOption({
    animation: !reducedMotion(), animationDuration: ENTRY_MS, animationEasing: 'cubicOut', animationDurationUpdate: 400,
    ...spec.build(t),
  });
  if (spec.onClick) chart.on('click', spec.onClick);
  live.set(slot, chart);
}

/** Start each chart when it scrolls into view (so its entry animation is seen), keep it sized, dispose on leave. */
export function mountCharts(root) {
  const slots = [...root.querySelectorAll('[data-chart]')];
  if (!slots.length) return;
  const resizer = new ResizeObserver((entries) => {
    for (const entry of entries) live.get(entry.target)?.resize();
  });
  const lazy = 'IntersectionObserver' in window && !reducedMotion();
  const watcher = lazy ? new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      watcher.unobserve(entry.target);
      start(entry.target);
    }
  }, { rootMargin: '0px 0px -8% 0px' }) : null;
  for (const slot of slots) {
    resizer.observe(slot);
    if (watcher) watcher.observe(slot); else start(slot);
  }
  onLeave(() => {
    watcher?.disconnect();
    resizer.disconnect();
    for (const [slot, chart] of live) {
      chart.dispose();
      live.delete(slot);
    }
  });
}

/** Rebuild every live chart from the tokens of the theme now in force. */
export function rethemeCharts() {
  for (const [slot, chart] of [...live]) {
    chart.dispose();
    live.delete(slot);
    start(slot);
  }
}

const axisMoney = (v) => (Math.abs(v) >= 1000 ? `£${Math.round(v / 100) / 10}k` : `£${v}`);
const dayMonth = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });

// ---------- dashboard ----------

/** Waterfall: output VAT up, input VAT back down, what is left is Box 5. `steps` = [{name, box, start, end, amount, tone}]. */
export function vatOption(t, steps) {
  const fill = { ink: t.ink, soft: t.inkSoft, accent: t.roast };
  return {
    grid: { left: 56, right: 18, top: 34, bottom: 34 },
    tooltip: tip(t, { trigger: 'item', formatter: (p) => `${steps[p.dataIndex].name}\n${money(steps[p.dataIndex].amount)}` }),
    xAxis: { type: 'category', data: steps.map((s) => s.name), axisLabel: { fontFamily: SANS, fontSize: 12, color: t.ink, interval: 0 } },
    yAxis: { type: 'value', axisLabel: { formatter: axisMoney } },
    series: [{
      type: 'custom', cursor: 'pointer',
      data: steps.map((s, i) => [i, s.start, s.end]),
      encode: { x: 0, y: [1, 2] },
      renderItem: (params, api) => {
        const step = steps[params.dataIndex];
        const from = api.coord([api.value(0), api.value(1)]);
        const to = api.coord([api.value(0), api.value(2)]);
        const width = Math.min(120, api.size([1, 0])[0] * 0.52);
        const top = Math.min(from[1], to[1]);
        return {
          type: 'group',
          children: [
            { type: 'rect', shape: { x: from[0] - width / 2, y: top, width, height: Math.max(2, Math.abs(from[1] - to[1])) },
              style: { fill: fill[step.tone] || t.ink }, enterFrom: { style: { opacity: 0 } }, transition: ['shape'] },
            { type: 'text', style: { text: money(step.amount), x: from[0], y: top - 7, textAlign: 'center', textVerticalAlign: 'bottom',
              fill: t.ink, font: `500 12.5px ${MONO}` }, enterFrom: { style: { opacity: 0 } } },
          ],
        };
      },
    }],
  };
}

/** Weekly bank lines, matched and unmatched stacked, with the Stripe payout value as a line. */
export function activityOption(t, weeks) {
  return {
    grid: { left: 40, right: 56, top: 46, bottom: 30 },
    legend: { top: 0, left: 'center' },
    tooltip: tip(t, { trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: t.roastWash, opacity: 0.5 } } }),
    xAxis: { type: 'category', data: weeks.map((w) => dayMonth(w.week_start)) },
    yAxis: [
      { type: 'value', name: 'bank lines', minInterval: 1 },
      { type: 'value', name: 'Stripe payouts', splitLine: { show: false }, axisLabel: { formatter: axisMoney } },
    ],
    series: [
      { name: 'Matched', type: 'bar', stack: 'lines', barMaxWidth: 34, itemStyle: { color: t.ink }, data: weeks.map((w) => w.matched), cursor: 'pointer' },
      { name: 'Unmatched', type: 'bar', stack: 'lines', barMaxWidth: 34, itemStyle: { color: t.risk }, data: weeks.map((w) => w.unmatched), cursor: 'pointer' },
      { name: 'Stripe payout value', type: 'line', yAxisIndex: 1, smooth: 0.3, symbol: 'circle', symbolSize: 7,
        lineStyle: { color: t.roast, width: 2.5 }, itemStyle: { color: t.roast, borderColor: t.sheet, borderWidth: 2 },
        tooltip: { valueFormatter: (v) => money(v) }, data: weeks.map((w) => w.payout_value) },
    ],
  };
}

/** Inner ring: bank lines matched or not. Outer ring: questions by severity. Colours are semantic. */
export function statusOption(t, status, matchedPct) {
  const lineColour = { matched: t.ink, unmatched: t.risk };
  const flagColour = { high: t.risk, medium: t.amber, low: t.inkSoft };
  const ring = { type: 'pie', minAngle: 5, itemStyle: { borderColor: t.sheet, borderWidth: 2 }, cursor: 'pointer', emphasis: { scale: true, scaleSize: 5 } };
  return {
    title: {
      text: matchedPct === null ? '' : `${matchedPct}%`, subtext: matchedPct === null ? '' : 'of bank lines matched',
      left: 'center', top: '39%', textStyle: { fontSize: 24, fontWeight: 500 }, subtextStyle: { fontSize: 11.5 },
    },
    tooltip: tip(t, { trigger: 'item', formatter: (p) => `${p.seriesName}\n${p.name}: ${p.value}` }),
    series: [
      { ...ring, name: 'Bank lines', radius: ['44%', '57%'], label: { show: false },
        data: (status.transactions || []).map((s) => ({ name: s.label, value: s.count, kind: 'lines', itemStyle: { color: lineColour[String(s.label).toLowerCase()] || t.inkSoft } })) },
      { ...ring, name: 'Questions by severity', radius: ['66%', '80%'],
        label: { formatter: '{b} {c}', color: t.ink, fontFamily: SANS, fontSize: 12 }, labelLine: { length: 8, length2: 8, lineStyle: { color: t.rule } },
        data: (status.flags || []).map((s) => ({ name: s.label, value: s.count, kind: 'flags', severity: s.severity, itemStyle: { color: flagColour[s.severity] || t.inkSoft } })) },
    ],
  };
}

// ---------- box drill-down ----------

export function groupsOption(t, groups) {
  return {
    grid: { left: 8, right: 96, top: 8, bottom: 8, containLabel: true },
    tooltip: tip(t, { trigger: 'item', formatter: (p) => `${p.name}\n${money(p.value)} · ${groups[p.dataIndex].count ?? ''} lines` }),
    xAxis: { type: 'value', axisLabel: { formatter: axisMoney } },
    yAxis: { type: 'category', inverse: true, data: groups.map((g) => g.group ?? 'Other'),
      axisLabel: { fontFamily: SERIF, fontSize: 13, color: t.ink, width: 190, overflow: 'truncate' }, axisTick: { show: false } },
    series: [{
      type: 'bar', barMaxWidth: 26, cursor: 'pointer', data: groups.map((g) => toNumber(g.amount) ?? 0),
      itemStyle: { color: t.ink }, emphasis: { itemStyle: { color: t.roast } },
      label: { show: true, position: 'right', formatter: (p) => money(p.value), fontFamily: MONO, fontSize: 12, color: t.ink },
    }],
  };
}

// ---------- bank ----------

/** `days` = [[date, closing balance]], `unmatched` = bank rows with a balance. */
export function balanceOption(t, days, unmatched) {
  return {
    grid: { left: 56, right: 24, top: 40, bottom: 30 },
    legend: { top: 4, right: 0 },
    tooltip: tip(t, {
      trigger: 'item',
      formatter: (p) => (p.seriesIndex === 1
        ? `${p.data.row.date} · not matched\n${p.data.row.description}\n${money(p.data.row.amount)} · balance ${money(p.value[1])}\nClick to open the bank file at this row`
        : `${p.value[0]}\nClosing balance ${money(p.value[1])}`),
    }),
    xAxis: { type: 'time', splitLine: { show: false } },
    yAxis: { type: 'value', scale: true, axisLabel: { formatter: axisMoney } },
    series: [
      { name: 'Closing balance', type: 'line', step: 'end', symbol: 'circle', symbolSize: 4, showSymbol: false, data: days,
        lineStyle: { color: t.ink, width: 2 }, itemStyle: { color: t.ink }, areaStyle: { color: t.roastWash, opacity: 0.55 } },
      { name: 'Unmatched line', type: 'scatter', symbolSize: 17, cursor: 'pointer', zlevel: 1,
        itemStyle: { color: t.risk, borderColor: t.sheet, borderWidth: 2.5 },
        emphasis: { scale: 1.35 },
        data: unmatched.map((row) => ({ value: [row.date, toNumber(row.balance)], row })) },
    ],
  };
}

// ---------- side quest: deal ----------

/** `months` = [{label, paidOut, received, cumulative}] parsed from the API's month-by-month rows. */
export function dealOption(t, months) {
  const gbp = { valueFormatter: (v) => money(v) };
  return {
    grid: { left: 56, right: 24, top: 40, bottom: 30 },
    legend: { top: 4, right: 0 },
    tooltip: tip(t, { trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: t.roastWash, opacity: 0.5 } } }),
    xAxis: { type: 'category', data: months.map((m) => m.label) },
    yAxis: { type: 'value', axisLabel: { formatter: axisMoney } },
    series: [
      { name: 'Received', type: 'bar', barMaxWidth: 26, itemStyle: { color: t.ink }, tooltip: gbp, data: months.map((m) => m.received) },
      { name: 'Paid out', type: 'bar', barMaxWidth: 26, itemStyle: { color: t.inkSoft }, tooltip: gbp, data: months.map((m) => -m.paidOut) },
      { name: 'Cumulative cash', type: 'line', symbol: 'circle', symbolSize: 9, cursor: 'pointer', tooltip: gbp,
        lineStyle: { color: t.roast, width: 2.5 }, itemStyle: { color: t.roast, borderColor: t.sheet, borderWidth: 2 },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: t.ink, type: 'solid', width: 1 }, data: [{ yAxis: 0 }] },
        data: months.map((m) => m.cumulative) },
    ],
  };
}

/** A fold-away table with the figures a chart was drawn from. */
export function figuresTable(headers, rows) {
  return h('details', { class: 'chart-data' }, h('summary', null, 'Figures behind this chart'),
    h('table', null,
      h('thead', null, h('tr', null, headers.map((head, i) => h('th', { scope: 'col', class: i ? 'r' : null }, head)))),
      h('tbody', null, rows.map((row) => h('tr', null, row.map((cell, i) => h('td', { class: i ? 'r' : null }, cell)))))));
}
