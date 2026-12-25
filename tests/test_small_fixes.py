"""The day the rent is paid, a bill of last night, "Cash + UPI", and the help page."""
import datetime as dt
import io

import pytest

import app as A
from test_money import bill, customer, product, shop  # noqa: F401  (shop is a fixture)
from test_offers import goods, sell
from test_safety import item, sell as sell_one


def stats(c):
    return c.get('/api/dashboard/stats').get_json()


def month(c):
    return c.get('/api/sales-data?period=month').get_json()['data']['netProfit']


def test_the_day_of_the_rent(shop, flask_app):
    rice = goods(shop, 'Chawal', 500, 440)
    sell(shop, [(rice, 'Chawal', 1, 500, 0)])
    assert stats(shop)['month_net'] is None                          # nothing was spent: only the day
    small = shop.post('/api/expenses', json={'amount': 20, 'category': 'Transport'}).get_json()['id']
    assert (stats(shop)['today_net'], stats(shop)['month_net']) == (40, None)
    shop.delete(f'/api/expenses/{small}')
    shop.post('/api/expenses', json={'amount': 8000, 'category': 'Rent'})
    d = stats(shop)
    assert (d['today_profit'], d['today_expenses'], d['today_net']) == (60, 8000, -7940)
    assert d['month_net'] == month(shop) == -7940
    # A good sale earlier in this month (not on the 1st: then there is no earlier).
    if A.ist_today().day > 1:
        gold = goods(shop, 'Ghee', 10000, 1000)
        sell(shop, [(gold, 'Ghee', 1, 10000, 0)])
        with flask_app.app_context():
            A.db.session.execute(A.db.text('UPDATE bill SET created_at = :a WHERE total_amount = 10000'),
                                 {'a': A.ist_day_start_utc(A.ist_today().replace(day=1)) + dt.timedelta(hours=1)})
            A.db.session.commit()
        d = stats(shop)
        assert (d['today_profit'], d['today_net']) == (60, -7940) and d['month_net'] == month(shop) == 1060
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert stats(shop)['month_net'] is None


def test_a_bill_of_last_night_counts_for_last_night(shop):
    """Staff gave too much without internet before midnight; the bill arrives today."""
    ghee = item(shop, 'Ghee 1 L', 600)
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    now = A.ist_now()
    today = (now - now.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
    assert sell_one(shop, ghee, 'Ghee 1 L', 600, discount_amount=300, age_seconds=today + 600, client_key='night-1').status_code == 201
    assert sell_one(shop, ghee, 'Ghee 1 L', 600, discount_amount=60).status_code == 201
    shop.post('/api/staff-mode/unlock', json={'pin': '4321'})
    alerts = lambda: {n['title']: n for n in shop.get('/api/notifications').get_json()['notifications'] if n['type'] == 'staff'}
    assert set(alerts()) == {'1 bills, 300 rupees', '1 bills, 60 rupees'}      # was: only the 60 of today
    made = {k: A.to_ist(dt.datetime.fromisoformat(n['created_at'].rstrip('Z'))).date() for k, n in alerts().items()}
    assert made['1 bills, 300 rupees'] == A.ist_today() - dt.timedelta(days=1) and made['1 bills, 60 rupees'] == A.ist_today()
    # One more of last night, after the owner has read the alert: it comes again, with the new sum.
    shop.post('/api/notifications/mark-all-read')
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert sell_one(shop, ghee, 'Ghee 1 L', 600, discount_amount=200, age_seconds=today + 300, client_key='night-2').status_code == 201
    shop.post('/api/staff-mode/unlock', json={'pin': '4321'})
    assert set(alerts()) == {'2 bills, 500 rupees'}


@pytest.mark.parametrize('parts,lang,said', [
    ({'cash': 40, 'online': 100, 'credit': 0}, 'hinglish', 'Cash + UPI'), ({'cash': 40, 'online': 0, 'credit': 100}, 'hinglish', 'Cash + Udhar'),
    ({'cash': 40, 'online': 50, 'credit': 50}, 'en', 'Cash + UPI + Udhar'), ({'cash': 40, 'online': 100, 'credit': 0}, 'hi', 'UPI')])
def test_the_pdf_says_which_ways(shop, parts, lang, said):
    pypdf = pytest.importorskip('pypdf')
    number = bill(shop, [(product(shop, 'Maggi', 14, 48), 10, 14)], 'split', customer_id=customer(shop, 'Rita'), split=parts).get_json()['bill_number']
    r = shop.get(f'/api/bills/{number}/pdf?lang={lang}')
    text = ' '.join(pypdf.PdfReader(io.BytesIO(r.data)).pages[0].extract_text().split())
    assert r.status_code == 200 and said in text and 'Aadha' not in text


def test_help_says_how_to_correct_a_bill(shop):
    page = shop.get('/contact').get_data(as_text=True)
    assert 'Correct the bill' in page and 'Cancel this bill' in page
