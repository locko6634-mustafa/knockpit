// Where the data comes from: the local server, or made-up chats in the demo. The rest of the page does not know which.
const here = ['127.0.0.1', 'localhost'].includes(location.hostname);
export const isDemo = !here || new URLSearchParams(location.search).has('demo');
const POLL = 10_000, CHECK = 60_000, PATIENCE = 4_000, HIDDEN = 15_000;

export class ServerError extends Error {
  constructor(status, text) { super(text); this.status = status; }
}
async function ask(path, options) {
  let r;
  try { r = await fetch(path, { cache: 'no-store', signal: AbortSignal.timeout(20_000), ...options }); } catch { throw new ServerError(0, ''); }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new ServerError(r.status, body.error || `HTTP ${r.status}`);
  return body;
}
const live = {
  get: path => ask(path),
  post: (path, body) => ask(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  file: (job, file) => `/api/file/${encodeURIComponent(job)}/${encodeURIComponent(file)}`,
  /** Live stream; if it breaks the snapshot is polled, and if both are silent `lost` is told. Browsers allow six connections to a server, over all tabs
   *  and pages kept for the back button. So only a page that is looked at holds a stream; a hidden one asks now and then. */
  connect({ data, lost, unknown }) {
    let source, wait = 1000, latest = 0, open = false, silence = 0, next = 0, asking = false;
    const got = s => { clearTimeout(silence); silence = 0; latest = Date.now(); data(s); };
    const quiet = () => { silence ||= setTimeout(lost, latest ? PATIENCE : 0); };
    async function poll() {
      if (asking) return;
      asking = true;
      try { got(await live.get('/api/snapshot')); } catch (e) {
        if (e.status === 401) { clearTimeout(silence); silence = 0; unknown(); } else quiet(); // asked again: after a restart the window that `knockpit` opens lets this one in too
      } finally { asking = false; }
    }
    function check() {
      clearTimeout(next);
      const every = document.hidden ? HIDDEN : open ? CHECK : POLL;
      if (Date.now() - latest >= every - 500) poll();
      next = setTimeout(check, every);
    }
    function start() {
      if (document.hidden || source && source.readyState !== EventSource.CLOSED) return;
      source = new EventSource('/events');
      source.addEventListener('open', () => { open = true; wait = 1000; });
      source.addEventListener('snapshot', e => got(JSON.parse(e.data)));
      source.addEventListener('error', () => {
        if (open) { open = false; poll(); check(); }
        if (source.readyState === EventSource.CLOSED) { setTimeout(start, wait); wait = Math.min(wait * 2, 15_000); }
      });
    }
    function rest() { source?.close(); open = false; clearTimeout(next); next = setTimeout(check, HIDDEN); }
    function wake() { poll(); start(); clearTimeout(next); next = setTimeout(check, POLL); }
    document.addEventListener('visibilitychange', () => (document.hidden ? rest : wake)());
    addEventListener('pagehide', rest);
    addEventListener('pageshow', e => { if (e.persisted) wake(); });
    wake();
  },
};
const source = isDemo ? (await import('./demo.js')).default : live;
export const { get, post, file, connect } = source;
