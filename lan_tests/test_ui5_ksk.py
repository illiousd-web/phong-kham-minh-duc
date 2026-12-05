"""UI-5 qua HTTPS và CSP thật, mỗi bài dùng một CSDL PostgreSQL riêng."""
import base64
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from PIL import Image
from playwright.sync_api import expect, sync_playwright
import pytest

from tests.ksk_billing_cases import hand_over, prepare_bill, transfer
from tests.ksk_cases import ok, person, setup_group, upload, workbook
from tests.ksk_mau03_cases import setup_mau03

from . import test_ksk, test_tls_chrome_compat
from .browser_helpers import go, pick, settle
from .conftest import IDS, PASSWORDS, db
from .test_ksk import operator as operator


@pytest.fixture
def ui5_server(request, monkeypatch, tmp_path):
    # Reuse the LAN launcher and cert setup. Each invocation binds to its own DB.
    with monkeypatch.context() as patch:
        patch.setattr(test_tls_chrome_compat, 'ROOT', tmp_path)
        patch.setenv('CLINIC_DATA_DIR', str(tmp_path))
        patch.setenv('CLINIC_UPLOAD_DIR', str(tmp_path / 'attachments'))
        yield from test_tls_chrome_compat.https_server.__wrapped__(request)


@pytest.fixture(autouse=True)
def ui5_database():
    yield from test_ksk.isolated_ksk_database.__wrapped__()


@pytest.fixture
def login_ui5(ui5_server):
    origin, certdir = ui5_server
    cert = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    key = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(sha256(key).digest()).decode()
    errors, native_dialogs = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
            args=['--no-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors-spki-list=' + pin],
        )
        major = os.getenv('MINHDUC_EXPECT_CHROMIUM_MAJOR')
        if major:
            assert browser.version.split('.')[0] == major, browser.version

        def reject_native(dialog):
            native_dialogs.append(dialog.type)
            dialog.dismiss()

        def login(role, *, width=1366):
            page = browser.new_page(viewport={'width': width, 'height': 844 if width == 390 else 768})
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', reject_native)
            response = page.goto(origin)
            assert response.ok and response.url.startswith('https://')
            assert "script-src 'self'" in response.headers['content-security-policy'].split('; ')
            page.locator('[name=username]').fill('test_' + role)
            page.locator('[name=password]').fill(PASSWORDS[role])
            page.locator('[data-form=login] button').click()
            expect(page.locator('#workspace')).to_have_attribute('data-page', 'doctor' if role == 'doctor2' else role)
            settle(page)
            return page

        yield login
        assert not errors, errors
        assert not native_dialogs, native_dialogs
        browser.close()


def open_contract(page, path):
    go(page, 'ksk')
    contract_id = path.rsplit('/', 1)[1]
    page.locator(f'[data-ksk-action=contract][data-id="{contract_id}"]').click()
    expect(page.get_by_role('heading', name='Đoàn khám', exact=True)).to_be_visible()
    settle(page)


def open_group(page, fixture):
    open_contract(page, fixture['contract'])
    page.locator(f'[data-ksk-action=group][data-id="{fixture["group_id"]}"]').click()
    expect(page.get_by_role('heading', name='Danh sách người khám')).to_be_visible()
    settle(page)


def open_billing(page, billing_path):
    open_contract(page, billing_path)
    with page.expect_response(lambda result: urlsplit(result.url).path == billing_path) as response:
        page.get_by_role('button', name='Quyết toán', exact=True).click()
    assert response.value.ok
    expect(page.get_by_role('heading', name='Quyết toán hợp đồng', exact=False)).to_be_visible()
    settle(page)
    return response.value.json()


def test_ui5_reopen_reason_and_api_statuses(login_ui5, clients, operator):
    manager = clients['manager']
    fixture, k3a, _, path = prepare_bill({**clients, 'ksk': operator[0]}, db, IDS, PASSWORDS['doctor2'])
    page = login_ui5('manager')
    data = open_billing(page, path)
    chip = page.locator('.ksk-context .queue-chip')
    assert data['closed'] is False and data['closed_at'] is None
    expect(chip).to_have_text('Chưa chốt')
    expect(page.get_by_role('button', name='Chốt quyết toán')).to_be_disabled()
    expect(page.get_by_text('Còn 2 người chưa trả kết quả.')).to_be_visible()

    hand_over(operator[0], k3a, fixture['today'])
    assert ok(manager.post(path + '/close')) == {'closed': True}
    page.get_by_role('button', name='Về hợp đồng').click()
    expect(page.get_by_role('heading', name='Đoàn khám', exact=True)).to_be_visible()
    with page.expect_response(lambda result: urlsplit(result.url).path == path) as closed:
        page.get_by_role('button', name='Quyết toán', exact=True).click()
    assert closed.value.json()['closed'] is True
    expect(chip).to_have_text('Đã chốt')

    page.get_by_role('button', name='Mở lại quyết toán', exact=True).click()
    dialog = page.locator('#ui6-dialog')
    expect(dialog).to_be_visible()
    reason = dialog.get_by_label('Lý do mở lại')
    confirm = dialog.get_by_role('button', name='Mở lại quyết toán', exact=True)
    expect(reason).to_be_focused()
    expect(reason).to_have_attribute('required', '')
    expect(confirm).to_be_disabled()
    reason.fill('   ')
    expect(confirm).to_be_disabled()
    reason.fill('Đối chiếu lại hồ sơ giả lập  ')
    expect(confirm).to_be_enabled()
    reason.fill('')
    expect(confirm).to_be_disabled()
    reason.fill('Đối chiếu lại hồ sơ giả lập  ')
    with page.expect_response(lambda result: urlsplit(result.url).path == path + '/reopen') as reopened:
        confirm.click()
    assert reopened.value.request.post_data_json == {'reason': 'Đối chiếu lại hồ sơ giả lập'}
    assert reopened.value.ok and reopened.value.json() == {'closed': False}
    expect(dialog).to_have_count(0)
    expect(chip).to_have_text('Chưa chốt')
    assert ok(manager.get(path))['closed'] is False


def test_ui5_navigation_keeps_draft_and_saves_before_leaving(login_ui5, clients, operator):
    fixture = setup_group(operator[0], clients['manager'], IDS['doctor'])
    page = login_ui5('manager')
    open_group(page, fixture)
    page.get_by_text('Sửa thông tin đoàn', exact=True).click()
    location = page.get_by_label('Địa điểm', exact=True)
    location.fill('Địa điểm giả lập đang nhập')
    expect(page.get_by_text('Chưa lưu', exact=True)).to_be_visible()

    dialog = page.locator('#ui6-dialog')
    for trigger in (page.get_by_role('button', name='Về hợp đồng'),
                    page.get_by_role('button', name='Hồ sơ Mẫu 03'),
                    page.get_by_role('button', name='Tiến độ đoàn')):
        trigger.click()
        expect(dialog).to_contain_text('Bạn có thay đổi chưa lưu')
        dialog.get_by_role('button', name='Ở lại').click()
        expect(location).to_have_value('Địa điểm giả lập đang nhập')
        expect(trigger).to_be_focused()

    page.get_by_role('button', name='Hồ sơ Mẫu 03').click()
    edit_path = fixture['contract'] + f'/groups/{fixture["group_id"]}'
    with page.expect_response(lambda result: result.request.method == 'PUT' and result.url.endswith(edit_path)) as saved:
        dialog.get_by_role('button', name='Lưu', exact=True).click()
    assert saved.value.ok
    expect(page.get_by_role('heading', name='Hồ sơ Mẫu 03')).to_be_visible()
    assert ok(operator[0].get(fixture['group']))['location'] == 'Địa điểm giả lập đang nhập'

    assignment = page.locator('[data-mau03-form=assignment]')
    assignment.get_by_label('Số văn bản phân công').fill('PC-GIA-LAP-DANG-NHAP')
    page.get_by_role('button', name='Về khám sức khỏe đoàn').click()
    dialog.get_by_role('button', name='Ở lại').click()
    expect(assignment.get_by_label('Số văn bản phân công')).to_have_value('PC-GIA-LAP-DANG-NHAP')


@pytest.mark.parametrize(('allergies', 'label'), [
    (('Thuốc giả lập <ghi chú>\n' * 50) + 'Dòng cuối giả lập', 'DỊ ỨNG:'),
    ('Không dị ứng', 'Không dị ứng'),
    (None, 'Chưa khai thác dị ứng'),
])
def test_ui5_prefilled_code_opens_exact_mau03_with_allergy(login_ui5, clients, operator, allergies, label):
    fixture, path, _ = setup_mau03({**clients, 'ksk': operator[0]}, db, IDS['doctor2'], IDS['doctor2'])
    members = ok(operator[0].get(fixture['group']))['members']
    first, target = sorted(members, key=lambda member: member['id'])
    overlapping_code = label == 'DỊ ỨNG:'
    with db(True) as connection:
        connection.execute('UPDATE patients SET allergies=? WHERE id=?', (allergies, target['patient_id']))
        if overlapping_code:
            connection.execute('UPDATE ksk_members SET employee_code=? WHERE id=?', (target['patient_code'], first['id']))

    page = login_ui5('doctor2')
    pick(page, 'visit', target['visit_id'])
    launch = page.get_by_role('button', name='Mở hồ sơ Mẫu 03', exact=True)
    expect(launch).to_have_attribute('data-patient-code', target['patient_code'])
    with page.expect_response(lambda result: result.url.endswith(path + '/open')) as opened:
        launch.click()
    assert opened.value.ok
    assert opened.value.request.post_data_json == {'member_id': target['id']}
    opened_record = opened.value.json()
    assert (opened_record['member_id'], opened_record['visit_id']) == (target['id'], target['visit_id'])
    record = page.locator('.mau03-identity')
    expect(record.locator('h1')).to_have_text(target['full_name'])
    expect(record).not_to_contain_text(first['patient_code'])
    allergy = record.locator('[data-mau03-allergy]')
    expect(allergy).to_contain_text(label)
    unknown_code = 'KSK-GIA-LAP-KHONG-TON-TAI'
    if overlapping_code:
        warning = allergy.locator('.queue-allergy-detail')
        expect(warning).to_have_attribute('title', allergies)
        expect(warning).to_contain_text('Dòng cuối giả lập')
        expect(warning).to_contain_text('<ghi chú>')
        expect(warning).to_have_css('overflow-y', 'auto')
        warning.hover()
        text = warning.locator('.queue-chip > span')
        before = text.bounding_box()['y'] - warning.bounding_box()['y']
        page.mouse.wheel(0, 500)
        warning.screenshot()
        end = text.bounding_box()['y'] - warning.bounding_box()['y']
        assert end < before
        assert warning.bounding_box()['height'] < text.bounding_box()['height']

        name = page.locator('#mau03-admin-name')
        name.fill('Tên giả lập đang nhập')
        page.get_by_role('button', name='Về hàng chờ khám').click()
        dialog = page.locator('#ui6-dialog')
        dialog.get_by_role('button', name='Ở lại').click()
        expect(name).to_have_value('Tên giả lập đang nhập')
        visit_path = '/api/visits/' + str(target['visit_id'])
        visit_data = ok(clients['doctor2'].get(visit_path))
        page.route('**' + visit_path, lambda route: route.fulfill(json={**visit_data, 'patient_code': unknown_code}))
        page.get_by_role('button', name='Về hàng chờ khám').click()
        dialog.get_by_role('button', name='Bỏ thay đổi').click()
        expect(launch).to_have_attribute('data-patient-code', unknown_code)
        with page.expect_response(lambda result: result.url.endswith(path + '/open')) as reopened:
            launch.click()
        assert reopened.value.ok and reopened.value.request.post_data_json == {'member_id': target['id']}
        exact = reopened.value.json()
        assert (exact['member_id'], exact['visit_id']) == (target['id'], target['visit_id'])
        expect(record.locator('h1')).to_have_text(target['full_name'])

    page.get_by_role('button', name='Về hàng chờ khám').click()
    expect(launch).to_be_visible()
    page.get_by_role('button', name='Hồ sơ Mẫu 03', exact=True).click()

    page.locator('#mau03-group').select_option(str(fixture['group_id']))
    scan = page.get_by_label('Mã người khám', exact=True)
    scan.fill(unknown_code)
    opens = []
    page.on('request', lambda request: opens.append(request) if request.url.endswith(path + '/open') else None)
    scan.press('Enter')
    expect(page.locator('form[data-mau03-form=scan] + [role=alert]')).to_contain_text('Không tìm thấy mã người khám')
    expect(record).to_have_count(0)
    assert opens == []
    with db() as connection:
        assert [row[0] for row in connection.execute('SELECT member_id FROM ksk_m03_records')] == [target['id']]


def test_ui5_settlement_money_uses_main_totals_and_formats_negative(login_ui5, clients, operator):
    manager = clients['manager']
    fixture, k3a, _, path = prepare_bill({**clients, 'ksk': operator[0]}, db, IDS, PASSWORDS['doctor2'])
    hand_over(operator[0], k3a, fixture['today'])
    ok(manager.post(path + '/close'))
    receipt_id = ok(manager.post(path + '/receipts', json=transfer(275_000)), 201)['id']
    ok(manager.post(f'{path}/receipts/{receipt_id}/void', json={'reason': 'Chứng từ giả lập nhập nhầm'}))
    original = ok(manager.get(path))
    assert (original['amount'], original['paid'], original['due']) == (850_000, 0, 850_000)
    page = login_ui5('manager')
    assert open_billing(page, path) == original
    for label, text in (('Phải thu', '850.000 đ'), ('Đã thu', '0'), ('Còn phải thu', '850.000 đ')):
        expect(page.locator('.report-stats .stat').filter(has=page.get_by_text(label, exact=True)).locator('b')).to_have_text(text)

    rows = page.locator('[data-stock-table=ksk-billing-breakdown] tbody tr')
    assert rows.count() == len(original['rows'])
    for index, item in enumerate(original['rows']):
        cells = rows.nth(index).get_by_role('cell')
        expect(cells.nth(3)).to_have_text(f"{item['unit_price']:,} đ".replace(',', '.'))
        expect(cells.nth(4)).to_have_text(str(item['admitted']))
        expect(cells.nth(5)).to_have_text(str(item['absent']))
        expect(cells.nth(6)).to_have_text(f"{item['amount']:,} đ".replace(',', '.'))
    receipt = page.locator('[data-stock-table=ksk-billing-receipts] tbody tr')
    expect(receipt.locator('.queue-chip')).to_have_text('Đã hủy')
    expect(receipt.locator('del')).to_have_text('275.000 đ')
    expect(receipt).to_contain_text('không tính')
    expect(receipt).to_contain_text('Chứng từ giả lập nhập nhầm')

    # Main disallows overpayment. Exercise the renderer with a synthetic response.
    page.route('**' + path, lambda route: route.fulfill(json={**original, 'due': -12_345}))
    page.get_by_role('button', name='Về hợp đồng').click()
    expect(page.get_by_role('heading', name='Đoàn khám', exact=True)).to_be_visible()
    page.get_by_role('button', name='Quyết toán', exact=True).click()
    expect(page.locator('.report-stats .report-negative')).to_have_text('−12.345 đ')


def test_ui5_390px_scrolls_inside_roster_and_filters_300_people(login_ui5, clients, operator):
    fixture = setup_group(operator[0], clients['manager'], IDS['doctor'])
    xlsx = workbook([person(index) for index in range(1, 301)])
    preview = ok(upload(operator[0], fixture['group'], xlsx))
    assert ok(upload(operator[0], fixture['group'], xlsx, preview['preview_id']))['added'] == 300
    page = login_ui5('manager', width=390)
    open_group(page, fixture)

    def check_width():
        with Image.open(BytesIO(page.screenshot(full_page=True))) as screenshot:
            assert screenshot.width == 390

    roster = page.locator('[data-stock-table=ksk-members]')
    frame = page.locator('.s2b-table-wrap').filter(has=roster)
    expect(roster.locator('tbody tr')).to_have_count(300)
    expect(page.get_by_role('button', name='Tiếp nhận cả đoàn')).to_be_enabled()
    check_width()
    start = roster.bounding_box()['x']
    roster.locator('tbody tr').first.get_by_role('cell').last.scroll_into_view_if_needed()
    assert roster.bounding_box()['x'] < start
    assert frame.bounding_box()['width'] <= 390
    check_width()

    page.get_by_role('button', name='Tiến độ đoàn', exact=True).click()
    expect(page.get_by_role('heading', name='Tiến độ đoàn')).to_be_visible()
    settle(page)
    progress = page.locator('[data-stock-table=k3a-progress]')
    expect(progress.locator('tbody tr')).to_have_count(300)
    search = page.get_by_role('searchbox', name='Tìm người khám')
    page.keyboard.press('F2')
    expect(search).to_be_focused()
    search.fill('NV0300')
    expect(progress.locator('tbody tr:visible')).to_have_count(1)
    expect(progress.locator('tbody tr:visible')).to_contain_text('0300')
    expect(progress.locator('tbody tr:visible .queue-chip')).to_have_text('Chờ tiếp nhận')
    search.fill('mã không tồn tại')
    expect(page.get_by_text('Không tìm thấy người khám. Kiểm tra tên hoặc mã đã nhập.')).to_be_visible()
    check_width()
    evidence = Path('test_evidence/ui5')
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=evidence / 'doan-390-tim-nguoi.png', full_page=True)


def test_ui5_duplicate_patient_code_uses_selected_member_id(login_ui5, clients, operator):
    fixture, path, _ = setup_mau03({**clients, 'ksk': operator[0]}, db, IDS['doctor2'], IDS['doctor2'])
    roster = ok(operator[0].get(fixture['group']))
    progress_path = f'/api/ksk/k3a/groups/{fixture["group_id"]}/progress'
    progress = ok(operator[0].get(progress_path, params={'stage': 'total'}))
    first, second = sorted(roster['members'], key=lambda member: member['id'])
    shared_code = first['patient_code']

    def same_code(payload):
        return {**payload, 'members': [{**member, 'patient_code': shared_code} for member in payload['members']]}

    # Current DB enforces unique patient codes. Simulate the ambiguous roster responses
    # while requiring the real /open handler to use the second member's ID.
    page = login_ui5('manager')
    page.route('**' + fixture['group'], lambda route: route.fulfill(json=same_code(roster)))
    page.route('**' + progress_path + '?stage=total', lambda route: route.fulfill(json=same_code(progress)))
    open_group(page, fixture)
    rows = page.locator('[data-stock-table=ksk-members] tbody tr')
    expect(rows.nth(0)).to_contain_text(shared_code)
    expect(rows.nth(1)).to_contain_text(shared_code)
    with page.expect_response(lambda response: response.url.endswith(path + '/open')) as from_row:
        rows.nth(1).get_by_role('button', name='Mở Mẫu 03').click()
    assert from_row.value.ok
    assert from_row.value.request.post_data_json == {'member_id': second['id']}
    row_record = from_row.value.json()
    assert (row_record['member_id'], row_record['visit_id']) == (second['id'], second['visit_id'])
    identity = page.locator('.mau03-identity h1')
    expect(identity).to_have_text(second['full_name'])

    page.get_by_role('button', name='Về khám sức khỏe đoàn').click()
    page.get_by_role('button', name='Hồ sơ Mẫu 03', exact=True).click()
    opens = []
    page.on('request', lambda request: opens.append(request) if request.url.endswith(path + '/open') else None)
    scan = page.get_by_label('Mã người khám', exact=True)
    scan.fill(shared_code)
    scan.press('Enter')
    picker = page.get_by_role('dialog', name='Có 2 người cùng mã trong đoàn — chọn đúng người')
    expect(picker).to_be_visible()
    expect(picker.get_by_label('Người khám')).to_have_value('')
    expect(identity).to_have_count(0)
    assert opens == []
    picker.get_by_label('Người khám').select_option(str(second['id']))
    with page.expect_response(lambda response: response.url.endswith(path + '/open')) as selected:
        picker.get_by_role('button', name='Mở hồ sơ').click()
    assert selected.value.ok
    assert selected.value.request.post_data_json == {'member_id': second['id']}
    selected_record = selected.value.json()
    assert (selected_record['member_id'], selected_record['visit_id']) == (second['id'], second['visit_id'])
    expect(identity).to_have_text(second['full_name'])

    page.get_by_role('button', name='Về khám sức khỏe đoàn').click()
    page.route('**' + path + '/open', lambda route: route.fulfill(json={
        **selected.value.json(), 'member_id': first['id'], 'patient_code': shared_code,
    }))
    rows.nth(1).get_by_role('button', name='Mở Mẫu 03').click()
    expect(page.locator('form[data-mau03-form=scan] + [role=alert]')).to_contain_text(
        'Hồ sơ trả về không khớp thành viên đã chọn')
    expect(identity).to_have_count(0)

    # The doctor's queue already identifies the visit, even with an ambiguous code.
    doctor_page = login_ui5('doctor2')
    doctor_page.route('**' + progress_path + '?stage=total', lambda route: route.fulfill(json=same_code(progress)))
    doctor_opens = []
    doctor_page.on('request', lambda request: doctor_opens.append(request) if request.url.endswith(path + '/open') else None)
    pick(doctor_page, 'visit', second['visit_id'])
    with doctor_page.expect_response(lambda response: response.url.endswith(path + '/open')) as from_visit:
        doctor_page.get_by_role('button', name='Mở hồ sơ Mẫu 03', exact=True).click()
    assert from_visit.value.ok
    assert [request.post_data_json for request in doctor_opens] == [{'member_id': second['id']}]
    visit_record = from_visit.value.json()
    assert (visit_record['member_id'], visit_record['visit_id']) == (second['id'], second['visit_id'])
    doctor_picker = doctor_page.get_by_role('dialog', name='Có 2 người cùng mã trong đoàn — chọn đúng người')
    expect(doctor_picker).to_have_count(0)
    expect(doctor_page.locator('.mau03-identity h1')).to_have_text(second['full_name'])


def test_ui5_mau03_missing_allergy_does_not_use_other_visit(login_ui5, clients, operator):
    fixture, path, _ = setup_mau03({**clients, 'ksk': operator[0]}, db, IDS['doctor2'], IDS['doctor2'])
    target = ok(operator[0].get(fixture['group']))['members'][0]
    old_allergy = 'Thuốc từ lượt cũ giả lập'
    with db(True) as connection:
        connection.execute('UPDATE patients SET allergies=? WHERE id=?', (old_allergy, target['patient_id']))
        connection.execute(
            """INSERT INTO visits(patient_id,doctor_id,created_by,created_at,status) VALUES (?,?,?,?,?)""",
            (target['patient_id'], IDS['doctor2'], IDS['reception'], '2020-01-01T08:00:00+00:00', 'completed'),
        )
        old_visit_id = connection.execute('SELECT last_insert_rowid()').fetchone()[0]
    visits = ok(clients['doctor2'].get('/api/visits?history=true'))
    old = next(visit for visit in visits if visit['id'] == old_visit_id)
    assert (old['patient_code'], old['allergy_state']) == (target['patient_code'], 'co')

    doctor = clients['doctor2']
    queue = ok(doctor.get('/api/doctor/queue'))['visits']
    current = next(visit for visit in queue if visit['id'] == target['visit_id'])
    assert (current['allergy_state'], current['allergy_text']) == ('co', old_allergy)

    page = login_ui5('doctor2')
    pick(page, 'visit', target['visit_id'])
    expected = f'DỊ ỨNG: {old_allergy}'
    expect(page.locator('.doctor-patient .queue-allergy-detail')).to_have_text(expected)
    with page.expect_response(lambda response: response.url.endswith(path + '/open')) as opened:
        page.get_by_role('button', name='Mở hồ sơ Mẫu 03', exact=True).click()
    assert opened.value.ok
    opened_record = opened.value.json()
    assert (opened_record['member_id'], opened_record['visit_id']) == (target['id'], target['visit_id'])
    assert opened_record['visit_id'] != old['id']
    assert (opened_record['allergy_state'], opened_record['allergy_text']) == ('co', old_allergy)
    allergy = page.locator('.mau03-identity [data-mau03-allergy]')
    expect(allergy).to_have_text(expected)
    expect(allergy).not_to_contain_text('Không dị ứng')
    expect(allergy).not_to_contain_text('Chưa khai thác dị ứng')


def test_ui5_preview_table_renders_columns_and_values_as_text(login_ui5, clients, operator):
    fixture = setup_group(operator[0], clients['manager'], IDS['doctor'])
    markup = '<b>Người khám giả lập</b>'
    values = (markup, *person(1)[1:])
    page = login_ui5('manager')
    open_group(page, fixture)
    page.get_by_label('Chọn tệp Excel').set_input_files({
        'name': 'danh-sach-gia-lap.xlsx',
        'mimeType': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'buffer': workbook([values]),
    })
    with page.expect_response(lambda response: response.url.endswith('/import/preview')) as preview:
        page.get_by_role('button', name='Xem trước', exact=True).click()
    assert preview.value.ok
    table = page.locator('[data-stock-table=ksk-preview]')
    expect(table.get_by_role('columnheader')).to_have_text([
        'Dòng', 'Trạng thái', 'Họ tên', 'CCCD/định danh', 'Gói', 'Lý do và đối chiếu',
    ])
    expect(table.locator('colgroup col')).to_have_count(6)
    expect(table.get_by_role('separator')).to_have_count(6)
    row = preview.value.json()['rows'][0]
    expect(table.locator('tbody td')).to_have_text([
        str(row['row']), 'THÊM', markup, row['data']['document_number'], row['data']['package_name'], 'Tạo hồ sơ bệnh nhân',
    ])
    name = table.locator('tbody td').nth(2)
    expect(name).to_have_attribute('title', markup)
    expect(name.locator('*')).to_have_count(0)
