"""Read-only reconciliation and admin-only warning on the PostgreSQL LAN app."""
import secrets
from urllib.parse import urlsplit, urlunsplit

from cryptography.exceptions import InvalidTag
import psycopg
from psycopg import sql
import pytest

from app import queue_counts
from app.startup_data_status import STATUS_FILE
from lan_tests.conftest import SOURCE, client_for
from scripts.backup_job import write_json
from scripts.backup_lan import encrypt_archive, generate_key, key_bytes
from scripts.check_startup_data import check_backup, check_structure, inspect, stock_mismatches, wait_ready


@pytest.fixture
def stock_db():
    dbname = 'clinic_r1_' + secrets.token_hex(6)
    with psycopg.connect(SOURCE, autocommit=True) as con:
        con.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(dbname)))
    url = urlunsplit(urlsplit(SOURCE)._replace(path='/' + dbname))
    try:
        with psycopg.connect(url) as con:
            con.execute("""
                CREATE EXTENSION amcheck WITH SCHEMA pg_catalog;
                CREATE TABLE stock_lots (id bigint PRIMARY KEY, quantity int NOT NULL);
                CREATE TABLE stock_movements (
                    stock_lot_id bigint NOT NULL, movement_type text NOT NULL, quantity int NOT NULL
                );
                INSERT INTO stock_lots VALUES (1, 9), (2, 2), (3, 0), (4, 0);
                INSERT INTO stock_movements VALUES
                    (1, 'receipt', 10), (1, 'issue', 2), (1, 'rx_dispense', 3),
                    (1, 'controlled_receipt', 4), (2, 'patient_return_quarantine', 2),
                    (4, 'receipt', 1), (4, 'rx_dispense', 1)
            """)
        yield url
    finally:
        with psycopg.connect(SOURCE, autocommit=True) as con:
            con.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(dbname)))


def test_stock_balances_and_faults(stock_db):
    assert stock_mismatches(stock_db) == []
    with psycopg.connect(stock_db) as con:
        con.execute("""
            UPDATE stock_lots SET quantity = 99 WHERE id = 1;
            UPDATE stock_lots SET quantity = -1 WHERE id = 3;
            INSERT INTO stock_movements VALUES
                (2, 'unknown', 1), (4, 'receipt', 0), (5, 'receipt', 2)
        """)
    assert stock_mismatches(stock_db) == [1, 2, 3, 4, 5]
    with psycopg.connect(stock_db) as con:
        assert con.execute('SELECT quantity FROM stock_lots ORDER BY id').fetchall() == [(99,), (2,), (-1,), (0,)]
        assert con.execute('SELECT count(*) FROM stock_movements').fetchone() == (10,)


def test_ready_and_check_structure_read_only(stock_db):
    schema = wait_ready(stock_db)
    assert schema == 'pg_catalog'
    assert check_structure(stock_db, schema)


@pytest.mark.parametrize('target', ['catalog', 'other-schema', 'toast', 'toast-index'])
def test_structure_checks_relations_outside_public(stock_db, target):
    with psycopg.connect(stock_db) as con:
        con.execute('CREATE SCHEMA r2a; CREATE TABLE r2a.payload (body text)')
        toast, toast_index = con.execute('''
            SELECT t.reltoastrelid, i.indexrelid FROM pg_class t
            JOIN pg_index i ON i.indrelid = t.reltoastrelid WHERE t.oid = 'r2a.payload'::regclass
        ''').fetchone()
        catalog, payload = con.execute("SELECT 'pg_catalog.pg_class'::regclass::oid, 'r2a.payload'::regclass::oid").fetchone()
        heap = {'catalog': catalog, 'other-schema': payload, 'toast': toast}.get(target, 0)
        btree = toast_index if target == 'toast-index' else 0
        # Móc kiểm thử báo lỗi ở đúng quan hệ được chọn, không làm hỏng trang dữ liệu.
        con.execute(sql.SQL('''
            CREATE FUNCTION r2a.verify_heapam(relation regclass, on_error_stop boolean, check_toast boolean)
            RETURNS SETOF text LANGUAGE plpgsql AS $$
            BEGIN
                ASSERT current_setting('transaction_read_only') = 'on';
                IF relation = {heap}::oid THEN
                    RETURN NEXT 'Lỗi cấu trúc giả lập';
                END IF;
            END $$;
            CREATE FUNCTION r2a.bt_index_check(relation regclass, heapallindexed boolean)
            RETURNS void LANGUAGE plpgsql AS $$
            BEGIN
                ASSERT current_setting('transaction_read_only') = 'on';
                IF relation = {btree}::oid THEN
                    RAISE EXCEPTION 'Lỗi chỉ mục TOAST giả lập' USING ERRCODE = 'XX001';
                END IF;
            END $$
        ''').format(heap=sql.Literal(heap), btree=sql.Literal(btree)))

    assert check_structure(stock_db, 'pg_catalog')
    if btree:
        with pytest.raises(psycopg.errors.DataCorrupted, match='Lỗi chỉ mục TOAST giả lập'):
            check_structure(stock_db, 'r2a')
    else:
        assert not check_structure(stock_db, 'r2a')


def test_missing_amcheck_still_reconciles_stock(stock_db, tmp_path):
    with psycopg.connect(stock_db) as con:
        con.execute('DROP EXTENSION IF EXISTS amcheck')
        con.execute('UPDATE stock_lots SET quantity = 50 WHERE id = 1')
    checks, warnings, _ = inspect({'app': stock_db}, tmp_path, tmp_path / 'key')
    assert 'PostgreSQL đã hoàn tất phục hồi và nhận kết nối.' in checks
    assert 'Chưa kiểm được cấu trúc CSDL vì phần mở rộng amcheck chưa được bật.' in warnings
    assert 'Tồn kho không khớp sổ biến động hoặc có số lượng sai ở lô mã 1.' in warnings


def test_backup_authenticates_entire_file_with_installed_key(tmp_path):
    key = tmp_path / 'key'
    generate_key(key)
    dump = tmp_path / 'database.dump'
    dump.write_bytes(b'PGDMP' + b'x' * (2 * 1024 * 1024))
    archive = tmp_path / 'minhduc-synthetic.mdbackup'
    encrypt_archive([(dump, dump.name)], archive, key_bytes(key))
    check_backup(archive, key)
    with archive.open('r+b') as handle:
        handle.seek(-(128 * 1024), 2)
        original = handle.read(1)
        handle.seek(-1, 1)
        handle.write(bytes([original[0] ^ 1]))
    with pytest.raises(InvalidTag):
        check_backup(archive, key)


def test_startup_warning_is_visible_only_to_admin(monkeypatch, tmp_path):
    monkeypatch.setattr(queue_counts, 'DATA', tmp_path)
    warning = 'Tồn kho không khớp sổ biến động hoặc có số lượng sai ở lô mã 1.'
    write_json(tmp_path / STATUS_FILE, {'checked_at': '29/11/2026 07:30:00', 'warnings': [warning],
                                      'readable_backup': 'minhduc-synthetic.mdbackup'})
    with client_for('admin') as admin, client_for('reception') as reception, client_for() as guest:
        response = admin.get('/api/queue-counts')
        assert response.status_code == 200
        message = response.json()['startup_data_warning']
        assert warning in message and 'Gọi người hỗ trợ' in message
        assert 'minhduc-synthetic.mdbackup' in message
        response = reception.get('/api/queue-counts')
        assert response.status_code == 200 and 'startup_data_warning' not in response.json()
        assert guest.get('/api/queue-counts').status_code == 401
        write_json(tmp_path / STATUS_FILE, {'warnings': []})
        assert 'startup_data_warning' not in admin.get('/api/queue-counts').json()
