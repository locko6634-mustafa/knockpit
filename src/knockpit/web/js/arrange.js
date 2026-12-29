// Who stands where. Pure: takes the snapshot, returns what the ship shows. The limits keep a busy day readable.
export const STATIONS = 8, LINE = 3, PODS = 3, SHELF = 2, FRESH = 10 * 6e4;

/** Gives every id a place out of `size` and keeps it there while the id stays. `places` is changed. */
export function keepPlaces(places, ids, size) {
  for (const id of places.keys()) if (!ids.includes(id)) places.delete(id);
  for (const id of ids) {
    if (places.has(id) || places.size >= size) continue;
    const taken = new Set(places.values());
    let n = 0;
    while (taken.has(n)) n++;
    places.set(id, n);
  }
  return places;
}

/** What `passed` remembers: a chat with a new question is not a chat that was passed over. */
export const askingKey = j => `${j.id} ${j.question?.mark}`;

/** `picked`: the job the person brought to the front. `passed`: the ones the person went past, longest ago first; they stand behind the others. */
export function arrange(jobs, picked, now, passed = []) {
  const of = status => jobs.filter(j => j.status === status), age = j => now - Date.parse(j.since);
  let asking = jobs.filter(j => j.status === 'waiting' || j.status === 'problem').sort((x, y) => passed.indexOf(askingKey(x)) - passed.indexOf(askingKey(y)));
  const first = asking.find(j => j.id === picked);
  if (first) asking = [first, ...asking.filter(j => j !== first)];
  const working = of('working').sort((a, b) => (Date.parse(a.start) || 0) - (Date.parse(b.start) || 0));
  const done = of('done').sort((a, b) => Date.parse(b.since) - Date.parse(a.since));
  const resting = done.filter(j => j.open && age(j) >= FRESH);
  return {
    asking, front: asking[0] || null, line: asking.slice(1, 1 + LINE), lineMore: Math.max(0, asking.length - 1 - LINE),
    working, stations: working.slice(0, STATIONS), workingMore: Math.max(0, working.length - STATIONS),
    done, fresh: done[0] && age(done[0]) < FRESH ? done[0] : null, shelf: done.slice(0, SHELF), doneMore: Math.max(0, done.length - SHELF),
    resting, pods: resting.slice(0, PODS), restingMore: Math.max(0, resting.length - PODS), unclear: of('unclear'),
    counts: { sure: asking.filter(j => j.status === 'waiting' && j.question?.certain !== false).length, maybe: asking.filter(j => j.question?.certain === false).length, problems: of('problem').length },
  };
}

/** A look for every chat: it stays the same between visits, and two chats on the ship differ while there are looks left. */
export function giveLooks(looks, ids, count) {
  const used = new Set(ids.filter(id => looks[id] !== undefined).map(id => looks[id]));
  for (const id of ids) {
    if (looks[id] !== undefined) continue;
    let n = 7;
    for (const c of id) n = (n * 31 + c.charCodeAt(0)) >>> 0;
    n %= count;
    for (let i = 0; i < count && used.has(n); i++) n = (n + 1) % count;
    looks[id] = n; used.add(n);
  }
  return looks;
}
