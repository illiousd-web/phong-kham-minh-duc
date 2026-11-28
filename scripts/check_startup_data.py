"""Check PostgreSQL, stock and the local backup after Windows starts."""
import argparse
from datetime import datetime
import io
import os
from pathlib import Path
import tarfile
import time
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag
import psycopg
from psycopg import sql

from app.labels import VN_TZ
from app.startup_data_status import ACTION, ALERT_TITLE, STATUS_FILE
from scripts.backup_job import write_json
from scripts.install_db import load, with_db

PG_OPTIONS = ('-c default_transaction_read_only=on -c lock_timeout=1000 '
              '-c max_parallel_workers_per_gather=0 -c work_mem=4MB')
READY_SECONDS = 15
BACKUP_SECONDS = 12
STRUCTURE_QUERY = """
    WITH tables AS (
        SELECT c.oid, c.reltoastrelid FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'm')
    ), indexed_relations AS (
        SELECT oid FROM tables
        UNION ALL SELECT reltoastrelid FROM tables WHERE reltoastrelid <> 0
    )
    SELECT EXISTS (
        SELECT FROM tables t, {amcheck}.verify_heapam(t.oid, on_error_stop => true, check_toast => true)
    ), (
        SELECT count({amcheck}.bt_index_check(i.indexrelid, false))
        FROM indexed_relations r JOIN pg_index i ON i.indrelid = r.oid
        JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_am a ON a.oid = c.relam
        WHERE a.amname = 'btree' AND c.relkind = 'i' AND i.indisvalid AND i.indisready AND i.indislive
    )
"""
STOCK_QUERY = """
    WITH ledger AS (
        SELECT stock_lot_id,
               SUM(CASE WHEN movement_type = ANY(%s) THEN quantity
                        WHEN movement_type = ANY(%s) THEN -quantity::bigint END) AS balance,
               BOOL_OR(movement_type <> ALL(%s) OR quantity <= 0) AS invalid
        FROM public.stock_movements
        GROUP BY stock_lot_id
    )
    SELECT COALESCE(lot.id, ledger.stock_lot_id)
    FROM public.stock_lots AS lot
    FULL JOIN ledger ON ledger.stock_lot_id = lot.id
    WHERE lot.id IS NULL OR lot.quantity < 0 OR ledger.invalid
          OR lot.quantity IS DISTINCT FROM COALESCE(ledger.balance, 0)
    ORDER BY 1 LIMIT 6
"""


def wait_ready(url):
    deadline = time.monotonic() + READY_SECONDS
    while time.monotonic() < deadline:
        try:
            with psycopg.connect(url, connect_timeout=2, options=PG_OPTIONS + ' -c statement_timeout=1000') as con:
                recovering, amcheck_schema = con.execute("""
                    SELECT pg_is_in_recovery(), (
                        SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
                        WHERE e.extname = 'amcheck'
                    )
                """).fetchone()
                if not recovering:
                    return amcheck_schema
        except psycopg.OperationalError:
            pass
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))
    raise TimeoutError


def check_structure(url, schema):
    # Cùng các hàm kiểm bảng và chỉ mục B-tree mà pg_amcheck dùng. Một phiên
    # chỉ đọc và một câu lệnh giới hạn cả lượt quét, giữ khóa tương thích với ghi khám.
    query = sql.SQL(STRUCTURE_QUERY).format(amcheck=sql.Identifier(schema))
    with psycopg.connect(url, connect_timeout=2, options=PG_OPTIONS + ' -c statement_timeout=18000') as con:
        corruption_found, _ = con.execute(query).fetchone()
        return not corruption_found


def stock_mismatches(url):
    from app.stock import INCOMING, OUTGOING

    with psycopg.connect(url, connect_timeout=2, options=PG_OPTIONS + ' -c statement_timeout=5000') as con:
        rows = con.execute(STOCK_QUERY, (list(INCOMING), list(OUTGOING), list(INCOMING | OUTGOING)))
        return [lot_id for lot_id, in rows]


def check_backup(path, key_path):
    from scripts.backup_lan import decrypt_chunks, key_bytes

    deadline = time.monotonic() + BACKUP_SECONDS
    with path.open('rb') as handle:
        blocks = decrypt_chunks(handle, key_bytes(key_path))
        first = next(blocks, b'')
        with tarfile.open(fileobj=io.BytesIO(first), mode='r|') as archive:
            member = archive.next()
            if member is None or member.name != 'database.dump' or not member.isfile():
                raise ValueError('Thiếu dữ liệu PostgreSQL trong bản sao lưu.')
            if archive.extractfile(member).read(5) != b'PGDMP':
                raise ValueError('Không đọc được định dạng bản sao PostgreSQL.')
        # Đọc hết tệp để xác thực mã AES-GCM bằng khóa hiện tại, không tạo bản rõ trên đĩa.
        for _ in blocks:
            if time.monotonic() >= deadline:
                raise TimeoutError
        if time.monotonic() >= deadline:
            raise TimeoutError


def inspect(urls, backup_dir, key):
    checks, warnings = [], []
    backup_name = None
    try:
        amcheck_schema = wait_ready(urls['app'])
        checks.append('PostgreSQL đã hoàn tất phục hồi và nhận kết nối.')
    except (TimeoutError, psycopg.Error, KeyError):
        warnings.append('Chưa xác nhận được PostgreSQL đã hoàn tất phục hồi và nhận kết nối.')
    else:
        if not amcheck_schema:
            warnings.append('Chưa kiểm được cấu trúc CSDL vì phần mở rộng amcheck chưa được bật.')
        else:
            try:
                admin = with_db(urls['super'], urlsplit(urls['app']).path.lstrip('/'))
                if check_structure(admin, amcheck_schema):
                    checks.append('Kiểm tra cấu trúc PostgreSQL đạt.')
                else:
                    warnings.append('Kiểm tra cấu trúc PostgreSQL báo lỗi.')
            except psycopg.errors.QueryCanceled:
                warnings.append('Chưa kiểm xong cấu trúc PostgreSQL trong thời gian cho phép.')
            except psycopg.errors.DataCorrupted:
                warnings.append('Kiểm tra cấu trúc PostgreSQL báo lỗi.')
            except (psycopg.Error, KeyError):
                warnings.append('Chưa kiểm được cấu trúc CSDL. Đề nghị người hỗ trợ xem nhật ký PostgreSQL.')
        try:
            mismatches = stock_mismatches(urls['app'])
            if mismatches:
                lots = ', '.join(str(lot_id) for lot_id in mismatches[:5])
                remaining = ' và các lô khác' if len(mismatches) > 5 else ''
                warnings.append(f'Tồn kho không khớp sổ biến động hoặc có số lượng sai ở lô mã {lots}{remaining}.')
            else:
                checks.append('Tồn kho từng lô khớp sổ biến động và không có số âm.')
        except psycopg.Error:
            warnings.append('Chưa đối chiếu được tồn kho theo lô và sổ biến động.')

    latest = None
    try:
        latest = max(backup_dir.glob('minhduc-*.mdbackup'), key=lambda p: (p.stat().st_mtime_ns, p.name), default=None)
        if latest is None:
            warnings.append('Chưa tìm thấy bản sao lưu trên máy chủ.')
        else:
            check_backup(latest, key)
            backup_name = latest.name
            checks.append(f'Bản sao lưu gần nhất đọc được: {backup_name}.')
    except TimeoutError:
        warnings.append(f'Chưa đọc hết bản sao lưu {latest.name} trong thời gian cho phép.')
    except (OSError, ValueError, InvalidTag, tarfile.TarError):
        name = f' {latest.name}' if latest else ' gần nhất'
        warnings.append(f'Không đọc hoặc xác thực được bản sao lưu{name}. Đề nghị người hỗ trợ kiểm tra bản cũ hơn.')
    return checks, warnings, backup_name


def publish(data, alert_file, started, checks, warnings, backup):
    checked_at = datetime.now(VN_TZ).strftime('%d/%m/%Y %H:%M:%S')
    duration = time.monotonic() - started
    result = 'Bất thường hoặc chưa kiểm xong' if warnings else 'Bình thường'
    detail = [f'[{checked_at}] {result}. Thời gian kiểm tra: {duration:.2f} giây.', *checks, *warnings]
    with (data / 'nhatky' / 'kiem-tra-sau-mat-dien.log').open('a', encoding='utf-8') as handle:
        handle.write('\n'.join(detail) + '\n')
    write_json(data / STATUS_FILE, dict(checked_at=checked_at, duration_seconds=round(duration, 3),
                                      warnings=warnings, readable_backup=backup))
    if alert_file:
        if warnings:
            alert_file.write_text('\n'.join([ALERT_TITLE, *detail, ACTION]) + '\n', encoding='utf-8-sig', newline='\r\n')
        else:
            alert_file.unlink(missing_ok=True)
    print(detail[0])


def main():
    parser = argparse.ArgumentParser(description='Kiểm tra dữ liệu sau khi bật máy.')
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--alert-file', type=Path)
    args = parser.parse_args()
    started = time.monotonic()
    data = args.data_dir
    secrets_dir = data / 'quantri'
    config = argparse.Namespace(clinic_env=data / 'clinic.env', owner_env=None, super_env=secrets_dir / 'postgres.env')
    try:
        urls = load(config)
    except (OSError, KeyError, ValueError):
        urls = {}
        try:
            # Kiểm được phần còn lại nếu chỉ thiếu thông tin siêu quản trị.
            config.super_env = None
            urls = load(config)
        except (OSError, KeyError, ValueError):
            pass
    backup_dir = Path(os.environ.get('CLINIC_BACKUP_DIR', data / 'backups'))
    checks, warnings, backup = inspect(urls, backup_dir, secrets_dir / 'backup.key')
    publish(data, args.alert_file, started, checks, warnings, backup)


if __name__ == '__main__':
    main()
