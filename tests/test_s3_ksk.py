"""S-3 xác định hồ sơ Mẫu 03 theo đoàn, thành viên và đúng lượt khám."""
from app.ksk_import import COLUMNS
from app.ksk_scan_code import scan_code
from .ksk_cases import ok, person, setup_group
from .ksk_mau03_cases import PREFIX, record_url, setup_mau03
from .test_ksk_mau03 import mau03_clients as mau03_clients, sqlite_mau03 as sqlite_mau03


def test_s3_mau03_matches_doctor_allergy_for_the_selected_patient(mau03_clients, sqlite_mau03):
    clients, ids, _ = mau03_clients
    doctor, operator = clients['doctor'], clients['ksk']
    fixture, group, _ = setup_mau03(clients, sqlite_mau03, ids['doctor'], ids['doctor2'])
    target, other = ok(operator.get(fixture['group']))['members']
    member_id, visit_id, patient_id = (target[k] for k in ('member_id', 'visit_id', 'patient_id'))
    assert member_id == target['id']
    roster = ok(doctor.get(f"/api/ksk/k3a/groups/{fixture['group_id']}/progress", params={'stage': 'total'}))
    assert [(row['member_id'], row['visit_id']) for row in roster['members'] if row['id'] == member_id] == [(member_id, visit_id)]

    with sqlite_mau03(True) as c:
        c.execute('INSERT INTO visits(patient_id,doctor_id,created_by,created_at) VALUES(?,?,?,?)',
                  (patient_id, ids['doctor'], ids['reception'], '2020-01-01T08:00:00+00:00'))
        old_visit = c.execute('SELECT last_insert_rowid()').fetchone()[0]
    allergies = f'/api/patients/{patient_id}/allergies'
    old_text = 'Thuốc của lượt cũ giả lập'
    ok(doctor.put(allergies, json={'visit_id': old_visit, 'allergies': old_text}))
    with sqlite_mau03(True) as c:
        c.execute("UPDATE visits SET status='completed' WHERE id=?", (old_visit,))
    old_row = next(row for row in ok(doctor.get('/api/visits', params={'history': 'true'})) if row['id'] == old_visit)
    assert old_row['allergy_state'] == 'co'

    record = ok(doctor.post(group + '/open', json={'member_id': member_id}))
    assert (record['member_id'], record['visit_id']) == (member_id, visit_id)
    queue = ok(doctor.get('/api/doctor/queue'))['visits']
    doctor_row = next(row for row in queue if row['id'] == visit_id)
    assert (doctor_row['allergy_state'], doctor_row['allergy_text']) == ('co', old_text)
    assert (record['allergy_state'], record['allergy_text']) == ('co', old_text)
    other_record = ok(doctor.post(group + '/open', json={'member_id': other['member_id']}))
    assert (other_record['member_id'], other_record['visit_id']) == (other['member_id'], other['visit_id'])
    assert (other_record['allergy_state'], other_record['allergy_text']) == ('chua_khai_thac', None)

    for text, expected in [('KHÔNG   DỊ ỨNG', ('khong', None)),
                           ('Thuốc của lượt đoàn giả lập', ('co', 'Thuốc của lượt đoàn giả lập'))]:
        ok(doctor.put(allergies, json={'visit_id': visit_id, 'allergies': text}))
        current = ok(doctor.get(record_url(record)))
        assert current['visit_id'] == visit_id
        assert (current['allergy_state'], current['allergy_text']) == expected


def test_s3_mau03_open_rejects_member_from_another_group(mau03_clients, sqlite_mau03):
    clients, ids, _ = mau03_clients
    operator = clients['ksk']
    _, group, _ = setup_mau03(clients, sqlite_mau03, ids['doctor'], ids['doctor2'])
    other = setup_group(operator, clients['manager'], ids['doctor'])
    payload = dict(zip(COLUMNS, person(30)))
    added = ok(operator.post(other['group'] + '/members', json=payload), 201)
    member_id = added['member_id']
    assert added['id'] == member_id and added['visit_id'] is None

    response = operator.post(group + '/open', json={'member_id': member_id})
    assert response.status_code == 404
    assert response.json()['detail'] == 'Không tìm thấy thành viên trong đoàn này'
    assert operator.get(f'{PREFIX}/records/{member_id}').status_code == 404

    correct_group = f"{PREFIX}/groups/{other['group_id']}"
    record = ok(operator.post(correct_group + '/open', json={'member_id': member_id}))
    assert (record['member_id'], record['visit_id']) == (member_id, None)
    assert (record['allergy_state'], record['allergy_text']) == ('chua_khai_thac', None)


def test_s3_mau03_open_with_member_and_code_requires_match_in_requested_group(mau03_clients, sqlite_mau03):
    clients, ids, _ = mau03_clients
    operator = clients['ksk']
    fixture, group, _ = setup_mau03(clients, sqlite_mau03, ids['doctor'], ids['doctor2'])
    first, second = ok(operator.get(fixture['group']))['members']
    other = setup_group(operator, clients['manager'], ids['doctor'])
    outside = ok(operator.post(other['group'] + '/members', json=dict(zip(COLUMNS, person(30)))), 201)
    outside_id = outside['member_id']
    outside_code = scan_code(outside_id, None)

    open_url = group + '/open'
    for payload in (
        {'member_id': first['member_id'], 'code': second['patient_code']},
        {'member_id': outside_id, 'code': outside_code},
    ):
        response = operator.post(open_url, json=payload)
        assert response.status_code == 409
        assert response.json()['detail'] == 'Mã người khám và thành viên đã chọn không cùng chỉ một người trong đoàn'
    assert operator.post(open_url, json={'code': outside_code}).status_code == 404
    with sqlite_mau03() as c:
        assert c.execute('SELECT COUNT(*) FROM ksk_m03_records').fetchone()[0] == 0

    record = ok(operator.post(open_url, json={'member_id': first['member_id'], 'code': first['patient_code']}))
    assert (record['member_id'], record['visit_id']) == (first['member_id'], first['visit_id'])
    correct_url = f"{PREFIX}/groups/{other['group_id']}/open"
    record = ok(operator.post(correct_url, json={'member_id': outside_id, 'code': outside_code}))
    assert (record['member_id'], record['visit_id']) == (outside_id, None)
