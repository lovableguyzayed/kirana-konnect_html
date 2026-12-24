/*
 * Kirana Konnect - working without internet (loaded right after app-ui.js).
 *
 *  1. The last known items, customers and shop details are kept on this phone,
 *     so Home, Bill, Stock and Udhar open without internet.
 *  2. A bill, udhar or payment made without internet waits on this phone and is
 *     sent by itself later. Each entry has its own key: when the first try did
 *     reach the server and only the answer got lost, it is not saved twice.
 *
 * A waiting entry leaves this phone only after the server has saved it, or when
 * the shopkeeper removes it. It belongs to one shop and is only sent while that
 * shop is signed in. Buying prices and profit are never kept here.
 */
(function () {
    'use strict';
    var t = KK.t, esc = KK.esc, round = KK.round;
    var EVENT = 'kk-synced', WAIT_MS = 12000, used = false, usedAt = 0, sending = null, count = 0, bad = 0;

    // ---------------------------------------------------------------- storage
    function db() {
        return new Promise(function (ok, no) {
            if (!window.indexedDB) return no(new Error('no storage'));
            var r = indexedDB.open('kk-offline', 1);
            r.onupgradeneeded = function () { r.result.createObjectStore('keep', { keyPath: 'k' }); r.result.createObjectStore('wait', { keyPath: 'key' }); };
            r.onsuccess = function () { ok(r.result); }; r.onerror = function () { no(r.error); };
        });
    }
    function run(store, mode, fn) {
        return db().then(function (d) {
            return new Promise(function (ok, no) {
                var tx = d.transaction(store, mode), req = fn(tx.objectStore(store));
                tx.oncomplete = function () { d.close(); ok(req && req.result); };
                tx.onerror = tx.onabort = function () { d.close(); no(tx.error); };
            });
        });
    }
    function read(k) { return run('keep', 'readonly', function (s) { return s.get(k); }).catch(function () { return null; }); }
    function write(k, shop, data) { return run('keep', 'readwrite', function (s) { s.put({ k: k, shop: shop, at: Date.now(), data: data }); }).catch(function () {}); }
    function forgetShop() { return run('keep', 'readwrite', function (s) { s.clear(); }).catch(function () {}); }
    // The server shows these only to somebody who is signed out: the kept lists go
    // (entries that still have to be sent stay).
    if (/^\/(signin|login|signup)$/.test(location.pathname)) forgetShop();
    function waiting(shop) {
        return run('wait', 'readonly', function (s) { return s.getAll(); }).then(function (all) {
            return (all || []).filter(function (e) { return e.shop === shop; }).sort(function (a, b) { return a.at - b.at; });
        }).catch(function () { return []; });
    }
    function put(e) { return run('wait', 'readwrite', function (s) { s.put(e); }); }
    function drop(key) { return run('wait', 'readwrite', function (s) { s.delete(key); }); }

    // ---------------------------------------------------------------- who is signed in
    function timed(url, options, ms) {
        var c = window.AbortController && new AbortController(), timer = c && setTimeout(function () { c.abort(); }, ms);
        return fetch(url, Object.assign({ credentials: 'same-origin', cache: 'no-store' }, c ? { signal: c.signal } : {}, options)).then(function (r) {
            // The server is asleep or being updated: the same as no internet.
            if (r.status >= 502 && r.status <= 504) throw new Error('server ' + r.status);
            // The answer must arrive in time too, not only its first byte.
            return r.text().then(function (text) { clearTimeout(timer); return { status: r.status, ok: r.ok, text: text }; });
        }).catch(function (e) { clearTimeout(timer); throw e; });
    }
    function status() {
        return timed('/api/auth/status', {}, 8000).then(function (r) { return JSON.parse(r.text); }).then(function (me) {
            if (!me.authenticated) { forgetShop(); return me; }
            return read('me').then(function (old) {
                var other = old && old.shop !== me.shop_id, locked = old && !!old.data.staff_mode !== !!me.staff_mode;
                return (other || locked ? forgetShop() : Promise.resolve()).then(function () { write('me', me.shop_id, me); if (locked) refresh(me.shop_id); return me; });
            });
        });
    }
    var PUBLIC = /^\/(signin|signup|login|privacy|terms|contact|account-deletion|splash|pricing)?$/;
    // Asked once per screen and shared: KK.me.then(...). me.offline = the last known answer.
    KK.me = PUBLIC.test(location.pathname) ? new Promise(function () {}) : status().catch(function (e) {
        return read('me').then(function (rec) {
            if (!rec) throw e;
            goneOffline();
            return Object.assign({}, rec.data, { offline: true });
        });
    });
    KK.me.catch(function () {});

    // ---------------------------------------------------------------- what is kept
    function pickFields(o, names) { var out = {}; names.forEach(function (n) { if (o[n] !== undefined) out[n] = o[n]; }); return out; }
    var ITEM = ['id', 'name', 'barcode', 'category', 'sell_price', 'is_weight_based', 'stock_quantity', 'reorder_level', 'expiry_date', 'gst_rate', 'hsn_code', 'offer_percent', 'measure', 'unit', 'photo', 'sold'];
    var KEEP = {
        '/api/products': ['items', function (d) { return d.products.map(function (p) { return pickFields(p, ITEM); }); }],
        '/api/customers/with-balance?all=1': ['people', function (d) { return d.customers; }],
        '/api/staff': ['staff', function (d) { return d.staff.map(function (s) { return { name: s.name }; }); }],
        '/api/dashboard/stats': ['home', function (d) { return pickFields(d, ['total_sales', 'today_cash', 'today_online', 'today_udhar', 'udhar_received_today', 'transaction_count', 'outstanding_amount', 'customers_with_credit', 'total_products', 'total_customers', 'expired_products', 'low_stock_products', 'demo']); }],
        '/api/bills?limit=3': ['bills', function (d) { return d.bills; }]
    };
    function kept(url) { return !!KEEP[url] || /^\/api\/(search-customers\?|products\?barcode=|customer\/|customers\/[^/]+\/ledger$)/.test(url); }
    function keep(url, d) {
        if (KEEP[url]) KK.me.then(function (me) { if (!me.offline && me.shop_id) return write(KEEP[url][0], me.shop_id, KEEP[url][1](d)); }).catch(function () {});
    }

    // Lists change by adding or editing (DIRTY) and on other phones: fetched again
    // when needed, else at most every 3 hours to save mobile data.
    var DIRTY = 'kk_lists_old', LISTS = ['/api/products', '/api/customers/with-balance?all=1', '/api/staff', '/api/dashboard/stats'];
    function changed(url) { if (/^\/api\/(products|customers|staff|restore|seed-demo|offers|bills\/|payments\/|udhar\/)/.test(url)) try { localStorage.setItem(DIRTY, KK.key()); } catch (e) {} }
    function refresh(shop) {
        var old = null; try { old = localStorage.getItem(DIRTY); } catch (e) {}
        Promise.all(LISTS.map(function (url) {
            return read(KEEP[url][0]).then(function (rec) { if (old || !rec || rec.shop !== shop || Date.now() - rec.at > 3 * 36e5) return KK.api(url); });
        })).then(function () {  // the mark goes only when all have arrived and nothing changed meanwhile
            if (old && localStorage.getItem(DIRTY) === old) localStorage.removeItem(DIRTY);
        }).catch(function () {});
    }
    // A sale or payment the server has saved: the kept lists follow without a
    // download. An entry the server already had (its answer was lost) is only
    // missing in the lists that are older than the entry.
    function follow(kind, body, at, already) {
        var e = { kind: kind, body: body }, puts = [];
        function mine(rec) { return rec && (!already || rec.at < at); }
        return Promise.all([read('items'), read('people'), read('home')]).then(function (r) {
            var goods = mine(r[0]) && r[0], list = mine(r[1]) && r[1];
            if (mine(r[2]) && day(at) === day(Date.now())) { var d = todayOnly(r[2]); addToday(d, e); puts.push(write('home', r[2].shop, d)); }
            if (goods && e.kind === 'bill') {
                e.body.items.forEach(function (x) { if (x.product_id && !x.custom) goods.data.forEach(function (p) { if (String(p.id) === String(x.product_id)) p.stock_quantity = round(Math.max((p.stock_quantity || 0) - (x.weight || x.quantity), 0), 3); }); });
                puts.push(run('keep', 'readwrite', function (s) { s.put(goods); }));
            }
            if (list && e.body.customer_id && udharOf(e)) {
                list.data.forEach(function (c) { if (String(c.id) === String(e.body.customer_id)) { c.balance = round((c.balance || 0) + udharOf(e)); c.outstanding_balance = Math.max(c.balance, 0); } });
                puts.push(run('keep', 'readwrite', function (s) { s.put(list); }));
            }
            return Promise.all(puts);
        }).catch(function () {});
    }

    // ---------------------------------------------------------------- waiting entries added to the kept numbers
    function udharOf(e) {  // what this entry adds to the customer's udhar
        var b = e.body || {};
        if (e.kind === 'pay') return -b.amount;
        if (e.kind === 'udhar' || e.kind === 'old') return b.amount;
        if (e.kind === 'bill') return b.payment_mode === 'credit' ? b.total_amount : b.payment_mode === 'split' ? b.split.credit : 0;
        return 0;
    }
    function amountOf(e) { return e.kind === 'bill' ? e.body.total_amount : e.body ? e.body.amount : 0; }
    var day = function (ms) { return Math.floor((ms + 198e5) / 864e5); };
    function base() {
        return KK.me.then(function (me) {
            return Promise.all([read('items'), read('people'), waiting(me.shop_id)]).then(function (r) {
                var mine = function (x) { return x && x.shop === me.shop_id ? x : null; };
                return { me: me, items: mine(r[0]), people: mine(r[1]), wait: r[2] };
            });
        });
    }
    function people(b) {
        if (!b.people) return null;
        var list = b.people.data.map(function (c) { return Object.assign({}, c); }), byId = {};
        list.forEach(function (c) { byId[c.id] = c; });
        b.wait.forEach(function (e) {
            var c = e.customer; if (!c) return;
            if (!byId[c.id] && isNew(c.id)) { byId[c.id] = { id: c.id, name: c.name, phone: c.phone || '', address: c.address || '', balance: 0 }; list.push(byId[c.id]); }
            var x = byId[c.id], add = udharOf(e); if (!x) return;
            x.balance = round((x.balance || 0) + add); x.outstanding_balance = Math.max(x.balance, 0); x.advance = Math.max(-x.balance, 0);
            if (add > 0) { x.last_credit_at = new Date(e.at).toISOString(); x.due_since = x.due_since || x.last_credit_at; }
        });
        return list.sort(function (a, c) { return c.balance - a.balance || a.name.localeCompare(c.name); });
    }
    function items(b) {
        if (!b.items) return null;
        var sold = {}, now = day(Date.now());
        b.wait.forEach(function (e) { if (e.kind === 'bill') e.body.items.forEach(function (x) { if (x.product_id && !x.custom) sold[x.product_id] = (sold[x.product_id] || 0) + (x.weight || x.quantity); }); });
        return b.items.data.map(function (p) {
            p = Object.assign({}, p); if (sold[p.id]) p.stock_quantity = round(Math.max((p.stock_quantity || 0) - sold[p.id], 0), 3);
            var m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(p.expiry_date || '');
            p.is_low_stock = (p.stock_quantity || 0) <= (p.reorder_level || 0); p.is_expired = !!m && Date.UTC(m[3], m[2] - 1, m[1]) / 864e5 < now;
            if (p.is_expired) p.offer_percent = null;
            return p;
        });
    }
    // Kept numbers of an earlier day say nothing about today.
    function todayOnly(rec) {
        var d = Object.assign({}, rec.data);
        if (day(rec.at) !== day(Date.now())) d.total_sales = d.today_cash = d.today_online = d.today_udhar = d.udhar_received_today = d.transaction_count = 0;
        return d;
    }
    function addToday(d, e) {
        var x = e.body;
        if (e.kind === 'pay') d.udhar_received_today = round(d.udhar_received_today + x.amount);
        if (e.kind !== 'bill' && e.kind !== 'udhar') return;
        var credit = udharOf(e), total = amountOf(e), online = x.payment_mode === 'split' ? x.split.online : x.payment_mode === 'online' ? total : 0;
        d.transaction_count++; d.total_sales = round(d.total_sales + total); d.today_udhar = round(d.today_udhar + credit);
        d.today_online = round(d.today_online + online); d.today_cash = round(d.today_cash + total - credit - online);
    }
    function home(b, rec) {
        var d = todayOnly(rec), list = people(b);
        b.wait.forEach(function (e) { if (day(e.at) === day(Date.now())) addToday(d, e); });
        if (list) { var owe = list.filter(function (c) { return c.balance > 0.004; }); d.outstanding_amount = round(owe.reduce(function (s, c) { return s + c.balance; }, 0)); d.customers_with_credit = owe.length; }
        return d;
    }
    function isNew(id) { return /^new-/.test(String(id)); }

    // The answer to a GET from what this phone knows, or null.
    function get(url, quiet) {
        return base().then(function (b) {
            var list = people(b), goods = items(b), m, one;
            if (url === '/api/products') return goods && { products: goods };
            if (url === '/api/customers/with-balance?all=1') return list && { customers: list, total_due: round(list.reduce(function (s, c) { return s + Math.max(c.balance, 0); }, 0)) };
            if ((m = /^\/api\/search-customers\?q=(.*)$/.exec(url))) {
                var q = decodeURIComponent(m[1]).toLowerCase();
                return list && { customers: list.filter(function (c) { return c.name.toLowerCase().indexOf(q) >= 0 || String(c.phone || '').indexOf(q) >= 0; }).slice(0, 30) };
            }
            if ((m = /^\/api\/products\?barcode=(.*)$/.exec(url))) { var code = decodeURIComponent(m[1]); return goods && { products: goods.filter(function (p) { return p.barcode === code; }).slice(0, 1) }; }
            if ((m = /^\/api\/customers?\/([^/]+)(\/ledger)?$/.exec(url))) {
                one = list && list.filter(function (c) { return String(c.id) === m[1]; })[0]; if (!one) return null;
                if (!m[2]) return one;
                var left = one.balance;
                return { customer: one, partial: !isNew(one.id), entries: b.wait.filter(function (e) { return e.customer && String(e.customer.id) === m[1] && udharOf(e); }).reverse().map(function (e) {
                    var row = { type: { pay: 'payment', old: 'old' }[e.kind] || 'bill', waiting: e.key, at: new Date(e.at).toISOString(), amount: Math.abs(udharOf(e)), mode: e.body.payment_mode, balance: left,
                                note: e.kind === 'bill' ? e.body.items.slice(0, 3).map(function (i) { return i.name; }).join(', ') : e.body.note || '' };
                    left = round(left - udharOf(e)); return row;
                }) };
            }
            return KEEP[url] ? read(KEEP[url][0]).then(function (rec) {
                if (!rec || rec.shop !== b.me.shop_id) return null;
                return url === '/api/dashboard/stats' ? home(b, rec) : url === '/api/staff' ? { staff: rec.data } : { bills: rec.data };
            }) : null;
        }).then(function (d) { if (d && !quiet) goneOffline(); return d; }).catch(function () { return null; });
    }

    // ---------------------------------------------------------------- save now, or keep it here
    function confirmError(message, data) { var e = new Error(t(message)); e.data = Object.assign({ needs_confirm: true }, data); return e; }
    // The checks the server makes before saving, with what this phone knows.
    function check(kind, body, customer, b) {
        if (kind === 'old' && b.me.staff_mode) throw new Error(t('Owner PIN needed. Ask the shop owner to unlock.'));
        if (kind === 'pay' && !body.allow_advance) {
            var c = (people(b) || []).filter(function (x) { return String(x.id) === String(customer.id); })[0], bal = c ? c.balance : customer.balance || 0;
            if (body.amount > bal + 0.01) throw confirmError('This is more than the udhar', { balance: bal, advance: round(body.amount - Math.max(bal, 0)) });
        }
        if (kind === 'bill' && !body.confirmed) {
            var need = {}, problems = [], byId = {};
            (items(b) || []).forEach(function (p) { byId[p.id] = p; });
            body.items.forEach(function (x) { if (x.product_id && !x.custom) need[x.product_id] = (need[x.product_id] || 0) + (x.weight || x.quantity); });
            Object.keys(need).forEach(function (id) {
                var p = byId[id]; if (!p) return;
                if (p.is_expired) problems.push({ kind: 'expired', name: p.name, date: p.expiry_date });
                if (p.stock_quantity > 0 && need[id] > p.stock_quantity + 1e-6) problems.push({ kind: 'stock', name: p.name, stock: p.stock_quantity, wanted: round(need[id], 3), unit: p.unit });
            });
            if (problems.length) throw confirmError('Please check these items first', { problems: problems });
        }
    }
    function store(kind, url, body, customer, tried) {
        return base().then(function (b) {
            if (!b.me.shop_id) throw new Error('not signed in');
            check(kind, body, customer, b);
            var c = customer && customer.id ? { id: customer.id, key: customer.key, name: customer.name, phone: customer.phone, address: customer.address } : null;
            return put({ key: body.client_key, shop: b.me.shop_id, at: Date.now(), kind: kind, url: url, body: body, customer: c, tried: !!tried }).catch(function () { throw noNet(); }).then(function () {
                try { if (navigator.storage && navigator.storage.persist) navigator.storage.persist(); } catch (e) {}
                return base();
            });
        }, function () { throw noNet(); }).then(function (b) {
            recount(b.wait);
            var c = customer && (people(b) || []).filter(function (x) { return String(x.id) === String(customer.id); })[0];
            setTimeout(sync, 4000);  // the internet may only have hiccuped
            return { success: true, waiting: body.client_key, balance: c ? c.balance : round((customer && customer.balance || 0) + udharOf({ kind: kind, body: body })) };
        });
    }
    function noNet() { var e = new Error(t('No internet. NOT saved - please try again.')); e.offline = true; return e; }
    // Resolves like the server does; with .waiting when the entry stays on this phone for now.
    function save(kind, url, body, customer) {
        body.client_key = body.client_key || KK.key();
        // Known to be without internet: no second long wait for the same bill.
        if (navigator.onLine === false || (used && Date.now() - usedAt < 20000)) return store(kind, url, body, customer);
        return realCustomer(customer).then(function (id) {
            if (id) body.customer_id = id;
            return KK.api(url, 'POST', body, WAIT_MS).then(function (d) { return follow(kind, body, Date.now(), d.already_saved).then(function () { return d; }); });
        }).catch(function (e) {
            if (!e.offline) throw e;
            goneOffline();
            return store(kind, url, body, customer, true).catch(function (x) { if (x.data || x.offline) throw x; throw e; });
        });
    }

    // ---------------------------------------------------------------- customers added without internet
    function addCustomer(c) {  // c = {name, phone, address, allow_same_name}
        return base().then(function (b) {
            var list = people(b) || [], same = c.phone && list.filter(function (x) { return String(x.phone || '').slice(-10) === c.phone; })[0], twin = !same && !c.phone && !c.allow_same_name && list.filter(function (x) { return x.name.toLowerCase() === c.name.toLowerCase(); })[0];
            if (same || twin) {
                var e = new Error(t('{name}' + (same ? ' already uses this number' : ' is already in your list'), { name: (same || twin).name }));
                e.data = { existing_id: (same || twin).id, same_name: !!twin }; throw e;
            }
            if (!b.me.shop_id) throw noNet();
            var key = KK.key(), made = { id: 'new-' + key, key: key, name: c.name, phone: c.phone || '', address: c.address || '', balance: 0 };
            return put({ key: key, shop: b.me.shop_id, at: Date.now(), kind: 'customer', customer: made }).then(function () { return waiting(b.me.shop_id); }).then(function (w) { recount(w); return made; });
        });
    }
    // The server's number of a customer; one who is only on this phone is sent first.
    function realCustomer(c) {
        if (!c || !c.id) return Promise.resolve(null);
        if (!isNew(c.id)) return Promise.resolve(c.id);
        return KK.api('/api/customers', 'POST', { name: c.name, phone: c.phone || '', address: c.address || '', client_key: c.key || String(c.id).slice(4), allow_same_name: true }, WAIT_MS)
            .then(function (d) { return d.id; }, function (e) { if (e.data && e.data.existing_id) return e.data.existing_id; throw e; });
    }

    // ---------------------------------------------------------------- send what waits
    function sync(all) {
        if (sending) return sending;
        if (navigator.onLine === false || !window.KK || PUBLIC.test(location.pathname)) return Promise.resolve();
        var job = function () { return work(all === true); };
        // Two open tabs must not send together: the second waits, then finds nothing left.
        sending = (navigator.locks ? navigator.locks.request('kk-sync', job) : job())
            .catch(function () {}).then(function () { sending = null; strip(); });
        return sending;
    }
    function work(all) {
        var shop, sent = [];
        return KK.me.then(function (me) { return waiting(me.shop_id); }).then(function (list) {
            recount(list);
            if (!list.length) return;
            return status().then(function (me) {  // asked again: who is signed in right now?
                if (!me.authenticated) return;
                shop = me.shop_id; strip(true);
                var tried = {};
                return (function next() {
                    return waiting(shop).then(function (w) {
                        var e = w.filter(function (x) { return !tried[x.key] && (all || !x.error || x.retry); })[0];
                        if (!e) return;
                        tried[e.key] = 1;
                        return send(e).then(function (d) {
                            return read('sent').then(function (rec) {
                                var map = (rec && rec.data || []).slice(-60); map.push({ key: e.key, bill: d.bill_number, customer: e.kind === 'customer' ? d.id : null });
                                return write('sent', shop, map);
                            }).then(function () { return drop(e.key); }).then(function () { sent.push({ key: e.key, bill_number: d.bill_number }); });
                        }, function (x) {
                            if (x.offline) throw x;                              // internet is gone again: later
                            if (x.data && x.data.staff_mode) return;             // waits for the owner
                            e.error = x.data && x.data.error || 'Something went wrong. Please try again.';
                            e.retry = !(x.status < 500) || x.status === 429;     // the server's trouble, not the entry's
                            return put(e);
                        }).then(next);
                    });
                })();
            });
        }).catch(function () {}).then(function () { return shop ? waiting(shop) : null; }).then(function (w) {
            if (w) recount(w);
            if (!sent.length) return;
            changed('/api/products'); refresh(shop);
            KK.toast(sent.length === 1 ? '1 entry sent and saved.' : t('{n} entries sent and saved.', { n: sent.length }), 'ok');
            window.dispatchEvent(new CustomEvent(EVENT, { detail: sent }));
        });
    }
    // From now on the other waiting entries of this customer use the real number.
    function known(e, id) {
        var was = e.customer.id; e.customer.id = id;
        waiting(e.shop).then(function (w) { w.forEach(function (x) { if (x.key !== e.key && x.kind !== 'customer' && x.customer && x.customer.id === was) { x.customer.id = id; put(x); } }); });
    }
    function send(e) {
        return realCustomer(e.customer).then(function (id) {
            if (e.kind === 'customer') return { id: id };
            // The sale has already happened: it is written down as it was.
            if (id && isNew(e.customer.id)) known(e, id);
            var body = Object.assign({}, e.body, { client_key: e.key, age_seconds: Math.max(0, Math.round((Date.now() - e.at) / 1000)), confirmed: true, allow_advance: true });
            if (id) body.customer_id = id;
            e.tried = true;
            return KK.api(e.url, 'POST', body, 30000).then(function (d) { return follow(e.kind, body, e.at, d.already_saved).then(function () { return d; }); });
        });
    }

    // ---------------------------------------------------------------- the strip on top
    function goneOffline() { usedAt = Date.now(); if (!used) { used = true; strip(); } }
    function backOnline() { if (used) { used = false; strip(); } }
    function recount(list) { count = list.length; bad = list.filter(function (e) { return e.error; }).length; strip(); }
    var WORKS = /^\/(dashboard|cart|pending-credits|customer-ledger|inventory|receipt)$/;
    function strip(busy) {
        if (!document.body) return;
        var b = document.getElementById('kk-offline'), off = used || navigator.onLine === false;
        if (!off && !count) { if (b) b.remove(); return; }
        if (!b) {
            b = document.createElement('button'); b.type = 'button'; b.id = 'kk-offline'; b.setAttribute('data-raw', '');
            b.onclick = function () { if (count) show(); };
            document.body.insertBefore(b, document.body.firstChild);
        }
        b.className = off ? 'off' : bad ? 'bad' : '';
        var n = count === 1 ? t('1 entry is only on this phone.') : t('{n} entries are only on this phone.', { n: count });
        b.innerHTML = KK.icon(off ? 'wifi' : 'note') + '<span>' + esc(off ? (count ? t('No internet.') + ' ' + n : t(WORKS.test(location.pathname) ? 'No internet. Bills and udhar are kept on this phone.' : 'No internet. Changes here cannot be saved.')) :
            busy === true ? t('Sending...') : bad ? n + ' ' + t('Please look at them.') : n) + '</span>' + (count ? '<b>' + esc(t('See')) + '</b>' : '');
    }
    var TITLE = { bill: 'Bill', udhar: 'Udhar', old: 'Old udhar', pay: 'Money received', customer: 'New customer' };
    function show() {
        KK.me.then(function (me) { return waiting(me.shop_id); }).then(function (list) {
            if (!list.length) return;
            var w = KK.sheet('<h3>' + t('Only on this phone') + '</h3><p class="muted">' + t('These go to the server by themselves when the internet is back. Do not delete the app or its data before that.') + '</p><div class="list" style="margin:12px 0 0" data-raw>' + list.map(function (e, i) {
                return '<button type="button" class="it" data-i="' + i + '"><span class="mid"><span class="t">' + esc(t(TITLE[e.kind])) + (e.kind === 'customer' ? '' : ': ' + KK.inr(amountOf(e))) + '</span><span class="muted">' +
                    esc([e.customer ? e.customer.name : e.body && e.body.customer_name, KK.when(new Date(e.at).toISOString())].filter(Boolean).join(' · ')) + '</span>' + (e.error ? '<span class="out">' + esc(KK.serverText(e.error)) + '</span>' : '') + '</span>' + KK.icon('right') + '</button>';
            }).join('') + '</div><button type="button" class="btn" data-now>' + t('Send now') + '</button>');
            w.q('[data-now]').onclick = function () {
                var b = w.q('[data-now]'); b.disabled = true; b.textContent = t('Sending...');
                sync(true).then(function () { w.close(); if (count) KK.toast(navigator.onLine === false || used ? 'No internet yet. The entries stay safe on this phone.' : 'Some entries could not be sent. Tap the strip on top to see why.', 'error'); });
            };
            w.addEventListener('click', function (ev) { var b = ev.target.closest('[data-i]'); if (b) { w.close(); one(list[b.dataset.i]); } });
        });
    }
    function one(e) {
        var needs = e.error === 'Customer not found' || (e.error && e.customer && window.KKUdhar);
        var w = KK.sheet('<h3 data-raw>' + esc(t(TITLE[e.kind])) + (e.kind === 'customer' ? '' : ': ' + KK.inr(amountOf(e))) + '</h3><p class="muted" data-raw>' + esc([e.customer ? e.customer.name : '', KK.when(new Date(e.at).toISOString())].filter(Boolean).join(' · ')) + '</p>' +
            (e.error ? '<p class="note bad" data-raw>' + esc(KK.serverText(e.error)) + '</p>' : '') +
            (e.kind === 'bill' ? '<a class="btn line-b" href="/receipt?wait=' + encodeURIComponent(e.key) + '">' + KK.icon('bill') + t('See the bill') + '</a>' : '') +
            (needs && window.KKUdhar && e.kind !== 'customer' ? '<button type="button" class="btn" data-who>' + KK.icon('user') + t('Choose the customer again') + '</button>' : '') +
            '<button type="button" class="btn redtext" data-del>' + KK.icon('trash') + t('Remove this entry') + '</button>');
        if (w.q('[data-who]')) w.q('[data-who]').onclick = function () {
            KKUdhar.pick('Which customer?').then(function (c) {
                if (!c) return;
                e.customer = { id: c.id, key: c.key, name: c.name, phone: c.phone, address: c.address }; e.error = null; e.body.customer_id = c.id;
                put(e).then(function () { w.close(); return sync(true); });
            });
        };
        w.q('[data-del]').onclick = function () {
            KK.ask('Remove this entry?', e.tried ? 'It is removed from this phone. It may already have reached the server, so check the bills or udhar later.' : 'It was never sent to the server and will be gone.', 'Remove', true).then(function (yes) {
                if (yes) drop(e.key).then(function () { w.close(); return KK.me; }).then(function (me) { return waiting(me.shop_id); }).then(function (l) { recount(l); window.dispatchEvent(new CustomEvent(EVENT, { detail: [] })); });
            });
        };
    }

    // ---------------------------------------------------------------- a waiting bill for the receipt screen
    function dmy(iso) { return iso ? iso.split('-').reverse().join('/') : null; }
    function bill(key) {  // {bill} while it waits, {number} once it is saved, null when unknown
        return KK.me.then(function (me) { return Promise.all([waiting(me.shop_id), read('sent')]); }).then(function (r) {
            var e = r[0].filter(function (x) { return x.key === key; })[0], s = ((r[1] && r[1].data) || []).filter(function (x) { return x.key === key; })[0];
            if (!e) return s && s.bill ? { number: s.bill } : null;
            var b = e.body, credit = udharOf(e), online = b.payment_mode === 'split' ? b.split.online : b.payment_mode === 'online' ? b.total_amount : 0;
            return { bill: { bill_number: '', waiting: true, customer_id: null, customer_name: e.customer ? e.customer.name : b.customer_name || 'Walk-in Customer', customer_phone: e.customer ? e.customer.phone : '',
                created_at: new Date(e.at).toISOString(), subtotal: b.subtotal, discount_amount: b.discount_amount, tax_amount: b.tax_amount, tax_inclusive: b.tax_inclusive, round_off: b.round_off, total_amount: b.total_amount,
                payment_status: credit > 0 ? 'pending' : 'paid', credit_amount: credit, online_amount: online, cash_amount: round(b.total_amount - credit - online), due: credit, generated_by: b.generated_by, returns: [],
                items: b.items.map(function (i) { return { item_name: i.name, quantity: i.quantity, unit_price: i.unit_price, total_price: i.total_price, weight: i.weight, unit: i.unit === 'Ltr' ? 'ltr' : i.unit === 'Kg' ? 'kg' : 'pcs', gst_rate: i.gst_rate, mfg_date: dmy(i.mfg_date), exp_date: dmy(i.exp_date) }; }) } };
        });
    }
    function realId(id) {  // of a customer added without internet, once known
        return read('sent').then(function (r) { var s = ((r && r.data) || []).filter(function (x) { return 'new-' + x.key === id && x.customer; })[0]; return s ? s.customer : null; });
    }

    KK.offline = { EVENT: EVENT, kept: kept, keep: keep, get: get, save: save, addCustomer: addCustomer, isNew: isNew, realId: realId, sync: sync, changed: changed, bill: bill, online: backOnline, timed: timed,
        waiting: function () { return KK.me.then(function (me) { return waiting(me.shop_id); }).catch(function () { return []; }); },
        // Account deleted: nothing of that shop stays. Another shop's waiting entries are not touched.
        forget: function (phone) {
            return read('me').then(function (rec) {
                if (!rec || String(rec.data.phone || '').slice(-10) !== phone) return;
                return waiting(rec.shop).then(function (w) { return Promise.all(w.map(function (e) { return drop(e.key); })); }).then(forgetShop);
            }).catch(function () {});
        } };

    // ---------------------------------------------------------------- start
    if (PUBLIC.test(location.pathname)) return;
    document.addEventListener('DOMContentLoaded', function () {
        strip();
        KK.me.then(function (me) { return waiting(me.shop_id).then(function (l) { recount(l); if (l.length && !me.offline) sync(); }); }).catch(function () {});
        window.addEventListener('offline', function () { strip(); });
        window.addEventListener('online', function () { used = false; strip(); sync(); });
        document.addEventListener('visibilitychange', function () { if (!document.hidden && (count || used)) sync(); });
        setInterval(function () { if (count > bad && !document.hidden) sync(); }, 15000);
    });
    // Home, once it has loaded, makes sure that the lists and the main screens are on this phone.
    KK.offline.warm = function () {
        KK.me.then(function (me) {
            if (me.offline) return;
            refresh(me.shop_id);
            if (!navigator.serviceWorker) return;
            return navigator.serviceWorker.ready.then(function (r) { if (r.active) r.active.postMessage({ warm: true }); });
        }).catch(function () {});
    };
})();
