"""Every bill says who made it, and somebody who did not come today is not offered."""
from datetime import timedelta

import app as A
from test_money import bill, customer, shop  # noqa: F401  (shop is a fixture)


def add(c, name, role='Cashier', **kw):
    return c.post('/api/staff', json=dict({'name': name, 'role': role}, **kw))


def team(c):
    return {s['name']: s for s in c.get('/api/staff').get_json()['staff']}


def test_name_and_post_stay_on_the_bill(shop):
    anil = add(shop, 'Anil', phone='9812345678').get_json()['staff']
    no = bill(shop, [('total', 1, 100)], generated_by='Anil', by_role='Cashier').get_json()['bill_number']
    mine = bill(shop, [('total', 1, 50)]).get_json()['bill_number']
    # another post and another name later: the old bill stays as it was made
    r = shop.put(f"/api/staff/{anil['id']}", json={'name': 'Anil Kumar', 'role': 'Manager', 'phone': ''})
    assert r.status_code == 200 and team(shop)['Anil Kumar'] == {**anil, 'name': 'Anil Kumar', 'role': 'Manager', 'phone': None}
    d = shop.get('/api/bills/' + no).get_json()
    assert (d['generated_by'], d['by_role']) == ('Anil', 'Cashier')
    assert {b['bill_number']: b['generated_by'] for b in shop.get('/api/bills').get_json()['bills']} == {no: 'Anil', mine: 'Owner'}
    for number in (no, mine):
        for lang in ('en', 'hinglish', 'hi'):
            assert shop.get(f'/api/bills/{number}/pdf?lang={lang}').data[:4] == b'%PDF'


def test_udhar_without_a_bill_says_it_too(shop):
    cid = customer(shop, 'Ramu')
    no = shop.post('/api/udhar', json={'customer_id': cid, 'amount': 40, 'generated_by': 'Priya', 'by_role': 'Helper'}).get_json()['bill_number']
    d = shop.get('/api/bills/' + no).get_json()
    assert (d['generated_by'], d['by_role']) == ('Priya', 'Helper')


def test_away_counts_for_one_day(shop, flask_app):
    sid = add(shop, 'Priya').get_json()['staff']['id']
    assert team(shop)['Priya']['absent_on'] is None
    assert shop.put(f'/api/staff/{sid}', json={'absent': True}).get_json()['staff']['absent_on'] == A.ist_today().isoformat()
    assert team(shop)['Priya']['role'] == 'Cashier'  # nothing else changed
    assert shop.put(f'/api/staff/{sid}', json={'absent': False}).get_json()['staff']['absent_on'] is None
    # the date itself is sent, so a phone without internet also knows tomorrow that it is over
    shop.put(f'/api/staff/{sid}', json={'absent': True})
    with flask_app.app_context():
        A.db.session.execute(A.db.update(A.Staff.__table__).where(A.Staff.__table__.c.id == sid).values(absent_on=A.ist_today() - timedelta(days=1)))
        A.db.session.commit()
    assert team(shop)['Priya']['absent_on'] == (A.ist_today() - timedelta(days=1)).isoformat()


def test_two_of_one_name_and_reserved_names(shop):
    a = add(shop, 'Sonu').get_json()['staff']['id']
    assert add(shop, ' sonu ').status_code == 409
    assert add(shop, 'Owner').status_code == add(shop, 'staff').status_code == add(shop, '  ').status_code == 400
    b = add(shop, 'Sonu 2').get_json()['staff']['id']
    assert shop.put(f'/api/staff/{b}', json={'name': 'Sonu'}).status_code == 409
    assert shop.put(f'/api/staff/{a}', json={'name': 'SONU', 'role': 'Helper'}).status_code == 200
    assert shop.delete(f'/api/staff/{a}').status_code == 200 and add(shop, 'Sonu').status_code == 201  # gone: the name is free
    assert shop.put(f'/api/staff/{a}', json={'absent': True}).status_code == 404
    assert add(shop, 'M' * 300, role='R' * 300, phone='9' * 300).status_code == 201


def test_only_the_owner_marks_who_came(shop):
    sid = add(shop, 'Anil').get_json()['staff']['id']
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert shop.put(f'/api/staff/{sid}', json={'absent': True}).status_code == 403
    assert team(shop)['Anil']['absent_on'] is None  # the names are still there to choose from
    shop.post('/api/staff-mode/unlock', json={'pin': '4321'})
    assert shop.put(f'/api/staff/{sid}', json={'absent': True}).status_code == 200


def test_backup_brings_all_of_it_back(shop, flask_app):
    sid = add(shop, 'Anil').get_json()['staff']['id']
    shop.put(f'/api/staff/{sid}', json={'absent': True})
    no = bill(shop, [('total', 1, 100)], generated_by='Anil', by_role='Cashier').get_json()['bill_number']
    dump = shop.get('/export/backup.json').get_json()
    other = flask_app.test_client()
    other.post('/signup', data={'owner_name': 'Naya', 'phone': '7000199901', 'password': 'secret123', 'shop_name': 'Naya phone'})
    assert other.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200
    assert team(other)['Anil']['absent_on'] == A.ist_today().isoformat()
    d = other.get('/api/bills/' + no).get_json()
    assert (d['generated_by'], d['by_role']) == ('Anil', 'Cashier')
