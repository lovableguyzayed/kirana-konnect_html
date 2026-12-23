/*
 * Kirana Konnect - change an item (name, prices, stock, low-stock number,
 * barcode, expiry, GST) in a sheet: KKEditProduct(id, afterSave).
 */
(function () {
    'use strict';
    function toIso(ddmmyyyy) { var m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(ddmmyyyy || ''); return m ? m[3] + '-' + m[2] + '-' + m[1] : ''; }
    // Slabs since 22 Sep 2025; an older rate stays selectable on items that have it.
    window.KKGstOptions = function (value) {
        var now = value == null ? '' : String(value), rates = ['', '0', '5', '18', '40'];
        if (rates.indexOf(now) < 0) rates.push(now);
        return rates.map(function (r) { return '<option value="' + r + '"' + (r === now ? ' selected' : '') + '>' + (r === '' ? KK.t('Not set') : r === '0' ? KK.t('0% (no GST)') : r + '%') + '</option>'; }).join('');
    };
    window.KKEditProduct = function (id, after) {
        KK.api('/api/products/' + encodeURIComponent(id)).then(function (d) {
            var p = d.product, t = KK.t, unit = p.is_weight_based ? (p.measure === 'ltr' ? 'L' : 'kg') : '', per = ' (₹' + (unit ? ' / ' + unit : '') + ')';
            function box(id, label, value, more) { return '<div><label for="' + id + '">' + label + '</label><input id="' + id + '" autocomplete="off" value="' + KK.esc(value == null ? '' : value) + '" ' + (more || 'inputmode="decimal"') + '></div>'; }
            var w = KK.sheet('<form><h3>' + t('Change item') + '</h3><div data-photo></div>' + box('pe-name', t('Item name'), p.name, 'maxlength="100"') +
                '<div class="two">' + box('pe-price', t('Selling price') + per, p.sell_price) + box('pe-cost', t('Buying price') + per, p.cost_price ? KK.round(p.cost_price) : '') + '</div>' +
                '<div class="two">' + box('pe-stock', t('Stock now') + (unit ? ' (' + unit + ')' : ''), KK.round(p.stock_quantity, 3)) + box('pe-low', t('Tell me when left'), KK.round(p.reorder_level, 3)) + '</div>' +
                '<div class="two">' + box('pe-exp', t('Expiry date'), toIso(p.expiry_date), 'type="date"') + box('pe-bar', t('Barcode'), p.barcode, 'inputmode="numeric" maxlength="50"') + '</div>' +
                '<div class="two"><div><label for="pe-gst">GST %</label><select id="pe-gst">' + KKGstOptions(p.gst_rate) + '</select></div>' + box('pe-hsn', t('HSN code'), p.hsn_code, 'inputmode="numeric" maxlength="12"') + '</div>' +
                '<label for="pe-cat">' + t('Type of item') + '</label><select id="pe-cat">' + KKItems.options(p.category) + '</select>' +
                '<p class="err" role="alert"></p><button type="submit" class="btn">' + t('Save') + '</button></form>');
            var photo = KKPhoto.field(w.q('[data-photo]'), function () { return w.q('#pe-cat').value; }, p.photo);
            w.q('#pe-cat').addEventListener('change', photo.paint);
            var v = function (x) { return w.q('#pe-' + x).value.trim(); };
            function save(body) {
                return KK.api('/api/products/' + encodeURIComponent(id), 'PUT', body).catch(function (e) {
                    if (e.data && e.data.duplicate === 'name') return KK.ask(e.message, 'Save this item with the same name?', 'Save').then(function (yes) { if (!yes) throw new Error(''); return save(Object.assign(body, { allow_duplicate: true })); });
                    throw e;
                });
            }
            KK.submit(w.q('form'), function () {
                var price = KK.num(v('price')), cost = v('cost') === '' ? 0 : KK.num(v('cost')), low = v('low') === '' ? 0 : KK.num(v('low')), stock = v('stock') === '' ? 0 : KK.num(v('stock'));
                KK.need(v('name'), 'Enter the item name.');
                KK.need(price > 0, 'Enter the selling price.');
                KK.need(cost >= 0, 'Buying price must be a number');
                KK.need(low >= 0 && stock >= 0, 'Stock must be a number');
                var body = { name: v('name'), price: price, reorder_level: low, barcode: v('bar'), expiry_date: v('exp') || null,
                             gst_rate: v('gst') === '' ? null : Number(v('gst')), hsn_code: v('hsn') };
                // Only what was really changed: a sale in between must not be undone,
                // and a buying price like 17.1429 must not become 17.14.
                if (w.q('#pe-cost').value !== w.q('#pe-cost').defaultValue) body.cost_price = cost;
                if (v('cat') !== p.category) body.category = v('cat');
                if (stock !== KK.round(p.stock_quantity, 3)) body.stock_quantity = stock;
                var ok = cost > price ? KK.ask('Buying price is more than selling price', 'You will lose money on every sale. Save anyway?', 'Save') : Promise.resolve(true);
                return ok.then(function (yes) {
                    if (!yes) return;
                    return save(body).then(function (d) { return photo.save(id).then(function () { return d; }); }).then(function (d) { w.close(); KK.toast('Item saved.', 'ok'); if (after) after(d.product); });
                });
            });
        }).catch(function (e) { KK.toast(e.message, 'error'); });
    };
})();
