"""Diễn tập khôi phục một bộ dữ liệu giả lập và đối chiếu qua LAN HTTPS."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import os
import secrets
import ssl
from time import perf_counter

from cryptography.exceptions import InvalidTag
import httpx
import psycopg
import pytest

from app import database, main
from scripts import backup_lan, install_db
from tests.s3_dues_cases import approve_discount, overdiscount_visit, seed_dues_visits
from tests.test_s2e_settlements import checked, complete_visit, payment
from . import test_tls_chrome_compat
from .conftest import IDS, PASSWORDS
from .test_ksk import isolated_ksk_database as isolated_ksk_database
from .test_v050_migration import create_db, drop_db


ATTACHMENT = b'%PDF-1.5\nS4b1 synthetic attachment\n%%EOF'


def seed_workflow(clients):
    unpaid, partial, paid, overpaid, review, closed = seed_dues_visits(clients, [100_000] * 6)
    cashier, manager = clients['cashier'], clients['manager']
    receipts = {
        visit: checked(cashier.post('/api/payments', json=payment(visit, amount)), 201)['id']
        for visit, amount in ((partial, 40_000), (paid, 100_000), (overpaid, 100_000), (closed, 100_000))
    }
    approve_discount(clients, overpaid, 25_000)
    proposal = checked(cashier.post('/api/adjustments', json={
        'visit_id': overpaid, 'kind': 'refund', 'payment_id': receipts[overpaid],
        'amount': 5_000, 'reason': 'Hoàn một phần tiền thừa giả lập',
    }), 201)
    approved = checked(manager.post(f"/api/adjustments/{proposal['id']}/review", json={'approve': True}))
    assert approved['status'] == 'approved'
    overdiscount_visit(clients, review)
    # Lượt thu đủ vẫn thuộc danh sách công nợ khi chưa kết thúc tài chính,
    # kể cả nếu diễn tập đi qua nửa đêm giờ Việt Nam.
    complete_visit(clients['doctor'], paid)
    complete_visit(clients['doctor'], closed)
    assert checked(cashier.post(f'/api/visits/{closed}/settle'))['kind'] == 'du_thu'

    # Một chỉ định cũ chưa tính thêm phí vào lượt khám giả lập.
    with database.db(True) as c:
        c.execute("""INSERT INTO orders(visit_id,category,name,status,requested_by,created_at)
                     VALUES(?,'lab','Xét nghiệm giả lập','ordered',?,?)""", (unpaid, IDS['doctor'], main.NOW()))
        order_id = c.execute('SELECT last_insert_rowid()').fetchone()[0]
    attachment_url = f'/api/orders/{order_id}/attachment'
    checked(clients['technician'].post(
        attachment_url, files={'file': ('s4b1.pdf', ATTACHMENT, 'application/pdf')},
    ))

    pharmacy = clients['pharmacy']
    medicine = checked(pharmacy.post('/api/catalog/medicines', json={
        'name': 'Vật tư giả lập S4b1', 'base_unit': 'cái',
    }), 201)['id']
    for lot, expiry, quantity in (('S4B1-A', '2098-01-01', 10), ('S4B1-B', '2099-01-01', 20)):
        checked(pharmacy.post('/api/stock/receipts', json={
            'medicine_id': medicine, 'lot_number': lot, 'expiry_date': expiry, 'quantity': quantity,
            'request_key': secrets.token_hex(12),
        }), 201)
    checked(pharmacy.post('/api/stock/issues', json={
        'medicine_id': medicine, 'quantity': 12, 'purpose': 'Xuất kho giả lập S4b1',
        'request_key': secrets.token_hex(12),
    }), 201)
    return (unpaid, partial, paid, overpaid, review, closed), attachment_url


@contextmanager
def https_clients(request, monkeypatch, root, url, uploads):
    root.mkdir(exist_ok=True)
    with monkeypatch.context() as patch:
        patch.setattr(test_tls_chrome_compat, 'ROOT', root)
        patch.setenv('CLINIC_DATA_DIR', str(root))
        patch.setenv('CLINIC_DATABASE_URL', url)
        patch.setenv('CLINIC_UPLOAD_DIR', str(uploads))
        serve = contextmanager(test_tls_chrome_compat.https_server.__wrapped__)
        with serve(request) as (origin, certdir), ExitStack() as stack:
            assert origin.startswith('https://')
            tls = ssl.create_default_context(cafile=str(certdir / 'ca.crt'))
            clients = {}
            for role in ('manager', 'admin', 'technician'):
                client = stack.enter_context(httpx.Client(
                    base_url=origin, verify=tls, trust_env=False,
                    headers={'Origin': origin, 'X-Clinic-Request': '1'},
                ))
                checked(client.post('/api/login', json={
                    'username': 'test_' + role, 'password': PASSWORDS[role],
                }))
                clients[role] = client
            yield clients


def https_snapshot(clients, settled, attachment_url):
    manager, admin, technician = (clients[role] for role in ('manager', 'admin', 'technician'))
    visits = checked(manager.get('/api/visits')) + checked(manager.get('/api/visits?history=true'))
    payments = checked(manager.get('/api/payments'))
    adjustments = checked(manager.get('/api/adjustments?history=true'))
    attachment = technician.get(attachment_url)
    attachment.raise_for_status()
    return {
        'visit_count': len(visits),
        'visits': visits,
        'payments': payments,
        'adjustments': adjustments,
        'collected': sum(row['amount'] for row in payments),
        'refunded': sum(row['amount'] for row in adjustments if row['kind'] == 'refund' and row['status'] == 'approved'),
        'dues': checked(manager.get('/api/dues')),
        'settlement': checked(manager.get(f'/api/visits/{settled}/settlement')),
        'closed': checked(admin.get('/api/financial-settlements?closed=true')),
        'stock': checked(manager.get('/api/stock')),
        'attachment_sha256': sha256(attachment.content).hexdigest(),
    }


def stock_ledger(url):
    with psycopg.connect(url) as c:
        movements = c.execute('''SELECT stock_lot_id,movement_type,quantity FROM stock_movements ORDER BY id''').fetchall()
        balances = dict(c.execute('''SELECT stock_lot_id,
            SUM(CASE WHEN movement_type='receipt' THEN quantity ELSE -quantity END)
            FROM stock_movements GROUP BY stock_lot_id''').fetchall())
    return movements, balances


def test_s4b1_encrypted_restore_preserves_clinic_state_over_https(request, monkeypatch, tmp_path, clients):
    source = os.environ['CLINIC_DATABASE_URL']
    source_root = tmp_path / 'source'
    source_uploads = source_root / 'attachments'
    monkeypatch.setattr(main, 'FILES', source_uploads)
    monkeypatch.setenv('CLINIC_UPLOAD_DIR', str(source_uploads))
    monkeypatch.setattr(backup_lan, 'DATABASE_URL', source)
    visits, attachment_url = seed_workflow(clients)
    unpaid, partial, paid, overpaid, review, settled = visits

    with https_clients(request, monkeypatch, source_root, source, source_uploads) as web:
        before = https_snapshot(web, settled, attachment_url)
    assert before['visit_count'] == 6
    assert {row['id'] for row in before['visits']} == set(visits)
    assert (before['collected'], before['refunded']) == (340_000, 5_000)
    assert {row['visit_id']: (row['due'], row['refund_due'], row['needs_review']) for row in before['dues']} == {
        unpaid: (100_000, 0, False), partial: (60_000, 0, False), paid: (0, 0, False),
        overpaid: (0, 20_000, False), review: (None, None, True),
    }
    assert [row['visit_id'] for row in before['closed']['items']] == [settled]
    assert before['settlement']['financial_settlement']['kind'] == 'du_thu'
    assert [(row['lot_number'], row['quantity']) for row in before['stock']] == [('S4B1-A', 0), ('S4B1-B', 18)]
    assert before['attachment_sha256'] == sha256(ATTACHMENT).hexdigest()
    ledger_before = stock_ledger(source)
    assert {row['id']: row['quantity'] for row in before['stock']} == ledger_before[1]

    key, wrong_key = tmp_path / 'key', tmp_path / 'wrong-key'
    backup_lan.generate_key(key)
    backup_lan.generate_key(wrong_key)
    started = perf_counter()
    archive = backup_lan.backup(tmp_path / 'backups', key)
    backup_seconds = perf_counter() - started
    assert ATTACHMENT not in archive.read_bytes()
    corrupt = tmp_path / 'corrupt.mdbackup'
    data = bytearray(archive.read_bytes())
    data[-20] ^= 1
    corrupt.write_bytes(data)

    target_name = 's4b1_restore_' + secrets.token_hex(6)
    target = create_db(target_name)
    try:
        restore_root = tmp_path / 'restored-data'
        uploads = restore_root / 'attachments'
        for invalid_archive, invalid_key in ((corrupt, key), (archive, wrong_key)):
            with pytest.raises(InvalidTag):
                backup_lan.restore(invalid_archive, invalid_key, target, uploads)
            assert not uploads.exists()
            with psycopg.connect(target) as c:
                assert c.execute("SELECT COUNT(*) FROM pg_tables WHERE schemaname='public'").fetchone()[0] == 0

        started = perf_counter()
        backup_lan.restore(archive, key, target, uploads, restore_amcheck=True)
        restore_seconds = perf_counter() - started
        print(f'S4b1: backup={backup_seconds:.3f}s, restore={restore_seconds:.3f}s')

        with https_clients(request, monkeypatch, restore_root, target, uploads) as web:
            assert https_snapshot(web, settled, attachment_url) == before
            assert stock_ledger(target) == ledger_before

            schema_before = install_db.fingerprint(target)
            files_before = {
                path.relative_to(restore_root): sha256(path.read_bytes()).hexdigest()
                for path in (*uploads.iterdir(), restore_root / 'caidat' / 'ui_settings.json')
            }
            other_uploads = tmp_path / 'rejected-target' / 'attachments'
            with pytest.raises(ValueError, match='database must be empty'):
                backup_lan.restore(archive, key, target, other_uploads)
            assert not other_uploads.exists()
            assert install_db.fingerprint(target) == schema_before
            assert {
                path.relative_to(restore_root): sha256(path.read_bytes()).hexdigest()
                for path in (*uploads.iterdir(), restore_root / 'caidat' / 'ui_settings.json')
            } == files_before
            assert https_snapshot(web, settled, attachment_url) == before
            assert stock_ledger(target) == ledger_before
            with psycopg.connect(target) as c:
                assert c.execute("SELECT COUNT(*) FROM audit_log WHERE event='backup_restored'").fetchone()[0] == 1
    finally:
        drop_db(target_name)
