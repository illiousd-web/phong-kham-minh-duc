from io import BytesIO
import json

from openpyxl import Workbook

from app.drug_key_migration import APPLIED, BACKUP, SEPARATOR, health, migrate_drug_keys
from app.m6_import import HEADERS
from scripts import install_health


def rows(db):
    with db() as c:
        return [dict(row) for row in c.execute('SELECT * FROM drugs ORDER BY id')]


def normalize(db):
    with db(True) as c:
        return migrate_drug_keys(c)


def status(db, *, duplicate_groups, stale_rows):
    with db() as c:
        counts = health(c)
    assert counts == {'duplicate_groups': duplicate_groups, 'stale_rows': stale_rows}
    facts = {'drug_keys': counts}
    row, = [row for row in install_health.evaluate(facts) if row['muc'] == 'Khóa danh mục thuốc']
    assert row['dat'] is not bool(duplicate_groups or stale_rows)
    assert 'Thuốc Riêng' not in row['chi_tiet']
    if duplicate_groups:
        assert f'{duplicate_groups} nhóm trùng' in row['chi_tiet']
        assert 'Gộp bằng chức năng gộp thuốc rồi chạy normalize-drug-keys' in row['chi_tiet']
    if stale_rows:
        assert f'{stale_rows} dòng lệch' in row['chi_tiet']
        assert 'Chạy normalize-drug-keys' in row['chi_tiet']


def upload(client, name, strength):
    book = Workbook()
    sheet = book.active
    sheet.title = 'DanhMucThuoc'
    sheet.append(HEADERS)
    sheet.append([1, name, 'Hoạt chất mẫu', strength, 'Viên', 'Uống', 'viên', '', '', ''])
    buf = BytesIO()
    book.save(buf)
    response = client.post('/api/drugs/import', data={'preview': 'false'},
                           files={'file': ('gia-lap.xlsx', buf.getvalue())})
    assert response.status_code == 200, response.text
    return response.json()


def add_drug(c, name, name_key, review_status='unreviewed', merged_into=None):
    c.execute("""INSERT INTO drugs(name,name_key,strength,strength_key,ingredient,ingredient_key,
        dosage_form,route,unit,review_status,merged_into)
        VALUES(?,?,'5 mg','5 mg','Hoạt chất mẫu','hoat chat mau','Viên','Uống','viên',?,?)""",
              (name, name_key, review_status, merged_into))
    return c.execute('SELECT last_insert_rowid()').fetchone()[0]


def review(client, row, **changes):
    payload = {key: row[key] for key in (
        'name', 'ingredient', 'brand_name', 'strength', 'dosage_form', 'route', 'unit',
        'registration_number', 'national_code', 'manufacturer', 'notes', 'controlled_type', 'review_status')}
    result = client.put(f'/api/drugs/{row["id"]}', json={**payload, **changes})
    assert result.status_code == 200, result.text


def check_catalog(db, clients, doctor_id, upgrade):
    admin, doctor = clients['admin'], clients['doctor']
    with db(True) as c:
        c.execute("INSERT INTO service_catalog(name,price) VALUES('Khám thử danh mục',100000)")
        service = c.execute('SELECT last_insert_rowid()').fetchone()[0]
        first = add_drug(c, 'Thuốc Riêng A\u200bB', 'tay1')
        second = add_drug(c, 'Thuốc Riêng AB', 'tay2')
        untouched = add_drug(c, 'Thuốc thường', 'thuoc thuong')
        other = add_drug(c, 'Thuốc Lạ\u00a0X\u200bY', 'thuoc la\u00a0x\u200by')
        alias = add_drug(c, 'Thuốc Lạ XY', 'thuoc la xy', 'inactive', other)
        retired = add_drug(c, 'Thuốc Lạ XY', 'tay3', 'inactive')
    original = {row['id']: row for row in rows(db)}
    status(db, duplicate_groups=1, stale_rows=1)
    upgrade()
    current = {row['id']: row for row in rows(db)}
    for did in (first, second, untouched):
        assert current[did] == original[did]
    for did in (alias, retired):
        assert current[did] == dict(original[did], name_key=f'thuoc la xy{SEPARATOR}{did}')
    assert current[other] == dict(original[other], name_key='thuoc la xy')
    status(db, duplicate_groups=1, stale_rows=0)
    with db() as c:
        backup = c.execute('SELECT details FROM audit_log WHERE event=? AND object_id=?', (BACKUP, other)).fetchone()
        assert json.loads(backup[0])['old'][0] == 'thuoc la\u00a0x\u200by'
        summary, = c.execute('SELECT details,created_at FROM audit_log WHERE event=?', (APPLIED,)).fetchall()
        assert summary[1] and json.loads(summary[0])['skipped'] == 2
        assert json.loads(summary[0])['changed'] == 3
    assert normalize(db)['changed'] == normalize(db)['changed'] == 0
    with db() as c:
        assert c.execute('SELECT count(*) FROM audit_log WHERE event=?', (APPLIED,)).fetchone()[0] == 1
    assert [row['id'] for row in admin.get('/api/drugs', params={'q': 'Thuốc Lạ XY'}).json()] == [other]
    assert upload(admin, 'Thuốc Lạ XY', '5 mg') == {'added': 0, 'updated': 1, 'skipped': 0}
    assert upload(admin, 'Thuốc Riêng AB', '5 mg') == {'added': 0, 'updated': 0, 'skipped': 1}

    reception = clients['reception']
    patient = reception.post('/api/patients', json={
        'full_name': 'Bệnh nhân giả lập', 'date_of_birth': '1990-01-01', 'sex': 'Nữ', 'phone': '0900000000'})
    assert patient.status_code == 201, patient.text
    visit = reception.post('/api/visits', json={
        'patient_id': patient.json()['id'], 'doctor_id': doctor_id, 'service_id': service})
    assert visit.status_code == 201, visit.text
    body = {'visit_id': visit.json()['id'], 'items': [
        {'name': 'Thuốc Riêng AB', 'strength': '5 mg', 'ingredient': 'Hoạt chất mẫu', 'route': 'Uống', 'unit': 'viên'}]}
    response = doctor.post('/api/clinical-prescriptions', json=body)
    assert response.status_code == 409 and 'trùng khóa thuốc' in response.json()['detail']
    assert len(rows(db)) == 6
    available = doctor.post('/api/clinical-prescriptions', json={**body, 'items': [
        {**body['items'][0], 'name': 'Thuốc Lạ XY'}]})
    assert available.status_code == 201, available.text
    with db() as c:
        assert c.execute('SELECT drug_id FROM clinical_prescription_items WHERE prescription_id=?',
                         (available.json()['id'],)).fetchone()[0] == other

    response = admin.post(f'/api/drugs/{first}/merge', json={'keep_id': second})
    assert response.status_code == 200, response.text
    assert normalize(db)['changed'] == 0
    status(db, duplicate_groups=0, stale_rows=0)
    result = doctor.post('/api/clinical-prescriptions', json=body)
    assert result.status_code == 201, result.text
    with db() as c:
        assert c.execute('SELECT drug_id FROM clinical_prescription_items WHERE prescription_id=?',
                         (result.json()['id'],)).fetchone()[0] == second
    current = {row['id']: row for row in rows(db)}
    assert current[first]['name_key'] == f'thuoc rieng ab{SEPARATOR}{first}'
    assert current[second]['name_key'] == 'thuoc rieng ab'

    # Reactivation must remove the suffix when the retired row gets its own name.
    review(admin, current[retired], name='Thuốc tái\u200b dùng', review_status='reviewed')
    current = {row['id']: row for row in rows(db)}
    assert current[retired]['name_key'] == 'thuoc tai dung'
    # Moving the active row frees the canonical key of the remaining, merged row.
    review(admin, current[other], name='Thuốc đổ\u200bi tên')
    current = {row['id']: row for row in rows(db)}
    assert current[other]['name_key'] == 'thuoc doi ten'
    assert current[alias]['name_key'] == 'thuoc la xy'

    # Detect fresh drift without using the old migration audit, including a single stale match.
    with db(True) as c:
        c.execute("UPDATE drugs SET name_key='key-cu' WHERE id=?", (second,))
    status(db, duplicate_groups=0, stale_rows=1)
    response = doctor.post('/api/clinical-prescriptions', json=body)
    assert response.status_code == 409 and 'chưa chuẩn hóa' in response.json()['detail']
    with db(True) as c:
        duplicate = add_drug(c, 'Thuốc Riêng AB', 'tay4')
    status(db, duplicate_groups=1, stale_rows=0)
    current = {row['id']: row for row in rows(db)}
    review(admin, current[duplicate], name='Thuốc riêng đổ\u200bi')
    status(db, duplicate_groups=0, stale_rows=0)
    final = {row['id']: row for row in rows(db)}
    assert final[duplicate]['name_key'] == 'thuoc rieng doi'
    assert final[second]['name_key'] == 'thuoc rieng ab'
    assert final[untouched] == original[untouched]
    assert normalize(db)['changed'] == normalize(db)['changed'] == 0
