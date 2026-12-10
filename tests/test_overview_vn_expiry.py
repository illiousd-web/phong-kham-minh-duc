"""Số "Lô thuốc cần chú ý" ở màn Tổng quan tính mốc 90 ngày theo ngày Việt Nam.

Trước đây mốc lấy từ ngày của CSDL: SQLite date('now') là ngày UTC, PostgreSQL
CURRENT_DATE theo múi giờ phiên. Từ 00:00 tới 07:00 giờ Việt Nam, ngày UTC còn là
hôm qua nên lô còn đúng 90 ngày (theo ngày Việt Nam) bị bỏ sót. Không chỉnh được
đồng hồ của SQLite, nên test cố định ngày Việt Nam đi trước ngày UTC một ngày, đúng
như trong khung giờ đó. Dữ liệu giả lập.
"""
import secrets
from datetime import datetime, timedelta, timezone

from app import main
from app.main import db
from tests.test_workflows import client, token


def _medicine(manager):
    # Thuốc riêng của test để không đổi tồn kho, FEFO của các test khác.
    created = client.post('/api/catalog/medicines', headers=manager,
                          json={'name': 'Thuốc giả lập tổng quan ' + secrets.token_hex(6), 'base_unit': 'viên'})
    assert created.status_code == 201, created.text
    return created.json()['id']


def _lot(medicine, expiry):
    with db(True) as c:
        c.execute('INSERT INTO stock_lots(medicine_id,lot_number,expiry_date,quantity) VALUES(?,?,?,?)',
                  (medicine, 'R2-' + secrets.token_hex(4), expiry.isoformat(), 5))


def _warning(manager):
    response = client.get('/api/overview', headers=manager)
    assert response.status_code == 200, response.text
    return response.json()['stock_warning']


def test_overview_counts_lots_by_vietnam_date_in_the_early_morning(monkeypatch):
    manager = token('quanly')
    vn_morning = datetime.now(timezone.utc).date() + timedelta(days=1)
    monkeypatch.setattr(main, 'vn_today', lambda: vn_morning, raising=False)
    medicine = _medicine(manager)
    before = _warning(manager)
    _lot(medicine, vn_morning + timedelta(days=90))  # còn đúng 90 ngày theo ngày Việt Nam: phải đếm
    _lot(medicine, vn_morning + timedelta(days=91))  # còn 91 ngày: chưa đếm
    assert _warning(manager) - before == 1


def test_overview_threshold_follows_the_vietnam_date_source(monkeypatch):
    manager = token('quanly')
    today = datetime.now(timezone.utc).date() + timedelta(days=400)
    monkeypatch.setattr(main, 'vn_today', lambda: today, raising=False)
    medicine = _medicine(manager)
    before = _warning(manager)
    _lot(medicine, today + timedelta(days=90))
    _lot(medicine, today + timedelta(days=91))
    assert _warning(manager) - before == 1
