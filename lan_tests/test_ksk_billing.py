"""K3b on PostgreSQL and in real HTTPS Chromium."""
import base64
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
from secrets import token_hex
from threading import Barrier, Lock

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from openpyxl import load_workbook
from playwright.sync_api import expect, sync_playwright
import psycopg
import pytest

from app import database, main
from tests.ksk_billing_cases import check_empty_migration, check_settlement_and_payments, hand_over, prepare_bill, transfer
from tests.ksk_cases import ok
from .pr_ui_evidence import capture_pr_ui
from .browser_helpers import go, no_horizontal_scroll, send, settle
from .conftest import IDS, PASSWORDS, client_for, db
from .test_ksk import isolated_ksk_database as isolated_ksk_database, operator as operator
from .test_browser_https import ui6_page as ui6_page
from .test_s2b_migration import schema_snapshot
from .test_tls_chrome_compat import https_server as https_server
from .test_v050_migration import create_db, drop_db


def test_ksk_billing_postgres(clients, operator):
    ident = check_settlement_and_payments({**clients, 'ksk': operator[0]}, db, IDS, PASSWORDS['doctor2'], postgres=True)
    with psycopg.connect(database.DATABASE_URL) as raw:
        for query, args in (
            ('UPDATE ksk_transfer_receipts SET amount=1 WHERE id=%s', (ident,)),
            ('DELETE FROM ksk_transfer_receipts WHERE id=%s', (ident,)),
            ('TRUNCATE ksk_transfer_receipts CASCADE', ()),
            ("UPDATE ksk_transfer_voids SET reason='Khác' WHERE receipt_id=%s", (ident,)),
            ('DELETE FROM ksk_transfer_voids WHERE receipt_id=%s', (ident,)),
        ):
            with pytest.raises(psycopg.errors.RaiseException, match='giữ nguyên'), raw.transaction():
                raw.execute(query, args)


def test_ksk_billing_migration_postgres(monkeypatch):
    name = 'ksk_billing_migration_' + token_hex(5)
    url = create_db(name)
    try:
        monkeypatch.setattr(database, 'DATABASE_URL', url)
        database.migrate()
        with psycopg.connect(url, row_factory=database.record_factory) as raw:
            check_empty_migration(database.PGConnection(raw), lambda: schema_snapshot(raw), postgres=True)
    finally:
        drop_db(name)


def test_ksk_billing_competing_payments_use_two_postgres_connections(clients, operator, monkeypatch):
    fixture, k3a, _, path = prepare_bill({**clients, 'ksk': operator[0]}, db, IDS, PASSWORDS['doctor2'])
    hand_over(operator[0], k3a, fixture['today'])
    assert ok(clients['manager'].post(path + '/close'))['closed']
    original = psycopg.Connection.execute
    start = Barrier(2, timeout=5)
    mutex = Lock()
    participants = set()

    def concurrent_execute(conn, query, params=None, **options):
        if query == 'SELECT pg_try_advisory_xact_lock(%s)' and params == (database.LOCK_ID,):
            pid = conn.info.backend_pid
            with mutex:
                first_attempt = pid not in participants
                participants.add(pid)
            if first_attempt:
                start.wait()
        return original(conn, query, params, **options)

    with client_for('manager') as one, client_for('manager') as two:
        with monkeypatch.context() as patch:
            patch.setattr(psycopg.Connection, 'execute', concurrent_execute)
            with ThreadPoolExecutor(max_workers=2) as threads:
                requests = [threads.submit(client.post, path + '/receipts', json=transfer(600_000)) for client in (one, two)]
                results = [request.result() for request in requests]
    assert len(participants) == 2
    assert sorted(response.status_code for response in results) == [201, 409]
    failed = next(response for response in results if response.status_code == 409)
    assert failed.json()['detail'] == 'Số tiền vượt khoản còn phải thu'
    sheet = ok(clients['manager'].get(path))
    assert (sheet['amount'], sheet['paid'], sheet['due'], len(sheet['receipts'])) == (850_000, 600_000, 250_000, 1)


def test_ksk_billing_requires_current_manager_role(clients, operator, monkeypatch):
    fixture, k3a, _, path = prepare_bill({**clients, 'ksk': operator[0]}, db, IDS, PASSWORDS['doctor2'])
    hand_over(operator[0], k3a, fixture['today'])
    token = clients['doctor'].cookies['__Host-clinic']
    fake = {'id': IDS['doctor'], 'roles': ['manager'], 'token_hash': sha256(token.encode()).hexdigest()}
    monkeypatch.setitem(main.app.dependency_overrides, main.principal, lambda: fake)
    assert clients['manager'].get(path).status_code == 403
    assert clients['manager'].post(path + '/close').status_code == 403
    fake['id'] = IDS['manager']  # Quyền đúng nhưng mã phiên không thuộc người giữ vai.
    assert clients['manager'].post(path + '/close').status_code == 401
    with db() as c:
        contract_id = int(path.rsplit('/', 1)[1])
        assert not c.execute('SELECT 1 FROM ksk_settlements WHERE contract_id=?', (contract_id,)).fetchone()


@pytest.mark.parametrize('width', [1366, 390])
def test_ksk_billing_chromium(clients, operator, https_server, width):
    fixture, k3a, _, path = prepare_bill({**clients, 'ksk': operator[0]}, db, IDS, PASSWORDS['doctor2'],
                                         location='Tại doanh nghiệp giả lập')
    hand_over(operator[0], k3a, fixture['today'])
    contract_id = path.rsplit('/', 1)[1]
    origin, certdir = https_server
    cert = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    key = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(sha256(key).digest()).decode()
    evidence = Path('test_evidence/k3b')
    evidence.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
                                    args=['--no-sandbox', '--disable-dev-shm-usage',
                                          '--ignore-certificate-errors-spki-list=' + pin])
        expected = os.getenv('MINHDUC_EXPECT_CHROMIUM_MAJOR')
        if expected:
            assert browser.version.split('.')[0] == expected, browser.version
        page = browser.new_page(viewport={'width': width, 'height': {1366: 768, 390: 844}[width]}, accept_downloads=True)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('dialog', lambda dialog: dialog.accept())
        page.goto(origin)
        page.locator('[name=username]').fill('test_manager')
        page.locator('[name=password]').fill(PASSWORDS['manager'])
        page.locator('[data-form=login] button').click()
        go(page, 'ksk')
        page.locator(f'[data-ksk-action=contract][data-id="{contract_id}"]').click()
        page.get_by_role('button', name='Quyết toán', exact=True).click()
        expect(page.get_by_role('heading', name='Quyết toán hợp đồng', exact=False)).to_be_visible()
        settle(page)
        send(page, page.get_by_role('button', name='Chốt quyết toán'))
        expect(page.get_by_role('button', name='Tải bảng kê Excel')).to_be_visible()
        summary = page.locator('.ksk-screen .stat')
        expect(summary.filter(has=page.get_by_text('Phải thu', exact=True))).to_contain_text('850.000 đ')
        records = page.locator('[data-ksk-billing-form=record]')
        records.get_by_label('Số tiền về (đồng)').fill('275000')
        records.get_by_label('Mã giao dịch').fill('CK-GIA-LAP-' + contract_id)
        recorded = send(page, records.get_by_role('button', name='Ghi nhận tiền về'))
        expect(summary.filter(has_text='Còn phải thu')).to_contain_text('575.000 đ')
        expect(summary.filter(has_text='Đã thu')).to_contain_text('275.000 đ')
        expect(page.locator('[data-stock-table=ksk-billing-receipts]')).to_contain_text('275.000 đ')
        no_horizontal_scroll(page)
        # Wait for the success notice's six-second lifetime before the existing evidence check.
        page.locator('#toast').wait_for(state='hidden')
        expect(page.locator('#toast')).to_be_hidden()
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=evidence / f'k3b-bang-ke-{width}.png', full_page=True)
        with page.expect_download() as pending:
            page.get_by_role('button', name='Tải bảng kê Excel').click()
        download = pending.value
        assert download.suggested_filename == f'Bang-ke-quyet-toan-KSK-{contract_id}.xlsx'
        with Path(download.path()).open('rb') as source:
            book = load_workbook(source, read_only=True)
            assert dict(list(book['Tổng tiền'].values)[5:]) == {'Phải thu': 850_000, 'Đã thu': 275_000, 'Còn phải thu': 575_000}
            book.close()
        page.get_by_text('Hủy phiếu nhập sai', exact=True).click()
        void = page.locator('[data-ksk-billing-form=void]')
        void.get_by_label('Phiếu cần hủy').select_option(index=1)
        send(page, void.get_by_role('button', name='Xác nhận hủy phiếu'),
             dialog_text='Đối chiếu lại giao dịch ngân hàng')
        expect(summary.filter(has_text='Còn phải thu')).to_contain_text('850.000 đ')
        expect(page.locator('[data-stock-table=ksk-billing-receipts]')).to_contain_text('Đã hủy')
        expect(page.locator('[data-stock-table=ksk-billing-receipts]')).to_contain_text('275.000 đ')
        no_horizontal_scroll(page)
        # Wait for the success notice's six-second lifetime before the existing evidence check.
        page.locator('#toast').wait_for(state='hidden')
        expect(page.locator('#toast')).to_be_hidden()
        if width == 390:
            page.locator('[data-stock-table=ksk-billing-receipts]').locator('..').evaluate('(node) => node.scrollLeft = 450')
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=evidence / f'k3b-phieu-huy-{width}.png', full_page=True)
        # Simulate a client retry carrying its original key after a second
        # operator voided the receipt.
        retry = recorded.request.post_data_json
        payload = {'amount': retry['amount'], 'transaction_code': retry['transaction_code']}
        key = retry['request_key']
        page.evaluate("({path, body, key}) => actionKeys.set('ksk-transfer:'+path+JSON.stringify(body), key)",
                      {'path': path.removeprefix('/api'), 'body': payload, 'key': key})
        records.get_by_label('Số tiền về (đồng)').fill(str(retry['amount']))
        records.get_by_label('Mã giao dịch').fill(retry['transaction_code'])
        with page.expect_response(lambda res: res.url.endswith('/receipts') and res.request.method == 'POST') as replay:
            records.get_by_role('button', name='Ghi nhận tiền về').click()
        assert replay.value.status == 409
        expect(page.locator('#toast')).to_have_text('Phiếu chuyển khoản đã hủy')
        expect(summary.filter(has_text='Còn phải thu')).to_contain_text('850.000 đ')
        page.evaluate('window.scrollTo(0,0)')
        capture_pr_ui(page, 'phieu-da-huy', browser_version=browser.version)
        browser.close()
    assert not errors, errors


def test_ui6_ksk_void_requires_reason_in_dialog(ui6_page, clients, operator):
    fixture, k3a, _, path = prepare_bill({**clients, 'ksk': operator[0]}, db, IDS, PASSWORDS['doctor2'])
    hand_over(operator[0], k3a, fixture['today'])
    manager = clients['manager']
    ok(manager.post(path + '/close'))
    receipt = ok(manager.post(path + '/receipts', json=transfer(275_000)), 201)['id']
    endpoint = f'{path}/receipts/{receipt}/void'
    contract_id = path.rsplit('/', 1)[-1]

    page = ui6_page('manager')
    go(page, 'ksk')
    page.locator(f'[data-ksk-action=contract][data-id="{contract_id}"]').click()
    page.get_by_role('button', name='Quyết toán', exact=True).click()
    page.get_by_text('Hủy phiếu nhập sai', exact=True).click()
    form = page.locator('[data-ksk-billing-form=void]')
    form.get_by_label('Phiếu cần hủy').select_option(str(receipt))
    trigger = form.get_by_role('button', name='Xác nhận hủy phiếu', exact=True)
    requests = []

    def track_void(route):
        requests.append(route.request)
        route.continue_()

    page.route('**' + endpoint, track_void)
    trigger.click()
    dialog = page.locator('#ui6-dialog')
    expect(dialog).to_contain_text('275.000 đ')
    reason = dialog.get_by_label('Lý do hủy')
    expect(reason).to_be_focused()
    assert reason.get_attribute('required') is not None
    accept = dialog.get_by_role('button', name='Hủy phiếu', exact=True)
    accept.click()
    expect(dialog.get_by_role('alert')).to_contain_text('Cần nhập lý do hủy')
    expect(reason).to_be_focused()
    reason.fill('   ')
    accept.click()
    expect(reason).to_be_focused()
    assert not requests

    dialog.get_by_role('button', name='Hủy', exact=True).click()
    expect(dialog).to_have_count(0)
    expect(trigger).to_be_focused()
    assert not requests

    trigger.click()
    reason.fill('Đối chiếu lại giao dịch ngân hàng')
    with page.expect_response(lambda response: response.url.endswith(endpoint)) as cancelled:
        accept.click()
    assert cancelled.value.ok
    assert len(requests) == 1
    assert requests[0].post_data_json == {'reason': 'Đối chiếu lại giao dịch ngân hàng'}
    expect(dialog).to_have_count(0)
    with db() as connection:
        assert connection.execute('SELECT reason FROM ksk_transfer_voids WHERE receipt_id=?',
                                  (receipt,)).fetchone()[0] == 'Đối chiếu lại giao dịch ngân hàng'
