"""Bảng công nợ, hàng chờ và hiển thị dị ứng qua LAN HTTPS có CSP."""
from pathlib import Path
import re

from playwright.sync_api import expect
import pytest

from tests.ksk_mau03_cases import setup_mau03
from tests.s3_dues_cases import OVERDISCOUNT_REASON, overdiscount_visit, seed_dues_visits
from tests.test_s2e_settlements import checked, payment

from .browser_helpers import go, no_horizontal_scroll, pick, settle
from .conftest import IDS, db
from .test_ui5_ksk import (login_ui5 as login_ui5, operator as operator, ui5_database as ui5_database,
                           ui5_server as ui5_server)


def test_s3_review_balances_and_cashier_queue(login_ui5, clients):
    flagged, normal = seed_dues_visits(clients, [100_000, 100_000])
    cashier = clients['cashier']
    checked(cashier.post('/api/payments', json=payment(flagged, 10_000)), 201)
    overdiscount_visit(clients, flagged)
    count = checked(cashier.get('/api/queue-counts'))['cashier']
    assert count == 2

    manager_page = go(login_ui5('manager', width=390), 'manager')
    manager_page.locator('[data-tab=report]').click()
    heading = manager_page.get_by_role('heading', name='Công nợ theo lượt', exact=True)
    table = manager_page.locator('section.card').filter(has=heading)
    flagged_row = table.locator('tbody tr').filter(has=manager_page.get_by_text(f'#{flagged}', exact=True))
    cell = flagged_row.locator('td').last
    expect(cell.get_by_text('CHƯA XÁC ĐỊNH', exact=True)).to_be_visible()
    expect(cell.get_by_text('Cần kiểm tra', exact=True)).to_have_attribute('title', OVERDISCOUNT_REASON)
    expect(flagged_row.locator('td').nth(2)).to_have_text('—')
    expect(flagged_row.locator('td').nth(3)).to_have_text('—')
    expect(cell).not_to_have_text(re.compile(r'\d'))
    normal_row = table.locator('tbody tr').filter(has=manager_page.get_by_text(f'#{normal}', exact=True))
    expect(normal_row.locator('td').last).to_have_text('100.000 đ')
    no_horizontal_scroll(manager_page)
    evidence = Path('test_evidence/s3-review')
    evidence.mkdir(parents=True, exist_ok=True)
    scrollbox = table.locator('.management-table-wrap')
    scrollbox.evaluate('(element) => { element.scrollLeft = element.scrollWidth; }')
    bounds = cell.get_by_text('CHƯA XÁC ĐỊNH', exact=True).bounding_box()
    sticky = flagged_row.locator('td').first.bounding_box()
    assert bounds['x'] >= sticky['x'] + sticky['width'], (bounds, sticky)
    table.screenshot(path=str(evidence / 'cong-no-390.png'))

    cash_page = go(login_ui5('cashier'), 'cashier')
    expect(cash_page.get_by_text(f'{count} lượt chờ thu', exact=True)).to_be_visible()
    search = cash_page.locator('#cashier-search')
    search.fill(f'#{flagged}')
    queue = cash_page.locator('#cashier-owing')
    item = queue.locator(f'[data-kind=cash][data-id="{flagged}"]')
    expect(queue.locator('[data-kind=cash]')).to_have_count(1)
    expect(item.get_by_text('Cần kiểm tra', exact=True)).to_be_visible()
    expect(item.get_by_text('CHƯA XÁC ĐỊNH', exact=True)).to_be_visible()
    item.click()
    detail = cash_page.locator(f'[data-queue-detail="{flagged}"]')
    expect(detail.get_by_text(OVERDISCOUNT_REASON, exact=True)).to_be_visible()
    expect(cash_page.locator('[data-form=payment]')).to_have_count(0)
    no_horizontal_scroll(cash_page)
    cash_page.screenshot(path=str(evidence / 'thu-ngan-1366.png'), full_page=True)
    search.fill('')
    pick(cash_page, 'cash', normal)
    expect(cash_page.locator('[data-cashier-total=due]')).to_have_text('100.000 đ')


def test_s3_allergy_display_reads_patient_after_reception_edit(login_ui5, clients, operator):
    fixture, _, _ = setup_mau03({**clients, 'ksk': operator[0]}, db, IDS['doctor2'], IDS['doctor2'])
    member = checked(operator[0].get(fixture['group']))['members'][0]
    url = f"/api/patients/{member['patient_id']}/allergies"
    checked(clients['reception'].put(url, json={
        'visit_id': member['visit_id'], 'allergies': 'Dị ứng cũ trong nhật ký giả lập',
    }))
    current = 'Dị ứng đang lưu <giả lập>'
    checked(clients['reception'].put(url, json={'allergies': current}))

    page = login_ui5('doctor2')
    pick(page, 'visit', member['visit_id'])
    expect(page.locator('.queue-allergy-detail')).to_contain_text(current)
    page.get_by_role('button', name='Mở hồ sơ Mẫu 03', exact=True).click()
    expect(page.locator('.mau03-identity [data-mau03-allergy]')).to_contain_text(current)
    settle(page)


@pytest.mark.parametrize('width', [1366, 390])
def test_s3_financial_settlements_show_review_without_fetching_detail(login_ui5, clients, width):
    flagged, normal = seed_dues_visits(clients, [100_000, 100_000])
    overdiscount_visit(clients, flagged)
    with db(True) as c:
        c.execute("UPDATE visits SET status='completed' WHERE id IN (?,?)", (flagged, normal))

    page = go(login_ui5('admin', width=width), 'financial-settlements')
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    pick(page, 'financial-visit', flagged)
    expect(page.get_by_text('CHƯA XÁC ĐỊNH', exact=True)).to_have_count(2)
    expect(page.get_by_text(OVERDISCOUNT_REASON, exact=True)).to_be_visible()
    expect(page.locator('[data-s2e-settlement]')).to_have_count(0)
    no_horizontal_scroll(page)

    pick(page, 'financial-visit', normal)
    expect(page.get_by_role('button', name='Duyệt miễn thu')).to_be_enabled()
    assert any(url.endswith(f'/api/visits/{normal}/settlement') for url in requests)
    pick(page, 'financial-visit', flagged)
    expect(page.get_by_text(OVERDISCOUNT_REASON, exact=True)).to_be_visible()
    expect(page.locator('[data-s2e-settlement]')).to_have_count(0)
    assert not any(f'/api/visits/{flagged}/settlement' in url for url in requests)
