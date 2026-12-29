// One chat up close.
import { h } from './dom.js';
import { t, ago, when } from './i18n.js';
import { answerable, ask, asked, draft, fileList, headline, outcome, place, size, stateLine } from './parts.js';

const steps = job => job.steps.length > 0 && h`<h3>${t('ui.steps')}</h3><ol class="steps">${job.steps.map(s => h`<li class="${s.state}"><span class="hidden">${t(`ui.step.${s.state}`)}</span>${s.text}</li>`)}</ol>`;
const helpers = job => job.helpers.length > 0 && h`<h3>${t('ui.helpers')}</h3><ul class="helpers">${job.helpers.map(x => h`<li><b>${x.name}</b> ${t(`ui.helper.${x.state}`)}</li>`)}</ul>`;
const files = job => job.files.length > 0 && h`<h3>${t('ui.files')}</h3>${fileList(job.id, job.files)}${job.filesNote && h`<p class="hint">${job.filesNote}</p>`}`;

function message(job, settings) {
  const d = draft(`message ${job.id}`);
  return h`<form class="message" data-form="message" data-job="${job.id}" data-k="m-${job.id}"><h3><label for="message-text">${t('ui.message')}</label></h3>
    ${outcome(d)}<p class="hint">${t(settings.openIn === 'terminal' ? 'ui.message.terminal' : 'ui.message.desktop')}</p>
    <textarea id="message-text" name="text" rows="2" maxlength="2000" data-k="mt-${job.id}" data-value="${d.text}"></textarea>
    <div class="row"><button type="submit" class="small">${t('ui.send')}</button>${job.status === 'working' && h`<button type="button" class="small quiet" data-do="stop" data-job="${job.id}">${t('ui.stop')}</button>`}</div></form>`;
}
function main(job, ctx) {
  if (job.status === 'waiting') return ask(job, ctx.hook);
  if (job.status === 'problem') return job.problem?.detail && h`<p>${job.problem.detail}</p>`;
  if (job.status === 'working') return job.current && h`<p class="now">${job.current.text}<small>${ago(job.current.time)}</small></p>`;
  if (job.status === 'unclear') return h`<p>${t('ui.unclear')}</p>`;
  return h`<p class="result">${job.result || t('ui.done.nosummary')}</p><p class="hint">${t('ui.done.claim')}</p>`;
}
export function room(job, ctx) {
  const title = job.status === 'waiting' ? headline(job) : job.status === 'problem' ? asked(job) : job.name;
  return h`<div class="top look-${ctx.look(job.id)}"><span class="face"></span><p><b>${job.name}</b>${job.projectName}</p><button type="button" class="close" data-do="close" data-k="close" aria-label="${t('ui.close')}">×</button></div>
    ${ctx.gone && h`<p class="notice">${t('ui.gone')}</p>`}
    <div class="body" data-k="b-${job.id}"><h2 id="room-title" tabindex="-1" class="${size(title)}">${title}</h2><p class="state ${job.status}">${stateLine(job)}</p>
    ${main(job, ctx)}${!(job.question && !answerable(job.question)) && place(job)}${files(job)}${steps(job)}${helpers(job)}${message(job, ctx.settings)}
    <div class="foot"><span>${job.start ? t('ui.started', { when: when(job.start) }) : ''}</span><button type="button" class="link" data-do="chat" data-id="${job.id}">${t('ui.read')}</button></div></div>`;
}
