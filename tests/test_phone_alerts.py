"""Messages for the phone's notification bar: which, when, and in whose words."""
import os
import re
from datetime import date, datetime, timedelta

import app as app_module
import phone_alerts as pa
from app import db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WED = datetime(2026, 12, 23, 14, 0)  # a Wednesday, 2 in the afternoon


def plan(lang='hinglish', now=WED, off=(), **facts):
    base = {'now': now, 'off': set(off), 'low': [], 'goods': [], 'owing': [], 'day': None, 'week': None, 'month': None}
    return pa.make_plan({**base, **facts}, lang)


def low(name, out=False, since=None, left='2 kg', i=1):
    return {'id': i, 'name': name, 'left': left, 'out': out, 'since': since}


def owes(name, amount, days, i=1, now=WED):
    return {'id': i, 'name': name, 'amount': amount, 'since': now.date() - timedelta(days=days)}


def test_words_exist_in_all_languages():
    for key, row in pa.WORDS.items():
        assert len(row) == 3 and all(row), key
        assert len({tuple(sorted(re.findall(r'{(\w+)}', x))) for x in row}) == 1, key
        assert re.search('[ऀ-ॿ]', row[2]), key


def test_rupees():
    assert [pa.rupees(x) for x in (0, 999, 1000, 125000.4, 10000000, -2500)] == ['₹0', '₹999', '₹1,000', '₹1,25,000', '₹1,00,00,000', '-₹2,500']


def test_low_stock_is_told_once_the_next_morning_and_all_on_monday():
    p = plan(low=[low('Tata Namak', since=WED - timedelta(hours=1)), low('Parle-G', out=True, i=2)])
    assert [(x['id'], x['title']) for x in p] == [
        ('stock-2026-12-24', 'Tata Namak kam bacha hai'), ('stock-2026-12-28', '2 saaman mangwane hain')]
    assert p[0]['at'] == datetime(2026, 12, 24, 9) and p[0]['link'] == '/refill-stock?id=1'
    assert p[1]['lines'] == ['Parle-G: khatam', 'Tata Namak: 2 kg bacha'] and p[1]['link'] == '/low-stock'


def test_dates_seven_three_one_days_before_on_the_day_and_after():
    p = plan(goods=[{'id': 1, 'name': 'Amul Doodh', 'left': '6 piece', 'date': date(2026, 12, 27)}])
    assert [(str(x['at'].date()), x['title']) for x in p] == [
        ('2026-12-24', 'Amul Doodh 3 din me expire hoga'), ('2026-12-26', 'Amul Doodh kal expire hoga'),
        ('2026-12-27', 'Amul Doodh aaj expire hoga'), ('2026-12-28', 'Amul Doodh ki date nikal gayi')]
    assert 'offer' in p[0]['text'] and 'becho mat' in p[3]['text']
    same = [{'id': i, 'name': 'Bread', 'left': '1 piece', 'date': date(2026, 12, 25)} for i in (1, 2)]
    assert plan(goods=same)[0]['title'] == '2 saaman ki date paas hai'  # two items with one name


def test_customers_who_do_not_pay():
    p = plan(owing=[owes('Suresh', 2150, 29), owes('Ramesh', 500, 3, 2)])
    late = [x for x in p if x['kind'] == 'late']
    assert [(x['id'], x['title'], x['link']) for x in late] == [('late-2026-12-24', 'Suresh ne 30 din se paisa nahi diya', '/pending-credits?id=1')]
    assert late[0]['at'].hour == 11 and '₹2,150' in late[0]['text']
    assert late[0]['short'] == 'Udhar wapas lena hai'  # no name on a locked phone
    many = [x for x in plan(owing=[owes(f'G{i}', 100 * i, 44, i) for i in range(1, 10)]) if x['kind'] == 'late'][0]
    assert many['title'] == '9 grahak ne kai din se paisa nahi diya' and len(many['lines']) == pa.SHOW and many['lines'][-1] == '+ 4 aur'
    assert many['lines'][0] == 'G9: ₹900, 45 din se'


def test_all_udhar_on_monday():
    p = [x for x in plan(owing=[owes('Suresh', 2150, 1), owes('Ramesh', 12000, 2, 2)]) if x['kind'] == 'udhar']
    assert [(x['id'], x['title'], x['text']) for x in p] == [
        ('udhar-2026-12-28', '₹14,150 udhar wapas lena hai', '2 grahak se. Sabse zyada: Ramesh, ₹12,000.')]


def test_reports_only_about_what_is_known():
    day = {'sales': 8540, 'bills': 32, 'profit': 1120, 'given': 900, 'got': 500}
    p = plan(day=day, week=dict(day, sales=52300, before=46700, on=date(2026, 12, 28)))
    assert [(x['id'], x['title'], x['text']) for x in p] == [
        ('day-2026-12-23', 'Aaj ki bikri ₹8,540', '32 bill · Munafa ₹1,120 · Udhar diya ₹900 · Udhar wapas aaya ₹500'),
        ('week-2026-12-28', 'Pichhle hafte ki bikri ₹52,300', '32 bill · pehle se 12% zyada · Munafa ₹1,120 · Udhar diya ₹900 · Udhar wapas aaya ₹500')]
    assert all(x['wait'] and '₹' not in x['short'] for x in p) and p[0]['at'].hour == 21
    assert plan(day=dict(day, bills=0, got=0)) == []                       # the shop was closed: silence
    assert plan(day=dict(day, bills=0, sales=0, profit=0, given=0))[0]['title'] == 'Aaj koi bill nahi bana'
    assert plan(day=day, off=('day',)) == []
    late = WED.replace(hour=21, minute=20)
    assert [x['id'] for x in plan(day=day, now=late)] == ['day-2026-12-23']  # a phone may be a little late


def _shop(flask_app, phone):
    c = flask_app.test_client()
    c.post('/signup', data={'owner_name': 'Test', 'phone': phone, 'password': 'secret123', 'shop_name': 'Test Store'})
    return c


def test_the_address_of_the_plan(flask_app):
    assert flask_app.test_client().get('/api/phone-alerts').status_code == 401
    c = _shop(flask_app, '9812300001')
    d = c.get('/api/phone-alerts').get_json()
    assert d['plan'] == [] and d['off'] == [] and d['groups']['goods'] == 'Stock aur expiry'
    today = app_module.ist_today()
    c.post('/api/products', json={'name': 'Amul Doodh', 'price': 30, 'cost_price': 25, 'stock_quantity': 6, 'reorder_level': 10,
                                  'expiry_date': str(today + timedelta(days=2))})
    who = c.post('/api/customers', json={'name': 'Suresh Kumar'}).get_json()['id']
    c.post('/api/udhar', json={'customer_id': who, 'amount': 2150, 'age_seconds': 0})
    with flask_app.app_context():
        db.session.execute(db.text('UPDATE bill SET created_at = :a WHERE customer_id = :c'), {'a': datetime.utcnow() - timedelta(days=29), 'c': who})
        db.session.commit()
    d = c.get('/api/phone-alerts?lang=hinglish').get_json()
    titles = {x['kind']: x['title'] for x in reversed(d['plan'])}
    assert titles['expiry'] in ('Amul Doodh kal expire hoga', 'Amul Doodh aaj expire hoga')
    assert titles['stock'].startswith('Amul Doodh kam') and titles['late'] == 'Suresh Kumar ne 30 din se paisa nahi diya'
    tomorrow = [x for x in d['plan'] if x['kind'] == 'late'][0]
    assert app_module.to_ist(datetime(1970, 1, 1) + timedelta(milliseconds=tomorrow['at'])) == datetime.combine(today + timedelta(days=1), datetime.min.time()) + timedelta(hours=11)

    # A payment starts the days anew; money and names never reach a phone in staff mode.
    c.post('/api/payments', json={'customer_id': who, 'amount': 150, 'payment_mode': 'cash'})
    assert 'late' not in {x['kind'] for x in c.get('/api/phone-alerts').get_json()['plan']}
    d = c.get('/api/phone-alerts?lang=hi').get_json()
    assert any(x['kind'] == 'day' and 'उधार वापस आया ₹150' in x['text'] for x in d['plan'])
    c.post('/api/staff-mode/lock', json={'pin': '1234'})
    kinds = {x['kind'] for x in c.get('/api/phone-alerts').get_json()['plan']}
    assert kinds == {'stock', 'expiry'}


def test_switches(flask_app):
    c = _shop(flask_app, '9812300002')
    assert c.get('/api/notification-settings').get_json() == {k: True for k in app_module.ALERT_SWITCHES}
    c.post('/api/notification-settings', json={'udhar_alerts': False, 'backup_alerts': False})
    assert c.get('/api/phone-alerts').get_json()['off'] == ['backup', 'late', 'net', 'udhar']


def test_old_udhar_counts_from_its_day_until_it_is_paid(flask_app):
    c = _shop(flask_app, '9812300003')
    who = c.post('/api/customers', json={'name': 'Meena'}).get_json()['id']
    c.post('/api/udhar/old', json={'customer_id': who, 'amount': 300})
    with flask_app.app_context():
        db.session.execute(db.text('UPDATE udhar_entry SET created_at = :a WHERE customer_id = :c'), {'a': datetime.utcnow() - timedelta(days=89), 'c': who})
        db.session.commit()
    late = [x for x in c.get('/api/phone-alerts').get_json()['plan'] if x['kind'] == 'late']
    assert late[0]['title'] == 'Meena ne 90 din se paisa nahi diya'


def test_last_week_and_last_month_in_the_report(flask_app):
    c = _shop(flask_app, '9812300004')
    today = app_module.ist_today()
    monday = today - timedelta(days=today.weekday() + 7)
    d = c.get('/api/sales-data?period=lastweek').get_json()['data']
    assert (d['from'], d['to']) == (monday.strftime('%d/%m/%Y'), (monday + timedelta(days=6)).strftime('%d/%m/%Y'))
    d = c.get('/api/sales-data?period=lastmonth').get_json()['data']
    assert d['from'].startswith('01/') and d['to'] == (today.replace(day=1) - timedelta(days=1)).strftime('%d/%m/%Y')


def test_every_link_leads_to_a_screen_the_phone_may_open():
    with open(os.path.join(ROOT, 'static/js/phone-alerts.js'), encoding='utf-8') as f:
        js = f.read()
    allowed = re.search(r'\^\\/\(([^)]*)\)', js).group(1).split('|')
    with open(os.path.join(ROOT, 'phone_alerts.py'), encoding='utf-8') as f:
        links = set(re.findall(r"'/([a-z-]+)[?'#]", f.read())) | {'refill-stock'}
    links |= set(re.findall(r"link: '/([a-z-]+)", js))
    assert links >= {'low-stock', 'sales-report', 'profile', 'dashboard'} and links <= set(allowed)


def test_signed_out_clears_the_phone(flask_app):
    """Where /logout ends, the page must tell the app to forget the messages of the shop."""
    c = _shop(flask_app, '9812300005')
    end = c.get('/logout').headers['Location'].split('?')[0]
    with open(os.path.join(ROOT, 'static/js/phone-alerts.js'), encoding='utf-8') as f:
        pages = re.search(r'if \(/\^\\/\(([a-z|]+)\)\$/\.test\(location\.pathname\)\) \{ try \{ app\.alertsClear', f.read()).group(1).split('|')
    assert end.lstrip('/') in pages and set(pages) == {'login', 'signin', 'signup'}


def test_the_app_and_the_page_use_the_same_names():
    """What the page calls must exist in the Android app, and the other way round."""
    src = os.path.join(ROOT, 'mobile/kk-native/src/com/kiranakonnect/kk/')
    java = open(src + 'KKNative.java', encoding='utf-8').read()
    js = ''.join(open(os.path.join(ROOT, 'static/js', f), encoding='utf-8').read() for f in ('phone-alerts.js', 'app-ui.js'))
    for name in set(re.findall(r'(?:app|KKNative)\.(alerts\w+|saveFile)\(', js)):
        assert re.search(r'@JavascriptInterface\s+public \w+ ' + name + r'\(', java), name
    for name in re.findall(r'alerts\("(\w+)\(\)"\)', java):
        assert re.search(r'\b' + name + ': ' + name, js), name
    xml = open(os.path.join(ROOT, 'mobile/kk-native/plugin.xml'), encoding='utf-8').read()
    for f in os.listdir(src):
        assert f in xml, f
