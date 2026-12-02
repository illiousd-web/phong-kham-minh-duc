"""K3a on PostgreSQL, with real HTTPS Chromium screenshots."""
import base64
from hashlib import sha256
import os
from secrets import token_hex

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import expect, sync_playwright
import psycopg
import pymupdf
import pytest

from app import database
from tests.ksk_k3a_cases import EVIDENCE, check_k3a_migration, check_operations, decode_qr, prepare
from .browser_helpers import go, no_horizontal_scroll
from .pr_ui_evidence import capture_pr_ui
from .conftest import IDS, PASSWORDS, db
from .test_ksk import isolated_ksk_database as isolated_ksk_database, operator as operator
from .test_tls_chrome_compat import https_server as https_server
from .test_v050_migration import create_db, drop_db


def test_ksk_k3a_postgres(clients, operator, tmp_path):
    check_operations({**clients, 'ksk': operator[0]}, db, IDS['doctor'], IDS['doctor2'], PASSWORDS['doctor2'], tmp_path)


def test_ksk_k3a_migration_postgres(monkeypatch):
    name = 'k3a_migration_' + token_hex(5)
    url = create_db(name)
    try:
        monkeypatch.setattr(database, 'DATABASE_URL', url)
        database.migrate()
        with psycopg.connect(url, row_factory=database.record_factory) as raw:
            def names():
                return {row[0] for row in raw.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
            check_k3a_migration(database.PGConnection(raw), names)
    finally:
        drop_db(name)


@pytest.mark.parametrize('width', [1366, 390])
def test_ksk_k3a_chromium(https_server, clients, operator, width, tmp_path):
    web, account = operator
    fixture, _, _, members = prepare({**clients, 'ksk': web}, db, IDS['doctor'], IDS['doctor2'], PASSWORDS['doctor2'],
                                     number=3, signed=2)
    origin, certdir = https_server
    cert = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    spki = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(sha256(spki).digest()).decode()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
                                    args=['--no-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors-spki-list=' + pin])
        expected = os.getenv('MINHDUC_EXPECT_CHROMIUM_MAJOR')
        if expected:
            assert browser.version.split('.')[0] == expected, browser.version
        page = browser.new_page(accept_downloads=True, viewport={'width': width, 'height': {1366: 768, 390: 844}[width]})
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.goto(origin)
        page.locator('[name=username]').fill(account['username'])
        page.locator('[name=password]').fill(account['password'])
        page.locator('[data-form=login] button').click()
        contract_id = fixture['contract'].split('/')[-1]
        page.locator(f'[data-ksk-action=contract][data-id="{contract_id}"]').click()
        page.locator(f'[data-ksk-action=group][data-id="{fixture["group_id"]}"]').click()
        page.locator('[data-k3a-group]').click()

        def capture(name):
            no_horizontal_scroll(page)
            expect(page.locator('#toast')).to_be_hidden()
            page.screenshot(path=EVIDENCE / f'k3a-{name}-{width}.png', full_page=True)

        expect(page.get_by_role('heading', name='Tiến độ đoàn')).to_be_visible()
        page.locator('[data-stage=absent]').click()
        expect(page.get_by_role('heading', name='Vắng · 1')).to_be_visible()
        expect(page.get_by_text(members[-1]['full_name'], exact=True)).to_be_visible()
        capture('tien-do')

        page.get_by_role('button', name='In hàng loạt', exact=True).click()
        form = page.locator('[data-k3a-form=print]')
        expect(form.locator('[name=kind]')).to_be_visible()
        form.get_by_label('Người đã đánh dấu').check()
        marked = form.get_by_role('checkbox', name='Chọn ' + members[0]['full_name'], exact=True)
        expect(marked).to_be_visible()
        marked.check()
        expect(marked).to_be_checked()
        capture('in-hang-loat')
        for kind, filename in [('guide', 'phieu-chi-dan'), ('paper','mau-03-ghi-tay'), ('results','ket-qua-mau-03')]:
            form.locator('[name=kind]').select_option(kind)
            button = form.get_by_role('button', name='Tải PDF')
            if kind == 'guide':
                print_requests = []
                page.route('**/print', lambda route: print_requests.append(route))
                with page.expect_request(lambda request: request.url.endswith('/print')):
                    button.click()
                expect(button).to_be_disabled()
                box = button.bounding_box()
                page.mouse.click(box['x'] + box['width']/2, box['y'] + box['height']/2)
                expect(button).to_be_disabled()
                assert len(print_requests) == 1
                capture_pr_ui(page, 'in-hang-loat', browser_version=browser.version)
                with page.expect_download() as pending:
                    print_requests[0].continue_()
                expect(button).to_be_enabled()
                assert len(print_requests) == 1
                page.unroute('**/print')
            else:
                with page.expect_download() as pending:
                    button.click()
            assert pending.value.suggested_filename == f"KSK-doan-{fixture['group_id']}-{filename}.pdf"
            with pymupdf.open(pending.value.path(), filetype='pdf') as pdf:
                assert members[0]['full_name'].casefold() in pdf[0].get_text().casefold()
                if width == 1366:
                    pdf[0].get_pixmap(dpi=144).save(EVIDENCE / f'k3a-{filename}-trang-1.png')
                if kind in ('guide','paper'):
                    code = decode_qr(pdf[0], tmp_path / f'{kind}.png')
                    assert code.startswith('KSK-')
            expect(form.locator('[data-k3a-download-status]')).to_contain_text('Đã tải PDF')

        page.get_by_role('button', name='Báo cáo doanh nghiệp', exact=True).click()
        expect(page.get_by_label('Kèm danh sách từng người (theo thỏa thuận hợp đồng)')).not_to_be_checked()
        capture_pr_ui(page, 'bao-cao-doanh-nghiep', browser_version=browser.version)
        with page.expect_download() as pending:
            page.get_by_role('button', name='Tải PDF', exact=True).click()
        assert pending.value.suggested_filename == f"Bao-cao-KSK-doan-{fixture['group_id']}.pdf"
        with pymupdf.open(pending.value.path(), filetype='pdf') as report:
            assert 'BÁO CÁO KHÁM SỨC KHỎE DOANH NGHIỆP' in report[0].get_text()
            assert members[0]['full_name'] not in ''.join(p.get_text() for p in report)
            if width == 1366:
                report[0].get_pixmap(dpi=144).save(EVIDENCE / 'k3a-bao-cao-doanh-nghiep-trang-1.png')

        page.get_by_role('button', name='Trả kết quả', exact=True).click()
        form = page.locator('[data-k3a-form=delivery]')
        form.get_by_label('Ngày trả').fill('/'.join(reversed(fixture['today'].split('-'))))
        form.get_by_label('Hình thức').select_option('company')
        form.get_by_label('Người nhận').fill('Đầu mối công ty giả lập')
        form.get_by_label('Ghi chú').fill('Đã đối chiếu hồ sơ giấy')
        form.get_by_label('Người đã đánh dấu').check()
        form.get_by_role('checkbox', name='Chọn ' + members[0]['full_name'], exact=True).check()
        capture('tra-ket-qua')
        form.get_by_role('button', name='Ghi nhận đã trả').click()
        message = page.locator('.k3a-message')
        expect(message).to_contain_text('Đã ghi nhận 1 người')
        expect(message).to_contain_text('Còn 1 hồ sơ chưa trả.')
        expect(page.get_by_text('1 hồ sơ đã ký đang chờ trả.', exact=True)).to_be_visible()
        page.evaluate('window.scrollTo(0,0)')
        capture_pr_ui(page, 'tra-ket-qua', browser_version=browser.version)

        page.locator('[data-k3a=back]').click()
        page.locator('[data-mau03-group]').click()
        scan = page.get_by_label('Mã người khám', exact=True)
        scan.fill(code)
        with page.expect_response(lambda r: r.url.endswith('/open')) as scanned:
            scan.press('Enter')
        assert scanned.value.status == 200, scanned.value.text()
        assert scanned.value.json()['member_id'] == members[0]['id']
        audit = browser.new_page(viewport=page.viewport_size)
        audit.on('pageerror', lambda exc: errors.append(str(exc)))
        audit.goto(origin)
        audit.locator('[name=username]').fill('test_admin')
        audit.locator('[name=password]').fill(PASSWORDS['admin'])
        audit.locator('[data-form=login] button').click()
        go(audit, 'admin')
        audit.get_by_role('tab', name='Nhật ký').click()
        entry = audit.get_by_role('row').filter(has_text='Ghi nhận trả kết quả khám đoàn')
        expect(entry).to_contain_text('Người nhận: Đầu mối công ty giả lập')
        expect(entry).to_contain_text('Ghi chú: Đã đối chiếu hồ sơ giấy')
        entry.get_by_text('Ghi chú: Đã đối chiếu hồ sơ giấy', exact=False).evaluate(
            "node => node.scrollIntoView({block: 'center', inline: 'nearest'})")
        expect(audit.locator('#toast')).to_be_hidden()
        capture_pr_ui(audit, 'nhat-ky', browser_version=browser.version)
        browser.close()
    assert not errors, errors


@pytest.mark.skipif(os.getenv('MINHDUC_K3A_BENCHMARK') != '1', reason='Đo riêng trên bộ 300 người giả lập')
def test_ksk_k3a_batch_300(clients, operator):
    from tests.ksk_k3a_benchmark import benchmark_batch

    benchmark_batch({**clients, 'ksk': operator[0]}, db, IDS['doctor2'])
