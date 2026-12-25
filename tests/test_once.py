"""The answer of the server is lost on a bad internet and the shopkeeper presses Save again:
every entry must count once (header X-Once, once() in app.py)."""
import threading, uuid

import pytest

import app as A


def shop(flask_app):
    c = flask_app.test_client()
    c.post('/signup', data={'owner_name': 'Net', 'phone': '9' + str(uuid.uuid4().int)[:9], 'password': 'secret123', 'shop_name': 'Net Store'})
    return c


@pytest.fixture
def c(flask_app):
    return shop(flask_app)


def key():
    return {'X-Once': str(uuid.uuid4())}


def item(c, **kw):
    return c.post('/api/products', json=dict({'name': 'Atta', 'price': 250, 'cost_price': 200, 'stock_quantity': 10}, **kw)).get_json()['product']


def stock(c, pid):
    return c.get(f'/api/products/{pid}').get_json()['product']['stock_quantity']


def test_goods_that_came_are_added_once(c):
    p, k = item(c), key()
    first = c.post(f"/api/products/{p['id']}/refill", json={'quantity': 20}, headers=k).get_json()
    again = c.post(f"/api/products/{p['id']}/refill", json={'quantity': 20}, headers=k)
    assert stock(c, p['id']) == 30 and again.status_code == 200
    assert again.get_json()['already'] and again.get_json()['product'] == first['product'] and 'already' not in first
    # Really 20 more: another key.
    c.post(f"/api/products/{p['id']}/refill", json={'quantity': 20}, headers=key())
    assert stock(c, p['id']) == 50


def test_expense_and_wholesaler_once(c):
    k = key()
    for _ in range(3):
        assert c.post('/api/expenses', json={'amount': 500, 'category': 'Rent'}, headers=k).get_json()['success']
    assert c.get('/api/expenses?day=today').get_json()['total'] == 500
    k, sid = key(), c.post('/api/suppliers', json={'name': 'Gupta Traders'}, headers=key()).get_json()['id']
    for _ in range(2):
        assert c.post(f'/api/suppliers/{sid}/entries', json={'kind': 'purchase', 'amount': 1200}, headers=k).get_json()['balance'] == 1200
    assert c.get(f'/api/suppliers/{sid}').get_json()['balance'] == 1200


def test_returned_items_give_the_money_back_once(c):
    p, k = item(c), key()
    bill = c.post('/api/bills', json={'payment_mode': 'cash', 'subtotal': 750, 'total_amount': 750, 'items': [
        {'product_id': p['id'], 'name': 'Atta', 'quantity': 3, 'unit_price': 250, 'total_price': 750}]}).get_json()['bill_number']
    line = c.get('/api/bills/' + bill).get_json()['items'][0]['id']
    back = [c.post(f'/api/bills/{bill}/return', json={'items': [{'id': line, 'quantity': 1}], 'refund_mode': 'cash'}, headers=k).get_json()['cash_back'] for _ in range(2)]
    d = c.get('/api/bills/' + bill).get_json()
    assert back == [250, 250] and d['total_amount'] == 500 and d['items'][0]['quantity'] == 2 and stock(c, p['id']) == 8


def test_new_item_staff_offer_and_list_once(c):
    k = key()
    a, b = [c.post('/api/products', json={'name': 'Poha', 'price': 60}, headers=k) for _ in range(2)]
    assert a.status_code == 201 and b.status_code == 200 and a.get_json()['product']['id'] == b.get_json()['product']['id']  # not "already in your stock"
    k = key()
    assert [c.post('/api/products/bulk', json={'items': [{'name': 'Maida', 'price': 40}, {'name': 'Suji', 'price': 45}]}, headers=k).get_json()['added'] for _ in range(2)] == [2, 2]
    assert len(c.get('/api/products').get_json()['products']) == 3
    k = key()
    [c.post('/api/staff', json={'name': 'Sonu'}, headers=k) for _ in range(2)]
    assert len(c.get('/api/staff').get_json()['staff']) == 1
    k = key()
    ids = {c.post('/api/offer-codes', json={'code': 'DIWALI', 'percent': 10}, headers=k).get_json()['offer']['id'] for _ in range(2)}
    assert len(ids) == 1


def test_a_refused_entry_leaves_the_key_free(c):
    p, k = item(c), key()
    assert c.post(f"/api/products/{p['id']}/refill", json={'quantity': 0}, headers=k).status_code == 400
    assert 'already' not in c.post(f"/api/products/{p['id']}/refill", json={'quantity': 5}, headers=k).get_json()
    assert stock(c, p['id']) == 15


def test_a_key_counts_only_in_its_own_shop(c, flask_app):
    other, k = shop(flask_app), key()
    for x in (c, other):
        assert 'already' not in x.post('/api/expenses', json={'amount': 70}, headers=k).get_json()
        assert x.get('/api/expenses?day=today').get_json()['total'] == 70


def test_an_app_from_before_works_without_a_key(c):
    for _ in range(2):
        assert c.post('/api/expenses', json={'amount': 10}).status_code == 201
    assert c.get('/api/expenses?day=today').get_json()['total'] == 20


def test_server_stopped_right_after_saving(c, monkeypatch):
    """The entry is in, only its answer was never written: say so, and do not add it again."""
    p, k = item(c), key()
    monkeypatch.setattr(A, 'check_low_stock', lambda ids: 1 / 0)  # fails after the entry was saved
    assert c.post(f"/api/products/{p['id']}/refill", json={'quantity': 20}, headers=k).status_code == 500
    r = c.post(f"/api/products/{p['id']}/refill", json={'quantity': 20}, headers=k)
    assert r.status_code == 409 and r.get_json()['error'] == 'This was already saved. It was not added twice.'
    assert stock(c, p['id']) == 30


def test_keys_go_with_the_shop_and_when_they_are_old(c, flask_app):
    from datetime import datetime, timedelta
    c.post('/api/expenses', json={'amount': 10}, headers=key())
    sid = c.get('/api/auth/status').get_json()['shop_id']
    count = lambda: A.SavedOnce.query.filter(A.SavedOnce.shop_id == sid).count()
    with flask_app.app_context():
        A.SavedOnce.query.filter(A.SavedOnce.shop_id == sid).update({'created_at': datetime.utcnow() - timedelta(days=61)})
        A.db.session.commit()
    c.post('/api/expenses', json={'amount': 10}, headers=key())
    with flask_app.app_context():
        assert count() == 1
        A.delete_all_shop_data(A.db.session.get(A.User, sid))
    with flask_app.app_context():
        assert count() == 0


@pytest.mark.skipif('postgresql' not in A.app.config['SQLALCHEMY_DATABASE_URI'], reason='SQLite takes one writer at a time')
def test_the_same_entry_twice_at_the_same_moment(c, flask_app):
    p, k, cookie = item(c), key(), c.get_cookie('session') or None
    name = cookie.key if cookie else flask_app.config['SESSION_COOKIE_NAME']
    out, go = [], threading.Barrier(5)

    def send():
        x = flask_app.test_client()
        x.set_cookie(name, cookie.value)
        go.wait()
        out.append(x.post(f"/api/products/{p['id']}/refill", json={'quantity': 20}, headers=k).get_json())
    ts = [threading.Thread(target=send) for _ in range(5)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert stock(c, p['id']) == 30 and all(o['success'] for o in out) and sum('already' in o for o in out) == 4
