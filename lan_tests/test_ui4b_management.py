"""Kiểm tra UI quản lý bằng Chromium 109 trên máy chủ HTTPS có CSP."""
import base64
from contextlib import closing
from datetime import date, timedelta
import hashlib
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import expect, sync_playwright

from app.database import db

from .browser_helpers import go, settle
from .conftest import PASSWORDS
from .test_price_import import excel
from .test_tls_chrome_compat import https_server as https_server


def seed(connection, usernames, *, start=date(2041, 6, 1), days=16):
    def insert(sql, *values):
        connection.execute(sql, values)
        return connection.execute('SELECT last_insert_rowid()').fetchone()[0]

    user_ids = {role: connection.execute('SELECT id FROM users WHERE username=?', (name,)).fetchone()[0]
                for role, name in usernames.items()}
    key = secrets.token_hex(5)
    name = 'Thuốc trùng tên UI-4b ' + key
    medicines = [insert('INSERT INTO medicines(name,base_unit) VALUES(?,?)', name, unit)
                 for unit in ('viên', 'ống')]
    lots = []
    for med in medicines:
        lots.append([insert('INSERT INTO stock_lots(medicine_id,lot_number,expiry_date,quantity,unit_cost) VALUES(?,?,?,?,?)',
                            med, f'UI4B-{key}-{index}', '2099-12-31', 5, 700) for index in range(2)])

    patient = insert('INSERT INTO patients(code,full_name,sex,created_at) VALUES(?,?,?,?)',
                     'UI4B-' + key, 'Người giả lập ' + key, 'Nữ', start.isoformat())
    returns = []
    for index in range(days):
        day = start + timedelta(days=index)
        stamp = f'{day.isoformat()}T06:00:00+00:00'
        visit = insert('INSERT INTO visits(patient_id,doctor_id,created_by,created_at) VALUES(?,?,?,?)',
                       patient, user_ids['doctor'], user_ids['reception'], stamp)
        charge = insert('INSERT INTO charges(visit_id,label,amount,created_at) VALUES(?,?,?,?)',
                        visit, 'Phí giả lập', 2000, stamp)
        if index == 0:
            connection.execute('''INSERT INTO payments(visit_id,amount,method,created_by,created_at,idempotency_key)
                                  VALUES(?,?,?,?,?,?)''', (visit, 3000, 'cash', user_ids['cashier'], stamp, key))
        if index not in (0, 1):
            continue
        rx = insert("INSERT INTO prescriptions(visit_id,doctor_id,drug_lines,status,created_at) VALUES(?,?,'','dispensed',?)",
                    visit, user_ids['doctor'], stamp)
        item = insert('INSERT INTO prescription_items(prescription_id,medicine_id,quantity) VALUES(?,?,?)',
                      rx, medicines[index], 2)
        disp = insert('INSERT INTO dispensations(prescription_id,visit_id,dispensed_by,dispensed_at) VALUES(?,?,?,?)',
                      rx, visit, user_ids['pharmacy'], stamp)
        disp_item = insert('''INSERT INTO dispensation_items(dispensation_id,prescription_item_id,medicine_id,stock_lot_id,quantity,unit_price)
                              VALUES(?,?,?,?,?,?)''', disp, item, medicines[index], lots[index][0], 2, 1000)
        if index == 0:
            connection.execute("INSERT INTO charge_sources(charge_id,source_type,source_id) VALUES(?,'dispense_item',?)",
                               (charge, disp_item))
        request = insert('''INSERT INTO medication_returns(dispensation_id,reason,requested_by,created_at,request_key)
                            VALUES(?,?,?,?,?)''', disp, 'Trả thuốc giả lập UI-4b', user_ids['pharmacy'], stamp, key + str(index))
        connection.execute('INSERT INTO medication_return_items(return_id,dispensation_item_id,quantity) VALUES(?,?,?)',
                           (request, disp_item, 1))
        returns.append(request)
    return name, medicines, returns


@pytest.fixture(scope='module')
def sqlite_https(https_server):
    _, certdir = https_server
    with TemporaryDirectory(prefix='minhduc-ui4b-sqlite-') as temp:
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        origin = f'https://127.0.0.1:{port}'
        database = Path(temp) / 'clinic.sqlite3'
        password = secrets.token_urlsafe(24)
        env = dict(os.environ, CLINIC_MODE='demo', CLINIC_DATABASE_URL='', CLINIC_ORIGIN=origin,
                   CLINIC_DB_PATH=str(database), CLINIC_DATA_DIR=temp, CLINIC_UPLOAD_DIR=str(Path(temp) / 'attachments'),
                   DEMO_PASSWORD=password)
        ca = ssl.create_default_context(cafile=str(certdir / 'ca.crt'))
        with (Path(temp) / 'server.log').open('w+') as log:
            server = subprocess.Popen(
                [sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(port),
                 '--ssl-certfile', str(certdir / 'server.crt'), '--ssl-keyfile', str(certdir / 'server.key')],
                env=env, stdout=log, stderr=log,
            )
            try:
                for _ in range(150):
                    if server.poll() is not None:
                        log.seek(0)
                        pytest.fail(log.read())
                    try:
                        if httpx.get(origin + '/api/health', verify=ca, timeout=1).is_success:
                            break
                    except httpx.ConnectError:
                        time.sleep(0.1)
                else:
                    pytest.fail('Máy chủ SQLite HTTPS không khởi động')
                yield origin, certdir, database, password
            finally:
                server.terminate()
                server.wait(10)


@pytest.fixture(scope='module', params=['postgresql', 'sqlite'])
def site(request, https_server):
    roles = {'manager': 'quanly', 'admin': 'quantri', 'reception': 'letan',
             'doctor': 'bs_noi', 'pharmacy': 'duoc', 'cashier': 'thungan'}
    if request.param == 'postgresql':
        origin, certdir = https_server
        usernames = {role: 'test_' + role for role in roles}
        passwords = PASSWORDS
        # lan_tests/conftest.py drops this PostgreSQL database after the run.
        with db(True) as connection:
            data = seed(connection, usernames)
    else:
        origin, certdir, database, password = request.getfixturevalue('sqlite_https')
        usernames = roles
        passwords = dict.fromkeys(roles, password)
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute('PRAGMA foreign_keys=ON')
            data = seed(connection, usernames)
    return origin, certdir, usernames, passwords, data


@pytest.fixture
def open_page(site):
    origin, certdir, usernames, passwords, _ = site
    certificate = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    public_key = certificate.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(hashlib.sha256(public_key).digest()).decode()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'), headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors-spki-list=' + pin],
        )
        major = os.getenv('MINHDUC_EXPECT_CHROMIUM_MAJOR')
        if major:
            assert browser.version.split('.')[0] == major
        errors = []

        def login(role):
            page = browser.new_page(viewport={'width': 390, 'height': 844})
            page.on('pageerror', lambda error: errors.append(str(error)))
            response = page.goto(origin)
            assert response.status == 200 and response.security_details()['protocol'] in ('TLS 1.2', 'TLS 1.3')
            assert "script-src 'self'" in response.headers['content-security-policy']
            username = page.locator('[name=username]')
            if username.evaluate("field => field.tagName") == 'SELECT':
                username.select_option(usernames[role])
            else:
                username.fill(usernames[role])
            page.locator('[name=password]').fill(passwords[role])
            page.locator('[data-form=login] button').click()
            expect(page.locator('.account-trigger')).to_be_visible()
            settle(page)
            return page

        yield login
        browser.close()
        assert not errors, errors


def formatted(value):
    if value == 0:
        return '0'
    return f'{value:,}'.replace(',', '.').replace('-', '−') + ' đ'


def assert_widths(page):
    for width, height in [(1366, 768), (390, 844)]:
        page.set_viewport_size({'width': width, 'height': height})
        assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
    page.evaluate('window.scrollTo(0, document.documentElement.scrollHeight)')
    footer = page.locator('footer').bounding_box()
    nav = page.locator('#navigation').bounding_box()
    assert footer['y'] + footer['height'] <= nav['y'], (footer, nav)


def assert_table(table, *, scroll=False):
    expect(table).to_have_css('table-layout', 'fixed')
    heads = table.locator('thead th')
    assert 0 < heads.count() <= 8
    assert table.locator('colgroup > col').count() == heads.count()
    expect(heads.first).to_have_css('position', 'sticky')
    expect(heads.first).to_have_css('left', '0px')
    expect(heads.last).to_have_css('top', '0px')
    if scroll:
        geometry = table.evaluate("""table => {
            const box = table.parentElement;
            const first = table.tHead.rows[0].cells[0];
            box.scrollTop = 180;
            box.scrollLeft = 180;
            return [box.scrollTop, box.scrollLeft, first.getBoundingClientRect().top - box.getBoundingClientRect().top,
                    first.getBoundingClientRect().left - box.getBoundingClientRect().left];
        }""")
        assert geometry[:2] == [180, 180]
        assert all(0 <= inset <= 13 for inset in geometry[2:]), geometry


def test_report_uses_api_rows_and_totals(open_page):
    page = go(open_page('manager'), 's2e-reports')
    expect(page.locator('[data-s2e-result]')).to_have_attribute('aria-busy', 'false')
    page.locator('[name=month]').fill('2041-06')
    with page.expect_response(lambda response: '/api/reports/revenue?month=2041-06' in response.url) as response:
        page.locator('[data-s2e-form] button[type=submit]').click()
    assert response.value.ok
    data = response.value.json()
    assert len(data['rows']) >= 16 and data['rows'][0]['outstanding'] == -1000
    table = page.locator('[data-s2e-table=revenue] table')
    expect(table.locator('tbody tr')).to_have_count(len(data['rows']) + 1)
    for row, payload in zip(table.locator('tbody tr').all(), [*data['rows'], data['totals']]):
        for field in ('outstanding', 'revenue', 'paid', 'discount'):
            expect(row.locator(f'[data-report-field={field}]')).to_have_text(formatted(payload[field]))
    expect(table.locator('.report-total td').first).to_have_css('border-top-width', '1px')
    expect(table.locator('.report-total td').first).to_have_css('font-weight', '800')
    negative = table.get_by_text('−1.000 đ', exact=True).first
    expect(negative).to_have_css('color', 'rgb(180, 35, 24)')
    assert_table(table, scroll=True)
    assert_widths(page)
    with page.expect_response(lambda response: '/api/reports/cashier?month=2041-06' in response.url) as response:
        page.locator('[data-s2e-tab=cashier]').click()
    assert response.value.ok
    cash = response.value.json()
    assert cash['total'] == 3000
    expect(page.locator('[data-s2e-result] .report-stats b')).to_have_text(formatted(cash['total']))
    expect(page.locator('[data-s2e-table=cashier] [data-report-field=amount]')).to_have_text(
        [formatted(row['amount']) for row in reversed(cash['rows'])])
    with page.expect_response(lambda response: '/api/reports/visits?month=2041-06' in response.url) as response:
        page.locator('[data-s2e-tab=visits]').click()
    assert response.value.ok
    counts = response.value.json()['by_day']
    expect(page.locator('[data-s2e-table=visits-day] [data-report-field=visits]')).to_have_text(
        [str(row['visits']) for row in counts])
    go(page, 'manager')
    with page.expect_response(lambda response: '/api/reports/manual-prices' in response.url) as response:
        page.locator('[data-tab=report]').click()
    assert response.value.ok
    settle(page)
    daily_form = page.locator('[data-form=manual-report]')
    daily_form.locator('[name=report_day]').fill('01/06/2041')
    with page.expect_response(lambda response: '/api/reports/manual-prices?day=01%2F06%2F2041' in response.url) as response:
        daily_form.locator('button').click()
    assert response.value.ok
    daily = response.value.json()
    assert daily['payments']['regular'] == {'total': cash['total'], 'count': len(cash['rows'])}
    settle(page)
    expect(page.locator('.r6-report .report-stats b')).to_have_text(
        [f'{formatted(item["total"])} · {item["count"]} phiếu'
         for item in [*(daily['payments'][kind] for kind in ('regular', 'provisional', 'advance')), daily['ksk_transfer']]])


def test_return_confirmation_and_both_buttons_lock(open_page, site):
    page = open_page('manager')
    _, _, request_ids = site[-1]
    with page.expect_response(lambda response: response.url.endswith('/api/medication-returns')) as response:
        go(page, 'manager')
    requests = {item['id']: item for item in response.value.json()}
    known, unknown = request_ids
    assert requests[known]['deduction_amount'] == 1000
    assert requests[unknown]['deduction_amount'] is None
    dialog = page.locator('#ui6-dialog')
    selector = '[data-action=review-return][data-id="{}"][data-value={}]'
    page.locator(selector.format(unknown, 'approve')).click()
    expect(dialog).to_contain_text('Chưa tính được số tiền')
    page.keyboard.press('Escape')
    expect(dialog).not_to_be_visible()

    approve = page.locator(selector.format(known, 'approve'))
    reject = page.locator(selector.format(known, 'reject'))
    pending = []
    endpoint = f'/api/medication-returns/{known}/review'
    page.route('**' + endpoint, lambda route: pending.append(route))
    approve.evaluate('(button) => { button.click(); button.click(); }')
    expect(dialog).to_contain_text('Số tiền giảm trừ: ' + formatted(requests[known]['deduction_amount']))
    expect(approve).to_be_disabled()
    expect(reject).to_be_disabled()
    with page.expect_request(lambda request: request.url.endswith(endpoint) and request.method == 'POST'):
        dialog.locator('[data-ui6-accept]').evaluate('(button) => { button.click(); button.click(); }')
    expect(dialog.locator('[data-ui6-accept]')).to_be_disabled()
    expect(approve).to_be_disabled()
    expect(reject).to_be_disabled()
    assert len(pending) == 1
    with page.expect_response(lambda response: response.url.endswith(endpoint)) as reviewed:
        pending[0].continue_()
    assert reviewed.value.ok and reviewed.value.json()['status'] == 'approved'
    expect(approve).to_have_count(0)
    assert len(pending) == 1


def test_price_preview_submits_once(open_page):
    page = go(open_page('admin'), 'price-management')
    form = page.locator('[data-form=price-preview]')
    button = form.get_by_role('button', name='Xem trước')
    form.locator('input[type=file]').set_input_files({
        'name': 'BANG_GIA.xlsx', 'mimeType': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'buffer': excel([('UI4B', 'Dịch vụ xem trước', 'Khám', 0)]),
    })
    requests = []
    endpoint = '/api/catalog/services/import/preview'
    page.route('**' + endpoint, lambda route: requests.append(route))
    button.evaluate('(button) => { button.click(); button.click(); }')
    expect(form.get_by_role('button', name='Đang xem trước…')).to_be_disabled()
    assert len(requests) == 1
    with page.expect_response(lambda response: response.url.endswith(endpoint)) as response:
        requests[0].continue_()
    assert response.value.ok
    expect(page.locator('#price-review')).to_contain_text('Dịch vụ xem trước')
    expect(button).to_be_enabled()
    assert len(requests) == 1
    assert_table(page.locator('#price-review table').first)
    assert_widths(page)


def test_same_name_stock_groups_and_management_layout(open_page, site):
    name, medicines, _ = site[-1]
    page = go(open_page('admin'), 'stock')
    table = page.locator('[data-stock-table=lots-true]')
    assert_table(table)
    expect(page.locator('.stock-lot-frame')).to_have_css('padding', '12px')
    for medicine in medicines:
        rows = table.locator(f'tr[data-medicine-id="{medicine}"]')
        seeded = rows.filter(has=page.locator('td[title^="UI4B-"]'))
        expect(seeded).to_have_count(2)
        expect(seeded.locator('td:first-child')).to_have_text([name, name])
        expect(table.locator(f'tr.stock-group-start[data-medicine-id="{medicine}"]')).to_have_count(1)
        expect(rows.first).to_have_class('stock-group-start')
    assert_widths(page)

    for screen in ('admin', 'settings', 'm5-admin', 'm6-admin'):
        go(page, screen)
        assert_widths(page)
    go(page, 'admin')
    page.locator('[data-tab=audit]').click()
    settle(page)
    assert_table(page.locator('#workspace table').first)
    assert_widths(page)
    page = go(open_page('reception'), 'prices')
    assert_table(page.locator('#workspace table'))
    assert_widths(page)
    page.locator('.account-trigger').click()
    page.locator('#change-password').click()
    settle(page)
    expect(page.locator('[data-form=password] button')).to_be_enabled()
    assert_widths(page)


def test_manager_dues_match_main_without_settlement_requests(open_page):
    def post(page, path, body):
        return page.evaluate('([path, body]) => api(path, {method: "POST", body})', [path, body])

    reception = open_page('reception')
    patient = post(reception, '/patients', {
        'full_name': 'Bệnh nhân giả lập công nợ', 'sex': 'Nữ',
        'date_of_birth': '1990-01-01', 'phone': '0900000010',
    })
    doctor = reception.evaluate('async () => (await api("/staff"))[0]')
    service = reception.evaluate('async () => (await api("/services")).find(row => row.price > 1000)')
    visit = post(reception, '/visits', {
        'patient_id': patient['id'], 'doctor_id': doctor['id'], 'service_id': service['id'],
    })['id']
    cashier = open_page('cashier')
    post(cashier, '/payments', {
        'visit_id': visit, 'amount': service['price'], 'method': 'cash', 'idempotency_key': secrets.token_hex(12),
    })

    manager = go(open_page('manager'), 'manager')
    settlements = []
    manager.on('request', lambda request: settlements.append(request.url) if '/settlement' in request.url else None)
    table = manager.locator('section.card').filter(
        has=manager.get_by_role('heading', name='Công nợ theo lượt', exact=True)).locator('table')
    visit_row = table.locator('tbody tr').filter(has=manager.get_by_text(f'#{visit}', exact=True))

    with manager.expect_response(lambda response: response.url.endswith('/api/dues')) as before:
        manager.locator('[data-tab=report]').click()
    settle(manager)
    paid = next(row for row in before.value.json() if row['visit_id'] == visit)
    assert paid['charged'] == paid['paid'] == service['price'] and paid['unpriced_count'] == 0
    expect(visit_row).to_have_count(0)

    discount = post(cashier, '/adjustments', {
        'visit_id': visit, 'kind': 'discount', 'amount': 1000, 'reason': 'Giảm phí giả lập sau khi thu đủ',
    })
    assert post(manager, f'/adjustments/{discount["id"]}/review', {'approve': True})['status'] == 'approved'
    manager.locator('[data-tab=approve]').click()
    settle(manager)
    with manager.expect_response(lambda response: response.url.endswith('/api/dues')) as after:
        manager.locator('[data-tab=report]').click()
    settle(manager)
    assert len(settlements) == 0, settlements
    assert after.value.ok
    dues = after.value.json()
    discounted = next(row for row in dues if row['visit_id'] == visit)
    assert discounted['charged'] == service['price'] - 1000 and discounted['paid'] == service['price']
    # d45a05c dùng đúng thứ tự /dues và lọc, tính số dư từ charged - paid.
    expected = [
        [f'#{row["visit_id"]}', row['patient_name'], formatted(row['charged']), formatted(row['paid']),
         'CHƯA CÓ GIÁ' if row['unpriced_count'] else formatted(row['charged'] - row['paid'])]
        for row in dues if row['charged'] - row['paid'] != 0 or row['unpriced_count'] > 0
    ]
    assert table.locator('tbody tr').evaluate_all(
        'rows => rows.map(row => Array.from(row.cells, cell => cell.textContent))') == expected
    expect(visit_row.locator('td').last.locator('.report-negative')).to_have_text('−1.000 đ')


@pytest.fixture
def seed_single_report_day(site, request):
    _, _, usernames, _, _ = site

    def seed_day(day):
        if usernames['manager'] == 'test_manager':
            with db(True) as connection:
                return seed(connection, usernames, start=day, days=1)
        _, _, database, _ = request.getfixturevalue('sqlite_https')
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute('PRAGMA foreign_keys=ON')
            return seed(connection, usernames, start=day, days=1)

    return seed_day


def test_revenue_summary_formats_negative_and_zero(open_page, seed_single_report_day):
    seed_single_report_day(date(2042, 7, 1))
    page = go(open_page('manager'), 's2e-reports')
    result = page.locator('[data-s2e-result]')
    expect(result).to_have_attribute('aria-busy', 'false')
    form = page.locator('[data-s2e-form]')
    form.locator('[name=period]').select_option('range')
    for name in ('s2e_date_from', 's2e_date_to'):
        form.locator(f'[name={name}]').fill('01/07/2042')
    with page.expect_response(lambda response: '/api/reports/revenue?date_from=2042-07-01' in response.url) as response:
        form.locator('button[type=submit]').click()
    assert response.value.ok
    totals = response.value.json()['totals']
    assert totals['outstanding'] == -1000 and totals['known_due'] == 0
    stats = result.locator('.report-stats .stat')
    expect(stats.filter(has_text='Chưa thu – lượt khám trong kỳ').locator('b')).to_have_text('0')
    negative = stats.filter(has_text='Chênh lệch thu – phát sinh trong kỳ').locator('b .report-negative')
    expect(negative).to_have_text('−1.000 đ')
    expect(negative).to_have_css('color', 'rgb(180, 35, 24)')
    total = result.locator('[data-s2e-table=revenue] .report-total td').first
    expect(total).to_have_css('border-top-width', '1px')
    expect(total).to_have_css('font-weight', '800')


def test_stock_report_formats_money_and_scrolls_inside_at_390px(open_page, seed_single_report_day):
    name, medicines, [return_id] = seed_single_report_day(date(2042, 6, 1))
    manager = open_page('manager')
    reviewed = manager.evaluate(
        'path => api(path, {method: "POST", body: {approve: true}})', f'/medication-returns/{return_id}/review')
    assert reviewed['status'] == 'approved'

    page = open_page('admin')
    with page.expect_response(lambda response: response.url.endswith('/api/reports/stock')) as response:
        go(page, 'stock')
    assert response.value.ok
    rows = response.value.json()['rows']
    report = next(row for row in rows if row['id'] == medicines[0])
    assert report['revenue'] == -1000 and report['cost_internal'] == 0
    table = page.locator('[data-stock-table=report-true]')
    expect(table.locator('th')).to_have_count(12)
    expect(table.locator('colgroup col')).to_have_count(12)
    row = table.locator('tbody tr').nth(rows.index(report))
    expect(row.locator('td').first).to_have_text(name)
    negative = row.locator('td').nth(10).locator('.report-negative')
    expect(negative).to_have_text('−1.000 đ')
    expect(negative).to_have_css('color', 'rgb(180, 35, 24)')
    expect(row.locator('td').nth(6)).to_have_text('0')
    wrapper = table.locator('..')
    expect(wrapper).to_have_css('padding', '12px')
    assert wrapper.evaluate('box => { box.scrollLeft = 500; return box.scrollLeft; }') == 500
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth && innerWidth === 390')
    page.emulate_media(media='print')
    expect(wrapper).to_have_css('padding', '0px')
