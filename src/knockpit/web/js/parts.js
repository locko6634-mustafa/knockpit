// Pieces of HTML used on the ship and in the dialogs.
import { h } from './dom.js';
import { t, ago, when } from './i18n.js';

// What the person picked or typed but has not sent yet, and what became of it. Keyed by question, so a new question starts empty.
const drafts = new Map();
const keyOf = job => `${job.id} ${job.question?.mark}`;
export function draft(key) {
  if (!drafts.has(key)) drafts.set(key, { picks: [], text: '', result: null, error: '', busy: false });
  return drafts.get(key);
}
export const answerDraft = job => draft(keyOf(job));
/** Has the person started to answer? */
export const begun = job => Boolean(job.question) && answerDraft(job).picks.some(p => p && (p.options.length || p.text));
export function pick(job, part, option) {
  const p = answerDraft(job).picks[part] ||= { options: [], text: '' }, multi = job.question.parts[part].multi;
  p.options = p.options.includes(option) ? p.options.filter(i => i !== option) : multi ? [...p.options, option] : [option];
  if (!multi) p.text = '';
}
export function typed(job, part, text) {
  const p = answerDraft(job).picks[part] ||= { options: [], text: '' };
  p.text = text;
  if (text.trim() && !job.question.parts[part].multi) p.options = [];
}
/** Picks as the server wants them, or null while a part has no answer. */
export function picks(job) {
  const all = job.question.parts.map((_, i) => answerDraft(job).picks[i] || { options: [], text: '' });
  return all.every(p => p.options.length || p.text.trim()) ? all.map(p => ({ options: p.options, text: p.text.trim() })) : null;
}
/** One plain question: a click on an option is the answer. */
export const oneClick = q => q.parts.length === 1 && !q.parts[0].multi;
const single = q => q.parts.length === 1 && q.parts[0].multi; // its own answer and the button share a line
export const answerable = q => Boolean(q.held || !q.window && q.kind !== 'permission');

const lines = text => String(text).split(/\n+/).filter(Boolean).map(x => h`<p>${x}</p>`);
export const size = text => text.length > 260 ? 'long' : text.length > 110 ? 'medium' : '';

/** What happened after the person sent something. */
export function outcome(d) {
  if (d.error) return h`<p class="failed" role="alert">${d.error}</p>`;
  const r = d.result;
  if (!r) return '';
  if (r.way === 'direct') return h`<p class="sent" role="status">${t('ui.sent.direct')}</p>`;
  if (r.way === 'demo') return h`<p class="sent" role="status">${t('ui.sent.demo')}</p>`;
  if (r.way === 'chat') return h`<div class="sent" role="status"><p>${t(r.opened ? 'ui.sent.chat' : 'ui.sent.closed')}</p><button type="button" class="small" data-do="copy" data-text="${r.text}">${t('ui.copytext')}</button></div>`;
  return h`<div class="sent" role="status"><p>${t(r.text ? 'ui.sent.terminal' : 'ui.sent.stop')}</p>${r.text && h`<pre>${r.text}</pre><button type="button" class="small" data-do="copy" data-text="${r.text}">${t('ui.copytext')}</button>`}
    ${r.text && h`<pre>${r.command}</pre><button type="button" class="small" data-do="copy" data-text="${r.command}">${t('ui.copycommand')}</button>`}</div>`;
}

function part(job, p, i, d) {
  const q = job.question, mine = d.picks[i] || { options: [], text: '' }, click = oneClick(q), many = q.parts.length > 1, can = answerable(q);
  const inside = o => h`<b>${o.name}</b>${o.recommended && h`<em>${t('ui.recommended')}</em>`}${o.description && h`<span>${o.description}</span>`}`;
  const id = `o-${job.id}-${i}`;
  return h`${many && h`<h3>${p.text}</h3>`}${p.multi && can && p.options.length > 0 && h`<p class="many">${t('ui.many')}</p>`}
    ${p.options.length > 0 && h`<ul class="options ${p.options.length > 4 ? 'dense' : ''}">${p.options.map((o, n) => h`<li>${can
      ? h`<button type="button" data-k="${id}-${n}" class="${o.recommended ? 'best' : ''} ${mine.options.includes(n) ? 'chosen' : ''}" data-do="pick" data-job="${job.id}" data-mark="${q.mark}" data-part="${i}" data-option="${n}" ${click ? '' : h`aria-pressed="${String(mine.options.includes(n))}"`} ${d.busy ? h`disabled` : ''}>${inside(o)}</button>`
      : h`<div class="${o.recommended ? 'best' : ''}">${inside(o)}</div>`}</li>`)}</ul>`}
    ${can && !single(q) && own(p, id, i, click, mine.text)}`;
}
const own = (p, id, i, click, text) => h`<label class="own"><span class="hidden">${t('ui.own')}</span><input data-k="${id}-own" data-value="${text}" name="${i}" maxlength="2000" autocomplete="off" placeholder="${t(p.options.length ? 'ui.own.or' : 'ui.own')}">${click && h`<button type="submit" class="small">${t('ui.send')}</button>`}</label>`;
/** The question of a waiting chat with everything needed to answer it. */
export function ask(job, hook) {
  const q = job.question, d = answerDraft(job);
  if (d.result) return outcome(d);
  return h`${q.reason && h`<div class="reason">${lines(q.reason)}</div>`}
    ${q.detail && h`<pre class="asks" tabindex="0" aria-label="${t('ui.asks')}">${q.detail}</pre>`}
    <form class="answer" data-form="answer" data-job="${job.id}" data-mark="${q.mark}" data-k="f-${job.id}-${q.mark}">
      ${q.parts.map((p, i) => part(job, p, i, d))}
      ${answerable(q) && !oneClick(q) && h`<div class="last">${single(q) && own(q.parts[0], `o-${job.id}-0`, 0, false, d.picks[0]?.text || '')}<button type="submit" class="main" ${picks(job) && !d.busy ? '' : h`disabled`}>${t(single(q) ? 'ui.send' : 'ui.sendanswer')}</button></div>`}
    </form>${outcome(d)}
    ${!answerable(q) && h`${place(job)}<p class="hint">${t('ui.inchat')} ${q.kind === 'question' && hook && !hook.on && h`<button type="button" class="link" data-do="settings">${t('ui.turnon')}</button>`}</p>`}
    ${q.certain === false && h`<p class="hint">${t('ui.maybe')} <button type="button" class="link" data-do="dismiss" data-job="${job.id}">${t('ui.notquestion')}</button></p>`}`;
}
/** The headline over a question; several questions in one window are listed below it. */
export const headline = job => job.question?.parts.length > 1 ? t('ui.questions', { n: job.question.parts.length }) : asked(job);
export const asked = job => job.status === 'problem' ? job.problem?.text || t('problem.unknown') : job.question?.text || t('waiting.input');

/** Where to find the chat itself. */
export const place = job => job.place && h`<p class="where">${t(job.app ? `ui.where.${job.app}` : 'ui.where')} <b>${job.place}</b></p>`;

/** One line about what a chat is doing. */
export function doing(job) {
  if (job.status === 'waiting' || job.status === 'problem') return asked(job);
  if (job.status === 'working') return job.steps.find(s => s.state === 'now')?.text || job.current?.text || t('current.work');
  if (job.status === 'done') return job.result || t('ui.done.nosummary');
  return t('ui.unclear.short');
}
export const stateLine = job => t(`ui.state.${job.status}`, { ago: ago(job.since), when: when(job.since) });

const FILE = { video: 'ui.play', audio: 'ui.play' };
export const fileList = (job, list) => h`<ul class="files">${list.map(f => h`<li data-k="d-${f.id || f.name}"><span><b>${f.name}</b>${f.exists ? t(`ui.kind.${f.kind}`) : t('ui.missing')}</span>
  ${f.exists && f.id && f.preview && h`<button type="button" class="small" data-do="view" data-job="${job}" data-file="${f.id}" data-name="${f.name}" data-kind="${f.preview}">${t(FILE[f.preview] || 'ui.open')}</button>`}
  ${f.exists && f.id && h`<button type="button" class="small quiet" data-do="reveal" data-job="${job}" data-file="${f.id}">${t('ui.reveal')}</button>`}</li>`)}</ul>`;
