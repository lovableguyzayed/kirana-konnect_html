/*
 * Kirana Konnect service worker (served from /sw.js so it covers the whole app).
 *
 * Deliberately small and safe:
 *  - /static/* (CSS, icons, scripts): answered from the phone's cache at once,
 *    so screens open fast on weak Jio signal and cost less data. Files asked
 *    for with ?v=<version> never change; the others refresh in the background.
 *  - Main screens: always from the internet first. An empty copy of the screen
 *    (the page itself holds no shop data) opens when there is no internet or no
 *    answer within 4 seconds. Copies go away on sign-out.
 *  - /api/* is never cached here. What a shop may see without internet is kept
 *    by static/js/offline.js, bound to the signed-in shop.
 *  - Any other screen without internet: a friendly "No internet" page.
 */
const CACHE = 'kk-static-__VERSION__';  // filled in by app.py: a new release starts clean
const OFFLINE_URL = '/offline';

self.addEventListener('install', event => {
    event.waitUntil(caches.open(CACHE).then(c => c.add(new Request(OFFLINE_URL, { cache: 'reload' }))).catch(() => {}));
    self.skipWaiting();
});

self.addEventListener('activate', event => {
    event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
        .then(() => self.clients.claim()));
});

self.addEventListener('fetch', event => {
    const req = event.request;
    if (req.method !== 'GET') return;
    const url = new URL(req.url);
    if (url.origin !== self.location.origin) return;

    if (url.pathname.startsWith('/static/')) {
        event.respondWith(caches.open(CACHE).then(async cache => {
            const hit = await cache.match(req);
            if (hit && url.searchParams.has('v')) return hit;
            const fresh = fetch(req).then(res => { if (res && res.ok) cache.put(req, res.clone()); return res; }).catch(() => hit);
            return hit || fresh;
        }));
        return;
    }
    if (req.mode === 'navigate') event.respondWith(screen(event, url));
});

const SCREENS = ['/dashboard', '/cart', '/pending-credits', '/inventory', '/receipt'];
const nameOf = path => path === '/customer-ledger' ? '/pending-credits' : SCREENS.includes(path) ? path : null;

async function forget() {
    const cache = await caches.open(CACHE);
    await Promise.all(SCREENS.map(s => cache.delete(s)));
}

async function screen(event, url) {
    const cache = await caches.open(CACHE), name = nameOf(url.pathname);
    // App start: with a kept Home there is a signed-in shop, so go straight there.
    if (url.pathname === '/' && await cache.match('/dashboard')) return Response.redirect('/dashboard');
    const net = fetch(event.request).then(async res => {
        // Sent to the sign-in page, or signing out: the copies are not for the next person.
        if (url.pathname === '/logout' || (name && res.type === 'opaqueredirect')) await forget();
        else if (name && res.ok && res.type === 'basic') await cache.put(name, res.clone());
        if (res.status >= 502 && res.status <= 504) throw new Error('server ' + res.status);  // asleep or being updated
        return res;
    });
    const kept = name && await cache.match(name);
    if (!kept) return net.catch(() => cache.match(OFFLINE_URL));
    event.waitUntil(net.catch(() => {}));
    return Promise.race([net.catch(() => kept), new Promise(ok => setTimeout(ok, 4000, kept))]);
}

// Home asks for this once it is open: fetch the screens (and the files they
// need) that are not on this phone yet, so the first time without internet works.
self.addEventListener('message', event => {
    if (!event.data || !event.data.warm) return;
    event.waitUntil((async () => {
        const cache = await caches.open(CACHE), files = new Set(['/static/vendor/js/qrcode.js']);
        for (const s of SCREENS) {
            let page = await cache.match(s);
            if (!page) {
                page = await fetch(s, { credentials: 'same-origin' });
                if (!page.ok || page.redirected) continue;
                await cache.put(s, page.clone());
            }
            for (const f of (await page.text()).match(/\/static\/[\w\/.-]+\?v=\w+/g) || []) files.add(f);
        }
        for (const f of files) if (!await cache.match(f)) await cache.add(f);
    })().catch(() => {}));
});
