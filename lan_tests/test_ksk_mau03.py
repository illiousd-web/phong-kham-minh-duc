"""PostgreSQL and real HTTPS evidence for Mẫu 03 using synthetic records."""
import base64
import hashlib
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import expect, sync_playwright
import pymupdf
import pytest

from app import database

from tests.ksk_mau03_cases import (CLINICAL_VALUES, CONCLUSION, HISTORY, PHYSICAL, RESULT, check_legacy_documents,
                                  check_mau03, check_rollback, setup_mau03)
from .browser_helpers import no_horizontal_scroll
from .conftest import IDS, PASSWORDS, db
from .test_ksk import isolated_ksk_database as isolated_ksk_database, operator as operator
from .test_tls_chrome_compat import https_server as https_server
from .test_v050_migration import create_db, drop_db


def test_ksk_mau03_postgres(clients, operator):
    check_mau03({**clients, 'ksk': operator[0]}, db, IDS['doctor'], IDS['doctor2'], PASSWORDS, postgres=True)


def test_ksk_mau03_migration_postgres(monkeypatch):
    import psycopg
    from secrets import token_hex

    name = 'mau03_' + token_hex(5)
    url = create_db(name)
    try:
        monkeypatch.setattr(database, 'DATABASE_URL', url)
        database.migrate()
        with psycopg.connect(url, row_factory=database.record_factory) as raw:
            def names():
                return {row[0] for row in raw.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
            check_rollback(database.PGConnection(raw), names, postgres=True)
    finally:
        drop_db(name)


def test_ksk_mau03_k1_documents_postgres(clients, operator):
    check_legacy_documents({**clients, 'ksk': operator[0]}, db, IDS['doctor'])


@pytest.mark.parametrize('width', [1366, 390])
def test_ksk_mau03_chromium(https_server, clients, operator, width):
    fixture, _, codes = setup_mau03({**clients, 'ksk': operator[0]}, db, IDS['doctor2'], IDS['doctor2'], number=1)
    evidence = Path('test_evidence/ksk-mau-03')
    evidence.mkdir(parents=True, exist_ok=True)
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
        page = browser.new_page(accept_downloads=True, viewport={'width': width, 'height': 880})
        page.on('pageerror', lambda exc: errors.append(str(exc)))

        def capture(name, target=page):
            no_horizontal_scroll(target)
            target.screenshot(path=evidence / f'm03-{width}-{name}.png')

        def section(key):
            return page.locator(f'[data-mau03-form="section"][data-key="{key}"]')

        def jump(key):
            page.locator(f'[data-mau03="jump"][data-key="{key}"]').click()

        def fill(key, values):
            form = section(key)
            for field, value in values.items():
                control = form.locator(f'[name="{field}"]')
                tag = control.evaluate('(node) => node.tagName')
                if tag == 'SELECT':
                    control.select_option(value)
                elif control.get_attribute('type') == 'checkbox':
                    control.check()
                else:
                    control.fill(value)

        def save(key):
            with page.expect_response(lambda r: r.request.method == 'PUT' and r.url.endswith('/sections/' + key)) as pending:
                section(key).locator('button[type=submit]').click()
            data = ok_browser(pending.value)
            expect(section(key).locator('[data-mau03-state]')).to_contain_text('Đã lưu')
            return data

        def sign(key):
            section(key).locator('[data-mau03="sign-open"]').click()
            page.get_by_label('Mật khẩu xác nhận').fill(PASSWORDS['doctor2'])
            with page.expect_response(lambda r: r.url.endswith('/sections/' + key + '/sign')) as pending:
                page.get_by_role('button', name='Xác nhận ký', exact=True).click()
            data = ok_browser(pending.value)
            expect(section(key).locator('[data-mau03-state]')).to_contain_text('Đã ký')
            return data

        page.goto(origin)
        page.locator('[name=username]').fill('test_doctor2')
        page.locator('[name=password]').fill(PASSWORDS['doctor2'])
        page.locator('[data-form=login] button').click()
        page.get_by_role('button', name='Hồ sơ Mẫu 03', exact=True).click()
        page.locator('#mau03-group').select_option(str(fixture['group_id']))
        scan = page.get_by_label('Mã người khám', exact=True)
        expect(scan).to_be_focused()
        capture('01-mo-doan')
        # A keyboard wedge sends characters followed by Enter. No camera is needed.
        scan.type(codes[0])
        with page.expect_response(lambda r: r.url.endswith('/open')) as scanned:
            scan.press('Enter')
        record = ok_browser(scanned.value)
        if width <= 480:
            expect(page.get_by_label('1. Họ và tên (viết chữ in hoa)')).not_to_be_editable()
            expect(section('physical').locator('button[type=submit]')).to_be_hidden()
            no_horizontal_scroll(page)
            page.set_viewport_size({'width': 900, 'height': 880})
            page.get_by_label('1. Họ và tên (viết chữ in hoa)').focus()
        expect(page.get_by_label('1. Họ và tên (viết chữ in hoa)')).to_be_focused()
        expect(section('obstetrics')).to_be_visible()
        expect(page.get_by_label('b) Tiền sử thai sản (đối với phụ nữ)')).to_be_visible()
        expect(page.locator('[data-mau03-form=section][data-key=history] select[name^=disease_]')).to_have_count(22)
        capture('02-quet-ma')
        jump('admin')
        fill('admin', {'issue_date': '01/02/2021', 'issue_place': 'Cơ quan cấp giả lập', 'ethnicity': 'Kinh',
                       'subject': 'Người lao động', 'blood_group': 'O', 'province': 'Ninh Bình', 'commune': 'Xã giả lập',
                       'address': 'Thôn giả lập', 'occupation': 'Nhân viên kỹ thuật'})
        save('admin')
        fill('history', {**HISTORY, 'family': 'Có', 'family_detail': 'Tăng huyết áp', 'disease_22': 'Có',
                         'other_disease': 'Viêm mũi dị ứng', 'treatment': 'Có', 'treatment_detail': 'Đã ghi theo giấy',
                         'pregnancy': 'Có', 'pregnancy_detail': 'Đã ghi theo giấy'})
        save('history')
        jump('physical')
        field = section('physical').get_by_label('Chiều cao (cm)')
        expect(field).to_be_focused()
        field.fill(PHYSICAL['height'])
        field.press('Tab')
        expect(section('physical').get_by_label('Cân nặng (kg)')).to_be_focused()
        fill('physical', PHYSICAL)
        assert save('physical')['fields']['physical']['bmi'] == '21.9'
        jump('physical')
        capture('03-nhap-i')
        jump('clinical')
        for key, values in CLINICAL_VALUES.items():
            fill(key, values)
            save(key)
            sign(key)
        jump('clinical')
        capture('04-nhap-ii')
        jump('ancillary')
        expect(section('periodic')).to_contain_text(RESULT)
        expect(section('periodic')).not_to_contain_text('Kết quả nháp')
        save('periodic')
        sign('periodic')
        jump('ancillary')
        capture('05-nhap-iii')
        jump('conclusion')
        fill('conclusion', CONCLUSION)
        save('conclusion')
        capture('06-nhap-iv')
        locked = sign('conclusion')
        assert locked['locked_at'] and locked['member_id'] == record['member_id']
        expect(page.locator('.mau03-identity').get_by_text('Đã ký kết luận và khóa hồ sơ', exact=True)).to_be_visible()
        expect(page.locator('[data-mau03-progress=signed]')).to_have_text('1')
        capture('07-da-ky')
        with page.expect_download() as download:
            page.get_by_role('button', name='In PDF Mẫu 03', exact=True).click()
        expect(page.get_by_text('Đã tải PDF Mẫu 03.', exact=True)).to_be_visible()
        assert download.value.suggested_filename.endswith('.pdf')
        raw = Path(download.value.path()).read_bytes()
        with pymupdf.open(stream=raw, filetype='pdf') as document:
            assert len(document) == 2
            assert 'NGƯỜI KẾT LUẬN' in document[1].get_text()
            for pdf_page in document:
                pixmap = pdf_page.get_pixmap(dpi=150)
                assert len(pixmap.tobytes('png')) > 10_000
            preview = base64.b64encode(document[1].get_pixmap(dpi=124).tobytes('png')).decode()
        # Use a new page so the local PDF preview has no clinic-origin CSS policy.
        preview_page = browser.new_page(viewport={'width': width, 'height': 880})
        preview_page.set_content('<!doctype html><body style="margin:0;background:#e3e9e5">'
                                 '<img alt="Bản in Mẫu 03, trang 2" style="display:block;margin:auto;max-width:100%;max-height:100vh" '
                                 f'src="data:image/png;base64,{preview}">')
        expect(preview_page.get_by_alt_text('Bản in Mẫu 03, trang 2')).to_be_visible()
        capture('08-ban-in', preview_page)
        assert not errors, errors
        browser.close()


def ok_browser(response):
    assert response.ok, response.text()
    return response.json()


def test_ui3_mau03_scan_guard_after_open(https_server, clients, operator):
    from .browser_helpers import pick, settle

    fixture, _, codes = setup_mau03({**clients, 'ksk': operator[0]}, db, IDS['doctor2'], IDS['doctor2'])
    with db() as connection:
        visit_id = connection.execute(
            '''SELECT a.visit_id FROM ksk_admissions a JOIN ksk_members m ON m.id=a.member_id
               WHERE m.group_id=? AND m.employee_code=?''', (fixture['group_id'], codes[0]),
        ).fetchone()['visit_id']
    origin, certdir = https_server
    cert = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    key = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(hashlib.sha256(key).digest()).decode()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
            args=['--no-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors-spki-list=' + pin])
        page = browser.new_page(viewport={'width': 1366, 'height': 768})
        page.goto(origin)
        page.locator('[name=username]').fill('test_doctor2')
        page.locator('[name=password]').fill(PASSWORDS['doctor2'])
        page.locator('[data-form=login] button').click()
        page.locator('.account-trigger').wait_for()
        settle(page)
        pick(page, 'visit', visit_id)
        expect(page.locator('.r3-progress')).to_contain_text('Khám sức khỏe đoàn')
        expect(page.locator('[data-target=rx], [data-form=order]')).to_have_count(0)
        expect(page.locator('.r3-progress')).not_to_contain_text('Thu tiền')
        page.get_by_role('button', name='Mở hồ sơ Mẫu 03').click()
        page.locator('#mau03-group').select_option(str(fixture['group_id']))
        scan = page.get_by_label('Mã người khám', exact=True)

        def open_record(code):
            scan.fill(code)
            with page.expect_response(lambda response: response.url.endswith('/open')) as pending:
                scan.press('Enter')
            return ok_browser(pending.value)

        first = open_record(codes[0])
        expect(page.locator('.mau03-identity .r3-progress')).to_contain_text('IV. Kết luận')
        section = page.locator('[data-mau03-form=section][data-key=physical]')
        height = section.locator('[name=height]')
        height.fill(PHYSICAL['height'])
        section.locator('[name=weight]').fill(PHYSICAL['weight'])
        expect(section.locator('.ui6-draft')).to_have_text('Chưa lưu')
        scan.fill(codes[1])
        scan.press('Enter')
        guard = page.locator('#ui6-dialog')
        expect(guard.locator('button')).to_have_text(['Ở lại', 'Bỏ thay đổi', 'Lưu'])
        guard.get_by_role('button', name='Ở lại').click()
        expect(height).to_have_value(PHYSICAL['height'])
        scan.press('Enter')
        with page.expect_response(lambda response: response.url.endswith('/open')) as pending:
            guard.get_by_role('button', name='Lưu', exact=True).click()
        assert ok_browser(pending.value)['member_id'] != first['member_id']
        reopened = open_record(codes[0])
        assert reopened['fields']['physical']['height'] == PHYSICAL['height']
        expect(section.locator('.ui6-draft')).to_have_count(0)
        browser.close()
