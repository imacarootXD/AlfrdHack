// The Morning Close: a spoken briefing for the run, with the transcript always on screen.
// ElevenLabs audio when the API has a key; otherwise the browser's own speech. No innerHTML.
//
// The page's CSP has no media-src, so an <audio> element may not load from the API or from a
// blob: URL. The MP3 is fetched (connect-src allows it) and played through Web Audio instead.

import { h, api, apiOptional, apiBase } from './lib.js';

const TITLE = 'The Morning Close';
const LABEL_ELEVENLABS = 'Voice: ElevenLabs';
const LABEL_BROWSER = "Voice: your browser's built-in speech — ElevenLabs key not set";
const LABEL_FALLBACK = "Voice: your browser's built-in speech — ElevenLabs audio was not available";
const LABEL_SILENT = 'Voice: not available in this browser — the transcript is below';
const SPEECH_RATE = 0.96;

function ensureStyles() {
  const href = new URL('./voice.css', import.meta.url).href;
  for (const link of document.querySelectorAll('link[rel="stylesheet"]')) {
    if (link.href === href) return;
  }
  document.head.append(h('link', { rel: 'stylesheet', href }));
}

function britishVoice() {
  const voices = window.speechSynthesis.getVoices();
  return voices.find((v) => v.lang === 'en-GB' && v.localService)
    || voices.find((v) => v.lang === 'en-GB')
    || voices.find((v) => (v.lang || '').startsWith('en'))
    || null;
}

/** Start time of each segment, in seconds, in proportion to its length in characters. */
export function segmentStarts(segments, duration) {
  const total = segments.reduce((sum, s) => sum + s.text.length + 1, 0) || 1;
  let elapsed = 0;
  return segments.map((s) => {
    const start = (elapsed / total) * duration;
    elapsed += s.text.length + 1;
    return start;
  });
}

export function mount(slot, ctx) {
  const run = ctx?.run;
  const announce = typeof ctx?.announce === 'function' ? ctx.announce : () => {};
  const canSpeak = 'speechSynthesis' in window && typeof window.SpeechSynthesisUtterance === 'function';

  const state = { segments: [], configured: false, playing: false, token: 0, audioContext: null, source: null, timers: [] };

  ensureStyles();
  const button = h('button', { type: 'button', class: 'voice-play', disabled: true, 'aria-pressed': 'false' }, 'Play');
  const provider = h('p', { class: 'voice-provider' }, 'Voice: checking…');
  const problem = h('p', { class: 'voice-error', role: 'alert', hidden: true });
  const meta = h('p', { class: 'voice-meta' });
  const transcript = h('ol', { class: 'voice-transcript', 'aria-label': 'Transcript of the briefing' });
  const player = h('section', { class: 'voice-player', 'aria-labelledby': 'voice-title' },
    h('header', { class: 'voice-head' },
      h('div', { class: 'voice-heading' },
        h('h2', { id: 'voice-title', class: 'voice-title' }, TITLE),
        provider),
      button),
    problem, transcript, meta);
  slot.classList.add('voice-slot');
  slot.replaceChildren(player);

  function showProblem(text) {
    problem.textContent = text;
    problem.hidden = !text;
  }

  function highlight(index) {
    transcript.querySelectorAll('.voice-seg').forEach((item, i) => {
      item.classList.toggle('voice-seg--on', i === index);
      if (i === index) item.setAttribute('aria-current', 'true'); else item.removeAttribute('aria-current');
    });
  }

  function setPlaying(playing) {
    state.playing = playing;
    button.textContent = playing ? 'Stop' : 'Play';
    button.setAttribute('aria-pressed', playing ? 'true' : 'false');
    player.classList.toggle('voice-player--playing', playing);
    if (!playing) highlight(-1);
  }

  function stop() {
    state.token += 1;
    state.timers.forEach((timer) => clearTimeout(timer));
    state.timers = [];
    if (state.source) {
      try { state.source.onended = null; state.source.stop(); } catch { /* already stopped */ }
      state.source = null;
    }
    if (canSpeak) window.speechSynthesis.cancel();
    setPlaying(false);
  }

  function finished(token) {
    if (token !== state.token) return;
    state.source = null;
    setPlaying(false);
    announce('The briefing has finished.');
  }

  function speakInBrowser(token) {
    if (!canSpeak) {
      setPlaying(false);
      showProblem('This browser cannot speak. The transcript below is the full briefing.');
      return;
    }
    const voice = britishVoice();
    window.speechSynthesis.cancel();
    state.segments.forEach((segment, index) => {
      const utterance = new SpeechSynthesisUtterance(segment.text);
      utterance.lang = 'en-GB';
      utterance.rate = SPEECH_RATE;
      if (voice) utterance.voice = voice;
      utterance.onstart = () => { if (token === state.token) highlight(index); };
      utterance.onerror = (event) => {
        if (token !== state.token || event.error === 'canceled' || event.error === 'interrupted') return;
        stop();
        showProblem(`The browser could not speak the briefing (${event.error || 'unknown error'}). The transcript is below.`);
      };
      if (index === state.segments.length - 1) utterance.onend = () => finished(token);
      window.speechSynthesis.speak(utterance);
    });
  }

  async function fetchAudio() {
    const response = await fetch(`${apiBase()}/api/voice/briefing/${encodeURIComponent(run)}/audio`,
      { headers: { Accept: 'audio/mpeg' } });
    if (!response.ok) {
      let detail = '';
      try { detail = (await response.json())?.detail || ''; } catch { /* not JSON */ }
      throw new Error(typeof detail === 'string' && detail ? detail : `the API answered ${response.status}`);
    }
    return response.arrayBuffer();
  }

  async function playElevenLabs(token) {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) throw new Error('this browser has no Web Audio');
    // Created inside the click, so the browser allows it to make sound after the fetch.
    state.audioContext = state.audioContext || new AudioContextClass();
    const context = state.audioContext;
    if (context.state === 'suspended') await context.resume();
    const buffer = await context.decodeAudioData(await fetchAudio());
    if (token !== state.token) return;
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);
    source.onended = () => finished(token);
    state.source = source;
    state.timers = segmentStarts(state.segments, buffer.duration).map((start, index) =>
      setTimeout(() => { if (token === state.token) highlight(index); }, start * 1000));
    source.start();
  }

  async function play() {
    stop();
    showProblem('');
    const token = state.token;
    setPlaying(true);
    announce(`${TITLE} is playing. The transcript is on screen.`);
    if (!state.configured) {
      speakInBrowser(token);
      return;
    }
    button.textContent = 'Stop (loading…)';
    try {
      await playElevenLabs(token);
      if (token === state.token && state.playing) button.textContent = 'Stop';
    } catch (error) {
      if (token !== state.token) return;
      state.timers.forEach((timer) => clearTimeout(timer));
      state.timers = [];
      provider.textContent = LABEL_FALLBACK;
      showProblem(`ElevenLabs audio failed: ${error?.message || 'unknown error'}. Reading with the browser's voice instead.`);
      button.textContent = 'Stop';
      speakInBrowser(token);
    }
  }

  function segmentItem(segment) {
    const link = segment.flag_id
      ? h('a', { class: 'voice-seg-link',
        href: `#/queue?run=${encodeURIComponent(run)}&flag=${encodeURIComponent(segment.flag_id)}` }, 'open this question')
      : null;
    return h('li', { class: 'voice-seg' }, h('span', { class: 'voice-seg-text' }, segment.text), link ? ' ' : null, link);
  }

  async function load() {
    try {
      const [status, briefing] = await Promise.all([
        apiOptional('/api/voice/status'),
        apiOptional(`/api/voice/briefing/${encodeURIComponent(run)}`),
      ]);
      if (!slot.isConnected && !player.isConnected) return;
      if (!briefing || !Array.isArray(briefing.segments)) {
        provider.textContent = 'Voice: not available';
        showProblem('The API has no spoken briefing for this run (the voice routes are not loaded).');
        return;
      }
      state.segments = briefing.segments.filter((s) => s && typeof s.text === 'string' && s.text);
      state.configured = Boolean(status?.configured);
      transcript.replaceChildren(...state.segments.map(segmentItem));
      meta.textContent = `${briefing.words} words · built from this run's figures, not written by a model · nothing is sent, paid or filed`;
      if (state.configured) provider.textContent = LABEL_ELEVENLABS;
      else provider.textContent = canSpeak ? LABEL_BROWSER : LABEL_SILENT;
      button.disabled = !(state.configured || canSpeak) || state.segments.length === 0;
    } catch (error) {
      provider.textContent = 'Voice: not available';
      showProblem(`The briefing could not be loaded: ${error?.message || 'unknown error'}`);
    }
  }

  button.addEventListener('click', () => {
    if (state.playing) {
      stop();
      announce('The briefing was stopped.');
    } else {
      play();
    }
  });

  // Leaving the dashboard stops the voice; the view that owns the slot is replaced on navigation.
  const onLeave = () => { if (!player.isConnected || state.playing) stop(); };
  window.addEventListener('hashchange', onLeave);
  window.addEventListener('pagehide', onLeave);
  if (canSpeak) window.speechSynthesis.getVoices(); // some browsers load the voice list lazily

  load();
  return {
    stop,
    destroy() {
      stop();
      window.removeEventListener('hashchange', onLeave);
      window.removeEventListener('pagehide', onLeave);
    },
  };
}

// api is imported for parity with the other views; apiOptional covers both calls here.
void api;
