"""K3b SQLite settlement, report reconciliation and migration."""
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app import main
from tests.ksk_billing_cases import check_empty_migration, check_settlement_and_payments
from tests.ksk_cases import ok
from tests.test_ksk_mau03 import mau03_clients as mau03_clients, sqlite_mau03 as sqlite_mau03


def test_ksk_billing_sqlite(mau03_clients, sqlite_mau03):
    clients, ids, passwords = mau03_clients
    with TestClient(main.app) as cashier:
        login = ok(cashier.post('/api/login', json={'username': 'thungan', 'password': passwords['doctor']}))
        cashier.headers['Authorization'] = 'Bearer ' + login['access_token']
        ident = check_settlement_and_payments({**clients, 'cashier': cashier}, sqlite_mau03, ids, passwords['doctor2'])
    with sqlite_mau03(True) as c:
        for query in ('UPDATE ksk_transfer_receipts SET amount=1 WHERE id=?',
                      'DELETE FROM ksk_transfer_receipts WHERE id=?',
                      "UPDATE ksk_transfer_voids SET reason='Khác' WHERE receipt_id=?",
                      'DELETE FROM ksk_transfer_voids WHERE receipt_id=?'):
            with pytest.raises(sqlite3.IntegrityError, match='giữ nguyên'):
                c.execute(query, (ident,))


def test_ksk_billing_migration_sqlite(sqlite_mau03):
    with sqlite_mau03(True) as c:
        def snapshot():
            return [tuple(row) for row in c.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name')]

        check_empty_migration(c, snapshot)
        assert c.execute('PRAGMA foreign_key_check').fetchall() == []
