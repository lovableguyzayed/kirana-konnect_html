/*
 * Kirana Konnect - one app, many screens (loaded last in <head>).
 *
 * The browser opens a page only once, when the app starts. After that a tap
 * changes only what is between the top and the bottom bar, like in a native app:
 * no page load, no white moment, no loading bar.
 *
 *  - Every screen is still its own template with its own address: it also opens
 *    alone (app start, an old link, no service worker).
 *  - A template has one <div class="screen"> and one script:
 *        KK.screen(function ({ KK, document, window, location, history }) { ... });
 *    These belong to that screen only: getElementById looks inside it, and
 *    location.href = '/bills' opens the screen without a page load. So a late
 *    answer can never write into another screen, and two screens may use the
 *    same ids.
 *  - Home, Stock, Bill and Udhar stay alive and keep their place. What a screen
 *    does again when it is shown again: window.addEventListener(KK.offline.EVENT, load).
 *  - Back goes to the screen before, at the same place. The tabs do not pile up:
 *    from any tab Back leads to Home, and from Home out of the app.
 */
(function () {
    'use strict';
    // The same lists as in sw.js (tests/test_instant.py compares them).
    var SCREENS = ['/dashboard', '/inventory', '/cart', '/pending-credits', '/receipt', '/product-details', '/bills', '/refill-stock',
        '/add-item', '/low-stock', '/expiry-alert', '/notifications', '/ready-items', '/profile', '/sales-report', '/khata', '/staff', '/offers'];
    var OWNER = ['/profile', '/sales-report', '/khata', '/staff', '/offers'];
    var SAME = { '/customer-ledger': '/pending-credits', '/product-details-weight': '/product-details', '/refill-stock-weight': '/refill-stock' };
    var TABS = ['/dashboard', '/inventory', '/cart', '/pending-credits'], HOME = TABS[0];
    var FRESH = 10000;   // shown again sooner than this, and nothing changed: the server is not asked again
    var WAIT = 80;       // at most so long a screen waits for the numbers of this phone before it shows
    var ALIVE = 5;       // so many screens behind the open one stay as they are

    var codes = {}, parts = {}, loads = {};      // by screen: its script, its empty page, the promise of both
    var tabs = {}, all = [];                     // the four tabs that are alive; every screen that is alive
    var stack = [], at = 0, floor = 0;           // the way here: [{url, page, y, tab}]; floor = where this page load began
    var current = null, running = null, loading = null, turn = 0, outdated = false, ring = null;

    function nameOf(path) { return SAME[path] || (SCREENS.indexOf(path) >= 0 ? path : null); }
    function within(page, fn) { var was = running; running = page; try { return fn(); } finally { running = was; } }
    function soon(page, then) {  // when it has painted what this phone knows, but not later than WAIT
        var done = false, go = function () { if (!done) { done = true; then(page); } };
        (function look(n) { Promise.all(page.busy).then(function () { if (page.busy.length > n) look(page.busy.length); else go(); }, go); })(page.busy.length);
        setTimeout(go, WAIT);
    }

    // ---------------------------------------------------------------- one screen
    function make(name, address, root, ahead) {
        var page = { name: name, url: new URL(address, location.href), root: root, ahead: !!ahead, again: [], ends: [], busy: [], asked: Date.now(), seen: KK.offline.turn(), y: 0, next: null, tab: null };
        function listen(target) {
            return function (type, fn, options) {
                if (type === KK.offline.EVENT) { page.again.push(fn); return; }
                var f = function (e) { if (page === current || type === 'kk-cart') within(page, function () { fn(e); }); };
                target.addEventListener(type, f, options);
                page.ends.push(function () { target.removeEventListener(type, f, options); });
            };
        }
        // Only the open screen may lead somewhere else. One that is just being made
        // ready says so first (page.next); one that was left long ago is not asked.
        function lead(to, o) { if (page === current) go(to, o); else page.next = to; }
        page.document = {
            createElement: function (name) { return document.createElement(name); },
            getElementById: function (id) { return root.querySelector('#' + CSS.escape(id)) || (/^kk-/.test(id) ? document.getElementById(id) : null); },
            querySelector: function (q) { return root.querySelector(q); }, querySelectorAll: function (q) { return root.querySelectorAll(q); },
            addEventListener: listen(document), get activeElement() { return document.activeElement || document.body; }
        };
        page.window = {
            addEventListener: listen(window), print: function () { window.print(); }, get KKNative() { return window.KKNative; },
            get KK_SCAN_TARGET() { return window.KK_SCAN_TARGET; }, set KK_SCAN_TARGET(fn) { if (fn || page === current) window.KK_SCAN_TARGET = fn; }
        };
        page.location = {
            get href() { return page.url.href; }, set href(to) { lead(to); }, get search() { return page.url.search; }, get hash() { return page.url.hash; }, get pathname() { return page.url.pathname; },
            replace: function (to) { lead(to, { replace: true }); }, reload: function () { again(page); }
        };
        page.history = { state: null, replaceState: function (s, x, to) {
            page.url = new URL(to, page.url);
            if (page !== current) return;
            stack[at].url = short(page.url); step({ how: 'replaceState', url: stack[at].url, at: at });
        } };
        // KK for this screen: what it asks for is painted into it, also after an await.
        page.KK = Object.create(KK, {
            live: { value: function (url, paint, failed) { return within(page, function () { return KK.live(url, paint, failed); }); } },
            // Something on this phone that has to be read before the screen can show.
            hold: { value: function (work) { page.busy.push(work.catch(function () {})); return work; } },
            notFound: { value: function (a, b, c, d) { within(page, function () { KK.notFound(a, b, c, d); }); } }
        });
        page.focus = function (box) { if (page === current) box.focus(); else page.box = box; };
        // This screen is done with (its bill is saved): the next time it starts anew.
        page.finish = function () { page.over = true; };
        all.push(page);
        return page;
    }
    function short(url) { return url.pathname + url.search + url.hash; }
    function start(page) {
        page.busy.push(KK.me.catch(function () {}));
        try { within(page, function () { codes[page.name](page); }); }
        catch (e) { setTimeout(function () { throw e; }); }  // told to the server by errors.js; the rest of the app goes on
        return page;
    }
    function build(name, address, ahead) {
        var root = document.importNode(parts[name].root, true), page = make(name, address, root, ahead);
        KK.translate(root); KK.watch(root);
        return start(page);
    }
    function drop(page) {
        page.dead = true; page.ends.forEach(function (f) { f(); }); page.ends = []; page.again = [];
        all.splice(all.indexOf(page), 1); if (tabs[page.tab] === page) delete tabs[page.tab];
        stack.forEach(function (x) { if (x && x.page === page) x.page = null; });
    }
    // What the screen does again: first from this phone, then from the server.
    function refresh(page) {
        page.ahead = page.old = false; page.asked = Date.now(); page.seen = KK.offline.turn(); page.busy = [];
        within(page, function () { page.again.forEach(function (fn) { fn(); }); });
        page.busy.push(KK.me.catch(function () {}));
    }

    // Called by the script of every template.
    KK.screen = function (code) {
        if (loading) { codes[loading] = code; return; }
        // The screen the app was opened with: it is on the page already.
        var name = nameOf(location.pathname), root = document.querySelector('.screen');
        codes[name] = code;
        parts[name] = part(document, root.cloneNode(true));
        try { history.scrollRestoration = 'manual'; } catch (e) {}
        var way = history.state && history.state.way;
        if (!way) try {  // a real page load on the way (a new version of the app): Back still knows
            var left = JSON.parse(sessionStorage.getItem('kk_way') || 'null'); if (left && Date.now() - left.at < 15000) way = left.way;
        } catch (e) {}
        try { sessionStorage.removeItem('kk_way'); } catch (e) {}
        stack = (way || []).map(function (u) { return { url: u }; }); at = floor = stack.length;
        current = make(name, location.href, root); KK.watch(root);
        if (TABS.indexOf(location.pathname) >= 0) { current.tab = name; tabs[name] = current; }
        stack[at] = { url: short(current.url), page: current, tab: current.tab };
        history.replaceState(Object.assign({}, history.state, { kk: at, way: way || [] }), '');
        start(current);
        window.addEventListener('popstate', popped);
        document.addEventListener('click', tapped);
        setTimeout(warm, 700);
    };

    // ---------------------------------------------------------------- the empty pages
    function part(doc, root) {
        var on = doc.querySelector('.kk-nav a[aria-current]');
        return { root: root, title: doc.title, dock: doc.body.classList.contains('dock'), nav: on && on.getAttribute('href') };
    }
    var had = navigator.serviceWorker && navigator.serviceWorker.controller;
    if (navigator.serviceWorker) navigator.serviceWorker.addEventListener('controllerchange', function () {
        if (had) outdated = true; had = true;  // a new release is on this phone: the next tap opens it
    });
    // From this phone (sw.js keeps them), else from the server.
    function kept(name) { return window.caches ? caches.match(name).catch(function () {}) : Promise.resolve(); }
    function load(name) {
        return loads[name] = loads[name] || kept(name).then(function (r) {
            if (r) return r;
            return fetch(name, { credentials: 'same-origin' }).then(function (x) { if (!x.ok || x.redirected) throw new Error('screen ' + x.status); return x; });
        }).then(function (r) { return r.text(); }).then(function (text) {
            var version = /KK_V = "(\w+)"/.exec(text), doc = new DOMParser().parseFromString(text, 'text/html'), root = doc.querySelector('.screen');
            if (!root || !version || version[1] !== window.KK_V) { if (root) outdated = true; throw new Error('another version'); }
            return scripts(doc).then(function () {
                if (!codes[name]) {
                    var s = document.createElement('script');
                    s.textContent = [].filter.call(doc.scripts, function (x) { return !x.src && /^\s*KK\.screen\(/.test(x.textContent); })[0].textContent + '\n//# sourceURL=screen' + name;
                    loading = name; document.head.appendChild(s); loading = null; s.remove();
                }
                parts[name] = parts[name] || part(doc, root);
            });
        }).catch(function (e) { delete loads[name]; throw e; });
    }
    // The files a screen needs besides the common ones, in their order.
    var files = {};
    function scripts(doc) {
        return [].reduce.call(doc.querySelectorAll('script[src]'), function (before, x) {
            var src = x.getAttribute('src');
            return before.then(function () {
                if ([].some.call(document.scripts, function (y) { return y.getAttribute('src') === src; }) && !files[src]) return;
                return files[src] = files[src] || new Promise(function (ok, no) {
                    var s = document.createElement('script'); s.src = src; s.async = false; s.onload = ok;
                    s.onerror = function () { s.remove(); delete files[src]; no(new Error('file')); }; document.head.appendChild(s);
                });
            });
        }, Promise.resolve());
    }
    // In quiet moments every screen is read in, and the tabs are made ready behind the open one.
    var warming = false, tries = 0;
    function warm() {
        if (warming || outdated) return; warming = true;
        var todo = TABS.concat(SCREENS.slice(TABS.length)), missing = false;
        function idle(fn) { if (window.requestIdleCallback) requestIdleCallback(fn, { timeout: 1500 }); else setTimeout(fn, 60); }
        (function next() {
            var name = todo.shift();
            if (!name || outdated) { warming = false; if (missing && !outdated && ++tries < 12) setTimeout(warm, 4000); return; }
            (loads[name] || kept(name).then(function (r) { if (!r) throw new Error('later'); return load(name); })).then(function () {
                if (TABS.indexOf(name) >= 0 && !tabs[name] && !(current.over && current.tab === name)) { tabs[name] = build(name, name, true); tabs[name].tab = name; }
            }).catch(function () { missing = true; }).then(function () { idle(next); });
        })();
    }

    // ---------------------------------------------------------------- history of the browser
    // Going back takes a moment, and it must be over before the next address is written.
    var steps = [], walking = null;
    function step(s) { s.way = stack.slice(0, s.at).map(function (x) { return x.url; }); steps.push(s); walk(); }
    function walk() {
        while (!walking && steps.length) {
            var s = steps.shift();
            if (s.go) { walking = setTimeout(walked, 1500); history.go(s.go); } else history[s.how]({ kk: s.at, way: s.way }, '', s.url);
        }
    }
    function walked() { clearTimeout(walking); walking = null; walk(); }
    function backTo(i) { if (i < at) { step({ go: i - at }); at = i; cut(); } }
    function cut() { stack.splice(at + 1).forEach(function (x) { if (x.page && !x.page.tab && x.page !== current) drop(x.page); }); }
    function put(entry) { var was = stack[at]; stack[at] = entry; if (was && was.page && !was.page.tab && was.page !== current && was.page !== entry.page) drop(was.page); step({ how: 'replaceState', url: entry.url, at: at }); }
    function push(entry) {
        cut(); stack[++at] = entry; step({ how: 'pushState', url: entry.url, at: at });
        var old = stack[at - ALIVE]; if (old && old.page && !old.page.tab) { old.y = old.page.y; drop(old.page); }
    }
    function place(entry, replace) {
        if (!entry.tab) return replace ? put(entry) : push(entry);
        var rooted = stack[0] && nameOf(stack[0].url.split(/[?#]/)[0]) === HOME;
        if (!rooted && entry.tab !== HOME && !floor) { backTo(0); put({ url: HOME, tab: HOME, page: tabs[HOME] || null }); push(entry); return; }
        var want = Math.max(entry.tab === HOME ? 0 : 1, floor);
        if (at < want) push(entry); else { backTo(want); put(entry); }
    }

    // ---------------------------------------------------------------- open a screen
    // KK.go('/bills'); { replace: true } = instead of the open one.
    function go(to, o) {
        o = o || {};
        var url = new URL(to, current ? current.url : location.href), name = nameOf(url.pathname), mine = ++turn;
        if (!current || !name || url.origin !== location.origin || outdated) return away(url, o.replace);
        var tab = TABS.indexOf(url.pathname) >= 0 && !url.search ? name : null;
        if (tab && current.tab === tab && !current.over) { closeSheets(); if (window.scrollY) window.scrollTo({ top: 0, behavior: 'smooth' }); return; }
        // Made from the screen just below (Item > Stock came > saved): that one again.
        if (o.replace && !tab && at > floor && stack[at - 1].url === short(url)) { history.back(); return; }
        function ready() {
            if (mine !== turn) return;
            var page = tab && tabs[tab];
            if (page && !page.over) return bring(page, commit);
            if (parts[name] && codes[name]) return made();
            mark(tab); wait(true);
            load(name).then(made, function () { if (mine === turn) away(url, o.replace); });
        }
        function made() {
            if (mine !== turn) return;
            var page = build(name, url.href);
            if (tab) { page.tab = tab; tabs[tab] = page; }
            soon(page, commit);
        }
        function commit(page) {
            if (mine !== turn) { if (!page.tab && page !== current) drop(page); return; }
            if (page.next) { var next = page.next; page.next = null; if (!page.tab) drop(page); go(next, o); return; }
            place({ url: short(page.url), page: page, tab: page.tab }, o.replace);
            show(page, page.tab || o.replace ? '' : 'opens');
        }
        if (OWNER.indexOf(name) < 0) return ready();
        KK.me.then(function (me) { if (!me.staff_mode) return ready(); if (mine === turn) KK.toast('Owner PIN needed for that screen.', 'error'); }, ready);
    }
    // A screen that is alive: at once, unless something was changed since.
    function bring(page, then) {
        var changed = page.old || page.seen !== KK.offline.turn();
        page.next = null;
        if (page.ahead || changed || Date.now() - page.asked > FRESH) { refresh(page); if (changed) return soon(page, then); }
        then(page);
    }
    // A real page load: not one of our screens, or a new release of the app.
    function away(url, replace) {
        if (current && nameOf(url.pathname)) try { sessionStorage.setItem('kk_way', JSON.stringify({ at: Date.now(), way: stack.slice(0, at + (replace ? 0 : 1)).map(function (x) { return x.url; }) })); } catch (e) {}
        if (replace) location.replace(url.href); else location.href = url.href;
    }
    function closeSheets() { document.querySelectorAll('.sheet-wrap').forEach(function (w) { w.drop(); }); KKScan.close(); }
    function mark(tab) {
        if (tab !== null) document.querySelectorAll('.kk-nav a').forEach(function (a) { if (a.getAttribute('href') === tab) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    }
    function wait(on) {  // only when a screen itself has to come from the server
        clearTimeout(ring); var r = document.getElementById('kk-ring'); if (r) r.remove();
        if (on) ring = setTimeout(function () { r = document.createElement('div'); r.id = 'kk-ring'; r.className = 'ring'; document.body.appendChild(r); }, 300);
    }
    function show(page, how) {
        var old = current, p = parts[page.name];
        closeSheets(); wait(false); window.KK_SCAN_TARGET = null;
        // A message goes with its screen, unless it was just said ("Saved.", then the next screen).
        document.querySelectorAll('#kk-toast-host > *').forEach(function (x) { if (Date.now() - x.kkAt > 900) x.remove(); });
        if (old !== page) old.y = window.scrollY;
        current = page;
        page.root.classList.remove('opens', 'returns'); if (how) page.root.classList.add(how);
        if (old !== page) old.root.replaceWith(page.root);
        document.title = p.title; document.body.classList.toggle('dock', p.dock); mark(p.nav || '');
        if (old !== page && (old.over || !stack.some(function (x) { return x && x.page === old; }) && !old.tab)) drop(old);
        var spot = page.url.hash.length > 1 && page.root.querySelector('#' + CSS.escape(page.url.hash.slice(1)));
        if (spot) spot.scrollIntoView({ block: 'center' }); else window.scrollTo(0, page.y);
        if (page.box) { page.box.focus({ preventScroll: true }); page.box = null; }
        KK.offline.moved(); KKCart.badge();
        if (!tabs['/cart'] || !tabs[HOME]) setTimeout(warm, 400);
    }
    // The open screen from the beginning.
    function again(page) {
        page = page || current;
        if (page !== current) { drop(page); return; }
        var mine = ++turn, tab = page.tab, fresh = build(page.name, page.url.href), y = window.scrollY;
        soon(fresh, function () {
            if (mine !== turn) { drop(fresh); return; }
            if (fresh.next) { go(fresh.next, { replace: true }); drop(fresh); return; }
            fresh.tab = tab; page.tab = null; if (tab) tabs[tab] = fresh;
            stack[at] = { url: short(fresh.url), page: fresh, tab: tab }; fresh.y = y; show(fresh, '');
        });
    }

    // ---------------------------------------------------------------- Back
    // The arrow on top: the screen before; opened alone (a link): the one it belongs to.
    function back(to) { if (at > 0) history.back(); else go(to || HOME, { replace: true }); }
    function popped(e) {
        if (walking) { walked(); return; }
        var i = e.state && typeof e.state.kk === 'number' ? e.state.kk : -1;
        if (i < 0) { if (short(new URL(location.href)) !== short(current.url)) location.reload(); return; }
        // An open window (or the camera) closes first; the screen stays.
        var sheets = document.querySelectorAll('.sheet-wrap'), scan = document.getElementById('kk-scan');
        if (i < at && (scan || sheets.length)) { if (scan) KKScan.close(); else sheets[sheets.length - 1].close(); step({ go: at - i }); return; }
        var mine = ++turn, how = i < at ? 'returns' : 'opens', x = stack[i] = stack[i] || { url: short(new URL(location.href)) }, name = nameOf(location.pathname), page = x.page || tabs[x.tab];
        at = i;
        function open(p) {
            if (mine !== turn) return;
            if (p.next) { var next = p.next; p.next = null; go(next, { replace: true }); return; }
            x.page = p; show(p, p.tab ? '' : how); cut();
        }
        if (page && !page.dead) return bring(page, open);
        load(name).then(function () {
            if (mine !== turn) return;
            var p = build(name, x.url); p.y = x.y || 0; if (x.tab) { p.tab = x.tab; tabs[x.tab] = p; }
            soon(p, function () { open(p); if (p === current && p.y) KK.settle(null, p.y); });
        }, function () { location.reload(); });
    }
    function tapped(e) {
        if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        var a = e.target.closest && e.target.closest('a[href]');
        if (!a || a.target || a.hasAttribute('download') || a.origin !== location.origin || !nameOf(a.pathname) || a.getAttribute('href').charAt(0) === '#') return;
        e.preventDefault();
        if (a.hasAttribute('data-back')) back(a.href); else go(a.href);
    }

    // What waited on this phone was sent, or the server is back: the open screen
    // shows it now, the others when they are opened.
    window.addEventListener(KK.offline.EVENT, function () { all.slice().forEach(function (p) { if (p === current) refresh(p); else p.old = true; }); });

    KK.go = go; KK.back = back; KK.again = function () { again(); }; KK.within = within;
    KK.page = function () { return running || current; };
    KK.path = function (whole) { var u = current ? current.url : location; return u.pathname + (whole ? u.search : ''); };
    KK.isOpen = function (page) { return !page || page === current; };
    // The shop itself changed (its name, UPI, GST...): screens that know the old one start anew.
    KK.reset = function () { all.slice().forEach(function (p) { if (p !== current) drop(p); }); if (current) setTimeout(warm, 1500); };
})();
