"""One person stays one customer, and two counters at the same moment keep one udhar."""
import threading
import uuid

import pytest

import app as A
from test_money import bill, customer, due, product, shop, stock  # noqa: F401  (shop is a fixture)


def add(c, name, **kw):
    r = c.post('/api/customers', json=dict({'name': name}, **kw))
    return r.status_code, r.get_json()


def names(c):
    return sorted((x['name'], x['phone']) for x in c.get('/api/customers/with-balance?all=1').get_json()['customers'])


def test_same_name_with_a_number_is_asked_first(shop):
    cid = customer(shop, 'Ramesh Gupta', address='mandir ke peeche')
    shop.post('/api/udhar', json={'customer_id': cid, 'amount': 500})
    code, d = add(shop, ' ramesh   gupta ', phone='9876543210')
    assert code == 409 and d['same_name'] and d['existing_id'] == cid and d['error'] == 'Ramesh Gupta is already in your list'
    # what the shopkeeper needs to know which Ramesh this is
    assert d['existing']['balance'] == 500 and d['existing']['address'] == 'mandir ke peeche' and d['existing']['phone'] == ''
    # yes: the number goes to the one who is there
    assert shop.put(f'/api/customers/{cid}', json={'name': 'Ramesh Gupta', 'phone': '9876543210', 'address': 'mandir ke peeche'}).status_code == 200
    assert names(shop) == [('Ramesh Gupta', '9876543210')] and due(shop, cid) == 500


def test_somebody_else_with_the_same_name(shop):
    customer(shop, 'Ramesh')
    assert add(shop, 'Ramesh', phone='9876543210', allow_same_name=True)[0] == 200
    # two numbers are two people: no question. (The one without a number is asked about again.)
    first = shop.get('/api/customers/with-balance?all=1').get_json()['customers']
    bare = next(x['id'] for x in first if not x['phone'])
    assert shop.put(f'/api/customers/{bare}', json={'name': 'Ramesh', 'phone': '9876543211'}).status_code == 200
    assert add(shop, 'Ramesh', phone='9876543212')[0] == 200
    assert add(shop, 'Ramesh')[0] == 409  # without a number it can be any of them
    code, d = add(shop, 'Suresh', phone='9876543212')
    assert code == 409 and not d.get('same_name') and d['existing']['phone'] == '9876543212'


def test_two_of_one_name_can_still_be_changed(shop):
    a = customer(shop, 'Suresh')
    b = customer(shop, 'Suresh', allow_same_name=True)
    for cid, address in ((a, 'gali 2'), (b, 'gali 5')):  # was refused before: "already in your list"
        r = shop.put(f'/api/customers/{cid}', json={'name': 'Suresh', 'phone': '', 'address': address})
        assert r.status_code == 200 and r.get_json()['address'] == address
    assert shop.put(f'/api/customers/{b}', json={'name': 'Suresh', 'phone': '9812345678'}).status_code == 200
    c = customer(shop, 'Mahesh')
    assert shop.put(f'/api/customers/{c}', json={'name': 'suresh', 'phone': ''}).status_code == 409


def phones(flask_app, shop, jobs):
    """Every job on a phone of its own, all at the same moment -> [(name, status)]"""
    name = flask_app.config['SESSION_COOKIE_NAME']
    cookie, go, out = shop.get_cookie(name), threading.Barrier(len(jobs)), []

    def run(what, url, body):
        c = flask_app.test_client()
        c.set_cookie(name, cookie.value)
        go.wait()
        out.append((what, c.post(url, json=body).status_code))
    ts = [threading.Thread(target=run, args=j) for j in jobs]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert len(out) == len(jobs), 'two phones wait for each other'
    return out


def agree(c, cid):
    """What the bills say is still due is what the customer owes."""
    d = c.get(f'/api/customers/{cid}/ledger').get_json()
    assert round(sum(e.get('due') or 0 for e in d['entries'] if e['type'] == 'bill'), 2) == max(d['customer']['balance'], 0), d
    return d['customer']['balance']


@pytest.mark.skipif('sqlite' in str(A.app.config['SQLALCHEMY_DATABASE_URI']), reason='two writers at once need PostgreSQL')
def test_money_at_two_counters_at_the_same_moment(flask_app, shop):
    pay = lambda cid, amount: ('pay', '/api/payments', {'customer_id': cid, 'amount': amount, 'payment_mode': 'cash', 'client_key': str(uuid.uuid4())})
    for n in range(8):
        cid = customer(shop, f'Grahak {n}')
        for _ in range(3):
            assert shop.post('/api/udhar', json={'customer_id': cid, 'amount': 100}).status_code == 201
        assert {s for _, s in phones(flask_app, shop, [pay(cid, 50) for _ in range(4)])} == {201}
        assert agree(shop, cid) == 100
        # all of it paid twice at once: the second one is asked first, it is no silent advance
        assert sorted(s for _, s in phones(flask_app, shop, [pay(cid, 100), pay(cid, 100)])) == [201, 409]
        assert agree(shop, cid) == 0


@pytest.mark.skipif('sqlite' in str(A.app.config['SQLALCHEMY_DATABASE_URI']), reason='two writers at once need PostgreSQL')
def test_everything_at_once_for_one_customer(flask_app, shop):
    """Selling, cancelling, taking back, correcting and paying: nobody waits for ever, no sum is lost."""
    p, q = product(shop, 'Atta', 100, 1000), product(shop, 'Dal', 50, 1000)
    a, b = customer(shop, 'Ramu'), customer(shop, 'Shyam')
    key = lambda: str(uuid.uuid4())

    def body(cid, lines, **kw):
        items = [{'product_id': x['id'], 'name': x['name'], 'quantity': n, 'unit_price': x['sell_price'], 'total_price': n * x['sell_price']} for x, n in lines]
        total = sum(i['total_price'] for i in items)
        return dict({'payment_mode': 'credit', 'customer_id': cid, 'subtotal': total, 'total_amount': total, 'items': items, 'client_key': key()}, **kw)
    for n in range(6):
        nos = [bill(shop, [(p, 2, 100), (q, 2, 50)], 'credit', customer_id=x).get_json()['bill_number'] for x in (a, a, a, b)]
        line = shop.get('/api/bills/' + nos[1]).get_json()['items'][0]['id']
        had, owed = stock(shop, p), due(shop, a) + due(shop, b)
        out = phones(flask_app, shop, [
            ('sell', '/api/bills', body(a, [(q, 1), (p, 1)])), ('sell', '/api/bills', body(b, [(p, 1), (q, 1)])),
            ('cancel', f'/api/bills/{nos[0]}/cancel', {}), ('back', f'/api/bills/{nos[1]}/return', {'items': [{'id': line, 'quantity': 1}]}),
            ('pay', '/api/payments', {'customer_id': a, 'amount': 30, 'payment_mode': 'cash', 'client_key': key()}),
            ('correct', '/api/bills', body(b, [(q, 1), (p, 1)], replaces=nos[2], replaces_total=300)),   # was for Ramu
            ('correct', '/api/bills', body(a, [(p, 1), (q, 1)], replaces=nos[3], replaces_total=300)),   # was for Shyam
            ('old', '/api/udhar/old', {'customer_id': a, 'amount': 10, 'client_key': key()})])
        assert all(s in (200, 201) for _, s in out), out
        assert agree(shop, a) + agree(shop, b) == owed + 150 * 2 - 300 - 100 - 30 - 150 * 2 + 10
        assert stock(shop, p) == had - 2 + 2 + 1 + 2 * (2 - 1)
