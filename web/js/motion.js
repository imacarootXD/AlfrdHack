// Motion and theme: scroll-tied reveal, reading-progress bar, count-up, paper/ink toggle.
// Everything here stands down when the visitor asks for reduced motion.
import { h, onLeave } from './lib.js';

const THEME_KEY = 'ledgerflow.theme';
const REVEAL_SELECTOR = ':scope > section, :scope > header, :scope > form, :scope > .group, :scope > .xscroll, :scope > figure, :scope > .charts, .queue > .flag';
const STAGGER_CAP = 8;
const SETTLE_MS = 1400;
const COUNT_MS = 1100;

export function reducedMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/** Fade and lift each block as it scrolls into view. Classes come off again once settled. */
export function reveal(root) {
  if (reducedMotion() || !('IntersectionObserver' in window)) return;
  const blocks = [...root.querySelectorAll(REVEAL_SELECTOR)].filter((el) => !el.classList.contains('meter'));
  if (!blocks.length) return;
  const observer = new IntersectionObserver((entries) => {
    let order = 0;
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const el = entry.target;
      observer.unobserve(el);
      el.style.setProperty('--i', String(Math.min(order++, STAGGER_CAP)));
      el.classList.add('in');
      window.setTimeout(() => {
        el.classList.remove('rv', 'in');
        el.style.removeProperty('--i');
      }, SETTLE_MS);
    }
  }, { rootMargin: '0px 0px -6% 0px' });
  for (const el of blocks) {
    el.classList.add('rv');
    observer.observe(el);
  }
  onLeave(() => observer.disconnect());
}

/** Count a figure up to `target`. The element already holds the final text, so no script means no lie. */
export function countUp(el, target, format) {
  if (reducedMotion() || !Number.isFinite(target)) return;
  const start = performance.now();
  let live = true;
  const finish = () => {
    if (live) el.textContent = format(target);
    live = false;
  };
  onLeave(() => { live = false; });
  function frame() {
    if (!live) return;
    const t = Math.min(1, (performance.now() - start) / COUNT_MS);
    if (t >= 1) { finish(); return; }
    el.textContent = format(target * (1 - 2 ** (-10 * t)));
    window.requestAnimationFrame(frame);
  }
  el.textContent = format(0);
  window.requestAnimationFrame(frame);
  // A background tab pauses animation frames; the true figure must still land.
  window.setTimeout(finish, COUNT_MS + 150);
}

/** A thin bar under the top edge that follows how far down the page the reader is. */
export function readingProgress() {
  const bar = h('div', { class: 'progress', 'aria-hidden': 'true' });
  document.body.prepend(bar);
  let queued = false;
  function update() {
    queued = false;
    const room = document.documentElement.scrollHeight - window.innerHeight;
    bar.style.transform = `scaleX(${room > 0 ? Math.min(1, window.scrollY / room) : 0})`;
  }
  function schedule() {
    if (queued) return;
    queued = true;
    window.requestAnimationFrame(update);
  }
  window.addEventListener('scroll', schedule, { passive: true });
  window.addEventListener('resize', schedule, { passive: true });
  return schedule;
}

export function currentTheme() {
  return document.documentElement.getAttribute('data-theme') === 'ink' ? 'ink' : 'paper';
}

/** Wire the masthead button. `onChange` runs after the theme attribute has changed. */
export function themeToggle(button, onChange) {
  if (!button) return;
  function paint() {
    const ink = currentTheme() === 'ink';
    button.setAttribute('aria-pressed', String(ink));
    button.textContent = ink ? 'Paper theme' : 'Ink theme';
  }
  button.addEventListener('click', () => {
    const next = currentTheme() === 'ink' ? 'paper' : 'ink';
    if (next === 'ink') document.documentElement.setAttribute('data-theme', 'ink');
    else document.documentElement.removeAttribute('data-theme');
    try { localStorage.setItem(THEME_KEY, next); } catch { /* private mode: lasts for this page only */ }
    paint();
    onChange?.(next);
  });
  paint();
}
