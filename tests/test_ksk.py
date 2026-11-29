"""K1: luồng SQLite, giới hạn Excel và quay lui an toàn."""
from contextlib import ExitStack
from io import BytesIO
import os
import sqlite3

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from app import main, database
from app.index_migration import migrate_indexes
from app.ksk_import import read_rows, template_bytes
from app.ksk_migration import migrate_ksk, TABLES
from tests.ksk_cases import check_ksk, id_of, ok, person, staff_payload, workbook


def test_ksk_sqlite(monkeypatch, tmp_path):
    path = tmp_path / 'ksk.sqlite3'
    monkeypatch.setattr(main, 'DB', path)
    monkeypatch.setattr(database, 'DB', path)
    main.init_db()
    with database.db(True) as c:
        # Existing lab approval behavior in the demo with the legacy ICD mode.
        c.execute("INSERT INTO prescription_settings VALUES('require_primary_icd10','false') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
        doctor_id = c.execute("SELECT id FROM users WHERE username='bs_noi'").fetchone()[0]
    names = {'admin': 'quantri', 'manager': 'quanly', 'reception': 'letan', 'doctor': 'bs_noi',
             'doctor2': 'bs_san', 'cashier': 'thungan', 'technician': 'kythuat'}

    def session(stack, username, password):
        web = stack.enter_context(TestClient(main.app))
        login = ok(web.post('/api/login', json={'username': username, 'password': password}))
        web.headers['Authorization'] = 'Bearer ' + login['access_token']
        return web

    with ExitStack() as stack:
        clients = {role: session(stack, username, os.environ['DEMO_PASSWORD']) for role, username in names.items()}
        staff = staff_payload()
        id_of(clients['admin'].post('/api/accounts', json=staff))
        clients['ksk'] = session(stack, staff['username'], staff['password'])
        check_ksk(clients, database.db, doctor_id)


def test_ksk_migration_sqlite(monkeypatch, tmp_path):
    from app import ksk_migration
    path = tmp_path / 'v22.sqlite3'
    monkeypatch.setattr(main, 'DB', path)
    monkeypatch.setattr(database, 'DB', path)
    monkeypatch.setattr(ksk_migration, 'migrate_ksk', lambda c: None)
    main.init_db()
    with database.db(True) as c:
        before = c.execute('SELECT name,sql FROM sqlite_master ORDER BY name').fetchall()
        patients = c.execute('SELECT * FROM patients').fetchall()
        assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 22
        migrate_ksk(c)
        migrate_ksk(c)
        assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 23
        with pytest.raises(ValueError, match='023'):
            migrate_indexes(c, down=True)
        migrate_ksk(c, down=True)
        migrate_ksk(c, down=True)
        assert c.execute('SELECT name,sql FROM sqlite_master ORDER BY name').fetchall() == before
        assert c.execute('SELECT * FROM patients').fetchall() == patients
        assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 22
        migrate_ksk(c)
        c.execute("INSERT INTO ksk_companies(name,tax_code,address,contact,phone) VALUES('Giả lập','0000000000','Mẫu','Mẫu','Mẫu')")
        with pytest.raises(ValueError, match='đã có dữ liệu'):
            migrate_ksk(c, down=True)
        assert all(c.execute('SELECT 1 FROM sqlite_master WHERE name=?', (name,)).fetchone() for name in TABLES)
        assert c.execute('SELECT COUNT(*) FROM ksk_companies').fetchone()[0] == 1
        assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 23
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA foreign_key_check').fetchall() == []


def test_ksk_excel_limit_and_formula():
    from fastapi import HTTPException

    content = workbook([person(i, doc=f'00000000{i:04d}') for i in range(2000)])
    assert len(read_rows(content)) == 2000
    book = load_workbook(BytesIO(content))
    book.active.append(person(2001))
    out = BytesIO()
    book.save(out)
    book.close()
    with pytest.raises(HTTPException, match='2.000') as error:
        read_rows(out.getvalue())
    assert error.value.status_code == 422
    book = load_workbook(BytesIO(template_bytes()))
    values = list(person(1))
    values[0] = '=A1'
    book.active.append(values)
    out = BytesIO()
    book.save(out)
    book.close()
    assert 'Không dùng công thức' in read_rows(out.getvalue())[0]['reasons'][0]
