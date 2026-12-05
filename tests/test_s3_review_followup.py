"""Công nợ cần kiểm tra, nhật ký dị ứng và định danh khi mở Mẫu 03."""
import json

from app import database, main
from app.ksk_scan_code import scan_code
from .ksk_cases import ok
from .ksk_mau03_cases import record_url, setup_mau03
from .s3_dues_cases import OVERDISCOUNT_REASON, overdiscount_visit, seed_dues_visits
from .test_ksk_mau03 import mau03_clients as mau03_clients, sqlite_mau03 as sqlite_mau03
from .test_s2e_settlements import checked, payment
from .test_s3_dues import clients as clients


def test_review_dues_keep_raw_amounts_and_count_only_unsettled_visits(sqlite_mau03, clients):
    paid, equal, unpriced, normal, settled = seed_dues_visits(clients, [100_000] * 5)
    cashier, manager = clients['cashier'], clients['manager']
    checked(cashier.post('/api/payments', json=payment(paid, 10_000)), 201)
    receipt = checked(cashier.post('/api/payments', json=payment(equal, 10_000)), 201)
    cashier_id = checked(cashier.get('/api/me'))['id']
    manager_id = checked(manager.get('/api/me'))['id']
    for vid in (paid, equal, unpriced, settled):
        overdiscount_visit(clients, vid)

    with database.db(True) as c:
        # Mô phỏng khoản hoàn cũ vượt khoản đã thu của lượt.
        c.execute("""INSERT INTO adjustments(visit_id,payment_id,kind,amount,reason,status,
                     proposed_by,reviewed_by,proposed_at,reviewed_at)
                     VALUES(?,?,'refund',35000,'Hoàn cũ giả lập','approved',?,?,?,?)""",
                  (equal, receipt['id'], cashier_id, manager_id, main.NOW(), main.NOW()))
        c.execute('INSERT INTO charges(visit_id,label,amount,created_at) VALUES(?,?,NULL,?)',
                  (unpriced, 'Dịch vụ giả lập chưa giá', main.NOW()))
        # Snapshot hợp lệ có sẵn, trong khi số liệu hiện hành đã lệch.
        c.execute("UPDATE visits SET status='completed' WHERE id=?", (settled,))
        c.execute("""INSERT INTO visit_settlements(visit_id,actor_id,created_at,charged,paid,due,refund_due,kind)
                     VALUES(?,?,?,100000,100000,0,0,'du_thu')""", (settled, cashier_id, main.NOW()))

    rows = checked(manager.get('/api/dues'))
    assert checked(cashier.get('/api/dues')) == rows
    dues = {row['visit_id']: row for row in rows}
    cases = (
        (paid, 10_000, 0), (equal, -25_000, 0), (unpriced, 0, 1), (settled, 0, 0),
    )
    for vid, paid_amount, unpriced_count in cases:
        row = dues[vid]
        assert row['needs_review'] is True
        assert row['review_reason'] == OVERDISCOUNT_REASON
        assert (row['charged'], row['paid'], row['unpriced_count']) == (-25_000, paid_amount, unpriced_count)
        assert (row['due'], row['refund_due']) == (None, None)
    assert not dues[settled]['financial_pending']
    assert {row['visit_id'] for row in rows if row['cashier_waiting']} == {paid, equal, unpriced, normal}
    assert checked(cashier.get('/api/queue-counts'))['cashier'] == 4

    settlement = checked(manager.get(f'/api/visits/{normal}/settlement'))['billing']
    for field in ('charged', 'paid', 'due', 'refund_due', 'unpriced_count'):
        assert dues[normal][field] == settlement[field]
    checked(manager.get(f'/api/visits/{paid}/settlement'), 409, OVERDISCOUNT_REASON)
    checked(cashier.post('/api/payments', json=payment(paid, 1_000)), 409, OVERDISCOUNT_REASON)


def test_allergy_visit_audit_records_actor_and_patient_remains_source(mau03_clients, sqlite_mau03):
    clients, ids, _ = mau03_clients
    doctor, reception = clients['doctor'], clients['reception']
    fixture, group, _ = setup_mau03(clients, sqlite_mau03, ids['doctor'], ids['doctor2'])
    member, other = ok(clients['ksk'].get(fixture['group']))['members']
    patient_id, visit_id = member['patient_id'], member['visit_id']
    url = f'/api/patients/{patient_id}/allergies'
    event_text = 'Dị ứng giả lập do lễ tân ghi theo lượt'
    patient_text = 'Dị ứng giả lập cập nhật trên hồ sơ bệnh nhân'
    assert ok(reception.put(url, json={'visit_id': visit_id, 'allergies': event_text})) == {'allergies': event_text}
    assert ok(reception.put(url, json={'allergies': patient_text})) == {'allergies': patient_text}
    checked(reception.put(url, json={'visit_id': other['visit_id'], 'allergies': 'Sai lượt'}), 422)
    checked(clients['doctor2'].put(url, json={'visit_id': visit_id, 'allergies': 'Bác sĩ khác'}), 403,
            'Không được truy cập hồ sơ chuyên môn này')

    with sqlite_mau03() as c:
        stored = c.execute('SELECT allergies FROM patients WHERE id=?', (patient_id,)).fetchone()[0]
        events = c.execute("""SELECT user_id,object_type,object_id,details FROM audit_log
            WHERE event='visit_allergies_recorded'""").fetchall()
    assert stored == patient_text
    assert [(e['user_id'], e['object_type'], e['object_id'], json.loads(e['details'])) for e in events] == [
        (ids['reception'], 'visit', visit_id, {'allergies': event_text})
    ]
    visit = ok(doctor.get(f'/api/visits/{visit_id}'))
    assert visit['patient_allergies'] == patient_text
    queue = ok(doctor.get('/api/doctor/queue'))['visits']
    queued = next(row for row in queue if row['id'] == visit_id)
    assert (queued['allergy_state'], queued['allergy_text']) == ('co', patient_text)
    record = ok(doctor.post(group + '/open', json={'member_id': member['member_id']}))
    assert (record['allergy_state'], record['allergy_text']) == ('co', patient_text)
    assert ok(doctor.get(record_url(record)))['allergy_text'] == patient_text


def test_mau03_open_checks_both_identifiers_before_creating_record(mau03_clients, sqlite_mau03):
    clients, ids, _ = mau03_clients
    operator = clients['ksk']
    fixture, group, codes = setup_mau03(clients, sqlite_mau03, ids['doctor'], ids['doctor2'])
    first, second = ok(operator.get(fixture['group']))['members']
    first_id, second_id = first['member_id'], second['member_id']
    open_url = group + '/open'
    qualified_other = scan_code(second_id, None)
    for code in (codes[1], qualified_other, 'MA-GIA-LAP-KHONG-TON-TAI'):
        checked(operator.post(open_url, json={'member_id': first_id, 'code': code}), 409,
                'Mã người khám và thành viên đã chọn không cùng chỉ một người trong đoàn')

    with sqlite_mau03(True) as c:
        c.execute('UPDATE ksk_members SET employee_code=? WHERE id=?', (first['patient_code'], second_id))
    checked(operator.post(open_url, json={'member_id': first_id, 'code': first['patient_code']}), 409)
    with sqlite_mau03() as c:
        assert c.execute('SELECT COUNT(*) FROM ksk_m03_records').fetchone()[0] == 0
    assert ok(operator.post(open_url, json={'member_id': first_id, 'code': codes[0].lower()}))['member_id'] == first_id
    assert ok(operator.post(open_url, json={'member_id': second_id, 'code': qualified_other}))['member_id'] == second_id
