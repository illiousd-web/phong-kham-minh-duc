"""K3b checks shared by the SQLite and PostgreSQL API suites."""
from datetime import date, timedelta
from io import BytesIO
import json
from secrets import token_hex

from openpyxl import load_workbook
import pytest

from app.ksk_billing_migration import TABLES, migrate_billing
from app.ksk_import import COLUMNS
from tests.ksk_cases import id_of, ok, person, upload, workbook
from tests.ksk_k3a_cases import prepare


def prepare_bill(clients, db, ids, password, *, location='=1+1'):
    fixture, k3a, _, people = prepare(clients, db, ids['doctor'], ids['doctor2'], password,
                                      number=3, signed=2, packages=('Cơ bản', 'Nâng cao', 'Nâng cao'),
                                      location=location)
    contract_id = int(fixture['contract'].rsplit('/', 1)[1])
    return fixture, k3a, people, f'/api/ksk-billing/contracts/{contract_id}'


def hand_over(operator, k3a, day):
    result = ok(operator.post(k3a + '/delivery',
                json={'returned_on': day, 'method': 'company', 'recipient': 'Đầu mối giả lập', 'notes': ''}))
    assert result['delivered'] == 2


def transfer(amount, code=None):
    return {'amount': amount, 'transaction_code': code or 'CK-' + token_hex(8), 'request_key': token_hex(16)}


def check_settlement_and_payments(clients, db, ids, password, *, postgres=False):
    fixture, k3a, people, path = prepare_bill(clients, db, ids, password)
    today, group, contract = (fixture[key] for key in ('today', 'group', 'contract'))
    manager, operator, cashier, reception = (clients[key] for key in ('manager', 'ksk', 'cashier', 'reception'))
    params = {'date_from': today, 'date_to': today}
    daily = '/api/reports/manual-prices?day=' + date.fromisoformat(today).strftime('%d/%m/%Y')
    revenue, ledger = '/api/reports/revenue', '/api/reports/cashier'
    valid_input = transfer(275_000)
    reason = 'Đã đối chiếu chứng từ ngân hàng'
    denied = [
        ('GET', path, None), ('GET', path + '/export', None),
        ('POST', path + '/close', None), ('POST', path + '/reopen', {'reason': reason}),
        ('POST', path + '/receipts', valid_input), ('POST', path + '/receipts/1/void', {'reason': reason}),
        ('GET', contract, None), ('GET', revenue, None), ('GET', revenue + '/export', None),
        ('GET', ledger, None), ('GET', ledger + '/export', None), ('GET', daily, None),
    ]
    for role in ('reception', 'doctor'):
        for method, endpoint, body in denied:
            response = clients[role].request(method, endpoint, json=body)
            assert response.status_code == 403, (role, endpoint, response.text)
    for role in ('cashier', 'ksk', 'admin'):
        user = clients[role]
        assert user.get(path).status_code == 403
        assert user.post(path + '/close').status_code == 403
        assert user.post(path + '/reopen', json={'reason': reason}).status_code == 403
        assert user.post(path + '/receipts', json=valid_input).status_code == 403

    patient = id_of(reception.post('/api/patients', json={'full_name': 'Thu tại quầy giả lập', 'sex': 'Nam',
                                                        'date_of_birth': '1980-01-01', 'phone': '0900000011'}))
    visit = id_of(reception.post('/api/visits', json={'patient_id': patient, 'doctor_id': ids['doctor'],
                                                     'service_id': fixture['services'][0]}))
    id_of(cashier.post('/api/payments', json={'visit_id': visit, 'amount': 10_000, 'method': 'cash',
                                             'idempotency_key': token_hex(16)}))
    admitted_visit = ok(operator.get(group))['members'][0]['visit_id']
    extra = ok(clients['doctor'].post('/api/orders', json={
        'visit_id': admitted_visit, 'service_id': fixture['services'][2], 'category': 'lab',
        'request_key': token_hex(16),
    }), 201)
    assert extra['charge_amount'] == 23_000
    assert ok(cashier.get(f'/api/charges/{admitted_visit}'))[0]['amount'] == 23_000
    base_revenue = ok(manager.get(revenue, params=params))
    base_ledger = ok(manager.get(ledger, params=params))
    base_daily = ok(manager.get(daily))
    base_overview = ok(manager.get('/api/overview'))
    assert base_daily['ksk_transfer'] == {'count': 0, 'total': 0}
    assert next(r['amount'] for r in base_ledger['by_method'] if r['method'] == 'cash') >= 10_000
    bill = ok(manager.get(path))
    assert not bill['closed'] and not bill['can_close']
    assert (bill['amount'], bill['paid'], bill['due'], bill['admitted'], bill['absent']) == (850_000, 0, 850_000, 2, 1)
    assert {r['package_name']: (r['unit_price'], r['admitted'], r['absent'], r['amount']) for r in bill['rows']} == {
        'Cơ bản': (350_000, 1, 0, 350_000), 'Nâng cao': (500_000, 1, 1, 500_000)}
    assert manager.get(path + '/export').status_code == 409
    assert manager.post(path + '/close').status_code == 409
    assert manager.post(path + '/receipts', json=valid_input).status_code == 409
    hand_over(operator, k3a, today)
    assert ok(manager.post(path + '/close')) == {'closed': True}
    assert ok(manager.post(path + '/close')) == {'closed': True}
    assert ok(manager.get(path))['closed']
    waiting = people[-1]
    assert operator.put(f"{k3a}/members/{waiting['id']}/absence", json={'absent': False}).status_code == 409
    assert operator.post(group + '/admit', json={'member_ids': [waiting['id']]}).status_code == 409
    assert operator.post(group + '/admit', json={}).status_code == 409
    assert operator.post(group + '/members', json=dict(zip(COLUMNS, person(50)))).status_code == 409
    assert operator.post(contract + '/groups', json={'exam_date': today, 'doctor_id': ids['doctor']}).status_code == 409
    assert operator.put(f"{contract}/packages/{fixture['packages'][0]}", json={
        'name': 'Cơ bản', 'price': 1, 'services': [{'service_id': fixture['services'][0]}]}).status_code == 409
    roster = workbook([person(51)])
    preview = ok(upload(operator, group, roster))
    assert upload(operator, group, roster, preview['preview_id']).status_code == 409

    for value in (0, -1, 1.5, 220_000.0, '500', True, 10**15):
        assert manager.post(path + '/receipts', json={**valid_input, 'amount': value}).status_code == 422
    assert manager.post(path + '/receipts', json={**valid_input, 'amount': 850_001}).status_code == 409
    receipt_id = id_of(manager.post(path + '/receipts', json=valid_input))
    assert ok(manager.post(path + '/receipts', json=valid_input), 201) == {'id': receipt_id, 'status': 'already_recorded'}
    assert manager.post(path + '/receipts', json={**valid_input, 'amount': 1}).status_code == 409
    assert manager.post(path + '/receipts', json=transfer(1, ' ' + valid_input['transaction_code'].lower() + ' ')).status_code == 409
    assert manager.post(path + '/reopen', json={'reason': reason}).status_code == 409
    bill = ok(manager.get(path))
    assert bill['paid'] == 275_000 and bill['due'] == 575_000 and len(bill['receipts']) == 1
    assert ok(manager.get(contract))['debt'] == 575_000
    receipt = bill['receipts'][0]
    assert (receipt['id'], receipt['payment_status'], receipt['source'], receipt['amount']) == (
        receipt_id, 'paid', 'transfer', 275_000)

    current = ok(manager.get(revenue, params=params))
    totals, before = current['totals'], base_revenue['totals']
    assert totals['revenue'] == before['revenue'] and totals['gross'] == before['gross']
    assert totals['ksk'] == before['ksk'] and totals['ksk_transfer'] == 275_000
    assert totals['paid'] == before['paid'] + 275_000 and totals['payments'] == before['payments'] + 275_000
    assert totals['outstanding'] == before['outstanding'] - 275_000
    assert current['unpaid_visits'] == base_revenue['unpaid_visits']
    assert sum(row['ksk_transfer'] for row in current['rows']) == 275_000
    yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    assert 'ksk_transfer' not in ok(manager.get(revenue, params={'date_from': yesterday, 'date_to': yesterday}))['totals']
    current_ledger = ok(manager.get(ledger, params=params))
    assert current_ledger['total'] == base_ledger['total'] + 275_000
    assert current_ledger['by_method'] == base_ledger['by_method']
    assert current_ledger['by_cashier'] == base_ledger['by_cashier']
    assert current_ledger['ksk_rows'][0]['id'] == receipt_id
    assert current_ledger['rows'] == base_ledger['rows']
    current_daily = ok(manager.get(daily))
    assert current_daily['ksk_transfer'] == {'count': 1, 'total': 275_000}
    assert current_daily['payments'] == base_daily['payments']
    assert ok(manager.get('/api/overview')) == base_overview

    response = manager.get(path + '/export')
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    with BytesIO(response.content) as content:
        xlsx = load_workbook(content, data_only=False)
        rows = list(xlsx['Theo đoàn và gói'].values)[5:]
        assert rows[0][1] == '=1+1' and xlsx['Theo đoàn và gói']['B6'].data_type == 's'
        assert rows[-1][6] == sum(row[6] for row in rows[:-1]) == bill['amount']
        assert list(xlsx['Tổng tiền'].values)[5:] == [
            ('Phải thu', bill['amount']), ('Đã thu', bill['paid']), ('Còn phải thu', bill['due'])]
        xlsx.close()
    for report, sheet_name, label, expected in (
            (revenue, 'Tổng kỳ', 'KSK chuyển khoản', 275_000),
            (ledger, 'Tổng thu', 'Tổng tiền thu', current_ledger['total'])):
        response = manager.get(report + '/export', params=params)
        assert response.status_code == 200
        with BytesIO(response.content) as content:
            xlsx = load_workbook(content, data_only=False)
            rows = list(xlsx[sheet_name].values)
            actual = dict(rows[2:])[label] if report == ledger else dict(zip(rows[-2], rows[-1]))[label]
            assert actual == expected
            xlsx.close()

    void = f'{path}/receipts/{receipt_id}/void'
    for role in ('reception', 'doctor', 'cashier', 'ksk', 'admin'):
        assert clients[role].post(void, json={'reason': reason}).status_code == 403
    assert manager.post(void, json={'reason': '  '}).status_code == 422
    assert manager.post(path + '/reopen', json={'reason': '  '}).status_code == 422
    assert manager.patch(f'{path}/receipts/{receipt_id}', json={'amount': 99}).status_code == 404
    assert manager.delete(f'{path}/receipts/{receipt_id}').status_code == 404
    assert ok(manager.post(void, json={'reason': reason})) == {'id': receipt_id, 'status': 'voided'}
    assert manager.post(void, json={'reason': reason}).status_code == 409
    assert manager.post(path + '/receipts', json=transfer(1, valid_input['transaction_code'])).status_code == 409
    after_void = ok(manager.get(path))
    retry = manager.post(path + '/receipts', json=valid_input)
    assert retry.status_code == 409
    assert retry.json()['detail'] == 'Phiếu chuyển khoản đã hủy'
    after = ok(manager.get(path))
    assert after == after_void
    assert after['receipts'][0]['id'] == receipt_id
    assert after['paid'] == 0 and after['due'] == 850_000
    assert {key: after['receipts'][0][key] for key in ('id', 'amount', 'transaction_code', 'payment_status', 'recorded_at')} == {
        key: receipt[key] for key in ('id', 'amount', 'transaction_code', 'payment_status', 'recorded_at')}
    assert after['receipts'][0]['void_reason'] == reason
    assert ok(manager.get(revenue, params=params)) == base_revenue
    assert ok(manager.get(ledger, params=params)) == base_ledger
    assert ok(manager.get(daily)) == base_daily
    assert ok(manager.post(path + '/reopen', json={'reason': reason})) == {'closed': False}
    assert not ok(operator.put(f"{k3a}/members/{waiting['id']}/absence", json={'absent': False}))['absent']
    assert ok(operator.post(group + '/admit', json={'member_ids': [waiting['id']]}))['admitted'] == 1
    contract_id = int(contract.rsplit('/', 1)[1])
    with db(True) as c:
        selected = c.execute("""SELECT event,user_id,details FROM audit_log WHERE
            (object_type='ksk_contract' AND object_id=? AND event IN ('ksk_billing_closed','ksk_billing_reopened')) OR
            (object_type='ksk_transfer_receipt' AND object_id=?) ORDER BY id""", (contract_id, receipt_id)).fetchall()
        assert [row['event'] for row in selected] == [
            'ksk_billing_closed', 'ksk_transfer_recorded', 'ksk_transfer_voided', 'ksk_billing_reopened']
        assert all(row['user_id'] == ids['manager'] for row in selected)
        assert all(json.loads(row['details'])['reason'] == reason for row in selected[-2:])
        with pytest.raises(ValueError, match='đã có dữ liệu'):
            migrate_billing(c, postgres=postgres, down=True)
        assert c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0] == 26
        assert c.execute('SELECT amount FROM ksk_transfer_receipts WHERE id=?', (receipt_id,)).fetchone()[0] == 275_000
    return receipt_id


def check_empty_migration(c, snapshot, *, postgres=False):
    from app.ksk_k3a_migration import migrate_k3a

    current = snapshot()
    assert c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0] == 26
    with pytest.raises(ValueError, match='026'):
        migrate_k3a(c, down=True)
    migrate_billing(c, postgres=postgres, down=True)
    migrate_billing(c, postgres=postgres, down=True)
    assert c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0] == 25
    assert not any(table in str(snapshot()) for table in TABLES)
    migrate_billing(c, postgres=postgres)
    migrate_billing(c, postgres=postgres)
    assert snapshot() == current
    assert c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0] == 26
