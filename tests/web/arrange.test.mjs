// node --test tests/web/arrange.test.mjs
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import test from 'node:test';

const web = new URL('../../src/knockpit/web/', import.meta.url);
const source = readFileSync(new URL('js/arrange.js', web), 'utf8'); // no package.json here, so it is loaded as a module by hand
const { arrange, giveLooks, keepPlaces } = await import(`data:text/javascript,${encodeURIComponent(source)}`);
const NOW = Date.parse('2027-01-01T12:00:00Z'), ago = m => new Date(NOW - m * 6e4).toISOString();
const job = (id, status, minutes = 1, more = {}) => ({ id, status, since: ago(minutes), start: ago(60), open: true, question: status === 'waiting' ? { certain: true } : null, ...more });
const many = (n, status, minutes) => Array.from({ length: n }, (_, i) => job(`${status}${i}`, status, minutes));

test('a busy day: places are limited, the rest is counted', () => {
  const a = arrange([...many(6, 'waiting'), ...many(11, 'working'), ...many(5, 'done', 30)], null, NOW);
  assert.equal(a.stations.length, 8); assert.equal(a.workingMore, 3);
  assert.equal(a.front.id, 'waiting0'); assert.equal(a.line.length, 3); assert.equal(a.lineMore, 2);
  assert.equal(a.pods.length, 3); assert.equal(a.restingMore, 2);
  assert.equal(a.shelf.length, 2); assert.equal(a.doneMore, 3); assert.equal(a.fresh, null);
});
test('an empty ship', () => {
  const a = arrange([], null, NOW);
  assert.equal(a.front, null); assert.equal(a.fresh, null); assert.deepEqual(a.counts, { sure: 0, maybe: 0, problems: 0 });
});
test('the picked chat comes to the front, the others keep their order', () => {
  const a = arrange(many(3, 'waiting'), 'waiting2', NOW);
  assert.deepEqual([a.front, ...a.line].map(j => j.id), ['waiting2', 'waiting0', 'waiting1']);
});
test('whoever was passed over stands behind the others, until there is a new question', () => {
  const q = (id, mark) => job(id, 'waiting', 1, { question: { certain: true, mark } });
  const ids = (jobs, picked, passed) => { const a = arrange(jobs, picked, NOW, passed); return [a.front, ...a.line].map(j => j.id); };
  assert.deepEqual(ids([q('a', 1), q('b', 1), q('c', 1)], 'c', ['b 1', 'a 1']), ['c', 'b', 'a']);
  assert.deepEqual(ids([q('a', 2), q('b', 1), q('c', 1)], 'c', ['b 1', 'a 1']), ['c', 'a', 'b']);
});
test('only a chat that finished in the last ten minutes says Done!', () => {
  assert.equal(arrange([job('old', 'done', 11), job('new', 'done', 9)], null, NOW).fresh.id, 'new');
  assert.equal(arrange([job('old', 'done', 11)], null, NOW).fresh, null);
});
test('a closed chat does not rest in a pod', () => assert.equal(arrange([job('x', 'done', 30, { open: false })], null, NOW).pods.length, 0));
test('guesses and problems are counted apart', () => {
  const a = arrange([job('a', 'waiting'), job('b', 'waiting', 1, { question: { certain: false } }), job('c', 'problem')], null, NOW);
  assert.deepEqual(a.counts, { sure: 1, maybe: 1, problems: 1 });
});
test('a place is kept until its chat leaves', () => {
  const p = keepPlaces(new Map(), ['a', 'b', 'c'], 3);
  keepPlaces(p, ['b', 'c', 'd', 'e'], 3);
  assert.deepEqual(Object.fromEntries(p), { b: 1, c: 2, d: 0 });
});
test('looks differ while there are enough, and stay', () => {
  const ids = Array.from({ length: 15 }, (_, i) => `chat-${i}`), looks = giveLooks({}, ids, 15);
  assert.equal(new Set(Object.values(looks)).size, 15);
  assert.deepEqual(giveLooks({ ...looks }, [...ids, 'extra'], 15)['chat-3'], looks['chat-3']);
});
test('every text the page asks for exists, in both languages', () => {
  const [en, tr] = ['en', 'tr'].map(l => JSON.parse(readFileSync(new URL(`i18n/${l}.json`, web), 'utf8')));
  const used = new Set();
  for (const f of readdirSync(new URL('js/', web))) for (const m of readFileSync(new URL(`js/${f}`, web), 'utf8').matchAll(/'((?:ui|problem|error|waiting|current)\.[\w.]+)'/g)) used.add(m[1]);
  assert.ok(used.size > 60);
  for (const key of used) { assert.ok(en[key], `en: ${key}`); assert.ok(tr[key], `tr: ${key}`); }
});
test('no inline styles or handlers: the security policy of the page forbids them', () => {
  for (const f of ['index.html', ...readdirSync(new URL('js/', web)).map(x => `js/${x}`)]) assert.doesNotMatch(readFileSync(new URL(f, web), 'utf8'), /\sstyle="|\son[a-z]+="/, f);
});
