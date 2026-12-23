/*
 * Kirana Konnect - one barcode scanner for every screen.
 *
 * Tap Scan: camera opens -> barcode read (the phone's own BarcodeDetector when
 * it has one, ZXing otherwise) -> short vibration -> the product sheet opens.
 * Unknown barcode -> "Add new item" with the barcode filled in. A screen can
 * take the code itself (Add item fills its barcode box) by setting
 * window.KK_SCAN_TARGET = function (code) { ... }.
 * Typing the number and the torch are on the same screen; the camera is
 * always switched off when the scanner closes.
 */
(function () {
    'use strict';
    var stream = null, reader = null, loop = null, root = null;
    var CSS = '#kk-scan{position:fixed;inset:0;z-index:2147483003;background:#000;display:flex;flex-direction:column;color:#fff}' +
        '#kk-scan video{flex:1;width:100%;object-fit:cover;min-height:0}' +
        '#kk-scan .bar{display:flex;justify-content:space-between;align-items:center;padding:calc(6px + env(safe-area-inset-top,0px)) 8px 6px;background:rgba(0,0,0,.6);position:absolute;left:0;right:0;top:0}' +
        '#kk-scan .ib{color:#fff;font-size:22px}' +
        '#kk-scan .frame{position:absolute;left:12%;right:12%;top:32%;height:22%;border:3px solid #7BD67F;border-radius:14px;box-shadow:0 0 0 9999px rgba(0,0,0,.35)}' +
        '#kk-scan .bottom{position:absolute;left:0;right:0;bottom:0;padding:14px 16px calc(16px + env(safe-area-inset-bottom,0px));background:rgba(0,0,0,.75)}' +
        '#kk-scan .status{text-align:center;margin-bottom:10px;font-weight:600}' +
        '#kk-scan form{display:flex;gap:8px}#kk-scan input{flex:1;min-width:0;color:#111}#kk-scan .btn{width:auto;margin:0;min-height:50px}';

    function loadZXing() {
        return new Promise(function (res, rej) {
            if (window.ZXing) return res();
            var s = document.createElement('script');
            s.src = '/static/vendor/js/zxing.min.js'; s.onload = res; s.onerror = rej;
            document.head.appendChild(s);
        });
    }
    function stop() {
        if (loop) { clearInterval(loop); loop = null; }
        if (reader) { try { reader.reset(); } catch (e) {} reader = null; }
        if (stream) { stream.getTracks().forEach(function (tr) { tr.stop(); }); stream = null; }
        if (root) { root.remove(); root = null; }
        document.removeEventListener('keydown', onKey);
    }
    function onKey(e) { if (e.key === 'Escape') stop(); }
    function status(msg) { var s = root && root.querySelector('.status'); if (s) s.textContent = KK.t(msg); }

    function found(code) {
        code = String(code || '').replace(/\s/g, '');
        if (!root || !code) return;
        try { if (navigator.vibrate) navigator.vibrate(60); } catch (e) {}
        stop();
        if (typeof window.KK_SCAN_TARGET === 'function') window.KK_SCAN_TARGET(code); else lookup(code);
    }

    function open() {
        stop();
        if (!document.getElementById('kk-scan-css')) { var s = document.createElement('style'); s.id = 'kk-scan-css'; s.textContent = CSS; document.head.appendChild(s); }
        root = document.createElement('div');
        root.id = 'kk-scan'; root.setAttribute('role', 'dialog'); root.setAttribute('aria-label', KK.t('Scan barcode'));
        root.innerHTML = '<video playsinline muted></video><div class="frame"></div>' +
            '<div class="bar"><button type="button" class="ib" data-close aria-label="' + KK.t('Close') + '">' + KK.icon('close') + '</button><b>' + KK.t('Scan barcode') + '</b>' +
            '<button type="button" class="ib" data-torch aria-label="' + KK.t('Torch') + '">' + KK.icon('flash') + '</button></div>' +
            '<div class="bottom"><div class="status">' + KK.t('Starting camera...') + '</div>' +
            '<form><input inputmode="numeric" autocomplete="off" placeholder="' + KK.t('Or type the barcode') + '" aria-label="' + KK.t('Barcode number') + '"><button type="submit" class="btn">' + KK.t('Search') + '</button></form></div>';
        document.body.appendChild(root);
        document.addEventListener('keydown', onKey);
        root.querySelector('[data-close]').onclick = stop;
        root.querySelector('form').onsubmit = function (e) { e.preventDefault(); found(this.querySelector('input').value); };
        var video = root.querySelector('video');
        root.querySelector('[data-torch]').onclick = function () {
            var tr = stream && stream.getVideoTracks()[0];
            if (!tr || !tr.getCapabilities || !tr.getCapabilities().torch) { KK.toast('This phone does not allow the torch here.', 'error'); return; }
            tr.applyConstraints({ advanced: [{ torch: !tr.getSettings().torch }] }).catch(function () {});
        };
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { status('Camera is not available. Type the barcode below.'); return; }
        navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false }).then(function (s) {
            if (!root) { s.getTracks().forEach(function (tr) { tr.stop(); }); return; }
            stream = s; video.srcObject = s; video.play().catch(function () {});
            status('Keep the barcode inside the box');
            if ('BarcodeDetector' in window) {
                var det = new window.BarcodeDetector({ formats: ['ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_128', 'code_39', 'qr_code'] });
                loop = setInterval(function () {
                    if (video.readyState < 2) return;
                    det.detect(video).then(function (codes) { if (codes && codes[0]) found(codes[0].rawValue); }).catch(function () {});
                }, 250);
            } else {
                loadZXing().then(function () {
                    if (!root) return;
                    reader = new window.ZXing.BrowserMultiFormatReader();
                    var got = function (r) { if (r) found(r.text); };
                    if (reader.decodeFromVideoElementContinuously) reader.decodeFromVideoElementContinuously(video, got); else reader.decodeFromStream(s, video, got);
                }).catch(function () { status('The scanner could not start. Type the barcode below.'); });
            }
        }).catch(function () { status('Camera is not allowed. Type the barcode below.'); });
    }

    function lookup(code) {
        KK.api('/api/products?barcode=' + encodeURIComponent(code)).then(function (d) {
            var p = d.products && d.products[0];
            if (p) { KKSell(p, { scanned: true }); return; }
            var w = KK.sheet('<h3>' + KK.t('New barcode') + '</h3><p class="muted"><span data-raw>' + KK.esc(code) + '</span> · ' + KK.t('This item is not in your stock yet.') + '</p>' +
                '<a class="btn" href="/add-item?barcode=' + encodeURIComponent(code) + '">' + KK.icon('plus') + KK.t('Add new item') + '</a>' +
                '<button type="button" class="btn sec" data-again>' + KK.t('Scan again') + '</button>');
            w.q('[data-again]').onclick = function () { w.close(); open(); };
        }).catch(function (e) { KK.toast(e.message, 'error'); });
    }

    window.KKScan = { open: open, close: stop, lookup: lookup };
    window.addEventListener('pagehide', stop);
})();
