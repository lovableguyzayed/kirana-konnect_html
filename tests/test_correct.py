"""A wrong bill is corrected ("Bill sudharo"): cancelled and made again in one go, both or none."""
import datetime as dt
import threading
import uuid

import pytest

import app as A
from test_money import customer, due, shop  # noqa: F401  (shop is a fixture)
from test_offers import goods, report, sell


def get(c, no):
    return c.get('/api/bills/' + no).get_json()


def again(c, no, lines, was=None, **kw):
    """The bill `no` once more with these lines: (item, name, quantity, price)."""
    items = [{'product_id': i, 'name': n, 'quantity': q, 'unit_price': p, 'total_price': q * p} for i, n, q, p in lines]
    total = sum(x['total_price'] for x in items)
    body = dict({'payment_mode': 'cash', 'subtotal': total, 'total_amount': total, 'items': items, 'client_key': str(uuid.uuid4()),
                 'replaces': no, 'replaces_total': get(c, no).get('total_amount') if was is None else was}, **kw)
    return c.post('/api/bills', json=body)


def left(c, pid):
    return c.get(f'/api/products/{pid}').get_json()['product']['stock_quantity']


def galla(c):
    d = c.get('/api/daybook?day=today').get_json()
    return d['expected_cash']


def test_one_bill_in_place_of_the_other(shop):
    rice, dal = goods(shop, 'Chawal', 500, 450), goods(shop, 'Dal', 100, 80)
    no = sell(shop, [(rice, 'Chawal', 3, 500, 0), (dal, 'Dal', 1, 100, 0)])
    before = galla(shop)
    r = again(shop, no, [(rice, 'Chawal', 2, 500), (dal, 'Dal', 1, 100)])
    assert r.status_code == 201
    new, old = get(shop, r.get_json()['bill_number']), get(shop, no)
    assert (new['total_amount'], new['payment_status']) == (1100, 'paid') and old['payment_status'] == 'cancelled'
    assert new['replaces'] == {'number': no, 'total': 1600} and old['replaced_by'] == {'number': new['bill_number'], 'total': 1100}
    assert new['replaced_by'] is None and old['replaces'] is None and old['returns'][0]['note'] == 'Bill corrected'
    assert (left(shop, rice), left(shop, dal)) == (48, 49)                       # 50 of each at the start
    d, by = report(shop)
    assert (d['totalRevenue'], d['totalBills'], d['totalProfit']) == (1100, 1, 120) and by['Chawal']['quantity'] == 2
    assert galla(shop) == before - 500


def test_all_of_the_stock_was_on_the_wrong_bill(shop):
    p = shop.post('/api/products', json={'name': 'Ghee', 'price': 600, 'cost_price': 500, 'stock_quantity': 2}).get_json()['product']['id']
    no = sell(shop, [(p, 'Ghee', 2, 600, 0)])
    assert left(shop, p) == 0
    assert again(shop, no, [(p, 'Ghee', 2, 590)]).status_code == 201 and left(shop, p) == 0
    # Still asked when it is really too much - and then nothing has changed.
    no = [b['bill_number'] for b in shop.get('/api/bills').get_json()['bills'] if b['payment_status'] == 'paid'][0]
    r = again(shop, no, [(p, 'Ghee', 5, 590)])
    assert r.status_code == 409 and r.get_json()['problems'][0]['stock'] == 2
    assert get(shop, no)['payment_status'] == 'paid' and get(shop, no)['returns'] == [] and left(shop, p) == 0
    assert again(shop, no, [(p, 'Ghee', 5, 590)], confirmed=True).status_code == 201


def test_udhar_goes_to_the_right_customer(shop):
    ram, shyam = customer(shop, 'Ram'), customer(shop, 'Shyam')
    p = goods(shop, 'Atta', 250, 200)
    no = sell(shop, [(p, 'Atta', 2, 250, 0)], payment_mode='credit', customer_id=ram)
    shop.post('/api/payments', json={'customer_id': ram, 'amount': 100})
    assert due(shop, ram) == 400
    r = again(shop, no, [(p, 'Atta', 1, 250)], payment_mode='credit', customer_id=shyam)
    assert r.status_code == 201 and due(shop, shyam) == 250 and due(shop, ram) == -100     # what Ram paid stays his
    # From udhar to cash: nobody owes it any more.
    assert again(shop, r.get_json()['bill_number'], [(p, 'Atta', 1, 250)]).status_code == 201
    assert due(shop, shyam) == 0 and left(shop, p) == 49


def test_after_a_part_came_back(shop):
    p = goods(shop, 'Atta', 250, 200)
    no = sell(shop, [(p, 'Atta', 3, 250, 0)])
    start = galla(shop)
    opened = get(shop, no)
    shop.post(f'/api/bills/{no}/return', json={'items': [{'id': opened['items'][0]['id'], 'quantity': 1}]})
    # Opened before the goods came back: refused, the numbers on that phone are old.
    r = again(shop, no, [(p, 'Atta', 3, 250)], was=opened['total_amount'])
    assert r.status_code == 409 and r.get_json()['error'] == 'This bill has changed. Open it again.'
    assert again(shop, no, [(p, 'Atta', 2, 240)]).status_code == 201
    assert left(shop, p) == 48 and galla(shop) == start - 750 + 480 and report(shop)[0]['totalRevenue'] == 480


def test_only_once_and_only_a_bill_that_counts(shop, auth):
    p = goods(shop, 'Atta', 250, 200)
    no, key = sell(shop, [(p, 'Atta', 1, 250, 0)]), str(uuid.uuid4())
    a = again(shop, no, [(p, 'Atta', 2, 250)], client_key=key)
    b = again(shop, no, [(p, 'Atta', 2, 250)], client_key=key, was=250)          # the answer was lost
    assert b.status_code == 200 and b.get_json()['bill_number'] == a.get_json()['bill_number'] and left(shop, p) == 48
    c = again(shop, no, [(p, 'Atta', 3, 250)], was=250)
    assert c.status_code == 409 and c.get_json()['error'] == 'This bill was already corrected or cancelled.'
    assert again(shop, 'KK0-2026-99999', [(p, 'Atta', 1, 250)], was=250).status_code == 409
    good = a.get_json()['bill_number']
    assert again(auth, good, [(None, 'Kuch', 1, 5)], was=500).status_code == 409 and get(shop, good)['payment_status'] == 'paid'  # another shop
    assert left(shop, p) == 48 and report(shop)[0]['totalBills'] == 1


def test_a_mistake_in_the_new_bill_leaves_the_old_one(shop):
    p = goods(shop, 'Atta', 250, 200)
    no = sell(shop, [(p, 'Atta', 1, 250, 0)])
    for bad in ({'total_amount': 9}, {'payment_mode': 'credit'}, {'offer_code': 'NAHIHAI'}, {'items': []}):
        assert again(shop, no, [(p, 'Atta', 2, 250)], **bad).status_code == 400, bad
    assert get(shop, no)['payment_status'] == 'paid' and left(shop, p) == 49


def test_staff_can_not_correct(shop):
    p = goods(shop, 'Atta', 250, 200)
    no = sell(shop, [(p, 'Atta', 1, 250, 0)])
    assert shop.post('/api/staff-mode/lock', json={'pin': '4321'}).status_code == 200
    assert again(shop, no, [(p, 'Atta', 1, 250)]).status_code == 403
    shop.post('/api/staff-mode/unlock', json={'pin': '4321'})
    assert get(shop, no)['payment_status'] == 'paid'


def test_a_bill_of_yesterday(shop, flask_app):
    p = goods(shop, 'Atta', 250, 200)
    no = sell(shop, [(p, 'Atta', 2, 250, 0)])
    with flask_app.app_context():
        A.Bill.query.filter_by(bill_number=no).update({'created_at': dt.datetime.utcnow() - dt.timedelta(days=1)})
        A.db.session.commit()
    was = shop.get(f'/api/daybook?day={(A.ist_today() - dt.timedelta(days=1)).isoformat()}').get_json()['expected_cash']
    assert again(shop, no, [(p, 'Atta', 1, 250)]).status_code == 201
    assert shop.get(f'/api/daybook?day={(A.ist_today() - dt.timedelta(days=1)).isoformat()}').get_json()['expected_cash'] == was  # that day is counted already
    assert galla(shop) == 250 - 500


def test_the_link_is_in_the_backup(shop, flask_app):
    p = goods(shop, 'Atta', 250, 200)
    no = sell(shop, [(p, 'Atta', 1, 250, 0)])
    new = again(shop, no, [(p, 'Atta', 2, 250)]).get_json()['bill_number']
    dump = shop.get('/export/backup.json').get_json()
    assert shop.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200
    assert get(shop, new)['replaces']['number'] == no and get(shop, no)['replaced_by']['number'] == new
    for b in dump['bills']:
        b.pop('replaces')  # a file from before
    assert shop.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200 and get(shop, new)['replaces'] is None


@pytest.mark.skipif('postgresql' not in A.app.config['SQLALCHEMY_DATABASE_URI'], reason='SQLite takes one writer at a time')
@pytest.mark.parametrize('other', ['correct', 'cancel', 'sell'])
def test_two_phones_at_the_same_moment(shop, flask_app, other):
    a, b = goods(shop, 'Atta', 250, 200), goods(shop, 'Besan', 100, 80)
    cookie, name = shop.get_cookie('session'), flask_app.config['SESSION_COOKIE_NAME']
    for _ in range(6):
        no = sell(shop, [(b, 'Besan', 1, 100, 0), (a, 'Atta', 1, 250, 0)])
        had, money, go, out = (left(shop, a), left(shop, b)), galla(shop), threading.Barrier(4), []

        def run(i):
            c = flask_app.test_client()
            c.set_cookie(name, cookie.value)
            go.wait()
            if i == 0 or other == 'correct':
                out.append(('correct', again(c, no, [(a, 'Atta', 2, 250), (b, 'Besan', 1, 100)], was=350).status_code))
            elif other == 'cancel':
                out.append(('cancel', c.post(f'/api/bills/{no}/cancel').status_code))
            else:
                items = [{'product_id': x, 'name': n, 'quantity': 1, 'unit_price': p, 'total_price': p} for x, n, p in ((b, 'Besan', 100), (a, 'Atta', 250))]
                out.append(('sell', c.post('/api/bills', json={'payment_mode': 'cash', 'subtotal': 350, 'total_amount': 350, 'items': items}).status_code))
        ts = [threading.Thread(target=run, args=(i,)) for i in range(4)]
        [t.start() for t in ts]; [t.join() for t in ts]
        good = [k for k, s in out if s in (200, 201)]
        assert not [s for _, s in out if s >= 500], out
        if other == 'sell':
            assert len(good) == 4 and (left(shop, a), left(shop, b)) == (had[0] - 4, had[1] - 3) and galla(shop) == money + 250 + 3 * 350
        else:
            assert len(good) == 1, out
            corrected = good == ['correct']
            assert (left(shop, a), left(shop, b)) == ((had[0] - 1, had[1]) if corrected else (had[0] + 1, had[1] + 1)), out
            assert galla(shop) == money + (250 if corrected else -350)
