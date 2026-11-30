"""Mẫu 03 migrations and clinical workflows on SQLite."""
from contextlib import ExitStack
import os

from fastapi.testclient import TestClient
import pytest

from app import database, main
from tests.ksk_cases import id_of, ok, staff_payload
from tests.ksk_mau03_cases import check_legacy_documents, check_mau03, check_rollback


@pytest.fixture
def sqlite_mau03(monkeypatch, tmp_path):
    path = tmp_path / 'mau03.sqlite3'
    monkeypatch.setattr(main, 'DB', path)
    monkeypatch.setattr(database, 'DB', path)
    main.init_db()
    return database.db


@pytest.fixture
def mau03_clients(sqlite_mau03):
    password = os.environ['DEMO_PASSWORD']
    names = {'admin': 'quantri', 'reception': 'letan', 'manager': 'quanly', 'doctor': 'bs_noi', 'doctor2': 'bs_san'}
    with ExitStack() as stack:
        def login(user, pw):
            client = stack.enter_context(TestClient(main.app))
            response = ok(client.post('/api/login', json={'username': user, 'password': pw}))
            client.headers['Authorization'] = 'Bearer ' + response['access_token']
            return client, response['user']['id']

        clients, ids = {}, {}
        for role, user in names.items():
            clients[role], ids[role] = login(user, password)
        staff = staff_payload()
        id_of(clients['admin'].post('/api/accounts', json=staff))
        clients['ksk'], _ = login(staff['username'], staff['password'])
        yield clients, ids, {'doctor': password, 'doctor2': password}


def test_ksk_mau03_sqlite(mau03_clients, sqlite_mau03):
    clients, ids, passwords = mau03_clients
    check_mau03(clients, sqlite_mau03, ids['doctor'], ids['doctor2'], passwords)


def test_ksk_mau03_migration_sqlite(sqlite_mau03):
    with sqlite_mau03(True) as c:
        def schema():
            return {row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        check_rollback(c, schema)
        assert c.execute('PRAGMA foreign_key_check').fetchall() == []


def test_ksk_mau03_k1_documents_sqlite(mau03_clients, sqlite_mau03):
    clients, ids, _ = mau03_clients
    check_legacy_documents(clients, sqlite_mau03, ids['doctor'])
