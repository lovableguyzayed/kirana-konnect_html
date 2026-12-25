"""New goods at another rate or with another date (Dec 2026). The shopkeeper
sees one stock; the app sells the old goods first in its books."""
import json
from datetime import timedelta

import app as A
from test_money import _n, bill, product, shop, stock  # noqa: F401 (shop is a fixture)


def day(n):
    return (A.ist_today() + timedelta(days=n)).isoformat()


def shown(n):
    return (A.ist_today() + timedelta(days=n)).strftime('%d/%m/%Y')


def item(c, p):
    return c.get(f'/api/products/{p["id"]}').get_json()['product']


def came(c, p):
    """[(quantity, left, rate)], the oldest first."""
    return [(x['quantity'], x['remaining'], x['cost_price']) for x in reversed(c.get(f'/api/products/{p["id"]}').get_json()['arrivals'])]


def listed(c, p):
    return next(x for x in c.get('/api/products').get_json()['products'] if x['id'] == p['id'])


def refill(c, p, n, **kw):
    r = c.post(f'/api/products/{p["id"]}/refill', json=dict(kw, quantity=n))
    assert r.status_code == 200, r.get_json()
    return r.get_json()['product']


def profit(c):
    return c.get('/api/dashboard/stats').get_json()['today_profit']


def worth(c):
    return c.get('/api/sales-data?period=daily').get_json()['data']['stockValue']


def test_old_goods_are_sold_first(shop):
    p = product(shop, 'Biscuit', 25, 10, cost_price=20, expiry_date=day(5))
    assert came(shop, p) == [] and worth(shop) == 200            # nothing changes for an item that was never refilled
    now = refill(shop, p, 20, cost_price=23, expiry_date=day(180))
    assert (now['stock_quantity'], now['cost_price'], now['sell_price'], now['expiry_date'], now['expiry_quantity']) == (30, 23, 25, shown(5), 10)
    assert came(shop, p) == [(10, 10, 20), (20, 20, 23)] and worth(shop) == 660
    assert listed(shop, p)['expiry_quantity'] == 10
    bill(shop, [(p, 4, 25)])
    assert profit(shop) == 20 and item(shop, p)['expiry_quantity'] == 6
    bill(shop, [(p, 8, 25)])                                     # 6 old ones and 2 new ones
    assert profit(shop) == 20 + 30 + 4
    now = item(shop, p)
    assert (now['stock_quantity'], now['expiry_date'], now['expiry_quantity']) == (18, shown(180), None)
    assert came(shop, p) == [(10, 0, 20), (20, 18, 23)] and worth(shop) == 18 * 23 and listed(shop, p)['expiry_quantity'] is None


def test_goods_with_an_earlier_date_and_without_a_date(shop):
    p = product(shop, 'Bread', 40, 5, cost_price=30, expiry_date=day(20))
    assert refill(shop, p, 5, expiry_date=day(3))['expiry_date'] == shown(3)      # came later, ends earlier
    bill(shop, [(p, 5, 40)])
    assert [x[1] for x in came(shop, p)] == [5, 0] and item(shop, p)['expiry_date'] == shown(20)
    assert refill(shop, p, 2)['expiry_date'] == shown(20)                          # no date typed: the same as before
    assert item(shop, p)['expiry_quantity'] is None
    loose = product(shop, 'Chawal', 50, 10, cost_price=40, is_weight_based=True)
    now = refill(shop, loose, 20, total_cost=900)
    assert now['expiry_date'] is None and came(shop, loose) == [(10, 10, 40), (20, 20, 45)]
    bill(shop, [(loose, 10.5, 50)])
    assert [x[1] for x in came(shop, loose)] == [0, 19.5]


def test_no_rate_typed_and_old_date_over(shop):
    p = product(shop, 'Doodh', 30, 4, cost_price=25, expiry_date=day(-2))
    now = refill(shop, p, 6)
    assert now['is_expired'] and now['expiry_quantity'] == 4                       # the new milk is not expired
    rows = shop.get(f'/api/products/{p["id"]}').get_json()['arrivals']
    assert [(x['cost_price'], x['cost_assumed'], x['expiry_date']) for x in rows] == [(25, True, None), (25, False, shown(-2))]
    assert rows[1]['at'] is None and rows[0]['at']
    shop.put(f'/api/products/{p["id"]}', json={'cost_price': 27})                 # the owner writes the rate later
    assert came(shop, p) == [(4, 4, 25), (6, 6, 27)]
    # Goods past their date are not sold first, they are thrown away - and only they.
    assert bill(shop, [(p, 1, 30)]).status_code == 409
    assert bill(shop, [(p, 1, 30)], confirmed=True).status_code == 201
    assert [x[1] for x in came(shop, p)] == [4, 5] and profit(shop) == 3
    now = shop.put(f'/api/products/{p["id"]}', json={'remove_expired': True}).get_json()['product']
    assert (now['stock_quantity'], now['expiry_date'], now['is_expired'], now['expiry_quantity']) == (5, None, False, None)
    assert bill(shop, [(p, 1, 30)]).status_code == 201
    alone = product(shop, 'Dahi', 30, 4, expiry_date=day(-1))
    now = shop.put(f'/api/products/{alone["id"]}', json={'remove_expired': True}).get_json()['product']
    assert (now['stock_quantity'], now['expiry_date']) == (0, None)
    assert refill(shop, alone, 3)['is_expired'] is False


def test_cancel_and_return_bring_the_right_goods_back(shop):
    p = product(shop, 'Tel', 150, 10, cost_price=100, expiry_date=day(9))
    refill(shop, p, 10, cost_price=120, expiry_date=day(99))
    first = bill(shop, [(p, 10, 150)]).get_json()['bill_number']
    second = bill(shop, [(p, 4, 150)]).get_json()['bill_number']
    assert [x[1] for x in came(shop, p)] == [0, 6] and item(shop, p)['expiry_date'] == shown(99)
    line = shop.get(f'/api/bills/{second}').get_json()['items'][0]['id']
    assert shop.post(f'/api/bills/{second}/return', json={'items': [{'id': line, 'quantity': 1}], 'refund_mode': 'cash'}).status_code == 200
    assert [x[1] for x in came(shop, p)] == [0, 7]
    assert shop.post(f'/api/bills/{first}/cancel').status_code == 200
    assert [x[1] for x in came(shop, p)] == [10, 7] and item(shop, p)['expiry_date'] == shown(9) and stock(shop, p) == 17
    # A bill from before the first refill: its goods have no place of their own yet.
    q = product(shop, 'Namak', 20, 10, cost_price=10)
    old = bill(shop, [(q, 4, 20)]).get_json()['bill_number']
    refill(shop, q, 5, cost_price=12)
    shop.post(f'/api/bills/{old}/cancel')
    assert came(shop, q) == [(10, 10, 10), (5, 5, 12)] and stock(shop, q) == 15
    # All sold, then a bill is cancelled.
    r = product(shop, 'Cheeni', 50, 0, cost_price=40)
    refill(shop, r, 3, cost_price=44)
    last = bill(shop, [(r, 3, 50)]).get_json()['bill_number']
    shop.post(f'/api/bills/{last}/cancel')
    assert came(shop, r) == [(3, 3, 44)] and stock(shop, r) == 3


def test_stock_and_date_changed_by_hand(shop):
    p = product(shop, 'Sabun', 40, 10, cost_price=30, expiry_date=day(10))
    refill(shop, p, 20, cost_price=32, expiry_date=day(200))
    put = lambda **kw: shop.put(f'/api/products/{p["id"]}', json=kw).get_json()['product']
    put(stock_quantity=25)                                        # sold without a bill: old ones are gone
    assert [x[1] for x in came(shop, p)] == [5, 20]
    put(stock_quantity=33)                                        # more came than was typed
    assert came(shop, p) == [(10, 5, 30), (28, 28, 32)]
    assert put(stock_quantity=10)['expiry_date'] == shown(10)     # far less: the last delivery was typed wrong
    assert [x[1] for x in came(shop, p)] == [5, 5]
    assert put(expiry_date=day(300))['expiry_date'] == shown(300) and item(shop, p)['expiry_quantity'] is None
    assert put(expiry_date=None)['expiry_date'] is None
    assert put(name='Sabun bada', expiry_date=None)['expiry_date'] is None
    put(stock_quantity=0)
    put(stock_quantity=8)                                         # nothing was left: the item starts again
    refill(shop, p, 2, cost_price=35)
    assert came(shop, p)[-2:] == [(8, 8, 32), (2, 2, 35)] and stock(shop, p) == 10
    bill(shop, [(p, 9, 40)])
    assert came(shop, p)[-2:] == [(8, 0, 32), (2, 1, 35)] and profit(shop) == 8 * 8 + 5


def test_selling_more_than_the_book_says(shop):
    p = product(shop, 'Chips', 10, 2, cost_price=7)
    refill(shop, p, 2, cost_price=8)
    assert bill(shop, [(p, 6, 10)], confirmed=True).status_code == 201
    assert [x[1] for x in came(shop, p)] == [0, 0] and stock(shop, p) == 0 and profit(shop) == 60 - 6 * 7.5
    two = product(shop, 'Pen', 10, 3, cost_price=5)
    refill(shop, two, 3, cost_price=6)
    bill(shop, [(two, 2, 10), (two, 2, 10)])                      # the same item on two lines
    assert [x[1] for x in came(shop, two)] == [0, 2]


def test_staff_see_no_rates_and_shops_stay_apart(shop, flask_app):
    p = product(shop, 'Ghee', 500, 1, cost_price=400)
    refill(shop, p, 1, cost_price=420)
    _n[0] += 1
    other = flask_app.test_client()
    other.post('/signup', data={'owner_name': 'N', 'phone': f'70000{_n[0]:05d}', 'password': 'secret123', 'shop_name': 'Other'})
    q = product(other, 'Ghee', 500, 2, cost_price=10)
    refill(other, q, 1, cost_price=20)
    assert worth(shop) == 820 and worth(other) == 40
    assert other.get(f'/api/products/{p["id"]}').status_code == 404
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    d = shop.get(f'/api/products/{p["id"]}').get_json()
    assert d['arrivals'] == [] and d['product']['cost_price'] is None
    assert refill(shop, p, 2, cost_price=1)['stock_quantity'] == 4
    shop.post('/api/staff-mode/unlock', json={'pin': '4321'})
    assert came(shop, p)[-1] == (2, 2, 420)


def test_backup_keeps_what_came_when(shop, flask_app):
    p = product(shop, 'Dal', 100, 10, cost_price=80, expiry_date=day(30))
    refill(shop, p, 10, cost_price=90, expiry_date=day(300))
    bill(shop, [(p, 3, 100)])
    dump = json.loads(shop.get('/export/backup.json').data)
    _n[0] += 1
    other = flask_app.test_client()
    other.post('/signup', data={'owner_name': 'N', 'phone': f'70000{_n[0]:05d}', 'password': 'secret123', 'shop_name': 'New phone'})
    assert other.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200
    q = other.get('/api/products').get_json()['products'][0]
    assert came(other, q) == came(shop, p) == [(10, 7, 80), (10, 10, 90)] and q['expiry_quantity'] == 7
    dump.pop('stock_in')                                          # a file from before this version
    assert other.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200
    q = other.get('/api/products').get_json()['products'][0]
    assert came(other, q) == [] and q['stock_quantity'] == 17 and refill(other, q, 1)['stock_quantity'] == 18
    assert came(other, q) == [(17, 17, 90), (1, 1, 90)]
    shop.delete(f'/api/products/{p["id"]}')
    with flask_app.app_context():
        assert A.StockIn.query.filter_by(product_id=int(p['id'])).count() == 0
