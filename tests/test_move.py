"""Moving to a new database: everything or nothing, and the old one stays as it is."""
import logging

import pytest
from sqlalchemy import create_engine, select, text

from move_database import database_address, move_all

LOG = logging.getLogger('test')


@pytest.mark.parametrize('pasted, used', [
    ('postgres://u:p@dpg-1/db', 'postgresql+psycopg2://u:p@dpg-1/db'),
    ("psql 'postgresql://u:p@ep-a-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require'",
     'postgresql+psycopg2://u:p@ep-a.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require'),
    (' "postgresql://u:p-pooler.x@ep-a.eu.aws.neon.tech/neondb" ', 'postgresql+psycopg2://u:p-pooler.x@ep-a.eu.aws.neon.tech/neondb'),
    ('sqlite:///x.db', 'sqlite:///x.db'), ('', None), (None, None)])
def test_address_as_pasted(pasted, used):
    assert database_address(pasted) == used


@pytest.fixture
def two(flask_app, tmp_path):
    """An old database with two shops, and a new empty one."""
    from app import Bill, BillItem, Customer, Product, ProductPhoto, User, db
    old, new = (f'sqlite:///{tmp_path}/{n}.db' for n in ('old', 'new'))
    t = {m.__tablename__: m.__table__ for m in (Bill, BillItem, Customer, Product, ProductPhoto, User)}
    engines = [create_engine(u) for u in (old, new)]
    for e in engines:
        db.metadata.create_all(e)
    with engines[0].begin() as c:
        for i, name in ((3, 'Gupta'), (7, 'चावल वाला')):
            c.execute(t['user'].insert(), {'id': i, 'owner_name': name, 'shop_name': name, 'phone': f'98000000{i:02d}', 'password_hash': f'hash{i}'})
            c.execute(t['customer'].insert(), {'id': i * 10, 'shop_id': i, 'name': 'Sunita', 'phone': '1'})
            c.execute(t['product'].insert(), {'id': i * 10, 'shop_id': i, 'name': 'Aata', 'price': 38.1, 'stock_quantity': 0.1 + 0.2})
            c.execute(t['product_photo'].insert(), {'id': i, 'shop_id': i, 'product_id': i * 10, 'data': bytes(range(256))})
            c.execute(t['bill'].insert(), [{'id': i * 1000 + n, 'shop_id': i, 'bill_number': f'KK{i}-2026-{n:05d}', 'customer_id': i * 10,
                                            'subtotal': 0.1 * n, 'total_amount': 0.1 * n, 'payment_mode': 'cash', 'payment_status': 'paid'} for n in range(1, 450)])
    return old, engines, db.metadata, t


def _all(engine, metadata):
    with engine.connect() as c:
        return {t.name: [tuple(r) for r in c.execute(select(t).order_by(*t.primary_key.columns))] for t in metadata.sorted_tables}


def test_everything_is_copied_once(two):
    old, (a, b), metadata, t = two
    before = _all(a, metadata)
    copied = move_all(old, b, metadata, LOG)
    assert copied['user'] == 2 and copied['bill'] == 898 and copied['product_photo'] == 2
    assert _all(b, metadata) == before == _all(a, metadata)
    # A restart, or a second try after the shops went on working, changes nothing.
    with b.begin() as c:
        c.execute(t['customer'].insert(), {'id': 999, 'shop_id': 3, 'name': 'New', 'phone': '2'})
    after = _all(b, metadata)
    assert move_all(old, b, metadata, LOG) is None and move_all('sqlite:////nowhere/gone.db', b, metadata, LOG) is None
    assert _all(b, metadata) == after


def test_nothing_is_saved_when_one_table_fails(two):
    old, (a, b), metadata, _ = two
    with b.begin() as c:
        c.execute(text('DROP TABLE bill'))
        c.execute(text('CREATE TABLE bill (id INTEGER PRIMARY KEY)'))
    with pytest.raises(Exception):
        move_all(old, b, metadata, LOG)
    with b.connect() as c:
        assert [c.execute(text(f'SELECT count(*) FROM "{n}"')).scalar() for n in ('user', 'customer', 'product')] == [0, 0, 0]


def test_old_database_without_shops_is_refused(two, tmp_path):
    _, (_, b), metadata, _ = two
    with pytest.raises(RuntimeError, match='no shops'):
        move_all(f'sqlite:///{tmp_path}/empty.db', b, metadata, LOG)


def test_links_to_deleted_rows_become_empty(two):
    old, (a, b), metadata, t = two
    with a.begin() as c:
        c.execute(t['bill'].update().where(t['bill'].c.id == 3001).values(customer_id=12345))
    move_all(old, b, metadata, LOG)
    with b.connect() as c:
        assert c.execute(select(t['bill'].c.customer_id).where(t['bill'].c.id.in_([3001, 3002])).order_by(t['bill'].c.id)).scalars().all() == [None, 30]


# ---------------------------------------------------------------- the minutes before the move
@pytest.mark.parametrize('now, old, moving', [
    ('postgresql://u:p@ep-a.x.neon.tech/db', "psql 'postgresql://u:p@ep-a-pooler.x.neon.tech/db'", True),  # the same place, pasted in another way
    ('postgresql://u:p@ep-b.x.neon.tech/db', 'postgresql://u:p@ep-a.x.neon.tech/db', False),  # the new address is in: the copy has run
    ('postgresql://u:p@ep-a.x.neon.tech/db', None, False), ('postgresql://u:p@ep-a.x.neon.tech/db', ' ', False),
    (None, 'postgresql://u:p@ep-a.x.neon.tech/db', False), (None, None, False)])
def test_when_nothing_may_be_written(now, old, moving):
    from app import about_to_move
    assert about_to_move({k: v for k, v in (('DATABASE_URL', now), ('OLD_DATABASE_URL', old)) if v is not None}) is moving


def test_nothing_is_written_before_a_move(flask_app, auth, owner, monkeypatch):
    """Otherwise it would stay behind in the old database. 503 = the phone keeps the entry and sends it later."""
    import app as a
    item = auth.post('/api/products', json={'name': 'Move Chini', 'price': 40, 'stock_quantity': 9}).get_json()['product']['id']
    bill = {'items': [{'product_id': item, 'name': 'Move Chini', 'quantity': 2, 'unit_price': 40, 'total_price': 80}],
            'subtotal': 80, 'total_amount': 80, 'payment_mode': 'cash', 'client_key': 'move-1', 'confirmed': True}

    def rows():
        with flask_app.app_context():
            return {t.name: a.db.session.execute(select(t)).all() for t in a.db.metadata.sorted_tables}
    monkeypatch.setattr(a, 'MOVING', True)
    before, asked = rows(), 0
    for rule in flask_app.url_map.iter_rules():  # every address that writes, also one that is added later
        for method in rule.methods & {'POST', 'PUT', 'PATCH', 'DELETE'}:
            if rule.endpoint in ('form_login', 'auth_login', 'static'):
                continue
            path = flask_app.url_map.bind('localhost').build(rule.endpoint, {n: item if rule._converters[n].__class__.__name__ == 'IntegerConverter' else 'x' for n in rule.arguments}, method=method)
            assert auth.open(path, method=method, json=bill).status_code == 503, (method, path)
            asked += 1
    assert asked > 50 and rows() == before
    # Reading and signing in go on, and the owner of the server can see what is going on.
    assert auth.get(f'/api/products/{item}').status_code == 200 and auth.get('/api/dashboard/stats').status_code == 200
    other = flask_app.test_client()
    assert other.post('/signin', data={'identifier': owner['phone'], 'password': owner['password']}).location.endswith('/dashboard')
    page = other.post('/signup', data={'owner_name': 'N', 'phone': '9812345670', 'password': 'secret123', 'shop_name': 'N'})
    assert page.status_code == 503 and 'Server me dikkat hai' in page.get_data(as_text=True)
    assert 'moving' in other.get('/healthz').get_json()
    # The new address is in: the phone sends the same bill again, and it is saved once.
    monkeypatch.setattr(a, 'MOVING', False)
    assert 'moving' not in other.get('/healthz').get_json()
    first, again = (auth.post('/api/bills', json=bill) for _ in range(2))
    assert first.status_code == 201 and first.get_json()['bill_number'] == again.get_json()['bill_number']
    assert auth.get(f'/api/products/{item}').get_json()['product']['stock_quantity'] == 7
