"""Entries made without internet reach the server later (static/js/offline.js)."""
from datetime import datetime, timedelta

import pytest

LINE = {'name': 'Saaman', 'quantity': 1, 'unit_price': 40, 'total_price': 40, 'custom': True}


@pytest.fixture(scope='module')
def shop(flask_app):
    c = flask_app.test_client()
    r = c.post('/signup', data={'owner_name': 'Offline', 'phone': '7100000001', 'password': 'secret123', 'shop_name': 'Offline Store'})
    assert r.location.endswith('/dashboard')
    return c


def _hours_ago(iso):
    return (datetime.utcnow() - datetime.fromisoformat(iso.replace('Z', ''))) / timedelta(hours=1)


def test_customer_sent_twice_is_one_customer(shop):
    body = {'name': 'Sita', 'client_key': 'cust-1', 'allow_same_name': True}
    first, again = shop.post('/api/customers', json=body).get_json(), shop.post('/api/customers', json=body).get_json()
    assert first['id'] == again['id']
    assert len(shop.get('/api/customers/with-balance?all=1').get_json()['customers']) == 1


def test_late_entries_keep_their_own_time_and_are_saved_once(shop):
    cid = shop.post('/api/customers', json={'name': 'Ramu'}).get_json()['id']
    bill = {'payment_mode': 'split', 'split': {'cash': 10, 'online': 0, 'credit': 30}, 'customer_id': cid, 'subtotal': 40,
            'total_amount': 40, 'items': [LINE], 'client_key': 'late-bill', 'age_seconds': 30 * 3600, 'confirmed': True}
    assert shop.post('/api/bills', json=bill).status_code == 201
    assert shop.post('/api/bills', json=bill).get_json()['already_saved']
    pay = {'customer_id': cid, 'amount': 20, 'client_key': 'late-pay', 'age_seconds': 7200, 'allow_advance': True}
    assert [shop.post('/api/payments', json=pay).status_code for _ in range(2)] == [201, 201]
    udhar = {'customer_id': cid, 'amount': 5, 'client_key': 'late-udhar', 'age_seconds': 3600}
    assert [shop.post('/api/udhar', json=udhar).status_code for _ in range(2)] == [201, 200]
    book = shop.get(f'/api/customers/{cid}/ledger').get_json()
    assert book['customer']['balance'] == 15 and len(book['entries']) == 3
    assert [round(_hours_ago(e['at'])) for e in book['entries']] == [1, 2, 30]
    stats = shop.get('/api/dashboard/stats').get_json()
    assert stats['today_cash'] == 0  # the 30 hours old cash is not today's


@pytest.mark.parametrize('age', [-500, 'x', 1e12, None])
def test_unbelievable_age_counts_as_now(shop, age):
    body = {'payment_mode': 'cash', 'subtotal': 40, 'total_amount': 40, 'items': [LINE], 'age_seconds': age}
    number = shop.post('/api/bills', json=body).get_json()['bill_number']
    assert abs(_hours_ago(shop.get('/api/bills/' + number).get_json()['created_at'])) < 0.1


def test_ready_list_adds_all_or_nothing_and_never_changes_what_is_there(shop):
    shop.post('/api/products', json={'name': 'Chini', 'price': 44, 'stock_quantity': 7, 'is_weight_based': True})
    items = [{'name': 'chini', 'price': 1}, {'name': 'Maida', 'price': 38, 'is_weight_based': True, 'stock_quantity': 5},
             {'name': 'Sarso Tel', 'price': 150, 'is_weight_based': True, 'measure': 'ltr'}, {'name': 'Biscuit 5 wala', 'price': 5}]
    bad = shop.post('/api/products/bulk', json={'items': items + [{'name': 'Anda', 'price': -1}]})
    assert bad.status_code == 400 and len(shop.get('/api/products').get_json()['products']) == 1
    assert shop.post('/api/products/bulk', json={'items': items}).get_json() == {'success': True, 'added': 3, 'skipped': 1}
    have = {p['name']: p for p in shop.get('/api/products').get_json()['products']}
    assert have['Chini']['sell_price'] == 44 and have['Maida']['sell_price'] == 38 and have['Maida']['stock_quantity'] == 5
    assert have['Sarso Tel']['unit'] == 'Ltr' and have['Biscuit 5 wala']['unit'] == 'Piece'
    for junk in ({}, {'items': []}, {'items': ['x']}):
        assert shop.post('/api/products/bulk', json=junk).status_code == 400
