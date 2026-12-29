// Lists, search and history, a new chat, settings.
import { h } from './dom.js';
import { t, when, dayName, LANGS, lang } from './i18n.js';
import { doing, draft, fileList, outcome, stateLine } from './parts.js';
import { isDemo } from './net.js';

const head = (title, back) => h`<div class="top">${back && h`<button type="button" class="link" data-do="back">${t('ui.back')}</button>`}<h2 id="panel-title" tabindex="-1">${title}</h2><button type="button" class="close" data-do="close" data-k="close" aria-label="${t('ui.close')}">×</button></div>`;

export const jobList = (title, jobs, ctx) => h`${head(title)}<div class="body">${jobs.length ? h`<ul class="jobs">${jobs.map(j => h`<li data-k="j-${j.id}"><button type="button" class="look-${ctx.look(j.id)}" data-do="room" data-id="${j.id}" data-k="jb-${j.id}"><b>${j.name}</b><i>${j.projectName}</i><span>${doing(j)}</span><small>${stateLine(j)}</small></button></li>`)}</ul>` : h`<p>${t('ui.list.empty')}</p>`}</div>`;

export function start(projects, settings, upcoming) {
  const d = draft('start');
  d.project ||= projects[0]?.id; // what is shown is what is chosen, also when the list changes its order later
  return h`${head(t('ui.new'))}<div class="body">${d.result ? h`<p class="sent" role="status">${t(d.result.opened ? 'ui.new.opened' : 'ui.new.closed')}</p><button type="button" class="small" data-do="copy" data-text="${d.result.text}">${t('ui.copytext')}</button>`
    : projects.length ? h`<form data-form="start"><label for="start-project">${t('ui.project')}</label><select id="start-project" name="project" data-value="${d.project}">${projects.map(p => h`<option value="${p.id}" data-k="${p.id}">${p.name}</option>`)}</select>
      <label for="start-text">${t('ui.new.what')}</label><textarea id="start-text" name="text" rows="4" maxlength="2000" data-k="start-text" data-value="${d.text}"></textarea>${outcome(d)}
      <p class="hint">${t(settings.openIn === 'terminal' ? 'ui.new.terminal' : 'ui.new.desktop')}</p><button type="submit" class="main">${t('ui.new.open')}</button></form>` : h`<p>${t('ui.new.none')}</p>`}
    ${upcoming?.length > 0 && h`<h3>${t('ui.upcoming')}</h3><ul class="upcoming">${upcoming.map(u => h`<li><b>${when(u.time)}</b> ${u.title}</li>`)}</ul>`}</div>`;
}

const chatRow = (c, time, extra) => h`<li><button type="button" data-do="chat" data-id="${c.id}" data-back="1"><b>${c.name}</b><i>${c.projectName}</i>${extra}<small>${time}</small></button></li>`;
function snippet(text, words) { // marks the words without building HTML by hand
  const low = text.toLocaleLowerCase(), spots = words.map(w => [low.indexOf(w.toLocaleLowerCase()), w.length]).filter(([i]) => i >= 0).sort((a, b) => a[0] - b[0]);
  const out = [];
  let at = 0;
  for (const [i, n] of spots) if (i >= at) { out.push(text.slice(at, i), h`<mark>${text.slice(i, i + n)}</mark>`); at = i + n; }
  return [...out, text.slice(at)];
}
export function search(s) {
  const index = s.data?.index, words = s.query.trim().split(/\s+/).filter(Boolean);
  return h`${head(t('ui.search'))}<div class="body"><form data-form="search" role="search"><label for="search-text">${t('ui.search.label')}</label><input id="search-text" type="search" name="q" maxlength="200" autocomplete="off" data-k="search"></form>
    ${index && !index.ready && index.total > 0 && h`<p class="hint">${t('ui.search.reading', { read: index.read, total: index.total })}</p>`}
    ${s.error ? h`<p class="failed" role="alert">${s.error}</p>` : s.data?.results ? h`<p class="hint" role="status">${s.data.results.length ? t('ui.search.found', { n: s.data.results.length }) : t('ui.search.none')}</p><ul class="jobs">${s.data.results.map(r => chatRow(r, when(r.time), h`<span>${r.who === 'you' ? h`${t('ui.you')}: ` : ''}${snippet(r.snippet || '', words)}</span>`))}</ul>`
    : s.data?.days ? h`${!s.data.days.length && h`<p>${t('ui.history.none')}</p>`}${s.data.days.map(d => h`<h3>${dayName(d.day)}</h3><ul class="jobs">${d.chats.map(c => chatRow(c, `${when(c.first)} - ${when(c.last)}`, h`<span>${t('ui.messages', { n: c.messages })}</span>`))}</ul>`)}${s.data.days.length > 0 && !s.data.end && h`<button type="button" class="small" data-do="older">${t('ui.older')}</button>`}` : h`<p>${t('ui.loading')}</p>`}</div>`;
}
export function chat(s) {
  const c = s.data;
  return h`${head(c?.name || t('ui.chat'), s.back)}<div class="body">${s.error ? h`<p class="failed" role="alert">${s.error}</p>` : !c ? h`<p>${t('ui.loading')}</p>`
    : h`<p class="hint">${c.projectName}, ${when(c.first)}</p><p class="row"><button type="button" class="small" data-do="copy" data-text="${c.command}">${t('ui.copycommand')}</button><code>${c.command}</code></p>
      ${c.files.length > 0 && h`<h3>${t('ui.files')}</h3>${fileList(c.id, c.files)}`}
      <ol class="talk">${c.messages.map(m => h`<li class="${m.who}"><small>${t(m.who === 'you' ? 'ui.you' : 'ui.claude')}, ${when(m.time)}</small><p>${m.text}</p></li>`)}</ol>`}</div>`;
}

const toggle = (name, on, title, text) => h`<button type="button" class="toggle" role="switch" aria-checked="${String(on)}" data-do="toggle" data-name="${name}" data-k="s-${name}"><b>${title}</b><span>${text}</span><i></i></button>`;
const KEYS = ['1 - 9', 'N', '/', 'Ctrl + Enter', 'Esc'];
/** First steps, shown while nobody needs the person. */
export const welcome = (s, about) => h`<article class="card welcome" data-k="welcome"><h2 tabindex="-1">${t('ui.welcome')}</h2>
  <p>${t(about.claude.found ? 'ui.welcome.found' : 'ui.welcome.missing', { folder: about.claude.folder })}</p>
  <div class="body">${toggle('hook', about.hook.on, t('ui.hook'), t(about.hook.on ? 'ui.hook.on' : 'ui.hook.off', { file: about.hook.file }))}${about.hook.error && h`<p class="failed">${about.hook.error}</p>`}
  ${toggle('notify', s.notify, t('ui.notify'), t('ui.notify.text'))}</div>
  <button type="button" class="main" data-do="welcomed">${t('ui.welcome.ok')}</button></article>`;
export function settings(s, about, usage, here, error, notifyError) {
  const hook = about?.hook, limit = usage?.limits?.[0];
  return h`${head(t('ui.settings'))}<div class="body settings">${error && h`<p class="failed" role="alert">${error}</p>`}
    ${hook && toggle('hook', hook.on, t('ui.hook'), hook.on ? t('ui.hook.on', { file: hook.file }) : t('ui.hook.off', { file: hook.file }))}${hook?.error && h`<p class="failed">${hook.error}</p>`}
    ${toggle('notify', s.notify, t('ui.notify'), t('ui.notify.text'))}${notifyError && h`<p class="failed">${notifyError}</p>`}
    ${s.notify && toggle('notifyMaybe', s.notifyMaybe, t('ui.notifymaybe'), t('ui.notifymaybe.text'))}
    ${toggle('motion', here.motion, t('ui.motion'), t('ui.motion.text'))}
    ${toggle('lists', here.lists, t('ui.lists'), t('ui.lists.text'))}
    ${toggle('keys', here.keys, t('ui.keys'), t('ui.keys.text'))}${here.keys && h`<dl class="keys">${KEYS.map((k, i) => h`<dt><kbd>${k}</kbd></dt><dd>${t(`ui.key.${i}`)}</dd>`)}</dl>`}
    <label for="set-open">${t('ui.openin')}</label><select id="set-open" data-set="openIn"><option value="desktop" ${s.openIn === 'desktop' ? h`selected` : ''}>${t('ui.openin.desktop')}</option><option value="terminal" ${s.openIn === 'terminal' ? h`selected` : ''}>${t('ui.openin.terminal')}</option></select>
    <label for="set-lang">${t('ui.lang')}</label><select id="set-lang" data-set="lang">${LANGS.map(l => h`<option value="${l}" ${l === lang() ? h`selected` : ''}>${{ en: 'English', tr: 'Türkçe' }[l]}</option>`)}</select>
    <h3>${t('ui.usage')}</h3><p>${limit ? t('ui.usage.hit', { when: when(limit.time) }) : t('ui.usage.none')} ${limit?.resets && t('problem.resets', { time: limit.resets })}</p><button type="button" class="small" data-do="usage">${t('ui.usage.open')}</button>
    <h3>${t('ui.privacy')}</h3><p>${t(isDemo ? 'ui.privacy.demo' : 'ui.privacy.text')}</p><p class="hint">Knockpit ${about?.version || ''}</p></div>`;
}
