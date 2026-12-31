"""The server's part of the design of December 2026: Home strip, old bills, old udhar,
goods with the wholesaler they came from, the report of any days."""
import datetime as dt

import app as A
from test_money import shop  # noqa: F401  (a fixture)
from test_offers import goods, sell

DAY = 86400


def day(n=0):
    return (A.ist_today() + dt.timedelta(days=n)).isoformat()


def maker(c, name='Gupta Traders'):
    return c.post('/api/suppliers', json={'name': name}).get_json()['id']


def came(c, item, **kw):
    return c.post(f'/api/products/{item}/refill', json=kw)


def stock(c, item):
    return c.get(f'/api/products/{item}').get_json()['product']['stock_quantity']


def test_home_counts_what_expires_soon(shop):
    for n, exp in enumerate((-1, 0, 30, 31, None)):
        goods(shop, f'Item {n}', 10, 8, expiry_date=day(exp) if exp is not None else None)
    d = shop.get('/api/dashboard/stats').get_json()
    assert (d['expired_products'], d['expiring_products']) == (1, 2)


def test_old_bills_by_item_way_of_paying_and_day(shop):
    tea, soap, oil = goods(shop, 'Red Label Tea', 260, 230), goods(shop, 'Lifebuoy', 35, 30), goods(shop, 'Sarson Tel', 160, 140)
    a = sell(shop, [(tea, 'Red Label Tea', 1, 260, 0), (soap, 'Lifebuoy', 1, 35, 0), (oil, 'Sarson Tel', 1, 160, 0)])
    b = sell(shop, [(soap, 'Lifebuoy', 2, 35, 0)], payment_mode='online')
    c = sell(shop, [(oil, 'Sarson Tel', 1, 160, 0)], age_seconds=DAY)

    def ask(q):
        d = shop.get('/api/bills?page=1&per_page=30&' + q).get_json()
        return [x['bill_number'] for x in d['bills']], d['sum']
    assert ask('q=lifebuoy') == ([b, a], 525)
    assert ask('mode=cash') == ([a, c], 615) and ask('mode=online') == ([b], 70)
    assert ask('day=today') == ([b, a], 525) and ask('day=yesterday') == ([c], 160) == ask('day=' + day(-1))
    rows = {x['bill_number']: x for x in shop.get('/api/bills?page=1&per_page=30').get_json()['bills']}
    assert rows[a]['goods'] == ['Red Label Tea', 'Lifebuoy'] and rows[a]['item_count'] == 3
    # one page only, but the sum of all of them; a cancelled bill is no sale
    assert shop.get('/api/bills?page=1&per_page=1').get_json()['sum'] == 685
    shop.post(f'/api/bills/{b}/cancel', json={})
    assert ask('mode=online') == ([], 0) and ask('day=today')[1] == 455


def test_staff_do_not_get_sums(shop):
    goods(shop, 'Atta', 48, 41)
    assert shop.get('/api/products').get_json()['worth'] == 50 * 41
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert shop.get('/api/products').get_json()['worth'] is None
    assert 'sum' not in shop.get('/api/bills?page=1&per_page=30').get_json()


def test_udhar_older_than_30_days(shop):
    cid = shop.post('/api/customers', json={'name': 'Ramesh', 'phone': '9811100001'}).get_json()['id']

    def old():
        r = [c for c in shop.get('/api/customers/with-balance?all=1').get_json()['customers'] if str(c['id']) == str(cid)][0]
        return r['old_due'], r['balance']
    shop.post('/api/udhar', json={'customer_id': cid, 'amount': 500, 'age_seconds': 40 * DAY})
    shop.post('/api/udhar', json={'customer_id': cid, 'amount': 200, 'age_seconds': 5 * DAY})
    assert old() == (500, 700)
    pay = lambda n: shop.post('/api/payments', json={'customer_id': cid, 'amount': n, 'payment_mode': 'cash'})
    assert pay(300).status_code < 300 and old() == (200, 400)   # the oldest is paid first
    assert pay(300).status_code < 300 and old() == (0, 100)


def test_goods_and_the_money_for_them_together(shop):
    atta, s = goods(shop, 'Atta', 48, 41), maker(shop)
    r = came(shop, atta, quantity=10, total_cost=400, supplier_id=s, paid='udhar')
    assert r.status_code == 200, r.get_json()
    d = shop.get(f'/api/suppliers/{s}').get_json()
    assert stock(shop, atta) == 60 and d['balance'] == 400
    assert [(e['kind'], e['amount']) for e in d['entries']] == [('purchase', 400)] and 'Atta' in d['entries'][0]['note']
    before = shop.get('/api/daybook?day=today').get_json()
    assert came(shop, atta, quantity=5, cost_price=40, supplier_id=s, paid='cash').status_code == 200
    after = shop.get('/api/daybook?day=today').get_json()
    assert shop.get(f'/api/suppliers/{s}').get_json()['balance'] == 400
    assert after['supplier_paid_cash'] == 200 and before['expected_cash'] - after['expected_cash'] == 200
    came(shop, atta, quantity=5, cost_price=40, supplier_id=s, paid='upi')
    assert shop.get('/api/daybook?day=today').get_json()['expected_cash'] == after['expected_cash']


def test_goods_or_money_never_only_one(shop):
    atta, s = goods(shop, 'Atta', 48, 41), maker(shop)
    for bad in ({'supplier_id': 99999, 'total_cost': 50}, {'supplier_id': 'x', 'total_cost': 50}, {'supplier_id': s},
                {'supplier_id': s, 'total_cost': 50, 'paid': 'gold'}):
        assert came(shop, atta, quantity=5, **bad).status_code == 400, bad
    assert stock(shop, atta) == 50 and shop.get(f'/api/suppliers/{s}').get_json()['entries'] == []


def test_the_same_goods_sent_twice(shop):
    atta, s = goods(shop, 'Atta', 48, 41), maker(shop)
    for _ in range(2):
        r = shop.post(f'/api/products/{atta}/refill', headers={'X-Once': 'goods-key-000001'}, json={'quantity': 10, 'total_cost': 400, 'supplier_id': s, 'paid': 'udhar'})
        assert r.status_code == 200
    assert stock(shop, atta) == 60 and shop.get(f'/api/suppliers/{s}').get_json()['balance'] == 400


def test_a_wholesaler_of_another_shop(shop, flask_app):
    s = maker(shop)
    other = flask_app.test_client()
    other.post('/signup', data={'shop_name': 'B', 'owner_name': 'B', 'phone': '9822200002', 'password': 'secret123'})
    mine = goods(other, 'Atta', 48, 41)
    assert came(other, mine, quantity=5, total_cost=50, supplier_id=s).status_code == 400
    assert stock(other, mine) == 50 and shop.get(f'/api/suppliers/{s}').get_json()['entries'] == []


def test_staff_count_goods_in_without_the_account(shop):
    atta, s = goods(shop, 'Atta', 48, 41), maker(shop)
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert came(shop, atta, quantity=5, total_cost=50, supplier_id=s, paid='cash').status_code == 200
    shop.post('/api/staff-mode/unlock', json={'pin': '4321'})
    assert stock(shop, atta) == 55 and shop.get(f'/api/suppliers/{s}').get_json()['entries'] == []


def test_a_wrong_wholesaler_entry_is_taken_away(shop):
    s = maker(shop)
    shop.post(f'/api/suppliers/{s}/entries', json={'kind': 'purchase', 'amount': 500})
    e = shop.get(f'/api/suppliers/{s}').get_json()['entries'][0]['id']
    assert shop.delete(f'/api/suppliers/{s}/entries/{e}').get_json()['balance'] == 0


def test_report_of_any_days_next_to_the_days_before(shop):
    tea = goods(shop, 'Tea', 100, 80)
    for n, days in ((1, 0), (2, 1), (3, 2), (4, 3)):
        sell(shop, [(tea, 'Tea', n, 100, 0)], age_seconds=days * DAY + 1)

    def rep(q):
        return shop.get('/api/sales-data?period=' + q).get_json()['data']
    d = rep(f'custom&from={day(-1)}')
    assert (d['totalRevenue'], d['before']['amount']) == (200, 300) and d['from'] == d['to']
    d = rep(f'custom&from={day(-2)}&to={day(-1)}')
    assert (d['totalRevenue'], d['before']['amount']) == (500, 400)
    assert rep(f'custom&from={day(-1)}&to={day(-2)}')['totalRevenue'] == 500        # typed the wrong way round
    assert rep(f'custom&from={day(5)}')['to'] == A.ist_today().strftime('%d/%m/%Y')  # no days to come
    assert rep('yesterday')['before']['amount'] == 300


def test_today_is_compared_with_the_same_hours(shop):
    tea = goods(shop, 'Tea', 100, 80)
    sell(shop, [(tea, 'Tea', 1, 100, 0)])
    sell(shop, [(tea, 'Tea', 2, 100, 0)], age_seconds=DAY + 60)   # yesterday, a little earlier than now
    sell(shop, [(tea, 'Tea', 5, 100, 0)], age_seconds=DAY - 120)  # yesterday, a little later than now
    b = shop.get('/api/sales-data?period=daily').get_json()['data']['before']
    now = dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)
    if 5 < now.hour * 60 + now.minute < 1435:  # at midnight these minutes fall on another day
        assert b['amount'] == 200 and b['same_hours']
