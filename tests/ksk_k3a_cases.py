"""Synthetic evidence shared by SQLite and PostgreSQL K3a tests."""
from datetime import date, timedelta
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess

from openpyxl import load_workbook
import pymupdf
import pytest

from app.database import PGConnection
from app.ksk_billing_migration import migrate_billing
from app.ksk_import import COLUMNS
from app.ksk_k3a_migration import TABLES, migrate_k3a
from tests.ksk_cases import id_of, ok, person, setup_group
from tests.ksk_mau03_cases import (CONCLUSION, PHYSICAL, PREFIX as MAU03, open_mau03, save_section,
                                  set_results, sign_section, signature_png)

BASE = '/api/ksk/k3a'
EVIDENCE = Path('test_evidence/k3a')


def prepare(clients, db, doctor, conclusion, password, *, number=7, signed=5, packages=(), location='Tại doanh nghiệp'):
    admin, operator = clients['admin'], clients['ksk']
    fixture = setup_group(operator, clients['manager'], doctor, location=location)
    group = f"{BASE}/groups/{fixture['group_id']}"
    m03 = f"{MAU03}/groups/{fixture['group_id']}"
    ok(admin.put(MAU03 + '/settings', json={'symbol': 'MD'}))
    ok(operator.put(m03 + '/assignment', json={'examiners': [doctor], 'conclusion_doctor': conclusion,
        'document_number': 'PC-K3A-GIA-LAP', 'document_date': fixture['today']}))
    ok(admin.put(f'/api/users/{conclusion}/signature', files={'file': ('ky-gia-lap.png', signature_png(), 'image/png')}))
    members = []
    for index in range(number):
        born = '01/01/1940' if index == number-1 else '01/01/1980'
        package = packages[index] if packages else 'Cơ bản'
        values = dict(zip(COLUMNS, person(index+1, sex='Nữ' if index % 2 == 0 else 'Nam', born=born, package=package)))
        if index == 1:
            # The K2 legacy lookup would match both the first patient and this employee alias.
            values['employee_code'] = members[0]['patient_code']
        member = id_of(operator.post(fixture['group'] + '/members', json=values))
        with db() as c:
            code = c.execute('SELECT p.code FROM patients p JOIN ksk_members m ON m.patient_id=p.id WHERE m.id=?',
                             (member,)).fetchone()[0]
        members.append({**values, 'id': member, 'patient_code': code})
    waiting = members[-1]
    absence = f"{group}/members/{waiting['id']}/absence"
    assert operator.put(absence, json={'absent': True}).status_code == 422
    assert ok(operator.put(absence, json={'absent': True, 'reason': 'Nghỉ ca'}))['absent']
    assert not ok(operator.put(absence, json={'absent': False}))['absent']
    assert ok(operator.put(absence, json={'absent': True, 'reason': 'Nghỉ ca'}))['absent']
    visits = ok(operator.post(fixture['group'] + '/admit', json={}))['visit_ids']
    assert len(visits) == number-1
    set_results(db, visits[0], doctor)
    for index, chosen in enumerate(members[:signed]):
        # An ambiguous legacy alias stays ambiguous. Open the form for the first
        # person via the printed QR in the cross-engine test below.
        code = chosen['employee_code'] if index == 0 else chosen['patient_code']
        record = open_mau03(clients['doctor'], m03, code)
        if index == 0:
            record = save_section(clients['doctor'], record, 'physical', PHYSICAL)
            record = save_section(clients['doctor'], record, 'circulation', {'findings': 'Theo giấy giả lập', 'grade': 'III'})
            record = save_section(clients['doctor'], record, 'periodic', {})
        closer = clients['doctor'] if conclusion == doctor else clients['doctor2']
        record = save_section(closer, record, 'conclusion', {**CONCLUSION, 'grade': ('I','II','III','IV','V')[index]})
        record = sign_section(closer, record, 'conclusion', password)
        assert record['locked_at']
    return fixture, group, m03, members


def download_pdf(operator, group, kind, ids=None):
    response = operator.post(group + '/print', json={'kind': kind, 'member_ids': ids})
    assert response.status_code == 200, response.text
    assert response.headers['content-type'] == 'application/pdf'
    assert response.headers['cache-control'] == 'no-store'
    return response.content


def decode_qr(page, png):
    decoder = shutil.which('zbarimg')
    assert decoder, 'Cần cài zbar-tools để giải mã QR độc lập từ PNG'
    page.get_pixmap(dpi=200).save(png)
    result = subprocess.run([decoder, '--quiet', '--raw', str(png)], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def check_operations(clients, db, doctor, conclusion, password, tmp_path):
    fixture, group, m03, people = prepare(clients, db, doctor, conclusion, password)
    operator = clients['ksk']
    first, second, *_, waiting = people
    waiting_endpoint = f"{group}/members/{waiting['id']}/absence"
    assert operator.post(fixture['group'] + '/admit', json={'member_ids': [waiting['id']]}).status_code == 409
    assert operator.put(f"{group}/members/{first['id']}/absence", json={'absent': True, 'reason': 'Giả lập'}).status_code == 409

    counts = {'total': 7, 'absent': 1, 'admitted': 6, 'lab': 1, 'physical': 1, 'clinical': 1, 'ancillary': 1,
              'signed': 5, 'delivered': 0, 'pending_delivery': 5}
    assert ok(operator.get(group + '/progress'))['counts'] == counts
    for stage, count in counts.items():
        assert len(ok(operator.get(f'{group}/progress?stage={stage}'))['members']) == count
    allowed = ok(clients['doctor'].get(group + '/progress?stage=absent'))
    assert not allowed['manage']
    assert 'absence_reason' not in allowed['members'][0]
    assert clients['doctor'].put(waiting_endpoint, json={'absent': False}).status_code == 403
    assert clients['doctor'].post(group + '/print', json={'kind': 'guide'}).status_code == 403
    extra = setup_group(operator, clients['manager'], doctor)
    assert clients['doctor'].get(f"{BASE}/groups/{extra['group_id']}/progress").status_code == 403
    assert clients['reception'].get(group + '/progress').status_code == 403

    guide = download_pdf(operator, group, 'guide')
    with pymupdf.open(stream=guide, filetype='pdf') as doc:
        assert len(doc) == 7
        for page, member in zip(doc, people, strict=True):
            assert member['full_name'] in page.get_text()
            assert 'Xét nghiệm gói giả lập' in page.get_text()
            assert ('Dịch vụ nữ giả lập' in page.get_text()) == (member['sex'] == 'Nữ' and member['id'] != waiting['id'])
        normal = decode_qr(doc[1], tmp_path / 'guide-normal.png')
        qualified = decode_qr(doc[0], tmp_path / 'guide-qualified.png')
    assert normal == second['patient_code']
    assert open_mau03(operator, m03, normal)['member_id'] == second['id']
    assert operator.post(m03 + '/open', json={'code': first['patient_code']}).status_code == 409
    assert open_mau03(operator, m03, qualified)['member_id'] == first['id']

    assert operator.post(group + '/print', json={'kind': 'paper', 'member_ids': [2**31-1]}).status_code == 422
    paper = download_pdf(operator, group, 'paper', [first['id'], waiting['id']])
    with pymupdf.open(stream=paper, filetype='pdf') as doc:
        starts = [page.number for page in doc if 'Mẫu số 03' in page.get_text()]
        assert starts == [0, 3]
        assert len(doc) == 6
        assert first['full_name'].upper() in doc[0].get_text()
        assert CONCLUSION['health'] not in doc[1].get_text()
        assert waiting['full_name'].upper() in doc[3].get_text()
        assert decode_qr(doc[0], tmp_path / 'paper-qualified.png') == qualified
        assert decode_qr(doc[3], tmp_path / 'paper-new.png') == waiting['patient_code']
    assert ok(operator.get(m03))['progress']['records'] == 5

    outcomes = download_pdf(operator, group, 'results', [first['id'], waiting['id']])
    with pymupdf.open(stream=outcomes, filetype='pdf') as doc:
        assert len(doc) == 4
        assert 'Mẫu số 03' in doc[0].get_text()
        assert waiting['full_name'].upper() not in ''.join(page.get_text() for page in doc[:-1])
        assert waiting['full_name'] in doc[-1].get_text() and 'DANH SÁCH CHƯA IN' in doc[-1].get_text()
        assert 'NGƯỜI KẾT LUẬN' in doc[2].get_text()

    delivery = {'returned_on': fixture['today'], 'method': 'company', 'recipient': 'Đầu mối giả lập', 'notes': 'Đã bàn giao'}
    assert clients['doctor'].post(group + '/delivery', json=delivery).status_code == 403
    assert clients['reception'].post(group + '/delivery', json=delivery).status_code == 403
    assert operator.post(group + '/delivery', json={**delivery, 'member_ids': [first['id'], waiting['id']]}).status_code == 409
    assert ok(operator.post(group + '/delivery', json={**delivery, 'member_ids': [first['id']]}))['delivered'] == 1
    assert ok(clients['manager'].post(group + '/delivery', json=delivery)) == {
        'delivered': 4, 'unsigned': 2, 'already_delivered': 1}
    assert ok(operator.post(group + '/delivery', json=delivery))['delivered'] == 0
    delivered = ok(operator.get(group + '/progress?stage=delivered'))
    assert delivered['counts']['pending_delivery'] == 0
    assert len(delivered['members']) == 5
    assert delivered['members'][0]['recipient'] == delivery['recipient']
    assert delivered['members'][0]['notes'] == delivery['notes']
    with db(True) as c:
        logged = [dict(row) for row in c.execute('SELECT event,details FROM audit_log WHERE object_type=? AND object_id=? ORDER BY id',
                                                 ('ksk_member', waiting['id']))]
        assert [row['event'] for row in logged if row['event'] != 'ksk_member_added'] == [
            'ksk_absent', 'ksk_absence_cleared', 'ksk_absent']
        assert json.loads(logged[-1]['details'])['reason'] == 'Nghỉ ca'
        delivery_log = c.execute("SELECT details FROM audit_log WHERE event='ksk_delivered' AND object_id=?",
                                 (first['id'],)).fetchall()
        assert len(delivery_log) == 1
        assert json.loads(delivery_log[0]['details']) == {'group_id': fixture['group_id'], **delivery}
        with pytest.raises(ValueError, match='đã ghi nhận'):
            migrate_k3a(c, down=True)
        assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 26

    birthday = date.fromisoformat(fixture['today']) - timedelta(days=17*365)
    minor_values = dict(zip(COLUMNS, person(42, born=birthday.strftime('%d/%m/%Y'))))
    minor = id_of(operator.post(fixture['group'] + '/members', json=minor_values))
    minor_open = operator.post(m03 + '/open', json={'code': minor_values['employee_code']})
    assert minor_open.status_code == 422, minor_open.text
    assert 'từ đủ 18 tuổi' in minor_open.json()['detail']
    guide_minor = download_pdf(operator, group, 'guide', [minor])
    with pymupdf.open(stream=guide_minor, filetype='pdf') as doc:
        assert len(doc) == 1
        assert minor_values['full_name'] in doc[0].get_text()
    paper_minor = download_pdf(operator, group, 'paper', [first['id'], minor])
    with pymupdf.open(stream=paper_minor, filetype='pdf') as doc:
        assert len(doc) == 4
        assert 'Chưa đủ 18 tuổi tại ngày khám' in doc[-1].get_text()
        assert minor_values['full_name'] in doc[-1].get_text()
        assert minor_values['full_name'].upper() not in ''.join(page.get_text() for page in doc[:-1])
    assert ok(operator.get(m03))['progress']['records'] == 5

    duplicate_id = id_of(operator.post(fixture['contract'] + '/groups', json={
        'exam_date': fixture['today'], 'doctor_id': doctor}))
    duplicate_group = f'/api/ksk/groups/{duplicate_id}'
    id_of(operator.post(duplicate_group + '/members', json={key: first[key] for key in COLUMNS}))
    assert ok(operator.post(duplicate_group + '/admit', json={}))['admitted'] == 1

    for scope, ident in [('group', fixture['group_id']), ('contract', fixture['contract'].split('/')[-1])]:
        report = f'{BASE}/report/{scope}/{ident}'
        assert clients['reception'].get(report).status_code == 403
        assert clients['doctor'].get(report).status_code == 403
        for include in (False, True):
            suffix = '&include_people=true' if include else ''
            response = operator.get(report + '?fmt=xlsx' + suffix)
            assert response.status_code == 200, response.text
            excel = load_workbook(BytesIO(response.content), read_only=True)
            assert excel.sheetnames == ['Biểu mẫu 2', 'Theo giới', 'Chuyên khoa'] + (['Từng người'] if include else [])
            official = list(excel['Biểu mẫu 2'].values)
            assert official[-2] == ('Ngày, tháng, năm', 'Số khám sức khỏe định kỳ', 'Tổng cộng', 'I','II','III','IV','V')
            assert official[-1][1:] == ('Nam: 3\nNữ: 3', 6, 1, 1, 1, 1, 1)
            detail = list(excel['Theo giới'].values)
            assert [row[1:] for row in detail[-2:]] == [('Nam',3,0,1,0,1,0,1), ('Nữ',3,1,0,1,0,1,0)]
            specialties = dict(row[:2] for row in list(excel['Chuyên khoa'].values)[5:])
            assert specialties['a) Tuần hoàn'] == 1 and sum(specialties.values()) == 1
            if include:
                assert [row[1] for row in list(excel['Từng người'].values)[5:]] == [p['full_name'] for p in people[:5]]
            excel.close()
            response = operator.get(report + '?fmt=pdf' + suffix)
            assert response.status_code == 200, response.text
            with pymupdf.open(stream=response.content, filetype='pdf') as doc:
                text = ''.join(page.get_text() for page in doc)
                assert 'Dữ liệu sức khỏe cá nhân' in text
                assert (first['full_name'] in text) == include
                assert waiting['full_name'] not in text


def check_k3a_migration(c, names):
    migrate_billing(c, postgres=isinstance(c, PGConnection), down=True)
    down = lambda: migrate_k3a(c, down=True)
    before = names()
    assert set(TABLES) <= before
    assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 25
    down()
    down()
    assert names() == before - set(TABLES)
    assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 24
    migrate_k3a(c)
    migrate_k3a(c)
    assert names() == before
    assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 25
