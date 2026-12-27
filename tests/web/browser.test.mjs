// The page in a real browser, on made-up data and with nothing else: node --test tests/web/browser.test.mjs
// Uses the Chrome or Edge of the computer (BROWSER= to say which) through its own debugging protocol: no packages.
import test, { before, after } from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, statSync, utimesSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const REPO = join(import.meta.dirname, '../..'), PY = process.env.PY ?? (process.platform === 'win32' ? 'python' : 'python3');
const browser = [process.env.BROWSER, '/usr/bin/google-chrome', '/usr/bin/chromium', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  ...['Google/Chrome', 'Microsoft/Edge'].flatMap(p => [process.env.ProgramFiles, process.env['ProgramFiles(x86)']].map(d => `${d}/${p}/Application/${p === 'Google/Chrome' ? 'chrome' : 'msedge'}.exe`))].find(p => p && existsSync(p));
const wait = ms => new Promise(r => setTimeout(r, ms));

const NEW = 'El vol del cigne (2026)';
let dir, clip, source, server, chrome, home, socket, next = 0, faults = [], state;
const asked = new Map(), coming = new Map();
/** One order to the browser. */
const send = (method, params = {}) => new Promise((yes, no) => { asked.set(++next, { yes, no }); socket.send(JSON.stringify({ id: next, method, params })); });
/** Runs in the page. */
const run = async code => { const r = await send('Runtime.evaluate', { expression: code, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text); return r.result.value; };
async function until(code, what = code, ms = 15000) { for (const end = Date.now() + ms; Date.now() < end;) { if (await run(code)) return; await wait(100); } assert.fail(`Never came: ${what}\nStill on its way: ${[...coming.values()].join(' ') || 'nothing'}. Wrong: ${faults.join(' ') || 'nothing'}\n${await run('location.hash + "\\n" + document.body.innerText.slice(0, 300)')}`); }
const says = text => until(`document.body?.innerText?.includes(${JSON.stringify(text)})`, text);
const go = hash => run(`void (location.hash = ${JSON.stringify(hash)})`);
/** Nothing on its way and nothing drawn again for a quarter of a second: a person does not press in the instant in which a picture comes. */
async function settled() {
  for (const end = Date.now() + 10000; Date.now() < end;) {
    if (await run(`new Promise(r => { let n = 0; const o = new MutationObserver(() => n++); o.observe(document.body, { subtree: true, childList: true, attributes: true }); setTimeout(() => { o.disconnect(); r(!n); }, 250); })`) && !coming.size) return;
  }
  assert.fail(`The page is never still. On its way: ${[...coming.values()].join(' ') || 'nothing'}`);
}
/** A real click, where the element is: one that is covered or out of sight does not get it. */
async function click(find) {
  await until(`!!(${find})`, find); await settled(); await run(`${find}.scrollIntoView({ block: 'center' })`); await settled();
  const [x, y, on] = await run(`(() => { const e = ${find}, r = e.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2, on = document.elementFromPoint(x, y); return [x, y, e.contains(on) || on?.contains(e) || on?.outerHTML.slice(0, 200)]; })()`); assert.equal(on, true, `Covered: ${find}`);
  for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 });
}
const button = text => `[...document.querySelectorAll('button,a')].find(e => e.offsetParent && e.textContent.trim() === ${JSON.stringify(text)})`;
const CODE = { Escape: 27, Tab: 9, ArrowRight: 39 }, key = async k => { await settled(); for (const type of ['keyDown', 'keyUp']) await send('Input.dispatchKeyEvent', { type, key: k, code: k, windowsVirtualKeyCode: CODE[k] }); };
const api = async path => (await fetch(home + 'api/v1' + path)).json();
const title = async name => (await api('/snapshot')).titles.find(t => t.name === name);
/** Everything that a page may not do, in any test. */
const clean = () => { const l = faults; faults = []; assert.deepEqual(l, []); };

before(async () => {
  if (!browser) return;
  dir = mkdtempSync(join(tmpdir(), 'firmament-'));
  const made = spawnSync(PY, ['-B', '-m', 'server.demo', join(dir, 'demo')], { cwd: REPO, encoding: 'utf8' }); assert.equal(made.status, 0, made.stderr);
  // What the server keeps of this workspace: its own folder of state/, and the only thing there that is of this test. With FIRMAMENT_DATA it
  // would be elsewhere, but then the app starts as an installed one, that asks for its programs first.
  delete process.env.FIRMAMENT_DATA; const own = spawnSync(PY, ['-B', '-c', 'import pathlib, sys; from server.base import ident; print(ident(pathlib.Path(sys.argv[1]).resolve()))', join(dir, 'demo')], { cwd: REPO, encoding: 'utf8' }).stdout.trim(); assert.match(own, /^[0-9a-f]{24}$/); state = join(REPO, 'state', own);
  // One source that can be read: two seconds, with two audio tracks. Its columns are alike from top to bottom, so nothing in it can pass for interlaced. The others of the demo are empty files.
  clip = join(dir, 'demo/entrada', NEW + '.mkv'); const ff = spawnSync(PY, ['-B', '-c', 'import common, sys; print(common.FFMPEG)'], { cwd: join(REPO, 'tools'), encoding: 'utf8' }).stdout.trim();
  const drawn = spawnSync(ff, ['-v', 'error', '-f', 'lavfi', '-i', "nullsrc=s=640x360:r=24:d=2,format=yuv420p,geq=lum='128+80*sin((X+N*3)/20)':cb=128:cr=128", '-f', 'lavfi', '-i', 'sine=d=2', '-map', '0', '-map', '1', '-map', '1', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'flac', '-metadata:s:a:0', 'language=jpn', '-metadata:s:a:1', 'language=cat', clip], { encoding: 'utf8' }); assert.equal(drawn.status, 0, drawn.stderr);
  utimesSync(clip, new Date(2026, 0, 1), new Date(2026, 0, 1)); source = [statSync(clip).size, statSync(clip).mtimeMs];
  server = spawn(PY, ['-B', '-m', 'server', '--root', join(dir, 'demo'), '--port', '0', '--no-browser'], { cwd: REPO, stdio: ['ignore', 'pipe', 'ignore'] });
  home = await new Promise((yes, no) => { let said = ''; server.stdout.on('data', d => { said += d; const m = /http:\S+/.exec(said); if (m) yes(m[0]); }); server.on('exit', c => no(new Error(`The server ended: ${c} ${said}`))); });
  // Until the server has read every measurement, some scenes answer 404, and the page asks again: right, but not what is tried here.
  for (let s, i = 0; !(s = (await api('/snapshot')).sky) || s.ready < s.total; await wait(100)) assert.ok(++i < 300, 'The measurements were not read.');
  // Without motion the sky is drawn once for each change: a computer without a graphics card (GitHub's) needs seconds for a whole flight.
  chrome = spawn(browser, ['--force-prefers-reduced-motion', '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${join(dir, 'profile')}`, '--no-first-run', ...process.env.CI ? ['--no-sandbox'] : [], '--mute-audio', '--window-size=1280,900', '--enable-unsafe-swiftshader', 'about:blank'], { stdio: 'ignore' });
  const at = join(dir, 'profile/DevToolsActivePort'); for (let i = 0; i < 300 && !(existsSync(at) && readFileSync(at, 'utf8').includes('\n')); i++) await wait(100);
  const port = readFileSync(at, 'utf8').split('\n')[0], page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(p => p.type === 'page');
  socket = new WebSocket(page.webSocketDebuggerUrl); await new Promise(r => socket.onopen = r);
  socket.onmessage = ({ data }) => {
    const m = JSON.parse(data), p = m.params; if (m.id) { const a = asked.get(m.id); asked.delete(m.id); return m.error ? a.no(new Error(m.error.message)) : a.yes(m.result); }
    if (m.method === 'Page.javascriptDialogOpening') send('Page.handleJavaScriptDialog', { accept: true });   // a form half written, left by a test that failed
    if (m.method === 'Runtime.exceptionThrown') faults.push(p.exceptionDetails.exception?.description ?? p.exceptionDetails.text);
    if (m.method === 'Runtime.consoleAPICalled' && p.type === 'error') faults.push(p.args.map(a => a.description ?? a.value).join(' '));
    if (m.method === 'Network.requestWillBeSent') coming.set(p.requestId, p.request.url); if (/^Network.loading(Finished|Failed)$/.test(m.method)) coming.delete(p.requestId);
    // An empty film has no picture to show.
    if (m.method === 'Network.responseReceived' && p.response.status >= 400 && !/\/poster\?/.test(p.response.url)) faults.push(`${p.response.status} ${p.response.url}`);
    if (m.method === 'Network.requestWillBeSent' && !/^(data|blob):/.test(p.request.url) && !p.request.url.startsWith(home)) faults.push(`Asked outside: ${p.request.url}`);
  };
  for (const d of ['Runtime', 'Network', 'Page']) await send(d + '.enable');
}, { timeout: 120000 });
after(async () => {
  // Closed from inside, the browser ends all its processes; killed, one may stay and hold the folder.
  if (chrome?.exitCode === null && socket?.readyState === 1) { const end = new Promise(r => chrome.once('exit', r)); send('Browser.close').catch(() => {}); await Promise.race([end, wait(10000)]); }
  socket?.close(); for (const p of [chrome, server]) if (p && p.exitCode === null && p.signalCode === null) { const end = new Promise(r => p.once('exit', r)); p.kill(); await end; }
  if (state) rmSync(state, { recursive: true, force: true, maxRetries: 20, retryDelay: 200 });
  try { if (dir) rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }); } catch (e) { console.log(`Left in the temporary folder: ${e.message}`); }      // says nothing of the page
});
const see = (name, f) => test(name, { skip: !browser && !process.env.CI && 'no Chrome or Edge here', timeout: 90000 }, async t => { assert.ok(browser, 'No browser.'); await send('Page.navigate', { url: 'about:blank' }); coming.clear(); await until('location.href === "about:blank"'); faults = []; await send('Page.navigate', { url: home }); await says('El far de les hores'); await f(t); clean(); });

/** What has to be scrolled sideways: the page, or one of its panels. */
const WIDE = `[document.documentElement, ...document.querySelectorAll('#sheet, #stage, #cinema, #bench, #plate')].filter(e => e.scrollWidth > e.clientWidth).map(e => e.id || 'page')`;
see('the pages open, on a computer and on a phone, and ask nothing outside', async () => {
  const film = await title('El far de les hores'), series = await title('Cartes de Tramuntana'), cut = await title('El pont invisible');
  // Inici also says «En marxa»: the page of the sky is known by its heading.
  const pages = [['#/', 'Et toca a tu'], ['#/cel', 'En marxa'], ['#/nou', 'Tria una font d’entrada'], ['#/nas', 'Carpeta del NAS'], ['#/configuracio', 'Els canvis es desen sols'],
    ['#/pistes', 'Quin fitxer?'], ['#/audio', 'On el vols afegir?'], [`#/t/${film.id}`, 'Cal mirar els crops finals'], [`#/descripcio/${film.id}`, 'El que només saps tu'],
    [`#/t/${series.id}`, 'Falten els crops'], [`#/t/${series.id}/S01E07`, 'S01E07'], [`#/t/${cut.id}`, 'Ha fallat l’encode'], [`#/crops/${film.id}/0/0`, 'Cortina']];
  for (const [width, height] of [[375, 812], [1280, 900]]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
    for (const [hash, text] of pages) { await go(hash); await says(text); if (hash === '#/cel') await until(`document.querySelector('h1')?.textContent === 'En marxa'`); assert.deepEqual(await run(WIDE), [], `${hash} at ${width}`); }
  }
});
see('a new title: from its source to what is written, and nothing is lost without asking', async () => {
  await go('#/nou'); await click(`[...document.querySelectorAll('a.src')].find(e => e.textContent.includes('cigne'))`); await click(button('Crea’l i analitza la font'));
  await until(button('Obre les decisions') + ' && !document.body.innerText.includes("En marxa")', 'the end of the analysis', 60000); await click(button('Obre les decisions'));
  const name = `document.querySelector('[data-k="1:name"]')`; await click(name); await run(`${name}.select()`); await send('Input.insertText', { text: 'So del llac' }); await key('Tab');
  await go('#/'); await says('Surts sense desar?'); await key('Escape'); await until(`!document.getElementById('dialog').open`); assert.equal(await run(`${name}.value`), 'So del llac');
  await click(`document.querySelector('input[type=radio][value=digital]')`); await click(button('Només desa')); await until(`!location.hash.startsWith('#/decisions')`);
  const job = readFileSync(join(dir, 'demo/jobs', NEW, 'job.json'), 'utf8'); assert.equal(JSON.parse(job).profile, 'digital'); assert.ok(job.includes('So del llac'), job);
  const now = statSync(clip); assert.deepEqual([now.size, now.mtimeMs], source, 'The source was touched.');
});
see('a CRF is approved by a person, and only after its crops were seen', async () => {
  // Two CRFs on the same pictures: each one asks for its own.
  const t = await title('Òrbita de sal'), of = crf => `[...document.querySelectorAll('#stage button')].find(e => e.textContent === 'Aprova el CRF ${crf}')`, yes = of(19), other = of(20);
  await go(`#/crops/${t.id}/0/0`); await until(`${yes}?.disabled && ${other}?.disabled`); await click(yes); assert.equal((await title(t.name)).crf, null);
  await click(button('CRF 19')); for (let i = 0; i < 12 && await run(`${yes}.disabled`); i++) await key('ArrowRight');
  assert.equal(await run(`${other}.disabled`), true, 'What was seen of one says nothing of the other.'); assert.equal((await title(t.name)).crf, null, 'Looking is not approving.');
  await click(yes); await says('CRF 19 aprovat'); const now = await title(t.name); assert.equal(now.crf, 19); assert.equal(now.cropsSeen, true);
});
see('loss seen in the final crops says not to publish', async () => {
  const t = await title('El far de les hores'); await go(`#/crops/${t.id}/0/0`); await click(button('Hi veig pèrdua')); await says('No publicar'); assert.equal((await title(t.name)).verdict.state, 'reject');
});
see('Escape goes up one level', async () => {
  const t = await title('El far de les hores'); await go('#/'); await says('Et toca a tu'); await go(`#/t/${t.id}`); await says('Escenes fluixes'); await go(`#/crops/${t.id}/0/0`); await says('Cortina');
  await key('Escape'); await until(`location.hash === '#/t/${t.id}' && document.getElementById('stage').hidden`); await key('Escape'); await until(`location.hash === '#/'`);
});
see('a server that is gone is said', async () => {
  await go('#/'); server.kill(); await run('void document.dispatchEvent(new Event("visibilitychange"))'); await says('no respon'); faults = [];
});
