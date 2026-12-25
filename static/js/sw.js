/*
 * Kirana Konnect service worker (served from /sw.js so it covers the whole app).
 *
 * The app opens like a native one: the screens are on the phone, only the
 * numbers come from the server.
 *  - Screens (SCREENS): empty pages without any shop data. All of them are
 *    fetched once per release and from then on open from this phone at once,
 *    also without internet and while a free server is still waking up. What is
 *    shown in them comes from static/js/offline.js. Copies go away on sign-out.
 *  - /static/* (CSS, icons, scripts): from the phone too. Files asked for with
 *    ?v=<version> never change; the others refresh in the background.
 *  - /api/* is never cached here.
 *  - Any other page without internet: a friendly "No internet" page.
 */
const CACHE = 'kk-static-__VERSION__';  // filled in by app.py: a new release starts clean
const OFFLINE_URL = '/offline';
// Most used first: they are fetched in this order.
const SCREENS = ['/dashboard', '/inventory', '/cart', '/pending-credits', '/receipt', '/product-details', '/bills', '/refill-stock',
    '/add-item', '/low-stock', '/expiry-alert', '/notifications', '/ready-items', '/profile', '/sales-report', '/khata', '/staff', '/offers'];
const OWNER = ['/profile', '/sales-report', '/khata', '/staff', '/offers'];  // the server sends staff away from these
const SAME = { '/customer-ledger': '/pending-credits', '/product-details-weight': '/product-details', '/refill-stock-weight': '/refill-stock' };
const CHECK_AFTER = 12 * 36e5;  // an older copy is still shown at once, and fetched again meanwhile
const nameOf = path => SAME[path] || (SCREENS.includes(path) ? path : null);

self.addEventListener('install', event => {
    // The new release is made ready first; until then the old one keeps working.
    event.waitUntil(caches.open(CACHE).then(cache => cache.add(new Request(OFFLINE_URL, { cache: 'reload' })).then(() => fill(cache))).catch(() => {}));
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

async function forget() {
    const cache = await caches.open(CACHE);
    await Promise.all(SCREENS.map(s => cache.delete(s)));
}

// One screen from the server into the cache. Not when the server sent us elsewhere:
// nobody is signed in, or staff asked for a screen of the owner.
async function store(cache, name) {
    const page = await fetch(name, { credentials: 'same-origin', cache: 'reload' });
    if (!page.ok || page.redirected) return null;
    await cache.put(name, page.clone());
    return page;
}

async function screen(event, url) {
    const cache = await caches.open(CACHE), name = nameOf(url.pathname);
    // App start: with a kept Home there is a signed-in shop, so go straight there.
    if (url.pathname === '/' && await cache.match('/dashboard')) return Response.redirect('/dashboard');
    const kept = name && await cache.match(name);
    if (kept) {
        if (Date.now() - Date.parse(kept.headers.get('date')) > CHECK_AFTER) event.waitUntil(store(cache, name).catch(() => {}));
        return kept;
    }
    try {
        const res = await fetch(event.request);
        // Sent to the sign-in page, or signing out: the copies are not for the next person.
        if (url.pathname === '/logout' || (name && !OWNER.includes(name) && res.type === 'opaqueredirect')) await forget();
        else if (name && res.ok && res.type === 'basic') event.waitUntil(cache.put(name, res.clone()));
        if (res.status >= 502 && res.status <= 504) throw new Error('server ' + res.status);  // asleep or being updated
        return res;
    } catch (e) { return cache.match(OFFLINE_URL); }
}

// Every screen, and the files it needs, that is not on this phone yet.
// Three at a time, so that the shopkeeper's own taps do not have to wait.
async function fill(cache) {
    const todo = SCREENS.slice(), files = new Set(['/static/vendor/js/qrcode.js']);
    let out = false;
    const work = async () => {
        for (let s; !out && (s = todo.shift());) {
            const page = await cache.match(s) || await store(cache, s);
            if (!page) { if (s === '/dashboard') out = true; continue; }  // not signed in: the others would fail too
            for (const f of (await page.text()).match(/\/static\/[\w\/.-]+\?v=\w+/g) || []) files.add(f);
        }
    };
    await together(work, 3);
    const left = [...files];
    await together(async () => { for (let f; (f = left.shift());) if (!await cache.match(f)) await cache.add(f); }, 3);
}
const together = (job, n) => Promise.all(Array.from({ length: n }, job));

// Home asks for this once it is open, so that also the first time without internet works.
let filling = null;
self.addEventListener('message', event => {
    if (!event.data || !event.data.warm) return;
    filling = filling || caches.open(CACHE).then(fill).catch(() => {}).then(() => { filling = null; });
    event.waitUntil(filling);
});
