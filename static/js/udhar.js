/*
 * Kirana Konnect - udhar actions used on Home, Bill and Udhar screens:
 *   KKUdhar.pick(title, options)   choose or add a customer -> Promise(customer or null)
 *   KKUdhar.give(customer, done)   write udhar        (asks for the customer when null, and the first time: of today or from the copy?)
 *   KKUdhar.take(customer, done)   money received
 *   KKUdhar.old(customer, done)    udhar from the paper copy
 *   KKUdhar.edit(customer, done)   correct name / number, or delete
 *   KKUdhar.add(typed, true)       new customer who wants offers: the number is needed
 *   KKUdhar.join(customer, other)  written down twice: one account from now on
 */
(function () {
    'use strict';
    var t = KK.t, esc = KK.esc;

    function balanceText(b) { return b > 0.004 ? '<span class="out">' + KK.inr(b) + '</span>' : b < -0.004 ? '<span class="in">' + t('Advance') + ' ' + KK.inr(-b) + '</span>' : '<span class="muted">₹0</span>'; }
    function rowHtml(c, attr) {
        return '<button type="button" class="it" data-id="' + c.id + '"' + (attr || '') + '><span class="pic" data-raw>' + esc((c.name || '?').trim().charAt(0).toUpperCase()) + '</span>' +
            '<span class="mid" data-raw><span class="t">' + esc(c.name) + '</span><span class="muted">' + esc(c.phone || c.address || t('No mobile number')) + '</span></span><span class="end" data-raw>' + balanceText(c.balance || 0) + '</span></button>';
    }
    function cleanPhone(v) {
        var d = String(v || '').replace(/[०-९]/g, function (x) { return '०१२३४५६७८९'.indexOf(x); }).replace(/\D/g, '');
        if (d.length === 12 && d.indexOf('91') === 0) d = d.slice(2); else if (d.length === 11 && d[0] === '0') d = d.slice(1);
        return d;
    }

    // Somebody with this name is in the list: the same person, or another one? -> 'same', 'other' or null (closed)
    function samePerson(title, who, phone) {
        return new Promise(function (resolve) {
            var w = KK.sheet('<h3 data-raw>' + esc(title) + '</h3><p style="margin-top:6px">' + t('Is it the same person?') + '</p><div class="list" style="margin:10px 0 0">' + rowHtml(who) + '</div>' +
                '<button type="button" class="btn" data-same>' + t('Yes, same person') + '</button>' + (phone ? '<p class="hint" style="text-align:center" data-raw>' + esc(t('The number {phone} is saved with this name.', { phone: phone })) + '</p>' : '') +
                '<button type="button" class="btn line-b" data-other>' + t('No, this is somebody else') + '</button>', { onClose: function (v) { resolve(v || null); } });
            w.q('[data-same]').onclick = w.q('[data-id]').onclick = function () { w.close('same'); };
            w.q('[data-other]').onclick = function () { w.close('other'); };
        });
    }
    // The number typed for somebody who had none. Without internet the udhar goes on, the number has to wait.
    function addNumber(who, phone, typed) {
        function later() { KK.toast('No internet: the number was not saved. Write it again later.', 'error'); return who; }
        if (KK.offline.isNew(who.id)) return Promise.resolve(later());
        return KK.api('/api/customers/' + who.id, 'PUT', { name: who.name, phone: phone, address: who.address || typed.address, offers: !!who.offers || typed.offers }, 12000).catch(function (e) { if (e.offline) return later(); throw e; });
    }

    // Written down twice: `other` becomes a part of c. -> the customer, 'other' (somebody else after all) or null
    function join(c, other, o) {
        o = o || {};
        // What still waits on this phone is a part of the two sums.
        return KK.offline.sync().then(function () { return Promise.all([KK.api('/api/customer/' + c.id), KK.api('/api/customer/' + other.id)]); }).then(function (two) {
            var a = two[0], b = two[1], sum = KK.round((a.balance || 0) + (b.balance || 0)), names = a.name !== b.name, phones = a.phone && b.phone && a.phone !== b.phone;
            if (a.id === b.id) return a;
            function choice(title, key, x, y, second) {
                return '<span class="lbl">' + t(title) + '</span><div class="seg" data-raw data-' + key + 's><button type="button" data-' + key + '="this" aria-pressed="' + !second + '">' + esc(x) + '</button><button type="button" data-' + key + '="other" aria-pressed="' + !!second + '">' + esc(y) + '</button></div>';
            }
            return new Promise(function (resolve) {
                var w = KK.sheet('<form><h3>' + t('Are both the same person?') + '</h3><div class="list" style="margin:10px 0 0;pointer-events:none">' + rowHtml(a, ' tabindex="-1"') + rowHtml(b, ' tabindex="-1"') + '</div>' +
                    '<p class="note" style="margin-top:10px" data-raw>' + esc(t(sum < -0.004 ? 'Together: {amount} advance' : 'Together: {amount} udhar', { amount: KK.inr(Math.abs(sum)) })) + '</p>' +
                    (names ? choice('Which name stays?', 'n', a.name, b.name) : '') + (phones ? choice('Which number stays?', 'p', a.phone, b.phone, o.phone) : '') +
                    '<p class="err" role="alert"></p><button type="submit" class="btn">' + t('Yes, make it one') + '</button><p class="hint" style="text-align:center">' + t('Was it a mistake? You can separate them again on the page of this customer.') + '</p>' +
                    (o.asks ? '<button type="button" class="btn line-b" data-other>' + t('No, this is somebody else') + '</button>' : '') + '</form>', { onClose: function (v) { resolve(v || null); } });
                var name = names && KK.segment(w.q('[data-ns]'), 'n'), phone = phones && KK.segment(w.q('[data-ps]'), 'p');
                if (o.asks) w.q('[data-other]').onclick = function () { w.close('other'); };
                KK.submit(w.q('form'), function () {
                    return KK.api('/api/customers/' + a.id + '/join', 'POST', { other_id: b.id, name_of: name && name(), phone_of: phone && phone() }).then(function (saved) {
                        w.close(saved); KK.toast(t('{name}: both are one account now.', { name: saved.name }), 'ok');
                    });
                });
            });
        });
    }

    // One form for a new and for an existing customer.
    function form(c, typed, wants) {
        return new Promise(function (resolve) {
            var key = KK.key(), isPhone = /^\d{4,}$/.test(cleanPhone(typed)) && !/[a-z\u0900-\u097f]/i.test(typed || '');
            var w = KK.sheet('<form><h3>' + t(c ? 'Change customer' : 'New customer') + '</h3>' +
                '<label for="cu-name">' + t('Name') + '</label><input id="cu-name" maxlength="100" autocomplete="off" value="' + esc(c ? c.name : isPhone ? '' : typed || '') + '" data-focus>' +
                '<label for="cu-phone">' + t('Mobile number') + (wants ? '' : ' <span class="muted">' + t('(optional)') + '</span>') + '</label><input id="cu-phone" type="tel" inputmode="numeric" maxlength="16" autocomplete="off" value="' + esc(c ? c.phone : isPhone ? cleanPhone(typed) : '') + '">' +
                '<p class="hint">' + t('Needed for WhatsApp reminders and calls.') + '</p>' +
                '<label for="cu-addr">' + t('Address or sign') + ' <span class="muted">' + t('(optional)') + '</span></label><input id="cu-addr" maxlength="300" autocomplete="off" value="' + esc(c ? c.address : '') + '" placeholder="' + t('e.g. behind the temple') + '">' +
                '<label class="tick"><input type="checkbox" id="cu-offers"' + (wants || (c && c.offers) ? ' checked' : '') + '> <span>' + t('Said yes to offers on WhatsApp') + '</span></label>' +
                '<p class="err" role="alert"></p><button type="submit" class="btn">' + t('Save') + '</button>' +
                (c && !KK.offline.isNew(c.id) ? '<button type="button" class="btn line-b" data-twice hidden>' + KK.icon('team') + t('Written twice? Make it one') + '</button>' : '') +
                (c ? '<button type="button" class="btn redtext" data-del>' + t('Delete customer') + '</button>' : '') + '</form>', { onClose: function (v) { resolve(v || null); } });
            function send(extra) {
                var body = Object.assign({ name: w.q('#cu-name').value.trim(), phone: cleanPhone(w.q('#cu-phone').value), address: w.q('#cu-addr').value.trim(), offers: w.q('#cu-offers').checked }, extra);
                if (c) return KK.api('/api/customers/' + c.id, 'PUT', body);
                body.client_key = key;
                return KK.api('/api/customers', 'POST', body, 12000).catch(function (e) { if (e.offline) return KK.offline.addCustomer(body); throw e; });
            }
            KK.submit(w.q('form'), function () {
                KK.need(w.q('#cu-name').value.trim(), 'Enter the customer name');
                var ph = cleanPhone(w.q('#cu-phone').value);
                KK.need(!ph || /^[6-9]\d{9}$/.test(ph), 'Enter a valid 10-digit mobile number');
                KK.need(ph || !w.q('#cu-offers').checked, 'Offers on WhatsApp need the mobile number.');
                return send().catch(function (e) {
                    var d = e.data || {};
                    if (!d.existing_id || (c && staff)) throw e;
                    // Changed to the name or number of somebody who is in the list: the same person, twice?
                    if (c) return join(c, d.existing, { phone: true, asks: d.same_name }).then(function (say) {
                        if (say === 'other') return send({ allow_same_name: true });
                        if (!say) throw new Error(e.message);
                        return say;
                    });
                    if (!d.same_name) return KK.ask(e.message, 'Use that customer?', 'Yes, use it').then(function (yes) { if (!yes) throw new Error(e.message); return KK.api('/api/customer/' + d.existing_id); });
                    return samePerson(e.message, d.existing, ph).then(function (say) {
                        if (say === 'other') return send({ allow_same_name: true });
                        return say && (ph ? addNumber(d.existing, ph, { address: w.q('#cu-addr').value.trim(), offers: w.q('#cu-offers').checked }) : KK.api('/api/customer/' + d.existing_id));
                    });
                }).then(function (saved) { if (saved) w.close(saved); });
            });
            var staff = true, twice = w.q('[data-twice]');
            KK.me.then(function (me) { staff = !!me.staff_mode; if (twice) twice.hidden = staff; }).catch(function () {});
            if (twice) twice.onclick = function () {
                pick('Who is the same person?', { not: c.id, typed: c.name.split(' ')[0] }).then(function (other) { return other && join(c, other); })
                    .then(function (saved) { if (saved) w.close(saved); }).catch(function (e) { KK.toast(e.message, 'error'); });
            };
            if (c) w.q('[data-del]').onclick = function () {
                KK.ask(t('Delete {name}?', { name: c.name }), 'Only possible when there is no bill or udhar entry.', 'Delete', true).then(function (yes) {
                    if (yes) KK.api('/api/customers/' + c.id, 'DELETE').then(function () { w.close({ deleted: true }); }).catch(function (e) { KK.toast(e.message, 'error'); });
                });
            };
        });
    }

    function pick(title, options) {
        options = options || {};
        return new Promise(function (resolve) {
            var w = KK.sheet('<h3>' + t(title || 'Which customer?') + '</h3><div class="with" style="margin-top:12px">' + KK.icon('search') +
                '<input type="search" autocomplete="off" placeholder="' + t('Name or mobile number') + '" aria-label="' + t('Search customer') + '" data-focus></div>' +
                '<div data-new style="margin-top:10px"></div><div class="list" data-list style="margin:10px 0 0;min-height:120px"></div>', { onClose: function (v) { resolve(v || null); } });
            var input = w.q('input'), list = w.q('[data-list]'), all = [], loaded = false, hint = options.typed || '';
            function paint(rows) {
                var q = input.value.trim();
                if (!options.not) w.q('[data-new]').innerHTML = '<button type="button" class="btn line-b" data-add style="margin:0">' + KK.icon('plus') + '<span data-raw>' + (q ? esc(t('Add "{name}" as new customer', { name: q })) : t('New customer')) + '</span></button>' +
                    (options.typedName && q && !/^\d+$/.test(q) ? '<button type="button" class="btn sec" data-only><span data-raw>' + esc(t('Only write "{name}" on the bill', { name: q })) + '</span></button>' : '');
                list.innerHTML = rows.map(function (c) { return rowHtml(c); }).join('') || '<p class="empty">' + t(q ? 'Nobody with this name' : 'No customers yet') + '</p>';
                list._rows = rows;
            }
            function search() {
                var q = input.value.trim();
                if (loaded) paint((q ? KK.search(q, all, KK.search.person) : all).slice(0, 30));
            }
            paint([]); list.innerHTML = '<div class="sk" style="margin:10px"></div><div class="sk" style="margin:10px"></div>';
            // Those who took udhar last come first: they are the regular ones.
            KK.live('/api/customers/with-balance?all=1', function (d) { all = d.customers.sort(function (a, b) { return (b.last_credit_at || '') > (a.last_credit_at || '') ? 1 : (b.last_credit_at || '') < (a.last_credit_at || '') ? -1 : 0; }); if (options.not) all = all.filter(function (x) { return x.id !== options.not && !KK.offline.isNew(x.id); });
                if (hint && KK.search(hint, all, KK.search.person).length) { input.value = hint; hint = ''; }
                loaded = true; search(); }, function (e) { list.innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; });
            input.addEventListener('input', function () { hint = ''; search(); });
            w.addEventListener('click', function (e) {
                var b = e.target.closest('button'); if (!b) return;
                if (b.dataset.id) w.close((list._rows || []).filter(function (c) { return String(c.id) === b.dataset.id; })[0]);
                else if ('add' in b.dataset) form(null, input.value.trim()).then(function (c) { if (c) w.close(c); });
                else if ('only' in b.dataset) w.close({ id: null, name: input.value.trim() });
            });
        });
    }

    function result(title, c, saved, message) {
        var balance = saved.balance;
        KK.me.then(function (st) {
            var w = KK.sheet('<h3>' + KK.icon('check') + ' <span data-raw>' + esc(title) + '</span></h3><p style="margin-top:8px;font-size:18px" data-raw>' + esc(c.name) + ' · ' + t(balance < 0 ? 'Advance' : 'Udhar now') + ': <b>' + KK.inr(Math.abs(balance)) + '</b></p>' +
                (saved.waiting ? '<p class="note warn">' + t('No internet: kept on this phone. It is sent by itself later.') + '</p>' : '') +
                '<button type="button" class="btn wa" data-wa>' + KK.icon('whatsapp') + t('Send on WhatsApp') + '</button><button type="button" class="btn sec" data-close>' + t('Done') + '</button>');
            w.q('[data-wa]').onclick = function () { KK.whatsapp(c.phone, message(st)); };
        });
    }
    var LINE = function (st, c, first, balance) {
        return (st.shop_name || '') + '\nNamaste ' + c.name + ' ji 🙏\n' + first + '\n' + (balance < 0 ? 'Aapka advance: ' + KK.inr(-balance) : 'Kul baaki: ' + KK.inr(balance)) +
            (balance > 0 && st.upi_id ? '\nUPI: ' + st.upi_id : '') + '\nDhanyavaad!';
    };
    function amountSheet(title, c, extra, button, cls) {
        return KK.sheet('<form><h3>' + t(title) + '</h3><p style="margin-top:4px" data-raw><b>' + esc(c.name) + '</b> · ' + t('Udhar now') + ': ' + balanceText(c.balance || 0) + '</p>' +
            '<label for="ua">' + t('How much? (₹)') + '</label><input id="ua" class="amt" inputmode="decimal" autocomplete="off" placeholder="₹" data-focus>' + extra +
            '<p class="err" role="alert"></p><button type="submit" class="btn ' + (cls || '') + '">' + t(button) + '</button></form>');
    }
    // Wraps an action so that it asks for the customer first when none is given.
    function withCustomer(title, act) {
        return function (c, done) {
            if (c) act(c, done || function () {}); else pick(title).then(function (x) { if (x) act(x, done || function () {}); });
        };
    }
    // Somebody's first udhar is often an old sum from the paper copy. Only what was taken today is a sale of today.
    function isFirst(c) { return 'first' in c ? c.first : !c.balance && !c.last_credit_at && !c.last_payment_at; }
    function whichUdhar(c) {  // -> 'today', 'old' or null (closed)
        function row(key, pic, title, text) { return '<button type="button" class="it" data-when="' + key + '"><span class="pic ' + (key === 'old' ? 'a' : 'r') + '">' + KK.icon(pic) + '</span><span class="mid"><span class="t">' + title + '</span><span class="muted">' + text + '</span></span>' + KK.icon('right') + '</button>'; }
        return new Promise(function (resolve) {
            var w = KK.sheet('<h3>' + t('Which udhar is this?') + '</h3><p style="margin-top:4px" data-raw><b>' + esc(c.name) + '</b></p><div class="list" style="margin:10px 0 0">' +
                row('today', 'basket', t('Took goods today'), t('Counts in today\'s sales')) + row('old', 'udhar', t('Old udhar from your copy'), t('Does not count in today\'s sales')) + '</div>', { onClose: function (v) { resolve(v || null); } });
            w.addEventListener('click', function (e) { var b = e.target.closest('[data-when]'); if (b) w.close(b.dataset.when); });
        });
    }
    var give = withCustomer('Who is taking udhar?', function (c, done) {
        if (!isFirst(c)) return today(c, done);
        whichUdhar(c).then(function (when) { if (when) (when === 'old' ? old : today)(c, done); });
    });
    function today(c, done) {
        var w = amountSheet('Write udhar', c, '<label for="un">' + t('What did they take?') + ' <span class="muted">' + t('(optional)') + '</span></label><input id="un" maxlength="100" autocomplete="off" placeholder="' + t('e.g. milk, bread') + '">', 'Save udhar', 'red'), key = KK.key(), staff = [];
        KK.live('/api/staff', function (d) { staff = d.staff; }, function () {});
        KK.submit(w.q('form'), function () {
            var amount = KK.num(w.q('#ua').value), note = w.q('#un').value.trim();
            KK.need(amount > 0, 'Enter the udhar amount');
            return KK.me.then(function (me) {
                var people = KK.maker.list(staff, me), who = KK.maker.now(people);
                return who || KK.maker.ask(people, me).then(function (p) { if (p) KK.maker.choose(p.name); return p; });
            }).then(function (who) {
                return who && KK.offline.save('udhar', '/api/udhar', { customer_id: c.id, amount: amount, note: note, client_key: key, generated_by: who.name, by_role: who.role || null }, c);
            }).then(function (d) {
                if (!d) return;  // nobody was chosen: the sheet stays as it is
                w.close(); done();
                result(t('Udhar saved') + ': ' + KK.inr(amount), c, d, function (st) { return LINE(st, c, 'Aaj ka udhar: ' + KK.inr(amount) + (note ? ' (' + note + ')' : ''), d.balance); });
            });
        });
    }
    var take = withCustomer('Who is paying?', function (c, done) {
        var w = amountSheet('Money received', c, (c.balance > 0 ? '<div class="chips wrap" style="margin-top:8px"><button type="button" data-all>' + t('Full amount') + ' <span data-raw>&nbsp;' + KK.inr(c.balance) + '</span></button></div>' : '') +
            '<span class="lbl">' + t('How was it paid?') + '</span><div class="seg" data-mode><button type="button" data-m="cash" aria-pressed="true">' + t('Cash') + '</button><button type="button" data-m="online" aria-pressed="false">UPI</button></div>', 'Save money received'), key = KK.key();
        var mode = KK.segment(w.q('[data-mode]'), 'm'), all = w.q('[data-all]');
        if (all) all.onclick = function () { w.q('#ua').value = KK.round(c.balance); };
        KK.submit(w.q('form'), function () {
            var amount = KK.num(w.q('#ua').value);
            KK.need(amount > 0, 'Enter the amount received');
            var body = { customer_id: c.id, amount: amount, payment_mode: mode(), client_key: key };
            return KK.offline.save('pay', '/api/payments', body, c).catch(function (e) {
                var d = e.data || {};
                if (!d.needs_confirm) throw e;
                return KK.ask('This is more than the udhar', t('Udhar is {balance}, you typed {amount}. Save {advance} as advance?', { balance: KK.inr(Math.max(d.balance, 0)), amount: KK.inr(amount), advance: KK.inr(d.advance) }), 'Save as advance')
                    .then(function (yes) { return yes ? KK.offline.save('pay', '/api/payments', Object.assign(body, { allow_advance: true }), c) : null; });
            }).then(function (d) {
                if (!d) return;
                w.close(); done();
                result(t('Money received') + ': ' + KK.inr(amount), c, d, function (st) { return LINE(st, c, 'Aapse ' + KK.inr(amount) + ' mile.', d.balance); });
            });
        });
    });
    var old = withCustomer('Whose old udhar?', function (c, done) {
        var w = amountSheet('Old udhar from your copy', c, '<p class="hint">' + t('This is added to the udhar but not to today\'s sales.') + '</p><label for="un">' + t('Note') + ' <span class="muted">' + t('(optional)') + '</span></label><input id="un" maxlength="200" autocomplete="off" placeholder="' + t('e.g. up to Diwali') + '">', 'Save old udhar'), key = KK.key();
        KK.submit(w.q('form'), function () {
            var amount = KK.num(w.q('#ua').value);
            KK.need(amount > 0, 'Enter the udhar amount');
            return KK.offline.save('old', '/api/udhar/old', { customer_id: c.id, amount: amount, note: w.q('#un').value.trim(), client_key: key }, c).then(function (d) { w.close(); done(); KK.toast(d.waiting ? 'No internet: kept on this phone. It is sent by itself later.' : 'Old udhar saved.', 'ok'); });
        });
    });

    window.KKUdhar = { pick: pick, give: give, take: take, old: old, row: rowHtml, balance: balanceText,
        add: function (typed, wants) { return form(null, typed, wants); }, edit: function (c) { return form(c); }, join: join };
})();
