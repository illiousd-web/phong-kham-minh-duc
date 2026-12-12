"""Operator-only LAN setup, never creates demo users or inventory."""
import argparse
import getpass
import os
import warnings
from app.config import LAN
from app.database import db, migrate
from app.accounts import AccountInput, create_account
from app.auth import pw_hash
from datetime import datetime, timezone


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('migrate')
    sub.add_parser('rollback-drug-keys', help='Khôi phục khóa danh mục thuốc trước chuẩn hóa')
    sub.add_parser('rollback-ksk-billing', help='Quay lui migration 026 khi chưa có dữ liệu quyết toán KSK')
    sub.add_parser('rollback-ksk-k3a', help='Quay lui migration 025 khi chưa có dữ liệu K3a')
    sub.add_parser('rollback-ksk-mau03', help='Quay lui migration 024 khi chưa có hồ sơ Mẫu 03')
    sub.add_parser('rollback-ksk', help='Quay lui migration 023 khi chưa có dữ liệu khám sức khỏe đoàn')
    sub.add_parser('rollback-manual-prices', help='Quay lui migration giá nhập tay nếu chưa có dữ liệu của chức năng này')
    sub.add_parser('rollback-s2a', help='Quay lui S2a khi chưa có thông tin phòng khám hoặc chữ ký')
    sub.add_parser('rollback-s2c', help='Quay lui migration 017 khi chưa có bản ký')
    sub.add_parser('rollback-s2b', help='Quay lui S2b khi chưa có dữ liệu kho mới')
    sub.add_parser('rollback-indexes', help='Quay lui migration 022 (chỉ mục H3/H4); không đổi dữ liệu')
    sub.add_parser('rollback-stock-request-keys', help='Quay lui migration 021 khi chưa có phiếu kho mang mã thao tác')
    user = sub.add_parser('create-admin')
    user.add_argument('--username', required=True)
    user.add_argument('--name', required=True)
    user.add_argument('--password-env', help='Unattended install only: read the password from this '
                      'environment variable (removed immediately), never from the command line')
    args = parser.parse_args()
    if args.command == 'rollback-drug-keys':
        from app.drug_key_migration import migrate_drug_keys
        try:
            with db(True) as c:
                migrate_drug_keys(c, down=True)
        except ValueError as exc:
            parser.exit(1, f'{exc}\n')
        print('Đã kiểm tra và quay lui chuẩn hóa khóa thuốc nếu có.')
        return
    if args.command == 'rollback-ksk-billing':
        from app.ksk_billing_migration import migrate_billing
        try:
            with db(True) as c:
                migrate_billing(c, postgres=LAN, down=True)
        except ValueError as exc:
            parser.exit(1, f'{exc}\n')
        print('Đã quay lui migration 026.')
        return
    if args.command == 'rollback-ksk-k3a':
        from app.ksk_k3a_migration import migrate_k3a
        try:
            with db(True) as c:
                migrate_k3a(c, down=True)
        except ValueError as exc:
            parser.exit(1, f'{exc}\n')
        print('Đã quay lui migration 025.')
        return
    if args.command == 'rollback-ksk-mau03':
        from app.ksk_mau03_migration import migrate_mau03
        try:
            with db(True) as c:
                migrate_mau03(c, postgres=LAN, down=True)
        except ValueError as exc:
            parser.exit(1, f'{exc}\n')
        print('Đã quay lui migration 024.')
        return
    if args.command == 'rollback-ksk':
        from app.ksk_migration import migrate_ksk
        try:
            with db(True) as c:
                migrate_ksk(c, postgres=LAN, down=True)
        except ValueError as exc:
            parser.exit(1, f'{exc}\n')
        print('Đã quay lui migration 023.')
        return
    if not LAN:
        parser.error('This command requires CLINIC_MODE=lan')
    if args.command == 'migrate':
        migrate()
        print('Schema migration complete; no demo data created.')
        return
    if args.command == 'rollback-manual-prices':
        from app.manual_price_migration import migrate_manual_prices
        with db(True) as c:
            migrate_manual_prices(c, postgres=True, down=True)
        print('Đã quay lui migration giá nhập tay; dữ liệu cũ giữ nguyên.')
        return
    if args.command == 'rollback-s2a':
        from app.s2a_migration import migrate_s2a
        with db(True) as c:
            migrate_s2a(c, postgres=True, down=True)
        print('Đã quay lui S2a; dữ liệu trước nâng cấp giữ nguyên.')
        return
    if args.command == 'rollback-s2c':
        from app.s2c_migration import migrate_s2c
        with db(True) as c:
            migrate_s2c(c, postgres=True, down=True)
        print('Đã quay lui migration 017.')
        return
    if args.command == 'rollback-indexes':
        from app.index_migration import migrate_indexes
        with db(True) as c:
            migrate_indexes(c, postgres=True, down=True)
        print('Đã quay lui migration 022; dữ liệu giữ nguyên.')
        return
    if args.command == 'rollback-stock-request-keys':
        from app.stock_request_key_migration import migrate_stock_request_keys
        with db(True) as c:
            migrate_stock_request_keys(c, postgres=True, down=True)
        print('Đã quay lui migration 021; phiếu kho cũ giữ nguyên.')
        return
    if args.command == 'rollback-s2b':
        from app.s2b_migration import migrate_s2b
        with db(True) as c:
            migrate_s2b(c, postgres=True, down=True)
        print('Đã quay lui S2b; dữ liệu trước nâng cấp giữ nguyên.')
        return
    if args.password_env:
        password = os.environ.pop(args.password_env, '')
        if not password:
            parser.error('Password environment variable is empty')
    else:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            password = getpass.getpass('Mat khau rieng (>=12 ky tu): ')
            if password != getpass.getpass('Nhap lai: '):
                parser.error('Passwords do not match')
    data = AccountInput(username=args.username, full_name=args.name, password=password, roles=['admin'])
    with db(True) as c:
        uid = create_account(c, data, pw_hash)
        c.execute('INSERT INTO audit_log(user_id,event,object_type,object_id,created_at) VALUES(?,?,?,?,?)',
                  (uid,'operator_account_created','user',uid,datetime.now(timezone.utc).isoformat()))
    print('Created individual administrator account.')


if __name__ == '__main__':
    main()
