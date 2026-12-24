"""Udhar, galla, profit, stock, backup and safety rules (Dec 2026 audit).

Every test signs up its own shop, so the numbers start from zero."""
import json
import re

import pytest
import app as A

_n = [0]


@pytest.fixture
def shop(flask_app, owner):
    """Signed-in owner of a brand-new shop (never the first one on the server)."""
    _n[0] += 1
    c = flask_app.test_client()
    c.phone = f'70000{_n[0]:05d}'
    r = c.post('/signup', data={'owner_name': 'Test Owner', 'phone': c.phone, 'password': 'secret123', 'shop_name': f'Shop {_n[0]}'})
    assert r.location.endswith('/dashboard')
    return c


def product(c, name='Maggi', price=14, stock=100, **kw):
    r = c.post('/api/products', json=dict({'name': name, 'price': price, 'stock_quantity': stock}, **kw))
    assert r.status_code == 201, r.get_json()
    return r.get_json()['product']


def customer(c, name='Ramu', **kw):
    r = c.post('/api/customers', json=dict({'name': name}, **kw))
    assert r.status_code == 200, r.get_json()
    return r.get_json()['id']


def bill(c, lines, mode='cash', **kw):
    """lines = [(product dict or name, qty, rate)]"""
    items = [{'product_id': p['id'] if isinstance(p, dict) else None, 'name': p['name'] if isinstance(p, dict) else p,
              'quantity': q, 'unit_price': rate, 'total_price': round(q * rate, 2)} for p, q, rate in lines]
    sub = round(sum(i['total_price'] for i in items), 2)
    return c.post('/api/bills', json=dict({'payment_mode': mode, 'subtotal': sub, 'items': items,
                                           'total_amount': sub - kw.get('discount_amount', 0)}, **kw))


def due(c, cid):
    return c.get(f'/api/customer/{cid}').get_json()['balance']


def stock(c, p):
    return c.get(f'/api/products/{p["id"]}').get_json()['product']['stock_quantity']


# ---------------------------------------------------------------- split and udhar
def test_split_bill_saves_the_udhar_part(shop):
    p, cid = product(shop), customer(shop)
    assert bill(shop, [(p, 10, 14)], 'split', split={'cash': 40, 'credit': 100}).status_code == 400   # udhar needs a customer
    assert bill(shop, [(p, 10, 14)], 'split', customer_id=cid, split={'cash': 40, 'credit': 50}).status_code == 400
    assert bill(shop, [(p, 10, 14)], 'split', customer_id=cid).status_code == 400                      # no silent "paid"
    r = bill(shop, [(p, 10, 14)], 'split', customer_id=cid, split={'cash': 40, 'credit': 100})
    assert r.status_code == 201 and due(shop, cid) == 100
    b = shop.get(f'/api/bills/{r.get_json()["bill_number"]}').get_json()
    assert (b['cash_amount'], b['credit_amount'], b['due'], b['payment_status']) == (40, 100, 100, 'partial')
    day = shop.get('/api/daybook').get_json()
    assert (day['cash_sales'], day['udhar_given'], day['expected_cash'], day['total_sales']) == (40, 100, 40, 140)
    st = shop.get('/api/dashboard/stats').get_json()
    assert (st['total_sales'], st['today_cash'], st['today_udhar'], st['outstanding_amount']) == (140, 40, 100, 100)


def test_udhar_without_items_old_udhar_and_status(shop):
    cid = customer(shop, 'Shanti Devi')                       # no phone number needed
    assert shop.post('/api/udhar/old', json={'customer_id': cid, 'amount': 500, 'note': 'purani copy'}).status_code == 201
    r = shop.post('/api/udhar', json={'customer_id': cid, 'amount': 120, 'note': 'Doodh, bread'})
    assert r.status_code == 201 and r.get_json()['balance'] == 620
    num = r.get_json()['bill_number']
    # Old udhar is not a sale, the new one is.
    assert shop.get('/api/dashboard/stats').get_json()['total_sales'] == 120
    assert shop.post('/api/payments', json={'customer_id': cid, 'amount': 550}).get_json()['balance'] == 70
    b = shop.get(f'/api/bills/{num}').get_json()
    assert b['payment_status'] == 'partial' and b['due'] == 70          # oldest money is cleared first
    shop.post('/api/payments', json={'customer_id': cid, 'amount': 70})
    b = shop.get(f'/api/bills/{num}').get_json()
    assert b['payment_status'] == 'paid' and b['due'] == 0
    led = shop.get(f'/api/customers/{cid}/ledger').get_json()
    assert [e['type'] for e in led['entries']] == ['payment', 'payment', 'bill', 'old']
    assert [e['balance'] for e in led['entries']] == [0, 70, 620, 500]
    day = shop.get('/api/daybook').get_json()
    assert day['expected_cash'] == 620 and day['cash_sales'] == 0 and day['udhar_collected_cash'] == 620


def test_wrong_payment_can_be_taken_back_and_advance_shows(shop):
    cid = customer(shop)
    num = shop.post('/api/udhar', json={'customer_id': cid, 'amount': 200}).get_json()['bill_number']
    too_much = shop.post('/api/payments', json={'customer_id': cid, 'amount': 2000})
    assert too_much.status_code == 409 and too_much.get_json()['advance'] == 1800
    assert due(shop, cid) == 200
    pid = shop.post('/api/payments', json={'customer_id': cid, 'amount': 2000, 'allow_advance': True}).get_json()['payment_id']
    c = shop.get(f'/api/customer/{cid}').get_json()
    assert (c['balance'], c['outstanding_balance'], c['advance']) == (-1800, 0, 1800)
    assert shop.post(f'/api/payments/{pid}/undo').get_json()['balance'] == 200
    assert shop.post(f'/api/payments/{pid}/undo').get_json()['balance'] == 200   # twice changes nothing
    assert shop.get(f'/api/bills/{num}').get_json()['payment_status'] == 'pending'
    assert shop.get('/api/daybook').get_json()['expected_cash'] == 0
    gone = [e for e in shop.get(f'/api/customers/{cid}/ledger').get_json()['entries'] if e['type'] == 'payment']
    assert len(gone) == 1 and gone[0]['void']


def test_lost_reply_never_saves_twice(shop):
    p, cid = product(shop), customer(shop)
    one = bill(shop, [(p, 1, 14)], client_key='tap-1').get_json()
    two = bill(shop, [(p, 1, 14)], client_key='tap-1').get_json()
    assert one['bill_number'] == two['bill_number'] and two['already_saved'] and stock(shop, p) == 99
    shop.post('/api/udhar', json={'customer_id': cid, 'amount': 100, 'client_key': 'u1'})
    shop.post('/api/udhar', json={'customer_id': cid, 'amount': 100, 'client_key': 'u1'})
    for _ in range(2):
        shop.post('/api/payments', json={'customer_id': cid, 'amount': 30, 'client_key': 'p1'})
        shop.post('/api/udhar/old', json={'customer_id': cid, 'amount': 5, 'client_key': 'o1'})
    assert due(shop, cid) == 75


# ---------------------------------------------------------------- stock
def test_oversell_and_expired_ask_first(shop):
    few = product(shop, 'Amul Butter', 60, 2)
    old = product(shop, 'Old Bread', 40, 5, expiry_date='2020-01-01')
    r = bill(shop, [(few, 5, 60), (old, 1, 40)])
    assert r.status_code == 409 and [x['kind'] for x in r.get_json()['problems']] == ['stock', 'expired']
    assert stock(shop, few) == 2
    num = bill(shop, [(few, 5, 60)], confirmed=True).get_json()['bill_number']
    assert stock(shop, few) == 0
    shop.post(f'/api/bills/{num}/cancel')
    assert stock(shop, few) == 2                      # not 5: only 2 had really left the shelf
    empty = product(shop, 'Naya Saaman', 10, 0)       # stock never entered: do not nag
    assert bill(shop, [(empty, 1, 10)]).status_code == 201


def test_cancel_and_return_use_the_product_not_its_name(shop):
    p = product(shop, 'Soap', 30, 10)
    num = bill(shop, [(p, 2, 30)]).get_json()['bill_number']
    shop.put(f'/api/products/{p["id"]}', json={'name': 'Lux Soap'})
    twin = product(shop, 'Soap', 30, 10)
    assert shop.post(f'/api/bills/{num}/cancel').get_json()['cash_back'] == 60
    assert stock(shop, p) == 10 and stock(shop, twin) == 10
    assert shop.get('/api/daybook').get_json()['expected_cash'] == 0


def test_return_on_split_bill_reduces_udhar_first(shop):
    p, cid = product(shop, 'Tel', 100, 10), customer(shop)
    num = bill(shop, [(p, 3, 100)], 'split', customer_id=cid, split={'cash': 150, 'credit': 150}).get_json()['bill_number']
    item = shop.get(f'/api/bills/{num}').get_json()['items'][0]['id']
    r = shop.post(f'/api/bills/{num}/return', json={'items': [{'id': item, 'quantity': 2}], 'refund_mode': 'cash'}).get_json()
    assert (r['udhar_less'], r['cash_back'], r['new_total']) == (150, 50, 100)
    assert due(shop, cid) == 0 and stock(shop, p) == 9
    assert shop.get('/api/daybook').get_json()['expected_cash'] == 100
    assert shop.get(f'/api/bills/{num}').get_json()['payment_status'] == 'paid'


def test_product_numbers_are_checked(shop):
    for bad in ({'price': -5}, {'price': 'abc'}, {'price': 10, 'stock_quantity': -3}, {'price': 10, 'cost_price': -1}, {'price': 'nan'}):
        assert shop.post('/api/products', json=dict({'name': 'X'}, **bad)).status_code == 400, bad
    p = product(shop, 'Atta', 50, 5, barcode='8901', reorder_level=0)
    assert p['reorder_level'] == 0
    assert shop.put(f'/api/products/{p["id"]}', json={'price': -1}).status_code == 400
    assert shop.put(f'/api/products/{p["id"]}', json={'stock_quantity': -1}).status_code == 400
    same = shop.post('/api/products', json={'name': ' atta ', 'price': 5})
    assert same.status_code == 409 and same.get_json()['existing']['id'] == p['id']
    assert shop.post('/api/products', json={'name': 'Other', 'price': 5, 'barcode': '8901'}).get_json()['duplicate'] == 'barcode'
    assert shop.post('/api/products', json={'name': 'Atta', 'price': 5, 'allow_duplicate': True}).status_code == 201


def test_refill_with_the_wholesalers_total(shop):
    p = product(shop, 'Maggi', 14, 5, cost_price=12)
    r = shop.post(f'/api/products/{p["id"]}/refill', json={'quantity': 10, 'total_cost': 130}).get_json()['product']
    assert r['stock_quantity'] == 15 and r['cost_price'] == 13 and not r['loss']
    r = shop.post(f'/api/products/{p["id"]}/refill', json={'quantity': 1, 'total_cost': 130}).get_json()['product']
    assert r['loss']                                                     # buying price above selling price: warn


def test_low_stock_alert_comes_once(shop):
    p = product(shop, 'Biscuit', 10, 3, reorder_level=5)
    first = shop.get('/api/notifications').get_json()
    assert first['count'] == 1 and first['notifications'][0]['product']['stock'] == 3
    shop.post('/api/notifications/mark-all-read')
    assert shop.get('/api/notifications').get_json()['count'] == 0       # read stays read
    shop.post(f'/api/products/{p["id"]}/refill', json={'quantity': 10})
    bill(shop, [(p, 9, 10)])
    assert shop.get('/api/notifications').get_json()['count'] == 1       # low again after a refill: new alert


# ---------------------------------------------------------------- profit
def test_profit_uses_discount_and_price_of_that_day(shop):
    p = product(shop, 'Ghee', 500, 10, cost_price=400)
    free = product(shop, 'No Cost', 100, 10)
    bill(shop, [(p, 2, 500)], discount_amount=100)
    bill(shop, [(free, 1, 100)])
    st = shop.get('/api/dashboard/stats').get_json()
    assert st['today_profit'] == 100 and st['sales_without_cost'] == 100   # 1000 - 100 - 800, nothing guessed
    shop.put(f'/api/products/{p["id"]}', json={'cost_price': 490})
    assert shop.get('/api/dashboard/stats').get_json()['today_profit'] == 100
    shop.delete(f'/api/products/{p["id"]}')
    shop.post('/api/expenses', json={'amount': 30, 'category': 'Tea / Snacks'})
    d = shop.get('/api/sales-data?period=daily').get_json()['data']
    assert (d['totalProfit'], d['netProfit'], d['totalRevenue'], d['cashReceived']) == (100, 70, 1000, 1000)
    assert sum(d['chart']['sales']) == 1000 and sum(d['chart']['profit']) == 100
    for period in ('yesterday', 'weekly', 'monthly', 'month'):
        assert shop.get(f'/api/sales-data?period={period}').status_code == 200


def test_gst_inside_the_price(shop):
    p = product(shop, 'Shampoo', 118, 10, cost_price=59, gst_rate=18)
    assert product(shop, 'Cold drink', 40, 5, gst_rate=40)['gst_rate'] == 40
    items = [{'product_id': p['id'], 'name': 'Shampoo', 'quantity': 1, 'unit_price': 118, 'total_price': 118, 'gst_rate': 18}]
    r = shop.post('/api/bills', json={'payment_mode': 'cash', 'subtotal': 118, 'total_amount': 118, 'tax_inclusive': True, 'items': items})
    b = shop.get(f'/api/bills/{r.get_json()["bill_number"]}').get_json()
    assert b['tax_amount'] == 18 and b['total_amount'] == 118
    assert '100.0,9.0,9.0,18.0,118.0' in shop.get('/export/gst.csv').data.decode('utf-8-sig')
    assert shop.get('/api/dashboard/stats').get_json()['today_profit'] == 50      # (118 - 59) / 1.18


# ---------------------------------------------------------------- customers
def test_customer_edit_and_delete(shop):
    a = customer(shop, 'Ramu')
    twice = shop.post('/api/customers', json={'name': 'ramu'})
    assert twice.status_code == 409 and twice.get_json()['same_name']
    b = customer(shop, 'Ramu', allow_same_name=True)
    assert shop.put(f'/api/customers/{a}', json={'name': 'Ramu Halwai', 'phone': '9811112222'}).get_json()['name'] == 'Ramu Halwai'
    assert shop.put(f'/api/customers/{b}', json={'name': 'Ramu', 'phone': '98111 12222'}).status_code == 409
    shop.post('/api/udhar', json={'customer_id': a, 'amount': 10})
    assert shop.delete(f'/api/customers/{a}').status_code == 409
    assert shop.delete(f'/api/customers/{b}').get_json()['success']
    assert [x['id'] for x in shop.get('/api/customers/with-balance?all=1').get_json()['customers']] == [a]


def test_typed_name_is_kept_on_the_bill(shop):
    r = bill(shop, [('Saaman', 1, 50)], customer_name='Pinki Didi')
    assert shop.get(f'/api/bills/{r.get_json()["bill_number"]}').get_json()['customer_name'] == 'Pinki Didi'


# ---------------------------------------------------------------- backup, restart, old data
def test_backup_restores_everything_into_a_new_shop(shop, flask_app):
    p, cid = product(shop, 'Dal', 100, 20, cost_price=80, expiry_date='2030-05-01'), customer(shop, 'Geeta', phone='9811113333')
    bill(shop, [(p, 2, 100)], 'split', customer_id=cid, split={'cash': 50, 'credit': 150})
    shop.post('/api/payments', json={'customer_id': cid, 'amount': 20})
    shop.post('/api/udhar/old', json={'customer_id': cid, 'amount': 500})
    shop.post('/api/expenses', json={'amount': 10, 'category': 'Rent'})
    sid = shop.post('/api/suppliers', json={'name': 'Gupta'}).get_json()['id']
    shop.post(f'/api/suppliers/{sid}/entries', json={'kind': 'purchase', 'amount': 900})
    dump = json.loads(shop.get('/export/backup.json').data)
    assert 'recovery_hash' not in dump['shop'][0]

    _n[0] += 1
    other = flask_app.test_client()
    other.post('/signup', data={'owner_name': 'N', 'phone': f'70000{_n[0]:05d}', 'password': 'secret123', 'shop_name': 'New phone'})
    product(other, 'Will be replaced', 5, 5)
    assert other.post('/api/restore', json={'password': 'wrong', 'backup': dump}).status_code == 400
    broken = dict(dump, payments=[dict(dump['payments'][0], amount='abc')])
    assert other.post('/api/restore', json={'password': 'secret123', 'backup': broken}).status_code == 400
    assert [x['name'] for x in other.get('/api/products').get_json()['products']] == ['Will be replaced']
    r = other.post('/api/restore', json={'password': 'secret123', 'backup': dump})
    assert r.status_code == 200, r.get_json()
    got = other.get('/api/products').get_json()['products']
    assert len(got) == 1 and (got[0]['name'], got[0]['stock_quantity'], got[0]['expiry_date']) == ('Dal', 18, '01/05/2030')
    who = other.get('/api/customers/with-balance').get_json()['customers']
    assert len(who) == 1 and who[0]['balance'] == 630
    assert other.get('/api/daybook').get_json()['expected_cash'] == shop.get('/api/daybook').get_json()['expected_cash'] == 60
    assert other.get('/api/suppliers').get_json()['total_due'] == 900
    assert other.get('/api/dashboard/stats').get_json()['today_profit'] == 40
    # The first shop still has its own data, and new bills keep working.
    assert due(shop, cid) == 630 and stock(shop, p) == 18
    assert bill(other, [(got[0], 1, 100)]).status_code == 201


def test_old_bills_are_upgraded_without_changing_what_is_owed(flask_app, shop):
    """Bills of the previous version have no cash / udhar columns filled in."""
    p, cid = product(shop, 'Purana Tel', 100, 50, cost_price=90), customer(shop)
    with flask_app.app_context():
        uid = A.User.query.filter_by(phone=shop.phone).first().id
        def old(num, total, mode, status, cust=None):
            b = A.Bill(shop_id=uid, bill_number=num, customer_id=cust, subtotal=total, total_amount=total, payment_mode=mode, payment_status=status)
            A.db.session.add(b); A.db.session.flush()
            A.db.session.add(A.BillItem(shop_id=uid, bill_id=b.id, item_name='purana tel', quantity=1, unit_price=total, total_price=total))
            return b
        cash = old('OLD-1', 100, 'cash', 'paid', cid)
        old('OLD-2', 300, 'credit', 'pending', cid)
        old('OLD-3', 80, 'online', 'paid')
        old('OLD-4', 70, 'cash', 'cancelled')
        A.db.session.add(A.Payment(shop_id=uid, customer_id=cid, bill_id=cash.id, amount=100, payment_mode='cash'))
        A.db.session.add(A.Payment(shop_id=uid, customer_id=cid, amount=120, payment_mode='cash'))
        A.db.session.commit()
        assert A._upgrade_old_bills() == 4 and A._upgrade_old_bills() == 0
    assert due(shop, cid) == 180
    b = shop.get('/api/bills/OLD-2').get_json()
    assert b['payment_status'] == 'partial' and b['due'] == 180
    day = shop.get('/api/daybook').get_json()
    assert (day['cash_sales'], day['online_sales'], day['udhar_given'], day['udhar_collected_cash']) == (100, 80, 300, 120)
    assert shop.get('/api/dashboard/stats').get_json()['today_profit'] == 210


# ---------------------------------------------------------------- safety
def test_every_shop_has_its_own_recovery_code(shop, client, owner, auth):
    code = shop.post('/api/auth/recovery-code', json={}).get_json()['code']
    assert re.fullmatch(r'[2-9A-Z]{4}-[2-9A-Z]{4}-[2-9A-Z]{4}', code)
    assert shop.post('/api/auth/recovery-code', json={}).status_code == 400      # a second one needs the password
    reset = lambda who, c: client.post('/api/auth/reset-password', json={'identifier': who, 'recovery_code': c, 'new_password': 'naya1234'})
    assert reset(shop.phone, 'RESET-123456').status_code == 401                  # the server code opens only the first shop
    assert reset(owner['phone'], code).status_code == 401
    assert reset(shop.phone, code.lower().replace('-', ' ')).status_code == 200
    shop.post('/signin', data={'identifier': shop.phone, 'password': 'naya1234'})  # the reset signed this phone out
    # The server owner can issue a fresh code for one shop, nobody else can.
    ask = {'phone': shop.phone, 'admin_code': 'RESET-123456'}
    assert shop.post('/api/admin/recovery', json=ask).status_code == 404
    assert auth.post('/api/admin/recovery', json=dict(ask, admin_code='nope')).status_code == 400
    fresh = auth.post('/api/admin/recovery', json=ask).get_json()['code']
    assert reset(shop.phone, code).status_code == 401 and reset(shop.phone, fresh).status_code == 200


def test_staff_mode_survives_closing_the_app(shop):
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert shop.get_cookie('remember_token') is None                # nothing left that signs in as the owner again
    assert shop.get('/api/auth/status').get_json()['staff_mode']
    for call in (shop.post('/api/restore', json={}), shop.get('/export/backup.json'), shop.post('/api/payments/1/undo'),
                 shop.post('/api/auth/recovery-code', json={})):
        assert call.status_code == 403
    product(shop, 'Staff ne joda', 10, 5, cost_price=8)
    mine = shop.get('/api/products').get_json()['products'][0]
    assert mine['cost_price'] is None
    # staff may count goods in, but not change the price while doing it
    r = shop.post(f"/api/products/{mine['id']}/refill", json={'quantity': 3, 'price': 1, 'total_cost': 1}).get_json()['product']
    assert (r['stock_quantity'], r['sell_price']) == (8, 10)
    shop.delete_cookie('session')
    assert shop.get('/dashboard').status_code == 302                 # signed out, not owner mode
    assert shop.post('/signin', data={'identifier': shop.phone, 'password': 'secret123'}).status_code == 302
    assert not shop.get('/api/auth/status').get_json()['staff_mode']


def test_sample_data_only_in_an_empty_shop_and_removable(shop):
    assert shop.get('/api/seed-demo').status_code == 405
    assert shop.post('/api/seed-demo').status_code == 201
    st = shop.get('/api/dashboard/stats').get_json()
    assert st['demo'] and st['total_products'] > 50 and st['customers_with_credit'] > 0
    mine = product(shop, 'Mera Saaman', 20, 5)
    bill(shop, [(mine, 1, 20)])
    assert shop.delete('/api/seed-demo').get_json()['success']
    assert [p['name'] for p in shop.get('/api/products').get_json()['products']] == ['Mera Saaman']
    assert shop.get('/api/bills?page=1').get_json()['total'] == 1
    assert shop.get('/api/customers/with-balance?all=1').get_json()['customers'] == []
    assert shop.post('/api/seed-demo').status_code == 409


def test_csv_names_cannot_become_formulas(shop):
    cid = customer(shop, '=1+1')
    shop.post('/api/udhar', json={'customer_id': cid, 'amount': 5})
    assert "'=1+1" in shop.get('/export/udhar.csv').data.decode('utf-8-sig')


def test_business_report_pdf(shop):
    pypdf = pytest.importorskip('pypdf')
    import io
    p = product(shop, 'चावल & Dal', 100, 2, cost_price=80)
    cid = customer(shop, 'Raju <b>')
    bill(shop, [(p, 1, 100)], 'credit', customer_id=cid)
    r = shop.get('/export-business-data')
    text = ''.join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(r.data)).pages)
    assert 'Raju <b>' in text and '₹80.00' in text and '2024' not in text


def test_bill_pdf_says_tax_invoice_only_with_gst(shop):
    """The shop has a GSTIN, but only some of its bills are GST bills."""
    pypdf = pytest.importorskip('pypdf')
    import io
    gstin = '27ABCDE1234F1Z5'
    assert shop.put('/api/auth/profile', json={'owner_name': 'Test Owner', 'shop_name': 'GST Shop', 'phone': shop.phone,
                                               'gst_number': gstin, 'gst_inclusive': True}).status_code == 200
    p = product(shop, 'Shampoo', 118, 10, gst_rate=18)

    def pdf(rate, **kw):
        item = {'product_id': p['id'], 'name': 'Shampoo', 'quantity': 1, 'unit_price': 118, 'total_price': 118, 'gst_rate': rate}
        number = shop.post('/api/bills', json={'payment_mode': 'cash', 'subtotal': 118, 'total_amount': 118,
                                               'items': [item], **kw}).get_json()['bill_number']
        return pypdf.PdfReader(io.BytesIO(shop.get(f'/api/bills/{number}/pdf').data)).pages[0].extract_text()

    plain, with_gst = pdf(None), pdf(18, tax_inclusive=True)
    assert 'INVOICE' in plain and 'TAX INVOICE' not in plain and gstin not in plain
    assert 'TAX INVOICE' in with_gst and gstin in with_gst
