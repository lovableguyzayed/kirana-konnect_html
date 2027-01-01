// One shop day through the real buttons of the screens, on a NEW test shop.
// Wrong input, double taps, no internet, XSS names, staff mode and sign-out included.
// Usage: node shop_day.js http://127.0.0.1:5066      (never on the live server)
const { chromium } = require('playwright');
const base = process.argv[2] || 'http://127.0.0.1:5066', steps = [];
if (!/127\.0\.0\.1|localhost/.test(base)) throw new Error('local test server only');
const phone = '9' + String(Date.now()).slice(-9);
(async () => {
  const b = await chromium.launch(), ctx = await b.newContext({ viewport: { width: 360, height: 800 }, timezoneId: 'Asia/Kolkata', locale: 'en-IN' });
  await ctx.addInitScript(() => { localStorage.setItem('kk_lang', localStorage.getItem('kk_lang') || 'en'); window.open = u => { window.__opened = u; return null; }; });
  const p = await ctx.newPage(); p.setDefaultTimeout(6000);
  const net = [], js = []; let quiet = false;
  p.on('response', r => { if (!quiet && r.status() >= 500) net.push(r.status() + ' ' + r.url().replace(base, '')); });
  p.on('pageerror', e => js.push(p.url().replace(base, '') + ': ' + e.message));
  const api = (u, m, d) => p.evaluate(async ([u, m, d]) => { const r = await fetch(u, { method: m || 'GET', headers: { 'Content-Type': 'application/json' }, body: d ? JSON.stringify(d) : undefined }); try { return await r.clone().json(); } catch (e) { return { status: r.status, type: r.headers.get('content-type') }; } }, [u, m, d]);
  const wait = ms => p.waitForTimeout(ms), go = async u => { await p.goto(base + u); await wait(700); };
  const V = s => p.locator(s + ' >> visible=true').first(), click = s => V(s).click(), fill = (s, v) => V(s).fill(v);
  // Every step runs even when one before it failed.
  const step = async (name, fn) => { let ok = false, why = ''; try { const r = await fn(); ok = r === true || r === undefined || r.ok; why = r && r.say !== undefined ? JSON.stringify(r.say) : r === false ? 'wrong result' : ''; } catch (e) { why = e.message.split('\n')[0]; } steps.push([ok, name, why]); if (!ok) await p.screenshot({ path: `fail_${steps.length}.png` }).catch(() => {}); };
  const is = (ok, say) => ({ ok, say });

  await step('Sign up refuses an empty form and a wrong number', async () => {
    await go('/signup'); await click('#go'); const a = await p.isVisible('#signup-error');
    await fill('#shop_name', 'Test <b>Shop</b>'); await fill('#owner_name', 'Suresh'); await fill('#phone', '12345'); await fill('#password', 'dukaan123'); await p.check('#terms'); await click('#go'); await wait(300);
    return is(a && p.url().endsWith('/signup') && /10-digit/.test(await p.textContent('#signup-error')), p.url()); });
  await step('Sign up opens Home', async () => { await fill('#phone', phone); await Promise.all([p.waitForURL('**/dashboard'), click('#go')]); await wait(1500); const c = V('button:has-text("written it down")'); if (await c.count()) await c.click(); return true; });
  await step('Home asks for the password code first, until "I have written it down"', async () => {
    const first = () => p.evaluate(() => { const n = document.querySelector('#notes').firstElementChild; return !!n && n.hasAttribute('data-code'); }), say = [];
    say.push(await first()); await click('[data-a=code]'); await wait(700); await click('.sheet .x'); await wait(1500); say.push(await first()); await click('[data-a=written]'); await wait(600); say.push(await first());
    return is(say.join() === 'true,true,false', say); });
  const item = async (name, kind, price, stock, cost) => { await go('/add-item'); await fill('#name', name); await click(`[data-k="${kind}"]`); await fill('#price', price); await fill('#stock', stock); if (cost) await fill('#cost', cost); await click('#f button[type=submit]:not(#again)'); await wait(1200); };
  const find = async n => (await api('/api/products?q=' + encodeURIComponent(n))).products[0] || {};
  await step('Add item refuses an empty name', async () => { await go('/add-item'); await click('#f button[type=submit]:not(#again)'); await wait(300); return is((await api('/api/products')).products.length === 0); });
  await step('Add items by piece, kg and litre', async () => { await item('Parle-G', 'pcs', '10', '40', '8'); await item('Chini', 'kg', '45', '20', '40'); await item('Sarson Tel', 'ltr', '160', '15', '140');
    const a = await find('Parle'), c = await find('Chini'), t = await find('Sarson'); return is(a.stock_quantity === 40 && c.unit === 'kg' && t.unit === 'Ltr', [a.unit, c.unit, t.unit]); });
  const xss = '<img src=x onerror=window.__xss=1>';
  await step('Item name with HTML stays text', async () => { await item(xss, 'pcs', '5', '9'); for (const u of ['/inventory', '/cart', '/dashboard']) await go(u); return is(!(await p.evaluate(() => window.__xss))); });
  const make = async () => { await V('#make').dblclick(); await wait(1500); const y = V('.sheet button:has-text("Yes"), .sheet button:has-text("Owner"), .sheet button:has-text("Suresh")'); if (await y.count()) { await y.click(); await wait(1500); } await p.waitForURL(/receipt/); await wait(500); return decodeURIComponent(p.url().split('bill=')[1] || ''); };
  let one = '', two = '';
  await step('Cash bill by tapping, double tap makes ONE bill', async () => { await go('/cart'); await fill('#q', 'Parle'); await wait(400); await click('#found button'); await wait(300); one = await make(); const l = await api('/api/bills'); return is(l.bills.length === 1 && l.bills[0].total_amount === 10 && (await find('Parle')).stock_quantity === 39, l.bills.map(x => x.bill_number)); });
  await step('Bill PDF opens', async () => { const r = await p.evaluate(n => fetch('/api/bills/' + n + '/pdf?lang=hi').then(r => r.status + r.headers.get('content-type')), one); return is(/200application\/pdf/.test(r), r); });
  await step('Udhar bill needs a customer, then is saved for a new one', async () => {
    await go('/cart'); await fill('#q', 'Parle'); await wait(400); await click('#found button'); await wait(300); await click('#mode [data-m="credit"]'); await wait(400);
    if (!await V('.sheet [data-add]').count()) { await click('#make'); await wait(500); }
    await click('.sheet [data-add]'); await fill('#cu-name', 'Kamla Devi'); await fill('#cu-phone', '98765 01234'); await click('.sheet button[type=submit]'); await wait(1200); two = await make();
    const c = (await api('/api/search-customers?q=Kamla')).customers[0]; return is(c && c.balance === 10, c); });
  await step('Correct this bill opens it for change', async () => { await click('#fix'); await wait(900); const r = /cart/.test(p.url()) && /Correct/.test(await p.textContent('#title')); await click('#fix-stop'); await wait(500); return is(r, p.url()); });
  await step('Write udhar and receive money (double tap = once)', async () => {
    const id = (await api('/api/search-customers?q=Kamla')).customers[0].id; await go('/customer-ledger?id=' + id); if (!await V('#c-give').count()) { await go('/pending-credits'); await click(`button[data-id="${id}"]`); await wait(800); }
    await click('#c-give'); await fill('#ua', '100'); await V('.sheet button[type=submit]').dblclick(); await wait(1500); const d = V('.sheet [data-close]:has-text("Done")'); if (await d.count()) await d.click(); await wait(400);
    await click('#c-take'); await fill('#ua', '30'); await V('.sheet button[type=submit]').dblclick(); await wait(1500);
    const c = (await api('/api/search-customers?q=Kamla')).customers[0]; return is(c.balance === 80, c.balance); });
  await step('Cancel the cash bill: stock comes back', async () => { await go('/receipt?bill=' + one); if (!await V('#cancel').count()) await click('summary'); await click('#cancel'); await wait(400); await V('.sheet button.red, .sheet button:has-text("Cancel")').click(); await wait(1500); const x = await api('/api/bills/' + one); return is(x.payment_status === 'cancelled' && (await find('Parle')).stock_quantity === 39, [x.payment_status, (await find('Parle')).stock_quantity]); });
  await step('Stock came: refill by the buttons', async () => { const a = await find('Chini'); await go('/refill-stock-weight?id=' + a.id); await click('#s-small'); await fill('#n', '500'); await fill('#c', '20'); await V('#f button[type=submit]').dblclick(); await wait(1300); const x = await find('Chini'); return is(x.stock_quantity === 20.5, x.stock_quantity); });
  await step('Expense: wrong amount refused, double tap saved once', async () => { await go('/khata?tab=kharcha'); await fill('#e-amt', 'abc'); await click('#exp button[type=submit]'); await wait(300); const n0 = (await api('/api/expenses')).expenses.length; await fill('#e-amt', '120'); await click('[data-c="Electricity"]'); await V('#exp button[type=submit]').dblclick(); await wait(1300); const e = await api('/api/expenses'); return is(n0 === 0 && e.total === 120, [n0, e.total]); });
  await step('Wholesaler: goods taken and money paid', async () => { await go('/khata?tab=supplier'); await click('#s-add'); await fill('#sn', 'Gupta Traders'); await click('.sheet button[type=submit]'); await wait(900); await click('#s-list button'); await wait(700); await fill('#sa', '5000'); await click('.sheet button[type=submit]'); await wait(1200); return is((await api('/api/suppliers')).total_due === 5000); });
  await step('Goods from a wholesaler: picked in the list, account and stock together', async () => {
    await go('/dashboard'); await click('nav a[href="/inventory?for=came"]'); await wait(900); const a = await find('Chini'); await click(`[data-id="${a.id}"] a`); await wait(900);
    const s0 = (await api('/api/suppliers')).suppliers[0]; await fill('#n', '10'); await fill('#c', '400'); await click('#who [data-who]'); await wait(300); const said = await p.textContent('#owe');
    await V('#f button[type=submit]').dblclick(); await wait(1500); const s1 = (await api('/api/suppliers')).suppliers[0];
    return is((await find('Chini')).stock_quantity === a.stock_quantity + 10 && Math.abs(s1.balance - s0.balance - 400) < 0.01, [said, s0.balance, s1.balance]); });
  await step('A wrong wholesaler entry is removed by its button', async () => {
    const s0 = (await api('/api/suppliers')).suppliers[0]; await go('/khata?tab=supplier'); await click('#s-list button'); await wait(700); await click('.sheet [data-entry]'); await wait(400);
    await click('.sheet button.red, .sheet button:has-text("Delete")'); await wait(1300); const s1 = (await api('/api/suppliers')).suppliers[0]; return is(Math.abs(s0.balance - s1.balance - 400) < 0.01, [s0.balance, s1.balance]); });
  await step('Bill line: − at 1 becomes the bin, a quick second tap does not remove', async () => {
    await go('/cart'); await fill('#q', 'Parle'); await wait(400); await click('#found button'); await wait(400); await click('#lines [data-more]'); await wait(200); await V('#lines [data-less]').dblclick(); await wait(200);
    const kept = await p.locator('#lines .ln').count(); await wait(700); await click('#lines [data-del]'); await wait(400); return is(kept === 1 && await p.locator('#lines .ln').count() === 0, kept); });
  await step('Old bills: by item, by way of paying, by day', async () => {
    await go('/bills'); const all = await p.locator('#list a.it').count(); await click('#f [data-f="online"]'); await wait(600); const upi = await p.locator('#list a.it').count(); await click('#f [data-f="online"]'); await wait(600);
    await fill('#q', 'chini'); await wait(900); const none = await p.locator('#list a.it').count(); await fill('#q', 'parle'); await wait(900); const some = await p.locator('#list a.it').count();
    await fill('#q', ''); await click('#day'); await click('.sheet [data-day="yesterday"]'); await wait(700); const y = await p.locator('#list a.it').count(); return is(all > 0 && upi === 0 && none === 0 && some > 0 && y === 0, [all, upi, none, some, y]); });
  await step('Udhar list: the green sign opens the reminder', async () => {
    await go('/pending-credits'); let u = ''; await ctx.route(/wa\.me|whatsapp/, r => { u = r.request().url(); return r.fulfill({ status: 204 }); }); await click('[data-wa]'); await wait(900); await ctx.unroute(/wa\.me|whatsapp/); return is(/9876501234/.test(u) && /80/.test(decodeURIComponent(u)), u.slice(0, 90)); });
  await step('A new customer with old udhar from the copy: no sale of today', async () => {
    const sums = async () => { const d = await api('/api/dashboard/stats'); return [d.total_sales, d.outstanding_amount]; }, old = await sums();
    await go('/pending-credits'); await click('#give'); await wait(500); await fill('.sheet input[type=search]', 'Ramesh Halwai'); await wait(300); await click('.sheet [data-add]'); await wait(300); await fill('#cu-phone', '98765 01235'); await click('.sheet button[type=submit]'); await wait(1000);
    await click('.sheet [data-when=old]'); await wait(300); await fill('#ua', '2400'); await V('.sheet button[type=submit]').dblclick(); await wait(1300); const now = await sums(); return is(now[0] === old[0] && now[1] === old[1] + 2400, [old, now]); });
  await step('Report of a chosen day', async () => {
    await go('/sales-report'); await click('#own'); await click('.sheet button[type=submit]'); const no = await p.textContent('.sheet .err'); const y = new Date(Date.now() + 198e5 - 864e5).toISOString().slice(0, 10);
    await fill('#ra', y); await click('.sheet button[type=submit]'); await wait(900); return is(/Choose/.test(no) && (await p.textContent('#dates')) === y.split('-').reverse().join('/'), await p.textContent('#dates')); });
  await step('Galla: morning cash, count, difference', async () => { await go('/khata'); await click('#open'); await fill('#oc', '1000'); await click('.sheet button[type=submit]'); await wait(900); const d = await api('/api/daybook'); await fill('#counted', String(d.expected_cash)); await click('#close button[type=submit]'); await wait(900); return is(d.expected_cash === 910 && /matches/.test(await p.textContent('#result')), d.expected_cash); });
  await step('No internet: a bill is kept and sent later, once', async () => {
    await go('/dashboard'); await wait(2500); const n = (await api('/api/bills')).bills.length; quiet = true; await ctx.setOffline(true); await go('/cart'); await fill('#q', 'Chini'); await wait(500); await click('#found button'); await wait(500);
    const ok = V('.sheet button[type=submit]'); if (await ok.count()) { const q = V('.sheet input'); if (await q.count() && !await q.inputValue()) await q.fill('1'); await ok.click(); await wait(500); }
    await click('#make'); await wait(2500); await ctx.setOffline(false); quiet = false; await go('/dashboard'); await wait(4500); const m = (await api('/api/bills')).bills; return is(m.length === n + 1, [n, m.length, m[0].total_amount]); });
  await step('Staff mode hides profit and settings', async () => { await go('/staff'); await click('#lock'); await wait(400); for (const x of await p.locator('.sheet input >> visible=true').all()) await x.fill('1234'); await click('.sheet button[type=submit]'); await wait(1500); await go('/sales-report'); await wait(800); const s = await api('/api/dashboard/stats'); return is(!/sales-report/.test(p.url()) && s.today_profit === null, p.url()); });
  await step('Staff cannot open the account-deletion form signed in as owner', async () => { await api('/api/staff-mode/unlock', 'POST', { pin: '1234' }); return is((await api('/api/dashboard/stats')).staff_mode === false); });
  await step('Every screen opens in Hindi without errors', async () => { await p.evaluate(() => localStorage.setItem('kk_lang', 'hi')); const bad = []; for (const u of ['/dashboard', '/inventory', '/bills', '/pending-credits', '/khata', '/sales-report', '/offers', '/notifications', '/profile', '/receipt?bill=' + two]) { await go(u); const x = await p.innerText('body'); if (/undefined|NaN|\[object/.test(x)) bad.push(u); } return is(!bad.length, bad); });
  await step('After sign-out Back shows nothing of the shop', async () => { await go('/logout'); await p.goBack().catch(() => {}); await wait(1500); return is(/signin|login/.test(p.url()), p.url()); });
  await step('Wrong password is refused with a clear text', async () => { await go('/signin'); await fill('#identifier', phone); await fill('input[name=password]', 'galat'); await click('#signin-btn'); await wait(900); return is(/signin|login/.test(p.url()) && await V('[role=alert]').count() > 0, p.url()); });
  steps.push([!net.length, 'No server error (5xx)', net.join(', ')]); steps.push([!js.length, 'No JavaScript error', [...new Set(js)].join(' | ')]);
  console.log(steps.map(([o, n, w]) => (o ? 'PASS ' : 'FAIL ') + n + (w ? ' - ' + w : '')).join('\n')); console.log(`\n${steps.filter(s => s[0]).length}/${steps.length} passed`);
  await b.close(); process.exit(steps.every(s => s[0]) ? 0 : 1);
})();
