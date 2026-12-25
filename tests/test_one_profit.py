"""Home, the report, the PDF and the message of the evening say the same profit."""
import io

import app as A
import phone_alerts
from test_money import shop  # noqa: F401  (a fixture)
from test_offers import goods, report, sell


def home(c):
    d = c.get('/api/dashboard/stats').get_json()
    return d['today_profit'], d['today_expenses'], d['today_net']


def everywhere(c, flask_app):
    """Profit left on: Home, report, message of the evening."""
    with flask_app.test_request_context():
        A.enter_shop(A.User.query.filter_by(phone=c.get('/api/auth/status').get_json()['phone']).one())
        told = A._sales_between(A.ist_today(), A.ist_today())
    return home(c)[2], report(c)[0]['netProfit'], told['profit']


def test_the_same_number_everywhere(shop, flask_app):
    rice = goods(shop, 'Chawal', 500, 440)
    assert home(shop) == (0, 0, 0)
    sell(shop, [(rice, 'Chawal', 1, 500, 0)])
    assert home(shop) == (60, 0, 60) and everywhere(shop, flask_app) == (60, 60, 60)
    spent = shop.post('/api/expenses', json={'amount': 200, 'category': 'Transport'}).get_json()['id']
    assert home(shop) == (60, 200, -140) and everywhere(shop, flask_app) == (-140, -140, -140)     # was 60 on Home
    shop.post('/api/expenses', json={'amount': 0.1, 'category': 'Other'})
    shop.delete(f'/api/expenses/{spent}')
    assert home(shop) == (60, 0.1, 59.9) and everywhere(shop, flask_app) == (59.9, 59.9, 59.9)


def test_only_the_expenses_of_that_day(shop, flask_app):
    import datetime as dt
    shop.post('/api/expenses', json={'amount': 5000, 'category': 'Rent'})
    with flask_app.app_context():
        A.db.session.execute(A.db.text("UPDATE expense SET created_at = :a WHERE amount = 5000"), {'a': dt.datetime.utcnow() - dt.timedelta(days=1)})
        A.db.session.commit()
    assert home(shop) == (0, 0, 0)
    assert shop.get('/api/sales-data?period=yesterday').get_json()['data']['netProfit'] == -5000


def test_staff_sees_none_of_it(shop):
    shop.post('/api/expenses', json={'amount': 200, 'category': 'Transport'})
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert home(shop) == (None, None, None)


def test_words_of_the_message():
    from test_phone_alerts import plan
    day = {'sales': 500, 'bills': 1, 'profit': -140, 'spent': 200, 'given': 0, 'got': 0}
    # The rent is no loss of this day: the two stand side by side.
    assert plan(day=day)[0]['text'] == '1 bill · Munafa ₹60 · Kharcha ₹200'
    assert plan(day=dict(day, profit=-230))[0]['text'] == '1 bill · Nuksan ₹30 · Kharcha ₹200'
    assert plan(day=dict(day, profit=-140, spent=0))[0]['text'] == '1 bill · Nuksan ₹140'
    assert plan(day=dict(day, profit=140))[0]['text'] == '1 bill · Munafa ₹140 (kharcha ₹200 ghata kar)'
    assert plan(day=dict(day, profit=0, spent=60))[0]['text'] == '1 bill · Munafa ₹0 (kharcha ₹60 ghata kar)'
    assert plan(day=dict(day, profit=60, spent=0))[0]['text'] == '1 bill · Munafa ₹60'
    assert all(len(v) == 3 for v in (phone_alerts.WORDS['spent'], phone_alerts.WORDS['cost'], phone_alerts.WORDS['profit']))


def test_the_pdf(shop):
    sell(shop, [(goods(shop, 'Chawal', 500, 440), 'Chawal', 1, 500, 0)])
    shop.post('/api/expenses', json={'amount': 200, 'category': 'Transport'})
    r = shop.get('/export-business-data')
    assert r.status_code == 200 and r.data[:4] == b'%PDF'
    try:
        from pypdf import PdfReader
    except ImportError:
        return
    said = ' '.join(PdfReader(io.BytesIO(r.data)).pages[0].extract_text().split())
    assert 'Profit from goods ₹60' in said and 'Shop expenses ₹200' in said and 'Loss ₹140' in said


def test_no_expense_name_is_chosen_before(shop):
    page = shop.get('/khata?tab=kharcha').get_data(as_text=True)
    chips = page.split('id="e-cat"')[1].split('</div>')[0]
    assert 'data-c="Rent"' in chips and 'aria-pressed="true"' not in chips
