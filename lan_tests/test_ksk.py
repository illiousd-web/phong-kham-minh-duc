"""K1 trên PostgreSQL và trên Chromium qua HTTPS ở 390px."""
import base64
import hashlib
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit, urlunsplit

from cryptography import x509
from cryptography.hazmat.primitives import serialization
import psycopg
from playwright.sync_api import expect, sync_playwright
import pytest

from app import database
from app.ksk_import import MIME
from app.ksk_migration import TABLES, migrate_ksk
from tests.ksk_cases import check_ksk, id_of, ok, person, setup_group, staff_payload, workbook
from .browser_helpers import go, no_horizontal_scroll, settle
from .conftest import IDS, PASSWORDS, client_for, db
from .test_browser_https import ui6_page as ui6_page
from .test_s2b_migration import schema_snapshot
from .test_tls_chrome_compat import https_server as https_server
from .test_v050_migration import create_db, drop_db


@pytest.fixture(scope='module', autouse=True)
def isolated_ksk_database():
    # Keep the 300 visits and their corporate revenue out of other LAN suites.
    from app.accounts import AccountInput, create_account
    from app.auth import pw_hash

    name = 'ksk_suite_' + secrets.token_hex(5)
    url = create_db(name)
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(database, '_pool', None)
            patch.setattr(database, 'DATABASE_URL', url)
            patch.setenv('CLINIC_DATABASE_URL', url)
            database.migrate()
            with db(True) as c:
                c.execute("INSERT INTO prescription_settings(key,value) VALUES('require_primary_icd10','false') "
                          'ON CONFLICT(key) DO UPDATE SET value=excluded.value')
                for role in IDS:
                    uid = create_account(c, AccountInput(username='test_' + role, full_name='Nhân viên giả lập ' + role,
                        password=PASSWORDS[role], roles=['doctor' if role == 'doctor2' else role]), pw_hash)
                    assert uid == IDS[role]
            try:
                yield
            finally:
                if database._pool is not None:
                    database._pool.close()
    finally:
        drop_db(name)


@pytest.fixture
def operator(clients):
    payload = staff_payload()
    id_of(clients['admin'].post('/api/accounts', json=payload))
    with client_for() as web:
        ok(web.post('/api/login', json=payload))
        web.headers['X-CSRF-Token'] = web.cookies['__Host-clinic-csrf']
        yield web, payload


def test_ksk_postgres(clients, operator):
    check_ksk({**clients, 'ksk': operator[0]}, db, IDS['doctor'])


def test_ksk_migration_postgres(monkeypatch):
    from app import ksk_migration
    name = 'ksk_' + secrets.token_hex(5)
    url = create_db(name)
    try:
        monkeypatch.setattr(database, 'DATABASE_URL', url)
        with monkeypatch.context() as patch:
            patch.setattr(ksk_migration, 'migrate_ksk', lambda c, postgres: None)
            database.migrate()
        with psycopg.connect(url, row_factory=database.record_factory) as raw:
            c = database.PGConnection(raw)
            before = schema_snapshot(raw)
            assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 22
            migrate_ksk(c, postgres=True)
            migrate_ksk(c, postgres=True)
            assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 23
            migrate_ksk(c, postgres=True, down=True)
            migrate_ksk(c, postgres=True, down=True)
            assert schema_snapshot(raw) == before
            assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 22
            migrate_ksk(c, postgres=True)
            c.execute("INSERT INTO ksk_companies(name,tax_code,address,contact,phone) VALUES('Giả lập','0000000000','Mẫu','Mẫu','Mẫu')")
            with pytest.raises(ValueError, match='đã có dữ liệu'):
                migrate_ksk(c, postgres=True, down=True)
            assert all(c.execute('SELECT to_regclass(?)', (name,)).fetchone()[0] for name in TABLES)
            assert c.execute('SELECT COUNT(*) FROM ksk_companies').fetchone()[0] == 1
            assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 23
    finally:
        drop_db(name)


def test_ksk_browser_390px(https_server, clients, operator):
    web, account = operator
    fixture = setup_group(web, clients['manager'], IDS['doctor'])
    data = workbook([person(101), person(102, sex='Nữ')])
    origin, certdir = https_server
    cert = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    spki = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(hashlib.sha256(spki).digest()).decode()
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
                                    args=['--no-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors-spki-list=' + pin])
        expected = os.getenv('MINHDUC_EXPECT_CHROMIUM_MAJOR')
        if expected:
            assert browser.version.split('.')[0] == expected, browser.version
        page = browser.new_page(accept_downloads=True, viewport={'width': 390, 'height': 880})
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.on('dialog', lambda dialog: dialog.accept())
        page.goto(origin)
        page.locator('[name=username]').fill(account['username'])
        page.locator('[name=password]').fill(account['password'])
        page.locator('[data-form=login] button').click()
        page.locator('#navigation [data-page=ksk]').wait_for()
        settle(page)
        go(page, 'ksk')
        contract_id = fixture['contract'].rsplit('/', 1)[-1]
        page.locator(f'[data-ksk-action=contract][data-id="{contract_id}"]').click()
        expect(page.get_by_role('heading', name='Gói khám')).to_be_visible()
        page.locator(f'[data-ksk-action=group][data-id="{fixture["group_id"]}"]').click()
        expect(page.get_by_role('heading', name='Nhập danh sách Excel')).to_be_visible()
        with page.expect_download() as download:
            page.get_by_role('button', name='Tải tệp mẫu', exact=True).click()
        assert download.value.suggested_filename == 'DANH_SACH_KSK.xlsx'

        page.locator('[name=file]').set_input_files({'name': 'DANH_SACH_KSK.xlsx', 'mimeType': MIME, 'buffer': data})
        with page.expect_response(lambda r: r.url.endswith('/import/preview')) as preview:
            page.get_by_role('button', name='Xem trước', exact=True).click()
        assert preview.value.ok
        expect(page.locator('[data-ksk-preview]')).to_contain_text('2 THÊM · 0 TRÙNG · 0 LỖI')
        no_horizontal_scroll(page)
        assert page.locator('[data-ksk-preview] colgroup col').count() == 6
        assert page.locator('[data-ksk-preview] table').evaluate("(table) => getComputedStyle(table).tableLayout") == 'fixed'
        assert page.locator('[data-ksk-preview] th').first.evaluate("(cell) => getComputedStyle(cell).position") == 'sticky'
        sizes = page.locator('.ksk-screen button:visible, #navigation button:visible').evaluate_all(
            'nodes => nodes.map(node => [node.offsetWidth, node.offsetHeight])')
        assert sizes and all(width >= 88 and height >= 44 for width, height in sizes), sizes

        with page.expect_response(lambda r: r.url.endswith('/import/confirm')) as saved:
            page.get_by_role('button', name='Xác nhận nhập', exact=True).click()
        assert saved.value.ok
        expect(page.locator('[data-ksk-member]')).to_have_count(2)
        page.locator('[data-ksk-member]').first.check()
        with page.expect_response(lambda r: r.url.endswith('/admit')) as selected:
            page.get_by_role('button', name='Tiếp nhận đã chọn').click()
            page.locator('#ui6-dialog').get_by_role('button', name='Tiếp nhận', exact=True).click()
        assert selected.value.ok and selected.value.json()['admitted'] == 1
        expect(page.locator('.ksk-screen')).to_contain_text('1/2 người đã tiếp nhận')
        with page.expect_response(lambda r: r.url.endswith('/admit')) as whole_group:
            page.get_by_role('button', name='Tiếp nhận cả đoàn').click()
            page.locator('#ui6-dialog').get_by_role('button', name='Tiếp nhận', exact=True).click()
        assert whole_group.value.ok and whole_group.value.json()['admitted'] == 1
        expect(page.locator('.ksk-screen')).to_contain_text('2/2 người đã tiếp nhận')
        no_horizontal_scroll(page)
        evidence = Path('test_evidence/ksk')
        evidence.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=evidence / ('danh-sach-390-chromium-' + browser.version.split('.')[0] + '.png'), full_page=True)
        assert not errors, errors
        browser.close()


def test_ksk_pg_runtime_grants():
    from scripts.install_db import grant
    from psycopg import sql

    name = 'ksk_acl_' + secrets.token_hex(4)
    role = name + '_runtime'
    url = create_db(name)
    root = urlunsplit(urlsplit(url)._replace(path='/postgres'))
    try:
        with psycopg.connect(root) as connection:
            connection.execute(sql.SQL('CREATE ROLE {}').format(sql.Identifier(role)))
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(database, 'DATABASE_URL', url)
            database.migrate()
        grant(url, role, name)
        with psycopg.connect(url) as connection:
            perms = connection.execute(
                "SELECT has_table_privilege(%s,'ksk_admissions','INSERT'), has_table_privilege(%s,'ksk_admissions','UPDATE'), "
                "has_table_privilege(%s,'ksk_members','DELETE'), has_table_privilege(%s,'ksk_orders','DELETE')",
                (role, role, role, role)).fetchone()
            assert perms == (True, False, True, False)
            signatures = connection.execute(
                "SELECT has_table_privilege(%s,'ksk_m03_signatures','INSERT'), "
                "has_table_privilege(%s,'ksk_m03_signatures','UPDATE'), "
                "has_table_privilege(%s,'ksk_m03_signatures','DELETE')", (role, role, role)).fetchone()
            assert signatures == (True, False, False)
            for table in ('ksk_transfer_receipts', 'ksk_transfer_voids'):
                privileges = connection.execute(
                    "SELECT has_table_privilege(%s,%s,'SELECT'), has_table_privilege(%s,%s,'INSERT'), "
                    "has_table_privilege(%s,%s,'UPDATE'), has_table_privilege(%s,%s,'DELETE'), "
                    "has_table_privilege(%s,%s,'TRUNCATE')", (role, table) * 5).fetchone()
                assert privileges == (True, True, False, False, False)
            assert connection.execute("SELECT has_table_privilege(%s,'active_ksk_transfers','SELECT')",
                                      (role,)).fetchone()[0]
    finally:
        drop_db(name)
        with psycopg.connect(root) as connection:
            connection.execute(sql.SQL('DROP ROLE IF EXISTS {}').format(sql.Identifier(role)))


def test_ui6_ksk_import_network_message_and_manual_retry(ui6_page, clients, operator):
    fixture = setup_group(operator[0], clients['manager'], IDS['doctor'])
    group_id = fixture['group_id']
    page = ui6_page('manager')
    go(page, 'ksk')
    contract_id = fixture['contract'].rsplit('/', 1)[-1]
    page.locator(f'[data-ksk-action=contract][data-id="{contract_id}"]').click()
    page.locator(f'[data-ksk-action=group][data-id="{group_id}"]').click()
    page.locator('[name=file]').set_input_files({
        'name': 'DANH_SACH_KSK.xlsx', 'mimeType': MIME, 'buffer': workbook([person(151)]),
    })
    trigger = page.get_by_role('button', name='Xem trước', exact=True)
    error = page.locator('.ksk-screen .ui6-error')
    preview = f'/api/ksk/groups/{group_id}/import/preview'
    requests = []

    def track_preview(route):
        requests.append(route.request)
        route.continue_()

    page.route('**' + preview, track_preview)
    page.context.set_offline(True)
    trigger.click()
    expect(error).to_contain_text('Chưa gửi được vì mất kết nối máy chủ')
    retry = error.get_by_role('button', name='Thử lại', exact=True)
    expect(retry).to_be_visible()
    assert not requests

    page.context.set_offline(False)
    with page.expect_response(lambda response: response.url.endswith(preview)) as retried:
        retry.click()
    assert retried.value.ok
    expect(page.locator('[data-ksk-preview]')).to_contain_text('1 THÊM · 0 TRÙNG · 0 LỖI')
    assert len(requests) == 1

    confirm_url = fixture['group'] + '/import/confirm'
    lost = []

    def lose_response(route):
        lost.append(route.request)
        route.abort('failed')

    page.route('**' + confirm_url, lose_response)
    page.get_by_role('button', name='Xác nhận nhập', exact=True).click()
    expect(error).to_contain_text('Chưa rõ đã lưu — kiểm tra lại')
    expect(error).not_to_contain_text('Failed to fetch')
    expect(error.get_by_role('button', name='Thử lại', exact=True)).to_have_count(0)
    page.locator('#ui6-connection button').click()
    expect(page.locator('#ui6-connection')).to_contain_text('Đã kết nối lại')
    assert len(lost) == 1
