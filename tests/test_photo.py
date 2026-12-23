"""Pictures of items: only this shop sees them, they go with the item, and a
backup brings them back."""
import base64

import pytest

JPEG = b'\xff\xd8\xff\xe0' + b'small picture ' * 40
OTHER = b'\xff\xd8\xff\xe0' + b'other picture ' * 40


def _url(data):
    return 'data:image/jpeg;base64,' + base64.b64encode(data).decode()


def _shop(flask_app, phone):
    c = flask_app.test_client()
    c.post('/signup', data={'owner_name': 'Photo', 'phone': phone, 'password': 'secret123', 'shop_name': 'Photo Store'})
    return c


def _items(c):
    return {p['name']: p for p in c.get('/api/products').get_json()['products']}


def _add(c, name, data=None):
    pid = c.post('/api/products', json={'name': name, 'price': 20}).get_json()['product']['id']
    if data:
        assert c.post(f'/api/products/{pid}/photo', json={'photo': _url(data)}).status_code == 200
    return pid


@pytest.fixture(scope='module')
def shop(flask_app):
    return _shop(flask_app, '7200000001')


def test_photo_is_saved_changed_and_removed(shop, flask_app):
    pid = _add(shop, 'Chini', JPEG)
    link = _items(shop)['Chini']['photo']
    got = shop.get(link)
    assert got.data == JPEG and got.mimetype == 'image/jpeg' and 'immutable' in got.headers['Cache-Control'] and 'private' in got.headers['Cache-Control']
    shop.post(f'/api/products/{pid}/photo', json={'photo': _url(OTHER)})
    new = _items(shop)['Chini']['photo']
    assert new != link and shop.get(new).data == OTHER
    # another shop, and somebody who is not signed in, get nothing
    stranger = _shop(flask_app, '7200000002')
    assert stranger.get(new).status_code == 404 and stranger.delete(f'/api/products/{pid}/photo').status_code == 404
    assert stranger.post(f'/api/products/{pid}/photo', json={'photo': _url(JPEG)}).status_code == 404
    assert flask_app.test_client().get(new).status_code in (302, 401)
    assert shop.get(new).data == OTHER
    assert shop.delete(f'/api/products/{pid}/photo').get_json()['product']['photo'] is None
    assert shop.get(new).status_code == 404


@pytest.mark.parametrize('bad', [None, '', 'x', 'data:text/html;base64,' + base64.b64encode(b'<script>').decode(),
                                 _url(b'\xff\xd8\xff' + b'x' * 70 * 1024)])
def test_only_small_pictures_are_taken(shop, bad):
    pid = _items(shop)['Chini']['id']
    assert shop.post(f'/api/products/{pid}/photo', json={'photo': bad}).status_code == 400
    assert _items(shop)['Chini']['photo'] is None


def test_deleting_an_item_deletes_its_photo(shop, flask_app):
    from app import ProductPhoto
    pid = _add(shop, 'Maida', JPEG)
    assert shop.delete(f'/api/products/{pid}').status_code == 200
    with flask_app.app_context():
        assert ProductPhoto.query.filter_by(product_id=pid).count() == 0


def test_staff_can_add_a_photo_but_not_change_one(shop):
    with shop.session_transaction() as s:
        s['staff_mode'] = True
    pid = _add(shop, 'Besan', JPEG)
    assert shop.post(f'/api/products/{pid}/photo', json={'photo': _url(OTHER)}).status_code == 403
    assert shop.delete(f'/api/products/{pid}/photo').status_code == 403
    with shop.session_transaction() as s:
        s.pop('staff_mode')
    assert shop.get(_items(shop)['Besan']['photo']).data == JPEG


def test_backup_with_and_without_photos(shop, flask_app):
    full, light = shop.get('/export/backup.json').get_json(), shop.get('/export/backup.json?photos=0').get_json()
    assert len(full['product_photos']) == 1 and 'product_photos' not in light
    other = _shop(flask_app, '7200000003')
    put = lambda c, d: c.post('/api/restore', json={'password': 'secret123', 'backup': d}).status_code
    assert put(other, full) == 200
    assert other.get(_items(other)['Besan']['photo']).data == JPEG and _items(other)['Chini']['photo'] is None
    # a copy without photos leaves the photos that are here with their items
    assert put(shop, light) == 200
    assert shop.get(_items(shop)['Besan']['photo']).data == JPEG
    empty = _shop(flask_app, '7200000004')
    assert put(empty, light) == 200 and _items(empty)['Besan']['photo'] is None
    full['product_photos'][0]['data'] = base64.b64encode(b'<script>').decode()
    assert put(empty, full) == 400 and 'Besan' in _items(empty)


def test_deleting_the_shop_deletes_its_photos(flask_app):
    from app import ProductPhoto, User, delete_all_shop_data
    c = _shop(flask_app, '7200000005')
    pid = _add(c, 'Chai', JPEG)
    with flask_app.test_request_context():
        delete_all_shop_data(User.query.filter_by(phone='7200000005').first())
        assert ProductPhoto.query.execution_options(include_all_shops=True).filter_by(product_id=pid).count() == 0
