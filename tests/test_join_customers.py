"""One person written down twice becomes one account - and two people again when that was wrong."""
import random
import uuid

import pytest

import app as A
from test_money import bill, customer, due, product, shop, stock  # noqa: F401  (shop is a fixture)
from test_same_customer import add, agree, names, phones


def join(c, keep, other, **kw):
    r = c.post(f'/api/customers/{keep}/join', json=dict({'other_id': other}, **kw))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def separate(c, cid):
    r = c.post(f'/api/customers/{cid}/separate')
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def udhar(c, cid, amount):
    r = c.post('/api/udhar', json={'customer_id': cid, 'amount': amount, 'client_key': str(uuid.uuid4())})
    assert r.status_code == 201
    return r.get_json()


def pay(c, cid, amount, **kw):
    r = c.post('/api/payments', json=dict({'customer_id': cid, 'amount': amount, 'payment_mode': 'cash', 'client_key': str(uuid.uuid4())}, **kw))
    assert r.status_code == 201
    return r.get_json()


def ledger(c, cid):
    return c.get(f'/api/customers/{cid}/ledger').get_json()


def picture(c, cid):
    """All that a customer is: fields, entries, what is due on every bill."""
    d = ledger(c, cid)
    return ({k: v for k, v in d['customer'].items() if k not in ('last_credit_at',)},
            [(e['type'], e['amount'], e['balance'], e.get('due'), e.get('status'), e['void']) for e in d['entries']])


def two(c):
    a, b = customer(c, 'Ramesh', address='gali 2'), customer(c, 'Ramesh Gupta', phone='9876543210', offers=True)
    udhar(c, a, 500); pay(c, a, 200)
    udhar(c, b, 300); c.post('/api/udhar/old', json={'customer_id': b, 'amount': 100}); pay(c, b, 50)
    bill(c, [('Atta', 1, 80)], 'split', customer_id=b, split={'cash': 30, 'online': 0, 'credit': 50})
    return a, b


def test_two_accounts_become_one_and_two_again(shop):
    a, b = two(shop)
    was, totals = (picture(shop, a), picture(shop, b)), shop.get('/api/dashboard/stats').get_json()
    d = join(shop, a, b)
    assert d['id'] == a and d['balance'] == 300 + 400 and (d['name'], d['phone'], d['address']) == ('Ramesh', '9876543210', 'gali 2')
    assert d['offers'] is True  # he said yes on that number
    assert names(shop) == [('Ramesh', '9876543210')] and agree(shop, a) == 700
    both = ledger(shop, a)
    assert len(both['entries']) == 6 and [(j['id'], j['name'], j['phone']) for j in both['joined']] == [(b, 'Ramesh Gupta', '9876543210')]
    now = shop.get('/api/dashboard/stats').get_json()  # not one rupee more or less anywhere
    for k in ('total_sales', 'today_cash', 'today_udhar', 'udhar_received_today', 'outstanding_amount', 'transaction_count'):
        assert now[k] == totals[k], k
    assert now['total_customers'] == totals['total_customers'] - 1
    # once more (the answer got lost): nothing changes
    assert join(shop, a, b)['balance'] == 700 and len(ledger(shop, a)['joined']) == 1
    d = separate(shop, b)
    assert d['id'] == b and d['phone_of'] is None
    assert (picture(shop, a), picture(shop, b)) == was and not ledger(shop, a)['joined']
    assert separate(shop, b)['id'] == b and (picture(shop, a), picture(shop, b)) == was


def test_name_and_number_can_be_chosen(shop):
    a, b = customer(shop, 'Suresh', phone='9811111111'), customer(shop, 'Suresh Kirana', phone='9822222222')
    d = join(shop, a, b, name_of='other', phone_of='other')
    assert (d['id'], d['name'], d['phone']) == (a, 'Suresh Kirana', '9822222222')
    separate(shop, b)
    assert names(shop) == [('Suresh', '9811111111'), ('Suresh Kirana', '9822222222')]
    # changed by hand while joined: that stays, and only what was his goes back
    join(shop, a, b, name_of='other', phone_of='other')
    shop.put(f'/api/customers/{a}', json={'name': 'Suresh ji', 'phone': '9822222222', 'address': 'naya pata'})
    separate(shop, b)
    assert names(shop) == [('Suresh Kirana', '9822222222'), ('Suresh ji', '9811111111')]
    # his own old number was given to somebody else in the meantime
    join(shop, a, b, phone_of='other')
    assert add(shop, 'Naya', phone='9811111111')[0] == 200
    separate(shop, b)
    assert names(shop) == [('Naya', '9811111111'), ('Suresh Kirana', '9822222222'), ('Suresh ji', '')]


def test_yes_to_offers_goes_with_the_number(shop):
    a, b = customer(shop, 'Rita', phone='9833333333', offers=True), customer(shop, 'Rita B', phone='9844444444', offers=True)
    join(shop, a, b, phone_of='other')
    assert shop.post(f'/api/customers/{b}/offers', json={'yes': False}).get_json()['id'] == a  # said no, on the second number
    separate(shop, b)
    said = {c['phone']: c['offers'] for c in shop.get('/api/customers/with-balance?all=1').get_json()['customers']}
    assert said == {'9833333333': True, '9844444444': False}


def test_the_number_that_was_not_kept_still_finds_him(shop):
    a, b = customer(shop, 'Suresh', phone='9811111111'), customer(shop, 'Suresh', phone='9822222222')
    join(shop, a, b)
    code, e = add(shop, 'Suresh', phone='9822222222')
    assert code == 409 and e['existing_id'] == a and e['existing']['phone'] == '9811111111'
    # he may change to that number himself; it goes back all the same
    assert shop.put(f'/api/customers/{a}', json={'name': 'Suresh', 'phone': '9822222222'}).status_code == 200
    d = separate(shop, b)
    assert d['phone'] == '9822222222' and d['phone_of'] is None and names(shop) == [('Suresh', '9811111111'), ('Suresh', '9822222222')]


def test_old_number_of_a_joined_customer_still_works(shop):
    """A phone that had no internet, or an open bill, still knows him by the old number."""
    key = str(uuid.uuid4())
    a = customer(shop, 'Mahesh')
    b = add(shop, 'Mahesh B', client_key=key)[1]['id']
    join(shop, a, b)
    assert udhar(shop, b, 100)['balance'] == 100 and pay(shop, b, 40)['balance'] == 60
    assert shop.post('/api/udhar/old', json={'customer_id': b, 'amount': 5}).get_json()['balance'] == 65
    assert bill(shop, [('Atta', 1, 10)], 'credit', customer_id=b).status_code == 201
    assert add(shop, 'Mahesh B', client_key=key)[1]['id'] == a  # the new customer himself, sent late
    assert ledger(shop, b)['customer']['id'] == a and shop.get(f'/api/customer/{b}').get_json()['id'] == a
    assert agree(shop, a) == 75
    # written after the joining: stays with the account it was written on
    separate(shop, b)
    assert (due(shop, a), due(shop, b)) == (75, 0)


def test_corrected_and_cancelled_bills_go_back_with_their_owner(shop):
    from test_correct import again
    p = product(shop, 'Atta', 100, 50)
    a, b = customer(shop, 'Anu'), customer(shop, 'Anu 2')
    nos = [bill(shop, [(p, 2, 100)], 'credit', customer_id=b).get_json()['bill_number'] for _ in range(2)]
    join(shop, a, b)
    r = again(shop, nos[0], [(p['id'], 'Atta', 3, 100)], payment_mode='credit', customer_id=a)
    assert r.status_code == 201, r.get_json()
    assert shop.post(f'/api/bills/{nos[1]}/cancel').status_code == 200
    assert agree(shop, a) == 300
    separate(shop, b)
    assert (agree(shop, a), agree(shop, b)) == (0, 300) and stock(shop, p) == 47


def test_three_of_one_name(shop):
    ids = [customer(shop, f'Ramu {n}', phone=f'98000000{n:02d}') for n in range(3)]
    for n, cid in enumerate(ids):
        udhar(shop, cid, 100 * (n + 1))
    was = [picture(shop, i) for i in ids]
    join(shop, ids[1], ids[0], phone_of='other')
    join(shop, ids[2], ids[1], phone_of='other')
    assert due(shop, ids[2]) == 600 and [j['id'] for j in ledger(shop, ids[2])['joined']] == [ids[0], ids[1]]
    separate(shop, ids[0])
    assert due(shop, ids[2]) == 500 and picture(shop, ids[0]) == was[0]
    separate(shop, ids[1])
    assert [due(shop, i) for i in ids] == [100, 200, 300]
    assert [picture(shop, i) for i in ids] == was
    # the other way round: first the one who was joined last
    join(shop, ids[1], ids[0], phone_of='other', name_of='other')
    join(shop, ids[2], ids[1], phone_of='other', name_of='other')
    assert ledger(shop, ids[2])['customer']['name'] == 'Ramu 0'
    separate(shop, ids[1])
    assert (due(shop, ids[1]), due(shop, ids[2])) == (200, 400) and picture(shop, ids[1]) == was[1]
    separate(shop, ids[0])
    assert [picture(shop, i) for i in ids] == was


def test_wrong_requests(shop, client):
    a, b = customer(shop, 'A'), customer(shop, 'B')
    for body in ({}, {'other_id': a}, {'other_id': 'x'}, {'other_id': -1}, {'other_id': None}):
        assert shop.post(f'/api/customers/{a}/join', json=body).status_code == 400
    assert shop.post(f'/api/customers/{a}/join', json={'other_id': 99999999}).status_code == 404
    assert shop.post('/api/customers/99999999/separate').status_code == 404
    # another shop, and staff
    other = A.app.test_client()
    other.post('/signup', data={'owner_name': 'X', 'phone': '7000288801', 'password': 'secret123', 'shop_name': 'Doosri'})
    mine = customer(other, 'Mine')
    assert other.post(f'/api/customers/{mine}/join', json={'other_id': a}).status_code == 404
    join(shop, a, b)
    assert other.post(f'/api/customers/{b}/separate').status_code == 404 and other.get(f'/api/customer/{b}').status_code == 404
    shop.post('/api/staff-mode/lock', json={'pin': '4321'})
    assert shop.post(f'/api/customers/{b}/separate').status_code == 403 and shop.post(f'/api/customers/{a}/join', json={'other_id': b}).status_code == 403
    shop.post('/api/staff-mode/unlock', json={'pin': '4321'})
    assert client.post(f'/api/customers/{a}/join', json={'other_id': b}).status_code in (302, 401)


def test_deleted_account_and_backup(shop, flask_app):
    a, b = two(shop)
    was = (picture(shop, a), picture(shop, b))
    join(shop, a, b, name_of='other')
    dump = shop.get('/export/backup.json').get_json()
    new = flask_app.test_client()
    new.post('/signup', data={'owner_name': 'Naya', 'phone': '7000288802', 'password': 'secret123', 'shop_name': 'Naya phone'})
    for _ in range(3):  # other numbers inside than in the file
        customer(new, 'Koi', allow_same_name=True)
    assert new.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200
    assert names(new) == [('Ramesh Gupta', '9876543210')]
    cid = new.get('/api/customers/with-balance?all=1').get_json()['customers'][0]['id']
    assert agree(new, cid) == 700
    back = separate(new, ledger(new, cid)['joined'][0]['id'])
    strip = lambda p: ({k: v for k, v in p[0].items() if k != 'id'}, p[1])
    assert (strip(picture(new, cid)), strip(picture(new, back['id']))) == (strip(was[0]), strip(was[1]))
    # the whole shop goes: the hidden row too
    assert new.post('/api/restore', json={'password': 'secret123', 'backup': dump}).status_code == 200
    with flask_app.app_context():
        T = A.Customer.__table__
        sid = A.db.session.execute(A.db.select(A.User.__table__.c.id).where(A.User.__table__.c.phone == '7000288802')).scalar()
        assert A.db.session.execute(A.db.select(A.db.func.count()).select_from(T).where(T.c.shop_id == sid)).scalar() == 2
        A.enter_shop(None)
        with flask_app.test_request_context():
            A._erase_shop_rows(sid)
            A.db.session.commit()
        assert A.db.session.execute(A.db.select(A.db.func.count()).select_from(T).where(T.c.shop_id == sid)).scalar() == 0


def test_an_empty_joined_customer_can_be_deleted(shop):
    a, b = customer(shop, 'A'), customer(shop, 'B')
    join(shop, a, b)
    assert shop.delete(f'/api/customers/{a}').status_code == 200 and names(shop) == []
    assert shop.post(f'/api/customers/{b}/separate').status_code == 404


def test_many_random_entries_come_back_exactly(shop):
    """Whatever was written before: joined it is the sum, separated it is as it was."""
    rnd = random.Random(7)
    for n in range(6):
        ids = [customer(shop, f'R{n}{x}') for x in 'ab']
        for _ in range(rnd.randint(4, 12)):
            who, amount = rnd.choice(ids), rnd.randint(1, 90) * 10
            kind = rnd.choice(('udhar', 'udhar', 'pay', 'old', 'mixed', 'cancel', 'void'))
            if kind == 'udhar': udhar(shop, who, amount)
            elif kind == 'pay': pay(shop, who, amount, allow_advance=True)
            elif kind == 'old': shop.post('/api/udhar/old', json={'customer_id': who, 'amount': amount})
            elif kind == 'mixed': bill(shop, [('X', 1, amount)], 'split', customer_id=who, split={'cash': 0, 'online': amount - 5, 'credit': 5})
            elif kind == 'cancel': shop.post(f"/api/bills/{udhar(shop, who, amount)['bill_number']}/cancel")
            else: shop.post(f"/api/payments/{pay(shop, who, amount, allow_advance=True)['payment_id']}/undo")
        was = [picture(shop, i) for i in ids]
        join(shop, *ids)
        assert due(shop, ids[0]) == round(was[0][0]['balance'] + was[1][0]['balance'], 2)
        separate(shop, ids[1])
        assert [picture(shop, i) for i in ids] == was


@pytest.mark.skipif('sqlite' in str(A.app.config['SQLALCHEMY_DATABASE_URI']), reason='two writers at once need PostgreSQL')
def test_joined_while_other_counters_write(flask_app, shop):
    key = lambda: str(uuid.uuid4())
    for n in range(8):
        a, b = customer(shop, f'A{n}'), customer(shop, f'B{n}')
        udhar(shop, a, 100); udhar(shop, b, 200)
        no = udhar(shop, b, 40)['bill_number']
        ent = lambda url, cid, amount: ('write', url, {'customer_id': cid, 'amount': amount, 'client_key': key(), 'payment_mode': 'cash'})
        jobs = [('join', f'/api/customers/{a}/join', {'other_id': b}), ('join', f'/api/customers/{a}/join', {'other_id': b}),
                ent('/api/udhar', b, 7), ent('/api/udhar', a, 8), ent('/api/payments', b, 5), ent('/api/udhar/old', b, 9), ('cancel', f'/api/bills/{no}/cancel', {})]
        out = phones(flask_app, shop, jobs)
        assert all(s in (200, 201) for _, s in out), out
        assert due(shop, a) == 100 + 200 + 7 + 8 - 5 + 9
        out = phones(flask_app, shop, [('sep', f'/api/customers/{b}/separate', {}), ('sep', f'/api/customers/{b}/separate', {}), ent('/api/udhar', b, 3), ent('/api/payments', a, 1)])
        assert all(s in (200, 201) for _, s in out), out
        assert due(shop, a) + due(shop, b) == 319 + 3 - 1
        for cid in (a, b):  # no entry was left behind on the hidden one, bills and balance agree
            old = 9 if any(e['type'] == 'old' for e in ledger(shop, cid)['entries']) else 0
            assert 0 <= due(shop, cid) - sum(e['due'] for e in ledger(shop, cid)['entries'] if e['type'] == 'bill') <= old
        assert len([x for x in names(shop) if x[0] in (f'A{n}', f'B{n}')]) == 2
