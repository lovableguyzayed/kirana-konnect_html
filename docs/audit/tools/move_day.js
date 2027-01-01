// The night of a move to another database (DEPLOY.md), played through on this computer with real screens:
// the running server -> the same server writing nothing -> a new server that copies and then answers.
// Nothing may be lost, nothing may be there twice, and nobody has to sign in again.
// Usage: node move_day.js postgresql://postgres:test@127.0.0.1:5432      (about a minute)
// Only a local PostgreSQL: the databases kk_move_old and kk_move_new are made new there each time.
const { chromium } = require('playwright'), { spawn, execFileSync } = require('child_process'), http = require('http'), path = require('path');
const pg = (process.argv[2] || 'postgresql://postgres:test@127.0.0.1:5432').replace(/\/$/, ''), root = path.join(__dirname, '../../..');
if (!/@(127\.0\.0\.1|localhost)(:\d+)?$/.test(pg)) throw new Error('a local PostgreSQL only');
const OLD = pg + '/kk_move_old', NEW = pg + '/kk_move_new', GATE = 5090, B = 'http://127.0.0.1:' + GATE, pause = ms => new Promise(r => setTimeout(r, ms));
let good = 0, wrong = 0;
const ok = (what, x, say) => { x ? good++ : wrong++; console.log((x ? 'ok    ' : 'WRONG ') + what + (say === undefined ? '' : '   ' + (typeof say === 'string' ? say : JSON.stringify(say)))); };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// ---------------------------------------------------------------- the databases
const sql = (db, q) => execFileSync('psql', [db, '-AtqX', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
// Every table as "rows mark": the mark changes with any letter in any row.
const marks = db => {
  const names = sql(db, "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY 1").split('\n');
  return Object.fromEntries(sql(db, names.map(n => `SELECT '${n}', count(*), md5(coalesce(string_agg(j, '' ORDER BY j), '')) FROM (SELECT to_jsonb(t)::text AS j FROM "${n}" t) x`).join(' UNION ALL ') + ' ORDER BY 1').split('\n').map(r => { const [n, c, m] = r.split('|'); return [n, c + ' ' + m]; }));
};
const differ = (a, b) => [...new Set([...Object.keys(a), ...Object.keys(b)])].filter(n => a[n] !== b[n]).map(n => `${n}: ${(a[n] || 'none').split(' ')[0]} / ${(b[n] || 'none').split(' ')[0]}`);
// How often an entry of a phone is in the database: its key stands in one of these columns.
const often = (db, key) => sql(db, "SELECT table_name || '.' || column_name FROM information_schema.columns WHERE table_schema = 'public' AND (column_name = 'client_key' OR (table_name = 'saved_once' AND column_name = 'key'))")
  .split('\n').map(c => c.split('.')).reduce((n, [t, c]) => n + Number(sql(db, `SELECT count(*) FROM "${t}" WHERE ${c} = '${key.replace(/'/g, '')}'`)), 0);

// ---------------------------------------------------------------- the servers, and the gate in front of them (what Render does)
const servers = [];
function server(port, env) {
  const s = { port, log: '', code: null, from: Date.now() };
  s.child = spawn('gunicorn', ['app:app', '--workers', '2', '--threads', '4', '--timeout', '120', '--graceful-timeout', '5', '--bind', '127.0.0.1:' + port],
    { cwd: root, env: { ...process.env, SESSION_SECRET: 'test-only', NEW_SHOPS_PER_HOUR: '500', BACKUP_DATABASE_URL: '', DATABASE_URL: '', OLD_DATABASE_URL: '', ...env } });
  s.child.stdout.on('data', d => { s.log += d; }); s.child.stderr.on('data', d => { s.log += d; }); s.child.on('exit', c => { s.code = c === null ? -1 : c; });
  s.health = () => fetch(`http://127.0.0.1:${port}/healthz`).then(r => r.json());
  s.up = async () => { while (s.code === null) { try { const h = await s.health(); s.took = ((Date.now() - s.from) / 1000).toFixed(1); return h; } catch (e) { await pause(150); } } return null; };
  s.stop = () => { if (s.code === null) s.child.kill('SIGTERM'); };
  servers.push(s); return s;
}
let to = 0;
const gate = http.createServer((q, r) => {
  const f = http.request({ host: '127.0.0.1', port: to, path: q.url, method: q.method, headers: q.headers }, a => { r.writeHead(a.statusCode, a.headers); a.pipe(r); });
  f.on('error', () => { if (!r.headersSent) r.writeHead(502); r.end(); }); q.pipe(f);
});

// ---------------------------------------------------------------- a shop with something in every list, made with the calls of the screens
async function shop(name) {
  const phone = '9' + String(Date.now()).slice(-9), s = { name, phone }; let cookie = '';
  s.call = async (u, d, m, once) => {
    const r = await fetch(B + u, { method: m || (d ? 'POST' : 'GET'), headers: { 'Content-Type': 'application/json', cookie, ...(once ? { 'X-Once': once } : {}) }, body: d ? JSON.stringify(d) : undefined, redirect: 'manual' });
    if (r.headers.get('set-cookie')) cookie = r.headers.get('set-cookie').split(';')[0];
    return { status: r.status, d: await r.json().catch(() => ({})) };
  };
  await s.call('/api/auth/signup', { shop_name: name, owner_name: 'Asha', phone, password: 'dukaan123' });
  await s.call('/api/products/bulk', { items: [['Chini', 46, true], ['Parle-G', 10], ['Maggi', 14], ['चाय पत्ती', 30], ['Bread', 40]].map(([n, price, w]) => ({ name: n, price, category: 'Masala', is_weight_based: !!w, measure: 'kg', stock_quantity: 50, cost_price: price * .8 })) });
  s.items = (await s.call('/api/products')).d.products; s.item = n => s.items.find(x => x.name === n);
  s.people = []; for (const n of ['Kamla', 'Raju']) s.people.push((await s.call('/api/customers', { name: n, phone: '98765' + String(Math.random()).slice(2, 7) })).d.id);
  s.bill = (x, mode, who, key) => ({ subtotal: x.sell_price, total_amount: x.sell_price, payment_mode: mode, customer_id: who, client_key: key, confirmed: true, items: [{ product_id: x.id, name: x.name, quantity: 1, unit: x.unit, unit_price: x.sell_price, total_price: x.sell_price, weight: x.is_weight_based ? 1 : null }] });
  await s.call('/api/bills', s.bill(s.item('Chini'), 'cash', null, 'a' + phone)); await s.call('/api/bills', s.bill(s.item('Bread'), 'credit', s.people[0], 'b' + phone)); await s.call('/api/bills', s.bill(s.item('Maggi'), 'online', null, 'c' + phone)); await s.call('/api/bills', s.bill(s.item('चाय पत्ती'), 'credit', s.people[1], 'd' + phone));
  await s.call('/api/suppliers', { name: 'Gupta Traders', phone: '9876501236' }); await s.call('/api/staff', { name: 'Ravi', role: 'Helper' }); await s.call('/api/expenses', { amount: 25, category: 'Tea', note: '' });
  await s.call(`/api/products/${s.item('Parle-G').id}/photo`, { photo: '/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=' });
  return s;
}

// ---------------------------------------------------------------- a phone with the app open
async function phone(browser, s) {
  const c = await browser.newContext({ viewport: { width: 360, height: 740 }, timezoneId: 'Asia/Kolkata', locale: 'en-IN', hasTouch: true, isMobile: true });
  await c.addInitScript(() => { localStorage.setItem('kk_lang', 'en'); window.open = () => null; });
  const p = await c.newPage(), bad = []; p.setDefaultTimeout(9000); p.on('pageerror', e => bad.push(e.message));
  const go = async u => { await p.goto(B + u); await p.waitForTimeout(500); }, one = q => p.locator(q + ' >> visible=true').first(), send = () => p.locator('.sheet button[type=submit]').last().click(),
    me = () => p.locator('.sheet button[data-n]').first().click({ timeout: 1500 }).catch(() => {});  // the shop has staff: the first bill or udhar asks who is writing it
  const t = { p, bad, go,
    api: u => p.evaluate(u => fetch(u).then(r => r.json()), u),
    line: () => p.evaluate(() => KK.offline.waiting().then(w => w.map(e => ({ key: e.key, kind: e.kind, error: e.error || null })))),
    kept: async n => { for (let i = 0; i < 40; i++) { if ((await t.line()).length >= n) return true; await p.waitForTimeout(150); } return false; },
    cash: async name => { await go('/cart'); await p.fill('#q', name); await p.locator('#found button').first().click(); await p.click('#make'); await me(); },
    choose: async (button, name) => { await go('/dashboard'); await p.click(button); await p.locator('.sheet input[type=search]').fill(name); await p.waitForTimeout(350); },
    give: async (name, n) => { await t.choose('#give', name); await p.locator('.sheet button[data-id]').first().click(); await p.fill('#ua', String(n)); await send(); await me(); },
    take: async (name, n) => { await t.choose('#take', name); await p.locator('.sheet button[data-id]').first().click(); await p.fill('#ua', String(n)); await send(); },
    old: async (name, n) => { await t.choose('#give', name); await one('.sheet [data-add]').click(); await p.waitForTimeout(250); await send(); await p.click('[data-when=old]'); await p.fill('#ua', String(n)); await send(); },
    spent: async n => { await go('/khata?tab=kharcha'); await p.fill('#e-amt', String(n)); await p.click('[data-c="Electricity"]'); await p.click('#exp button[type=submit]'); },
    came: async (id, n) => { await go('/refill-stock?id=' + id); await p.fill('#n', String(n)); await p.click('#f button[type=submit]'); } };
  await p.goto(B + '/signin'); await p.fill('#identifier', s.phone); await p.fill('#password', 'dukaan123'); await Promise.all([p.waitForURL('**/dashboard'), p.click('#signin-btn')]);
  for (const u of ['/cart', '/khata?tab=kharcha', '/refill-stock?id=' + s.item('Maggi').id, '/dashboard']) await go(u);
  return t;
}

(async () => {
  for (const d of ['kk_move_old', 'kk_move_new']) { sql(pg + '/postgres', `DROP DATABASE IF EXISTS ${d} WITH (FORCE)`); sql(pg + '/postgres', `CREATE DATABASE ${d}`); }
  await new Promise(r => gate.listen(GATE, '127.0.0.1', r));
  const browser = await chromium.launch(), usual = server(5091, { DATABASE_URL: OLD }); await usual.up(); to = 5091;
  const a = await shop('Sharma Store'), b = await shop('Gupta Kirana'), [pa, pb] = await Promise.all([phone(browser, a), phone(browser, b)]);
  // Saved by the old server, but the answer never reached the phone: it will send the same again later.
  const bill = a.bill(a.item('Bread'), 'cash', null, 'lost-bill'), cost = { amount: 33, category: 'Tea', note: 'lost' };
  const first = await a.call('/api/bills', bill); await a.call('/api/expenses', cost, 'POST', 'lost-expense');
  const see = async t => { const h = await t.api('/api/dashboard/stats'), e = await t.api('/api/expenses'); return { sale: h.total_sales, udhar: h.outstanding_amount, spent: e.total }; }, a0 = await see(pa), b0 = await see(pb), maggi = async t => (await t.api('/api/products')).products.find(x => x.name === 'Maggi').stock_quantity, m0 = await maggi(pa);

  // 1. OLD_DATABASE_URL gets the address that is in DATABASE_URL: the same server, but it writes nothing
  const still = server(5092, { DATABASE_URL: OLD, OLD_DATABASE_URL: OLD }), h1 = await still.up(); to = 5092; usual.stop();
  ok('first deploy: /healthz says that nothing is written', h1 && !!h1.moving && h1.database === 'connected', h1 && h1.moving);
  const before = marks(OLD);
  await pa.cash('Parle'); ok('cash bill stays on the phone', await pa.kept(1));
  await Promise.all([(async () => {
    await pa.give('Kamla', 150); ok('udhar stays on the phone', await pa.kept(2));
    await pa.take('Raju', 20); ok('money received stays on the phone', await pa.kept(3));
    await pa.old('Ramesh Halwai', 500); ok('new customer with udhar from the copy stays on the phone', await pa.kept(5));
    await pa.spent(40); ok('expense stays on the phone', await pa.kept(6));
    await pa.came(a.item('Maggi').id, 10); ok('goods that came stay on the phone', await pa.kept(7));
  })(), (async () => {
    await pb.cash('Bread'); ok('second shop: its bill stays on its phone', await pb.kept(1));
    const e = await pb.p.evaluate(id => KK.api('/api/products/' + id, 'PATCH', { price: 99 }).then(() => 'SAVED', e => e.offline + ' ' + e.message), b.item('Bread').id); ok('what cannot wait is not called saved', /^true /.test(e), e.slice(5));
    await pb.go('/dashboard'); ok('lists can still be read', /Kamla|Raju/.test(JSON.stringify(await pb.api('/api/customers/with-balance?all=1'))));
  })()]);
  const c3 = await browser.newContext(), third = await c3.newPage(); await third.goto(B + '/signin'); await third.fill('#identifier', b.phone); await third.fill('#password', 'dukaan123'); await Promise.all([third.waitForURL('**/dashboard'), third.click('#signin-btn')]); ok('signing in still works', true); await c3.close();
  ok('nothing of this is in the old database', same(before, marks(OLD)), differ(before, marks(OLD)));

  // 2. A wrong new address: the new server does not start, the phones notice nothing
  const wrongOne = server(5093, { DATABASE_URL: pg + '/kk_move_missing', OLD_DATABASE_URL: OLD }); await wrongOne.up();
  ok('wrong new address: no start, the running server stays', wrongOne.code > 0 && /NOT MOVED, the old database stays in use/.test(wrongOne.log) && (await pb.api('/api/auth/status')).authenticated, 'exit ' + wrongOne.code);

  // 3. DATABASE_URL gets the new address: the new server copies first and answers then
  const fresh = server(5094, { DATABASE_URL: NEW, OLD_DATABASE_URL: OLD }); await pause(600);
  await pa.cash('Maggi'); ok('a bill during the copy stays on the phone', await pa.kept(8));
  const h2 = await fresh.up(), copy = marks(NEW); ok('second deploy: the new server answers and writes again', h2 && !h2.moving && h2.database === 'connected', 'after ' + fresh.took + ' s');
  ok('the copy is the same as the old database, letter for letter', same(before, copy), differ(before, copy).join(', ') || Object.keys(copy).length + ' tables');
  const line = [...await pa.line(), ...await pb.line()]; await pa.go('/dashboard'); to = 5094; still.stop(); const from = Date.now();

  // 4. Nobody touches the phones: they send what they kept
  while (Date.now() - from < 50000 && ((await pa.line()).length || (await pb.line()).length)) await pause(400);
  ok('the phones sent everything by themselves', !(await pa.line()).length && !(await pb.line()).length, 'within ' + Math.round((Date.now() - from) / 1000) + ' s');
  const times = line.map(e => e.kind + ' ' + often(NEW, e.key)); ok('every entry is in the new database exactly once', line.length === 9 && times.every(x => / 1$/.test(x)), times.join(', '));
  const a1 = await see(pa), b1 = await see(pb), m1 = await maggi(pa);
  ok('sale of today: + bill 10 + udhar 150 + bill 14', a1.sale === a0.sale + 174, [a0.sale, a1.sale]); ok('udhar: + 150 - 20 + 500', a1.udhar === a0.udhar + 630, [a0.udhar, a1.udhar]); ok('expense: + 40', a1.spent === a0.spent + 40, [a0.spent, a1.spent]); ok('stock of Maggi: + 10 - 1', m1 === m0 + 9, [m0, m1]); ok('second shop: + bill 40, nothing else', same(b1, { ...b0, sale: b0.sale + 40 }), [b0, b1]);
  ok('both are still signed in', /dashboard/.test(pa.p.url()) && (await pa.api('/api/auth/status')).shop_name === a.name && (await pb.api('/api/auth/status')).shop_name === b.name);
  ok('the photo came along', (await pa.p.evaluate(u => fetch(u).then(r => r.status), `/api/products/${a.item('Parle-G').id}/photo`)) === 200);

  // 5. What the old server had saved without an answer is not added a second time
  const again = await a.call('/api/bills', bill), paid = await a.call('/api/expenses', cost, 'POST', 'lost-expense'), a2 = await see(pa);
  ok('the bill and the expense whose answer got lost: known, not doubled', again.d.bill_number === first.d.bill_number && !!paid.d.already && same(a1, a2), [again.d.bill_number, a2]);
  ok('the old database is as it was', same(before, marks(OLD)), differ(before, marks(OLD)));

  // 6. The free server sleeps and starts again, first with both addresses, then without the old one
  const now = marks(NEW), r1 = server(5095, { DATABASE_URL: NEW, OLD_DATABASE_URL: OLD }), r2 = server(5096, { DATABASE_URL: NEW }), r3 = server(5097, { DATABASE_URL: OLD }); await Promise.all([r1.up(), r2.up(), r3.up()]);
  ok('a restart copies nothing again', /in use; nothing to copy/.test(r1.log) && same(now, marks(NEW)), differ(now, marks(NEW)));
  to = 5096; const next = await a.call('/api/bills', a.bill(a.item('Bread'), 'cash', null, 'after')); ok('without OLD_DATABASE_URL: the next bill gets the next number', next.status === 201 && Number(next.d.bill_number.slice(-4)) === Number(sql(NEW, `SELECT max(right(bill_number, 4)::int) FROM bill WHERE client_key <> 'after' AND shop_id = (SELECT shop_id FROM bill WHERE client_key = 'after')`)) + 1, next.d.bill_number);
  to = 5097; const back = await a.call('/api/bills', a.bill(a.item('Bread'), 'cash', null, 'given-up')); ok('the move given up (OLD_DATABASE_URL taken out): the old server writes again', back.status === 201, back.status);
  ok('no errors on the screens', !pa.bad.length && !pb.bad.length, [...pa.bad, ...pb.bad].slice(0, 3));
  await browser.close();
})().catch(e => { wrong++; console.log('STOPPED', e.message.split('\n')[0]); for (const s of servers) if (s.code > 0 && s.port !== 5093) console.log(s.port, s.log.slice(-600)); }).then(async () => {
  servers.forEach(s => s.stop()); gate.close(); if (gate.closeAllConnections) gate.closeAllConnections(); await pause(1500);
  console.log(`\n${good} right, ${wrong} wrong`); process.exit(wrong ? 1 : 0);
});
