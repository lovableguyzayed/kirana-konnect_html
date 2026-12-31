/*
 * Kirana Konnect - shared helpers loaded on every screen (after lang.js).
 *
 *  - Language: screens are written in simple English; every text is shown in
 *    Hinglish (default), Hindi or English while the page is still loading, so
 *    nothing flashes. Names typed by the shopkeeper are never changed: put
 *    them inside an element with the attribute data-raw.
 *  - KK.api      server call that explains itself when something goes wrong
 *  - KK.me       who is signed in, KK.offline = working without internet (offline.js)
 *  - KK.sheet    window that slides up from the bottom; KK.ask = yes / no
 *  - KK.toast    short message at the top (window.alert shows the same)
 *  - Phone copy: one backup a day is kept on this phone (last 3 days)
 */
(function () {
    'use strict';

    // ---------------------------------------------------------------- language
    var LANGS = { hinglish: 0, hi: 1 }, WORDS = window.KK_WORDS || {};
    function getLang() {
        var v = null;
        try { v = localStorage.getItem('kk_lang'); } catch (e) {}
        return v === 'hi' || v === 'en' ? v : 'hinglish';
    }
    var lang = getLang();
    function t(text, values) {
        var row = WORDS[text], out = lang !== 'en' && row ? row[LANGS[lang]] || text : text;
        return values ? out.replace(/\{(\w+)\}/g, function (m, k) { return values[k] == null ? '' : values[k]; }) : out;
    }
    var ATTRS = ['placeholder', 'aria-label', 'title'];
    function translateText(node) {
        var p = node.parentNode;
        if (!p || /^(SCRIPT|STYLE|TEXTAREA)$/.test(p.nodeName) || (p.closest && p.closest('[data-raw]'))) return;
        var raw = node.nodeValue, key = raw.replace(/\s+/g, ' ').trim();
        if (key && Object.prototype.hasOwnProperty.call(WORDS, key)) {
            var out = t(key);
            if (out !== key) node.nodeValue = (/^\s/.test(raw) ? ' ' : '') + out + (/\s$/.test(raw) ? ' ' : '');
        }
    }
    function translate(root) {
        if (lang === 'en' || !root) return;
        if (root.nodeType === 3) { translateText(root); return; }
        if (root.nodeType !== 1) return;
        var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null), node;
        while ((node = walker.nextNode())) translateText(node);
        var els = [root].concat([].slice.call(root.querySelectorAll('[placeholder],[aria-label],[title]')));
        els.forEach(function (el) {
            ATTRS.forEach(function (a) { var v = el.getAttribute && el.getAttribute(a); if (v && WORDS[v]) el.setAttribute(a, t(v)); });
        });
    }
    document.documentElement.lang = lang === 'hi' ? 'hi' : lang === 'en' ? 'en' : 'hi-Latn';
    var watcher = lang !== 'en' && new MutationObserver(function (list) {
        list.forEach(function (m) { m.addedNodes.forEach(function (n) { if (!n.kkWatched) translate(n); }); });
    });
    // A screen that is not open at the moment is translated too (screens.js).
    function watch(root) { root.kkWatched = true; if (watcher) watcher.observe(root, { childList: true, subtree: true }); }
    if (watcher) watcher.observe(document.documentElement, { childList: true, subtree: true });
    function setLang(v) {
        try { localStorage.setItem('kk_lang', v); } catch (e) {}
        location.reload();
    }

    // ---------------------------------------------------------------- native feel
    // Injected as early as possible (this script is in <head>).
    (function nativeFeel() {
        var css = [
            'html { -webkit-tap-highlight-color: transparent; -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }',
            'body { overscroll-behavior-y: contain; }',
            // No double-tap zoom delay; UI labels are not text-selectable (inputs still are).
            'a, button, [onclick], label, nav, .kk-nav { touch-action: manipulation; -webkit-user-select: none; user-select: none; }',
            'a:active, button:active, [onclick]:active { opacity: .72; transition: opacity 0s; }',
            'button, [onclick] { transition: opacity .12s; cursor: pointer; }',
            // Room for the shared bottom bar on every screen that has it.
            'body:has(.kk-nav) { padding-bottom: calc(80px + var(--safe-bottom, 0px)); }'
        ].join('\n');
        var st = document.createElement('style'); st.id = 'kk-native'; st.textContent = css;
        (document.head || document.documentElement).appendChild(st);
    })();

    // Cache CSS/fonts/scripts on the phone and show a friendly page when offline.
    // The app stays open for days: a new release is looked for when it comes to the front again.
    if ('serviceWorker' in navigator && location.protocol !== 'file:') {
        window.addEventListener('load', function () {
            navigator.serviceWorker.register('/sw.js').then(function (reg) {
                var at = Date.now();
                document.addEventListener('visibilitychange', function () { if (!document.hidden && Date.now() - at > 18e5) { at = Date.now(); reg.update().catch(function () {}); } });
            }).catch(function () {});
        });
    }

    // Back/Forward restored a screen from memory: make sure the user is still
    // signed in (after Logout, Back must not show private data) and refresh
    // stale data if the screen was away for over a minute.
    var hiddenAt = Date.now();
    window.addEventListener('pagehide', function () { hiddenAt = Date.now(); });
    window.addEventListener('pageshow', function (e) {
        if (!e.persisted) return;
        if (/^\/(signin|signup|login|privacy|terms|contact|account-deletion|splash)?$/.test(location.pathname)) return;
        fetch('/api/auth/status', { cache: 'no-store', credentials: 'same-origin' })
            .then(function (r) { return r.json(); })
            .then(function (st) {
                if (st.authenticated === false) location.replace('/signin');
                else if (Date.now() - hiddenAt > 60000) location.reload();
            }).catch(function () {});
    });

    // A screen that had to be made again opens where it was left: once there is something
    // to scroll (KK.live calls settle() after every paint). After a page load the place is in history.state.
    var goal = null;
    try {
        var how = performance.getEntriesByType('navigation')[0];
        if (how && /^(back_forward|reload)$/.test(how.type) && history.state && history.state.kkY > 0) goal = history.state.kkY;
    } catch (e) {}
    window.addEventListener('pagehide', function () { try { history.replaceState(Object.assign({}, history.state, { kkY: Math.round(window.scrollY) }), ''); } catch (e) {} });
    ['touchstart', 'wheel', 'keydown'].forEach(function (x) { window.addEventListener(x, function () { goal = null; }, { passive: true }); });
    // more() draws further rows of a long list; false when there are none left. y = a new place to go to.
    function settle(more, y) {
        if (y) goal = y;
        if (goal === null) return;
        var root = document.documentElement;
        while (more && root.scrollHeight < goal + window.innerHeight && more() !== false);
        if (root.scrollHeight >= goal + window.innerHeight - 4) { window.scrollTo(0, goal); goal = null; }
    }

    // ---------------------------------------------------------------- small tools
    // Sets the inside of an element only when it is different: no flicker when the
    // server says the same as this phone. True when something changed.
    function put(el, html) { if (el.kkHtml === html) return false; el.kkHtml = html; el.innerHTML = html; return true; }
    function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
    function icon(name, extra) { return '<svg class="i" aria-hidden="true"' + (extra || '') + '><use href="' + (window.KK_ICONS || '/static/img/icons.svg') + '#' + name + '"/></svg>'; }
    // A typed number: accepts "1,200", "₹50" and Hindi digits. NaN when empty.
    function num(v) {
        var s = String(v == null ? '' : v).replace(/[०-९]/g, function (d) { return '०१२३४५६७८९'.indexOf(d); }).replace(/[₹,\s]/g, '');
        return s === '' || !/^\d*\.?\d*$/.test(s) ? NaN : parseFloat(s);
    }
    function round(v, d) { var f = Math.pow(10, d == null ? 2 : d); return Math.round((Number(v) || 0) * f + 1e-7) / f; }
    // 0.25 kg -> 250 g, 1.5 Ltr -> 1.5 L, 3 Piece -> 3
    function qty(n, unit) {
        n = round(n, 3); var u = String(unit || '').toLowerCase();
        if (u === 'kg') return n && Math.abs(n) < 1 ? round(n * 1000, 0) + ' g' : n + ' kg';
        if (u === 'ltr' || u === 'l') return n && Math.abs(n) < 1 ? round(n * 1000, 0) + ' ml' : n + ' L';
        if (u === 'gm' || u === 'g') return n + ' g';
        if (u === 'ml') return n + ' ml';
        return String(n);
    }
    function when(iso, dateOnly) {
        if (!iso) return '';
        var o = { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short' }, d = new Date(iso);
        if (d.getFullYear() !== new Date().getFullYear()) o.year = 'numeric';
        if (!dateOnly) { o.hour = 'numeric'; o.minute = '2-digit'; }
        return d.toLocaleString(lang === 'hi' ? 'hi-IN' : 'en-IN', o);
    }
    function ago(iso) {
        var n = Math.floor((Date.now() + 198e5) / 864e5) - Math.floor((new Date(iso).getTime() + 198e5) / 864e5);
        return n <= 0 ? t('today') : n === 1 ? t('yesterday') : t('{n} days ago', { n: n });
    }
    // One key per tap: if the reply gets lost and the shopkeeper taps again,
    // the server sees the same key and does not save a second time.
    function key() { return window.crypto && crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2, 12); }

    // Server call. Resolves with the JSON; rejects with an Error whose message
    // can be shown as it is (err.data = the server's answer, err.offline).
    // Without internet, lists come from the copy on this phone (offline.js).
    // What ADDS something carries a key. When the answer gets lost on a bad internet, the same entry
    // is sent again with the same key and the server does not add it twice (once() in app.py).
    // Bills, udhar, payments and customers have their own client_key.
    var ADDS = /^\/api\/(expenses|suppliers(\/\d+\/entries)?|products(\/bulk|\/\d+\/refill)?|bills\/[^\/]+\/return|staff|offer-codes)$/, open = null;
    function onceKey(url, body) {
        if (body && body.client_key) return { key: body.client_key, away: function () {}, answered: function () {} };  // offline.js looks after it
        // Refill: the other boxes are left out when they equal the item, which may be fresh by now.
        var s = url + JSON.stringify(body, /\/refill$/.test(url) ? ['quantity', 'total_cost', 'cost_price', 'expiry_date'] : null), a = 5381, b = 52711, now = Date.now();
        for (var i = 0; i < s.length; i++) { a = (a * 33) ^ s.charCodeAt(i); b = (b * 31) ^ s.charCodeAt(i); }
        s = (a >>> 0).toString(36) + (b >>> 0).toString(36) + s.length;  // only a mark of the entry stays on the phone, not the entry
        if (!open) try { open = JSON.parse(localStorage.getItem('kk_once')); } catch (e) {}
        open = open || {};
        Object.keys(open).forEach(function (k) { if (now - open[k].at > 12 * 36e5) delete open[k]; });
        open[s] = open[s] || { key: key(), at: now };
        function keep() { try { localStorage.setItem('kk_once', JSON.stringify(open)); } catch (e) {} }
        keep();
        return { key: open[s].key, sent: open[s].sent, away: function () { if (open[s]) open[s].sent = true; keep(); }, answered: function () { delete open[s]; keep(); } };
    }
    function api(url, method, body, ms) {
        var get = !method || method === 'GET', off = window.KK.offline, asked = Date.now(), o = { method: method || 'GET', headers: {} };
        var one = method === 'POST' && ADDS.test(url) ? onceKey(url, body) : null, went = navigator.onLine !== false || !!(one && one.sent);
        if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
        if (one) { o.headers['X-Once'] = one.key; if (went) one.away(); }
        // Never "NOT saved" when it did leave this phone: it may be saved, only the answer is missing.
        function lost() { var e = new Error(t(get ? 'No internet. Please try again.' : went ? 'The internet stopped. We do not know if it was saved. Press again: it is never added twice.' : 'No internet. NOT saved - please try again.')); e.offline = true; return e; }
        if (get && /\/new-/.test(url)) return off.get(url, true).then(function (d) { if (d) return d; var e = new Error(t('Customer not found')); e.status = 404; throw e; });
        return off.timed(url, o, ms || (get && off.kept(url) ? 8000 : 120000)).then(function (r) {
            var d; try { d = JSON.parse(r.text); } catch (e) { if (r.ok) throw e; d = {}; }  // a Wi-Fi login page is not our server
            return { status: r.status, ok: r.ok, d: d };
        }).catch(function () {
            return get && off.kept(url) ? off.get(url).then(function (d) { if (d) return { ok: true, d: d, kept: true }; throw lost(); }) : Promise.reject(lost());
        }).then(function (r) {
            if (r.kept) return r.d;
            if (r.status === 401) { location.href = '/logout?again=1';  // also clears the screens kept on this phone
                return new Promise(function () {}); }
            off.online();
            if (one && r.status < 500) one.answered();
            if (r.ok && r.d.success !== false) {
                if (get) { off.keep(url, r.d, asked); return r.d; }
                // Saved by an earlier try: told together with the screen's own message ("Give back ₹250 cash"),
                // or alone when the screen says nothing. The lists are asked again.
                if (r.d.already && body.age_seconds === undefined) { besides = t('This was already saved ({time}). Not added twice.', { time: when(r.d.already) }); setTimeout(function () { var m = besides; besides = ''; if (m) toast(m, 'ok'); }, 600); }
                return off.changed(url, o.method, r.d.already ? {} : r.d).then(function () { return r.d; });
            }
            var e = new Error(serverText(r.d.error || 'Something went wrong. Please try again.')); e.data = r.d; e.status = r.status; throw e;
        });
    }
    // Server messages can start with a name ("Ramu is already in your list").
    var NAMED = [' is already in your stock', ' already has this barcode', ' already uses this number', ' is already in your list'];
    function serverText(m) {
        for (var i = 0; i < NAMED.length; i++) {
            var at = m.lastIndexOf(NAMED[i]);
            if (at > 0 && at + NAMED[i].length === m.length) return t('{name}' + NAMED[i], { name: m.slice(0, at) });
        }
        var staff = /^Staff can give at most ([\d.]+)% off\./.exec(m);
        if (staff) return t('Staff can give at most {n}% off. Ask the owner to unlock.', { n: staff[1] });
        return t(m);
    }

    // ---------------------------------------------------------------- sheets
    // Closes with the X, a tap outside, Esc and (new phones) the Back button.
    function sheet(html, options) {
        var w = document.createElement('div'), o = options || {};
        w.className = 'sheet-wrap';
        w.innerHTML = '<div class="sheet" role="dialog" aria-modal="true">' + (o.noX ? '' : '<button type="button" class="ib x" data-close aria-label="' + esc(t('Close')) + '">' + icon('close') + '</button>') + html + '</div>';
        var from = document.activeElement, watcher = null, done = false;
        // Gone together with its screen: nobody has answered anything.
        w.drop = function () {
            if (done) return; done = true;
            w.remove(); document.removeEventListener('keydown', onKey);
            if (watcher) try { watcher.destroy(); } catch (e) {}
        };
        w.close = function (value) {
            if (done) return; w.drop();
            if (from && from.focus && document.contains(from)) try { from.focus({ preventScroll: true }); } catch (e) {}
            if (o.onClose) o.onClose(value);
        };
        function onKey(e) { if (e.key === 'Escape' && w === document.querySelector('.sheet-wrap:last-of-type')) w.close(); }
        w.addEventListener('click', function (e) { if (e.target === w || e.target.closest('[data-close]')) w.close(); });
        document.addEventListener('keydown', onKey);
        if ('CloseWatcher' in window) try { watcher = new window.CloseWatcher(); watcher.onclose = function () { w.close(); }; } catch (e) {}
        document.body.appendChild(w);
        w.q = function (sel) { return w.querySelector(sel); };
        var f = w.q('[data-focus]'); if (f) setTimeout(function () { f.focus(); if (f.select) f.select(); }, 60);
        return w;
    }
    // Yes / no question. Resolves true or false.
    function ask(title, text, yes, danger) {
        return new Promise(function (resolve) {
            var w = sheet('<h3>' + esc(t(title)) + '</h3><p style="margin-top:6px;white-space:pre-line">' + esc(t(text || '')) + '</p>' +
                '<div class="two" style="margin-top:8px"><button type="button" class="btn sec" data-close>' + esc(t('No')) + '</button>' +
                '<button type="button" class="btn' + (danger ? ' red' : '') + '" data-yes>' + esc(t(yes || 'Yes')) + '</button></div>',
                { noX: true, onClose: function (v) { resolve(v === true); } });
            w.q('[data-yes]').onclick = function () { w.close(true); };
        });
    }
    // Group of buttons of which one is pressed: segment(el, 'mode', fn) reads data-mode.
    function segment(box, name, onChange) {
        function current() { var b = box.querySelector('[aria-pressed=true]'); return b ? b.dataset[name] : null; }
        current.set = function (v) { box.querySelectorAll('button[data-' + name + ']').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset[name] === String(v))); }); };
        box.addEventListener('click', function (e) {
            var b = e.target.closest('button[data-' + name + ']'); if (!b) return;
            current.set(b.dataset[name]); if (onChange) onChange(b.dataset[name]);
        });
        return current;
    }
    // Saves a form once: button off while waiting, error text in .err.
    function submit(form, work) {
        var busy = false;
        form.setAttribute('novalidate', '');
        form.addEventListener('submit', function (e) {
            e.preventDefault(); if (busy) return;
            var err = form.querySelector('.err'), btn = form.querySelector('[type=submit]');
            function fail(x) { if (err) { err.textContent = x.message; err.scrollIntoView({ block: 'nearest' }); } else toast(x.message, 'error'); }
            if (err) err.textContent = '';
            var p; try { p = work(); } catch (x) { fail(x); return; }
            if (!p || !p.then) return;
            busy = true; if (btn) btn.disabled = true;
            p.catch(fail).then(function () { busy = false; if (btn) btn.disabled = false; });
        });
    }
    function need(ok, message) { if (!ok) throw new Error(t(message)); }

    // ---------------------------------------------------------------- toasts
    function ensureToastHost() {
        var host = document.getElementById('kk-toast-host');
        if (!host) {
            host = document.createElement('div');
            host.id = 'kk-toast-host'; host.setAttribute('role', 'status'); host.setAttribute('aria-live', 'polite');
            // At the top: at the bottom it covered the "Make bill" button.
            host.style.cssText = 'position:fixed;left:12px;right:12px;top:calc(64px + var(--safe-top, 0px));' +
                'z-index:2147483000;display:flex;flex-direction:column;align-items:center;gap:8px;pointer-events:none';
            (document.body || document.documentElement).appendChild(host);
        }
        return host;
    }
    var ERROR_WORDS = /(error|could not|couldn't|not |wrong|failed|invalid|please|no internet|too many|required|must)/i;
    var besides = '';  // one more line for the next message
    function toast(message, kind, restored) {
        var source = String(message == null ? '' : message);
        message = t(source);
        if (besides && kind === 'ok') { message += '\n' + besides; besides = ''; }
        if (!document.body) { document.addEventListener('DOMContentLoaded', function () { toast(source, kind); }); return; }
        var isError = kind ? kind === 'error' : ERROR_WORDS.test(source), el = document.createElement('div');
        el.style.cssText = 'max-width:520px;width:100%;box-sizing:border-box;padding:14px 16px;border-radius:12px;font-weight:600;font-size:16px;line-height:1.4;color:#fff;' +
            'box-shadow:0 6px 20px rgba(0,0,0,.25);pointer-events:auto;white-space:pre-line;overflow-wrap:anywhere;background:' + (isError ? '#B71C1C' : '#1B5E20');
        el.setAttribute('data-raw', '');
        el.textContent = message;
        el.addEventListener('click', function () { el.remove(); });
        var host = ensureToastHost();
        [].forEach.call(host.children, function (x) { if (x.dataset.ok) x.remove(); });  // never a pile of messages
        if (!isError) el.dataset.ok = '1'; el.kkAt = Date.now();
        host.appendChild(el);
        setTimeout(function () { el.remove(); }, Math.min(7000, 2500 + message.length * 40));
        if (!restored) try {  // survive an immediate page change (once)
            sessionStorage.setItem('kk_toast', JSON.stringify({ m: message, e: isError, at: Date.now() }));
            setTimeout(function () { sessionStorage.removeItem('kk_toast'); }, 1500);
        } catch (e) {}
    }
    window.alert = function (message) { toast(message); };

    // ---------------------------------------------------------------- WhatsApp & UPI
    // WhatsApp: opens the customer's chat with the message typed in (no API,
    // no cost). Without a number, WhatsApp asks whom to send it to.
    function whatsapp(phone, text) {
        var d = String(phone || '').replace(/\D/g, '');
        if (d.length === 12 && d.indexOf('91') === 0) d = d.slice(2);
        var to = /^[6-9]\d{9}$/.test(d) ? '91' + d : '';
        var url = 'https://wa.me/' + to + '?text=' + encodeURIComponent(text);
        // On a phone the link opens the WhatsApp app and this screen stays; a
        // computer would leave the shop, so it gets its own tab there.
        if (/Android|iPhone|iPad/i.test(navigator.userAgent) || !window.open(url, '_blank')) location.href = url;
    }
    // UPI deep link understood by GPay, PhonePe, Paytm, BHIM and bank apps.
    function upiLink(upiId, payeeName, amount, note) {
        var p = ['pa=' + encodeURIComponent(upiId), 'pn=' + encodeURIComponent(payeeName || 'Shop'), 'cu=INR'];
        if (amount > 0) p.push('am=' + Number(amount).toFixed(2));
        if (note) p.push('tn=' + encodeURIComponent(String(note).slice(0, 50)));
        return 'upi://pay?' + p.join('&');
    }
    // Draws a QR code (lazy-loads the small qrcode.js library).
    function qr(target, text, size, label) {
        function draw() {
            var q = window.qrcode(0, 'M'); q.addData(text); q.make();
            target.innerHTML = q.createSvgTag({ cellSize: Math.max(3, Math.floor((size || 200) / (q.getModuleCount() + 8))), margin: 4, scalable: true });
            var svg = target.querySelector('svg'); if (svg) { svg.style.width = (size || 200) + 'px'; svg.style.height = (size || 200) + 'px'; svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', label || 'UPI QR code'); }
        }
        if (window.qrcode) return draw();
        var sc = document.createElement('script'); sc.src = '/static/vendor/js/qrcode.js'; sc.onload = draw;
        document.head.appendChild(sc);
    }
    function inrText(n) { var v = Math.round(Number(n || 0) * 100) / 100; return (v < 0 ? '− ' : '') + '₹' + Math.abs(v).toLocaleString('en-IN', { minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 }); }
    // Price of an item for the screen; with an offer the old one is crossed out.
    function price(p) {
        var u = p.is_weight_based ? (p.measure === 'ltr' ? '/L' : '/kg') : '';
        return p.offer_percent ? '<s class="was">' + inrText(p.sell_price) + '</s> <b class="in">' + inrText(round(p.sell_price * (100 - p.offer_percent) / 100)) + '</b>' + u : inrText(p.sell_price) + u;
    }
    function udharReminder(shop, name, amount, upiId) {
        return 'Namaste ' + name + ' ji 🙏\n' + (shop || 'Hamari dukaan') + ' par aapka ' + inrText(amount) + ' baaki hai.\n' +
               'Kripya jaldi bhugtan karein.' + (upiId ? '\nUPI: ' + upiId : '') + '\nDhanyavaad!';
    }
    // Friendly full-screen message when the thing a screen is about no longer
    // exists (deleted product, old link) instead of a broken page.
    function notFound(title, text, href, label) {
        var w = document.createElement('div');
        w.id = 'kk-notfound';
        w.setAttribute('role', 'alert');
        w.style.cssText = 'position:fixed;inset:0;z-index:2147482990;background:#F5F7F5;display:flex;align-items:center;justify-content:center;padding:24px;text-align:center;font-size:16px;line-height:1.5;color:#1F2933';
        w.innerHTML = '<div style="max-width:340px"><div style="font-size:44px">' + icon('box') + '</div><h2 style="font-size:20px;margin:8px 0 4px"></h2><p style="color:#52606D;margin:0 0 18px"></p>' +
            '<a style="display:block;min-height:52px;line-height:52px;border-radius:12px;background:#2E7D32;color:#fff;font-weight:700;text-decoration:none"></a></div>';
        w.querySelector('h2').textContent = t(title);
        w.querySelector('p').textContent = t(text);
        var a = w.querySelector('a'); a.href = href || '/dashboard'; a.textContent = t(label || 'Go to Home');
        var page = window.KK.page && window.KK.page();
        (page ? page.root : document.body || document.documentElement).appendChild(w);
    }
    // ---------------------------------------------------------------- send a file (WhatsApp, Drive...)
    // true = the phone's own "share" was opened (or closed again by the person),
    // false = this phone cannot share such a file.
    function sendFile(blob, name, text) {
        if (window.KKNative && KKNative.share) {  // our Android app (mobile/kk-native)
            return new Promise(function (ok, no) { var x = new FileReader(); x.onload = function () { ok(x.result.split(',')[1]); }; x.onerror = no; x.readAsDataURL(blob); })
                .then(function (data) { return !!KKNative.share(data, name, blob.type, text || ''); }).catch(function () { return false; });
        }
        try {
            var file = new File([blob], name, { type: blob.type });
            if (!navigator.canShare || !navigator.canShare({ files: [file] })) return Promise.resolve(false);
            return navigator.share({ files: [file], text: text || '' }).then(function () { return true; }, function (e) { return e && e.name === 'AbortError'; });
        } catch (e) { return Promise.resolve(false); }
    }
    // ---------------------------------------------------------------- a newer Android app
    // Screens are always new: the app opens the live site. Only the app around them
    // (camera, printer, icon) is a file on the phone, and nobody updates that by
    // itself. Asks once a day whether GitHub has a newer one (mobile/MOBILE.md, 4).
    var APPS = 'lovableguyzayed/kirana-konnect_html/releases/latest';
    function newApp() {  // -> address of the newer app, or ''
        try {
            var have = window.KKNative && KKNative.version ? KKNative.version() : 0; if (!have) return Promise.resolve('');
            var link = function (newest) { return newest > have ? 'https://github.com/' + APPS + '/download/kirana-konnect.apk' : ''; };
            var kept = JSON.parse(localStorage.getItem('kk_app') || '{}'); if (Date.now() - kept.at < 864e5) return Promise.resolve(link(kept.newest));
            return fetch('https://api.github.com/repos/' + APPS).then(function (r) { return r.json(); }).then(function (d) {
                var newest = +String(d.tag_name).replace('app-', '') || 0;
                localStorage.setItem('kk_app', JSON.stringify({ at: Date.now(), newest: newest })); return link(newest);
            }).catch(function () { return ''; });
        } catch (e) { return Promise.resolve(''); }
    }
    // ---------------------------------------------------------------- phone copy
    // The server can fail or be deleted; this phone then still has the books.
    // Copies stay after sign-out (that is when they are needed) but are only
    // offered to a shop with the same mobile number.
    var copies = {
        db: function () {
            return new Promise(function (ok, no) {
                if (!window.indexedDB) return no(new Error('no storage'));
                var r = indexedDB.open('kk-copies', 1);
                r.onupgradeneeded = function () { r.result.createObjectStore('copies', { keyPath: 'id' }); };
                r.onsuccess = function () { ok(r.result); }; r.onerror = function () { no(r.error); };
            });
        },
        run: function (mode, fn) {
            return copies.db().then(function (db) {
                return new Promise(function (ok, no) {
                    var tx = db.transaction('copies', mode), req = fn(tx.objectStore('copies'));
                    tx.oncomplete = function () { db.close(); ok(req && req.result); }; tx.onerror = tx.onabort = function () { db.close(); no(tx.error); };
                });
            });
        },
        // Send today's copy away from this phone. Resolves true when it left (or was downloaded).
        send: function (me) {
            return copies.list(me.phone).then(function (have) { return have[0] && Date.now() - have[0].at < 864e5 ? have[0] : copies.save(me).catch(function () { return copies.older(have); }); }).then(function (c) {
                var name = 'KiranaKonnect_Backup_' + new Date(c.at + 198e5).toISOString().slice(0, 10) + '.json';
                return sendFile(new Blob([c.text], { type: 'application/json' }), name, 'Kirana Konnect backup').then(function (sent) {
                    if (!sent) { location.href = '/export/backup.json'; toast('Backup file is downloading. Keep it in Google Drive or send it to yourself on WhatsApp.', 'ok'); }
                    copies.sentAt(me, Date.now()); return true;
                });
            });
        },
        // The server cannot be reached: the last copy of this phone, and say from when it is.
        older: function (have) {
            if (!have[0]) throw new Error(t('No internet, and no copy on this phone yet.'));
            toast(t('No internet. This is the copy from {date}.', { date: when(have[0].at) }), 'ok'); return have[0];
        },
        // Without internet the "Download" link cannot work: the copy of this phone goes to Downloads.
        download: function (me) {
            return copies.list(me.phone).then(copies.older).then(function (c) {
                var name = 'KiranaKonnect_Backup_' + new Date(c.at + 198e5).toISOString().slice(0, 10) + '.json', blob = new Blob([c.text], { type: 'application/json' });
                if (!window.KKNative) { var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 60000); return true; }
                return new Promise(function (ok, no) { var x = new FileReader(); x.onload = function () { ok(x.result.split(',')[1]); }; x.onerror = no; x.readAsDataURL(blob); })
                    .then(function (data) { return KKNative.saveFile && KKNative.saveFile(data, name, blob.type) ? true : sendFile(blob, name, 'Kirana Konnect backup'); });
            }).then(function (ok) { if (ok) copies.sentAt(me, Date.now()); return ok; });
        },
        // When a copy last left this phone (the first look starts the clock).
        sentAt: function (me, at) {
            var k = 'kk_backup_sent_' + me.shop_id;
            try { if (at || !localStorage.getItem(k)) localStorage.setItem(k, at || Date.now()); return Number(localStorage.getItem(k)); } catch (e) { return Date.now(); }
        },
        list: function (phone) {
            return copies.run('readonly', function (st) { return st.getAll(); }).then(function (all) {
                return (all || []).filter(function (c) { return !phone || c.phone === phone; }).sort(function (a, b) { return b.at - a.at; });
            }).catch(function () { return []; });
        },
        remove: function (phone) {
            return copies.list(phone).then(function (all) { return copies.run('readwrite', function (st) { all.forEach(function (c) { st.delete(c.id); }); }); });
        },
        // Called by the screens a shopkeeper stays on (Home, a new bill, Udhar):
        // at most every 6 hours, one copy per day, the last 3 days are kept.
        auto: function () {
            setTimeout(function () {
                window.KK.me.then(function (me) { if (!me.staff_mode && !me.demo) return copies.save(me); }).catch(function () {});
            }, 800);
        },
        save: function (shop, always) {
            return copies.list(shop.phone).then(function (have) {
                if (!always && have[0] && Date.now() - have[0].at < 6 * 36e5) return have[0];
                // The daily copy goes without photos (mobile data); the one made just before a restore has all.
                return fetch('/export/backup.json' + (always ? '' : '?photos=0'), { credentials: 'same-origin', cache: 'no-store' }).then(function (r) {
                    if (!r.ok) throw new Error('backup ' + r.status);
                    return r.text();
                }).then(function (text) {
                    JSON.parse(text);  // never replace a good copy by half a file
                    var c = { id: shop.phone + '-' + new Date(Date.now() + 198e5).toISOString().slice(0, always ? 19 : 10), phone: shop.phone, shop: shop.shop_name, at: Date.now(), text: text };
                    return copies.run('readwrite', function (st) { st.put(c); have.filter(function (x) { return x.id !== c.id; }).slice(2).forEach(function (x) { st.delete(x.id); }); }).then(function () { return c; });
                });
            });
        }
    };

    // ---------------------------------------------------------------- picture of an item
    // Its own photo, else a picture for its type. The type picture lies under the
    // photo, so it also shows while the photo loads and without internet.
    var TYPES = { grains: '🌾', rice: '🍚', pulses: '🍲', oils: '🍯', spices: '🌶️', snacks: '🍪', beverages: '☕', dairy: '🥛', household: '🏠', personal: '🛁', medical: '💊' };
    function emoji(category) { return TYPES[category] || '📦'; }
    function pic(item, size) {
        return '<span class="ph ' + (size || '') + '" data-raw aria-hidden="true">' + emoji(item && item.category) + (item && item.photo ? '<img src="' + esc(item.photo) + '" alt="" loading="lazy" decoding="async">' : '') + '</span>';
    }
    document.addEventListener('error', function (e) { var x = e.target; if (x && x.parentNode && x.tagName === 'IMG' && /^ph( |$)/.test(x.parentNode.className)) x.remove(); }, true);

    // A bill in a list: the customer and what was sold; without a customer, what was sold is its name.
    function billName(b) {
        var goods = (b.goods || []).map(function (x) { return x === 'Saaman' ? t('Goods') : x; }).join(', ') + (b.item_count > 2 ? ' +' + (b.item_count - 2) : '');
        var who = b.customer_id ? b.customer_name : b.customer_name === 'Walk-in Customer' && goods ? '' : t(b.customer_name);
        return '<span class="t">' + esc(who || goods) + '</span>' + (who && goods ? '<span class="muted">' + esc(goods) + '</span>' : '');
    }
    window.KK = { t: t, serverText: serverText, lang: getLang, setLang: setLang, translate: translate, esc: esc, icon: icon, num: num, round: round, qty: qty, when: when, ago: ago, billName: billName, key: key, once: onceKey,
                  api: api, sheet: sheet, ask: ask, segment: segment, submit: submit, need: need, toast: toast, notFound: notFound, copies: copies, sendFile: sendFile, newApp: newApp,
                  whatsapp: whatsapp, upiLink: upiLink, qr: qr, inr: inrText, price: price, udharReminder: udharReminder, emoji: emoji, pic: pic, put: put, settle: settle, watch: watch,
                  within: function (page, fn) { return fn(); }, isOpen: function () { return true; } };


    // ---------------------------------------------------------------- who makes the bill
    // The owner, or somebody of the team who came today. This phone remembers the person
    // until the day is over; one who is away is not offered and never chosen by itself.
    var BY = 'kk_bill_by', istDay = function () { return new Date(Date.now() + 198e5).toISOString().slice(0, 10); };
    var maker = {
        away: function (s) { return !!s.absent_on && s.absent_on === istDay(); },
        // In staff mode the phone is with the staff: the owner's name is not offered there.
        list: function (staff, me) {
            var here = staff.filter(function (s) { return !maker.away(s); });
            return !me.staff_mode ? [{ name: 'Owner' }].concat(here) : here.length ? here : [{ name: 'Staff' }];
        },
        now: function (list) {
            if (list.length === 1) return list[0];
            var v = ''; try { v = localStorage.getItem(BY) || ''; } catch (e) {}
            return list.filter(function (p) { return v === istDay() + '|' + p.name; })[0] || null;
        },
        choose: function (name) { try { if (name) localStorage.setItem(BY, istDay() + '|' + name); else localStorage.removeItem(BY); } catch (e) {} },
        label: function (p, me) {
            if (p.name === 'Owner') return me && me.owner_name ? me.owner_name + ' (' + t('Owner') + ')' : t('Owner');
            return p.name === 'Staff' ? t('Staff') : p.name + (p.role ? ' (' + t(p.role) + ')' : '');
        },
        ask: function (list, me) {  // -> the person, or null when closed
            return new Promise(function (resolve) {
                var w = sheet('<h3>' + esc(t('Who is making the bill?')) + '</h3><p class="muted" style="margin-top:4px">' + esc(t('This phone remembers it for today.')) + '</p><div class="list" style="margin:12px 0 0">' + list.map(function (p, i) {
                    return '<button type="button" class="it" data-raw data-n="' + i + '"><span class="pic">' + esc(maker.label(p, me).charAt(0).toUpperCase()) + '</span><span class="mid"><span class="t">' + esc(maker.label(p, me)) + '</span></span>' + icon('right') + '</button>';
                }).join('') + '</div>', { onClose: function (p) { resolve(p || null); } });
                w.addEventListener('click', function (e) { var b = e.target.closest('[data-n]'); if (b) w.close(list[b.dataset.n]); });
            });
        }
    };
    window.KK.maker = maker;

    // ---------------------------------------------------------------- staff mode
    function pinSheet(title, onSubmit) {
        var w = sheet('<form><h3>' + esc(t(title)) + '</h3><input class="amt" type="password" inputmode="numeric" autocomplete="off" maxlength="6" aria-label="PIN" data-focus style="margin-top:12px;letter-spacing:.4em">' +
            '<p class="err" role="alert"></p><button type="submit" class="btn">' + esc(t('OK')) + '</button></form>');
        var input = w.q('input');
        w.q('form').onsubmit = function (e) {
            e.preventDefault();
            onSubmit(input.value.replace(/\D/g, ''), function (msg) { w.q('.err').textContent = t(msg || ''); input.value = ''; input.focus(); }, function () { w.close(); });
        };
    }
    function postJSON(url, body) {
        return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
                            body: JSON.stringify(body || {}) })
            .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { d._ok = r.ok; return d; }); });
    }
    function unlockStaffMode() {
        pinSheet('Enter owner PIN to unlock', function (pin, fail, done) {
            postJSON('/api/staff-mode/unlock', { pin: pin }).then(function (d) {
                if (d._ok && d.success) window.KK.offline.changed('/api/staff-mode/unlock', 'POST', d).then(function () { maker.choose(null); done(); location.reload(); }); else fail(d.error || 'Wrong PIN');
            }).catch(function () { fail('No internet. Please try again.'); });
        });
    }
    function lockStaffMode(pinAlreadySet) {
        function go(pin, fail, done) {
            postJSON('/api/staff-mode/lock', pin ? { pin: pin } : {}).then(function (d) {
                if (d._ok && d.success) { window.KK.offline.changed('/api/staff-mode/lock', 'POST', d).then(function () { maker.choose(null); if (done) done(); location.href = '/dashboard'; }); }
                else if (d.need_pin) { pinSheet('Choose a 4-6 digit owner PIN', go); }
                else if (fail) fail(d.error); else toast(d.error || 'Could not turn on staff mode', 'error');
            });
        }
        if (pinAlreadySet) go(null); else pinSheet('Choose a 4-6 digit owner PIN', function (pin, fail, done) {
            if (pin.length < 4) { fail('PIN must be 4 to 6 digits'); return; }
            go(pin, fail, done);
        });
    }
    function staffBanner() {
        var b = document.createElement('button');
        b.type = 'button';
        b.id = 'kk-staff-banner';
        b.style.cssText = 'position:fixed;left:12px;bottom:calc(76px + var(--safe-bottom, 0px));z-index:29;white-space:nowrap;' +
            'background:#263238;color:#fff;border:0;border-radius:999px;padding:8px 14px;min-height:40px;font-weight:600;font-size:14px;box-shadow:0 2px 8px rgba(0,0,0,.3)';
        b.setAttribute('data-raw', ''); b.innerHTML = icon('lock') + ' ' + esc(t('Staff mode · Unlock'));
        b.onclick = unlockStaffMode;
        document.body.appendChild(b);
    }
    window.KK.lockStaffMode = lockStaffMode;
    window.KK.unlockStaffMode = unlockStaffMode;

    // ---------------------------------------------------------------- start
    document.addEventListener('DOMContentLoaded', function () {
        try {
            var saved = JSON.parse(sessionStorage.getItem('kk_toast') || 'null');
            sessionStorage.removeItem('kk_toast');
            if (saved && Date.now() - saved.at < 6000) toast(saved.m, saved.e ? 'error' : 'ok', true);
        } catch (e) {}
        var picker = document.getElementById('kk-lang-select');
        if (picker) { picker.value = lang; picker.addEventListener('change', function () { setLang(picker.value); }); }
        window.KK.me.then(function (st) {
            if (st.staff_mode) staffBanner();
            if (st.staff_mode && /[?&]locked=1/.test(location.search)) toast('Owner PIN needed for that screen.', 'error');
        }).catch(function () {});
        // Keyboard open inside the Android app: the window gets short, so the
        // bottom bars would sit on top of the box being typed in. A window that
        // is short for another reason (phone turned sideways, two apps on one
        // screen) keeps its bars: there is no box being typed in then.
        var tall = window.innerHeight, wide = window.innerWidth;
        window.addEventListener('resize', function () {
            var h = window.innerHeight, w = window.innerWidth, box = document.activeElement;
            var writing = !!box && /^(INPUT|TEXTAREA)$/.test(box.tagName);
            // Turned while typing: the old width is about the new full height.
            if (w !== wide) { tall = writing && Math.abs(w - tall) < 150 ? wide : h; wide = w; }
            tall = writing ? Math.max(tall, h) : h;
            document.body.classList.toggle('typing', writing && h < tall - 180);
        });
    });
    // The report on paper is in the language of the app.
    document.addEventListener('click', function (e) {
        var a = e.target.closest && e.target.closest('a[href^="/export-business-data"]');
        if (a) a.setAttribute('href', '/export-business-data?lang=' + KK.lang());
    }, true);
})();
