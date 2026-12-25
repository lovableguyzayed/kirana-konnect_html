"""Goods that came and expenses, typed without internet and sent later (age_seconds)."""
import datetime as dt
import uuid

import app as A
from test_money import shop  # noqa: F401  (a fixture)
from test_offers import goods, report, sell


def key():
    return {'X-Once': str(uuid.uuid4())}


def one(c, pid):
    return c.get(f'/api/products/{pid}').get_json()['product']


def came(c, pid, n, k=None, **kw):
    return c.post(f'/api/products/{pid}/refill', json=dict({'quantity': n}, **kw), headers=k or key())


def test_an_expense_belongs_to_the_day_it_was_typed(shop):
    k = key()
    late = {'amount': 200, 'category': 'Transport', 'age_seconds': 26 * 3600, 'confirmed': True}
    assert shop.post('/api/expenses', json=late, headers=k).status_code == 201
    again = shop.post('/api/expenses', json=dict(late, age_seconds=27 * 3600), headers=k).get_json()     # the answer was lost
    assert again['success'] and again['already']
    assert shop.get('/api/expenses?day=today').get_json()['total'] == 0
    was = (A.ist_now() - dt.timedelta(hours=26)).date().isoformat()
    assert shop.get(f'/api/expenses?day={was}').get_json()['total'] == 200
    assert shop.get(f'/api/daybook?day={was}').get_json()['expenses_cash'] == 200


def test_late_goods_are_counted_in_once(shop, flask_app):
    p, k = goods(shop, 'Atta', 250, 200), key()
    for _ in range(3):
        d = came(shop, p, 20, k, total_cost=4200, price=260, price_was=250, age_seconds=7200).get_json()
        assert d['success']
    now = one(shop, p)
    assert (now['stock_quantity'], now['sell_price'], now['cost_price']) == (70, 260, 210)
    with flask_app.app_context():
        lot = A.db.session.query(A.StockIn).filter_by(product_id=p, opening=False).execution_options(all_shops=True).order_by(A.StockIn.id.desc()).first()
        assert 7100 < (dt.datetime.utcnow() - lot.created_at).total_seconds() < 7300


def test_what_changed_meanwhile_on_another_phone_stays(shop):
    p, other = goods(shop, 'Atta', 250, 200), goods(shop, 'Besan', 100, 80)
    came(shop, p, 5, cost_price=230)                                    # another phone, now: the newest rate
    shop.put(f'/api/products/{p}', json={'price': 280})
    shop.put(f'/api/products/{other}', json={'barcode': '8901234567890'})
    r = came(shop, p, 10, cost_price=210, price=260, price_was=250, barcode='8901234567890', age_seconds=3600)
    now = one(shop, p)
    assert r.status_code == 200 and now['stock_quantity'] == 65
    assert (now['sell_price'], now['cost_price'], now['barcode'] or None) == (280, 230, None)
    # Typed now, with internet: a barcode of another item is refused as before, and the price counts.
    assert came(shop, p, 1, barcode='8901234567890').status_code == 409
    assert came(shop, p, 1, price=300).status_code == 200 and one(shop, p)['sell_price'] == 300


def test_first_the_goods_then_their_sale(shop):
    """Stock 0, 10 came at 45, 3 sold: the order in which the phone sends them."""
    p = shop.post('/api/products', json={'name': 'Maggi', 'price': 60, 'cost_price': 40, 'stock_quantity': 0}).get_json()['product']['id']
    came(shop, p, 10, cost_price=45, age_seconds=600)
    sell(shop, [(p, 'Maggi', 3, 60, 0)], age_seconds=300, confirmed=True)
    assert one(shop, p)['stock_quantity'] == 7 and report(shop)[0]['totalProfit'] == 45


def test_staff_mode(shop):
    p = goods(shop, 'Atta', 250, 200)
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    r = came(shop, p, 10, cost_price=210, age_seconds=60)              # typed by the owner before the lock: waits
    assert r.status_code == 403 and r.get_json()['staff_mode']
    assert shop.post('/api/expenses', json={'amount': 5, 'age_seconds': 60}, headers=key()).status_code == 403
    assert came(shop, p, 10, age_seconds=60).status_code == 200        # staff counted goods in
    shop.post('/api/staff-mode/unlock', json={'pin': '4321'})
    now = one(shop, p)
    assert (now['stock_quantity'], now['cost_price']) == (60, 200)


def test_an_item_that_is_gone(shop):
    p = goods(shop, 'Atta', 250, 200)
    shop.delete(f'/api/products/{p}')
    assert came(shop, p, 10, age_seconds=60).status_code == 404


def test_the_old_date_counts_as_on_that_day(shop, flask_app):
    """No date typed = the same date as before, when that was still good on the day the goods came."""
    yesterday = A.ist_today() - dt.timedelta(days=1)
    for name, age, date in (('Dahi', 3 * 86400, yesterday.strftime('%d/%m/%Y')), ('Lassi', 0, None)):
        p = shop.post('/api/products', json={'name': name, 'price': 30, 'cost_price': 20, 'stock_quantity': 0}).get_json()['product']['id']
        with flask_app.app_context():
            A.db.session.execute(A.db.text('UPDATE product SET expiry_date = :d WHERE id = :i'), {'d': yesterday, 'i': p})
            A.db.session.commit()
        came(shop, p, 5, age_seconds=age)
        assert one(shop, p)['expiry_date'] == date
