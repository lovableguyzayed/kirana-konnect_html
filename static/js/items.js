/*
 * Kirana Konnect - things the item screens share: category names, units,
 * the expiry offer sheet and deleting an item.
 */
(function () {
    'use strict';
    var t = KK.t, esc = KK.esc;
    var NAMES = { general: 'Other', others: 'Other', grains: 'Atta and grains', rice: 'Rice', pulses: 'Dal', oils: 'Oil and ghee', spices: 'Masala', snacks: 'Snacks', beverages: 'Tea and drinks',
                  dairy: 'Milk items', household: 'Home and cleaning', personal: 'Soap and beauty', medical: 'Medicine' };
    window.KKItems = {
        categories: ['general', 'grains', 'rice', 'pulses', 'oils', 'spices', 'snacks', 'beverages', 'dairy', 'personal', 'household', 'medical'],
        category: function (c) { c = c || 'general'; return NAMES[c] ? t(NAMES[c]) : c.charAt(0).toUpperCase() + c.slice(1).replace(/_/g, ' '); },
        // <option>s of all types, with `now` chosen; more = types this shop made itself
        options: function (now, more) {
            var all = this.categories.concat(more || []); if (all.indexOf(now) < 0) all.push(now);
            return all.map(function (c) { return '<option value="' + esc(c) + '"' + (c === now ? ' selected' : '') + '>' + KK.emoji(c) + ' ' + esc(KKItems.category(c)) + '</option>'; }).join('');
        },
        unit: function (p) { return p.is_weight_based ? (p.measure === 'ltr' ? 'L' : 'kg') : ''; },
        per: function (p) { var u = this.unit(p); return u ? '/' + u : ''; },
        days: function (p) {  // days until expiry, null when no date
            var m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(p.expiry_date || ''); if (!m) return null;
            return Math.round((Date.UTC(m[3], m[2] - 1, m[1]) - (Math.floor((Date.now() + 198e5) / 864e5) * 864e5)) / 864e5);
        },
        expiry: function (p) {
            var d = this.days(p);
            return d === null ? '' : d < 0 ? t('Expired') : d === 0 ? t('Expires today') : t('Expires in {n} days', { n: d });
        },
        offer: function (title, text, current, canRemove) {
            return new Promise(function (resolve) {
                var w = KK.sheet('<form><h3 data-raw>' + esc(title) + '</h3><p class="muted" data-raw>' + esc(text) + '</p><div class="seg" style="margin-top:12px">' +
                    [10, 20, 30, 50].map(function (v) { return '<button type="button" data-pct="' + v + '" aria-pressed="' + (current === v) + '">' + v + '%</button>'; }).join('') + '</div>' +
                    '<label for="of">' + t('Or type your own %') + '</label><input id="of" inputmode="decimal" autocomplete="off"><p class="err" role="alert"></p><button type="submit" class="btn">' + t('Set offer') + '</button>' +
                    (canRemove ? '<button type="button" class="btn redtext" data-none>' + t('Remove offer') + '</button>' : '') + '</form>', { onClose: function (v) { resolve(v); } });
                w.addEventListener('click', function (e) { var b = e.target.closest('[data-pct]'); if (b) w.close({ percent: Number(b.dataset.pct) }); else if (e.target.closest('[data-none]')) w.close({ percent: null }); });
                KK.submit(w.q('form'), function () { var v = KK.num(w.q('#of').value); KK.need(v >= 1 && v <= 90, 'Enter a number from 1 to 90.'); w.close({ percent: v }); });
            });
        },
        setOffer: function (p, done) {
            this.offer(t('Offer on {name}', { name: p.name }), t('Price') + ' ' + KK.inr(p.sell_price) + this.per(p) + (p.expiry_date ? ' · ' + this.expiry(p) : '') + '. ' + t('The offer comes off by itself in the bill.'), p.offer_percent, !!p.offer_percent).then(function (r) {
                if (r) KK.api('/api/products/' + p.id, 'PUT', { offer_percent: r.percent }).then(function () {
                    done();
                    if (!r.percent) return KK.toast('Offer removed.', 'ok');
                    return KK.ask('Offer set.', 'Tell your customers on WhatsApp?', 'Yes, tell them').then(function (yes) { if (yes) KK.go('/offers?to=p' + p.id); });
                }).catch(function (e) { KK.toast(e.message, 'error'); });
            });
        },
        // A new wholesaler -> done(id, name)
        addSupplier: function (done) {
            var w = KK.sheet('<form><h3>' + t('Add wholesaler') + '</h3><label for="sn">' + t('Name') + '</label><input id="sn" maxlength="100" autocomplete="off" data-focus><label for="sp">' + t('Mobile number') + ' <span class="muted">' + t('(optional)') +
                '</span></label><input id="sp" type="tel" inputmode="numeric" maxlength="15" autocomplete="off"><p class="err" role="alert"></p><button type="submit" class="btn">' + t('Save') + '</button></form>');
            KK.submit(w.q('form'), function () {
                var name = w.q('#sn').value.trim(); KK.need(name, 'Enter the name.');
                return KK.api('/api/suppliers', 'POST', { name: name, phone: w.q('#sp').value.trim() }).then(function (d) { w.close(); done(d.id, name); });
            });
        },
        remove: function (p, done) {
            KK.ask(t('Delete {name}?', { name: p.name }), 'It leaves your stock list. Old bills do not change.', 'Delete', true).then(function (yes) {
                if (yes) KK.api('/api/products/' + p.id, 'DELETE').then(function () { KK.toast('Item deleted.', 'ok'); done(); }).catch(function (e) { KK.toast(e.message, 'error'); });
            });
        }
    };
})();
