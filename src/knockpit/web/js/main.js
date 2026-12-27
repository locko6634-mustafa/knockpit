import { $, h, patch } from './dom.js';
import { setLang, t, lang } from './i18n.js';
import { connect, get, post, isDemo } from './net.js';
import { arrange, giveLooks, keepPlaces, PODS, STATIONS } from './arrange.js';
import { makeScene, PLACES } from './scene.js';
import { answerDraft, ask, asked, begun, doing, draft, oneClick, pick, picks, size, typed } from './parts.js';
import { room } from './room.js';
import * as panels from './panels.js';
import { view } from './viewer.js';

const LOOKS = 15;
const store = { get: (k, or) => { try { return JSON.parse(localStorage.getItem(`knockpit.${k}`)) ?? or; } catch { return or; } }, set: (k, v) => { try { localStorage.setItem(`knockpit.${k}`, JSON.stringify(v)); } catch { /* private window */ } } };
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const dialogs = { room: $('#room'), panel: $('#panel'), viewer: $('#viewer') };
const scene = makeScene($('#deck'));
const looks = store.get('looks', {}), stationPlaces = new Map(), podPlaces = new Map();
let s = null, a = null, offline = false, stranger = false, picked = null, hook = null, about = null, usage = null, settingsError = '';
let motion = store.get('motion', true), opened = null, last = null, panel = null, wanted = new URLSearchParams(location.search).get('job');

const look = id => looks[id] ?? 0;
const job = id => s?.jobs.find(j => j.id === id);
const words = e => e.status === 0 ? t('error.offline') : e.message;

// ---- the ship ----
function board() {
  if (stranger) return h`<h1>Knockpit</h1><p>${t('ui.stranger')}</p>`;
  if (!s) return h`<h1>Knockpit</h1><p>${t(offline ? 'error.offline' : 'ui.loading')}</p>`;
  const { sure, maybe, problems } = a.counts;
  const title = sure ? t('ui.head.waiting', { n: sure }) : problems ? t('ui.head.problems', { n: problems }) : maybe ? t('ui.head.maybe', { n: maybe }) : a.working.length ? t('ui.head.busy') : s.jobs.length ? t('ui.head.quiet') : t('ui.head.empty');
  const count = (list, n) => n > 0 && h`<button type="button" data-do="list" data-list="${list}" data-k="c-${list}">${t(`ui.count.${list}`, { n })}</button>`;
  return h`<h1>${title}</h1><p>${offline ? h`<strong>${t('ui.offline')}</strong>` : h`${count('working', a.working.length)}${count('done', a.done.length)}${count('unclear', a.unclear.length)}`}${!s.jobs.length && !offline && t('ui.head.start')}</p>${s.reading.state !== 'ok' && h`<p class="notice">${s.reading.reason}</p>`}`;
}
function front() {
  const j = a?.front;
  if (!j) return '';
  const text = asked(j);
  return h`<article class="card look-${look(j.id)} ${j.status}" data-k="card-${j.id}"><p class="who"><button type="button" data-do="room" data-id="${j.id}" data-k="who-${j.id}">${j.name}</button><span>${j.projectName}</span></p><h2 class="${size(text)}">${text}</h2>
    ${j.status === 'waiting' ? ask(j, hook) : h`${j.problem?.detail && h`<p>${j.problem.detail}</p>`}<button type="button" class="small" data-do="room" data-id="${j.id}">${t('ui.look')}</button>`}</article>`;
}
const line = () => a?.line.length > 0 && h`<h2>${t('ui.next')}${a.lineMore > 0 && h` <button type="button" data-do="list" data-list="asking" data-k="linemore">${t('ui.more', { n: a.lineMore })}</button>`}</h2><ol>${a.line.map(j => h`<li data-k="q-${j.id}"><button type="button" class="look-${look(j.id)} ${j.status}" data-do="front" data-id="${j.id}" data-k="qb-${j.id}"><b>${j.name}</b><span>${asked(j)}</span></button></li>`)}</ol>`;
const stations = () => a?.working.length > 0 && h`<h2>${t('ui.working')}</h2><ul>${a.stations.map(j => h`<li class="at-${PLACES[stationPlaces.get(j.id)]} ${scene.arrived(j.id) ? '' : 'later'}" data-k="w-${j.id}"><button type="button" class="look-${look(j.id)}" data-do="room" data-id="${j.id}" data-k="wb-${j.id}" title="${j.projectName}: ${j.name}"><b>${j.name}</b><span>${doing(j)}</span></button></li>`)}</ul>${a.workingMore > 0 && h`<button type="button" class="chip" data-do="list" data-list="working">${t('ui.moreworking', { n: a.workingMore })}</button>`}`;
const shelf = () => a?.done.length > 0 && h`${a.fresh && h`<p class="fresh ${scene.arrived(a.fresh.id) ? '' : 'later'}" data-k="fresh-${a.fresh.id}"><b>${t('ui.fresh')}</b> ${a.fresh.name}</p>`}<h2>${t('ui.done')}${a.doneMore > 0 && h` <button type="button" data-do="list" data-list="done" data-k="donemore">${t('ui.more', { n: a.doneMore })}</button>`}</h2><ul>${a.shelf.map(j => h`<li data-k="d-${j.id}"><button type="button" class="look-${look(j.id)}" data-do="room" data-id="${j.id}" data-k="db-${j.id}"><b>${j.name}</b><span>${doing(j)}</span></button></li>`)}</ul>`;
const pods = () => a?.pods.length > 0 && h`<h2>${t('ui.asleep')}</h2><ul>${a.pods.map(j => h`<li class="pod-${podPlaces.get(j.id)} ${scene.arrived(j.id) ? '' : 'later'}" data-k="p-${j.id}"><button type="button" data-do="room" data-id="${j.id}" data-k="pb-${j.id}" title="${t('ui.asleep.title', { name: j.name })}">${j.name}</button></li>`)}</ul>${a.restingMore > 0 && h`<button type="button" class="chip" data-do="list" data-list="resting">${t('ui.moreasleep', { n: a.restingMore })}</button>`}`;
const bar = () => h`<b class="brand">Knockpit</b>${isDemo && h`<span class="demo">${t('ui.demo')}</span>`}<button type="button" data-do="new" data-k="new">${t('ui.new')}</button><button type="button" data-do="search" data-k="searchb">${t('ui.search')}</button><button type="button" data-do="settings" data-k="settings">${t('ui.settings')}</button>`;

// A click aimed at one question must not answer another that took its place in that moment.
const SETTLE = 500, seen = { front: { key: '', at: 0 }, room: { key: '', at: 0 } };
function note(where, j) {
  const key = j ? `${j.id} ${j.question?.mark}` : '';
  if (seen[where].key !== key) seen[where] = { key, at: performance.now() };
}
const meant = (e, j) => j?.question?.mark === e.dataset.mark && performance.now() - seen[e.closest('#room') ? 'room' : 'front'].at > SETTLE;

function drawShip() {
  const inert = stranger || !a;
  note('front', a?.front);
  patch($('#board'), board());
  for (const [id, part] of Object.entries({ front, line, stations, shelf, pods })) patch($(`#${id}`), inert ? '' : part() || '');
  patch($('#bar'), stranger ? '' : bar());
  document.body.classList.toggle('offline', offline || stranger);
  document.title = a?.counts.sure ? `(${a.counts.sure}) Knockpit` : 'Knockpit';
}
function drawDialogs() {
  if (opened && s) {
    const now = job(opened);
    last = now || last;
    note('room', last);
    if (last) patch(dialogs.room, room(last, { look, hook, settings: s.settings, gone: !now }));
  }
  if (!panel) return;
  const names = { working: 'working', done: 'done', unclear: 'unclear', asking: 'asking', resting: 'resting' };
  const make = {
    list: () => panels.jobList(t(`ui.list.${panel.list}`), a?.[names[panel.list]] || [], { look }),
    new: () => panels.start(s?.projects || [], s?.settings || {}, s?.upcoming),
    search: () => panels.search(panel), chat: () => panels.chat(panel),
    settings: () => panels.settings(s?.settings || {}, about, usage, motion, settingsError, s?.notifyError),
  }[panel.name];
  patch(dialogs.panel, make());
}
function draw() {
  if (s) {
    a = arrange(s.jobs, picked, Date.now());
    keepPlaces(stationPlaces, a.stations.map(j => j.id), STATIONS);
    keepPlaces(podPlaces, a.pods.map(j => j.id), PODS);
    giveLooks(looks, s.jobs.map(j => j.id), LOOKS);
    const roles = [
      ...a.stations.map(j => ({ id: j.id, role: 'work', place: stationPlaces.get(j.id) })), ...a.pods.map(j => ({ id: j.id, role: 'pod', place: podPlaces.get(j.id) })),
      ...a.line.map((j, i) => ({ id: j.id, role: 'line', place: i }))];
    if (a.front) roles.push({ id: a.front.id, role: 'front' });
    if (a.fresh) roles.push({ id: a.fresh.id, role: 'done' });
    scene.update(roles.map(r => ({ ...r, look: look(r.id) })), !motion || calm.matches);
    const known = Object.entries(looks);
    if (known.length > 400) { const live = new Set(s.jobs.map(j => j.id)); for (const [id] of known) if (!live.has(id)) delete looks[id]; }
    store.set('looks', looks);
  }
  drawShip(); drawDialogs();
}
let arrivals = '';
scene.onPlaced(() => { // labels appear when their person has arrived
  if (!a) return;
  const now = s.jobs.map(j => scene.arrived(j.id) ? 1 : 0).join('');
  if (now !== arrivals) { arrivals = now; drawShip(); }
});

// ---- dialogs ----
let from = null;
function show(which) {
  const d = dialogs[which];
  drawDialogs();
  if (!d.open) { from ||= document.activeElement?.getAttribute('data-k'); d.showModal(); }
  d.scrollTop = 0;
  d.querySelector('h2')?.focus({ preventScroll: true });
}
function openRoom(id) { if (!job(id)) return; opened = id; last = null; show('room'); }
function openPanel(p) { panel = p; show('panel'); }
dialogs.room.addEventListener('close', () => { opened = last = null; note('room', null); patch(dialogs.room, ''); });
dialogs.panel.addEventListener('close', () => { panel = null; draft('start').result = null; settingsError = ''; patch(dialogs.panel, ''); });
for (const d of Object.values(dialogs)) {
  d.addEventListener('pointerdown', e => { d.outside = e.target === d; });
  d.addEventListener('click', e => { if (d.outside && e.target === d) d.close(); });
  d.addEventListener('close', () => { if (from && !document.querySelector('dialog[open]')) { document.querySelector(`[data-k="${CSS.escape(from)}"]`)?.focus({ preventScroll: true }); from = null; } });
}

// ---- actions ----
async function send(d, path, body, quiet = false) {
  if (d.busy) return;
  d.busy = true; d.error = ''; draw();
  try { const r = await post(path, body); if (!quiet) d.result = r; } catch (e) { d.error = words(e); }
  d.busy = false; draw();
  if (document.activeElement === document.body) $('#front .who button')?.focus({ preventScroll: true }); // the button that was pressed is gone
  if (d.result) setTimeout(() => { d.result = null; draw(); }, 60_000);
}
const sendAnswer = j => { const p = picks(j); if (p) send(answerDraft(j), '/api/answer', { job: j.id, mark: j.question.mark, picks: p }); };
async function loadChat(id, back) {
  openPanel({ name: 'chat', id, back });
  const mine = panel;
  try { mine.data = await get(`/api/chat/${encodeURIComponent(id)}`); } catch (e) { mine.error = words(e); }
  if (panel === mine) drawDialogs();
}
async function find(query, before) {
  const p = panel, turn = p.turn = (p.turn || 0) + 1;
  p.query = query; p.error = '';
  try {
    const data = await get(query.trim().length > 1 ? `/api/search?q=${encodeURIComponent(query.trim())}` : `/api/history${before ? `?before=${before}` : ''}`);
    if (p.turn !== turn) return;
    p.data = before && p.data?.days ? { ...data, days: [...p.data.days, ...data.days], end: !data.days.length } : data;
  } catch (e) { p.error = words(e); }
  if (panel === p) drawDialogs();
}
async function change(work) {
  settingsError = '';
  try { await work(); } catch (e) { settingsError = words(e); }
  draw();
}
const saveSetting = (k, v) => change(async () => { s.settings = await post('/api/settings', { [k]: v }); await setLang(s.settings.lang); });

const actions = {
  room: d => openRoom(d.id),
  front: d => { picked = d.id; draw(); $('#front h2')?.scrollIntoView?.({ block: 'nearest' }); },
  list: d => openPanel({ name: 'list', list: d.list }),
  new: () => { Object.assign(draft('start'), { result: null, project: null }); openPanel({ name: 'new' }); },
  search: () => { openPanel({ name: 'search', query: '' }); $('#search-text').focus(); find(''); },
  older: () => find('', panel.data.days.at(-1).day),
  chat: d => { if (dialogs.room.open) dialogs.room.close(); loadChat(d.id, d.back ? panel : null); },
  back: () => { const p = panel.back; openPanel(p); if (p.query) $('#search-text').value = p.query; },
  settings: async () => {
    if (dialogs.room.open) dialogs.room.close();
    openPanel({ name: 'settings' });
    const [x, y] = await Promise.allSettled([get('/api/about'), get('/api/usage')]);
    if (x.value) { about = x.value; hook = about.hook; }
    usage = y.value || usage; drawDialogs();
  },
  close: (_, b) => b.closest('dialog').close(),
  pick: (d, b) => { const j = job(d.job); if (!meant(b, j)) return; pick(j, Number(d.part), Number(d.option)); if (oneClick(j.question)) sendAnswer(j); else draw(); },
  stop: d => send(draft(`message ${d.job}`), '/api/stop', { job: d.job }),
  dismiss: d => { const j = job(d.job); if (j?.question) send(answerDraft(j), '/api/dismiss', { job: j.id, mark: j.question.mark }, true); },
  view: d => view(d),
  reveal: async (d, b) => { try { if (!(await post('/api/reveal', { job: d.job, file: d.file })).opened) b.textContent = t('ui.reveal.not'); } catch (e) { b.textContent = words(e); } },
  copy: async (d, b) => { try { await navigator.clipboard.writeText(d.text); b.textContent = t('ui.copied'); } catch { b.textContent = t('ui.copy.failed'); } },
  usage: () => change(() => post('/api/usage-page', {})),
  toggle: d => {
    if (d.name === 'motion') { motion = !motion; store.set('motion', motion); draw(); }
    else if (d.name === 'hook') change(async () => { about = await post('/api/hook', { on: !hook.on }); hook = about.hook; });
    else saveSetting(d.name, !s.settings[d.name]);
  },
};
document.addEventListener('click', e => {
  const b = e.target.closest('[data-do]');
  if (b && !b.disabled) actions[b.dataset.do]?.(b.dataset, b);
});
document.addEventListener('change', e => { if (e.target.dataset.set) saveSetting(e.target.dataset.set, e.target.value); if (e.target.id === 'start-project') { draft('start').project = e.target.value; draw(); } });
let pause = 0;
document.addEventListener('input', e => {
  const f = e.target.form;
  if (f?.dataset.form === 'answer') { const j = job(f.dataset.job); if (j?.question?.mark === f.dataset.mark) { typed(j, Number(e.target.name), e.target.value); draw(); } }
  if (f?.dataset.form === 'search') { clearTimeout(pause); pause = setTimeout(() => panel?.name === 'search' && find(e.target.value), 250); }
});
document.addEventListener('submit', e => {
  e.preventDefault();
  const f = e.target, text = f.elements.text?.value.trim();
  if (f.dataset.form === 'answer') { const j = job(f.dataset.job); if (meant(f, j)) sendAnswer(j); }
  if (f.dataset.form === 'message' && text) send(draft(`message ${f.dataset.job}`), '/api/message', { job: f.dataset.job, text });
  if (f.dataset.form === 'start' && text) send(draft('start'), '/api/start', { project: f.elements.project.value, text });
});

// ---- size: the ship keeps its proportions; on small screens it becomes a strip above ordinary lists ----
function resize() {
  const scale = Math.min(innerWidth / 1366, (innerHeight - 40) / 728), small = scale < .74, zoom = Math.min(2.2, scale);
  document.body.classList.toggle('compact', small);
  document.body.classList.toggle('wide', !small);
  $('#ship').style.zoom = small ? '' : zoom;
  scene.resize((small ? .8 : 2 * zoom) * devicePixelRatio);
}
addEventListener('resize', resize);
calm.addEventListener('change', () => draw());

await setLang(isDemo ? new URLSearchParams(location.search).get('lang') || store.get('lang', 'en') : 'en');
resize(); draw();
connect({
  async data(next) {
    const before = s;
    if (a?.front && begun(a.front)) picked = a.front.id; // whoever is being answered stays in front
    s = next; offline = false;
    if (await setLang(s.settings.lang) && isDemo) store.set('lang', lang());
    draw();
    if (!before) get('/api/about').then(x => { about = x; hook = x.hook; draw(); }).catch(() => {});
    if (wanted) { const id = wanted; wanted = null; history.replaceState(null, '', location.pathname); openRoom(id); }
  },
  lost() { offline = true; draw(); },
  unknown() { stranger = true; draw(); },
});
setInterval(() => { if (!document.hidden && s) draw(); }, 30_000);
