// Plays a finished encode where you are. The server copies its picture packets into pieces the browser reads (docs/api.md);
// what is on screen is the encode itself, and when it is not, the line under the picture says why.
import { h, num, clock, heat, state, notice } from './ui.js';
import { get, id, stars } from './api.js';
import { ribbon, near, words16, weakOf, WEAK } from './ribbon.js';
import { LANGS } from './sheet/nou.js';

const AHEAD = 20, BEHIND = 10;                              // seconds kept in memory after and before the one on screen
const FORMAT = { hevc: 'HEVC', h264: 'H.264', av1: 'AV1' };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const label = t => t.name || [LANGS.find(l => l[0] === t.language)?.[1] ?? t.language ?? 'Sense idioma', t.codec.toUpperCase(), t.channels ? `${t.channels} canals` : ''].filter(Boolean).join(' ');

const PATH = { play: 'M4 2.5v11l9-5.5z', pause: 'M4 2.5h3v11H4zM9 2.5h3v11H9z', back: 'M10.2 2.6l1.5 1.5L7.800 8l3.9 3.9-1.500 1.500L4.8 8z', next: 'M5.8 2.6L4.3 4.1 8.2 8l-3.9 3.9 1.500 1.500L11.200 8z', sound: 'M2 6h3l4-3.5v11L5 10H2zM11 5a4 4 0 010 6v-1.4a2.6 2.6 0 000-3.2z', mute: 'M2 6h3l4-3.5v11L5 10H2zM10.5 6.5l1-1 3 3.5-1 1zM13.500 5.5l1 1-3 3.5-1-1z', full: 'M2 2h5v2H4v3H2zM9 2h5v5h-2V4H9zM2 9h2v3h3v2H2zM12 9h2v5H9v-2h3z' };
const icon = k => h('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, h('path', { d: PATH[k], fill: 'currentColor' }));
const tool = (k, text, onclick) => h('button.tool', { 'aria-label': text, title: text, onclick }, icon(k));

export class Player {
  constructor(el, app) {
    this.el = el; this.app = app; this.turn = 0; new ResizeObserver(() => { if (!el.hidden) { this.about(); this.draw(); } }).observe(el);
    this.seen = new ResizeObserver(() => this.about());
    // after a click on a button the keys are for the film again: Space must not press it once more
    el.addEventListener('click', e => { if (e.detail && e.target.closest('.tool')) this.video?.focus({ preventScroll: true }); });
    const wake = () => { el.classList.remove('idle'); clearTimeout(this.rest); if (document.fullscreenElement === el) this.rest = setTimeout(() => !this.video?.paused && el.classList.add('idle'), 2500); };   // on the whole screen the bars go away while nobody moves
    for (const t of ['pointermove', 'keydown', 'focusin']) el.addEventListener(t, wake); document.addEventListener('fullscreenchange', wake);
  }
  close() {
    this.turn++; this.key = null; if (document.fullscreenElement === this.el) document.exitFullscreen(); this.raw = this.weak = this.entry = null; this.net?.abort(); if (this.url) URL.revokeObjectURL(this.url); this.url = null; clearTimeout(this.later);
    if (this.video) { this.video.onerror = null; this.video.removeAttribute('src'); this.video.load(); this.video = null; } this.seen.disconnect(); this.el.hidden = true; this.el.replaceChildren();
  }

  async show(title, ep, at) {
    const key = [title.id, ep, at].join('|'); if (key === this.key) return void this.quality(title.id, ep); this.close(); this.key = key;
    this.query = ep ? `ep=${id(ep)}` : ''; this.path = `/titles/${id(title.id)}/play`; this.said = ''; this.forced = this.broken = false;
    const video = this.video = h('video', { tabindex: 0, 'aria-label': `Vídeo de ${ep ?? title.name}` }), pick = h('div.picks');
    this.info = null; this.line = h('div.seen', { role: 'status' }, h('p.muted', 'Obrint el vídeo.')); this.where = h('p.where'); this.tip = h('span.tip', { hidden: true });
    this.ribbon = h('canvas', { 'aria-hidden': 'true' }); this.seek = h('input', { type: 'range', min: 0, max: 1, step: 'any', value: 0, 'aria-label': 'Moment del vídeo', oninput: () => { video.currentTime = +this.seek.value; }, onclick: e => { const x = e.clientX - this.ribbon.getBoundingClientRect().left, m = e.detail && this.near(x), s = e.detail && this.shotAt(x); if (m) video.currentTime = Math.max(0, m.t - 1); else if (s != null) video.currentTime = s; } });
    this.playing = tool('play', 'Reprodueix (Espai)', () => this.toggle()); this.sound = tool('sound', 'Sense so (M)', () => { video.muted = !video.muted; });
    const track = h('div.timeline', this.ribbon, h('div.ref', { hidden: true }, [95, WEAK, 80].map(v => h('b', v === 95 ? 'VMAF 95' : String(v)))), h('span.none', { hidden: true }, title.hdr4k ? 'Sense VMAF: és 4K HDR i es jutja pels crops' : 'Sense VMAF mesurat'), this.shots = h('div.shots', { 'aria-hidden': 'true' }), this.seek, this.tip), volume = h('input.volume', { type: 'range', min: 0, max: 1, step: .05, value: 1, 'aria-label': 'Volum', oninput: e => { video.volume = +e.target.value; video.muted = false; } });
    track.onpointermove = track.onpointerdown = e => this.hover(e); track.onpointerleave = () => { this.tip.hidden = true; };
    this.frames = h('span'); this.count = h('span'); const pair = (name, back, text, next) => h('div.pair', { role: 'group', 'aria-label': name }, back, text, next);
    this.weakBox = pair('Escenes fluixes', tool('back', 'Escena fluixa anterior ([)', () => this.jump(-1)), this.count, tool('next', 'Escena fluixa següent (])', () => this.jump(1))); this.weakBox.hidden = true;
    const bar = h('div.transport', this.playing, this.where, this.weakBox, pair('Frame', tool('back', 'Frame anterior (,)', () => this.step(-1)), this.frames, tool('next', 'Frame següent (.)', () => this.step(1))), this.sound, volume, tool('full', 'Pantalla completa (F)', () => this.full()));
    this.el.replaceChildren(h('header', h('h2', title.name, ep ? h('small', ep) : null), this.badge = h('span.badge', { hidden: true }, state('warn', 'Vídeo convertit')), pick, this.crops = h('a.btn', { hidden: true }, 'Compara amb la font'), h('button.btn', { 'aria-label': 'Tecles', title: 'Tecles (?)', onclick: () => this.app.help() }, '?'), h('button.btn', { onclick: () => this.app.up() }, 'Tanca')), h('div.screen', video), h('footer', track, bar, this.line));
    this.seen.observe(video); this.el.hidden = false; this.el.tabIndex = -1; this.el.focus({ preventScroll: true });
    video.onseeking = () => { clearTimeout(this.later); if (this.sb && !this.has(video.currentTime)) this.later = setTimeout(() => this.pull(video.currentTime), 150); };
    video.onwaiting = () => { this.busy(true); this.nudge(); }; video.oncanplay = video.onplaying = () => this.busy(false); video.onseeked = video.ontimeupdate = () => this.spot(); video.onloadedmetadata = () => this.about();
    video.onplay = video.onpause = () => { this.playing.replaceChildren(icon(video.paused ? 'play' : 'pause')); this.playing.setAttribute('aria-label', video.paused ? 'Reprodueix' : 'Atura'); this.playing.title = `${video.paused ? 'Reprodueix' : 'Atura'} (Espai)`; };
    video.onvolumechange = () => { this.sound.replaceChildren(icon(video.muted || !video.volume ? 'mute' : 'sound')); this.sound.setAttribute('aria-pressed', String(video.muted)); volume.value = video.muted ? 0 : video.volume; };
    video.onclick = () => this.toggle(); video.ondblclick = () => this.full(); this.busy(true);
    try {
      const info = await get(this.path + (this.query && '?' + this.query)); if (this.key !== key) return; this.info = info; this.el.querySelector('.none').hidden = !!this.app.entry(title.id, ep); this.el.classList.toggle('bare', !this.app.entry(title.id, ep)); this.seek.max = info.duration; this.quality(title.id, ep); this.draw();
      this.audio = (info.audio.find(t => t.default) ?? info.audio[0])?.index;
      pick.replaceChildren(...[info.audio.length > 1 ? h('label', h('span', 'Àudio'), h('select', { onchange: e => { this.audio = +e.target.value; this.pull(video.currentTime); } }, info.audio.map(t => h('option', { value: t.index, selected: t.index === this.audio }, label(t))))) : null, this.subtitles()].filter(Boolean));
      for (const s of pick.querySelectorAll('select')) { let mouse = false; s.onpointerdown = () => { mouse = true; }; s.onkeydown = () => { mouse = false; }; s.addEventListener('change', () => mouse && video.focus({ preventScroll: true })); }      // chosen with the mouse: the keys go back to the film
      this.open(at);
    } catch (e) { if (this.key === key) this.fail(e.message, () => { this.key = null; this.show(title, ep, at); }); }
  }
  toggle() { const v = this.video; v.paused ? v.play().catch(() => {}) : v.pause(); }
  full() { document.fullscreenElement ? document.exitFullscreen() : this.el.requestFullscreen().catch(() => {}); }        // the whole player, so that what it says of the picture stays in sight
  busy(on) { this.el.classList.toggle('loading', on); }

  /** The VMAF of its frames, if it was measured: the time bar shows where it is weak. The sky may come later than the film. */
  async quality(title, ep) {
    const e = this.app.entry(title, ep), key = this.key; if (!e || this.entry || !this.info) return; this.entry = e;
    try {
      const raw = await stars(e.url); if (this.key !== key) return; this.raw = words16(raw); this.el.querySelector('.none').hidden = true; this.el.querySelector('.ref').hidden = false; this.el.classList.remove('bare'); this.draw();
      const list = await weakOf(e.id); if (this.key !== key) return;
      this.weak = list.filter(m => m.t < this.info.duration); this.weakBox.hidden = !this.weak.length; this.draw(); this.about(); this.spot();
    } catch { if (this.key === key && !this.raw) { const n = this.el.querySelector('.none'); n.textContent = 'No s’ha pogut llegir el VMAF'; n.hidden = false; } }
  }
  draw() {
    const c = this.ribbon; if (!c || !this.info || !c.clientWidth) return; const r = ribbon(c, this.raw, this.entry?.fps, this.info.duration, this.weak ?? [], 18);
    this.bins = r?.bins; if (r) [95, WEAK, 80].forEach((v, i) => { this.el.querySelector('.ref').children[i].style.top = r.at(v) + 'px'; });
  }
  shotAt(x) { const w = this.ribbon.clientWidth, D = this.info.duration; return this.shot?.find(t => Math.abs(t / D * w - x) < 6); }
  near(x) { return near(this.weak, this.info.duration, this.ribbon.clientWidth, x); }
  hover(e) {
    const r = this.ribbon.getBoundingClientRect(), D = this.info?.duration; if (!D) return; const x = Math.min(r.width, Math.max(0, e.clientX - r.left)), m = this.near(x), s = m ? null : this.shotAt(x), t = m ? m.t : s ?? x / r.width * D, v = m ? m.vmaf : this.raw && this.bins?.[Math.min(this.bins.length - 1, Math.floor(x * devicePixelRatio))], at = t / D * r.width;
    this.tip.hidden = false; this.tip.textContent = `${clock(t)}${s == null ? '' : '. D’aquí hi ha un crop'}${v == null ? '' : m ? `. Escena fluixa: VMAF ${num(v, 1)} al pitjor frame` : `. VMAF ${num(v, 1)} al pitjor frame`}`; { const w = this.tip.offsetWidth / 2; this.tip.style.left = Math.min(r.width - w, Math.max(w, at)) + 'px'; } this.tip.parentNode.style.setProperty('--over', at + 'px');
  }
  /** To the weak moment before or after this one, a second early so that it is seen coming. */
  jump(d) {
    const l = this.weak; if (!l?.length) return; const t = this.video.currentTime, at = m => Math.max(0, m.t - 1), i = d > 0 ? l.findIndex(m => at(m) > t + .05) : l.findLastIndex(m => at(m) < t - 1.5);
    this.video.currentTime = at(l[i < 0 ? (d > 0 ? 0 : l.length - 1) : i]);
  }

  fail(text, again) {
    this.busy(false); this.turn++; this.net?.abort(); this.said = ''; this.broken = true;
    this.line.replaceChildren(h('p', state('bad', text)), ...(again ? [h('button.quiet', { onclick: () => { this.video.focus({ preventScroll: true }); again(); } }, 'Torna-ho a provar')] : []));
  }

  subtitles() {
    const all = this.info.subs, first = all.find(t => t.default && t.text); if (!all.length) return null;
    const el = h('select', { onchange: () => this.caption(+el.value) }, h('option', { value: -1 }, 'Cap'), all.map(t => h('option', { value: t.index, disabled: !t.text, selected: t === first }, label(t) + (t.text ? '' : ', són imatges'))));
    if (first) this.caption(first.index); return h('label', h('span', 'Subtítols'), el);
  }
  async caption(index) {
    const video = this.video; video.replaceChildren(); this.sub = index; this.about(); if (index < 0) return; this.reading = true; this.about();
    try {
      const { vtt } = await get(`${this.path}/subs?n=${index}${this.query && '&' + this.query}`); if (this.video !== video || this.sub !== index) return;
      const url = URL.createObjectURL(new Blob([vtt], { type: 'text/vtt' })), track = h('track', { kind: 'subtitles', label: 'Subtítols', src: url, default: true }); track.onload = track.onerror = () => URL.revokeObjectURL(url);
      video.replaceChildren(track); track.track.mode = 'showing';
    } catch (e) { if (this.video === video) notice(e.message); } finally { if (this.video === video && this.sub === index) { this.reading = false; this.about(); } }
  }

  /** As it is if this browser can decode it; converted if not. */
  open(at) {
    this.turn++; this.net?.abort(); this.broken = false; const { codec, audio, duration } = this.info, type = c => `video/mp4; codecs="${c}${audio.length ? ',flac' : ''}"`;
    if (!window.MediaSource) return this.fail('Aquest navegador no pot reproduir vídeo d’aquesta manera.');
    this.convert = this.forced || !codec || !MediaSource.isTypeSupported(type(codec));
    const kind = type(this.convert ? 'avc1.640033' : codec), video = this.video, ms = this.ms = new MediaSource(); this.sb = null;
    if (!MediaSource.isTypeSupported(kind)) return this.fail('Aquest navegador no pot reproduir ni la versió convertida.');
    if (this.url) URL.revokeObjectURL(this.url); this.url = URL.createObjectURL(ms); video.src = this.url;
    const refused = () => { if (this.convert) return this.fail('El navegador no ha pogut reproduir el vídeo.'); this.forced = true; this.open(video.currentTime || at); };
    video.onerror = refused;
    ms.onsourceopen = () => { ms.onsourceopen = null; ms.duration = duration; try { this.sb = ms.addSourceBuffer(kind); } catch { return refused(); } at = Math.min(Math.max(at, 0), Math.max(0, duration - 1)); if (at) video.currentTime = at; this.pull(at); video.play().catch(() => {}); };
    this.badge.hidden = !this.convert; this.about();
  }
  idle() { return new Promise(r => this.sb.updating ? this.sb.addEventListener('updateend', r, { once: true }) : r()); }
  /** Reads the film from `at` on, never much further than what is being watched: the server waits meanwhile. */
  async pull(at) {
    const turn = ++this.turn, on = () => turn === this.turn, video = this.video, sb = this.sb; this.net?.abort(); const net = this.net = new AbortController(), again = () => { this.busy(true); this.open(video.currentTime || at); };
    try {
      await this.idle(); if (!on()) return; if (this.ms.readyState === 'open') sb.abort(); sb.remove(0, Infinity); await this.idle(); if (!on()) return;
      const r = await fetch(`/api/v1${this.path}/stream?t=${at.toFixed(3)}${this.audio == null ? '' : `&audio=${this.audio}`}${this.convert ? '&convert=1' : ''}${this.query && '&' + this.query}`, { signal: net.signal });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error?.message ?? 'No s’ha pogut llegir el vídeo.');
      for (const reader = r.body.getReader(); ;) {
        while (on() && this.ahead() > AHEAD) await sleep(250);
        const { done, value } = await reader.read(); if (!on()) return; if (done) break;
        await this.append(value, on); if (!on()) return; this.nudge();
      }
      if (this.ms.readyState === 'open') this.ms.endOfStream();
      if (this.info.duration - (sb.buffered.length ? sb.buffered.end(sb.buffered.length - 1) : 0) > 10) this.fail('La lectura del vídeo s’ha tallat.', again);
    } catch (e) { if (on() && !video.error) this.fail(e instanceof TypeError ? 'Firmament no respon.' : e.message, again); }
  }
  async append(data, on) {
    for (;;) {
      try { this.sb.appendBuffer(data); return await this.idle(); }
      catch (e) { if (e.name !== 'QuotaExceededError') throw e; }          // full: let go what was already seen, and wait
      const past = this.video.currentTime - BEHIND; if (past > 0) { this.sb.remove(0, past); await this.idle(); } await sleep(500); if (!on()) return;
    }
  }
  has(t) { const b = this.sb.buffered; for (let i = 0; i < b.length; i++) if (t >= b.start(i) && t < b.end(i)) return true; return false; }
  ahead() { const b = this.sb.buffered, t = this.video.currentTime; for (let i = 0; i < b.length; i++) if (t >= b.start(i) - 1 && t < b.end(i)) return b.end(i) - t; return 0; }
  /** The sound often begins some hundredths after the picture: without this the start would wait for ever. */
  nudge() { if (!this.sb || this.has(this.video.currentTime)) return; const b = this.sb.buffered, t = this.video.currentTime; for (let i = 0; i < b.length; i++) if (b.start(i) > t && b.start(i) - t < 1) return void (this.video.currentTime = b.start(i) + .001); }

  /** What is seen, and in what it differs from the file. */
  about() {
    const i = this.info, v = this.video; if (!i || !v || this.broken) return; const out = [];
    if (this.convert) out.push(['warn', `No és exactament la imatge de l’encode: aquest navegador no pot amb ${FORMAT[i.format] ?? i.format}${i.hdr ? ' HDR' : ''} i es converteix mentre es mira. Per jutjar-la, compara-la amb la font.`]);
    else {
      out.push(['ok', 'És la imatge de l’encode, sense tornar-la a comprimir.']);
      if (i.hdr && !matchMedia('(dynamic-range: high)').matches) out.push(['warn', 'És HDR i aquesta pantalla no: el navegador n’adapta els colors.']);
      if (i.dovi) out.push(['warn', 'Es veu com a HDR10, sense Dolby Vision.']);
    }
    const r = v.getBoundingClientRect(), z = Math.min(r.width / i.width, r.height / i.height) * devicePixelRatio;
    if (r.width && Math.abs(z - 1) > .005) out.push(['', `Es veu al ${num(z * 100)} % de la seva mida (${i.width}×${i.height})${z < .5 ? ', massa petit per jutjar-ne el detall' : ''}.`]);
    if (this.reading) out.push(['', 'Llegint els subtítols.']); else if (i.subs.find(t => t.index === this.sub)?.styled) out.push(['', 'Subtítols sense el seu estil original.']);
    const crops = this.app.crops(), text = out.join() + crops; if (text === this.said) return; this.said = text; this.line.replaceChildren(...out.map(([k, t]) => k ? h('p.' + k, state(k, t)) : h('p.muted', t))); this.crops.hidden = !crops; if (crops) this.crops.href = crops; const D = i.duration; this.shot = this.app.shots().filter(t => t < D); this.shots.replaceChildren(...this.shot.map(t => h('i', { style: { left: t / D * 100 + '%' } })));
  }
  frame() { return Math.max(0, Math.floor((this.video.currentTime - this.info.start) * this.info.fps + .01)); }
  vmaf() { const v = this.raw?.[this.frame() * 2]; return v == null ? null : h('small', 'VMAF ', h('b', num(v / 600, 1)), h('i', { style: { background: heat(v / 600) } })); }
  spot() { if (this.info && this.video) { const t = this.video.currentTime, D = this.info.duration; this.where.replaceChildren(...[h('span', `${clock(t)} de ${clock(D)}`), this.vmaf()].filter(Boolean)); this.frames.textContent = `frame ${num(this.frame())}`; if (this.weak?.length) { const i = this.weak.findIndex(m => Math.abs(m.t - t) < 2), n = this.weak.length; this.count.textContent = i < 0 ? n === 1 ? '1 escena fluixa' : `${num(n)} escenes fluixes` : `Fluixa ${i + 1} de ${n}`; } this.seek.value = t; this.seek.setAttribute('aria-valuetext', `${clock(t)} de ${clock(D)}`); this.ribbon.parentNode.style.setProperty('--at', t / D * 100 + '%'); } }
  step(d) { const v = this.video, { start, fps, duration } = this.info; v.pause(); v.currentTime = Math.min(duration, start + (Math.max(0, this.frame() + d) + .5) / fps); }
  press(e) {
    const v = this.video, k = e.key.toLowerCase(); if (!v || !this.info || (k === ' ' && e.target.closest?.('button')) || (k.startsWith('arrow') && e.target.matches?.('.volume'))) return;
    if (k === ' ' || k === 'k') this.toggle();
    else if (k === 'arrowleft' || k === 'arrowright') v.currentTime = Math.min(this.info.duration, Math.max(0, v.currentTime + (k === 'arrowleft' ? -5 : 5) * (e.shiftKey ? 6 : 1)));
    else if (k === ',' || k === '.') this.step(k === ',' ? -1 : 1);
    else if (k === 'm') v.muted = !v.muted;
    else if (k === '[' || k === ']') this.jump(k === ']' ? 1 : -1);
    else if (k === 'f') this.full();
    else return;
    e.preventDefault();
  }
}
