// The only place where text becomes HTML. Every value put into h`...` is escaped; only parts made by h pass as they are.
class Html {
  constructor(text) { this.text = text; }
  toString() { return this.text; }
}
const CODES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function write(value) {
  if (value instanceof Html) return value.text;
  if (Array.isArray(value)) return value.map(write).join('');
  if (value == null || value === false) return '';
  return String(value).replace(/[&<>"']/g, c => CODES[c]);
}
export const h = (parts, ...values) => new Html(parts.reduce((all, p, i) => all + p + (i < values.length ? write(values[i]) : ''), ''));

// patch(): changes only the nodes that differ, so focus, scrolling, typed text and playing media stay where they are.
const key = n => n.nodeType === 1 ? n.getAttribute('data-k') : null;
const same = (a, b) => a.nodeType === b.nodeType && a.nodeName === b.nodeName && key(a) === key(b);

function node(old, fresh) {
  if (old.nodeType !== 1) {
    if (old.nodeValue !== fresh.nodeValue) old.nodeValue = fresh.nodeValue;
    return;
  }
  for (const { name } of [...old.attributes]) if (!fresh.hasAttribute(name)) old.removeAttribute(name);
  for (const { name, value } of fresh.attributes) if (old.getAttribute(name) !== value) old.setAttribute(name, value);
  children(old, fresh);
}
function children(old, fresh) {
  let at = old.firstChild;
  for (const n of [...fresh.childNodes]) {
    let e = at;
    if (key(n)) while (e && !same(e, n)) e = e.nextSibling;
    if (e && same(e, n)) {
      if (e === at) at = at.nextSibling;
      else old.insertBefore(e, at);
      node(e, n);
    } else {
      old.insertBefore(n, at);
      if (at && !key(at) && !key(n)) { const next = at.nextSibling; at.remove(); at = next; }
    }
  }
  while (at) { const next = at.nextSibling; at.remove(); at = next; }
}

const last = new WeakMap();
/** Makes the inside of `root` equal to `html`. */
export function patch(root, html) {
  const text = String(html);
  if (last.get(root) === text) return;
  last.set(root, text);
  const t = document.createElement('template');
  t.innerHTML = text;
  const focused = root.contains(document.activeElement) ? document.activeElement : null, k = focused?.getAttribute('data-k');
  children(root, t.content);
  for (const e of root.querySelectorAll('[data-value]')) if (e.value !== e.dataset.value) e.value = e.dataset.value; // a field shows what is kept for it, wherever it is drawn
  if (focused && document.activeElement !== focused) {
    (focused.isConnected ? focused : k && root.querySelector(`[data-k="${CSS.escape(k)}"]`))?.focus?.({ preventScroll: true });
  }
}
export const $ = (s, root = document) => root.querySelector(s);
