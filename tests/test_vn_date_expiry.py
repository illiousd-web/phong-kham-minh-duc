"""Hạn dùng thuốc tính theo ngày Việt Nam, không theo múi giờ cài trên máy chủ.

Màn tồn kho (app/stock.py, stock_rows) đã tính "còn hạn" theo ngày Việt Nam (VN_TZ).
Cấp thuốc theo đơn, xuất kho, nhập kho và nhập thuốc kiểm soát phải dùng cùng ngày đó:
nếu dùng ngày theo đồng hồ Windows, máy chủ đặt sai múi giờ sẽ cấp cho bệnh nhân lô
đã hết hạn theo ngày Việt Nam trong nhiều giờ.

Các test giả lập máy chủ chậm đúng 24 giờ so với Việt Nam (TZ=XXX17, tức UTC-17):
ngày trên đồng hồ máy chủ luôn là "hôm qua" của Việt Nam, ở bất kỳ giờ nào test chạy.
Dữ liệu hoàn toàn giả lập.
"""
import secrets
import time
from datetime import date, datetime, timedelta

import pytest

from app.labels import VN_TZ
from app.main import db
from tests.test_workflows import client, token, prepare_visit

FAR = date(2099, 12, 31)


@pytest.fixture
def vn_today(monkeypatch):
    """Đặt múi giờ tiến trình chậm 24 giờ so với Việt Nam; trả về ngày Việt Nam."""
    if not hasattr(time, 'tzset'):
        pytest.skip('Cần time.tzset để giả lập múi giờ máy chủ')
    monkeypatch.setenv('TZ', 'XXX17')
    time.tzset()
    try:
        stamp = time.time()
        today = datetime.fromtimestamp(stamp, VN_TZ).date()
        assert date.fromtimestamp(stamp) == today - timedelta(days=1)
        yield today
    finally:
        monkeypatch.undo()
        time.tzset()


def _medicine(manager):
    name = 'Thuốc giả lập hạn dùng ' + secrets.token_hex(6)
    created = client.post('/api/catalog/medicines', headers=manager, json={'name': name, 'base_unit': 'viên'})
    assert created.status_code == 201, created.text
    mid = created.json()['id']
    priced = client.put(f'/api/medicines/{mid}/price', headers=manager, json={'unit_price': 5000})
    assert priced.status_code == 200, priced.text
    return mid


def _receive(pharmacy, mid, expiry, quantity=5):
    body = {'medicine_id': mid, 'lot_number': 'HD-' + secrets.token_hex(4), 'expiry_date': expiry.isoformat(),
            'quantity': quantity, 'request_key': secrets.token_hex(8)}
    received = client.post('/api/stock/receipts', headers=pharmacy, json=body)
    assert received.status_code == 201, received.text
    return received.json()['stock_lot_id']


def _expired_lot(pharmacy, mid, expiry):
    """Lô nhập lúc còn hạn, nay đã qua hạn: chỉ lùi ngày hạn của lô giả lập."""
    lot = _receive(pharmacy, mid, FAR - timedelta(days=1))
    with db(True) as c:
        c.execute('UPDATE stock_lots SET expiry_date=? WHERE id=?', (expiry.isoformat(), lot))
    return lot


def _quantity(lot):
    with db() as c:
        return c.execute('SELECT quantity FROM stock_lots WHERE id=?', (lot,)).fetchone()[0]


def _account(roles):
    password = secrets.token_urlsafe(18)
    body = {'username': 'hd_' + secrets.token_hex(5), 'full_name': 'Nhân viên giả lập hạn dùng',
            'password': password, 'roles': roles}
    created = client.post('/api/accounts', headers=token('quantri'), json=body)
    assert created.status_code == 201, created.text
    login = client.post('/api/login', json={'username': body['username'], 'password': password})
    assert login.status_code == 200, login.text
    return {'Authorization': 'Bearer ' + login.json()['access_token']}


def test_dispense_skips_lot_expired_yesterday_in_vietnam(vn_today):
    manager, pharmacy, doctor = token('quanly'), token('duoc'), token('bs_noi')
    mid = _medicine(manager)
    expired = _expired_lot(pharmacy, mid, vn_today - timedelta(days=1))
    valid = _receive(pharmacy, mid, FAR)
    _, vid = prepare_visit()
    note = client.put(f'/api/visits/{vid}/clinical', headers=doctor,
                      json={'version': 0, 'diagnosis': 'Bệnh giả lập kiểm hạn dùng'})
    assert note.status_code == 200, note.text
    rx = client.post('/api/prescriptions', headers=doctor, json={
        'visit_id': vid, 'items': [{'medicine_id': mid, 'quantity': 2, 'directions': 'Uống thử nghiệm'}]})
    assert rx.status_code == 201, rx.text
    result = client.post(f"/api/prescriptions/{rx.json()['id']}/dispense", headers=pharmacy)
    assert result.status_code == 201, result.text
    assert {lot['stock_lot_id'] for lot in result.json()['lots']} == {valid}
    assert _quantity(expired) == 5


def test_stock_issue_treats_lot_expired_yesterday_in_vietnam_as_expired(vn_today):
    manager, pharmacy = token('quanly'), token('duoc')
    mid = _medicine(manager)
    expired = _expired_lot(pharmacy, mid, vn_today - timedelta(days=1))
    internal = client.post('/api/stock/issues', headers=pharmacy, json={
        'medicine_id': mid, 'quantity': 1, 'request_key': secrets.token_hex(8)})
    assert internal.status_code == 409, internal.text
    assert _quantity(expired) == 5
    disposal = client.post('/api/stock/issues', headers=pharmacy, json={
        'medicine_id': mid, 'quantity': 5, 'reason': 'expired_disposal', 'purpose': 'Hủy lô hết hạn giả lập',
        'lot_id': expired, 'request_key': secrets.token_hex(8)})
    assert disposal.status_code == 201, disposal.text
    assert _quantity(expired) == 0


def test_receipt_rejects_lot_expired_yesterday_in_vietnam(vn_today):
    manager, pharmacy = token('quanly'), token('duoc')
    mid = _medicine(manager)
    late = client.post('/api/stock/receipts', headers=pharmacy, json={
        'medicine_id': mid, 'lot_number': 'HD-' + secrets.token_hex(4), 'quantity': 5,
        'expiry_date': (vn_today - timedelta(days=1)).isoformat(), 'request_key': secrets.token_hex(8)})
    assert late.status_code == 422, late.text
    with db() as c:
        assert c.execute('SELECT COUNT(*) FROM stock_lots WHERE medicine_id=?', (mid,)).fetchone()[0] == 0


def test_controlled_receipt_uses_vietnam_date(vn_today):
    pharmacy = _account(['pharmacy', 'controlled_pharmacy'])
    reviewer = _account(['manager', 'controlled_reviewer'])
    with db(True) as c:
        c.execute("INSERT INTO medicines(name,base_unit,controlled) VALUES(?,'viên',1)",
                  ('Thuốc kiểm soát giả lập ' + secrets.token_hex(6),))
        mid = c.execute('SELECT last_insert_rowid()').fetchone()[0]
    body = {'medicine_id': mid, 'quantity': 5, 'reason': 'Nhập lô kiểm soát giả lập', 'register_ref': 'HD-TEST'}
    late = client.post('/api/controlled-receipts', headers=pharmacy, json={
        **body, 'lot_number': 'HD-' + secrets.token_hex(4),
        'expiry_date': (vn_today - timedelta(days=1)).isoformat(), 'request_key': secrets.token_hex(8)})
    assert late.status_code == 422, late.text
    pending = client.post('/api/controlled-receipts', headers=pharmacy, json={
        **body, 'lot_number': 'HD-' + secrets.token_hex(4),
        'expiry_date': (vn_today + timedelta(days=30)).isoformat(), 'request_key': secrets.token_hex(8)})
    assert pending.status_code == 201, pending.text
    rid = pending.json()['id']
    # Hết hạn trong lúc chờ duyệt: lùi ngày hạn của phiếu giả lập về hôm qua (giờ Việt Nam).
    with db(True) as c:
        c.execute('UPDATE controlled_receipts SET expiry_date=? WHERE id=?',
                  ((vn_today - timedelta(days=1)).isoformat(), rid))
    review = client.post(f'/api/controlled-receipts/{rid}/review', headers=reviewer, json={'approve': True})
    assert review.status_code == 409, review.text
    with db() as c:
        assert c.execute('SELECT COUNT(*) FROM stock_lots WHERE medicine_id=?', (mid,)).fetchone()[0] == 0
