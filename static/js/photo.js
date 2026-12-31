/*
 * Kirana Konnect - picture of an item: camera or gallery, cut to a small square
 * on the phone (10 to 20 KB, so it costs hardly any mobile data).
 *
 *   KKPhoto.field(box, type, now) -> {save(id)}: the photo row of a form (type = function giving the type of item)
 *   KKPhoto.button(btn, type)      -> the same, as one button: camera sign, or the photo itself once taken
 *   KKPhoto.change(item, done)   take or replace the photo of a saved item
 */
(function () {
    'use strict';
    var t = KK.t, SIZE = 288;

    function square(source, w, h) {
        var c = document.createElement('canvas'), side = Math.min(w, h), g; c.width = c.height = SIZE; g = c.getContext('2d');
        g.fillStyle = '#fff'; g.fillRect(0, 0, SIZE, SIZE);  // see-through pictures
        g.drawImage(source, (w - side) / 2, (h - side) / 2, side, side, 0, 0, SIZE, SIZE);
        return c.toDataURL('image/jpeg', 0.65);
    }
    function fromFile(file) {
        return new Promise(function (ok, no) {
            var url = URL.createObjectURL(file), img = new Image();
            img.onload = function () { URL.revokeObjectURL(url); ok(square(img, img.naturalWidth, img.naturalHeight)); };
            img.onerror = function () { URL.revokeObjectURL(url); no(new Error('This file is not a photo.')); };
            img.src = url;
        });
    }
    // Inside the app, like the barcode scanner: the camera app of the phone does
    // not open from the Android app when the camera permission is missing.
    function camera() {
        return new Promise(function (resolve) {
            var stream = null, shot = null, closed = false;
            var w = KK.sheet('<h3>' + t('Take a photo') + '</h3><div class="cam"><video playsinline muted autoplay></video></div><p class="hint" data-say>' + t('Keep the item inside the box') + '</p><button type="button" class="btn" data-shot disabled>' + KK.icon('camera') + t('Take photo') + '</button>',
                { onClose: function () { closed = true; if (stream) stream.getTracks().forEach(function (x) { x.stop(); }); resolve(shot); } });
            var v = w.q('video'), b = w.q('[data-shot]');
            function no() { w.q('[data-say]').textContent = t('Camera is not allowed. Choose a photo from the gallery.'); }
            if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return no();
            navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false }).then(function (s) {
                if (closed) { s.getTracks().forEach(function (x) { x.stop(); }); return; }
                stream = s; v.srcObject = s; v.onloadeddata = function () { b.disabled = false; }; v.play().catch(function () {});
            }).catch(no);
            b.onclick = function () { shot = square(v, v.videoWidth, v.videoHeight); w.close(); };
        });
    }
    function gallery() {
        return new Promise(function (resolve) {
            var f = document.createElement('input'); f.type = 'file'; f.accept = 'image/*'; f.hidden = true; document.body.appendChild(f);
            f.onchange = function () {
                var file = f.files[0]; f.remove(); if (!file) return resolve(null);
                fromFile(file).then(resolve, function (e) { KK.toast(e.message, 'error'); resolve(null); });
            };
            f.oncancel = function () { f.remove(); resolve(null); };
            f.click();
        });
    }
    function store(id, data) { return KK.api('/api/products/' + encodeURIComponent(id) + '/photo', data ? 'POST' : 'DELETE', data ? { photo: data } : undefined); }

    window.KKPhoto = {
        camera: camera, gallery: gallery,
        field: function (box, type, now) {
            var changed = false;
            function paint() {
                box.innerHTML = '<span class="lbl">' + t('Photo') + ' <span class="muted">' + t('(optional)') + '</span></span><div class="phrow">' + KK.pic({ category: type(), photo: now }, 'mid') +
                    '<button type="button" class="btn line-b" data-cam>' + KK.icon('camera') + t('Camera') + '</button><button type="button" class="btn line-b" data-gal>' + KK.icon('upload') + t('Gallery') + '</button></div>' +
                    (now ? '<button type="button" class="btn redtext" data-off>' + t('Remove photo') + '</button>' : '');
            }
            box.addEventListener('click', function (e) {
                var b = e.target.closest('button'); if (!b) return;
                if ('off' in b.dataset) { now = null; changed = true; return paint(); }
                ('cam' in b.dataset ? camera() : gallery()).then(function (d) { if (d) { now = d; changed = true; paint(); } });
            });
            paint();
            return {
                paint: paint,
                clear: function () { now = null; changed = false; paint(); },
                // The item itself is already saved: a photo that fails must not look like a lost item.
                save: function (id) { return changed ? store(id, now).catch(function () { KK.toast('The item is saved, but not its photo. Add the photo again.', 'error'); }) : Promise.resolve(); }
            };
        },
        button: function (btn, type) {
            var now = null;
            function paint() { btn.innerHTML = now ? KK.pic({ category: type(), photo: now }) : KK.icon('camera'); }
            btn.onclick = function () {
                var w = KK.sheet('<h3>' + t('Photo') + '</h3><button type="button" class="btn" data-cam>' + KK.icon('camera') + t('Camera') + '</button><button type="button" class="btn line-b" data-gal>' + KK.icon('upload') + t('Gallery') + '</button>' +
                    (now ? '<button type="button" class="btn redtext" data-off>' + t('Remove photo') + '</button>' : ''));
                w.addEventListener('click', function (e) {
                    var b = e.target.closest('button'); if (!b || 'close' in b.dataset) return;
                    w.close();
                    if ('off' in b.dataset) { now = null; return paint(); }
                    ('cam' in b.dataset ? camera() : gallery()).then(function (d) { if (d) { now = d; paint(); } });
                });
            };
            paint();
            return {
                clear: function () { now = null; paint(); },
                save: function (id) { return now ? store(id, now).catch(function () { KK.toast('The item is saved, but not its photo. Add the photo again.', 'error'); }) : Promise.resolve(); }
            };
        },
        change: function (item, done) {
            var w = KK.sheet('<h3>' + t('Photo') + '</h3><p class="muted" data-raw>' + KK.esc(item.name) + '</p><button type="button" class="btn" data-cam>' + KK.icon('camera') + t('Camera') + '</button><button type="button" class="btn line-b" data-gal>' + KK.icon('upload') + t('Gallery') + '</button>' +
                (item.photo ? '<button type="button" class="btn redtext" data-off>' + t('Remove photo') + '</button>' : ''));
            function put(d) { store(item.id, d).then(function () { KK.toast(d ? 'Photo saved.' : 'Photo removed.', 'ok'); done(); }).catch(function (e) { KK.toast(e.message, 'error'); }); }
            w.addEventListener('click', function (e) {
                var b = e.target.closest('button'); if (!b || 'close' in b.dataset) return;
                w.close();
                if ('off' in b.dataset) put(null); else ('cam' in b.dataset ? camera() : gallery()).then(function (d) { if (d) put(d); });
            });
        }
    };
})();
