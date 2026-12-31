/*
 * Kirana Konnect - working without internet (loaded right after app-ui.js).
 *
 *  1. The last known items, customers and shop details are kept on this phone,
 *     so Home, Bill, Stock and Udhar open without internet.
 *     They also show first with internet, so a screen never waits for a slow
 *     server: KK.live() paints what is known here, then the server's answer.
 *     What was just changed on this phone is not shown from an old copy.
 *  2. A bill, udhar, payment, goods that came or an expense, written down without
 *     internet, waits on this phone and is sent by itself later. Each entry has its
 *     own key: when the first try did reach the server and only the answer got lost,
 *     it is not saved twice.
 *
 * A waiting entry leaves this phone only after the server has saved it, or when
 * the shopkeeper removes it. It belongs to one shop and is only sent while that
 * shop is signed in. Buying prices, profit and the galla are never kept in the
 * lists here; the last answers of those screens stay in the memory of the open
 * app only (sessionStorage) and go when staff mode starts or somebody signs out.
 */
(function () {
    'use strict';
    var t = KK.t, esc = KK.esc, round = KK.round;
    var OLD = 'kk_old', MEMORY = 'kk1 ';  // localStorage: names of lists that are out of date; sessionStorage: answers for the owner only
    var EVENT = 'kk-synced', WAIT_MS = 12000, used = false, usedAt = 0, sending = null, count = 0, bad = 0;

    // ---------------------------------------------------------------- storage
    var open = null;  // one connection for as long as the app is open
    function db() {
        return open = open || new Promise(function (ok, no) {
            if (!window.indexedDB) return no(new Error('no storage'));
            var r = indexedDB.open('kk-offline', 1);
            r.onupgradeneeded = function () { r.result.createObjectStore('keep', { keyPath: 'k' }); r.result.createObjectStore('wait', { keyPath: 'key' }); };
            r.onsuccess = function () { r.result.onclose = function () { open = null; }; r.result.onversionchange = function () { r.result.close(); open = null; }; ok(r.result); };
            r.onerror = function () { open = null; no(r.error); };
        });
    }
    function run(store, mode, fn, second) {
        return db().then(function (d) {
            var tx; try { tx = d.transaction(store, mode); } catch (e) { open = null; if (second) throw e; return run(store, mode, fn, true); }  // the phone closed it meanwhile
            return new Promise(function (ok, no) {
                var req = fn(tx.objectStore(store));
                tx.oncomplete = function () { ok(req && req.result); };
                tx.onerror = tx.onabort = function () { no(tx.error); };
            });
        });
    }
    function read(k) { return run('keep', 'readonly', function (s) { return s.get(k); }).catch(function () { return null; }); }
    function write(k, shop, data) { return run('keep', 'readwrite', function (s) { s.put({ k: k, shop: shop, at: Date.now(), data: data }); }).catch(function () {}); }
    function forgetShop() { forgetPrivate(); mark(null); return run('keep', 'readwrite', function (s) { s.clear(); }).catch(function () {}); }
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
            if (!me.authenticated) return forgetShop().then(function () { return me; });
            return read('me').then(function (old) {
                var other = old && old.shop !== me.shop_id, locked = old && !!old.data.staff_mode !== !!me.staff_mode;
                return (other || locked ? forgetShop() : Promise.resolve()).then(function () { return write('me', me.shop_id, me); })
                    .then(function () { mark(['me'], true); if (locked) refresh(me.shop_id); return me; });
            });
        });
    }
    var PUBLIC = /^\/(signin|signup|login|privacy|terms|contact|account-deletion|splash|pricing)?$/;
    // sure = the server's own answer: asked when the app opens, after a change of the shop, and again when it is a minute old.
    // KK.me, for the screens: KK.me.then(...). The last known answer at once, while the server
    // is asked; me.offline = known from this phone only, the server did not answer.
    var sure, sureAt = 0;
    function who() {
        sureAt = Date.now();
        var mine = sure = PUBLIC.test(location.pathname) ? new Promise(function () {}) : status();
        mine.then(function (me) { if (mine === sure && me.authenticated) KK.me = mine; }, function () {});
        KK.me = PUBLIC.test(location.pathname) ? mine : read('me').then(function (rec) {
            if (rec && !isOld('me')) { compare(mine, rec); return rec.data; }
            return mine.catch(function (e) {
                if (!rec) throw e;
                goneOffline();
                return Object.assign({}, rec.data, { offline: true });
            });
        });
        KK.me.catch(function () {});
    }
    function compare(mine, rec) {
        mine.then(function (me) {
            if (!me.authenticated) location.href = '/logout?again=1';
            else if (me.shop_id !== rec.shop || !!me.staff_mode !== !!rec.data.staff_mode) location.reload();
        }, goneOffline);
    }
    who();
    // Screens of the owner open from this phone too, so staff are sent away here (the server does not answer them either).
    if (/^\/(profile|sales-report|khata|staff|offers)$/.test(location.pathname)) KK.me.then(function (me) { if (me.staff_mode) location.replace('/dashboard?locked=1'); }).catch(function () {});

    // ---------------------------------------------------------------- what is kept
    function pickFields(o, names) { var out = {}; names.forEach(function (n) { if (o[n] !== undefined) out[n] = o[n]; }); return out; }
    var ITEM = ['id', 'name', 'barcode', 'category', 'sell_price', 'is_weight_based', 'stock_quantity', 'reorder_level', 'expiry_date', 'expiry_quantity', 'gst_rate', 'hsn_code', 'offer_percent', 'measure', 'unit', 'photo', 'sold'];
    var KEEP = {
        '/api/products': ['items', function (d) { return d.products.map(function (p) { return pickFields(p, ITEM); }); }],
        '/api/customers/with-balance?all=1': ['people', function (d) { return d.customers; }],
        '/api/offer-codes': ['codes', function (d) { return d.codes.map(function (c) { return pickFields(c, ['id', 'code', 'product_id', 'percent', 'rupees', 'min_total', 'ends_on']); }); }],
        '/api/staff': ['staff', function (d) { return d.staff.map(function (s) { return pickFields(s, ['name', 'role', 'absent_on']); }); }],
        '/api/dashboard/stats': ['home', function (d) { return pickFields(d, ['total_sales', 'today_cash', 'today_online', 'today_udhar', 'udhar_received_today', 'transaction_count', 'outstanding_amount', 'customers_with_credit', 'total_products', 'total_customers', 'expired_products', 'expiring_products', 'low_stock_products', 'demo']); }],
        '/api/bills?limit=3': ['bills', function (d) { return d.bills; }]
    };
    function kept(url) { return !!KEEP[url] || /^\/api\/(search-customers\?|products\?barcode=|customer\/|customers\/[^/]+\/ledger$)/.test(url); }
    // The last answers of other screens, to show something at once the next time.
    // Record 'a ' + address. Not for searches.
    var LAST = /^\/api\/(bills\/[^/]+$|bills\?(?!.*[?&]q=)page=1&|customers\/\d+\/ledger$|notifications$)/;
    // Only for the owner's eyes: in the memory of the open app, never on the phone.
    var PRIVATE = /^\/api\/(sales-data|daybook|expenses|suppliers|products\/\d+$|staff\?)/;
    var TODAY = /today|yesterday|sales-data|daybook|expenses/;  // says nothing any more the next day
    function forgetPrivate() { try { Object.keys(sessionStorage).forEach(function (k) { if (k.indexOf(MEMORY) === 0) sessionStorage.removeItem(k); }); } catch (e) {} }
    function forgetLast() { return run('keep', 'readwrite', function (s) { s.delete(IDBKeyRange.bound('a ', 'a!')); }).catch(function () {}); }
    var changedAt = 0, turn = 0;  // turn goes up with every change of the kept lists: a screen made before that paints again (screens.js)
    // asked = when the question went out: an answer from before a change on this phone is not kept.
    function keep(url, d, asked) {
        var rule = KEEP[url], last = LAST.test(url), mine = PRIVATE.test(url);
        if (!rule && !last && !mine) return;
        sure.then(function (me) {
            if (!me.shop_id || asked < changedAt) return;
            if (rule) return replace(rule[0], me.shop_id, rule[1](d)).then(function () { mark([rule[0]], true); if (rule[0] === 'home') recall(d); });
            if (last) return write('a ' + url, me.shop_id, d);
            if (!me.staff_mode) try { sessionStorage.setItem(MEMORY + url, JSON.stringify({ shop: me.shop_id, at: Date.now(), data: d })); } catch (e) { forgetPrivate(); }
        }).catch(function () {});
    }

    function replace(name, shop, data) {
        return read(name).then(function (rec) { if (!rec || JSON.stringify(rec.data) !== JSON.stringify(data)) turn++; return write(name, shop, data); });
    }

    var asking = {};  // one question at a time for the same list
    function list(url) { return asking[url] = asking[url] || KK.api(url).finally(function () { delete asking[url]; }); }
    // Home's numbers tell when items, customers or udhar were changed on another phone:
    // then the kept list does not add up to them any more.
    function recall(d) {
        function check(name, url, same) { read(name).then(function (rec) { if (!rec || !same(rec.data)) return list(url); }).catch(function () {}); }
        check('items', '/api/products', function (l) {
            return l.length === d.total_products && l.filter(function (p) { return (p.stock_quantity || 0) <= (p.reorder_level || 0); }).length === d.low_stock_products;
        });
        check('people', '/api/customers/with-balance?all=1', function (l) {
            return l.length === d.total_customers && Math.abs(l.reduce(function (sum, c) { return sum + (c.balance > 0.004 ? c.balance : 0); }, 0) - d.outstanding_amount) < 0.02;
        });
    }

    // Lists that are known to be out of date (changed here, not fetched again yet):
    // they are not shown first. Remembered across screens.
    var EVERY = ['items', 'people', 'staff', 'home', 'bills', 'me', 'codes'];
    function olds() { try { return JSON.parse(localStorage.getItem(OLD) || '[]'); } catch (e) { return []; } }
    function isOld(name) { return olds().indexOf(name) >= 0; }
    function mark(names, fine) {  // mark(null) = nothing is kept, so nothing is old
        try {
            var l = names ? olds().filter(function (x) { return names.indexOf(x) < 0; }) : [];
            if (names && !fine) l = l.concat(names);
            if (l.length) localStorage.setItem(OLD, JSON.stringify(l)); else localStorage.removeItem(OLD);
        } catch (e) {}
    }
    // Every change the server has saved. One item or customer: its new state is in the
    // answer and goes straight into the kept list. Anything else: the list is old now.
    // Resolves when the phone knows, so that the next screen is right.
    function changed(url, method, d) {
        var m, one = (m = /^\/api\/(products|customers)(?:\/(\d+)(?:\/(?:refill|photo|offers))?)?$/.exec(url)) && m;
        if (/^\/api\/notifications\//.test(url)) return run('keep', 'readwrite', function (s) { s.delete('a /api/notifications'); }).catch(function () {});
        changedAt = Date.now(); turn++; forgetPrivate();
        // A new bill, udhar or payment: follow() puts it into the lists.
        if (method === 'POST' && /^\/api\/(bills|udhar|payments|udhar\/old)$/.test(url)) return Promise.resolve();
        if (one) return Promise.all([forgetLast(), one[1] === 'products' ? patch('items', one[2], method, d.product && pickFields(d.product, ITEM)) : patch('people', one[2], method, d.id && pickFields(d, ['id', 'name', 'phone', 'address', 'balance', 'outstanding_balance', 'advance', 'offers', 'offer_sent_at']))]);
        var names = /^\/api\/(restore|seed-demo)/.test(url) ? EVERY : /^\/api\/(products|offers)/.test(url) ? ['items'] : /^\/api\/offer-codes/.test(url) ? ['codes'] : /^\/api\/bills\//.test(url) ? ['items', 'people', 'home', 'bills'] : /^\/api\/(customers|payments|udhar)/.test(url) ? ['people', 'home', 'bills'] :
            /^\/api\/staff(\/|$)/.test(url) ? ['staff'] : /^\/api\/(auth|gst-default|staff-discount|staff-mode)/.test(url) ? ['me'] : [];
        mark(names);
        if (names.indexOf('me') >= 0) { who(); if (KK.reset) KK.reset(); }
        return forgetLast();
    }
    function patch(name, id, method, row) {
        if (method !== 'DELETE' && !row) { mark([name]); return Promise.resolve(); }
        return read(name).then(function (rec) {
            if (!rec) return;
            var at = -1; rec.data.forEach(function (x, i) { if (String(x.id) === String(row ? row.id : id)) at = i; });
            if (method === 'DELETE') { if (at >= 0) rec.data.splice(at, 1); } else if (at >= 0) Object.assign(rec.data[at], row); else rec.data.push(row);
            return run('keep', 'readwrite', function (s) { s.put(rec); });
        }).catch(function () { mark([name]); });
    }
    // Lists change on other phones too: fetched again when old here, else at most
    // every 3 hours to save mobile data (each screen asks for its own list anyway).
    var LISTS = ['/api/products', '/api/customers/with-balance?all=1', '/api/staff', '/api/dashboard/stats', '/api/offer-codes'];
    function refresh(shop) {
        LISTS.forEach(function (url) {
            var name = KEEP[url][0];
            read(name).then(function (rec) { if (isOld(name) || !rec || rec.shop !== shop || Date.now() - rec.at > 3 * 36e5) return list(url); }).catch(function () {});
        });
        // Last answers of long ago make room.
        run('keep', 'readonly', function (s) { return s.getAll(IDBKeyRange.bound('a ', 'a!')); }).then(function (all) {
            var gone = (all || []).sort(function (a, b) { return b.at - a.at; }).slice(60);
            if (gone.length) return run('keep', 'readwrite', function (s) { gone.forEach(function (x) { s.delete(x.k); }); });
        }).catch(function () {});
    }

    // What this phone can show right now for a question to the server, or null.
    function first(url) {
        var m = /^\/api\/products\/(\d+)$/.exec(url), r = null;
        if (PRIVATE.test(url)) try { r = JSON.parse(sessionStorage.getItem(MEMORY + url) || 'null'); } catch (e) {}
        if (r) return KK.me.then(function (me) {
            if (me.shop_id === r.shop && !me.staff_mode && !(TODAY.test(url) && day(r.at) !== day(Date.now()))) return r.data;
            forgetPrivate(); return first(url);
        });
        // One item: all but the buying price is in the list.
        if (m) return isOld('items') ? Promise.resolve(null) : get('/api/products', true).then(function (d) {
            var p = d && d.products.filter(function (x) { return String(x.id) === m[1]; })[0]; return p ? { product: p, partial: true } : null;
        });
        if (url === '/api/low-stock-products') return isOld('items') ? Promise.resolve(null) : get('/api/products', true).then(function (d) {
            return d && { products: d.products.filter(function (p) { return p.is_low_stock; }).sort(function (a, b) { return a.stock_quantity - b.stock_quantity || (a.name < b.name ? -1 : 1); })
                .map(function (p) { return Object.assign({}, p, { suggested_reorder: (p.reorder_level || 0) * 3, unit: p.is_weight_based ? (p.measure === 'ltr' ? 'Ltr' : 'Kg') : 'Pcs' }); }) };
        });
        if (KEEP[url]) return isOld(KEEP[url][0]) || (url === '/api/dashboard/stats' && (isOld('people') || isOld('items'))) ? Promise.resolve(null) : get(url, true);
        if (/^\/api\/customer\/\d+$/.test(url)) return isOld('people') ? Promise.resolve(null) : get(url, true);
        if (!LAST.test(url)) return Promise.resolve(null);
        return base().then(function (b) {
            var c = /^\/api\/customers\/([^/]+)\/ledger$/.exec(url), waits = c && b.wait.some(function (e) { return e.customer && String(e.customer.id) === c[1]; });
            return (waits ? Promise.resolve(null) : read('a ' + url)).then(function (rec) {
                if (rec && rec.shop === b.me.shop_id && !(TODAY.test(url) && day(rec.at) !== day(Date.now()))) return rec.data;
                if (/^\/api\/bills\/[^/]+$/.test(url)) return billRow(decodeURIComponent(url.slice(11)), b.me.shop_id);
                // The name and the udhar are known; the entries follow.
                return c && !isOld('people') ? get(url, true).then(function (d) { return d && Object.assign(d, { partial: 'soon' }); }) : null;
            });
        });
    }
    // A bill that was not opened on this phone yet: its customer, time and total are in the lists.
    function billRow(number, shop) {
        return run('keep', 'readonly', function (s) { return s.getAll(IDBKeyRange.bound('a /api/bills?', 'a /api/bills@')); }).then(function (all) {
            return read('bills').then(function (r) {
                var row = null;
                (all || []).concat(r || []).forEach(function (rec) { if (rec.shop === shop) (rec.data.bills || rec.data).forEach(function (x) { if (x.bill_number === number) row = x; }); });
                return row && Object.assign({ partial: true }, row);
            });
        });
    }
    // Details behind the first rows of a list, fetched one after the other in a quiet moment:
    // then they open at once too. Only what this phone does not have yet.
    var next = [], fetching = false;
    function ahead(urls) {
        next = urls; if (fetching) return; fetching = true;
        (function one() {
            var url = next.shift(), saver = navigator.connection && navigator.connection.saveData;
            if (!url || saver || used || document.hidden) { fetching = false; return; }
            first(url).then(function (d) { return d && !d.partial ? null : KK.api(url); }).catch(function () { next = []; }).then(one);
        })();
    }
    // For every list on a screen: paint(data, true) with what this phone knows, at once, then
    // paint(data, false) with the server's answer. failed(error) when there is nothing to show.
    // A screen that is only being made ready behind the open one does not ask the server yet.
    KK.live = function (url, paint, failed) {
        var answered = false, shown = false, page = KK.page && KK.page();
        function draw(d, kept) { if (page && page.dead) return; KK.within(page, function () { paint(d, kept); }); if (KK.isOpen(page)) KK.settle(); }
        var known = first(url).catch(function () { return null; }).then(function (d) { if (d && !answered) { shown = true; draw(d, true); } });
        if (page) { page.busy.push(known); if (page.ahead) return known; }
        return KK.api(url).then(function (d) { answered = true; draw(d, false); return d; }, function (e) {
            return known.then(function () { return e; });  // without internet the answer is "no" before this phone has looked at its own list
        }).then(function (e) {
            if (answered) return e;
            answered = true;
            if (page && page.dead) return;
            if (!shown || e.status < 500) { if (failed) KK.within(page, function () { failed(e); }); }
            else if (e.offline) goneOffline(); else KK.toast(e.message, 'error');
        });
    };

    // A sale or payment the server has saved: the kept lists follow without a
    // download. An entry the server already had (its answer was lost) is only
    // missing in the lists that are older than the entry.
    function follow(kind, body, at, d, customer) {
        turn++;
        if (kind === 'refill' || kind === 'expense') return Promise.resolve();  // changed() has put the item of the answer into the list
        var already = d.already_saved, e = { kind: kind, body: body, at: at, customer: customer }, puts = [];
        puts.push(kind === 'bill' && !already && d.bill_number ? newBill(e, d.bill_number) : forgetLast());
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

    // The bill just saved opens at once: this phone knows all of it. It also comes on top of the kept lists.
    function newBill(e, number) {
        var b = Object.assign(billOf(e), { bill_number: number, waiting: false, customer_id: e.body.customer_id || null, payment_mode: e.body.payment_mode }), row = pickFields(b, ['bill_number', 'customer_id', 'customer_name', 'created_at', 'total_amount', 'payment_mode', 'payment_status', 'generated_by', 'by_role']);
        row.item_count = e.body.items.length; row.goods = e.body.items.slice(0, 2).map(function (x) { return x.name || x.item_name; });
        return sure.then(function (me) {
            return Promise.all(['bills', 'a /api/bills?page=1&per_page=30&day=today', 'a /api/bills?page=1&per_page=30'].map(function (k, i) {
                return read(k).then(function (rec) {
                    if (!rec || rec.shop !== me.shop_id) return;
                    if (i === 1 && (day(rec.at) !== day(Date.now()) || day(e.at) !== day(Date.now()))) return run('keep', 'readwrite', function (s) { s.delete(k); });
                    var d = rec.data, list = i ? d.bills : d; if (list.some(function (x) { return x.bill_number === number; })) return;
                    list.unshift(row); list.splice(i ? 30 : 3); if (i) { d.total++; d.pages = Math.ceil(d.total / 30); if (d.sum != null) d.sum = round(d.sum + row.total_amount); }
                    return run('keep', 'readwrite', function (s) { s.put(rec); });
                });
            }).concat(run('keep', 'readwrite', function (s) {
                // Kept lists of only udhar, only cash, only UPI: asked for again.
                s.delete(IDBKeyRange.bound('a /api/bills?page=1&per_page=30&day=today&', "a /api/bills?page=1&per_page=30&day=today'"));
                ['mode', 'status'].forEach(function (x) { s.delete(IDBKeyRange.bound('a /api/bills?page=1&per_page=30&' + x + '=', 'a /api/bills?page=1&per_page=30&' + x + '>')); });
                 s.delete('a /api/customers/' + b.customer_id + '/ledger');
                s.put({ k: 'a /api/bills/' + encodeURIComponent(number), shop: me.shop_id, at: Date.now(), data: Object.assign({ mine: true }, b) });
            })));
        }).catch(forgetLast);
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
            if (!byId[c.id] && isNew(c.id)) { byId[c.id] = { id: c.id, name: c.name, phone: c.phone || '', address: c.address || '', offers: !!c.offers, balance: 0 }; list.push(byId[c.id]); }
            var x = byId[c.id], add = udharOf(e); if (!x) return;
            x.balance = round((x.balance || 0) + add); x.outstanding_balance = Math.max(x.balance, 0); x.advance = Math.max(-x.balance, 0);
            if (add > 0) { x.last_credit_at = new Date(e.at).toISOString(); x.due_since = x.due_since || x.last_credit_at; }
        });
        return list.sort(function (a, c) { return c.balance - a.balance || a.name.localeCompare(c.name); });
    }
    function items(b) {
        if (!b.items) return null;
        var byId = {}, now = day(Date.now()), list = b.items.data.map(function (p) { return byId[p.id] = Object.assign({}, p); });
        // In the order in which it happened: the goods that were sold may have come just before.
        b.wait.forEach(function (e) {
            if (e.kind === 'bill') e.body.items.forEach(function (x) { var p = !x.custom && byId[x.product_id]; if (p) p.stock_quantity = round(Math.max((p.stock_quantity || 0) - (x.weight || x.quantity), 0), 3); });
            if (e.kind === 'refill' && byId[e.about.id]) came(byId[e.about.id], e.body, day(e.at));
        });
        return list.map(function (p) {
            p.is_low_stock = (p.stock_quantity || 0) <= (p.reorder_level || 0); p.is_expired = dayOf(p.expiry_date) < now;
            if (p.is_expired) p.offer_percent = null;
            return p;
        });
    }
    function dayOf(dmy) { var m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(dmy || ''); return m ? Date.UTC(m[3], m[2] - 1, m[1]) / 864e5 : NaN; }
    // Goods that came, as refill_product() in app.py counts them in.
    function came(p, x, on) {
        var here = Math.max(p.stock_quantity || 0, 0), date = dmy(x.expiry_date);
        p.stock_quantity = round(here + x.quantity, 3);
        if (here <= 0) { if (date) p.offer_percent = null; p.expiry_date = date || (dayOf(p.expiry_date) >= on ? p.expiry_date : null); p.expiry_quantity = null; }
        else if (date && !(dayOf(p.expiry_date) <= dayOf(date))) { p.expiry_date = date; p.expiry_quantity = x.quantity; }
        if (x.price && Math.abs(x.price_was - p.sell_price) < 0.005) p.sell_price = x.price;
        if (x.reorder_level !== undefined) p.reorder_level = x.reorder_level;
        if (x.barcode !== undefined) p.barcode = x.barcode || null;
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
        var goods = items(b);
        if (goods) {
            d.total_products = goods.length; d.low_stock_products = goods.filter(function (p) { return p.is_low_stock; }).length;
            d.expired_products = goods.filter(function (p) { return p.is_expired && p.stock_quantity > 0; }).length;
            d.expiring_products = goods.filter(function (p) { var n = dayOf(p.expiry_date) - day(Date.now()); return n >= 0 && n <= 30 && p.stock_quantity > 0; }).length;
        }
        if (list) { d.total_customers = list.length; var owe = list.filter(function (c) { return c.balance > 0.004; }); d.outstanding_amount = round(owe.reduce(function (s, c) { return s + c.balance; }, 0)); d.customers_with_credit = owe.length; }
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
                return url === '/api/dashboard/stats' ? home(b, rec) : url === '/api/staff' ? { staff: rec.data } : url === '/api/offer-codes' ? { codes: rec.data } : { bills: rec.data };
            }) : null;
        }).then(function (d) { if (d && !quiet) goneOffline(); return d; }).catch(function () { return null; });
    }

    // ---------------------------------------------------------------- save now, or keep it here
    function confirmError(message, data) { var e = new Error(t(message)); e.data = Object.assign({ needs_confirm: true }, data); return e; }
    // The checks the server makes before saving, with what this phone knows.
    function check(kind, body, customer, b, about) {
        if (kind === 'refill' && body.barcode) (items(b) || []).forEach(function (p) { if (p.barcode === body.barcode && p.id !== about.id) throw new Error(t('{name} already has this barcode', { name: p.name })); });
        if ((kind === 'old' || kind === 'expense') && b.me.staff_mode) throw new Error(t('Owner PIN needed. Ask the shop owner to unlock.'));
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
    function store(kind, url, body, customer, tried, about) {
        return base().then(function (b) {
            if (!b.me.shop_id) throw new Error('not signed in');
            check(kind, body, customer, b, about);
            var c = customer && customer.id ? { id: customer.id, key: customer.key, name: customer.name, phone: customer.phone, address: customer.address, offers: customer.offers } : null;
            return put({ key: body.client_key, shop: b.me.shop_id, at: Date.now(), kind: kind, url: url, body: body, customer: c, tried: !!tried, about: about }).catch(function () { throw noNet(); }).then(function () {
                turn++;
                // The last answer about these items tells an older stock: their page is made from the list now.
                try { (kind === 'refill' ? [about.id] : kind === 'bill' ? body.items.map(function (x) { return x.product_id; }) : []).forEach(function (id) { sessionStorage.removeItem(MEMORY + '/api/products/' + id); }); } catch (e) {}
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
    // Goods must reach the server in the order in which they came and were sold: does one with
    // the same goods still wait here? First that one is sent; when it can not be, this one waits behind it.
    function mustWait(kind, body, about) {
        if (kind !== 'bill' && kind !== 'refill') return Promise.resolve(false);
        function has(items, id) { return items.some(function (x) { return !x.custom && String(x.product_id) === String(id); }); }
        function look() {
            return KK.offline.waiting().then(function (w) {
                return w.some(function (e) {
                    if (e.error && !e.retry) return false;
                    return kind === 'bill' ? e.kind === 'refill' && has(body.items, e.about.id) : e.kind === 'bill' ? has(e.body.items, about.id) : e.kind === 'refill' && String(e.about.id) === String(about.id);
                });
            });
        }
        return look().then(function (yes) { return yes && sync().then(look); });
    }
    // Resolves like the server does; with .waiting when the entry stays on this phone for now.
    // about = what the entry is, for the list of waiting entries (goods and expenses).
    function save(kind, url, body, customer, about) {
        // Pressed again after neither the server nor this phone could keep it: the same entry, the same key.
        var one = about && KK.once(url, body), before = !!(one && one.sent);
        body.client_key = body.client_key || (one ? one.key : KK.key());
        function here(tried) { return store(kind, url, body, customer, tried || before, about).then(function (d) { if (one) one.answered(); return d; }); }
        // Known to be without internet: no second long wait for the same bill.
        if (navigator.onLine === false || (used && Date.now() - usedAt < 20000)) return here(false);
        return mustWait(kind, body, about).then(function (yes) {
            if (yes) return here(false);
            if (one) one.away();
            return realCustomer(customer).then(function (id) {
                if (id) body.customer_id = id;
                return KK.api(url, 'POST', body, WAIT_MS).then(function (d) { if (one) one.answered(); return follow(kind, body, Date.now(), d, customer).then(function () { return d; }); });
            }).catch(function (e) {
                if (one && e.status < 500) one.answered();
                if (!e.offline) throw e;
                goneOffline();
                return here(true).catch(function (x) { if (x.data || x.offline) throw x; throw e; });
            });
        });
    }

    // ---------------------------------------------------------------- customers added without internet
    function addCustomer(c) {  // c = {name, phone, address, offers, allow_same_name}
        return base().then(function (b) {
            var list = people(b) || [], same = c.phone && list.filter(function (x) { return String(x.phone || '').slice(-10) === c.phone; })[0], twin = !same && !c.allow_same_name && list.filter(function (x) { return x.name.toLowerCase() === c.name.toLowerCase() && !(c.phone && x.phone); })[0];
            if (same || twin) {
                var e = new Error(t('{name}' + (same ? ' already uses this number' : ' is already in your list'), { name: (same || twin).name }));
                e.data = { existing_id: (same || twin).id, same_name: !!twin, existing: same || twin }; throw e;
            }
            if (!b.me.shop_id) throw noNet();
            var key = KK.key(), made = { id: 'new-' + key, key: key, name: c.name, phone: c.phone || '', address: c.address || '', offers: !!c.offers, balance: 0 };
            return put({ key: key, shop: b.me.shop_id, at: Date.now(), kind: 'customer', customer: made }).then(function () { return waiting(b.me.shop_id); }).then(function (w) { recount(w); return made; });
        });
    }
    // The server's number of a customer; one who is only on this phone is sent first.
    function realCustomer(c) {
        if (!c || !c.id) return Promise.resolve(null);
        if (!isNew(c.id)) return Promise.resolve(c.id);
        return KK.api('/api/customers', 'POST', { name: c.name, phone: c.phone || '', address: c.address || '', offers: !!c.offers, client_key: c.key || String(c.id).slice(4), allow_same_name: true }, WAIT_MS)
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
            mark(['items', 'people', 'home']); refresh(shop);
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
            return KK.api(e.url, 'POST', body, 30000).catch(function (x) { if (x.data && x.data.already) return { already: true }; throw x; }).then(function (d) { return follow(e.kind, body, e.at, d, e.customer).then(function () { return d; }); });
        });
    }

    // ---------------------------------------------------------------- the strip on top
    function goneOffline() { usedAt = Date.now(); if (!used) { used = true; strip(); } }
    function backOnline() { if (used) { used = false; strip(); } }
    function recount(list) { count = list.length; bad = list.filter(function (e) { return e.error; }).length; strip(); window.dispatchEvent(new Event('kk-waiting')); }
    var WORKS = /^\/(dashboard|cart|pending-credits|customer-ledger|inventory|receipt)$/;
    var KEPT = { '/refill-stock': 'Goods that came are kept on this phone.', '/khata?tab=kharcha': 'Expenses are kept on this phone.' };
    function strip(busy) {
        if (!document.body) return;
        var b = document.getElementById('kk-offline'), off = used || navigator.onLine === false, path = KK.path ? KK.path() : location.pathname, keeps = KEPT[path] || (KK.path && KEPT[KK.path(true)]);
        if (!off && !count) { if (b) b.remove(); return; }
        if (!b) {
            b = document.createElement('button'); b.type = 'button'; b.id = 'kk-offline'; b.setAttribute('data-raw', '');
            b.onclick = function () { if (count) show(); };
            document.body.insertBefore(b, document.body.firstChild);
        }
        b.className = off ? 'off' : bad ? 'bad' : '';
        var n = count === 1 ? t('1 entry is only on this phone.') : t('{n} entries are only on this phone.', { n: count });
        var off1 = navigator.onLine === false ? 'No internet.' : 'The server is not answering yet.';
        b.innerHTML = KK.icon(off ? 'wifi' : 'note') + '<span>' + esc(off ? (!count && keeps ? t(off1) + ' ' + t(keeps) : count ? t(off1) + ' ' + n : navigator.onLine === false ? t(WORKS.test(path) ? 'No internet. Bills and udhar are kept on this phone.' : 'No internet. Changes here cannot be saved.') :
                t(WORKS.test(path) ? 'The server is not answering yet. Bills and udhar are kept on this phone.' : 'The server is not answering yet. Changes here cannot be saved.')) :
            busy === true ? t('Sending...') : bad ? n + ' ' + t('Please look at them.') : n) + '</span>' + (count ? '<b>' + esc(t('See')) + '</b>' : '');
    }
    var TITLE = { bill: 'Bill', udhar: 'Udhar', old: 'Old udhar', pay: 'Money received', customer: 'New customer', refill: 'Stock came', expense: 'Expenses' };
    // What the owner typed about buying prices and expenses is not for the staff.
    function secret(e, me) { return !!me.staff_mode && (e.kind === 'expense' || (e.kind === 'refill' && !!(e.body.total_cost || e.body.cost_price || e.body.price || e.body.supplier_id))); }
    function title(e, hide) { return t(TITLE[e.kind]) + (e.kind === 'refill' ? ': ' + e.about.name : e.kind === 'customer' || hide ? '' : ': ' + KK.inr(amountOf(e))); }
    function detail(e, hide) {
        var b = e.body || {};
        return [e.kind === 'refill' && '+ ' + KK.qty(b.quantity, e.about.unit), !hide && b.total_cost && KK.inr(b.total_cost), !hide && e.kind === 'expense' && t(b.category), !hide && e.kind === 'expense' && b.note,
                e.customer ? e.customer.name : b.customer_name, KK.when(new Date(e.at).toISOString())].filter(Boolean).join(' · ');
    }
    function show() {
        KK.me.then(function (me) { return waiting(me.shop_id).then(function (list) {
            if (!list.length) return;
            var w = KK.sheet('<h3>' + t('Only on this phone') + '</h3><p class="muted">' + t('These go to the server by themselves when the internet is back. Do not delete the app or its data before that.') + '</p><div class="list" style="margin:12px 0 0" data-raw>' + list.map(function (e, i) {
                return '<button type="button" class="it" data-i="' + i + '"><span class="mid"><span class="t">' + esc(title(e, secret(e, me))) + '</span><span class="muted">' + esc(detail(e, secret(e, me))) + '</span>' + (e.error ? '<span class="out">' + esc(KK.serverText(e.error)) + '</span>' : '') + '</span>' + KK.icon('right') + '</button>';
            }).join('') + '</div><button type="button" class="btn" data-now>' + t('Send now') + '</button>');
            w.q('[data-now]').onclick = function () {
                var b = w.q('[data-now]'); b.disabled = true; b.textContent = t('Sending...');
                sync(true).then(function () { w.close(); if (count) KK.toast(navigator.onLine === false || used ? 'No internet yet. The entries stay safe on this phone.' : 'Some entries could not be sent. Tap the strip on top to see why.', 'error'); });
            };
            w.addEventListener('click', function (ev) { var b = ev.target.closest('[data-i]'); if (b) { w.close(); if (secret(list[b.dataset.i], me)) KK.toast('Owner PIN needed. Ask the shop owner to unlock.', 'error'); else one(list[b.dataset.i]); } });
        }); });
    }
    function one(e) {
        var needs = e.error === 'Customer not found' || (e.error && e.customer && window.KKUdhar);
        var w = KK.sheet('<h3 data-raw>' + esc(title(e)) + '</h3><p class="muted" data-raw>' + esc(detail(e)) + '</p>' +
            (e.error ? '<p class="note bad" data-raw>' + esc(KK.serverText(e.error)) + '</p>' : '') +
            (e.kind === 'bill' ? '<a class="btn line-b" href="/receipt?wait=' + encodeURIComponent(e.key) + '">' + KK.icon('bill') + t('See the bill') + '</a>' : '') +
            (needs && window.KKUdhar && e.kind !== 'customer' ? '<button type="button" class="btn" data-who>' + KK.icon('user') + t('Choose the customer again') + '</button>' : '') +
            '<button type="button" class="btn redtext" data-del>' + KK.icon('trash') + t('Remove this entry') + '</button>');
        if (w.q('[data-who]')) w.q('[data-who]').onclick = function () {
            KKUdhar.pick('Which customer?').then(function (c) {
                if (!c) return;
                e.customer = { id: c.id, key: c.key, name: c.name, phone: c.phone, address: c.address, offers: c.offers }; e.error = null; e.body.customer_id = c.id;
                put(e).then(function () { w.close(); return sync(true); });
            });
        };
        w.q('[data-del]').onclick = function () {
            KK.ask('Remove this entry?', e.tried ? e.about ? 'It is removed from this phone. It may already have reached the server, so check the stock or the expenses later.' : 'It is removed from this phone. It may already have reached the server, so check the bills or udhar later.' : 'It was never sent to the server and will be gone.', 'Remove', true).then(function (yes) {
                if (yes) drop(e.key).then(function () { turn++; w.close(); return KK.me; }).then(function (me) { return waiting(me.shop_id); }).then(function (l) { recount(l); window.dispatchEvent(new CustomEvent(EVENT, { detail: [] })); });
            });
        };
    }

    // ---------------------------------------------------------------- a waiting bill for the receipt screen
    function dmy(iso) { return iso ? iso.split('-').reverse().join('/') : null; }
    function billOf(e) {  // an entry of this phone as the receipt screen wants it
        var b = e.body, credit = udharOf(e), online = b.payment_mode === 'split' ? b.split.online : b.payment_mode === 'online' ? b.total_amount : 0;
        return { bill_number: '', waiting: true, customer_id: null, customer_name: e.customer ? e.customer.name : b.customer_name || 'Walk-in Customer', customer_phone: e.customer ? e.customer.phone : '',
            created_at: new Date(e.at).toISOString(), subtotal: b.subtotal, discount_amount: b.discount_amount, tax_amount: b.tax_amount, tax_inclusive: b.tax_inclusive, round_off: b.round_off, total_amount: b.total_amount, offer_code: b.offer_code, offer_off: b.offer_off,
            payment_status: credit > 0 ? 'pending' : 'paid', credit_amount: credit, online_amount: online, cash_amount: round(b.total_amount - credit - online), due: credit, generated_by: b.generated_by, by_role: b.by_role, returns: [],
            items: b.items.map(function (i) { return { item_name: i.name, quantity: i.quantity, unit_price: i.unit_price, total_price: i.total_price, weight: i.weight, unit: i.unit === 'Ltr' ? 'ltr' : i.unit === 'Kg' ? 'kg' : 'pcs', gst_rate: i.gst_rate, mfg_date: dmy(i.mfg_date), exp_date: dmy(i.exp_date), offer_off: i.offer_off, offer_code: i.offer_code ? b.offer_code : null }; }) };
    }
    function bill(key) {  // {bill} while it waits, {number} once it is saved, null when unknown
        return KK.me.then(function (me) { return Promise.all([waiting(me.shop_id), read('sent')]); }).then(function (r) {
            var e = r[0].filter(function (x) { return x.key === key; })[0], s = ((r[1] && r[1].data) || []).filter(function (x) { return x.key === key; })[0];
            if (!e) return s && s.bill ? { number: s.bill } : null;
            return { bill: billOf(e) };
        });
    }
    function realId(id) {  // of a customer added without internet, once known
        return read('sent').then(function (r) { var s = ((r && r.data) || []).filter(function (x) { return 'new-' + x.key === id && x.customer; })[0]; return s ? s.customer : null; });
    }

    // Another screen is open now (screens.js), or another tab of it.
    function again() { if (document.getElementById('kk-offline')) strip(); }
    function moved() {
        again();
        if (Date.now() - sureAt < 60000 || document.hidden) return;
        sureAt = Date.now(); var mine = status();
        read('me').then(function (rec) { return mine.then(function (me) { sure = mine; if (me.authenticated) KK.me = mine; if (rec) compare(mine, rec); if (rec && JSON.stringify(rec.data) !== JSON.stringify(me)) KK.reset(); }); }).catch(goneOffline);
    }
    KK.offline = { EVENT: EVENT, realCustomer: realCustomer, turn: function () { return turn; }, moved: moved, strip: again, ahead: ahead, me: function () { return sure.catch(function () { return KK.me; }); }, kept: kept, keep: keep, get: get, save: save, addCustomer: addCustomer, isNew: isNew, realId: realId, sync: sync, changed: changed, bill: bill, look: one, online: backOnline, timed: timed,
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
        setInterval(function () {
            if (document.hidden) return;
            if (count > bad) sync();
            // The server slept or the internet was away: ask again, and when it is back show its numbers.
            else if (used && navigator.onLine !== false) status().then(function () { backOnline(); window.dispatchEvent(new CustomEvent(EVENT, { detail: [] })); }).catch(function () {});
        }, 15000);
    });
    // Home, once it has loaded, makes sure that the lists and the main screens are on this phone.
    KK.offline.warm = function () {
        sure.then(function (me) {
            if (!me.authenticated) return;
            refresh(me.shop_id);
            if (!navigator.serviceWorker) return;
            return navigator.serviceWorker.ready.then(function (r) { if (r.active) r.active.postMessage({ warm: true }); });
        }).catch(function () {});
    };
})();
