"""Screens open from the phone at once (static/js/sw.js), the numbers follow.
That is only safe while the pages themselves are the same for every shop."""
import os
import re

import app as kk
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from test_money import shop  # noqa: F401 (fixture)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SW = open(os.path.join(ROOT, 'static', 'js', 'sw.js'), encoding='utf-8').read()


def _list(name):
    return re.findall(r"'(/[\w-]+)'", re.search(r'const %s = \[(.*?)\];' % name, SW, re.S).group(1))


def test_kept_screens_hold_nothing_of_a_shop(shop):
    screens = _list('SCREENS')
    assert len(screens) == 17
    with kk.app.app_context():
        user = kk.db.session.query(kk.User).filter_by(phone=shop.phone).one()
        private = [user.phone, user.shop_name, user.owner_name]
        user.shop_name, user.owner_name = 'Zebra Kirana', 'Zorawar'
        kk.db.session.commit()
    private += ['Zebra Kirana', 'Zorawar']
    for path in screens:
        page = shop.get(path)
        assert page.status_code == 200, path
        text = page.get_data(as_text=True)
        assert not [x for x in private if x in text], path
        assert text == shop.get(path + '?id=5&bill=KK1-2026-00001').get_data(as_text=True), path


def test_every_screen_of_the_app_is_kept(shop):
    same = dict(re.findall(r"'(/[\w-]+)': '(/[\w-]+)'", re.search(r'const SAME = \{(.*?)\};', SW).group(1)))
    kept = set(_list('SCREENS')) | set(same)
    for rule in kk.app.url_map.iter_rules():
        if 'GET' not in rule.methods or rule.arguments or rule.rule.startswith(('/api/', '/export')) or rule.endpoint in kk.PUBLIC_ENDPOINTS:
            continue
        page = shop.get(rule.rule)
        if page.status_code == 200 and page.mimetype == 'text/html':
            assert rule.rule in kept, rule.rule
    for other, screen in same.items():
        assert shop.get(other).get_data() == shop.get(screen).get_data(), other


def test_screens_of_the_owner_are_known_to_the_phone(shop):
    owner = _list('OWNER')
    offline = open(os.path.join(ROOT, 'static', 'js', 'offline.js'), encoding='utf-8').read()
    for path in _list('SCREENS'):
        name = kk.app.url_map.bind('').match(path)[0]
        assert (name in kk.STAFF_BLOCKED_PAGES) == (path in owner), path
    guard = re.search(r"if \(/\^\\/\(([\w|-]+)\)\$/\.test\(location\.pathname\)\) KK\.me", offline).group(1)
    assert sorted(guard.split('|')) == sorted(x[1:] for x in owner)


def test_one_app_many_screens(shop):
    """static/js/screens.js changes the screen without a page load. It must know
    the same screens as the service worker, and every page must be built for it."""
    js = open(os.path.join(ROOT, 'static', 'js', 'screens.js'), encoding='utf-8').read()

    def names(text, name):
        return re.findall(r"'(/[\w-]+)'", re.search(r'(?:var|const) %s = [\[{](.*?)[\]}];' % name, text, re.S).group(1))
    for name in ('SCREENS', 'OWNER', 'SAME'):
        assert names(js, name) == names(SW, name), name
    for path in _list('SCREENS'):
        page = shop.get(path).get_data(as_text=True)
        assert page.count('<div class="screen">') == 1 and page.count('KK.screen(function (') == 1, path
        assert "window.KK_V = \"%s\"" % kk.ASSET_VERSION in page, path
        script = re.search(r'<script>\s*KK\.screen\((.*?)</script>', page, re.S).group(1)
        # What is painted later has no "location" of its own: KK.again() and KK.go() are for that.
        assert 'onclick="location' not in script, path
        assert path == '/dashboard' or re.search(r'<a class="ib"[^>]* href="/[\w-]+" data-back ', page), path
        between = page.split('<div class="screen">')[1].split('<nav ')[0]
        assert '<script' not in between, path + ': a script inside a screen does not run when it is opened by a tap'


def test_files_and_worker_ask_the_database_nothing(shop):
    asked = []
    with kk.app.app_context():
        engine = kk.db.engine
    count = lambda *a: asked.append(a[2])
    event.listen(engine, 'before_cursor_execute', count)
    try:
        for path in ('/sw.js', '/offline', '/static/css/kk.css', kk.asset('js/lang.js')):
            assert shop.get(path).status_code == 200
        assert asked == []
        shop.get('/dashboard')
        assert asked
    finally:
        event.remove(engine, 'before_cursor_execute', count)


def test_a_changed_screen_makes_a_new_version(tmp_path, monkeypatch):
    import shutil
    for folder in ('static/css', 'static/js', 'static/img', 'templates'):
        shutil.copytree(os.path.join(ROOT, folder), tmp_path / folder)
    monkeypatch.setattr(kk.app, 'root_path', str(tmp_path))
    before = kk._asset_version()
    assert before == kk.ASSET_VERSION
    with open(tmp_path / 'templates' / 'cart.html', 'a', encoding='utf-8') as f:
        f.write('<!-- -->')
    assert kk._asset_version() != before


def test_answers_say_what_changed(shop):
    """The phone puts the new state straight into its list (offline.js, changed())."""
    made = shop.post('/api/products', json={'name': 'Maggi', 'price': 14, 'stock_quantity': 5}).get_json()['product']
    assert made['name'] == 'Maggi' and made['sell_price'] == 14
    pid = made['id']
    assert shop.put(f'/api/products/{pid}', json={'price': 15}).get_json()['product']['sell_price'] == 15
    assert shop.post(f'/api/products/{pid}/refill', json={'quantity': 3}).get_json()['product']['stock_quantity'] == 8
    c = shop.post('/api/customers', json={'name': 'Ramu'}).get_json()
    assert c['id'] and c['name'] == 'Ramu' and c['balance'] == 0
    c = shop.put(f"/api/customers/{c['id']}", json={'name': 'Ramu Kaka'}).get_json()
    assert c['id'] and c['name'] == 'Ramu Kaka'


def test_a_database_that_wakes_up_is_asked_twice(shop, monkeypatch):
    real, calls = kk.db.session.get, []

    def get(model, key):
        calls.append(model)
        if len(calls) == 1:
            raise OperationalError('SELECT', {}, Exception('server closed the connection unexpectedly'))
        return real(model, key)
    monkeypatch.setattr(kk.db.session, 'get', get)
    assert shop.get('/api/auth/status').get_json()['authenticated']
    assert len(calls) == 2
