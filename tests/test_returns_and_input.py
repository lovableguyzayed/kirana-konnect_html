"""Goods that come back: the customer's udhar, the galla, Home and the report must
always say the same. And: nonsense gets a clear 'no', never a server error."""
import pytest
from app import app
from test_money import shop  # noqa: F401 (fixture)

app.config['PROPAGATE_EXCEPTIONS'] = False


def _shop(shop, steps):
    pid = shop.post('/api/products', json={'name': 'Atta', 'price': 100, 'cost_price': 50, 'stock_quantity': 50}).get_json()['product']['id']
    cid = shop.post('/api/customers', json={'name': 'Kamla'}).get_json()['id']
    bill = None
    for what, *x in steps:
        if what == 'bill':
            total = 100 * x[1]
            r = shop.post('/api/bills', json={'items': [{'product_id': pid, 'name': 'Atta', 'quantity': x[1], 'unit_price': 100, 'total_price': total}],
                                              'subtotal': total, 'total_amount': total, 'payment_mode': x[0], 'customer_id': cid,
                                              **({'split': x[2]} if len(x) > 2 else {})})
            bill = r.get_json()['bill_number']
        elif what == 'pay':
            r = shop.post('/api/payments', json={'customer_id': cid, 'amount': x[0], 'payment_mode': 'cash'})
        elif what == 'return':
            line = shop.get(f'/api/bills/{bill}').get_json()['items'][0]['id']
            r = shop.post(f'/api/bills/{bill}/return', json={'items': [{'id': line, 'quantity': x[0]}], 'refund_mode': x[1]})
        else:
            r = shop.post(f'/api/bills/{bill}/cancel')
        assert r.status_code < 300, r.get_json()
    return cid, bill


@pytest.mark.parametrize('steps, udhar, galla, sale', [
    ([('bill', 'cash', 2), ('return', 1, 'cash')], 0, 100, 100),
    ([('bill', 'cash', 2), ('return', 1, 'upi')], 0, 200, 100),
    ([('bill', 'cash', 2), ('return', 2, 'cash')], 0, 0, 0),
    ([('bill', 'cash', 2), ('return', 1, 'cash'), ('cancel',)], 0, 0, 0),
    ([('bill', 'credit', 2), ('return', 1, 'cash')], 100, 0, 100),
    ([('bill', 'credit', 2), ('pay', 50), ('return', 2, 'cash')], 0, 0, 0),
    ([('bill', 'credit', 2), ('pay', 200), ('return', 1, 'cash')], 0, 100, 100),
    ([('bill', 'credit', 2), ('pay', 200), ('return', 1, 'upi')], 0, 200, 100),
    ([('bill', 'credit', 2), ('pay', 200), ('return', 2, 'cash')], 0, 0, 0),
    ([('bill', 'credit', 2), ('pay', 200), ('return', 1, 'cash'), ('return', 1, 'cash')], 0, 0, 0),
    ([('bill', 'credit', 2), ('pay', 200), ('return', 1, 'cash'), ('cancel',)], -100, 100, 0),
    ([('bill', 'credit', 2), ('pay', 200), ('return', 2, 'udhar')], -200, 200, 0),
    ([('bill', 'split', 2, {'cash': 100, 'credit': 100}), ('return', 2, 'cash')], 0, 0, 0),
    ([('bill', 'split', 2, {'cash': 100, 'credit': 100}), ('pay', 100), ('return', 2, 'cash')], 0, 0, 0),
])
def test_after_a_return_every_screen_says_the_same(shop, steps, udhar, galla, sale):
    cid, _ = _shop(shop, steps)
    ledger = shop.get(f'/api/customers/{cid}/ledger').get_json()
    home, day = shop.get('/api/dashboard/stats').get_json(), shop.get('/api/daybook').get_json()
    report = shop.get('/api/sales-data?period=daily').get_json()['data']
    assert ledger['customer']['balance'] == udhar and (ledger['entries'][0]['balance'] if ledger['entries'] else 0) == udhar
    assert day['expected_cash'] == galla
    assert home['total_sales'] == day['total_sales'] == report['totalRevenue'] == sale
    assert home['today_cash'] + home['today_online'] + home['today_udhar'] == sale
    assert report['cashReceived'] + report['udharSales'] == sale


def test_money_given_back_is_in_the_ledger_and_belongs_to_its_bill(shop):
    cid, bill = _shop(shop, [('bill', 'credit', 2), ('pay', 200), ('return', 1, 'cash')])
    back = next(x for x in shop.get(f'/api/customers/{cid}/ledger').get_json()['entries'] if x['type'] == 'back')
    assert (back['amount'], back['bill_number'], back['mode']) == (100, bill, 'cash')
    assert shop.post(f"/api/payments/{back['id']}/undo").status_code == 404
    assert [r['mode'] for r in shop.get(f'/api/bills/{bill}').get_json()['returns']] == ['cash']


@pytest.mark.parametrize('method, url, body', [
    ('post', '/api/expenses', ['x']), ('post', '/api/expenses', {'amount': 5, 'category': {'a': 1}}), ('post', '/api/products', ['x']),
    ('post', '/api/products', {'name': ['x'], 'price': 5}), ('post', '/api/suppliers', {'name': {'a': 1}}),
    ('post', '/api/customers', {'name': ['x']}), ('get', '/api/products?barcode=%00', None),
])
def test_nonsense_gets_a_clear_no(shop, method, url, body):
    r = getattr(shop, method)(url, json=body)
    assert r.status_code == 400 and r.get_json()['error']


def test_unknown_customer_and_odd_page_numbers(shop):
    for cid in ('abc', '-1', 10 ** 15, '1.5'):
        assert shop.post('/api/payments', json={'customer_id': cid, 'amount': 5}).status_code == 404
        assert shop.post('/api/udhar/old', json={'customer_id': cid, 'amount': 5}).status_code == 404
    for q in ('limit=-1', 'page=99999999999999999999', 'page=-3', 'page=1&per_page=-1'):
        assert shop.get('/api/bills?' + q).status_code == 200, q
    assert shop.get('/api/daybook?day=0001-01-01').status_code == 200
    r = shop.post('/api/expenses', data='amount=5', content_type='text/plain')
    assert r.status_code == 415 and r.is_json


def test_bill_lines_must_add_up(shop):
    def sell(**line):
        x = {'name': 'Kesar', 'quantity': 1, 'unit_price': 100, 'total_price': 100, **line}
        return shop.post('/api/bills', json={'items': [x], 'subtotal': x['total_price'], 'total_amount': x['total_price'], 'payment_mode': 'cash'}).status_code
    assert sell(quantity=5) == 400
    assert shop.post('/api/bills', data='{"items":[{"name":"a","quantity":1,"weight":1e999,"unit_price":5,"total_price":5}],"subtotal":5,"total_amount":5,"payment_mode":"cash"}',
                     content_type='application/json').status_code == 400
    assert sell(quantity=3, unit_price=3.33, total_price=10) == 201
    assert sell(quantity=0.0, unit_price=5) == 400
    assert sell(quantity=0.013, unit_price=8000, total_price=100) == 201  # "for 100 rupees": 12.5 g is written as 13 g


def test_wrong_wholesaler_entry_can_be_taken_away(shop):
    sid = shop.post('/api/suppliers', json={'name': 'Gupta'}).get_json()['id']
    shop.post(f'/api/suppliers/{sid}/entries', json={'kind': 'purchase', 'amount': 5000})
    shop.post(f'/api/suppliers/{sid}/entries', json={'kind': 'purchase', 'amount': 50000})
    wrong = next(e for e in shop.get(f'/api/suppliers/{sid}').get_json()['entries'] if e['amount'] == 50000)['id']
    assert shop.delete(f'/api/suppliers/{sid + 1}/entries/{wrong}').status_code == 404
    assert shop.delete(f'/api/suppliers/{sid}/entries/{wrong}').get_json()['balance'] == 5000


def test_sign_up_wants_a_real_number_name_and_password(client):
    good = {'owner_name': 'A', 'shop_name': 'B', 'phone': '9811100011', 'password': 'secret12'}
    for bad in ({'phone': '0000000000'}, {'password': '      '}, {'shop_name': 'x' * 400}):
        assert client.post('/api/auth/signup', json={**good, **bad}).status_code == 400
        assert 'error=1' in client.post('/signup', data={**good, **bad}).headers['Location']
