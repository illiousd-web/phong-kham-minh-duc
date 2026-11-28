"""Fixtures for the forced PostgreSQL/MinhDuc shutdown in Windows CI."""
import argparse
import json
import os
from pathlib import Path
import time

import psycopg
from windows_e2e import DATA, ENV, owner_url, session

from app.startup_data_status import STATUS_FILE
from scripts.install_db import load, with_db

COMMITTED = 'R1 CI da luu'
UNCOMMITTED = ('R1 CI dang luu', 'R1 CI ghi them trong cung giao dich')


def super_url():
    config = argparse.Namespace(clinic_env=DATA / 'clinic.env', owner_env=None,
                                super_env=DATA / 'quantri' / 'postgres.env')
    return with_db(load(config)['super'], 'minhduc')


def verify_amcheck():
    with psycopg.connect(ENV['CLINIC_DATABASE_URL']) as con:
        checks = con.execute("""
            SELECT n.nspname, p.proname, has_function_privilege(p.oid, 'EXECUTE')
            FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
            JOIN pg_proc p ON p.pronamespace = n.oid
            WHERE e.extname = 'amcheck' AND p.proname IN ('verify_heapam', 'bt_index_check')
        """).fetchall()
    assert {name for _, name, _ in checks} == {'verify_heapam', 'bt_index_check'}, checks
    assert all(schema == 'pg_catalog' and not allowed for schema, _, allowed in checks), checks


def prepare_upgrade():
    # Chỉ CSDL giả lập trên CI. Mô phỏng bản cũ chưa cài phần mở rộng.
    verify_amcheck()
    with psycopg.connect(super_url()) as con:
        con.execute('DROP EXTENSION IF EXISTS amcheck')


def prepare():
    verify_amcheck()
    call = session()
    status, _ = call('POST', '/api/catalog/services',
                     {'name': COMMITTED, 'price': 178000, 'category': 'procedure', 'code': 'R1-CI-DA-LUU'})
    assert status == 201
    with psycopg.connect(owner_url()) as con:
        con.execute("""
            CREATE FUNCTION r1_ci_pause() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                INSERT INTO service_catalog (name, price)
                VALUES ('R1 CI ghi them trong cung giao dich', 182000);
                PERFORM pg_sleep(90);
                RETURN NEW;
            END $$;
            CREATE TRIGGER r1_ci_pause AFTER INSERT ON service_catalog FOR EACH ROW
            WHEN (NEW.name = 'R1 CI dang luu') EXECUTE FUNCTION r1_ci_pause();
        """)


def write_in_progress():
    call = session()
    call('POST', '/api/catalog/services', {'name': UNCOMMITTED[0], 'price': 180000})
    raise AssertionError('Giao dịch diễn tập đã trả về trước khi bị ngắt.')


def wait_for_write():
    deadline = time.monotonic() + 12
    with psycopg.connect(ENV['CLINIC_DATABASE_URL'], autocommit=True) as con:
        while time.monotonic() < deadline:
            pending = con.execute("""
                SELECT count(*) FROM pg_stat_activity
                WHERE datname = current_database() AND usename = current_user
                  AND wait_event = 'PgSleep' AND query LIKE 'INSERT INTO service_catalog%'
                  AND xact_start IS NOT NULL
            """).fetchone()[0]
            if pending == 1:
                print('Giao dịch HTTPS đã ghi hai dòng và đang chờ trước khi commit.')
                return
            time.sleep(0.1)
    raise AssertionError('Chưa vào được giao dịch ghi do dịch vụ Minh Đức thực hiện.')


def verify_transactions():
    with psycopg.connect(owner_url()) as con:
        kept = con.execute("""
            SELECT s.price, s.code, c.category, a.event
            FROM service_catalog s
            JOIN service_categories c ON c.service_id = s.id
            JOIN audit_log a ON a.object_id = s.id AND a.object_type = 'service'
            WHERE s.name = %s
        """, (COMMITTED,)).fetchall()
        assert kept == [(178000, 'R1-CI-DA-LUU', 'procedure', 'service_created')], kept
        assert con.execute('SELECT count(*) FROM service_catalog WHERE name = ANY(%s)',
                           (list(UNCOMMITTED),)).fetchone() == (0,)
        for name in ('fsync', 'synchronous_commit', 'full_page_writes'):
            assert con.execute('SELECT current_setting(%s)', (name,)).fetchone() == ('on',), name
        assert con.execute('SELECT pg_is_in_recovery()').fetchone() == (False,)
    print('Giao dịch đã lưu còn đủ danh mục, loại dịch vụ và nhật ký. Cả hai dòng của giao dịch dở đều vắng.')


def insert_mismatch():
    with psycopg.connect(owner_url()) as con:
        mid = con.execute(
            "INSERT INTO medicines (name, base_unit, code) VALUES ('R1 CI', 'vien', 'R1-CI-THUOC') RETURNING id"
        ).fetchone()[0]
        con.execute("""
            INSERT INTO stock_lots (medicine_id, lot_number, expiry_date, quantity)
            VALUES (%s, 'R1-CI-LECH', '2099-01-01', 1)
        """, (mid,))


def clear_mismatch():
    with psycopg.connect(owner_url()) as con:
        con.execute("DELETE FROM stock_lots WHERE lot_number = 'R1-CI-LECH'")
        con.execute("DELETE FROM medicines WHERE code = 'R1-CI-THUOC'")


def verify_result(alert, abnormal):
    result = json.loads((DATA / STATUS_FILE).read_text(encoding='utf-8'))
    assert result['readable_backup'].endswith('.mdbackup'), result
    assert 0 < result['duration_seconds'] < 60, result
    status, counts = session()('GET', '/api/queue-counts')
    assert status == 200
    if abnormal:
        expected = 'Tồn kho không khớp sổ biến động hoặc có số lượng sai ở lô mã'
        assert len(result['warnings']) == 1 and expected in result['warnings'][0], result
        assert expected in alert.read_text(encoding='utf-8-sig')
        assert expected in counts['startup_data_warning'] and 'Gọi người hỗ trợ' in counts['startup_data_warning']
        with psycopg.connect(owner_url()) as con:
            assert con.execute("SELECT quantity FROM stock_lots WHERE lot_number = 'R1-CI-LECH'").fetchone() == (1,)
        label = 'Bất thường'
    else:
        assert result['warnings'] == [] and not alert.exists(), result
        assert 'startup_data_warning' not in counts
        label = 'Bình thường'
    journal = (DATA / 'nhatky' / 'kiem-tra-sau-mat-dien.log').read_text(encoding='utf-8')
    assert f'] {label}' in journal and 'Kiểm tra cấu trúc PostgreSQL đạt.' in journal
    timing = f'R1 — {label}. Thời gian kiểm tra trên runner Windows: {result["duration_seconds"]:.3f} giây.'
    print(timing)
    if summary := os.getenv('GITHUB_STEP_SUMMARY'):
        with Path(summary).open('a', encoding='utf-8') as handle:
            handle.write(f'- {timing}\n')


def cleanup():
    clear_mismatch()
    with psycopg.connect(super_url()) as con:
        con.execute("""
            SELECT pg_cancel_backend(pid) FROM pg_stat_activity WHERE datname = current_database()
                  AND wait_event = 'PgSleep' AND query LIKE 'INSERT INTO service_catalog%'
        """)
        con.execute('DROP TRIGGER IF EXISTS r1_ci_pause ON service_catalog')
        con.execute('DROP FUNCTION IF EXISTS r1_ci_pause()')
        con.execute("""
            DELETE FROM service_categories WHERE service_id IN (
                SELECT id FROM service_catalog WHERE name = %s AND code = 'R1-CI-DA-LUU'
            )
        """, (COMMITTED,))
        con.execute("DELETE FROM service_catalog WHERE name = %s AND code = 'R1-CI-DA-LUU'", (COMMITTED,))


def main():
    if os.name != 'nt' or os.environ.get('GITHUB_ACTIONS') != 'true':
        raise SystemExit('Chỉ dùng dữ liệu diễn tập mất điện trên Windows CI.')
    commands = {'prepare': prepare, 'write': write_in_progress, 'waiting': wait_for_write,
                'verify-transactions': verify_transactions, 'mismatch': insert_mismatch,
                'clear': clear_mismatch, 'cleanup': cleanup,
                'prepare-upgrade': prepare_upgrade, 'verify-amcheck': verify_amcheck}
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=[*commands, 'normal', 'abnormal'])
    parser.add_argument('--alert', type=Path)
    args = parser.parse_args()
    if args.command in ('normal', 'abnormal'):
        verify_result(args.alert, args.command == 'abnormal')
    else:
        commands[args.command]()


if __name__ == '__main__':
    main()
