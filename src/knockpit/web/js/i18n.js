// Texts live in i18n/*.json and are shared with the server.
export const LANGS = ['en', 'tr'];
const tables = {};
let table = {}, current = '';

export const lang = () => current;
export async function setLang(name) {
  name = LANGS.includes(name) ? name : 'en';
  if (name === current) return false;
  tables[name] ||= await (await fetch(`i18n/${name}.json`)).json();
  table = tables[name]; current = name;
  document.documentElement.lang = name;
  return true;
}
export function t(key, values = {}) {
  const text = (values.n === 1 && table[`${key}_one`]) || table[key] || key;
  return text.replace(/\{(\w+)\}/g, (all, k) => k in values ? values[k] : all);
}

// ---- times ----
const MIN = 6e4, HOUR = 36e5, DAY = 864e5;
const at = iso => iso ? Date.parse(iso) : NaN;
const cap = s => s.charAt(0).toLocaleUpperCase(current) + s.slice(1);

/** "14:20", "yesterday 14:20", "3 Jan 14:20" */
export function when(iso, now = Date.now()) {
  const d = at(iso);
  if (Number.isNaN(d)) return '';
  const clock = new Intl.DateTimeFormat(current, { hour: '2-digit', minute: '2-digit', hour12: false }).format(d);
  const days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / DAY);
  if (days === 0) return clock;
  return `${Math.abs(days) === 1 ? new Intl.RelativeTimeFormat(current, { numeric: 'auto' }).format(-days, 'day') : new Intl.DateTimeFormat(current, { day: 'numeric', month: 'short' }).format(d)} ${clock}`;
}
/** "just now", "5 minutes ago" */
export function ago(iso, now = Date.now()) {
  const d = now - at(iso);
  if (Number.isNaN(d)) return '';
  if (d < MIN) return t('ui.justnow');
  const f = new Intl.RelativeTimeFormat(current, { numeric: 'always' });
  return d < HOUR ? f.format(-Math.floor(d / MIN), 'minute') : d < DAY ? f.format(-Math.floor(d / HOUR), 'hour') : f.format(-Math.floor(d / DAY), 'day');
}
export const dayName = day => cap(new Intl.DateTimeFormat(current, { weekday: 'long', day: 'numeric', month: 'long' }).format(new Date(`${day}T12:00`)));
