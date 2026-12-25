"""Old phones after a new password, what staff may give away, new-shop limit, headers."""
import app as app_module
from test_money import bill, shop  # noqa: F401  (shop is a fixture)


def sign_in(app, phone, password):
    c = app.test_client()
    c.post('/signin', data={'identifier': phone, 'password': password})
    return c


def ok(c):
    return c.get('/api/products').status_code == 200


def test_new_password_signs_out_every_other_phone(shop, flask_app):
    lost = sign_in(flask_app, shop.phone, 'secret123')
    assert ok(lost)
    assert shop.post('/api/auth/change-password', json={'current_password': 'secret123', 'new_password': 'naya12345'}).status_code == 200
    assert ok(shop)                                      # this phone stays in
    assert lost.get('/api/products').status_code == 401  # the lost phone is out
    assert lost.get('/export/backup.json').status_code == 302
    assert not lost.get('/api/auth/status').get_json()['authenticated']
    # The long-lived cookie alone does not help either.
    lost.delete_cookie('session')
    assert lost.get('/api/products').status_code == 401
    shop.delete_cookie('session')
    assert ok(shop)
    again = sign_in(flask_app, shop.phone, 'naya12345')
    assert ok(again)


def test_recovery_code_signs_out_the_old_phone(shop, flask_app):
    code = shop.post('/api/auth/recovery-code', json={'password': 'secret123'}).get_json()['code']
    new_phone = flask_app.test_client()
    r = new_phone.post('/api/auth/reset-password', json={'identifier': shop.phone, 'recovery_code': code, 'new_password': 'phirse123'})
    assert r.status_code == 200 and ok(new_phone)
    assert shop.get('/api/products').status_code == 401


def test_broken_sign_in_cookies_are_refused(flask_app):
    with flask_app.app_context():
        for bad in ('', 'x', '1.x', '1.7', '999999', '.'):
            assert app_module.load_user(bad) is None


def item(c, name, price, **more):
    return c.post('/api/products', json=dict({'name': name, 'price': price, 'cost_price': price * .8, 'stock_quantity': 500}, **more)).get_json()['product']['id']


def sell(c, pid, name, rate, quantity=1, **more):
    total = rate * quantity - more.get('discount_amount', 0)
    line = {'product_id': pid, 'name': name, 'quantity': quantity, 'unit_price': rate, 'total_price': rate * quantity}
    return c.post('/api/bills', json=dict({'payment_mode': 'cash', 'subtotal': rate * quantity, 'total_amount': total, 'items': [line]}, **more))


def test_staff_cannot_give_the_shop_away(shop):
    pid = item(shop, 'Ghee 1 L', 600)
    offer = item(shop, 'Biscuit', 100)
    assert shop.put(f'/api/products/{offer}', json={'offer_percent': 40}).status_code == 200
    # The owner may do everything.
    r = sell(shop, pid, 'Ghee 1 L', 600, discount_amount=600)
    assert r.status_code == 201 and shop.get('/api/bills/' + r.get_json()['bill_number']).get_json()['staff_cut'] is None
    assert shop.post('/api/staff-mode/lock', json={'pin': '4321'}).status_code == 200
    assert shop.get('/api/auth/status').get_json()['staff_discount'] == 10
    for r in (sell(shop, pid, 'Ghee 1 L', 600, discount_amount=600), sell(shop, pid, 'Ghee 1 L', 1), sell(shop, pid, 'Ghee 1 L', 600, discount_amount=100)):
        assert r.status_code == 403 and r.get_json()['staff_mode'] and '10%' in r.get_json()['error']
    assert sell(shop, pid, 'Ghee 1 L', 600).status_code == 201
    small = sell(shop, pid, 'Ghee 1 L', 600, discount_amount=60)
    assert small.status_code == 201
    # The owner's own offer is not something the staff gave.
    assert sell(shop, offer, 'Biscuit', 100, discount_amount=40).status_code == 201
    # A sale made without internet has happened: kept, and the owner sees it.
    late = sell(shop, pid, 'Ghee 1 L', 600, discount_amount=300, age_seconds=900, client_key='late-1')
    assert late.status_code == 201
    # Staff neither sees the alert nor can change the limit.
    assert [n for n in shop.get('/api/notifications').get_json()['notifications'] if n['type'] == 'staff'] == []
    assert shop.get('/api/bills/' + small.get_json()['bill_number']).get_json()['staff_cut'] is None
    assert shop.post('/api/staff-discount', json={'percent': 100}).status_code == 403
    shop.post('/api/notifications/mark-all-read')
    assert shop.post('/api/staff-mode/unlock', json={'pin': '4321'}).status_code == 200
    alerts = [n for n in shop.get('/api/notifications').get_json()['notifications'] if n['type'] == 'staff']
    # Two alerts in the first minutes after midnight: the late bill belongs to the day before.
    told = [n['title'].split() for n in alerts]
    assert (sum(int(x[0]) for x in told), sum(float(x[2]) for x in told)) == (2, 360)
    assert shop.get('/api/bills/' + small.get_json()['bill_number']).get_json()['staff_cut'] == 60


def test_owner_chooses_the_staff_limit(shop):
    pid = item(shop, 'Tel 1 L', 200)
    for wrong in (-1, 101, 'x', None):
        assert shop.post('/api/staff-discount', json={'percent': wrong}).status_code == 400
    assert shop.post('/api/staff-discount', json={'percent': 0}).status_code == 200
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert sell(shop, pid, 'Tel 1 L', 200, discount_amount=5).status_code == 403
    assert sell(shop, pid, 'Tel 1 L', 200, discount_amount=0.5).status_code == 201  # paise are not a discount
    assert sell(shop, pid, 'Tel 1 L', 250).status_code == 201


def test_new_shops_per_network_are_limited(flask_app, monkeypatch):
    monkeypatch.setattr(app_module, 'NEW_SHOPS_PER_HOUR', 2)
    app_module._RATE_BUCKETS.pop(('signup_ip', '127.0.0.1'), None)
    def new(phone, form=True):
        who = {'owner_name': 'Nayi', 'phone': phone, 'password': 'secret123', 'shop_name': 'Nayi Dukaan'}
        return flask_app.test_client().post('/signup', data=who) if form else flask_app.test_client().post('/api/auth/signup', json=who)
    assert new('7200010001').location.endswith('/dashboard')
    assert new('7200010002', form=False).status_code == 201
    assert 'error=busy' in new('7200010003').location
    assert new('7200010004', form=False).status_code == 429
    app_module._RATE_BUCKETS.pop(('signup_ip', '127.0.0.1'), None)


def test_headers(client):
    r = client.get('/signin')
    assert r.headers['X-Frame-Options'] == 'DENY' and "frame-ancestors 'none'" in r.headers['Content-Security-Policy']
    assert r.headers['X-Content-Type-Options'] == 'nosniff' and 'Strict-Transport-Security' not in r.headers
    assert 'Strict-Transport-Security' in client.get('/signin', base_url='https://shop.example').headers
    assert client.get('/static/css/kk.css').headers['X-Content-Type-Options'] == 'nosniff'


def test_password_as_a_phone_keyboard_writes_it(client):
    """'secret12 ' or 'Secret12' is the same person; another password is not."""
    for number, chosen in (('9777700001', 'secret12'), ('9777700002', 'Secret12'), ('9777700003', 'secret12 ')):
        client.post('/signup', data={'owner_name': 'A', 'shop_name': 'S', 'phone': number, 'password': chosen})
        for typed, right in (('secret12', True), ('Secret12', chosen != 'secret12 '), ('secret12 ', True), (chosen, True),
                             ('SECRET12', False), ('secret1', False), ('secret 12', False), (' ', False), ('', False)):
            client.get('/logout')
            r = client.post('/signin', data={'identifier': number, 'password': typed})
            assert r.headers['Location'].endswith('/dashboard') is right, (chosen, typed)
            app_module._RATE_BUCKETS.clear()


def test_sign_in_says_which_part_is_wrong(client):
    client.post('/signup', data={'owner_name': 'A', 'shop_name': 'S', 'phone': '9777700004', 'password': 'secret12'})
    client.get('/logout')
    where = lambda number: client.post('/signin', data={'identifier': number, 'password': 'wrong-one'}).headers['Location']
    assert where('9777700004').endswith('error=1') and where('9777700005').endswith('error=nobody')


def test_every_worker_has_the_same_sign_in_key():
    key, neon = app_module.sign_in_key, 'postgresql://kk:s3cret@ep-x.neon.tech/kk?sslmode=require'
    assert key({'SESSION_SECRET': ' abc\n', 'DATABASE_URL': neon}) == ('abc', 'set')
    made, how = key({'DATABASE_URL': neon})
    assert how == 'from database address' and len(made) == 64 and 's3cret' not in made
    assert key({'DATABASE_URL': neon, 'SESSION_SECRET': ''})[0] == made
    assert key({'DATABASE_URL': neon.replace('s3cret', 'other')})[0] != made
    for open_to_all in ({}, {'DATABASE_URL': 'sqlite:///x.db'}, {'DATABASE_URL': 'postgresql://kk@localhost/kk'}):
        assert key(open_to_all)[1] == 'random' and key(open_to_all)[0] != key(open_to_all)[0]


def test_a_lost_sign_in_is_never_silent(client):
    go = lambda **headers: client.get('/dashboard', headers=headers).headers['Location']
    assert go(Referer='https://x.example/signin').endswith('error=forgotten')
    assert go(Referer='https://x.example/login?error=1').endswith('error=forgotten')
    assert go().endswith('/login') and go(Referer='https://x.example/cart').endswith('/login')
    client.set_cookie('session', 'signed-by-another-worker')
    assert go(Referer='https://x.example/signin').endswith('error=forgotten')
    seen = client.get('/healthz').get_json()
    assert seen['sign_in_key'] == 'set'
    assert {'sign-in forgotten, cookie not sent x2', 'sign-in forgotten, cookie not readable x1'} <= set(seen['errors_7_days'])
    assert client.get('/logout?again=1').headers['Location'].endswith('error=again')


def test_database_away(client, monkeypatch):
    """The live database once refused us. People were sent round in a circle
    (sign-in -> Home -> sign-in) and nobody saw why."""
    from sqlalchemy.exc import OperationalError
    def away(*a, **k):
        raise OperationalError('SELECT 1', {}, Exception('connection to server at "ep-geheim.neon.tech" (1.2.3.4), port 5432 failed: ERROR: password authentication failed for user "kk_owner"'))
    monkeypatch.setattr(app_module, '_find_user', away)
    monkeypatch.setitem(app_module.app.config, 'PROPAGATE_EXCEPTIONS', False)
    monkeypatch.setitem(app_module.app.config, 'TESTING', False)
    r = client.post('/signin', data={'identifier': '9777700009', 'password': 'secret12'})
    assert r.headers['Location'].endswith('/login?error=server')
    r = client.post('/api/auth/login', json={'identifier': '9777700009', 'password': 'secret12'})
    assert r.status_code == 503
    r = client.post('/account-deletion', data={'identifier': '9777700009', 'password': 'secret12', 'confirm': 'DELETE'})
    assert r.status_code == 503 and 'Server me dikkat hai' in r.get_data(as_text=True)
    assert 'Internet nahi hai' in client.get('/offline').get_data(as_text=True)
    monkeypatch.setattr(app_module.db.session, 'execute', away)
    seen = client.get('/healthz').get_json()
    assert seen['database_setting'] in ('DATABASE_URL', 'OLD_DATABASE_URL', 'none')
    assert seen['database'] == 'ERROR' and seen['database_trouble'] == 'the user name or password of the database is wrong'


def test_database_trouble_never_shows_an_address():
    say = lambda text: app_module.database_trouble(Exception(text))
    assert say('ERROR:  Your project has exceeded the compute time quota.') == 'the free limit of the database is used up'
    assert say('could not translate host name "ep-geheim.neon.tech" to address') == 'the database server does not exist (deleted, switched off or a wrong address)'
    odd = say('strange at "ep-geheim" ep-geheim.neon.tech (1.2.3.4) user=kk_owner password=npg_x postgresql://kk:npg_x@h/db \'npg_x\' 5432')
    assert odd.startswith('other: Exception strange at') and not any(x in odd for x in ('geheim', 'kk_owner', 'npg_x', '1.2', '5432'))


def test_a_phone_of_an_old_shop_does_not_get_into_a_new_one():
    """A new, empty database gives out shop number 1 again."""
    from datetime import datetime
    with app_module.app.app_context():
        user = app_module.User(owner_name='A', phone='9777700055', shop_name='New', password_hash='x', created_at=datetime(2026, 12, 25, 3, 0, 5))
        app_module.db.session.add(user)
        app_module.db.session.commit()
        number, load = user.id, app_module.load_user
        assert user.get_id() == f'{number}.0.20261225030005' and load(user.get_id()).id == number
        for old in (str(number), f'{number}.0', f'{number}.0.20261112010000', f'{number}.1.20261225030005', '', 'x', '0.0.0'):
            assert load(old) is None, old
        app_module.db.session.delete(user)
        app_module.db.session.commit()
