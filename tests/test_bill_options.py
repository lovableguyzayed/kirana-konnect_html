"""Round off, a GST % typed by the shopkeeper, and MFG / EXP dates on a bill."""
import io
import unicodedata

import pytest

import app as app_module
from test_money import bill, customer, due, product, shop  # noqa: F401  (shop is a fixture)


def get(c, r):
    assert r.status_code == 201, r.get_json()
    return c.get('/api/bills/' + r.get_json()['bill_number']).get_json()


def pdf_text(c, b):
    pypdf = pytest.importorskip('pypdf')
    text = pypdf.PdfReader(io.BytesIO(c.get(f"/api/bills/{b['bill_number']}/pdf").data)).pages[0].extract_text()
    return unicodedata.normalize('NFKC', text)  # the font joins "ff" into one letter


def with_gstin(c, inclusive):
    assert c.put('/api/auth/profile', json={'owner_name': 'Test Owner', 'shop_name': 'GST Shop', 'phone': c.phone,
                                            'gst_number': '27ABCDE1234F1Z5', 'gst_inclusive': inclusive}).status_code == 200


def test_round_off_is_saved_shown_and_checked(shop):
    up = get(shop, bill(shop, [('Atta', 1.375, 50)], total_amount=69, round_off=0.25))
    down = get(shop, bill(shop, [('Dal', 1, 100.4)], total_amount=100, round_off=-0.4))
    assert (up['subtotal'], up['round_off'], up['total_amount'], up['cash_amount']) == (68.75, 0.25, 69, 69)
    assert (down['round_off'], down['total_amount']) == (-0.4, 100)
    assert 'Round off' in pdf_text(shop, up)
    plain = get(shop, bill(shop, [('Dal', 1, 100.4)]))
    assert plain['round_off'] is None and plain['total_amount'] == 100.4 and 'Round off' not in pdf_text(shop, plain)
    # Never more than half a rupee, and the sum must still be right.
    assert bill(shop, [('Dal', 1, 100)], total_amount=95, round_off=-5).status_code == 400
    assert bill(shop, [('Dal', 1, 100)], total_amount=95, round_off=-0.5).status_code == 400
    assert bill(shop, [('Dal', 1, 100)], total_amount=100, round_off=float('inf')).status_code == 400
    row = [r for r in shop.get('/export/bills.csv').data.decode('utf-8-sig').splitlines() if up['bill_number'] in r][0]
    assert ',68.75,0,0,0.25,69.0,' in row.replace('0.0,', '0,')


def test_round_off_on_udhar_and_part_return(shop):
    c = customer(shop)
    b = get(shop, bill(shop, [('Atta', 1.5, 45.5), ('Sabun', 1, 30)], mode='credit', customer_id=c, total_amount=98, round_off=-0.25))
    assert due(shop, c) == 98
    line = [i for i in b['items'] if i['item_name'] == 'Sabun'][0]
    r = shop.post(f"/api/bills/{b['bill_number']}/return", json={'items': [{'id': line['id'], 'quantity': 1}]})
    assert r.status_code == 200, r.get_json()
    after = shop.get('/api/bills/' + b['bill_number']).get_json()
    assert (after['subtotal'], after['round_off'], after['total_amount']) == (68.25, -0.25, 68) and due(shop, c) == 68
    rest = after['items'][0]
    shop.post(f"/api/bills/{b['bill_number']}/return", json={'items': [{'id': rest['id'], 'quantity': rest['quantity']}]})
    assert shop.get('/api/bills/' + b['bill_number']).get_json()['total_amount'] == 0 and due(shop, c) == 0


def test_any_gst_percent_can_be_typed(shop):
    with_gstin(shop, True)
    p = product(shop, 'Biscuit', 107.5, 10, gst_rate=5)
    line = {'product_id': p['id'], 'name': 'Biscuit', 'quantity': 1, 'unit_price': 107.5, 'total_price': 107.5, 'gst_rate': 7.5}
    b = get(shop, shop.post('/api/bills', json={'payment_mode': 'cash', 'subtotal': 107.5, 'total_amount': 108, 'round_off': 0.5,
                                                'tax_inclusive': True, 'items': [line]}))
    assert (b['tax_amount'], b['total_amount'], b['items'][0]['gst_rate']) == (7.5, 108, 7.5)
    assert '100.0,3.75,3.75,7.5,107.5' in shop.get('/export/gst.csv').data.decode('utf-8-sig')
    assert 'GST 7.5%' in pdf_text(shop, b)
    top = get(shop, shop.post('/api/bills', json={'payment_mode': 'cash', 'subtotal': 107.5, 'tax_amount': 12.9, 'total_amount': 120,
                                                  'round_off': -0.4, 'items': [dict(line, gst_rate=12)]}))
    assert (top['tax_amount'], top['round_off'], top['total_amount']) == (12.9, -0.4, 120)


def test_default_gst_is_kept_for_the_shop(shop, flask_app):
    status = lambda c: c.get('/api/auth/status').get_json()['gst_default']
    assert status(shop) is None
    assert shop.post('/api/gst-default', json={'rate': '12.5'}).get_json()['rate'] == 12.5 and status(shop) == 12.5
    for wrong in ('abc', -1, 101, 'nan'):
        assert shop.post('/api/gst-default', json={'rate': wrong}).status_code == 400
    assert status(shop) == 12.5
    shop.post('/api/staff-mode/lock', json={'pin': '2580'})
    assert shop.post('/api/gst-default', json={'rate': 5}).status_code == 403
    shop.post('/api/staff-mode/unlock', json={'pin': '2580'})
    assert shop.post('/api/gst-default', json={'rate': None}).status_code == 200 and status(shop) is None
    assert flask_app.test_client().post('/api/gst-default', json={'rate': 5}).status_code == 401


def test_dates_are_printed_and_survive_a_backup(shop):
    p = product(shop, 'Honey', 180, 10, expiry_date='2027-01-01')
    line = {'product_id': p['id'], 'name': 'Honey', 'quantity': 1, 'unit_price': 180, 'total_price': 180}
    make = lambda **kw: get(shop, shop.post('/api/bills', json={'payment_mode': 'cash', 'subtotal': 180, 'total_amount': 180, 'items': [dict(line, **kw)]}))
    b, none, odd = make(mfg_date='2025-01-01', exp_date='2027-01-01'), make(), make(mfg_date='kal', exp_date='')
    assert (b['items'][0]['mfg_date'], b['items'][0]['exp_date']) == ('01/01/2025', '01/01/2027')
    assert none['items'][0]['exp_date'] is None and odd['items'][0]['mfg_date'] is None
    text = pdf_text(shop, b)
    assert 'MFG 01/01/2025' in text and 'EXP 01/01/2027' in text and 'EXP' not in pdf_text(shop, none)
    # Changing the stock later never changes an old bill.
    shop.put(f"/api/products/{p['id']}", json={'expiry_date': '2028-05-05'})
    dump = shop.get('/export/backup.json').get_json()
    assert shop.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200
    assert shop.get('/api/bills/' + b['bill_number']).get_json()['items'][0]['exp_date'] == '01/01/2027'


def test_pdf_speaks_the_language_of_the_shop(shop):
    who = customer(shop, 'Augustus Stiffler')
    b = get(shop, bill(shop, [('Coffee', 1, 100.4)], payment_mode='credit', customer_id=who, total_amount=100, round_off=-0.4))
    pypdf = pytest.importorskip('pypdf')
    read = lambda lang: pypdf.PdfReader(io.BytesIO(shop.get(f"/api/bills/{b['bill_number']}/pdf{lang}").data)).pages[0].extract_text()
    english, hinglish, hindi = read(''), read('?lang=hinglish'), read('?lang=hi')
    # Letters stay single ("st", "ff"), so a name can be found in the file.
    assert all(x in english for x in ('CUSTOMER', 'Augustus Stiffler', 'Coffee', 'Round off', 'Still to pay'))
    assert all(x in hinglish for x in ('GRAHAK', 'SAAMAN', 'Abhi baaki', 'Dhanyavaad')) and 'CUSTOMER' not in hinglish
    assert not any(x in hindi for x in ('CUSTOMER', 'GRAHAK', 'Still to pay', 'Thank you')) and '100.00' in hindi
    assert shop.get(f"/api/bills/{b['bill_number']}/pdf?lang=xx").status_code == 200


def test_a_name_that_is_also_a_word_on_the_bill(shop):
    b = get(shop, bill(shop, [('total', 1, 10)], customer_name='pending', generated_by='due'))
    text = pdf_text(shop, b)
    assert 'pending' in text and 'Bill made by: due' in text


def test_pdf_of_names_that_mix_letters(shop):
    """'दाल(1kg)' once printed boxes after the Hindi letters."""
    names = ['दाल(1kg)', 'चावल-5kg', '(दाम)', 'Tata नमक/salt 1kg', 'दूध500ml', 'दाल\u00a0चावल', '\u200dदाल', '🍪 बिस्कुट🍪', 'محمد', 'தமிழ்', '<b>शर्मा&Sons', '्a', '₹20 वाला', 'x' * 100, 'क' * 100]
    who = customer(shop, 'शर्मा&Sons(2)')
    for language in ('en', 'hi'):
        for name in names:
            b = bill(shop, [(name, 1, 10)], payment_mode='credit', customer_id=who).get_json()['bill_number']
            r = shop.get(f'/api/bills/{b}/pdf?lang={language}')
            assert r.status_code == 200 and r.data[:5] == b'%PDF-', name
    app_module.register_pdf_fonts()
    assert app_module.pdf_text('दाल(1kg)') == '<font name="NotoDeva">दाल(1</font> kg)'
    assert app_module.pdf_text('(दाम में', True) == '<font name="NotoDeva-Bold">(दाम</font> <font name="NotoDeva-Bold">में</font>'
    assert app_module.pdf_text('Dal <1kg> & "x"') == 'Dal &lt;1kg&gt; &amp; "x"'
