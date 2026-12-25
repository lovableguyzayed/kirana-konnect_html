"""A made-up shop for mobile/alerts-test.sh. Nobody real is in it.

    python alerts_shop.py new    fills an empty database (DATABASE_URL)
    python alerts_shop.py        serves it on http://localhost:5000
"""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import IST_OFFSET, app, datetime, db, ist_today  # noqa: E402

PHONE, PASSWORD = '9000000001', 'secret123'


def fill():
    c, today = app.test_client(), ist_today()
    ok = lambda r: r.get_json() if r.status_code in (200, 201) else sys.exit(f'{r.status_code} {r.get_data(as_text=True)[:300]}')
    c.post('/signup', data={'owner_name': 'Test Malik', 'phone': PHONE, 'password': PASSWORD, 'shop_name': 'Namuna Kirana Store'})
    ids = {}
    for name, price, cost, stock, reorder, days in (
            ('Amul Doodh 500 ml', 30, 27, 6, 4, 1), ('Britannia Bread', 45, 38, 3, 2, 2), ('Maggi 70 g', 14, 12, 24, 10, 4),
            ('Parle-G 80 g', 10, 8.5, 0, 12, None), ('Tata Namak 1 kg', 28, 24, 2, 5, None), ('Fortune Tel 1 L', 155, 142, 3, 6, None),
            ('Aashirvaad Atta 5 kg', 260, 238, 1, 4, None), ('Surf Excel 1 kg', 140, 122, 400, 5, None), ('Taj Mahal Chai 250 g', 180, 158, 400, 5, None)):
        ids[name] = ok(c.post('/api/products', json={
            'name': name, 'price': price, 'cost_price': cost, 'stock_quantity': stock, 'reorder_level': reorder,
            'expiry_date': str(today + timedelta(days=days)) if days else None}))['product']['id']

    def when(table, row, day, hour):
        db.session.execute(db.text(f'UPDATE {table} SET created_at = :a WHERE id = :i'),
                           {'a': datetime.combine(day, datetime.min.time()) + timedelta(hours=hour) - IST_OFFSET, 'i': row})
        db.session.commit()

    with app.app_context():
        for name, amount, days in (('Suresh Kumar', 2150, 29), ('Meena Devi', 1480, 44), ('Raju Tailor', 3200, 6)):
            who = ok(c.post('/api/customers', json={'name': name}))['id']
            when('bill', ok(c.post('/api/udhar', json={'customer_id': who, 'amount': amount}))['bill_id'], today - timedelta(days=days), 12)
        for back in range(14):  # two weeks of sales, a little more in the second
            for n in range(8 if back > 6 else 9):
                items = [{'product_id': ids[x], 'name': x, 'quantity': 1 + n % 3, 'unit_price': p, 'total_price': p * (1 + n % 3)}
                         for x, p in (('Surf Excel 1 kg', 140), ('Taj Mahal Chai 250 g', 180))[:1 + n % 2]]
                total = sum(x['total_price'] for x in items)
                bill = ok(c.post('/api/bills', json={'items': items, 'subtotal': total, 'total_amount': total, 'payment_mode': 'online' if n % 2 else 'cash', 'confirmed': True}))
                when('bill', bill['bill_id'], today - timedelta(days=back), 9 + n)
    print(f'Shop of {today} is ready')


if __name__ == '__main__':
    if sys.argv[1:] == ['new']:
        fill()
    else:
        app.run('127.0.0.1', 5000, threaded=True)
