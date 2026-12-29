// node --test tests/web/page.test.mjs
// The real page in a real Chrome, against a small stand-in for the server that sends what a test wants and keeps every POST.
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { extname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test, { after, before, beforeEach } from 'node:test';
import { sleep, startChrome } from './chrome.mjs';

const web = fileURLToPath(new URL('../../src/knockpit/web/', import.meta.url));
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.png': 'image/png', '.woff2': 'font/woff2' };

let state, posts, hookOn = true, streams = new Set(), server, chrome, send, page, until, base, visits = 0;
const project = id => ({ id, name: `Project ${id}` });
const option = name => ({ name, description: '', recommended: false });
const question = (mark, text, multi = false, options = ['Yes', 'No']) => ({ mark, text, kind: 'question', certain: true, window: true, held: true, reason: '', parts: [{ text, multi, options: options.map(option) }] });
const waiting = (id, q) => ({ id, name: `Chat ${id}`, projectName: 'p', status: 'waiting', since: new Date().toISOString(), start: new Date().toISOString(), open: true, question: q, problem: null, current: null, steps: [], helpers: [], files: [], result: '' });
const snapshot = (jobs, projects = ['a', 'b', 'c']) => ({ jobs, projects: projects.map(project), upcoming: [], reading: { state: 'ok' }, settings: { lang: 'en', openIn: 'desktop', notify: false, notifyMaybe: false } });
const about = on => ({ version: 'test', hook: { on, file: 'x', error: null }, claude: { found: true, folder: '~/.claude' }, settings: state.settings });
const publish = next => { state = next; for (const r of streams) r.write(`event: snapshot\ndata: ${JSON.stringify(state)}\n\n`); };

const shows = text => until(`$('#front h2')?.innerText===${JSON.stringify(text)}`);
const SETTLED = 700; // longer than a new card ignores clicks

before(async () => {
  server = createServer((q, r) => {
    const path = new URL(q.url, 'http://x').pathname, json = v => { r.writeHead(200, { 'Content-Type': 'application/json' }); r.end(JSON.stringify(v)); };
    if (q.method === 'POST') {
      let raw = '';
      q.on('data', d => { raw += d; }).on('end', () => { posts.push({ path, ...JSON.parse(raw) }); json(path === '/api/dismiss' ? { ok: true } : path === '/api/hook' ? about(posts.at(-1).on) : { way: 'direct' }); });
    } else if (path === '/events') {
      r.writeHead(200, { 'Content-Type': 'text/event-stream' });
      r.write(`event: snapshot\ndata: ${JSON.stringify(state)}\n\n`);
      streams.add(r); q.on('close', () => streams.delete(r));
    } else if (path === '/api/snapshot') json(state);
    else if (path === '/api/about') json(about(hookOn));
    else if (path === '/api/history') json({ days: [], end: true, index: { ready: true, read: 0, total: 0 } });
    else if (path.startsWith('/api/chat/')) json({ id: path.split('/').pop(), name: 'An old chat', projectName: 'p', first: new Date().toISOString(), messages: [], files: [], command: 'claude --resume x' });
    else {
      const file = join(web, path === '/' ? 'index.html' : path);
      if (!existsSync(file)) { r.writeHead(404); return r.end(); }
      r.writeHead(200, { 'Content-Type': TYPES[extname(file)] || 'application/octet-stream' }); r.end(readFileSync(file));
    }
  });
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${server.address().port}/`;
  chrome = await startChrome();
  ({ send, page, until } = chrome);
  await open(snapshot([]), 30); // the first page of a new browser is slow; the tests below should not measure that
  await page(`localStorage.setItem('knockpit.welcomed','true')`);
});
after(async () => {
  await chrome?.close();
  for (const r of streams) r.end();
  server?.closeAllConnections?.(); server?.close();
});
beforeEach(() => { posts = []; });
async function open(first, seconds, query = '') {
  state = first;
  await send('Page.navigate', { url: `${base}?${++visits}${query}` });
  await until("$('#board h1') && $('#board h1').innerText !== 'Knockpit' && $('#bar button')", 'the page opens', seconds);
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
      await until(`$('#front .main') && !$('#front').getAnimations({subtree:true}).some(a=>a.playState!=='finished' && a.effect.getComputedTiming().endTime!==Infinity)`, 'the card is open');
      for (const what of ['#front .options button', '#front .options li:last-child button, #front .options button:last-of-type', '#front .own input', '#front .main']) {
        const seen = await page(`const e=$(${JSON.stringify(what)});e.scrollIntoView({block:'center',behavior:'instant'});await new Promise(r=>setTimeout(r,30));const b=e.getBoundingClientRect(),hit=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);return e===hit||e.contains(hit)`);
        assert.equal(seen, true, `${what} at ${width}x${height}, question ${asked}, reason ${reason}, ${parts} parts`);
      }
      assert.ok(await page(`const r=$('#front .reason');return !r||r.clientHeight>=40`), 'the reason can be read');
    }
  } finally { await send('Emulation.setDeviceMetricsOverride', { width: 1366, height: 768, deviceScaleFactor: 1, mobile: false }); }
});

const key = async (name, modifiers = 0) => {
  const code = name === 'Enter' ? { key: name, windowsVirtualKeyCode: 13, text: '\r' } : name === 'Escape' ? { key: name, windowsVirtualKeyCode: 27 } : { key: name, text: modifiers ? undefined : name };
  await send('Input.dispatchKeyEvent', { type: 'keyDown', modifiers, ...code }); await send('Input.dispatchKeyEvent', { type: 'keyUp', modifiers, ...code });
};
const at = () => page(`const e=document.activeElement;return e.dataset.k||e.id||e.tagName+':'+e.innerText.slice(0,30)`);

test('ordinary long questions in line do not push anything out of the page', async () => {
  const long = 'Should the export contain the archived orders of the last three years, or only the open ones?';
  const chats = ['1', '2', '3', '4'].map(id => waiting(id, question(`m${id}`, `${id} ${long}`)));
  chats.push(...['5', '6'].map(id => ({ ...waiting(id, null), status: 'done', result: long, since: new Date(Date.now() - 6e6).toISOString() })));
  try {
    for (const [width, height] of [[320, 640], [375, 812], [1280, 720], [1366, 768]]) {
      await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
      await open(snapshot(chats));
      await until(`$('#line li') && $('#shelf li')`);
      assert.deepEqual(await page(`return [...document.querySelectorAll('#line li button, #shelf li button, #line ol, #shelf ul')].filter(e=>e.getBoundingClientRect().right>innerWidth+1).length`), 0, `at ${width}`);
    }
  } finally { await send('Emulation.setDeviceMetricsOverride', { width: 1366, height: 768, deviceScaleFactor: 1, mobile: false }); }
});

test('a reading problem can be read', async () => {
  await open({ ...snapshot([]), reading: { state: 'partial', unreadable: 1, reason: 'One chat could not be read.' } });
  const [ink, ground, text] = await page(`const n=$('#board .notice');let g=n;while(getComputedStyle(g).backgroundColor==='rgba(0, 0, 0, 0)')g=g.parentElement;return [getComputedStyle(n).color,getComputedStyle(g).backgroundColor,n.innerText]`);
  assert.equal(text, 'One chat could not be read.');
  const light = c => { const [r, g, b] = c.match(/\d+/g).map(x => (x /= 255) <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b + .05; };
  assert.ok(Math.max(light(ink) / light(ground), light(ground) / light(ink)) > 4.5, `${ink} on ${ground}`);
});

test('typed words survive Escape and the button to stop stays after sending', async () => {
  await open(snapshot([{ ...waiting('1', null), status: 'working', current: { text: 'Working', time: new Date().toISOString() } }]));
  await until(`$('#stations li button')`);
  await page(`$('#stations li button').click(); $('#message-text').focus();`);
  await page(`type($('#message-text'),'please add tests');`);
  await key('Escape');
  await until(`!$('#room').open`);
  await page(`$('#stations li button').click();`);
  assert.equal(await page(`return $('#message-text').value`), 'please add tests');
  await page(`$('#message-text').focus();`);
  await key('Enter', 2); // Ctrl
  await until(`$('#room .sent')`);
  assert.deepEqual(posts, [{ path: '/api/message', job: '1', text: 'please add tests' }]);
  assert.deepEqual(await page(`return [$('#message-text').value, Boolean($('#room [data-do=stop]'))]`), ['', true]);
  await page(`$('#room .close').click(); $('[data-do=new]').click(); type($('#start-text'),'a new idea'); $('#panel .close').click(); $('[data-do=new]').click();`);
  assert.equal(await page(`return $('#start-text').value`), 'a new idea');
});

test('keys: a number goes to an answer, Enter gives it, N takes the next one, focus is never lost', async () => {
  const one = waiting('1', question('m1', 'First?')), two = waiting('2', question('m2', 'Second?'));
  await open(snapshot([one, two]));
  await shows('First?'); await sleep(SETTLED);
  await key('n');
  await shows('Second?');
  assert.equal(await at(), 'H2:Second?');
  await sleep(SETTLED);
  await key('2');
  assert.deepEqual([await at(), posts], ['o-2-0-1', []]);
  await key('Enter');
  await sleep(200);
  assert.deepEqual(posts, [{ path: '/api/answer', job: '2', mark: 'm2', picks: [{ options: [1], text: '' }] }]);
  publish(snapshot([one]));
  await shows('First?');
  assert.equal(await at(), 'H2:First?');
  publish(snapshot([]));
  await until(`!$('#front h2')`);
  await until(`document.activeElement.tagName==='H1'`);
  assert.equal(await at(), 'H1:No chats yet');
  await key('/');
  await until(`$('#panel').open`);
  assert.equal(await at(), 'search');
  await key('n');
  assert.equal(await page(`return $('#search-text').value`), 'n'); // typing is typing
});

test('N goes through everybody who asks', async () => {
  await open(snapshot(['1', '2', '3', '4', '5', '6'].map(id => waiting(id, question(`m${id}`, `Question ${id}?`)))));
  await shows('Question 1?');
  const seen = [];
  for (let i = 0; i < 6; i++) { const next = await page(`return $('#line li span').innerText`); await key('n'); assert.equal(await page(`return $('#front h2').innerText`), next); seen.push(await page(`return $('#front h2').innerText.match(/\\d/)[0]`)); }
  assert.deepEqual(seen, ['2', '3', '4', '5', '6', '1']);
});

test('a screen reader hears who asks, also when the number stays the same', async () => {
  await open(snapshot([waiting('1', question('m1', 'First?'))]));
  await until(`$('#say').textContent==='One chat is waiting for you. Chat 1: First?'`);
  publish(snapshot([waiting('2', question('m2', 'Second?'))]));
  await until(`$('#say').textContent==='One chat is waiting for you. Chat 2: Second?'`);
});

test('a permission shows the exact command and where the chat is', async () => {
  const q = { ...question('m1', 'Wants your permission: Clean up'), kind: 'permission', held: null, parts: [], detail: 'rm -rf build &&\n  npm run migrate' };
  await open(snapshot([{ ...waiting('1', q), place: '~/code/shop', app: 'terminal' }]));
  await until(`$('#front .asks')`);
  assert.deepEqual(await page(`return [$('#front .asks').textContent,$('#front .where').innerText,$('#front [data-do=pick]')]`), [q.detail, 'In a terminal, in ~/code/shop', null]);
});

test('the first steps are shown once', async () => {
  await page(`localStorage.clear()`);
  hookOn = false;
  try {
    await open(snapshot([]));
    await until(`$('.welcome')`);
    assert.deepEqual(await page(`return [...document.querySelectorAll('.welcome [role=switch]')].map(e=>e.getAttribute('aria-checked'))`), ['false', 'false']);
    await page(`$('.welcome [data-name=hook]').click();`); await sleep(200);
    assert.deepEqual(posts, [{ path: '/api/hook', on: true }]);
    await page(`$('.welcome .main').click();`);
    await until(`!$('.welcome')`);
    await open(snapshot([])); await sleep(300);
    assert.equal(await page(`return Boolean($('.welcome'))`), false);
  } finally { hookOn = true; }
});

test('while the chats are being read the page says so and nothing else', async () => {
  await page(`localStorage.clear()`);
  await open({ ...snapshot([]), reading: { state: 'loading', unreadable: 0, reason: null } });
  await sleep(200);
  assert.deepEqual(await page(`return [$('#board').innerText.trim(),$('#front').innerText]`), ['Reading your chats', '']);
});

test('a notification about a chat that is gone opens its record', async () => {
  await open(snapshot([]), 8, '&job=old-1');
  await until(`$('#panel-title')?.innerText==='An old chat'`);
});

test('lists instead of the ship, and several questions under one headline', async () => {
  const q = { ...question('m1', '1. Colour? 2. Size?'), parts: ['Colour?', 'Size?'].map(text => ({ text, multi: text === 'Size?', options: [option('One'), option('Two')] })) };
  await open(snapshot([waiting('1', q)]));
  await shows('2 questions for you');
  assert.deepEqual(await page(`return [[...document.querySelectorAll('#front h3')].map(e=>e.innerText),$('#front .many').innerText]`), [['Colour?', 'Size?'], 'You can choose more than one.']);
  await page(`$('[data-do=settings]').click();`);
  await until(`$('[data-name=lists]')`);
  await page(`$('[data-name=lists]').click();`);
  assert.equal(await page(`return document.body.className.includes('compact')`), true);
  await page(`$('[data-name=lists]').click();`);
  assert.equal(await page(`return document.body.className.includes('compact')`), false);
});

test('pages left behind give their connection back', async () => { // six of them would block the seventh
  for (let i = 0; i < 8; i++) { await open(snapshot([waiting('1', question('m1', `Page ${i}?`))])); await shows(`Page ${i}?`); }
  await sleep(300);
  assert.equal(streams.size, 1);
  publish(snapshot([waiting('1', question('m2', 'Still live?'))]));
  await shows('Still live?');
});
