"""The copy of every shop in a second database, and the record of errors."""
import base64
import os
import subprocess
import sys
from datetime import timedelta

import pytest

import app as app_module
import daily_backup
from daily_backup import COPY, PHOTO, Backup
from test_money import bill, customer, due, product, shop  # noqa: F401  (shop is a fixture)
from test_photo import JPEG, OTHER, _add, _items

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def second(tmp_path, monkeypatch):
    b = Backup(f'sqlite:///{tmp_path}/second.db', 'sqlite:///first.db')
    monkeypatch.setattr(app_module, 'BACKUP', b)
    monkeypatch.setitem(app_module._backup, 'next', 9e12)
    monkeypatch.setitem(app_module._backup, 'state', None)
    return b


def copies(c):
    return c.get('/api/server-copies').get_json()['copies']


def fill(c):
    product(c, 'Dal', 100, 50, cost_price=80)
    _add(c, 'Maggi', JPEG)
    who = customer(c, 'Geeta', phone='9811113333')
    assert bill(c, [('Dal', 2, 100)], payment_mode='credit', customer_id=who).status_code == 201
    return who


def test_one_copy_a_day_and_back_again(shop, second):
    who = fill(shop)
    assert app_module.run_daily_backup() >= 1 and app_module.run_daily_backup() == 0  # once a day
    copy = copies(shop)[0]
    assert (copy['products'], copy['customers'], copy['bills']) == (2, 1, 1)
    assert shop.get('/healthz').get_json()['daily_backup'] == str(app_module.ist_today())
    before = shop.get('/export/backup.json').get_json()
    # Everything is changed and deleted by mistake...
    shop.post(f'/api/products/{_items(shop)["Maggi"]["id"]}/photo', json={'photo': 'data:image/jpeg;base64,' + base64.b64encode(OTHER).decode()})
    shop.delete(f'/api/products/{_items(shop)["Dal"]["id"]}')
    assert shop.post('/api/restore', json={'password': 'nope', 'server_copy': copy['id']}).status_code == 400
    # ...and comes back from the second database, with the photo.
    r = shop.post('/api/restore', json={'password': 'secret123', 'server_copy': copy['id']})
    assert r.status_code == 200 and r.get_json()['counts']['bills'] == 1
    items = _items(shop)
    assert items['Dal']['stock_quantity'] == 48 and shop.get(items['Maggi']['photo']).data == JPEG
    after = shop.get('/export/backup.json').get_json()
    plain = lambda d: [(n, sorted(str({k: v for k, v in r.items() if k != 'id' and not k.endswith('_id')}) for r in d[n]))
                       for n, *_ in app_module.BACKUP_TABLES]
    assert plain(after) == plain(before)


def test_other_shops_and_staff_get_nothing(shop, second, auth):
    fill(shop)
    app_module.run_daily_backup()
    copy = copies(shop)[0]
    assert auth.post('/api/restore', json={'password': 'secret123', 'server_copy': copy['id']}).status_code == 400
    assert copy['id'] not in [c['id'] for c in copies(auth)]
    assert shop.post('/api/restore', json={'password': 'secret123', 'server_copy': 'x'}).status_code == 503
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert shop.get('/api/server-copies').status_code == 403


def test_secrets_never_leave_the_server(shop, second):
    fill(shop)
    shop.post('/api/auth/recovery-code', json={})
    app_module.run_daily_backup()
    assert 'password_hash' not in shop.get('/export/backup.json').get_json()['shop'][0]
    with app_module.app.app_context():
        key = app_module.shop_key(app_module.User.query.filter_by(phone=shop.phone).first())
    kept = second.read(copies(shop)[0]['id'], key)['shop'][0]
    assert kept['password_hash'] and kept['recovery_hash'] and 'aadhar_number' not in second.read(copies(shop)[0]['id'])['customers'][0]


def test_only_the_newest_copies_and_used_photos_stay(second):
    day = app_module.ist_today()
    dump = {'products': [], 'customers': [], 'bills': [], 'product_photos': []}
    for i in range(10):
        second.save('1-x', day + timedelta(days=i), dump, {'old': b'1'} if i < 2 else {'new': b'2'})
    with second.open() as c:
        assert len(c.execute(COPY.select()).all()) == daily_backup.KEEP
        assert [p.mark for p in c.execute(PHOTO.select())] == ['new']
    # Gone shops: kept for a month, and for ever while the first database is empty.
    far = day + timedelta(days=60)
    second.tidy(set(), far)
    second.tidy({'2-y'}, day + timedelta(days=20))
    assert len(second.list('1-x')) == 7
    second.tidy({'2-y'}, far)
    assert second.list('1-x') == []


def test_a_deleted_shop_is_deleted_there_too(shop, second):
    fill(shop)
    app_module.run_daily_backup()
    with app_module.app.app_context():
        key = app_module.shop_key(app_module.User.query.filter_by(phone=shop.phone).first())
    assert second.list(key)
    assert shop.post('/account-deletion', data={'identifier': shop.phone, 'password': 'secret123', 'confirm': 'DELETE'}).status_code == 200
    assert second.list(key) == []


def test_one_broken_shop_does_not_stop_the_others(shop, second, monkeypatch):
    fill(shop)
    real, seen = app_module.shop_dump, []
    def sometimes(user, **k):
        seen.append(user.phone)
        if user.phone != shop.phone:
            raise ValueError('9876543210 Ramesh')
        return real(user, **k)
    monkeypatch.setattr(app_module, 'shop_dump', sometimes)
    assert app_module.run_daily_backup() == 1 and len(seen) > 1
    assert 'failed' in shop.get('/healthz').get_json()['daily_backup'] and len(copies(shop)) == 1


def test_second_database_that_does_not_answer(shop, monkeypatch):
    monkeypatch.setattr(app_module, 'BACKUP', Backup('sqlite:////nowhere/at/all.db', 'sqlite:///first.db'))
    monkeypatch.setitem(app_module._backup, 'state', None)
    monkeypatch.setitem(app_module._backup, 'next', 9e12)
    assert app_module.run_daily_backup() == 0
    assert shop.get('/healthz').get_json()['daily_backup'] == 'failed' and copies(shop) == []
    with pytest.raises(ValueError):
        Backup('postgresql://u:p@ep-x-pooler.neon.tech/db', 'postgresql+psycopg2://u:p@ep-x.neon.tech/db')


def test_all_shops_come_back_into_a_new_database(shop, second, tmp_path):
    """The first database is gone: another process starts with an empty one."""
    who = fill(shop)
    app_module.run_daily_backup()
    owed = due(shop, who)
    code = f'''
import app as A
c = A.app.test_client()
assert c.post('/signin', data={{'identifier': '{shop.phone}', 'password': 'secret123'}}).location.endswith('/dashboard')
d = c.get('/export/backup.json').get_json()
assert (len(d['products']), len(d['customers']), len(d['bills']), len(d['product_photos'])) == (2, 1, 1, 1), d
assert c.get('/api/customers/with-balance?all=1').get_json()['customers'][0]['balance'] == {owed}
with A.app.app_context():
    print('SHOPS', A.User.query.count())
n = A.app.test_client().post('/signup', data={{'owner_name': 'N', 'phone': '7999999999', 'password': 'secret123', 'shop_name': 'New'}})
assert n.location.endswith('/dashboard'), n.location
'''
    env = dict(os.environ, DATABASE_URL=f'sqlite:///{tmp_path}/fresh.db', BACKUP_DATABASE_URL=str(second.engine.url), RESTORE_ALL_SHOPS='yes')
    with app_module.app.app_context():
        shops = app_module.User.query.count()
    for _ in range(2):  # the second start must not do it again
        r = subprocess.run([sys.executable, '-c', code.replace('7999999999', f'799999999{_}').replace("print('SHOPS', A.User.query.count())", f"assert A.User.query.count() == {shops + _}")],
                           cwd=ROOT, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-1500:]


# ---------------------------------------------------------------- errors
def test_errors_are_counted_without_names_or_numbers(client, monkeypatch):
    app_module._RATE_BUCKETS.clear()
    say = lambda **k: client.post('/api/client-error', json=k).status_code
    for _ in range(3):
        assert say(text="Cannot read 'Ramesh Kumar' of 9876543210 रमेश a@b.in", file='https://x/static/js/udhar.js?v=1', line=12, screen='/customer-ledger/55') == 204
    assert say(text='x is not defined', file='https://x/cart?id=9876543210', line=3, screen='/cart') == 204
    assert client.post('/api/client-error', data='rubbish').status_code == 204
    assert client.post('/api/client-error', json=['x']).status_code == 204
    assert say(text=None, file=None, line='9876543210', screen=None) == 204
    got = client.get('/healthz').get_json()['errors_7_days']
    assert 'udhar.js:12 x3' in got and 'screen /cart:3 x1' in got
    with app_module.app.app_context():
        row = app_module.AppError.query.filter_by(place='udhar.js:12').one()
        assert row.text == "Cannot read '..' of # ? #" and row.screen == '/customer-ledger/#'
        assert '9876543210' not in str([(e.place, e.text, e.screen) for e in app_module.AppError.query])
    for _ in range(60):
        say(text='again', file='a.js', line=1, screen='/')
    times = [e for e in client.get('/healthz').get_json()['errors_7_days'] if e.startswith('a.js:1 ')]
    assert int(times[0].split('x')[1]) <= 30
    app_module._RATE_BUCKETS.clear()


def test_a_server_error_is_counted_and_saves_nothing_half_done(shop, monkeypatch):
    def broken(*a, **k):
        app_module.db.session.add(app_module.Customer(name='Half Done', phone='9000000000'))
        app_module.db.session.flush()
        raise KeyError('Ramesh 9876543210')
    monkeypatch.setattr(app_module, 'udhar_balances', broken)
    app_module.app.config['PROPAGATE_EXCEPTIONS'] = False
    assert shop.get('/api/customers/with-balance?all=1').status_code == 500
    monkeypatch.undo()
    assert 'Half Done' not in shop.get('/export/backup.json').get_data(as_text=True)
    with app_module.app.app_context():
        rows = [(e.place, e.text) for e in app_module.AppError.query]
    assert any('app.py' in p or 'test_daily' in p for p, _ in rows) and not any('Ramesh' in (t or '') or '9876' in (t or '') for _, t in rows)


def test_health_page_says_why_there_is_no_copy(client):
    link = 'postgresql://ann:geheim@ep-x.neon.tech/db'
    why = lambda **env: app_module.backup_off(dict(env, DATABASE_URL=link, HOME='/root'))
    assert why() == 'off: this server got no BACKUP_DATABASE_URL'
    assert why(BACKUP_DATABASE_URL=' ') == 'off: BACKUP_DATABASE_URL is empty'
    assert why(BACKUP_DATABASE_URL='abc') == 'wrong address'
    for other in ({'BACKUP_DATABASE_URI': link}, {'backup_database_url': link}, {'NEW': link}, {'BACKUP': 'x'}):
        assert why(**other) == 'off: found under another name, it must be exactly BACKUP_DATABASE_URL'
    assert why(**{link: ''}).startswith('off: the address is in the name box')
    seen = client.get('/healthz').get_json()
    assert seen['started'][:10] == app_module.ist_today().strftime('%d/%m/%Y') and 'commit' in seen and 'geheim' not in str(seen)
