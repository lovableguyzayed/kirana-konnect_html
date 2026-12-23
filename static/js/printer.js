/*
 * Kirana Konnect - receipt printers over Bluetooth (58 mm and 80 mm).
 * Works only inside our Android app (mobile/kk-native): a browser cannot reach
 * these printers. The receipt is sent as a picture, because cheap printers know
 * neither Hindi letters nor the rupee sign.
 *
 *   KKPrinter.available()          is this our app, with printer support?
 *   KKPrinter.saved()              {mac, name, width} or null
 *   KKPrinter.choose(done)         pick one of the printers paired with the phone
 *   KKPrinter.print(rows, done)    rows: {c: text} centred, {l, r} left and right,
 *                                  {line: 1}, {qr: text}; big / bold / small
 */
(function () {
    'use strict';
    var KEY = 'kk_printer', t = KK.t, esc = KK.esc, FONT = 'system-ui, Roboto, "Noto Sans", "Noto Sans Devanagari", sans-serif', waiting = null, again = null;

    function saved() { try { return JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) { return null; } }
    function remember(p) { try { if (p) localStorage.setItem(KEY, JSON.stringify(p)); else localStorage.removeItem(KEY); } catch (e) {} }
    function available() { return !!(window.KKNative && KKNative.printers && KKNative.printRaw); }

    // ---------------------------------------------------------------- receipt -> picture
    function wrap(g, text, width) {
        var out = [], line = '';
        String(text).split(/\s+/).forEach(function (word) {
            while (g.measureText(word).width > width) {  // one very long word
                var n = word.length; while (n > 1 && g.measureText(word.slice(0, n)).width > width) n--;
                if (line) { out.push(line); line = ''; } out.push(word.slice(0, n)); word = word.slice(n);
            }
            var next = line ? line + ' ' + word : word;
            if (g.measureText(next).width <= width) line = next; else { out.push(line); line = word; }
        });
        if (line) out.push(line);
        return out;
    }
    function draw(rows, width) {
        var c = document.createElement('canvas'), g, y, pass;
        function font(r) { var px = r.big ? 34 : r.small ? 20 : 24; g.font = (r.bold || r.big ? '700 ' : '500 ') + px + 'px ' + FONT; return Math.round(px * 1.32); }
        for (pass = 0; pass < 2; pass++) {  // first only measured, then drawn
            c.width = width; c.height = pass ? y + 8 : 8; g = c.getContext('2d', { willReadFrequently: true });
            g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.fillStyle = '#000'; g.textBaseline = 'top'; y = 4;
            rows.forEach(function (r) {
                if (r.line) { for (var x = 0; x < width; x += 10) g.fillRect(x, y + 5, 6, 2); y += 13; return; }
                if (r.qr) {
                    var q = window.qrcode(0, 'M'); q.addData(r.qr); q.make();
                    var n = q.getModuleCount(), s = Math.floor(Math.min(width * 0.62, 260) / n), left = Math.floor((width - n * s) / 2); y += 10;
                    for (var a = 0; a < n; a++) for (var b = 0; b < n; b++) if (q.isDark(a, b)) g.fillRect(left + b * s, y + a * s, s, s);
                    y += n * s + 12; return;
                }
                var h = font(r);
                if (r.c != null) { wrap(g, r.c, width).forEach(function (l) { g.fillText(l, Math.round((width - g.measureText(l).width) / 2), y); y += h; }); return; }
                var right = r.r || '', w = right ? Math.ceil(g.measureText(right).width) : 0, from = y;
                if (right) g.fillText(right, width - w, y);
                wrap(g, r.l, width - (w ? w + 14 : 0)).forEach(function (l) { g.fillText(l, 0, y); y += h; });
                y = Math.max(y, from + h);
            });
        }
        return c;
    }
    // ESC/POS: start, the picture in strips of 96 lines (small printers have
    // little memory), feed, and a cut on 80 mm printers.
    function bytes(c) {
        var w = c.width >> 3, px = c.getContext('2d').getImageData(0, 0, c.width, c.height).data, out = [0x1B, 0x40];
        for (var top = 0; top < c.height; top += 96) {
            var h = Math.min(96, c.height - top); out.push(0x1D, 0x76, 0x30, 0, w & 255, w >> 8, h & 255, h >> 8);
            for (var y = top; y < top + h; y++) for (var x = 0; x < w; x++) {
                var v = 0; for (var b = 0; b < 8; b++) { var i = (y * c.width + x * 8 + b) * 4; if (px[i] * 0.3 + px[i + 1] * 0.59 + px[i + 2] * 0.11 < 150) v |= 128 >> b; }
                out.push(v);
            }
        }
        out.push(0x1B, 0x64, 4); if (c.width > 400) out.push(0x1D, 0x56, 66, 0);
        return new Uint8Array(out);
    }
    function base64(a) { var s = ''; for (var i = 0; i < a.length; i += 8192) s += String.fromCharCode.apply(null, a.subarray(i, i + 8192)); return btoa(s); }
    function withQr(rows, go) {
        if (window.qrcode || !rows.some(function (r) { return r.qr; })) return go(rows);
        var s = document.createElement('script'); s.src = '/static/vendor/js/qrcode.js'; s.onload = function () { go(rows); };
        s.onerror = function () { go(rows.filter(function (r) { return !r.qr; })); }; document.head.appendChild(s);
    }

    // ---------------------------------------------------------------- phone side
    var WHY = { connect: 'The printer did not answer. Is it switched on, near and not used by another phone?', off: 'Switch on Bluetooth on this phone first.', ask: 'Allow Bluetooth for this app in the phone settings.', busy: 'The printer is still busy.' };
    function print(rows, done) {
        var p = saved(); if (!p) return choose(function () { print(rows, done); });
        if (waiting) { KK.toast(WHY.busy, 'error'); return; }
        var late = setTimeout(function () { answer('connect'); }, 60000);
        waiting = function (state) {
            waiting = null; clearTimeout(late);
            if (state === 'ok') { KK.toast('Printed.', 'ok'); if (done) done(); return; }
            var w = KK.sheet('<h3>' + t('Not printed') + '</h3><p style="margin-top:6px">' + esc(t(WHY[state] || WHY.connect)) + '</p><button type="button" class="btn" data-again>' + t('Try again') + '</button><button type="button" class="btn line-b" data-other>' + t('Choose another printer') + '</button>');
            w.q('[data-again]').onclick = function () { w.close(); print(rows, done); };
            w.q('[data-other]').onclick = function () { w.close(); choose(function () { print(rows, done); }); };
        };
        KK.toast('Sending to the printer...', 'ok');
        withQr(rows, function (r) { try { KKNative.printRaw(p.mac, base64(bytes(draw(r, p.width)))); } catch (e) { answer('connect'); } });
    }
    function answer(state) { if (waiting) waiting(state); }

    function choose(done) {
        var d; try { d = JSON.parse(KKNative.printers()); } catch (e) { d = { state: 'off', list: [] }; }
        var now = saved() || {}, width = now.width || 384;
        again = function () { again = null; w.close(); choose(done); };  // the phone has just asked for permission
        var w = KK.sheet('<h3>' + t('Bluetooth printer') + '</h3>' + (d.state === 'ok' && d.list.length ?
            '<span class="lbl">' + t('Paper size') + '</span><div class="seg" data-w><button type="button" data-w="384" aria-pressed="' + (width === 384) + '">58 mm (2 inch)</button><button type="button" data-w="576" aria-pressed="' + (width === 576) + '">80 mm (3 inch)</button></div>' +
            '<span class="lbl">' + t('Tap your printer') + '</span><div class="list" style="margin:0" data-raw>' + d.list.map(function (x, i) { return '<button type="button" class="it" data-i="' + i + '"><span class="pic">' + KK.icon('print') + '</span><span class="mid"><span class="t">' + esc(x.name || x.mac) + '</span></span>' + (x.mac === now.mac ? KK.icon('check') : KK.icon('right')) + '</button>'; }).join('') + '</div>' :
            '<p class="note warn">' + t(d.state === 'ok' ? 'No printer is paired with this phone yet.' : WHY[d.state] || WHY.off) + '</p>') +
            '<p class="hint">' + t('Not in the list? Switch the printer on, open Bluetooth in the phone settings and pair it (code 0000 or 1234). Then come back here.') + '</p><button type="button" class="btn sec" data-more>' + t('Look again') + '</button>', { onClose: function () { again = null; } });
        var size = w.q('.seg') && KK.segment(w.q('.seg'), 'w');
        w.addEventListener('click', function (e) {
            var b = e.target.closest('[data-i]');
            if (b) { var x = d.list[b.dataset.i]; remember({ mac: x.mac, name: x.name || x.mac, width: Number(size()) }); w.close(); if (done) done(); }
            else if (e.target.closest('[data-more]')) { w.close(); choose(done); }
        });
    }
    window.KKPrinter = { available: available, saved: saved, forget: function () { remember(null); }, choose: choose, print: print, draw: draw, bytes: bytes,
        answer: answer, permission: function () { if (again) again(); },  // both are called by the app (KKNative.java)
        test: function () { KK.me.then(function (me) { print([{ c: me.shop_name, big: 1 }, { line: 1 }, { l: t('The printer works'), r: '₹100' }, { l: 'नमस्ते, धन्यवाद!', r: 'OK' }, { line: 1 }, { c: 'Kirana Konnect', small: 1 }]); }); } };
})();
