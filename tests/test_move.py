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
