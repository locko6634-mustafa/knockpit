// A real Chrome (or CHROME=path) without a window and with an empty profile, driven over its debugging port.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const program = [process.env.CHROME, '/usr/bin/google-chrome', '/usr/bin/chromium', 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'].find(p => p && existsSync(p));
export const sleep = ms => new Promise(r => setTimeout(r, ms));

export async function startChrome() {
  assert.ok(program, 'no Chrome found, set CHROME to its path');
  const profile = mkdtempSync(join(tmpdir(), 'knockpit-test-'));
  const browser = spawn(program, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run', '--disable-extensions',
    '--disable-component-update', '--disable-background-networking', ...(process.env.CI ? ['--no-sandbox'] : []), 'about:blank'], { stdio: 'ignore' });
  let target;
  for (let i = 0; i < 300 && !target; i++) {
    await sleep(100);
    try {
      const port = readFileSync(join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0];
      target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page');
    } catch { /* not up yet */ }
  }
  if (!target) browser.kill();
  assert.ok(target, 'Chrome did not start');
  const ws = new WebSocket(target.webSocketDebuggerUrl), waits = new Map();
  let count = 0;
  await new Promise(r => { ws.onopen = r; });
  ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id) { waits.get(d.id)?.(d); waits.delete(d.id); } };
  const send = (method, params = {}) => new Promise(r => { waits.set(++count, r); ws.send(JSON.stringify({ id: count, method, params })); });
  /** Runs in the page; `$` finds an element. */
  const page = async code => {
    const r = await send('Runtime.evaluate', { expression: `(async()=>{const $=(s)=>document.querySelector(s);const type=(e,v)=>{e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}))};${code}})()`, awaitPromise: true, returnByValue: true });
    if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || 'error in the page');
    return r.result.result.value;
  };
  const until = async (code, what = code, seconds = 8) => {
    for (const end = Date.now() + seconds * 1000; Date.now() < end;) { if (await page(`return Boolean(${code})`)) return; await sleep(50); }
    assert.fail(`never true: ${what}`);
  };
  const close = async () => {
    const gone = new Promise(r => browser.once('exit', r));
    send('Browser.close');
    await Promise.race([gone, sleep(5000)]);
    browser.kill();
    try { rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }); }
    catch (e) { console.warn(`the profile stays behind: ${e.code}`); } // on Windows a helper of Chrome can hold it a little longer; no test depends on it
  };
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 1366, height: 768, deviceScaleFactor: 1, mobile: false });
  return { send, page, until, close };
}
