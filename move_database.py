"""Copies every shop from the old database into a new, empty one.

Used once, when the app gets a new database (Render's free one is deleted after
some weeks). gunicorn.conf.py runs this file before the server opens its port,
while DATABASE_URL (new) and OLD_DATABASE_URL are both set and different:

- The old database is only read, in one unchanging view. Nothing in it changes.
- The new database gets everything in ONE transaction: all shops with their
  passwords, bills, udhar and photos - or nothing at all.
- Row counts and money totals of every table must match before it is saved.
- A new database that already has a shop is never touched, so a later restart
  does nothing, even when the old database is gone.

Any problem stops the start with an error. Render then keeps the version that
is running, with the old database.
"""
import logging
import os
import re
import sys

from sqlalchemy import Float, Numeric, create_engine, func, inspect, select, text


def database_address(raw):
    """The address the way the app needs it, from whatever was pasted.

    - Neon shows it as: psql 'postgresql://...' - only the address counts.
    - postgres:// and postgresql:// get the driver we ship (psycopg2).
    - Neon's "-pooler" host cannot hold the start-up lock; the same name
      without it is the direct one.
    """
    raw = (raw or '').strip()
    found = re.search(r"postgres(?:ql)?://([^\s'\"]+)", raw)
    if not found:
        return raw or None
    login, at, host = found.group(1).rpartition('@')
    if '.neon.' in host:
        host = host.replace('-pooler.', '.', 1)
    return 'postgresql+psycopg2://' + login + at + host


def _totals(conn, table, columns):
    """Number of rows and the sum of every money / quantity column."""
    sums = [func.sum(c) for c in columns if isinstance(c.type, (Float, Numeric))]
    row = conn.execute(select(func.count(), *sums).select_from(table)).one()
    return [row[0]] + [round(float(v or 0), 2) for v in row[1:]]


def has_shops(engine):
    with engine.connect() as conn:
        return inspect(conn).has_table('user') and conn.execute(text('SELECT count(*) FROM "user"')).scalar() > 0


def move_all(old_url, new_engine, metadata, log):
    """Returns {table: rows copied}, or None when there was nothing to do."""
    if has_shops(new_engine):
        return None
    postgres = old_url.startswith('postgresql')
    old_engine = create_engine(old_url, hide_parameters=True, connect_args={'connect_timeout': 10} if postgres else {})
    if postgres:  # one unchanging view of the old data, and no way to write to it
        old_engine = old_engine.execution_options(isolation_level='REPEATABLE READ', postgresql_readonly=True)
    copied, lost_links = {}, 0
    try:
        with old_engine.connect() as old, new_engine.begin() as new:
            there = inspect(old)
            names = set(there.get_table_names())
            if 'user' not in names:
                raise RuntimeError('the old database has no shops in it')
            keys = {}
            for table in metadata.sorted_tables:  # parents first
                if table.name not in names:
                    continue
                has = {c['name'] for c in there.get_columns(table.name)}
                columns = [c for c in table.columns if c.name in has]
                # Links that point at a row deleted long ago (old versions did
                # not check them) become empty, as the present version does it.
                links = [(c.name, next(iter(c.foreign_keys)).column.table.name) for c in columns if c.foreign_keys and c.nullable]
                ids = keys[table.name] = set()
                rows = old.execution_options(yield_per=200).execute(select(*columns).order_by(*table.primary_key.columns))
                for part in rows.mappings().partitions():
                    batch = [dict(r) for r in part]
                    for r in batch:
                        for name, parent in links:
                            if r[name] is not None and r[name] not in keys.get(parent, ()):
                                r[name], lost_links = None, lost_links + 1
                        ids.add(r.get('id'))
                    new.execute(table.insert(), batch)
                copied[table.name] = len(ids)
                before, after = _totals(old, table, columns), _totals(new, table, columns)
                if any(abs(x - y) > 0.01 for x, y in zip(before, after)):  # sums of floats differ in the last digits
                    raise RuntimeError(f'{table.name}: the copy is not the same as the original')
                if new.dialect.name == 'postgresql' and ids and 'id' in has:  # next new row gets the next number
                    new.execute(text("SELECT setval(pg_get_serial_sequence(:t, 'id'), :n)"), {'t': f'"{table.name}"', 'n': max(ids)})
            if not copied.get('user'):
                raise RuntimeError('the old database has no shops in it')
    finally:
        old_engine.dispose()
    log.info('All shops copied to the new database: ' + ', '.join(f'{k} {v}' for k, v in copied.items() if v)
             + (f'; {lost_links} links to deleted rows left empty' if lost_links else ''))
    return copied


def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
    log = logging.getLogger('move')
    new_url, old_url = (database_address(os.environ.get(k)) for k in ('DATABASE_URL', 'OLD_DATABASE_URL'))
    if not new_url or not old_url or new_url == old_url:
        return
    engine = create_engine(new_url, hide_parameters=True, connect_args={'connect_timeout': 15} if new_url.startswith('postgresql') else {})
    if has_shops(engine):
        log.info('The new database is in use; nothing to copy.')
        return
    engine.dispose()
    log.info('Copying all shops to the new database...')
    from app import app, db  # creates the empty tables in the new database
    with app.app_context():
        move_all(old_url, db.engine, db.metadata, log)


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        # First line only: the rest of a database error can hold names and amounts.
        print('NOT MOVED, the old database stays in use: ' + type(e).__name__ + ': ' + str(e).splitlines()[0][:300], file=sys.stderr)
        sys.exit(1)
