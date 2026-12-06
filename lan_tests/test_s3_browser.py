"""S-3 trên trình duyệt qua máy chủ LAN HTTPS và CSP của CI."""
from playwright.sync_api import expect

from tests.ksk_cases import ok
from tests.ksk_mau03_cases import setup_mau03
from tests.s3_dues_cases import OVERDISCOUNT_REASON, approve_discount, overdiscount_visit, seed_dues_visits
from tests.test_s2e_settlements import payment

from .browser_helpers import go, pick, settle
from .conftest import IDS, db
from .test_ui5_ksk import (login_ui5 as login_ui5, operator as operator, ui5_database as ui5_database,
                           ui5_server as ui5_server)


def test_s3_manager_report_uses_negative_refund_due(login_ui5, clients):
    visit_id, = seed_dues_visits(clients, [100_000])
    ok(clients['cashier'].post('/api/payments', json=payment(visit_id, 100_000)), 201)
    approve_discount(clients, visit_id, 25_000)
    page = go(login_ui5('manager'), 'manager')
    settlement_requests = []
    page.on('request', lambda request: settlement_requests.append(request.url) if '/settlement' in request.url else None)

    with page.expect_response(lambda response: response.url.endswith('/api/dues')) as dues:
        page.locator('[data-tab=report]').click()
    assert dues.value.ok
    rows = dues.value.json()
    refunded = next(item for item in rows if item['visit_id'] == visit_id)
    assert (refunded['due'], refunded['refund_due']) == (0, 25_000)
    settle(page)
    table = page.locator('section.card').filter(has=page.get_by_role('heading', name='Công nợ theo lượt', exact=True))
    row = table.locator('tbody tr').filter(has=page.get_by_text(f'#{visit_id}', exact=True))
    expect(row.locator('td').last.locator('.report-negative')).to_have_text('−25.000 đ')

    # Kiểm chứng giao diện đọc trường mới, kể cả khi hai trường cũ bằng nhau.
    refunded['charged'] = refunded['paid']
    page.route('**/api/dues', lambda route: route.fulfill(json=rows))
    page.locator('[data-tab=approve]').click()
    settle(page)
    page.locator('[data-tab=report]').click()
    settle(page)
    expect(row.locator('td').last.locator('.report-negative')).to_have_text('−25.000 đ')
    assert settlement_requests == []


def test_s3_manager_report_shows_review_warning_in_dues_row(login_ui5, clients):
    overdiscounted, unpaid = seed_dues_visits(clients, [100_000, 100_000])
    overdiscount_visit(clients, overdiscounted)
    page = go(login_ui5('manager', width=390), 'manager')

    with page.expect_response(lambda response: response.url.endswith('/api/dues')) as dues:
        page.locator('[data-tab=report]').click()
    assert dues.value.ok
    settle(page)
    table = page.locator('section.card').filter(has=page.get_by_role('heading', name='Công nợ theo lượt', exact=True))
    row = table.locator('tbody tr').filter(has=page.get_by_text(f'#{overdiscounted}', exact=True))
    warning = row.get_by_text('Cần kiểm tra', exact=True)
    expect(warning).to_be_visible()
    expect(warning).to_have_attribute('title', OVERDISCOUNT_REASON)
    normal_row = table.locator('tbody tr').filter(has=page.get_by_text(f'#{unpaid}', exact=True))
    expect(normal_row).to_be_visible()
    expect(normal_row.get_by_text('Cần kiểm tra', exact=True)).to_have_count(0)


def test_s3_manual_scan_resolves_member_before_open(login_ui5, clients, operator):
    fixture, group, codes = setup_mau03({**clients, 'ksk': operator[0]}, db, IDS['doctor2'], IDS['doctor2'])
    member = ok(operator[0].get(fixture['group']))['members'][0]
    page = login_ui5('doctor2')
    page.get_by_role('button', name='Hồ sơ Mẫu 03', exact=True).click()
    page.locator('#mau03-group').select_option(str(fixture['group_id']))
    requests = []
    page.on('request', lambda request: requests.append(request) if request.url.endswith(group + '/open') else None)

    scan = page.get_by_label('Mã người khám', exact=True)
    scan.fill('MA-GIA-LAP-SAI')
    scan.press('Enter')
    expect(page.locator('form[data-mau03-form=scan] + [role=alert]')).to_contain_text('Không tìm thấy mã người khám')
    expect(page.locator('.mau03-identity')).to_have_count(0)
    assert requests == []

    scan.fill(codes[0])
    with page.expect_response(lambda response: response.url.endswith(group + '/open')) as opened:
        scan.press('Enter')
    assert opened.value.ok
    assert [request.post_data_json for request in requests] == [{'member_id': member['member_id']}]
    record = opened.value.json()
    assert (record['member_id'], record['visit_id']) == (member['member_id'], member['visit_id'])
    expect(page.locator('.mau03-identity [data-mau03-allergy]')).to_have_text('Chưa khai thác dị ứng')


def test_s3_doctor_opens_the_group_visit_and_reads_saved_allergy(login_ui5, clients, operator):
    fixture, group, _ = setup_mau03({**clients, 'ksk': operator[0]}, db, IDS['doctor2'], IDS['doctor2'])
    member = ok(operator[0].get(fixture['group']))['members'][0]
    page = login_ui5('doctor2')
    pick(page, 'visit', member['visit_id'])
    page.get_by_role('button', name='Sửa dị ứng', exact=True).click()
    editor = page.locator('#m0-dialog')
    editor.get_by_label('Khai thác dị ứng thuốc').select_option('known')
    editor.get_by_label('Thuốc / phản ứng đã biết').fill('Thuốc giả lập <ghi chú>')
    with page.expect_response(lambda response: response.url.endswith('/allergies')) as changed:
        editor.get_by_role('button', name='Lưu dị ứng thuốc').click()
    assert changed.value.ok and changed.value.request.post_data_json['visit_id'] == member['visit_id']
    settle(page)
    with page.expect_response(lambda response: response.url.endswith(group + '/open')) as opened:
        page.get_by_role('button', name='Mở hồ sơ Mẫu 03', exact=True).click()
    assert opened.value.ok and opened.value.request.post_data_json == {'member_id': member['member_id']}
    assert opened.value.json()['visit_id'] == member['visit_id']
    expect(page.locator('.mau03-identity [data-mau03-allergy]')).to_contain_text('Thuốc giả lập <ghi chú>')
