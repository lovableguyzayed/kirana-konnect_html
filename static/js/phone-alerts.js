/*
 * Kirana Konnect - messages in the phone's notification bar.
 *
 * Only our Android app can do this (mobile/kk-native, Alerts.java): it keeps a
 * plan of the next days and shows every message at its time, also when the app
 * is closed and without internet. The plan has two parts:
 *   - what the server knows: goods, udhar, sales (phone_alerts.py). The app
 *     fetches it by itself.
 *   - what only this phone knows: entries that wait here, no internet, no backup
 *     for a week. That is planned in this file, again after every change.
 *
 *   KK.alerts.state()    'none' (not our app, or an old one) | 'ask' | 'on' | 'off' (refused)
 *   KK.alerts.enable(done)  asks the phone for permission, then done(state)
 *   KK.alerts.plan(true)    now, and with the newest plan of the server
 */
(function () {
    'use strict';
    var t = KK.t, app = window.KKNative && KKNative.alertsSet ? KKNative : null, HOUR = 36e5, DAY = 864e5;
    var AWAY = [9, 12, 15, 18, 21], NONET = [10, 14, 18], NIGHT = [21], WEEK = 7;  // hours of the day
    var timer = null, after = null;
    var MAY_OPEN = /^\/(dashboard|low-stock|refill-stock|expiry-alert|pending-credits|sales-report|profile)([?#][\w=&#-]*)?$/;

    function state() { try { return app ? app.alertsState() : 'none'; } catch (e) { return 'none'; } }

    // Every day at these hours, from today on, but not before `from`.
    function times(hours, days, from) {
        var out = [];
        for (var i = 0; i <= days; i++) hours.forEach(function (h) {
            var d = new Date(); d.setDate(d.getDate() + i); d.setHours(h, 0, 0, 0);
            if (d.getTime() >= from) out.push(d.getTime());
        });
        return out;
    }
    // need: 'off' = only while the phone has no internet, 'on' = only while it has.
    // when: 'back' = as soon as the internet is back. stale: only when the server
    // was not reached for so long.
    function own(me, waiting, now) {
        var list = [], n = waiting.length, count = n === 1 ? t('1 entry') : t('{n} entries', { n: n });
        function add(id, at, more) { list.push(Object.assign({ id: id + '-' + at, at: at, kind: 'net', group: 'safe', lines: [], link: '/dashboard' }, more)); }
        if (n) {
            var back = { title: t('{count} not sent yet', { count: count }), text: t('The internet is here. Tap to open the app, then they go to the server by themselves.') };
            times(AWAY, 3, now + HOUR).forEach(function (at) {
                add('wait', at, { need: 'off', title: t('No internet: {count} only on this phone', { count: count }), text: t('Turn on mobile data and open the app. Then they go to the server by themselves.') });
                add('left', at, Object.assign({ need: 'on' }, back));
            });
            add('back-' + n, waiting[0].at, Object.assign({ when: 'back' }, back));  // once for these entries
        } else times(NONET, WEEK, now + HOUR).forEach(function (at) {
            add('nonet', at, { need: 'off', stale: 3 * HOUR, title: t('No internet'), text: t('The app still works: bills and udhar stay on this phone. Tap to save your backup.'), link: '/profile#backup' });
        });
        if (!me.staff_mode && !me.demo) {
            var sent = KK.copies.sentAt(me);
            times(NIGHT, WEEK, Math.max(now, sent + WEEK * DAY - HOUR)).forEach(function (at) {
                add('backup', at, { kind: 'backup', title: t('No backup sent for {n} days', { n: Math.max(WEEK, Math.floor((at - sent) / DAY)) }), text: t('A lost phone must not lose your accounts. Tap to download it or send it to Drive or WhatsApp.'), link: '/profile#backup' });
            });
        }
        return list;
    }
    function plan(newest) {
        if (!app) return Promise.resolve();
        clearTimeout(timer);
        return KK.me.then(function (me) {
            if (!me.authenticated) return;
            return KK.offline.waiting().then(function (w) {
                app.alertsSet(JSON.stringify({ origin: location.origin, lang: KK.lang(), shop: me.shop_id, newest: !!newest, local: own(me, w, Date.now()),
                    done: (w.length ? [] : ['net']).concat(Date.now() - KK.copies.sentAt(me) < WEEK * DAY - HOUR ? ['backup'] : []) }));  // settled: such a message goes away
            });
        }).catch(function () {});
    }
    function soon() { clearTimeout(timer); timer = setTimeout(plan, 400); }

    function enable(done) {
        after = done || null;
        var s = 'none'; try { s = app.alertsAsk(); } catch (e) {}
        if (s === 'on') answer();  // else the app calls answer(), or the person comes back from the phone's settings
    }
    function answer() {
        var s = state(), done = after; after = null;
        if (s === 'on') { plan(true); test(); KK.toast('Done. Messages now come to the bar on top of your phone.', 'ok'); }
        if (done) done(s);
    }
    function test() {
        try { app.alertsTest(JSON.stringify({ id: 'test', kind: 'test', group: 'safe', lines: [], link: '/dashboard', title: t('Phone messages are on'), text: t('Udhar, expiry, low stock and sales will show here, also when the app is closed.') })); } catch (e) {}
    }
    // A message was tapped: its screen. The app keeps the address until a screen asks.
    function open() {
        if (!app || !document.querySelector('.screen .top')) return;
        var to = ''; try { to = app.alertsOpen(); } catch (e) {}
        if (to && MAY_OPEN.test(to)) KK.go(to);
    }

    KK.alerts = {
        state: state, enable: enable, answer: answer, test: test, open: open, plan: plan, own: own,
        // Home asks once, and after "Not now" again in two weeks.
        offer: function () { try { return state() === 'ask' && Date.now() - Number(localStorage.getItem('kk_alerts_later') || 0) > 14 * DAY; } catch (e) { return false; } },
        later: function () { try { localStorage.setItem('kk_alerts_later', Date.now()); } catch (e) {} }
    };
    if (!app) return;
    if (/^\/(login|signin|signup)$/.test(location.pathname)) { try { app.alertsClear(); } catch (e) {} return; }  // signed out: nothing of that shop may show
    document.addEventListener('DOMContentLoaded', function () { open(); plan(); });
    window.addEventListener('kk-waiting', soon);
    window.addEventListener(KK.offline.EVENT, soon);
    document.addEventListener('visibilitychange', function () {
        if (document.hidden) plan(); else { open(); if (after) answer(); }
    });
})();
