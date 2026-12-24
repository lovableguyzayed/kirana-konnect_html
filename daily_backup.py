"""One copy of every shop per day, in a SECOND database (BACKUP_DATABASE_URL).

The first database can be lost: deleted by mistake, a closed account, a bad
update. This copy is then still there, and it is also what "Bring data back"
in Shop settings offers. app.py makes it once a day (daily_backup_if_due).

- A copy is the shop's backup file, packed (about a tenth of its size). The
  newest KEEP copies of every shop stay.
- Photos rarely change, so each one is kept once and not once per day.
- Only this file writes to the second database, and never to the first.
"""
import gzip
import json
from contextlib import contextmanager
from datetime import datetime, timedelta

from sqlalchemy import (Column, Date, DateTime, Integer, LargeBinary, MetaData, String, Table, UniqueConstraint,
                        create_engine, delete, func, insert, select, text, update)
from sqlalchemy.pool import NullPool

from move_database import database_address

KEEP = 7              # copies per shop
GONE_AFTER_DAYS = 30  # copies of a shop that is not on the server any more

tables = MetaData()
COPY = Table('shop_copy', tables, Column('id', Integer, primary_key=True),
             Column('shop', String(40), nullable=False, index=True), Column('day', Date, nullable=False),
             Column('made_at', DateTime, nullable=False), Column('products', Integer), Column('customers', Integer),
             Column('bills', Integer), Column('data', LargeBinary, nullable=False), UniqueConstraint('shop', 'day'))
PHOTO = Table('shop_photo', tables, Column('shop', String(40), primary_key=True), Column('mark', String(40), primary_key=True),
              Column('last_day', Date, nullable=False), Column('data', LargeBinary, nullable=False))


class Backup:
    def __init__(self, url, main_url):
        url = database_address(url)
        if url and url == main_url:
            raise ValueError('BACKUP_DATABASE_URL must be another database than DATABASE_URL')
        # NullPool: no open connection between two copies, so a free database can sleep.
        self.engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                                    connect_args={'connect_timeout': 10} if url.startswith('postgresql') else {}) if url else None
        self.ready = False

    def __bool__(self):
        return self.engine is not None

    @contextmanager
    def open(self):
        with self.engine.begin() as conn:
            if not self.ready:
                tables.create_all(conn)
                self.ready = True
            yield conn

    @contextmanager
    def only_one(self):
        """True for one worker of the server, False for the others."""
        if self.engine.dialect.name != 'postgresql':
            yield True
            return
        with self.engine.connect() as conn:
            mine = conn.execute(text('SELECT pg_try_advisory_lock(727275)')).scalar()
            try:
                yield bool(mine)
            finally:
                if mine:
                    conn.execute(text('SELECT pg_advisory_unlock(727275)'))

    def done(self, day):
        with self.open() as conn:
            return set(conn.execute(select(COPY.c.shop).where(COPY.c.day == day)).scalars())

    def save(self, shop, day, dump, photos):
        """dump: the backup file without photo data. photos: {mark: bytes}."""
        data = gzip.compress(json.dumps(dump, ensure_ascii=False).encode(), 6)
        with self.open() as conn:
            conn.execute(delete(COPY).where(COPY.c.shop == shop, COPY.c.day == day))
            conn.execute(insert(COPY).values(shop=shop, day=day, made_at=datetime.utcnow(), data=data,
                                             products=len(dump['products']), customers=len(dump['customers']), bills=len(dump['bills'])))
            have = set(conn.execute(select(PHOTO.c.mark).where(PHOTO.c.shop == shop)).scalars())
            for mark in set(photos) & have:
                conn.execute(update(PHOTO).where(PHOTO.c.shop == shop, PHOTO.c.mark == mark).values(last_day=day))
            for mark in set(photos) - have:
                conn.execute(insert(PHOTO).values(shop=shop, mark=mark, last_day=day, data=photos[mark]))
            kept = list(conn.execute(select(COPY.c.day).where(COPY.c.shop == shop).order_by(COPY.c.day.desc()).limit(KEEP)).scalars())
            conn.execute(delete(COPY).where(COPY.c.shop == shop, COPY.c.day < kept[-1]))
            conn.execute(delete(PHOTO).where(PHOTO.c.shop == shop, PHOTO.c.last_day < kept[-1]))

    def list(self, shop):
        c = COPY.c
        with self.open() as conn:
            rows = conn.execute(select(c.id, c.made_at, c.products, c.customers, c.bills).where(c.shop == shop).order_by(c.day.desc()))
            return [dict(r) for r in rows.mappings()]

    def read(self, copy_id, shop=None):
        """The backup file again, with its photos; None when there is no such copy."""
        import base64
        wanted = select(COPY.c.shop, COPY.c.data).where(COPY.c.id == copy_id)
        with self.open() as conn:
            row = conn.execute(wanted.where(COPY.c.shop == shop) if shop else wanted).first()
            if row is None:
                return None
            dump = json.loads(gzip.decompress(row.data))
            photos = dict(conn.execute(select(PHOTO.c.mark, PHOTO.c.data).where(PHOTO.c.shop == row.shop)).tuples().all())
        dump['product_photos'] = [dict(p, data=base64.b64encode(photos[p['data']]).decode())
                                  for p in dump.get('product_photos') or [] if p['data'] in photos]
        return dump

    def newest_of_every_shop(self):
        newest = select(COPY.c.shop, func.max(COPY.c.day).label('day')).group_by(COPY.c.shop).subquery()
        with self.open() as conn:
            return list(conn.execute(select(COPY.c.id).join(newest, (COPY.c.shop == newest.c.shop) & (COPY.c.day == newest.c.day))
                                     .order_by(COPY.c.id)).scalars())

    def last_day(self):
        with self.open() as conn:
            return conn.execute(select(func.max(COPY.c.day))).scalar()

    def forget(self, shop):
        """The shopkeeper deleted the shop: its copies go too."""
        with self.open() as conn:
            for table in (COPY, PHOTO):
                conn.execute(delete(table).where(table.c.shop == shop))

    def tidy(self, shops, today):
        """Copies of shops that are gone. Not at once: when the first database was
        lost and a new, empty one is in use, they are all that is left."""
        old = today - timedelta(days=GONE_AFTER_DAYS)
        with self.open() as conn:
            last = conn.execute(select(COPY.c.shop, func.max(COPY.c.day)).group_by(COPY.c.shop)).all()
        for shop, day in last:
            if shops and shop not in shops and day < old:
                self.forget(shop)
