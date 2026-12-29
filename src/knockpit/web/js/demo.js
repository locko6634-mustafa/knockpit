// Made-up chats that live only in this page. Nothing is read, sent or opened. `?jobs=3..15` shows a quiet or a busy day, `?still` stops the story.
import { t } from './i18n.js';

const query = new URLSearchParams(location.search), MIN = 6e4;
let language = 'en';
const L = pair => Array.isArray(pair) ? pair[language === 'tr' ? 1 : 0] : pair;
const opt = (en, tr, den, dtr) => ({ name: [en, tr], text: [den, dtr] });

// name, project, steps, result, question
const CREW = [
  { name: ['Member sign-in page', 'Üye giriş sayfası'], project: 'book-club', steps: [['Read the current pages', 'Var olan sayfaları oku'], ['Build the sign-in page', 'Giriş sayfasını kur'], ['Try it on a phone', 'Telefonda dene']], result: ['Members can sign in, tried on two phones', 'Üyeler giriş yapabiliyor, iki telefonda denendi'],
    ask: { text: ['How should members sign in?', 'Üyeler nasıl giriş yapsın?'], why: ['The page is ready, this is the last step.', 'Sayfa hazır, son adım bu.'], options: [opt('With a link by email', 'E-posta bağlantısıyla', 'No forgotten passwords.', 'Şifre unutma derdi olmaz.'), opt('With a password', 'Şifreyle', 'Familiar, but needs a reset page too.', 'Alışıldık, ama sıfırlama sayfası da gerekir.')] } },
  { name: ['Recipe portions', 'Tarif ölçüleri'], project: 'recipe-book', steps: [['Collect the 86 recipes', '86 tarifi topla'], ['Even out the amounts', 'Ölçüleri eşitle'], ['Rebuild the shopping list', 'Alışveriş listesini yenile']], result: ['All 86 recipes use the same portions', '86 tarifin ölçüsü eşitlendi'], file: 'portions.csv',
    ask: { text: ['How many people should the recipes serve?', 'Tarifler kaç kişilik yazılsın?'], why: ['The amounts in 86 recipes do not match.', '86 tarifin ölçüleri birbirini tutmuyor.'], options: [opt('All for 4 people', 'Hepsi 4 kişilik', 'The size people search for most.', 'En çok aranan ölçü bu.'), opt('For 2 people', '2 kişilik', 'Fits small homes, some amounts get odd.', 'Küçük evlere uyar, bazı ölçüler küsuratlı kalır.'), opt('Let the reader choose', 'Okuyan seçsin', 'Most flexible, takes one more day.', 'En esneği, bir gün daha ister.')] } },
  { name: ['Climbs on the map', 'Haritada yokuşlar'], project: 'bike-map', steps: [['Load the height data', 'Yükseklik verisini yükle'], ['Colour the climbs', 'Yokuşları renklendir'], ['Check the legend', 'Açıklamayı denetle']], result: ['Every climb has its colour on the map', 'Yokuşlar haritada renkli'],
    ask: { text: ['Should dirt roads be on the map?', 'Toprak yollar haritada görünsün mü?'], why: ['41 dirt roads were found.', '41 toprak yol bulundu.'], options: [opt('Show them dashed', 'Kesik çizgiyle görünsün', 'Road cyclists avoid them, others find them.', 'Yol bisikletçisi uzak durur, dağcı bulur.'), opt('Hide them', 'Gizlensin', 'The map stays simple.', 'Harita sade kalır.')] } },
  { name: ['200 new questions', '200 yeni soru'], project: 'quiz-night', steps: [['Write the questions', 'Soruları yaz'], ['Play a test round', 'Deneme turu oyna'], ['Fix the hard ones', 'Zor olanları düzelt']], result: ['200 questions added, test round played', '200 soru eklendi, deneme turu oynandı'],
    ask: { text: ['Which rounds should the quiz have, so that the whole evening stays under two hours?', 'Yarışmada hangi turlar olsun ki bütün akşam iki saati geçmesin?'], multi: true, why: ['Each round adds about ten minutes.', 'Her tur yaklaşık on dakika ekler.'], options: [opt('Music', 'Müzik', 'Guess the song.', 'Şarkıyı bil.'), opt('Pictures', 'Resimler', 'Zoomed-in photos.', 'Yakından çekilmiş kareler.'), opt('Fast answers', 'Hızlı cevap', 'First one wins.', 'İlk bilen kazanır.')] } },
  { name: ['Episode transcripts', 'Bölüm dökümleri'], project: 'podcast-archive', steps: [['Transcribe 32 episodes', '32 bölümü yazıya dök'], ['Mark the speakers', 'Konuşanları işaretle'], ['Build the index', 'Dizini kur']], result: ['32 episodes can be searched', '32 bölümün içinde aranabiliyor'], helpers: 3,
    ask: { text: ['How should the episodes be sorted?', 'Bölümler neye göre sıralansın?'], why: ['All 32 transcripts are done.', '32 bölümün dökümü bitti.'], options: [opt('By topic', 'Konuya göre', 'Newcomers find what they want.', 'Yeni gelen aradığını bulur.'), opt('By date', 'Tarihe göre', 'What regulars are used to.', 'Eski dinleyici alışkın.')] } },
  { name: ['Watering days', 'Sulama günleri'], project: 'plant-calendar', steps: [['Read the plant list', 'Bitki listesini oku'], ['Work out the days', 'Günleri hesapla'], ['Send a test reminder', 'Deneme hatırlatması gönder']], result: ['Watering days are in the calendar', 'Sulama günleri takvimde'], file: 'watering-plan.md' },
  { name: ['Monthly overview', 'Aylık özet'], project: 'pocket-money', steps: [['Add up the months', 'Ayları topla'], ['Draw the chart', 'Grafiği çiz'], ['Check the totals', 'Toplamları denetle']], result: ['The monthly overview is ready', 'Aylık özet hazır'], file: 'overview.csv' },
  { name: ['Example sentences', 'Örnek cümleler'], project: 'word-cards', steps: [['Pick the words', 'Kelimeleri seç'], ['Write the sentences', 'Cümleleri yaz'], ['Read them aloud', 'Sesli oku']], result: ['400 cards have an example sentence', '400 kartın örnek cümlesi var'],
    ask: { text: ['Shall I go on with the remaining 200 cards?', 'Kalan 200 karta devam edeyim mi?'], guess: true, why: ['The first 200 cards are done.', 'İlk 200 kart bitti.'], options: [] } },
  { name: ['Vibration on phones', 'Telefonda titreşim'], project: 'chess-clock', steps: [['Find the setting', 'Ayarı bul'], ['Try it on a phone', 'Telefonda dene']], result: ['The clock vibrates in the last ten seconds', 'Saat son on saniyede titriyor'] },
  { name: ['Sort out duplicates', 'Aynı kareleri ayıkla'], project: 'photo-album', steps: [['Compare 9,000 photos', '9.000 fotoğrafı karşılaştır'], ['Group the duplicates', 'Aynıları grupla'], ['Clean up', 'Temizle']], result: ['1,140 duplicates moved to their own folder', '1.140 aynı kare ayrı klasöre taşındı'],
    ask: { text: ['What should happen to the duplicates?', 'Aynı kareler ne olsun?'], why: ['1,140 photos are stored twice.', '1.140 fotoğraf iki kez kayıtlı.'], options: [opt('Move them to a folder', 'Ayrı klasöre taşınsın', 'You can still undo it.', 'Yanlışlık olursa geri alırsın.'), opt('Delete them', 'Silinsin', 'Frees 6 GB, cannot be undone.', '6 GB yer açılır, geri dönüşü yok.')] } },
  { name: ['Rain warning', 'Yağmur uyarısı'], project: 'weather-lamp', steps: [['Read the forecast', 'Tahmini oku'], ['Blink before rain', 'Yağmurdan önce yanıp sön']], result: ['The lamp blinks an hour before rain', 'Lamba yağmurdan bir saat önce yanıp sönüyor'] },
  { name: ['Backpack weight', 'Çanta ağırlığı'], project: 'camping-list', steps: [['Weigh the gear', 'Eşyaları tart'], ['Add up the weight', 'Ağırlığı topla']], result: ['The list shows the weight of the backpack', 'Liste çantanın ağırlığını gösteriyor'] },
  { name: ['Clean the recordings', 'Kayıtları temizle'], project: 'voice-recorder', steps: [['Find the noise', 'Gürültüyü bul'], ['Remove it', 'Temizle']], result: ['All recordings are free of noise', 'Kayıtlar tertemiz'] },
  { name: ['Draw new levels', 'Yeni bölümleri çiz'], project: 'puzzle-game', steps: [['Sketch 12 levels', '12 bölüm tasla'], ['Play them', 'Oyna']], result: ['12 new levels are in the game', 'Oyunda 12 yeni bölüm var'] },
  { name: ['Message inbox', 'Mesaj kutusu'], project: 'neighbour-swap', steps: [['Design the inbox', 'Kutuyu tasarla'], ['Build it', 'Kur'], ['Send a test message', 'Deneme mesajı gönder']], result: ['Neighbours can write to each other', 'Komşular birbirine yazabiliyor'] },
];
// w working, a asking, p stuck, d done now, z done and still open
const DAYS = { 3: 'wad', 7: 'wawdawz', 10: 'wawawdzwpw', 15: 'wawawdzawpwwzwd', 24: 'wawawdzawpwwzwdwwwazdwzz' };
const day = DAYS[query.get('jobs')] || DAYS[10];
const began = Date.now();
const jobs = [...day].map((c, n) => {
  const j = { n, crew: CREW[n % CREW.length], status: { w: 'working', a: 'waiting', p: 'problem', d: 'done', z: 'done' }[c], step: n % 2, open: c !== 'd' || n % 2 === 0, since: began - (c === 'z' ? 50 + n : 7 - n % 7) * MIN, start: began - (70 + n * 9) * MIN };
  if (j.status === 'waiting' && !j.crew.ask) j.status = 'working';
  return j;
});
const settings = { lang: 'en', notify: false, notifyMaybe: false, openIn: 'desktop' };
let hookOn = true, tell = () => {};
const iso = x => new Date(x).toISOString();
const id = j => `demo-${j.n}`;

function question(j) {
  const a = j.crew.ask, options = a.options.map((o, i) => ({ name: L(o.name), description: L(o.text), recommended: i === 0 && !a.multi }));
  return { text: L(a.text), certain: !a.guess, kind: 'question', window: !a.guess, detail: null, parts: [{ text: L(a.text), multi: Boolean(a.multi), options }], reason: L(a.why), mark: `${j.n}.${j.since}`, held: a.guess || !hookOn ? null : 'demo' };
}
function shown(j) {
  const c = j.crew, done = j.status === 'done';
  return {
    id: id(j), project: c.project, projectName: c.project, name: L(c.name), status: j.status, since: iso(j.since), start: iso(j.start), open: j.open, place: HOME + c.project, app: j.n % 3 ? 'terminal' : 'desktop',
    question: j.status === 'waiting' ? question(j) : null, problem: j.status === 'problem' ? { text: t('problem.limit'), detail: t('problem.resets', { time: '18:00' }) } : null,
    current: j.status === 'working' ? { text: L(c.steps[j.step]), time: iso(j.since), source: 'step' } : null,
    steps: c.steps.map((s, i) => ({ text: L(s), state: done || i < j.step ? 'done' : i === j.step && j.status === 'working' ? 'now' : 'left' })),
    helpers: Array.from({ length: c.helpers || 0 }, (_, i) => ({ name: `${t('helper')} ${i + 1}`, state: done || i === 0 ? 'done' : 'working' })),
    result: done ? L(c.result) : null, files: done && c.file ? [file(c.file)] : [], filesNote: null,
  };
}
const HOME = '~/code/';
const file = name => ({ kind: 'document', name, id: name, exists: true, preview: 'text' });
const URGENT = ['waiting', 'problem', 'working', 'done'];
function snapshot() {
  language = settings.lang;
  const all = jobs.map(shown).sort((a, b) => URGENT.indexOf(a.status) - URGENT.indexOf(b.status) || (a.question?.certain === false) - (b.question?.certain === false) || Date.parse(a.since) - Date.parse(b.since));
  return { time: iso(Date.now()), lang: settings.lang, reading: { state: 'ok', unreadable: 0, reason: null }, jobs: all, projects: [...new Set(jobs.map(j => j.crew.project))].map(p => ({ id: p, name: p, last: null })), upcoming: null, settings: { ...settings }, notifyError: null };
}
const push = () => tell(snapshot());
const move = (j, status, step = j.step) => { j.status = status; j.step = step; j.since = Date.now(); j.open = true; push(); };

// The story: every few seconds one chat moves on, and there is always somebody to answer.
let beat = 0;
function story() {
  const working = jobs.filter(j => j.status === 'working'), asking = jobs.filter(j => j.status === 'waiting');
  const j = working[beat++ % Math.max(1, working.length)];
  if (j && asking.length < 3 && j.crew.ask && j.step === 1 && !j.asked) { j.asked = true; return move(j, 'waiting'); }
  if (j && j.step < j.crew.steps.length - 1) return move(j, 'working', j.step + 1);
  const resting = jobs.filter(x => x.status === 'done').sort((a, b) => a.since - b.since);
  if (resting.length > 3 || !j) { const x = resting[0]; if (x) { x.asked = false; x.start = Date.now(); return move(x, 'working', 0); } }
  if (j) move(j, 'done');
}

const TEXTS = {
  'portions.csv': ['Recipe, before, now\nLentil soup, 6, 4\nApple cake, 12, 4\nPasta bake, 2, 4\n', 'Tarif, önce, şimdi\nMercimek çorbası, 6, 4\nElmalı kek, 12, 4\nFırın makarna, 2, 4\n'],
  'overview.csv': ['Month, in, out\nOctober, 40, 31\nNovember, 40, 38\nDecember, 65, 52\n', 'Ay, gelen, giden\nEkim, 40, 31\nKasım, 40, 38\nAralık, 65, 52\n'],
  'watering-plan.md': ['# Watering plan\n\nMonday: basil, mint\nThursday: basil, lemon tree\nSunday: cactus, once a month\n', '# Sulama planı\n\nPazartesi: fesleğen, nane\nPerşembe: fesleğen, limon ağacı\nPazar: kaktüs, ayda bir\n'],
};
const brief = j => ({ id: id(j), name: L(j.crew.name), project: j.crew.project, projectName: j.crew.project });
const talk = j => [
  { time: iso(j.start), who: 'you', text: L(['Please take care of this: ', 'Şununla ilgilenir misin: ']) + L(j.crew.name) },
  ...j.crew.steps.slice(0, j.status === 'done' ? undefined : j.step + 1).map((s, i) => ({ time: iso(j.start + (i + 1) * MIN), who: 'claude', text: `${L(s)}.` })),
  ...(j.status === 'done' ? [{ time: iso(j.since), who: 'claude', text: `${L(j.crew.result)}.` }] : [])];
const index = { ready: true, read: jobs.length, total: jobs.length };

export default {
  async get(path) {
    const [where, rest] = path.split('?'), p = where.split('/'), q = new URLSearchParams(rest);
    const j = jobs.find(x => id(x) === p[3]);
    if (p[2] === 'about') return { version: '', hook: { on: hookOn, file: '~/.claude/settings.json', error: null }, claude: { found: true, folder: '~/.claude' }, settings: { ...settings } };
    if (p[2] === 'usage') return { limits: [] };
    if (p[2] === 'preview') return { kind: 'text', text: L(TEXTS[p[4]]), cut: false };
    if (p[2] === 'chat') return { ...brief(j), first: iso(j.start), last: iso(j.since), command: `claude --resume ${id(j)}`, messages: talk(j), files: j.status === 'done' && j.crew.file ? [file(j.crew.file)] : [] };
    if (p[2] === 'history') return { days: q.has('before') ? [] : [{ day: new Date().toLocaleDateString('sv'), chats: jobs.map(x => ({ ...brief(x), first: iso(x.start), last: iso(x.since), messages: talk(x).length })) }], end: true, index };
    const words = q.get('q').toLocaleLowerCase().split(/\s+/);
    return { results: jobs.flatMap(x => { const m = talk(x).find(y => words.every(w => `${brief(x).name} ${y.text}`.toLocaleLowerCase().includes(w))); return m ? [{ ...brief(x), time: m.time, who: m.who, snippet: m.text, count: 1 }] : []; }), index };
  },
  async post(path, body) {
    const j = jobs.find(x => id(x) === body.job);
    if (path === '/api/settings') { Object.assign(settings, body); setTimeout(push); return { ...settings }; }
    if (path === '/api/hook') { hookOn = body.on; setTimeout(push); return this.get('/api/about'); }
    if (path === '/api/answer') { setTimeout(() => move(j, 'working', Math.min(j.step + 1, j.crew.steps.length - 1)), 900); return { way: 'demo' }; }
    if (path === '/api/dismiss') { setTimeout(() => move(j, 'done')); return { ok: true }; }
    if (path === '/api/reveal' || path === '/api/usage-page') return { opened: false };
    return { way: 'chat', opened: false, text: body.text || L(['Please stop.', 'Lütfen dur.']) };
  },
  file: () => '',
  connect({ data }) {
    tell = data; settings.lang = document.documentElement.lang || 'en';
    push();
    if (!query.has('still')) setInterval(() => { if (!document.hidden) story(); }, 7000);
  },
};
