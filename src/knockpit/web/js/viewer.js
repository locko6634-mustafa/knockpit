// Shows a file that a chat sent. Pages run in a sandbox without scripts.
import { h, $ } from './dom.js';
import { t } from './i18n.js';
import { get, file } from './net.js';

const box = $('#viewer');
let turn = 0; // a slow file must not replace one opened later

const table = v => v.sheets.map(s => h`<h3>${s.name}</h3><div class="table"><table>${s.rows.map(r => h`<tr>${r.map(x => h`<td>${x}</td>`)}</tr>`)}</table></div>`);
const text = v => v.paragraphs.map(p => p.kind === 'heading' ? h`<h3>${p.text}</h3>` : h`<p>${p.kind === 'bullet' ? '• ' : ''}${p.text}</p>`);
async function content(job, id, name, kind) {
  const url = file(job, id);
  if (kind === 'video') return h`<video src="${url}" controls autoplay playsinline></video>`;
  if (kind === 'audio') return h`<audio src="${url}" controls autoplay></audio>`;
  if (kind === 'image') return h`<img src="${url}" alt="${name}">`;
  if (kind === 'pdf') return h`<iframe src="${url}" title="${name}"></iframe>`;
  if (kind === 'page') return h`<p class="hint">${t('ui.view.page')}</p><iframe src="${url}" sandbox="" title="${name}"></iframe>`;
  const v = await get(`/api/preview/${encodeURIComponent(job)}/${encodeURIComponent(id)}`);
  return h`${v.cut && h`<p class="hint">${t('ui.view.cut')}</p>`}${v.kind === 'text' ? h`<pre>${v.text}</pre>` : v.kind === 'table' ? table(v) : text(v)}`;
}
export async function view({ job, file: id, name, kind }) {
  const mine = ++turn;
  const show = inside => { if (mine === turn) box.innerHTML = String(h`<div class="top"><h2 id="viewer-title">${name}</h2><button type="button" class="small" data-do="reveal" data-job="${job}" data-file="${id}">${t('ui.reveal')}</button><button type="button" class="close" data-do="close" aria-label="${t('ui.close')}">×</button></div><div class="body ${kind}">${inside}</div>`); };
  show(h`<p>${t('ui.loading')}</p>`);
  if (!box.open) box.showModal();
  try {
    show(await content(job, id, name, kind));
    box.querySelector('video,audio,img')?.addEventListener('error', () => show(h`<p>${t('ui.view.failed')}</p>`));
  } catch (e) { show(h`<p class="failed">${e.message || t('error.offline')}</p>`); }
}
box.addEventListener('close', () => { turn++; box.innerHTML = ''; }); // stops playing sound
