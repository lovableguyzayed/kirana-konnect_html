/*
 * Kirana Konnect - the bill being made, kept on the phone until it is saved.
 *
 *  KKCart      read / write / add. One line per product (the same product at
 *              the same rate is added up). Quantities of loose goods are
 *              always kg or litre.
 *              fix(bill, ...) puts a saved bill in again, to correct it.
 *  KKQuantity  pieces; or kg | gram | rupees. The same for adding and changing.
 *  KKSell(p)   sheet for one product: pieces, weight, or "₹20 ka de do".
 */
(function () {
    'use strict';
    var KEY = 'kiranakonnect_persistent_cart', QUEUE = 'kiranakonnect_cart', SHOP = 'kk_cart_shop',
        CUSTOMER = 'kk_bill_customer', EXTRA = 'kk_bill_extra';

    function load(key) { try { var v = JSON.parse(localStorage.getItem(key) || '[]'); return Array.isArray(v) ? v : []; } catch (e) { return []; } }
    function isLoose(item) { return item.unit === 'Kg' || item.unit === 'Ltr'; }
    // Lines saved by older versions of the app had grams, or no rate.
    function clean(x) {
        var unit = String(x.unit || '').toLowerCase(), q = Number(x.quantity) || 0, total = Number(x.price) || 0;
        if (!x.name || !(q > 0) || !(total >= 0)) return null;
        if (/^(gm|g|gram|ml)$/.test(unit)) { q = q / 1000; unit = unit === 'ml' ? 'ltr' : 'kg'; }
        unit = /^(ltr|litre|liter|l)$/.test(unit) ? 'Ltr' : unit === 'kg' || x.isWeightBased ? 'Kg' : 'Piece';
        return { product_id: x.product_id || x.id || null, name: x.name, quantity: KK.round(q, 3), unit: unit,
                 unit_price: Number(x.unit_price) || KK.round(total / q), price: KK.round(total), custom: !!x.custom,
                 own_rate: !!x.own_rate, own_total: !!x.own_total, dates: x.dates || null };
    }
    window.KKCart = {
        loose: isLoose,
        read: function () {
            var list = load(KEY), waiting = load(QUEUE);
            if (waiting.length) { list = list.concat(waiting); try { localStorage.removeItem(QUEUE); localStorage.setItem(KEY, JSON.stringify(list)); } catch (e) {} }
            return list.map(clean).filter(Boolean);
        },
        write: function (items) {
            try { localStorage.setItem(KEY, JSON.stringify(items)); } catch (e) { KK.toast('This phone has no space left. Free some space and try again.', 'error'); }
            this.badge(); window.dispatchEvent(new Event('kk-cart'));  // the bill screen may be open behind this one
        },
        // What else belongs to this bill: the customer, and the offer, GST % and way
        // of paying. Kept with the items, so closing the app loses nothing.
        part: function (name, value) {
            var k = name === 'customer' ? CUSTOMER : EXTRA;
            try {
                if (value === undefined) return JSON.parse(localStorage.getItem(k) || 'null');
                if (value === null) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(value));
            } catch (e) {}
            return null;
        },
        clear: function () { this.write([]); this.part('customer', null); this.part('extra', null); },
        // own_rate: rate typed for this bill (no offer on top, stays when the stock
        // price changes). own_total: "₹20 ka de do", the line total is fixed.
        // dates: {mfg, exp} typed for this bill (yyyy-mm-dd, may be empty); null = as in the stock.
        // quantity in pieces / kg / litre; amount = the fixed line total, if any -> which line it is now
        add: function (p, quantity, amount) {
            var loose = !!p.is_weight_based, rate = p.sell_price, items = this.read();
            var same = items.filter(function (x) { return !x.custom && String(x.product_id) === String(p.id) && !x.own_rate && !x.own_total; })[0];
            if (same && amount == null) {
                same.quantity = KK.round(same.quantity + quantity, 3); same.unit_price = rate; same.price = KK.round(same.quantity * rate);
            } else {
                items.push({ product_id: p.id, name: p.name, quantity: KK.round(quantity, 3), unit: loose ? (p.measure === 'ltr' ? 'Ltr' : 'Kg') : 'Piece',
                             unit_price: rate, price: KK.round(amount == null ? rate * quantity : amount), custom: false, own_rate: false, own_total: amount != null });
            }
            this.write(items);
            return same && amount == null ? items.indexOf(same) : items.length - 1;
        },
        // b as in GET /api/bills/<number>. The bill costs the same as before: where the price or the
        // offer of an item is another one by now, the line keeps the rate that was really paid.
        // extra.fix = what the bill screen has to know about the wrong bill until this one is saved.
        fix: function (b, products, codes) {
            var r = KK.round, stock = {}, iso = function (d) { return d ? d.split('/').reverse().join('-') : ''; };
            products.forEach(function (p) { stock[p.id] = p; });
            var code = (b.offer_code && codes.filter(function (c) { return c.code === b.offer_code; })[0]) || null;
            var dated = b.include_dates !== false && b.items.some(function (i) { return i.mfg_date || i.exp_date; }), own = b.discount_amount || 0;
            var items = b.items.map(function (i) {
                var p = stock[i.product_id], loose = !!i.weight, q = r(i.weight || i.quantity, 3), less = i.offer_off || 0, rate = i.unit_price, price = i.total_price;
                own -= less;
                var same = !!p && Math.abs(p.sell_price - rate) < 0.005 && (less && i.offer_code ? !!code && String(code.product_id) === String(i.product_id)
                    : Math.abs(r(price * (p.offer_percent || 0) / 100) - less) < 0.02);
                if (!same && less) { price = r(price - less); rate = r(price / q); }
                return { product_id: p ? p.id : null, name: p ? p.name : i.item_name, quantity: q, unit: i.unit === 'ltr' ? 'Ltr' : loose ? 'Kg' : 'Piece', unit_price: rate, price: price, custom: !p,
                         own_rate: !!p && !same, own_total: !!p && Math.abs(r(rate * q) - price) > 0.004, dates: dated && p ? { mfg: iso(i.mfg_date), exp: iso(i.exp_date) } : null };
            });
            var whole = code && !code.product_id ? b.offer_off || 0 : 0;
            own = r(own - whole);
            // How it was paid, without what was given back since.
            var cash = b.cash_amount, upi = b.online_amount, credit = b.credit_amount;
            b.returns.forEach(function (x) { if (x.mode === 'cash') cash -= x.amount; else if (x.mode === 'upi') upi -= x.amount; });
            if (cash < 0) { upi += cash; cash = 0; } if (upi < 0) { cash += upi; upi = 0; }
            var ways = [cash, upi, credit].map(function (v) { return v > 0.004; });
            var mode = ways[0] + ways[1] + ways[2] > 1 ? 'split' : ways[2] ? 'credit' : ways[1] ? 'online' : 'cash';
            var rates = b.items.map(function (i) { return i.gst_rate; }), one = rates.every(function (v) { return v === rates[0]; });
            var extra = { mode: mode, 'd-code': code ? b.offer_code : '', 'd-rs': own > 0.004 ? String(own) : '',
                          's-cash': mode === 'split' && ways[0] ? String(r(cash)) : '', 's-online': mode === 'split' && ways[1] ? String(r(upi)) : '',
                          's-credit': mode === 'split' && ways[2] ? String(r(credit)) : '', rest: ways[2] ? 's-credit' : 's-online',
                          fix: { no: b.bill_number, total: b.total_amount, at: b.created_at, customer: b.customer_id, credit: credit, by: b.generated_by || 'Owner', role: b.by_role || null, dates: dated,
                                 gst: b.tax_amount ? b.tax_inclusive ? 'in' : 'out' : '', ro: Math.abs(b.total_amount - Math.round(b.total_amount)) < 0.004 } };
            if (b.tax_amount) extra['g-pct'] = one && rates[0] != null ? String(rates[0]) : '';
            this.part('customer', b.customer_id ? { id: b.customer_id, name: b.customer_name, phone: b.customer_phone, balance: 0 } : b.customer_name && b.customer_name !== 'Walk-in Customer' ? { id: null, name: b.customer_name } : null);
            this.part('extra', extra);
            this.write(items);  // last: an open bill screen reads all of it now
        },
        badge: function () {
            var b = document.getElementById('kk-cart-badge'), n = load(KEY).length + load(QUEUE).length;
            if (b) { b.hidden = !n; b.textContent = n > 99 ? '99+' : String(n); }
        }
    };
    window.KKNav = { refreshBadge: KKCart.badge };
    document.addEventListener('DOMContentLoaded', KKCart.badge);
    window.addEventListener('storage', KKCart.badge);
    window.addEventListener('pageshow', KKCart.badge);
    // Another shop signed in on this phone: its bill must not start with the
    // goods of the previous shop.
    KK.me.then(function (st) {
        if (!st.shop_id) return;
        var was = localStorage.getItem(SHOP);
        localStorage.setItem(SHOP, String(st.shop_id));
        if (was && was !== String(st.shop_id)) { var had = KKCart.read().length; KKCart.clear(); if (had && /^\/cart/.test(location.pathname)) location.reload(); }
    }).catch(function () {});

    // ---------------------------------------------------------- quantity form
    // Shared by "add to bill" and "change line": pieces, or weight / rupees.
    // options: loose, ltr, rate, offer, quantity, amount
    window.KKQuantity = function (box, o, changed) {
        var u = o.ltr ? 'L' : 'kg', small = o.ltr ? 'ml' : 'g', by = 'qty', byMoney = false;
        box.innerHTML = (o.loose ? '<div class="seg" data-by><button type="button" data-by="qty" aria-pressed="true">' + KK.t(o.ltr ? 'Litre' : 'Kilo (kg)') + '</button>' +
                '<button type="button" data-by="small" aria-pressed="false">' + KK.t(o.ltr ? 'ml' : 'Gram') + '</button>' +
                '<button type="button" data-by="money" aria-pressed="false">' + KK.t('By rupees') + '</button></div>' : '') +
            '<div data-q><label for="kkq">' + KK.t('Quantity') + (o.loose ? ' (<span data-raw data-u>' + u + '</span>)' : '') + '</label>' +
            '<div class="step"><button type="button" data-d="-1" aria-label="' + KK.t('Less') + '">−</button><input id="kkq" inputmode="decimal" autocomplete="off" value="' + (o.quantity || 1) + '" data-focus>' +
            '<button type="button" data-d="1" aria-label="' + KK.t('More') + '">+</button></div>' +
            (o.loose ? '<div class="chips wrap" style="margin-top:10px">' + [0.1, 0.25, 0.5, 1, 2, 5].map(function (v) {
                return '<button type="button" data-v="' + v + '">' + (v < 1 ? v * 1000 + ' ' + small : v + ' ' + u) + '</button>'; }).join('') + '</div>' : '') + '</div>' +
            '<div data-m hidden><label for="kkm">' + KK.t('For how many rupees?') + '</label><input id="kkm" class="amt" inputmode="decimal" autocomplete="off" placeholder="₹">' +
            '<div class="chips wrap" style="margin-top:10px">' + [10, 20, 50, 100].map(function (v) { return '<button type="button" data-rs="' + v + '">₹' + v + '</button>'; }).join('') + '</div></div>' +
            '<div class="big"><span data-raw data-get></span><span data-raw data-sum></span></div>';
        var q = box.querySelector('#kkq'), m = box.querySelector('#kkm'), state = { quantity: 0, amount: null };
        state.rate = o.rate; state.offer = o.offer || 0;
        state.refresh = function () {
            // In rupees: what the customer pays, so an offer gives more goods.
            var pay = (100 - state.offer) / 100;
            if (byMoney) { state.amount = KK.round((KK.num(m.value) || 0) / pay); state.quantity = state.rate > 0 ? KK.round(state.amount / state.rate, 3) : 0; }
            else { state.quantity = KK.round((KK.num(q.value) || 0) / (by === 'small' ? 1000 : 1), 3); state.amount = null; }
            var sum = state.amount == null ? state.quantity * state.rate : state.amount;
            box.querySelector('[data-get]').textContent = KK.qty(state.quantity, o.loose ? u : '') + (state.offer ? ' · ' + KK.t('offer') + ' ' + state.offer + '%' : '');
            box.querySelector('[data-sum]').textContent = KK.inr(sum * pay);
            if (changed) changed(state);
        };
        // kg <-> gram: the typed weight stays the same, only written differently.
        function unit(v) {
            var kilos = state.quantity; by = v; byMoney = v === 'money';
            box.querySelector('[data-q]').hidden = byMoney; box.querySelector('[data-m]').hidden = !byMoney;
            if (!byMoney) { box.querySelector('[data-u]').textContent = v === 'small' ? small : u; if (kilos > 0) q.value = v === 'small' ? KK.round(kilos * 1000, 0) : kilos; }
            state.refresh();
        }
        var seg = o.loose && KK.segment(box.querySelector('[data-by]'), 'by', function (v) { unit(v); var x = byMoney ? m : q; x.focus(); x.select(); });
        box.addEventListener('click', function (e) {
            var b = e.target.closest('button'); if (!b) return;
            var step = !o.loose ? 1 : by === 'small' ? 50 : 0.25;
            if (b.dataset.d) q.value = Math.max(!o.loose ? 1 : by === 'small' ? 10 : 0.05, KK.round((KK.num(q.value) || 0) + step * b.dataset.d, 3));
            else if (b.dataset.v) {  // "250 g" shows as 250 gram, "2 kg" as 2 kilo
                state.quantity = Number(b.dataset.v); var want = b.dataset.v < 1 ? 'small' : 'qty';
                if (want !== by) { seg.set(want); unit(want); } else q.value = want === 'small' ? b.dataset.v * 1000 : b.dataset.v;
            } else if (b.dataset.rs) m.value = b.dataset.rs; else return;
            state.refresh();
        });
        q.addEventListener('input', state.refresh); m.addEventListener('input', state.refresh);
        state.refresh();
        if (o.loose && o.amount) { seg.set('money'); m.value = KK.round(o.amount * (100 - state.offer) / 100); unit('money'); }
        else if (o.loose && o.quantity && o.quantity < 1) { seg.set('small'); unit('small'); }
        return state;
    };

    // ---------------------------------------------------------- add to bill
    window.KKSell = function (p, options) {
        options = options || {};
        var loose = !!p.is_weight_based, unit = loose ? (p.measure === 'ltr' ? 'L' : 'kg') : '', left = p.stock_quantity || 0;
        var w = KK.sheet('<form><div class="head">' + KK.pic(p, 'mid') + '<div><h3 data-raw>' + KK.esc(p.name) + '</h3><p class="muted" data-raw>' + KK.price(p) + ' · ' +
            KK.t('Stock') + ': ' + KK.qty(left, unit) + '</p></div></div>' +
            (p.is_expired ? '<p class="note bad">' + KK.t('Expired on') + ' ' + KK.esc(p.expiry_date) + '</p>' : '') +
            (p.offer_percent ? '<p class="note" style="margin-bottom:0">' + KK.icon('percent') + ' ' + KK.t('Offer is on: {n}% off', { n: p.offer_percent }) + '</p>' : '') +
            (left <= 0 ? '<p class="note warn">' + KK.t('Stock shows 0. You can still sell it.') + '</p>' : '') +
            '<div data-form style="margin-top:12px"></div><p class="err" role="alert"></p>' +
            (options.scanned ? '<button type="submit" class="btn" data-next>' + KK.icon('scan') + KK.t('Add and scan next') + '</button><button type="submit" class="btn line-b" data-add>' + KK.t('Add and see bill') + '</button>'
                             : '<button type="submit" class="btn" data-add>' + KK.icon('plus') + KK.t('Add to bill') + '</button>') +
            (options.links === false ? '' : '<div class="two"><a class="btn sec" href="/product-details?id=' + p.id + '">' + KK.t('See item') + '</a><a class="btn sec" href="/refill-stock?id=' + p.id + '">' + KK.t('Stock came') + '</a></div>') + '</form>');
        var sale = KKQuantity(w.q('[data-form]'), { loose: loose, ltr: p.measure === 'ltr', rate: p.sell_price, offer: p.offer_percent }), next = false;
        w.addEventListener('click', function (e) { if (e.target.closest('[type=submit]')) next = !!e.target.closest('[data-next]'); }, true);
        KK.submit(w.q('form'), function () {
            KK.need(sale.quantity > 0, 'Enter the quantity.');
            var line = KKCart.add(p, sale.quantity, sale.amount);
            w.close();
            // On the bill itself the new line is the answer; a message would only cover the search box.
            if (next || !options.done) KK.toast(KK.t('{name} added to the bill', { name: p.name }), 'ok');
            if (next) KKScan.open(); else if (options.done) options.done(line); else if (options.scanned) KK.go('/cart');
        });
    };
})();
