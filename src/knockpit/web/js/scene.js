// The shuttle: you sit in the captain's seat and look at the deck. Whoever works stands at a station; whoever needs you leans on your console.
// Everything is drawn at 843x364 and enlarged; all text is HTML above it.
const W = 843, H = 364, OX = 80;
const PARTS = ['backdrop', 'console', 'planet', 'crew', 'front', 'pod', 'glass', 'rug', 'table', 'beanbag', 'plant', 'vacuum', 'crates', 'engine', 'garden', 'radio', 'telescope', 'holo', 'lab', 'workshop', 'printer'];
// x, y: foot of the station; px, py: feet of the person; back: seen from behind; light: colour and height
const ALL = {
  engine: { x: 92, y: 108, px: 66, py: 118, back: 1, light: '#7dffc0', ly: 78 }, garden: { x: 222, y: 108, px: 246, py: 118, back: 1, light: '#ff9ad0', ly: 84 },
  radio: { x: 352, y: 108, px: 340, py: 119, back: 1, light: '#8fd0ff', ly: 82 }, telescope: { x: 482, y: 108, px: 452, py: 119, back: 1, light: '#ffe0a0', ly: 84 },
  holo: { x: 92, y: 192, px: 70, py: 176, light: '#7dffd0', ly: 170 }, lab: { x: 222, y: 192, px: 232, py: 177, light: '#d8b0ff', ly: 170 },
  workshop: { x: 352, y: 192, px: 340, py: 177, light: '#ffd080', ly: 165 }, printer: { x: 482, y: 192, px: 470, py: 177, light: '#ffa070', ly: 162 },
};
export const PLACES = ['radio', 'lab', 'engine', 'printer', 'telescope', 'holo', 'garden', 'workshop']; // order in which they fill
const PODS = [584, 624, 664], GAPS = [157, 287, 417, 547], FRONT = [163, 262], LINE = [[487, 283], [530, 281], [573, 279]], DONE = [46, 277], DOOR = [-72, 134];
const LAMPS = [-38, 157, 287, 417, 547], SPEED = 100, FRAME = 78, IDLE_FRAME = 240;

const seeded = seed => () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
const random = seeded(13);
const stars = Array.from({ length: 210 }, () => ({ x: random() * W, y: 20 + random() * 60, v: 2 + random() * 9, p: random() }));

export function makeScene(screen) {
  const own = () => Object.assign(document.createElement('canvas'), { width: W, height: H });
  const buffer = own(), c = buffer.getContext('2d'), lights = own(), l = lights.getContext('2d'), out = screen.getContext('2d');
  const img = {}, people = new Map();
  let ready = false, still = false, clock = 1.3, before = 0, big = null, rise = 0, wanted = null, first = true, placed = () => {};

  // ---- small tools ----
  const px = (x, y, w, h, colour, a = 1) => { c.globalAlpha = a; c.fillStyle = colour; c.fillRect(Math.round(x) + OX, Math.round(y), w, h); c.globalAlpha = 1; };
  const put = (name, x, y, ox, oy) => c.drawImage(img[name], Math.round(x - ox) + OX, Math.round(y - oy));
  const frame = (p, n, x, y) => c.drawImage(img.crew, n * 40, p.look * 46, 40, 46, Math.round(x) - 20 + OX, Math.round(y) - 43, 40, 46);
  const shadow = (x, y, r = 11) => { px(x - r, y - 2, r * 2, 4, '#0c0820', .45); px(x - r + 3, y - 3, r * 2 - 6, 6, '#0c0820', .3); };
  const pool = (x, y, r, colour, power = 1, flat = .6) => {
    l.save(); l.translate(x + OX, y); l.scale(1, flat);
    const g = l.createRadialGradient(0, 0, 0, 0, 0, r);
    g.addColorStop(0, colour); g.addColorStop(.35, `${colour}a0`); g.addColorStop(1, `${colour}00`);
    l.fillStyle = g; l.globalAlpha = power * .8; l.fillRect(-r, -r, r * 2, r * 2); l.restore();
  };

  // ---- walking ----
  function walk(p, [x, y]) {
    if (p.tx === x && p.ty === y) return;
    p.tx = x; p.ty = y;
    if (still || p.fresh) { p.x = x; p.y = y; p.path = []; p.fresh = false; return; }
    const lane = v => v < 200 ? 134 : 224, middle = (p.x + x) / 2, gap = GAPS.reduce((a, b) => Math.abs(b - middle) < Math.abs(a - middle) ? b : a);
    p.path = [[p.x, lane(p.y)]];
    if (lane(p.y) !== lane(y)) p.path.push([gap, lane(p.y)], [gap, lane(y)]);
    p.path.push([x, lane(y)], [x, y]);
  }
  /** roles: [{id, look, role: work|front|line|pod|done, place}] */
  function update(roles, motionless) {
    still = motionless;
    const seen = new Set();
    for (const { id, look, role, place } of roles) {
      seen.add(id);
      let p = people.get(id);
      if (!p) people.set(id, p = { id, x: DOOR[0], y: DOOR[1], path: [], fresh: first });
      const s = role === 'work' ? ALL[PLACES[place]] : null;
      Object.assign(p, { look, role, place, station: s });
      walk(p, s ? [s.px, s.py] : role === 'pod' ? [PODS[place], 116] : role === 'front' ? FRONT : role === 'line' ? LINE[place] : DONE);
    }
    for (const p of people.values()) if (!seen.has(p.id)) { p.role = 'leaving'; walk(p, DOOR); }
    wanted = roles.find(r => r.role === 'front')?.id || null;
    if (roles.length) first = false;
    if (still) settle();
    if (ready) draw();
  }
  function settle() {
    for (const p of people.values()) { if (p.path.length) [p.x, p.y] = p.path.at(-1); p.path = []; if (p.role === 'leaving') people.delete(p.id); }
    big = people.get(wanted) || null; rise = big ? 1 : 0; placed();
  }
  function step(dt) {
    clock += dt;
    for (const p of people.values()) {
      let left = SPEED * dt * (p.role === 'front' ? 3 : 1);
      while (p.path.length && left > 0) {
        const [x, y] = p.path[0], dx = x - p.x, dy = y - p.y, m = Math.hypot(dx, dy);
        if (m <= left) { p.x = x; p.y = y; p.path.shift(); left -= m; } else { p.x += dx / m * left; p.y += dy / m * left; left = 0; }
      }
      if (p.role === 'leaving' && !p.path.length) people.delete(p.id);
    }
    const next = people.get(wanted);
    if (big && big !== next) { rise -= dt * 3; if (rise <= 0) { rise = 0; big = null; } } else if (!big && next && !next.path.length) big = next;
    if (big && big === next) rise = Math.min(1, rise + dt * 3);
    placed();
  }
  /** Is this person where they belong? Their label waits until then. */
  const arrived = id => { if (!ready) return true; const p = people.get(id); return Boolean(p && !p.path.length && (p.role !== 'front' || big === p && rise >= 1)); };

  // ---- moving parts of the stations ----
  const LIVE = {
    engine(s, t, on) { for (let n = 0; n < 6; n++) { const v = (n * 9 - t * (on ? 22 : 5)) % 38, h = v < 0 ? v + 38 : v; px(s.x - 13, s.y - 52 + h, 22, on ? 3 : 1, on ? '#d9ffdb' : '#69d39f', on ? .75 : .5); } if (on) px(s.x - 5, s.y - 52, 6, 38, '#eaffdf', .35 + .25 * Math.sin(t * 9)); },
    garden(s, t, on) { if (on) for (let n = 0; n < 7; n++) { const v = (t * 1.5 + n / 7) % 1; px(s.px - 14 + n * 1.5 - v * 8, s.py - 34 + v * 14, 1, 2, '#9fd6fb'); } },
    radio(s, t, on) {
      for (let n = 0; n < 22; n++) px(s.x - 37 + n, s.y - 30 + (on ? Math.round(5 * Math.sin(n * .7 + t * 8) * Math.sin(n * .25 + t * 2)) : 0), 1, 2, '#69d39f', on ? 1 : .4);
      for (let n = 0; n < 5; n++) px(s.x - 8, s.y - 36 + n * 3, on ? 6 + ((n * 7 + Math.floor(t * 3)) % 16) : 5, 1, '#9fd6fb', on ? 1 : .35);
      for (let n = 0; n < 5; n++) { const h = on ? 2 + Math.floor(3 + 3 * Math.sin(t * 5 + n * 2)) : 1; px(s.x + 22 + n * 3, s.y - 28 - h, 2, h, '#ffb25e'); }
      if (Math.floor(t * 2) % 2) px(s.x + 31, s.y - 60, 4, 4, '#ffdf9a', .7);
    },
    telescope(s, t, on) { if (on && t % 3 < .5) { px(s.x + 28, s.y - 58, 1, 7, '#fff'); px(s.x + 25, s.y - 55, 7, 1, '#fff'); } },
    holo(s, t, on) {
      const X = s.x + 14, Y = s.y - 38, r = on ? 15 : 9;
      c.globalAlpha = .16; c.fillStyle = '#69d39f'; c.beginPath(); c.moveTo(X - 16 + OX, s.y - 14); c.lineTo(X - r + OX, Y); c.lineTo(X + r + OX, Y); c.lineTo(X + 6 + OX, s.y - 14); c.fill();
      for (let a = -r; a <= r; a++) for (let b = -r; b <= r; b++) {
        const q = a * a + b * b;
        if (q > r * r) continue;
        const z = Math.sqrt(r * r - q), lon = Math.atan2(a, z) + t * .7, lat = Math.asin(b / r), rim = q > (r - 1.3) ** 2, land = Math.sin(lon * 2) + Math.sin(lat * 3 + lon) + Math.cos(lon * 3 + 1) > .7;
        if (rim || land) px(X + a, Y + b, 1, 1, rim ? '#b4f5bd' : '#69d39f', rim ? .9 : .8); else if ((a + b) & 1) px(X + a, Y + b, 1, 1, '#1b6b6d', .8);
      }
      if (on) { const a = t * 1.8; px(X + Math.cos(a) * 21, Y + Math.sin(a) * 6, 3, 2, '#ffc53d'); }
    },
    lab(s, t, on) { if (on) for (const [x, colour, h] of [[-37, '#ffb5b5', 25], [-24, '#b4f5bd', 29], [26, '#ffe27a', 25]]) for (let n = 0; n < 3; n++) { const v = (t * .8 + n / 3 + x) % 1, w = v < 0 ? v + 1 : v, big = w > .5 ? 1 : 2; px(s.x + x + Math.sin(w * 7 + n) * 2, s.y - h - w * 13, big, big, colour, 1 - w * .6); } },
    workshop(s, t, on) {
      if (!on || (t * 1.2) % 1 >= .7) return;
      const X = s.x + 17, Y = s.y - 30;
      px(X - 2, Y - 2, 5, 5, '#ffe27a', .8); px(X - 1, Y - 1, 3, 3, '#fff');
      for (let n = 0; n < 7; n++) { const v = (t * 3 + n * .37) % 1, a = n * 2.4; px(X + Math.cos(a) * v * 13, Y + Math.sin(a) * v * 7 + v * v * 9, 1, 1, v < .5 ? '#fff7c4' : '#f48140'); }
    },
    printer(s, t, on) { if (on) { const h = Math.floor(t * 1.6) % 14; px(s.x + 18, s.y - 23 - h, 14, h + 1, '#f2809a'); px(s.x + 18, s.y - 23 - h, 14, 1, '#ffe1d6'); px(s.x + 13, s.y - 28 - h, 24, 1, '#c6d6e0'); px(s.x + 20 + 5 * Math.sin(t * 6), s.y - 28 - h, 4, 4, '#ffb25e'); } },
  };

  function pod(x, n, t) {
    put('pod', x, 108, 22, 66);
    const p = [...people.values()].find(q => q.role === 'pod' && q.place === n && !q.path.length);
    if (p) { c.save(); c.beginPath(); c.rect(x - 13 + OX, 50, 26, 52); c.clip(); frame(p, 1, x, 95 + Math.round(Math.sin(t * 1.4 + n))); c.restore(); }
    put('glass', x, 108, 22, 66);
    if (p) for (let q = 0; q < 2; q++) { const v = (t * .35 + q * .5) % 1, X = x + 9 + v * 5, Y = 46 - v * 14; for (const [a, b, w] of [[0, 0, 4], [2, 1, 1], [1, 2, 1], [0, 3, 4]]) px(X + a, Y + b, w, 1, '#fff', 1 - v); }
  }
  function pose(p, t) {
    const beat = Math.floor(t * 7) % 2, n = p.look;
    if (p.path.length) return p.role === 'done' ? 9 + beat : p.path[0][1] < p.y - .5 ? 13 + beat : 2 + beat;
    if (p.role === 'work') return (p.station.back ? 6 : 4) + Math.floor(t * 5 + n) % 2;
    if (p.role === 'done') return 8;
    if (p.role === 'line') return 11 + Math.floor(t * 3 + n) % 2;
    return (t + n * 1.7) % 4 < .16 ? 1 : 0;
  }

  function draw() {
    const t = clock, things = [];
    c.imageSmoothingEnabled = false;
    c.fillStyle = '#141043'; c.fillRect(0, 0, W, H); c.fillStyle = '#241a63'; c.fillRect(0, 52, W, 40);
    for (const s of stars) { const size = s.p > .85 ? 2 : 1; px((s.x - t * s.v % W + W) % W - OX, s.y, size, size, s.p > .7 ? '#ffe9c2' : '#b9c6ff', .5 + .5 * Math.abs(Math.sin(t * s.p + s.x))); }
    put('planet', 446 - (t * .25) % 40, 62, 75, 55); c.drawImage(img.backdrop, 0, 0); put('rug', 620, 180, 65, 35);
    const busy = new Set([...people.values()].filter(p => p.role === 'work' && !p.path.length).map(p => PLACES[p.place]));
    for (const [name, s] of Object.entries(ALL)) things.push([s.y, () => { put(name, s.x, s.y, 62, 72); LIVE[name](s, t, busy.has(name)); }]);
    PODS.forEach((x, n) => things.push([108, () => pod(x, n, t)]));
    things.push([124, () => put('plant', 20, 124, 25, 76)], [214, () => put('crates', 18, 214, 27, 34)], [172, () => put('beanbag', 582, 174, 17, 22)], [178, () => put('beanbag', 660, 178, 17, 22)], [188, () => put('table', 621, 188, 35, 40)]);
    { const v = (t * 9) % 960, x = v < 480 ? 50 + v : 1010 - v; things.push([146, () => { shadow(x, 146, 9); put('vacuum', x, 146, 13, 12); }]); }
    for (const p of people.values()) {
      if (!p.path.length && (p.role === 'pod' || p.role === 'front' || p === big)) continue;
      things.push([p.y, () => { shadow(p.x, p.y); frame(p, pose(p, t), p.x, p.y - (p.path.length && Math.floor(t * 7) % 2)); }]);
    }
    things.sort((a, b) => a[0] - b[0]).forEach(x => x[1]());

    // light
    l.globalCompositeOperation = 'source-over'; l.globalAlpha = 1; l.fillStyle = '#b2a5cc'; l.fillRect(0, 0, W, H); l.globalCompositeOperation = 'lighter';
    for (const x of LAMPS) { pool(x, 49, 74, '#b08a58', 1, .8); pool(x, 134, 104, '#8a6236', 1, .62); }
    for (const [name, s] of Object.entries(ALL)) if (busy.has(name)) { pool(s.x, s.ly, 70, s.light, .62, .75); pool(s.x, s.y + 6, 58, s.light, .42, .42); }
    pool(620, 176, 86, '#a07040', 1, .6); pool(624, 80, 74, '#5a8a70', .9, .8); if (big) pool(FRONT[0] + 20, 270, 150, '#a08a68', 1, .8);
    pool(341, 318, 430, '#8a7048', 1, .38); pool(540, 268, 130, '#7a6858', .9, .6); pool(DONE[0], 262, 80, '#6a5a50', .9, .7);
    l.globalCompositeOperation = 'source-over';
    for (const [name, s] of Object.entries(ALL)) if (!busy.has(name)) pool(s.x, s.y - 30, 84, '#3a2c5c', .8, .62);
    l.globalCompositeOperation = 'lighter'; l.fillStyle = '#a07860';
    for (const [a, points] of [[.3, [462, 508, 470, 396]], [.26, [312, 392, 340, 226]]]) { const [x0, x1, x2, x3] = points; l.globalAlpha = a; l.beginPath(); l.moveTo(x0 + OX, 96); l.lineTo(x1 + OX, 96); l.lineTo(x2 + OX, 236); l.lineTo(x3 + OX, 236); l.fill(); }

    if (big && rise > 0) {
      const n = (t + .6) % 4.2 < .16 ? 2 : t % 2.8 < 1.1 ? Math.floor(t * 5) % 2 : 0;
      c.drawImage(img.front, n * 150, big.look * 160, 150, 160, FRONT[0] - 80 + OX, 191 + Math.round((1 - rise) * 130 + Math.sin(t * 1.8) * 1.2), 150, 160);
    }
    put('console', 0, 232, OX, 0);
    for (let n = 0; n < 15; n++) if ((Math.floor(t * 1.5) + n * 5) % 7 < 2) px(235 + n * 15, 307, 3, 2, '#ffe27a');
    c.globalCompositeOperation = 'multiply'; c.drawImage(lights, 0, 0); c.globalCompositeOperation = 'screen'; c.fillStyle = '#ffb25e'; c.globalAlpha = .1;
    for (const x of LAMPS) for (let n = 3; n > 0; n--) { c.beginPath(); c.arc(x + OX, 49, 19 * n / 3, 0, 7); c.fill(); }
    c.globalAlpha = 1; c.globalCompositeOperation = 'source-over';
    out.imageSmoothingEnabled = false; out.drawImage(buffer, 0, 0, screen.width, screen.height);
  }

  /** Whole multiples only, so that all pixels have the same size; the browser then shrinks it smoothly. */
  function resize(scale) {
    const k = Math.min(4, Math.max(1, Math.ceil(scale - .01)));
    if (screen.width !== W * k) { screen.width = W * k; screen.height = H * k; }
    if (ready) draw();
  }
  function loop(z) {
    requestAnimationFrame(loop);
    // nobody works, asks or walks: only stars and sleepers move, a few frames a second are enough
    const calm = ![...people.values()].some(p => p.path.length || p.role === 'work' || p.role === 'front' || p.role === 'line');
    if (still || z - before < (calm ? IDLE_FRAME : FRAME)) return;
    step(Math.min(.25, (z - before) / 1000)); before = z; draw();
  }
  const load = name => new Promise((good, bad) => { const i = new Image(); i.onload = () => { img[name] = i; good(); }; i.onerror = bad; i.src = `img/${name}.png`; });
  const loaded = Promise.all(PARTS.map(load)).then(() => { ready = true; settle(); draw(); requestAnimationFrame(loop); });
  return { update, resize, arrived, loaded, onPlaced: f => { placed = f; } };
}
