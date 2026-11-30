import json
"""Shared SQLite and PostgreSQL contract and reception checks with synthetic data."""
from datetime import datetime
from io import BytesIO
import secrets
from time import perf_counter

from openpyxl import load_workbook

from app.ksk_import import MIME, template_bytes
from app.labels import VN_TZ


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def id_of(response):
    return ok(response, 201)['id']


def synthetic_doc():
    return f'0000{secrets.randbelow(99_999_999):08d}'


def staff_payload():
    return {'username': 'ksk_' + secrets.token_hex(5), 'full_name': 'Nhân viên khám đoàn giả lập',
            'password': secrets.token_urlsafe(24), 'roles': ['ksk']}


def setup_group(operator, manager, doctor_id, *, location='Tại doanh nghiệp'):
    tag = secrets.token_hex(5)
    company = id_of(operator.post('/api/ksk/companies', json={
        'name': 'Công ty giả lập ' + tag, 'tax_code': f'00{secrets.randbelow(99_999_999):08d}',
        'address': 'Địa chỉ nội bộ giả lập', 'contact': 'Người liên hệ giả lập', 'phone': '0900000000',
    }))
    today = datetime.now(VN_TZ).date().isoformat()
    payload = {'number': 'HD-' + tag, 'company_id': company, 'valid_from': '2020-01-01',
               'valid_to': '2100-12-31', 'expected_people': 300, 'payment_terms': 'Chuyển khoản theo hợp đồng'}
    contract_id = id_of(operator.post('/api/ksk/contracts', json=payload))
    path = f'/api/ksk/contracts/{contract_id}'
    assert operator.post('/api/ksk/contracts', json=payload).status_code == 409
    assert operator.post(path + '/status', json={'status': 'active'}).status_code == 409

    def service(label, price):
        return id_of(manager.post('/api/catalog/services', json={
            'name': label + ' ' + tag, 'price': price, 'category': 'lab',
        }))

    general, women, extra = service('Xét nghiệm gói giả lập', 100_000), service('Dịch vụ nữ giả lập', 180_000),         service('Xét nghiệm phát sinh giả lập', 23_000)
    rule = [{'service_id': general}, {'service_id': women, 'sex': 'Nữ', 'min_age': 18, 'max_age': 60}]
    standard = id_of(operator.post(path + '/packages', json={'name': 'Cơ bản', 'price': 350_000, 'services': rule}))
    vip = id_of(operator.post(path + '/packages', json={'name': 'Nâng cao', 'price': 500_000, 'services': rule}))
    group_id = id_of(operator.post(path + '/groups', json={'exam_date': today, 'doctor_id': doctor_id, 'location': location}))
    group_path = f'/api/ksk/groups/{group_id}'
    assert ok(operator.get(group_path))['location'] == location
    assert ok(operator.post(path + '/status', json={'status': 'active'})) == {'status': 'active'}
    assert operator.put(path, json=payload).status_code == 409
    assert operator.put(f'{path}/packages/{standard}', json={'name': 'Cơ bản', 'price': 1, 'services': rule}).status_code == 409
    return {'contract': path, 'group': group_path, 'group_id': group_id, 'packages': (standard, vip),
            'services': (general, women, extra), 'today': today, 'doctor_id': doctor_id}


def workbook(rows, template=None):
    book = load_workbook(BytesIO(template or template_bytes()))
    for row in rows:
        book.active.append(row)
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    return buffer.getvalue()


def upload(operator, group, content, preview_id=None):
    headers = {'X-File-Name': 'Danh sach gia lap.xlsx'}
    action = 'preview'
    if preview_id is not None:
        headers['X-Preview-Id'] = preview_id
        action = 'confirm'
    return operator.post(group + '/import/' + action, headers=headers, content=content)


def person(i=0, doc=None, *, package='Cơ bản', sex='Nam', born='01/01/1980'):
    return (f'Người khám đoàn giả lập {i:04d}', born, sex, doc or synthetic_doc(), '0900000011',
            f'NV{i:04d}', 'Bộ phận giả lập', package)


def check_ksk(clients, db, doctor_id):
    from app.domain import invoice
    from app.s2e_reports import cashier_report, revenue_report

    operator, manager = clients['ksk'], clients['manager']
    doctor, other_doctor = clients['doctor'], clients['doctor2']
    cashier, reception = clients['cashier'], clients['reception']
    fixture = setup_group(operator, manager, doctor_id)
    contract, group, today = fixture['contract'], fixture['group'], fixture['today']
    template = operator.get('/api/ksk/import/template')
    assert template.status_code == 200 and template.headers['content-type'] == MIME

    for role in ('reception', 'doctor', 'doctor2', 'cashier', 'technician'):
        user = clients[role]
        for endpoint in ('/api/ksk', contract, group, '/api/ksk/import/template'):
            response = user.get(endpoint)
            assert response.status_code == 403 and '350000' not in response.text
        assert user.post(group + '/admit', json={}).status_code == 403
    assert ok(clients['admin'].get(contract))['packages'][0]['price'] == 350_000
    assert ok(manager.get(contract))['debt'] == 0

    old_doc = synthetic_doc()
    before = {'full_name': 'Họ tên cũ giả lập', 'date_of_birth': '1980-01-01', 'sex': 'Nữ',
              'phone': '0900000033', 'document_type': 'identity', 'document_number': old_doc}
    old_id = id_of(reception.post('/api/patients', json=before))
    standalone = id_of(reception.post('/api/visits', json={
        'patient_id': old_id, 'doctor_id': doctor_id, 'service_id': fixture['services'][0],
    }))
    id_of(cashier.post('/api/payments', json={'visit_id': standalone, 'amount': 10_000, 'method': 'cash',
                                             'idempotency_key': secrets.token_hex(10)}))
    with db() as c:
        old_report = revenue_report(c, today, today)
        old_cash = cashier_report(c, today, today)
        old_bill = invoice(c, standalone)

    rows = [person(0, old_doc, sex='Nữ'), person(1, old_doc), person(2, package='Nâng cao', sex='Nữ', born='01/01/2015')]
    base_doc = f'000{secrets.randbelow(999_999):06d}'
    rows += [person(i, base_doc + f'{i:03d}') for i in range(3, 301)]
    invalid = workbook([*rows, person(302, package='Không có gói')], template.content)
    rejected = ok(upload(operator, group, invalid))
    assert rejected['counts'] == {'THÊM': 300, 'TRÙNG': 1, 'LỖI': 1}
    assert not rejected['can_confirm']
    assert rejected['rows'][-1]['reasons'] == ['Tên gói không có trong hợp đồng']
    assert upload(operator, group, invalid, rejected['preview_id']).status_code == 422
    assert ok(operator.get(group))['members'] == []

    content = workbook(rows, template.content)
    preview = ok(upload(operator, group, content))
    assert preview['can_confirm'] and preview['counts'] == {'THÊM': 300, 'TRÙNG': 1, 'LỖI': 0}
    assert preview['rows'][0]['patient_id'] == old_id
    assert set(preview['rows'][0]['differences']) == {'full_name', 'phone'}
    assert upload(operator, group, content, 'nham-ma-xem-truoc').status_code == 409
    assert ok(upload(operator, group, content, preview['preview_id'])) == {'added': 300, 'duplicates': 1}
    assert upload(operator, group, content, preview['preview_id']).status_code == 409
    assert ok(upload(operator, group, content))['counts'] == {'THÊM': 0, 'TRÙNG': 301, 'LỖI': 0}

    member = dict(zip(('full_name', 'date_of_birth', 'sex', 'document_number', 'phone',
                       'employee_code', 'department', 'package_name'), person(500)))
    member_id = id_of(operator.post(group + '/members', json=member))
    assert operator.post(group + '/members', json=member).status_code == 409
    assert ok(operator.delete(f'{group}/members/{member_id}')) == {'id': member_id}
    # Rà #81: mọi thay đổi danh sách đoàn đều có nhật ký, ghi cùng giao dịch với thao tác.
    with db() as c:
        events = [(r[0], json.loads(r[1])) for r in c.execute(
            "SELECT event,details FROM audit_log WHERE object_type='ksk_member' AND object_id=? ORDER BY id",
            (member_id,))]
        assert [e for e, _ in events] == ['ksk_member_added', 'ksk_member_removed']
        assert events[0][1]['source'] == 'tay'
        assert events[1][1]['source'] == 'tay'
        excel = [json.loads(r[0]) for r in c.execute(
            "SELECT details FROM audit_log WHERE event='ksk_member_added' AND object_type='ksk_member'")]
        assert sum(1 for d in excel if d['source'] == 'excel' and d['preview_id'] == preview['preview_id']) == 300
    assert operator.post(group + '/admit', json={'member_ids': [member_id]}).status_code == 422

    started = perf_counter()
    admitted = ok(operator.post(group + '/admit', json={}))
    seconds = perf_counter() - started
    print(f'K1 tiếp nhận 300 người qua API: {seconds:.3f} giây')
    assert admitted['admitted'] == len(set(admitted['visit_ids'])) == 300
    assert admitted['already_admitted'] == 0
    assert ok(operator.post(group + '/admit', json={})) == {'admitted': 0, 'already_admitted': 300, 'visit_ids': []}
    roster = ok(operator.get(group))['members']
    assert roster[0]['patient_id'] == old_id
    assert roster[0]['differences']['phone']['profile'] == before['phone']
    assert operator.delete(f"{group}/members/{roster[0]['id']}").status_code == 409
    assert len({m['patient_id'] for m in roster}) == 300
    billable = 299 * 350_000 + 500_000
    assert ok(operator.get(contract))['debt'] == billable
    verified = ok(reception.get(f'/api/patients/{old_id}'))
    assert {field: verified[field] for field in before} == before

    all_ids = set(admitted['visit_ids'])
    vid, younger = admitted['visit_ids'][:2]
    assert not all_ids.intersection(x['visit_id'] for x in ok(cashier.get('/api/dues')))
    assert ok(cashier.get(f'/api/charges/{vid}')) == []
    assert other_doctor.get(f'/api/visits/{vid}').status_code == 403
    assert ok(other_doctor.get('/api/orders', params={'visit_id': vid})) == []
    general, women, extra = fixture['services']
    orders = ok(doctor.get('/api/orders', params={'visit_id': vid}))
    assert {o['service_id'] for o in orders} == {general, women}
    assert {o['service_id'] for o in ok(doctor.get('/api/orders', params={'visit_id': younger}))} == {general}
    assert ok(doctor.post(f"/api/orders/{orders[0]['id']}/authorize"))['status'] == 'already_authorized'
    assert ok(cashier.get(f'/api/charges/{vid}')) == []

    with db() as c:
        assert invoice(c, vid)['known_due'] == 0
        assert invoice(c, vid)['unpriced_count'] == 0
        assert invoice(c, standalone) == old_bill
        current = revenue_report(c, today, today)
        assert current['totals']['ksk'] - old_report['totals'].get('ksk', 0) == billable
        assert current['totals']['revenue'] - old_report['totals']['revenue'] == billable
        assert current['totals']['outstanding'] - old_report['totals']['outstanding'] == billable
        assert current['unpaid_visits'] == old_report['unpaid_visits']
        assert cashier_report(c, today, today) == old_cash
        assert not c.execute('SELECT 1 FROM ksk_orders k JOIN charge_sources s ON s.source_id=k.order_id '
                             "WHERE s.source_type='order' LIMIT 1").fetchone()
        assert [r[0] for r in c.execute("SELECT event FROM audit_log WHERE object_type='ksk_group' "
                                         'AND object_id=? ORDER BY id', (fixture['group_id'],))] == [
            'ksk_roster_imported', 'ksk_admitted']
    report = manager.get('/api/reports/revenue/export', params={'date_from': today, 'date_to': today})
    book = load_workbook(BytesIO(report.content))
    assert any(cell.value == 'Gói KSK doanh nghiệp' for cells in book['Doanh thu'].rows for cell in cells)
    book.close()

    ordered = ok(doctor.post('/api/orders', json={'visit_id': vid, 'service_id': extra, 'category': 'lab',
                                                  'request_key': secrets.token_hex(12)}), 201)
    assert ordered['charge_amount'] == 23_000
    assert {x['visit_id'] for x in ok(cashier.get('/api/dues'))} & all_ids == {vid}
    assert ok(cashier.get(f'/api/charges/{vid}'))[0]['amount'] == 23_000
    assert ok(manager.get(contract))['debt'] == billable

    # Use the existing end-to-end clinical steps before financial closure.
    for order in ok(doctor.get('/api/orders', params={'visit_id': younger})):
        ok(clients['technician'].put(f"/api/orders/{order['id']}/result",
                                     json={'result_text': 'Kết luận: giả lập', 'version': 0}))
        ok(doctor.post(f"/api/orders/{order['id']}/approve"))
    ok(doctor.put(f'/api/visits/{younger}/clinical', json={'version': 0, 'diagnosis': 'Khám giả lập'}))
    ok(doctor.post(f'/api/visits/{younger}/complete', json={'version': 1}))
    assert ok(cashier.post(f'/api/visits/{younger}/settle'))['kind'] == 'du_thu'
    assert ok(operator.post(contract + '/status', json={'status': 'done'})) == {'status': 'done'}
    assert ok(operator.post(contract + '/status', json={'status': 'liquidated'})) == {'status': 'liquidated'}
    assert ok(operator.get(contract))['debt'] == billable
