// The real server with made-up chats and the real page together: what the other tests replace on one side is real on both here.
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test, { after, before } from 'node:test';
import { startChrome } from './chrome.mjs';

const root = fileURLToPath(new URL('../../', import.meta.url)), python = process.env.PYTHON || (process.platform === 'win32' ? 'py' : 'python3');
let folder, server, chrome, address;

before(async () => {
  folder = mkdtempSync(join(tmpdir(), 'knockpit-real-'));
  const claude = join(folder, 'claude'), made = spawnSync(python, ['-B', join(root, 'tests/fake_home.py'), claude, String(process.pid)], { encoding: 'utf8' });
  assert.equal(made.status, 0, made.stderr);
  server = spawn(python, ['-B', '-m', 'knockpit', '--no-window', '--port', '0'], { env: { ...process.env, PYTHONPATH: join(root, 'src'), PYTHONUNBUFFERED: '1', CLAUDE_CONFIG_DIR: claude, KNOCKPIT_HOME: join(folder, 'data') } });
  address = await new Promise((r, fail) => {
    let all = '';
    server.stdout.on('data', d => { all += d; const m = all.match(/http:\/\/\S+\?\S+(?=\s)/); if (m) r(m[0]); });
    server.on('exit', code => fail(new Error(`the server ended: ${code} ${all}`)));
  });
  chrome = await startChrome();
});
after(async () => {
  await chrome?.close();
  if (server) { const gone = new Promise(r => server.once('exit', r)); server.kill(); await gone; }
  try { rmSync(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }); } catch (e) { console.warn(`the folder stays behind: ${e.code}`); }
});

test('sign in, read the chats, open one, search', async () => {
  const { send, page, until } = chrome;
  await send('Page.navigate', { url: address });
  await until(`$('#front h2')?.innerText==='How many people should the recipes serve?'`, 'the question window is in front', 30);
  assert.equal(await page(`return location.search`), ''); // the ticket is gone from the address
  assert.match(await page(`return $('#board').innerText`), /are waiting for you/);
  await page(`$('#stations li button').click();`);
  await until(`$('#room').open && $('#room .steps li, #room .now')`);
  await page(`$('#room .close').click();`);
  await until(`!$('#room').open`);
  await page(`$('[data-do=search]').click(); type($('#search-text'),'watering');`);
  await until(`$('#panel [data-do=chat]')?.innerText.includes('Watering days')`, 'the search finds a chat', 20);
  await page(`$('#panel [data-do=chat]').click();`);
  await until(`$('#panel-title')?.innerText==='Watering days' && $('#panel').innerText.includes('Work out the watering days')`);
  await page(`$('#panel .close').click(); $('[data-do=settings]').click();`);
  await until(`$('#panel [data-name=hook]')?.getAttribute('aria-checked')==='false'`);
});
