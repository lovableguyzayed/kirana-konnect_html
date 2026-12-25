"""Offers: for everybody (by itself), with a code (sent on WhatsApp), and to whom they may go."""
import datetime as dt

import pytest

import app as A
from test_bill_options import get, pdf_text
from test_money import bill, customer, product, shop, stock  # noqa: F401  (shop is a fixture)


def code(c, **kw):
    r = c.post('/api/offer-codes', json=kw)
    assert r.status_code == 201, r.get_json()
    return r.get_json()['offer']


def sale(c, lines, offs, by=None, whole=0, own=0, **kw):
    """lines as in bill(); offs = rupees off per line; by = the code; its lines are those of `mine`."""
    mine = kw.pop('mine', [])
    items = [{'product_id': p['id'], 'name': p['name'], 'quantity': q, 'unit_price': rate, 'total_price': round(q * rate, 2),
              'offer_off': off or None, 'offer_code': i in mine} for i, ((p, q, rate), off) in enumerate(zip(lines, offs))]
    sub = round(sum(i['total_price'] for i in items), 2)
    less = round(sum(offs) + whole + own, 2)
    return c.post('/api/bills', json=dict({'payment_mode': 'cash', 'subtotal': sub, 'items': items, 'discount_amount': less,
                                           'total_amount': round(sub - less, 2), 'offer_code': by, 'offer_off': whole or None}, **kw))


def today(n=0):
    return (A.ist_today() + dt.timedelta(days=n)).isoformat()


def test_bill_remembers_the_offer_of_each_line(shop):
    dahi, chawal = product(shop, 'Dahi', 50, 10), product(shop, 'Chawal', 100, 10)
    assert shop.put(f"/api/products/{dahi['id']}", json={'offer_percent': 20}).status_code == 200
    b = get(shop, sale(shop, [(dahi, 2, 50), (chawal, 1, 100)], [20, 0], own=5))
    assert [i['offer_off'] for i in b['items']] == [20, None] and b['discount_amount'] == 25 and b['total_amount'] == 175
    assert b['offer_code'] is None and b['items'][0]['offer_code'] is None
    text = pdf_text(shop, b)
    assert text.count('Offer') == 2 and 'Discount' in text        # under the item, and in the sums
    # More off by offers than the whole discount is not possible.
    assert sale(shop, [(dahi, 2, 50)], [60], own=-50).status_code == 400


def test_code_for_one_item(shop):
    dahi, chawal = product(shop, 'Dahi', 50, 50), product(shop, 'Chawal', 100, 50)
    o = code(shop, code='dahi20', product_id=dahi['id'], percent=20, min_total=100, ends_on=today(7))
    assert (o['code'], o['percent'], o['rupees'], o['used']) == ('DAHI20', 20, None, 0)
    good = sale(shop, [(dahi, 2, 50), (chawal, 1, 100)], [20, 0], 'DAHI20', mine=[0])
    b = get(shop, good)
    assert (b['offer_code'], b['offer_off'], b['total_amount']) == ('DAHI20', None, 180)
    assert (b['items'][0]['offer_off'], b['items'][0]['offer_code'], b['items'][1]['offer_code']) == (20, 'DAHI20', None)
    assert 'DAHI20' in pdf_text(shop, b)
    now = shop.get('/api/offer-codes').get_json()['codes'][0]
    assert (now['used'], now['given']) == (1, 20)
    why = lambda r: (r.status_code, r.get_json().get('error'))
    assert why(sale(shop, [(dahi, 1, 50)], [10], 'DAHI20', mine=[0])) == (400, 'The bill is too small for this offer code')
    assert why(sale(shop, [(chawal, 1, 100)], [20], 'DAHI20', mine=[0])) == (400, 'This offer code does not fit this bill')
    assert why(sale(shop, [(chawal, 1, 100)], [0], 'DAHI20'))[1] == 'The item of this offer code is not in the bill'
    assert why(sale(shop, [(dahi, 2, 50)], [40], 'DAHI20', mine=[0]))[1] == 'This offer code does not fit this bill'      # more than promised
    assert why(sale(shop, [(dahi, 2, 50)], [20], 'DAHI99', mine=[0]))[1] == 'This offer code does not exist or was stopped'
    before = stock(shop, dahi)
    assert before == 48                                               # refused bills took nothing out
    shop.post(f"/api/bills/{b['bill_number']}/cancel")
    assert shop.get('/api/offer-codes').get_json()['codes'][0]['used'] == 0


def test_code_for_the_whole_bill_and_its_end(shop, monkeypatch):
    a = product(shop, 'Atta', 300, 50)
    code(shop, code='BILL50', rupees=50, min_total=500, ends_on=today())
    b = get(shop, sale(shop, [(a, 2, 300)], [0], 'bill50', whole=50, own=10))
    assert (b['offer_code'], b['offer_off'], b['discount_amount'], b['total_amount']) == ('BILL50', 50, 60, 540)
    assert sale(shop, [(a, 1, 300)], [0], 'BILL50', whole=50).status_code == 400
    assert sale(shop, [(a, 2, 300)], [0], 'BILL50', whole=80).status_code == 400
    offer_id = shop.get('/api/offer-codes').get_json()['codes'][0]['id']
    # Tomorrow it is over; a sale of today that comes later (no internet) still counts.
    real = A.ist_today
    monkeypatch.setattr(A, 'ist_today', lambda: real() + dt.timedelta(days=1))
    assert shop.get('/api/offer-codes').get_json()['codes'] == []
    monkeypatch.setattr(A, 'ist_today', real)
    assert shop.delete(f'/api/offer-codes/{offer_id}').status_code == 200
    assert shop.get('/api/offer-codes').get_json()['codes'] == []
    assert sale(shop, [(a, 2, 300)], [0], 'BILL50', whole=50).status_code == 400
    late = get(shop, sale(shop, [(a, 2, 300)], [0], 'BILL50', whole=50, age_seconds=3600))   # already happened: saved
    assert late['total_amount'] == 550


def test_codes_are_checked(shop):
    p = product(shop, 'Dahi', 50, 10)
    bad = lambda **kw: shop.post('/api/offer-codes', json=kw).status_code == 400
    assert bad(code='AB', percent=10) and bad(code='A B C', percent=10) and bad(code='दही२०', percent=10)
    assert bad(code='DAHI', percent=95) and bad(code='DAHI') and bad(code='DAHI', percent=10, rupees=5)
    assert bad(code='DAHI', percent=10, ends_on=today(-1)) and bad(code='DAHI', percent=10, product_id=99999999999)
    assert bad(code='DAHI', rupees=100, min_total=100)
    code(shop, code='DAHI', percent=10, product_id=p['id'])
    assert bad(code='dahi', percent=15)                                # still running
    # Item gone: its offer too.
    assert shop.delete(f"/api/products/{p['id']}").status_code == 200
    assert shop.get('/api/offer-codes').get_json()['codes'] == []


def test_returned_item_takes_its_own_offer_back(shop):
    """Dahi 100 with 20 off + chawal 900: the dahi goes back for the 80 that were paid."""
    dahi, chawal = product(shop, 'Dahi', 50, 10), product(shop, 'Chawal', 900, 10)
    shop.put(f"/api/products/{dahi['id']}", json={'offer_percent': 20})
    b = get(shop, sale(shop, [(dahi, 2, 50), (chawal, 1, 900)], [20, 0]))
    r = shop.post(f"/api/bills/{b['bill_number']}/return", json={'items': [{'id': b['items'][0]['id'], 'quantity': 1}]}).get_json()
    after = shop.get('/api/bills/' + b['bill_number']).get_json()
    assert r['refund_amount'] == 40 and (after['discount_amount'], after['total_amount']) == (10, 940) and after['items'][0]['offer_off'] == 10
    r = shop.post(f"/api/bills/{b['bill_number']}/return", json={'items': [{'id': b['items'][1]['id'], 'quantity': 1}]}).get_json()
    assert r['refund_amount'] == 900 and shop.get('/api/bills/' + b['bill_number']).get_json()['total_amount'] == 40


def test_gst_counts_the_price_after_the_offer_of_each_item(shop):
    """5% on 80 (100 with 20 off) and 18% on 118, both inside the price."""
    a, b = product(shop, 'Dahi', 100, 10), product(shop, 'Sabun', 118, 10)
    items = [{'product_id': p['id'], 'name': p['name'], 'quantity': 1, 'unit_price': r, 'total_price': r, 'gst_rate': g, 'hsn_code': h, 'offer_off': o}
             for p, r, g, h, o in ((a, 100, 5, '0403', 20), (b, 118, 18, '3401', None))]
    got = get(shop, shop.post('/api/bills', json={'payment_mode': 'cash', 'subtotal': 218, 'discount_amount': 20, 'total_amount': 198, 'tax_inclusive': True, 'items': items}))
    assert got['tax_amount'] == round(80 * 5 / 105 + 18, 2)
    rows = shop.get('/export/gst.csv').data.decode('utf-8-sig')
    assert '3401,18%,100.0,9.0,9.0,18.0,118.0' in rows and '0403,5%,76.19,1.9,1.9,3.81,80.0' in rows, rows


def test_staff_may_use_a_code_but_not_make_one(shop):
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    shop.post('/api/staff-mode/unlock', json={'pin': '4321'})
    p = product(shop, 'Dahi', 50, 50)
    o = code(shop, code='DAHI40', product_id=p['id'], percent=40)
    assert shop.post('/api/staff-mode/lock', json={'pin': '4321'}).status_code == 200
    assert sale(shop, [(p, 2, 50)], [40], 'DAHI40', mine=[0]).status_code == 201       # more than the 10% of staff, but the owner's offer
    assert sale(shop, [(p, 2, 50)], [40]).status_code == 403                            # the same without a code
    assert sale(shop, [(p, 2, 50)], [40], 'DAHI40', mine=[0], own=20).status_code == 403
    assert shop.post('/api/offer-codes', json={'code': 'MERA', 'percent': 50}).status_code == 403
    assert shop.delete(f"/api/offer-codes/{o['id']}").status_code == 403
    assert shop.get('/api/offers/people').status_code == 403 and shop.post('/api/auth/channel', json={'url': ''}).status_code == 403
    assert shop.get('/offers').status_code == 302
    seen = shop.get('/api/offer-codes').get_json()['codes'][0]
    assert seen['code'] == 'DAHI40' and seen['given'] == 0


def test_only_who_said_yes_gets_offers(shop):
    p, other = product(shop, 'Dahi', 50, 100), product(shop, 'Atta', 300, 100)
    yes = customer(shop, 'Suresh', phone='9811111111', offers=True)
    not_asked = customer(shop, 'Mahesh', phone='9822222222')
    no_number = customer(shop, 'Ramesh')
    customer(shop, 'Dinesh', phone='9833333333')                                     # did not buy, was not asked: not listed
    fan = customer(shop, 'Ganesh', phone='9844444444', offers=True)
    for who in (yes, yes, not_asked, no_number):
        assert bill(shop, [(p, 1, 50)], customer_id=who).status_code == 201
    bill(shop, [(other, 1, 300)], customer_id=fan)
    d = shop.get(f"/api/offers/people?items={p['id']},abc,99999999999999").get_json()
    assert [(x['name'], x['offers'], sum(b['times'] for b in x['bought'])) for x in d['people']] == [('Suresh', True, 2), ('Ganesh', True, 0), ('Mahesh', False, 1)]
    assert d['no_phone'] == 1
    # Not asked: nothing can be marked as sent. Then yes, sent, and "no more" (BAND).
    url = f'/api/customers/{not_asked}/offers'
    assert shop.post(url, json={'sent': True}).status_code == 409
    assert shop.post(url, json={'yes': True}).get_json()['offers'] is True
    assert shop.post(url, json={'sent': True}).get_json()['offer_sent_at'].endswith('Z')
    assert shop.post(url, json={'yes': False}).get_json()['offers'] is False
    # Changing the name alone does not touch it; the tick in the form does.
    row = lambda i: [c for c in shop.get('/api/customers/with-balance?all=1').get_json()['customers'] if c['id'] == i][0]
    shop.put(f'/api/customers/{yes}', json={'name': 'Suresh Kumar', 'phone': '9811111111'})
    assert row(yes)['offers'] is True
    shop.put(f'/api/customers/{yes}', json={'name': 'Suresh Kumar', 'phone': '9811111111', 'offers': False})
    assert row(yes)['offers'] is False


def test_other_shops_see_nothing(shop, auth):
    p = product(shop, 'Dahi', 50, 10)
    o = code(shop, code='SECRET1', product_id=p['id'], percent=10)
    c = customer(shop, 'Suresh', phone='9811111111', offers=True)
    assert all(x['code'] != 'SECRET1' for x in auth.get('/api/offer-codes').get_json()['codes'])
    assert auth.delete(f"/api/offer-codes/{o['id']}").status_code == 404
    assert auth.post(f'/api/customers/{c}/offers', json={'yes': False}).status_code == 404
    assert all(x['id'] != c for x in auth.get(f"/api/offers/people?items={p['id']}").get_json()['people'])
    q = product(auth, 'Dahi of another shop', 50, 10)
    assert sale(auth, [(q, 1, 50)], [5], 'SECRET1', mine=[0]).status_code == 400
    assert auth.post('/api/offer-codes', json={'code': 'MINE1', 'product_id': p['id'], 'percent': 10}).status_code == 400


@pytest.mark.parametrize('url, saved', [
    ('https://whatsapp.com/channel/0029VaAbCdEfGh123', 'https://whatsapp.com/channel/0029VaAbCdEfGh123'),
    ('Follow: https://www.whatsapp.com/channel/0029VaAbCdEfGh123?x=1', 'https://whatsapp.com/channel/0029VaAbCdEfGh123'),
    ('https://whatsapp.com.evil.in/channel/0029VaAbCdEfGh123', None), ('javascript:alert(1)', None), ('https://chat.whatsapp.com/abc', None)])
def test_channel_link(shop, url, saved):
    r = shop.post('/api/auth/channel', json={'url': url})
    assert r.status_code == (200 if saved else 400)
    assert shop.get('/api/auth/status').get_json()['channel_url'] == (saved or '')
    assert shop.post('/api/auth/channel', json={'url': ''}).get_json()['channel_url'] == ''


def test_backup_brings_offers_back(shop, flask_app):
    p = product(shop, 'Dahi', 50, 10)
    code(shop, code='DAHI20', product_id=p['id'], percent=20, ends_on=today(5))
    code(shop, code='BILL50', rupees=50, min_total=500)
    customer(shop, 'Suresh', phone='9811111111', offers=True)
    shop.post('/api/auth/channel', json={'url': 'https://whatsapp.com/channel/0029VaAbCdEfGh123'})
    get(shop, sale(shop, [(p, 2, 50)], [20], 'DAHI20', mine=[0]))
    dump = shop.get('/export/backup.json').get_json()
    new = flask_app.test_client()
    new.post('/signup', data={'owner_name': 'Naya', 'phone': '7100000901', 'password': 'secret123', 'shop_name': 'Naya'})
    product(new, 'Something else', 1, 1)
    assert new.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200
    codes = {o['code']: o for o in new.get('/api/offer-codes').get_json()['codes']}
    mine = new.get('/api/products').get_json()['products'][0]
    assert codes['DAHI20']['product_id'] == int(mine['id']) and (codes['DAHI20']['used'], codes['DAHI20']['given']) == (1, 20)
    assert codes['BILL50']['min_total'] == 500 and codes['BILL50']['product_id'] is None
    assert new.get('/api/customers/with-balance?all=1').get_json()['customers'][0]['offers'] is True
    assert new.get('/api/auth/status').get_json()['channel_url'].endswith('0029VaAbCdEfGh123')
    # A file from before the offers still works.
    for k in ('offers',):
        dump.pop(k)
    for row in dump['bills'] + dump['bill_items'] + dump['customers']:
        for k in ('offer_code', 'offer_off', 'offers_at', 'offer_sent_at'):
            row.pop(k, None)
    assert new.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200
    assert new.get('/api/offer-codes').get_json()['codes'] == []


# ---------------------------------------------------------------- profit
def report(c):
    d = c.get('/api/sales-data?period=daily').get_json()['data']
    return d, {x['name']: x for x in d['topItems']}


def goods(c, name, price, cost, **kw):
    return c.post('/api/products', json=dict(name=name, price=price, cost_price=cost, stock_quantity=50, **kw)).get_json()['product']['id']


def sell(c, lines, extra=0, **kw):
    """lines = (item, name, quantity, price, rupees off by an offer); extra = the shopkeeper's own discount."""
    items = [{'product_id': i, 'name': n, 'quantity': q, 'unit_price': p, 'total_price': q * p, 'offer_off': off} for i, n, q, p, off in lines]
    sub, off = sum(x['total_price'] for x in items), sum(x['offer_off'] for x in items) + extra
    r = c.post('/api/bills', json=dict({'payment_mode': 'cash', 'subtotal': sub, 'discount_amount': off, 'total_amount': sub - off, 'items': items}, **kw))
    assert r.status_code == 201, r.get_json()
    return r.get_json()['bill_number']


def test_an_offer_lowers_the_profit_of_its_own_item_only(shop):
    dahi, rice = goods(shop, 'Dahi', 50, 40), goods(shop, 'Chawal', 500, 450)
    sell(shop, [(dahi, 'Dahi', 1, 50, 25), (rice, 'Chawal', 1, 500, 0)])
    d, by = report(shop)
    assert (by['Dahi']['profit'], by['Dahi']['amount']) == (-15, 25)
    assert (by['Chawal']['profit'], by['Chawal']['amount']) == (50, 500)
    assert d['totalProfit'] == shop.get('/api/dashboard/stats').get_json()['today_profit'] == 35


def test_home_shows_the_loss_when_the_other_item_has_no_buying_price(shop):
    dahi, rice = goods(shop, 'Dahi', 50, 40), goods(shop, 'Chawal', 500, 0)
    sell(shop, [(dahi, 'Dahi', 1, 50, 25), (rice, 'Chawal', 1, 500, 0)])
    home = shop.get('/api/dashboard/stats').get_json()
    assert (home['today_profit'], home['sales_without_cost']) == (-15, 500)


def test_the_shopkeepers_own_discount_is_shared_after_the_offer(shop):
    dahi, rice = goods(shop, 'Dahi', 50, 20), goods(shop, 'Chawal', 475, 400)
    sell(shop, [(dahi, 'Dahi', 1, 50, 25), (rice, 'Chawal', 1, 475, 0)], extra=50)  # 50 of the 500 that are left: a tenth
    d, by = report(shop)
    assert (by['Dahi']['amount'], by['Dahi']['profit']) == (22.5, 2.5) and (by['Chawal']['amount'], by['Chawal']['profit']) == (427.5, 27.5)
    assert d['totalProfit'] == 30 and d['totalRevenue'] == 450


def test_profit_of_an_offer_after_a_return_and_a_cancelled_bill(shop):
    dahi, rice = goods(shop, 'Dahi', 50, 40), goods(shop, 'Chawal', 500, 450)
    no = sell(shop, [(dahi, 'Dahi', 2, 50, 50), (rice, 'Chawal', 1, 500, 0)])
    assert report(shop)[0]['totalProfit'] == -30 + 50
    line = next(i['id'] for i in shop.get('/api/bills/' + no).get_json()['items'] if i['item_name'] == 'Dahi')
    shop.post(f'/api/bills/{no}/return', json={'items': [{'id': line, 'quantity': 1}]})
    d, by = report(shop)
    assert by['Dahi']['profit'] == -15 and by['Chawal']['profit'] == 50 and d['totalProfit'] == 35
    shop.post(f'/api/bills/{no}/cancel')
    assert report(shop)[0]['totalProfit'] == 0


def test_given_away_free_and_bills_without_an_offer(shop):
    dahi, rice = goods(shop, 'Dahi', 50, 40), goods(shop, 'Chawal', 500, 450)
    sell(shop, [(dahi, 'Dahi', 1, 50, 50)])  # all of it is off
    assert report(shop)[0]['totalProfit'] == -40
    sell(shop, [(dahi, 'Dahi', 1, 50, 0), (rice, 'Chawal', 1, 500, 0)], extra=55)  # no offer: shared as always
    by = report(shop)[1]
    assert by['Dahi']['profit'] == -40 + 5 and by['Chawal']['profit'] == 0


def test_every_rupee_of_every_bill_is_in_the_report(shop):
    import random
    rnd = random.Random(7)
    ids = [(goods(shop, f'Item {i}', 10 + 13 * i, 8 + 11 * i), f'Item {i}', 10 + 13 * i) for i in range(6)]
    real = 0
    for _ in range(25):
        lines = [(i, n, q, p, rnd.choice([0, 0, round(q * p * 0.3, 2)])) for i, n, p in rnd.sample(ids, 3) for q in [rnd.randint(1, 3)]]
        extra = rnd.choice([0, 0, 7])
        sell(shop, lines, extra)
        real += sum(q * p - off - q * (8 + 11 * int(n[5:])) for i, n, q, p, off in lines) - extra
    d, by = report(shop)
    assert abs(d['totalProfit'] - real) < 0.03 and abs(sum(x['amount'] for x in by.values()) - d['totalRevenue']) < 0.05
