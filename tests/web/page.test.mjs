// node --test tests/web/page.test.mjs
// The real page in a real Chrome (or CHROME=path), against a small stand-in for the server that sends what a test wants and keeps every POST.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { extname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test, { after, before, beforeEach } from 'node:test';

const web = fileURLToPath(new URL('../../src/knockpit/web/', import.meta.url));
const chrome = [process.env.CHROME, '/usr/bin/google-chrome', '/usr/bin/chromium', 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'].find(p => p && existsSync(p));
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.png': 'image/png', '.woff2': 'font/woff2' };
const sleep = ms => new Promise(r => setTimeout(r, ms));

let state, posts, streams = new Set(), server, browser, profile, ws, base;
const project = id => ({ id, name: `Project ${id}` });
const option = name => ({ name, description: '', recommended: false });
const question = (mark, text, multi = false, options = ['Yes', 'No']) => ({ mark, text, kind: 'question', certain: true, window: true, held: true, reason: '', parts: [{ text, multi, options: options.map(option) }] });
const waiting = (id, q) => ({ id, name: `Chat ${id}`, projectName: 'p', status: 'waiting', since: new Date().toISOString(), start: new Date().toISOString(), open: true, question: q, problem: null, current: null, steps: [], helpers: [], files: [], result: '' });
const snapshot = (jobs, projects = ['a', 'b', 'c']) => ({ jobs, projects: projects.map(project), upcoming: [], reading: { state: 'ok' }, settings: { lang: 'en', openIn: 'desktop', notify: false, notifyMaybe: false } });
const publish = next => { state = next; for (const r of streams) r.write(`event: snapshot\ndata: ${JSON.stringify(state)}\n\n`); };

const waits = new Map();
let count = 0;
const send = (method, params = {}) => new Promise(r => { waits.set(++count, r); ws.send(JSON.stringify({ id: count, method, params })); });
/** Runs in the page; `$` finds an element. */
async function page(code) {
  const r = await send('Runtime.evaluate', { expression: `(async()=>{const $=(s)=>document.querySelector(s);const type=(e,v)=>{e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}))};${code}})()`, awaitPromise: true, returnByValue: true });
  if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || 'error in the page');
  return r.result.result.value;
}
async function until(code, what = code) {
  for (let i = 0; i < 100; i++) { if (await page(`return Boolean(${code})`)) return; await sleep(50); }
  assert.fail(`never true: ${what}`);
}
const shows = text => until(`$('#front h2')?.innerText===${JSON.stringify(text)}`);
const SETTLED = 700; // longer than a new card ignores clicks

before(async () => {
  assert.ok(chrome, 'no Chrome found, set CHROME to its path');
  server = createServer((q, r) => {
    const path = new URL(q.url, 'http://x').pathname, json = v => { r.writeHead(200, { 'Content-Type': 'application/json' }); r.end(JSON.stringify(v)); };
    if (q.method === 'POST') {
      let raw = '';
      q.on('data', d => { raw += d; }).on('end', () => { posts.push({ path, ...JSON.parse(raw) }); json(path === '/api/dismiss' ? { ok: true } : { way: 'direct' }); });
    } else if (path === '/events') {
      r.writeHead(200, { 'Content-Type': 'text/event-stream' });
      r.write(`event: snapshot\ndata: ${JSON.stringify(state)}\n\n`);
      streams.add(r); q.on('close', () => streams.delete(r));
    } else if (path === '/api/snapshot') json(state);
    else if (path === '/api/about') json({ version: 'test', hook: { on: true, file: 'x', error: null }, settings: state.settings });
    else {
      const file = join(web, path === '/' ? 'index.html' : path);
      if (!existsSync(file)) { r.writeHead(404); return r.end(); }
      r.writeHead(200, { 'Content-Type': TYPES[extname(file)] || 'application/octet-stream' }); r.end(readFileSync(file));
    }
  });
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${server.address().port}/`;
  profile = mkdtempSync(join(tmpdir(), 'knockpit-test-'));
  browser = spawn(chrome, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run', ...(process.env.CI ? ['--no-sandbox'] : []), 'about:blank'], { stdio: 'ignore' });
  let port, target;
  for (let i = 0; i < 150 && !target; i++) {
    await sleep(100);
    try { port = readFileSync(join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0]; target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page'); } catch { /* not up yet */ }
  }
  assert.ok(target, 'Chrome did not start');
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise(r => { ws.onopen = r; });
  ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id) { waits.get(d.id)?.(d); waits.delete(d.id); } };
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 1366, height: 768, deviceScaleFactor: 1, mobile: false });
});
after(async () => {
  if (ws) { const gone = new Promise(r => browser.once('exit', r)); send('Browser.close'); await Promise.race([gone, sleep(5000)]); }
  browser?.kill();
  for (const r of streams) r.end();
  server?.closeAllConnections?.(); server?.close();
  if (profile) rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
});
beforeEach(() => { posts = []; });
async function open(first) {
  state = first;
  await send('Page.navigate', { url: `${base}?${++count}` });
  await until("$('#board h1') && $('#board h1').innerText !== 'Knockpit' && $('#bar button')");
}

test('the chosen project stays chosen when the list changes its order', async () => {
  await open(snapshot([]));
  await page(`$('[data-do=new]').click(); const l=$('#start-project'); l.value='b'; l.dispatchEvent(new Event('change',{bubbles:true}));`);
  publish(snapshot([], ['c', 'a', 'b']));
  await until(`$('#start-project option').value==='c'`);
  assert.equal(await page(`return $('#start-project').value`), 'b');
  publish(snapshot([], ['b', 'd', 'c', 'a']));
  await until(`$('#start-project').length===4`);
  await page(`$('#start-text').value='Hello'; $('[data-form=start]').requestSubmit();`);
  await until(`true`); await sleep(200);
  assert.deepEqual(posts, [{ path: '/api/start', project: 'b', text: 'Hello' }]);
});

test('the project shown first stays chosen too, and a project that is gone is not replaced by another', async () => {
  await open(snapshot([]));
  await page(`$('[data-do=new]').click(); $('#start-text').value='Hello';`);
  publish(snapshot([], ['c', 'a', 'b']));
  await until(`$('#start-project option').value==='c'`);
  assert.equal(await page(`return $('#start-project').value`), 'a');
  publish(snapshot([], ['c', 'b']));
  await until(`$('#start-project').length===2`);
  assert.equal(await page(`return $('#start-project').value`), '');
});

for (const multi of [false, true]) test(`typed words stay visible wherever the question is shown (${multi ? 'several answers' : 'one answer'})`, async () => {
  const one = waiting('1', question('m1', 'First?', multi)), two = waiting('2', question('m2', 'Second?', multi));
  await open(snapshot([one, two]));
  await shows('First?');
  await page(`type($('#front .own input'),'my own words'); $('[data-do=front][data-id="2"]').click();`);
  await shows('Second?');
  assert.equal(await page(`return $('#front .own input').value`), '');
  await page(`$('[data-do=front][data-id="1"]').click();`);
  await shows('First?');
  assert.equal(await page(`return $('#front .own input').value`), 'my own words');
  await page(`$('#front .who button').click();`);
  assert.equal(await page(`return $('#room .own input').value`), 'my own words');
  await page(`type($('#room .own input'),'changed'); $('#room .close').click();`);
  assert.equal(await page(`return $('#front .own input').value`), 'changed');
  if (!multi) return;
  await page(`type($('#front .own input'),'');`);
  assert.equal(await page(`return $('#front .main').disabled`), true);
});

test('a card with a started answer stays in front', async () => {
  const one = waiting('1', question('m1', 'First?')), urgent = waiting('2', question('m2', 'Urgent?'));
  await open(snapshot([one]));
  await shows('First?');
  await page(`type($('#front .own input'),'half a sent');`);
  publish(snapshot([urgent, one]));
  await until(`$('#line li')`);
  assert.deepEqual(await page(`return [$('#front h2').innerText,$('#front .own input').value]`), ['First?', 'half a sent']);
});

test('a click meant for the card before does not answer the new one', async () => {
  const one = waiting('1', question('m1', 'First?')), urgent = waiting('2', question('m2', 'Urgent?'));
  await open(snapshot([one]));
  await shows('First?'); await sleep(SETTLED);
  // the person aims at First?, and in that moment Urgent? takes its place
  await page(`const seen=new Promise(r=>new MutationObserver((_,o)=>{if($('#front h2')?.innerText==='Urgent?'){o.disconnect();$('#front [data-do=pick]').click();r()}}).observe($('#front'),{childList:true,subtree:true,characterData:true}));window.seen=seen;`);
  publish(snapshot([urgent, one]));
  await page('await window.seen'); await sleep(200);
  assert.deepEqual(posts, []);
  await sleep(SETTLED);
  await page(`$('#front [data-do=pick]').click();`); await sleep(200);
  assert.deepEqual(posts, [{ path: '/api/answer', job: '2', mark: 'm2', picks: [{ options: [0], text: '' }] }]);
});

test('the same chat with a new question ignores a click meant for the old one', async () => {
  await open(snapshot([waiting('1', question('m1', 'Delete the draft?'))]));
  await shows('Delete the draft?'); await sleep(SETTLED);
  await page(`window.seen=new Promise(r=>new MutationObserver((_,o)=>{if($('#front h2')?.innerText==='Delete everything?'){o.disconnect();$('#front [data-do=pick]').click();r()}}).observe($('#front'),{childList:true,subtree:true,characterData:true}));`);
  publish(snapshot([waiting('1', question('m2', 'Delete everything?'))]));
  await page('await window.seen'); await sleep(200);
  assert.deepEqual(posts, []);
});

test('"not a question" leaves no wrong message behind', async () => {
  await open(snapshot([waiting('1', { ...question('m1', 'Maybe?'), window: false, held: false, certain: false })]));
  await shows('Maybe?'); await sleep(SETTLED);
  await page(`$('[data-do=dismiss]').click();`); await sleep(300);
  assert.deepEqual(posts, [{ path: '/api/dismiss', job: '1', mark: 'm1' }]);
  assert.equal(await page(`return $('#front .sent')?.innerText??null`), null);
});

test('long words and long questions stay inside the page', async () => {
  const word = 'NEXT_PUBLIC_' + 'VERY_LONG_NAME_'.repeat(6) + 'BACKUP', q = question('m1', `Delete ${word}? ${'And one more sentence about it. '.repeat(25)}`, false, [word, `src/${word}/${word}.json`]);
  q.parts[0].options.forEach(o => { o.description = `This removes ${word} for good`; });
  q.reason = `Found in ${word}`;
  const two = { ...question('m2', '1. One? 2. Two?'), parts: [{ ...q.parts[0], text: `${word}?` }, { ...q.parts[0], multi: true }] };
  try {
    for (const [width, height] of [[320, 640], [375, 812], [768, 1024], [1366, 768]]) for (const x of [q, two]) {
      await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
      await open(snapshot([waiting('1', x)]));
      await until(`$('#front .options b')`);
      const wide = `const out=[...document.querySelectorAll(q)].filter(e=>e.getClientRects().length&&(e.scrollWidth>e.clientWidth+1||e.getBoundingClientRect().right>innerWidth+1)).map(e=>e.tagName+'.'+e.className);`;
      assert.deepEqual(await page(`const q='#front,#front h2,#front .answer,#front .options button,#front .options span,#front .options b,#front .reason';${wide} const clipped=getComputedStyle(document.body).overflowX==='hidden'; /* the drawing is wider than a wide page on purpose */ return [clipped||document.documentElement.scrollWidth<=innerWidth,out]`), [true, []], `card at ${width}`);
      await page(`$('#front .who button').click();`);
      assert.deepEqual(await page(`const q='#room,#room .body,#room .answer,#room .options button,#room .options span,#room .options b';${wide} return out`), [], `room at ${width}`);
    }
  } finally { await send('Emulation.setDeviceMetricsOverride', { width: 1366, height: 768, deviceScaleFactor: 1, mobile: false }); }
});

test('Send can be reached under the longest question and reason', async () => {
  const text = n => 'Some words to fill the card. '.repeat(Math.ceil(n / 29)).slice(0, n), options = ['One', 'Two', 'Three', 'Four'];
  const four = q => { q.parts.forEach(p => p.options.forEach(o => { o.description = text(110); })); return q; };
  try {
    for (const [width, height] of [[375, 812], [1366, 768], [1920, 1080]]) for (const [asked, reason, parts] of [[150, 600, 1], [300, 400, 2], [1000, 600, 1], [1000, 600, 4], [100, 0, 1]]) {
      const q = four(question('m1', text(asked), true, options));
      q.reason = text(reason); q.parts = Array(parts).fill(q.parts[0]);
      await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
      await open(snapshot([waiting('1', q)]));
      await until(`$('#front .main')`); await sleep(400); // the card opens
      for (const what of ['#front .options button', '#front .options li:last-child button, #front .options button:last-of-type', '#front .own input', '#front .main']) {
        const seen = await page(`const e=$(${JSON.stringify(what)});e.scrollIntoView({block:'center',behavior:'instant'});await new Promise(r=>setTimeout(r,30));const b=e.getBoundingClientRect(),hit=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);return e===hit||e.contains(hit)`);
        assert.equal(seen, true, `${what} at ${width}x${height}, question ${asked}, reason ${reason}, ${parts} parts`);
      }
      assert.ok(await page(`const r=$('#front .reason');return !r||r.clientHeight>=40`), 'the reason can be read');
    }
  } finally { await send('Emulation.setDeviceMetricsOverride', { width: 1366, height: 768, deviceScaleFactor: 1, mobile: false }); }
});

test('pages left behind give their connection back', async () => { // six of them would block the seventh
  for (let i = 0; i < 8; i++) { await open(snapshot([waiting('1', question('m1', `Page ${i}?`))])); await shows(`Page ${i}?`); }
  await sleep(300);
  assert.equal(streams.size, 1);
  publish(snapshot([waiting('1', question('m2', 'Still live?'))]));
  await shows('Still live?');
});
