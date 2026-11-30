"""Synthetic Mẫu 03 cases shared across both database engines."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import secrets
from threading import Barrier

from PIL import Image, ImageDraw
import pymupdf
import pytest

from app.ksk_import import COLUMNS
from app.ksk_billing_migration import migrate_billing
from app.ksk_k3a_migration import migrate_k3a
from app.ksk_mau03_fields import CLINICAL, REASONS, TITLE
from app.ksk_mau03_migration import TABLES, migrate_mau03
from tests.ksk_cases import id_of, ok, person, setup_group, upload, workbook

PREFIX = '/api/ksk/mau-03'
PHYSICAL = {'height': '160', 'weight': '56', 'pulse': '72', 'systolic': '120', 'diastolic': '80', 'grade': 'I'}
CONCLUSION = {'health': 'Chưa phát hiện bệnh, tật tại thời điểm khám.', 'grade': 'I'}
HISTORY = {**{f'disease_{i}': 'Không' for i in range(1, 23)}, 'family': 'Không', 'treatment': 'Không',
           'pregnancy': 'Không', 'pledge': '1'}
CLINICAL_VALUES = {key: {'findings': 'Bình thường', 'grade': 'I'} for key in CLINICAL}
CLINICAL_VALUES['eyes'].update(bare_right='10/10', bare_left='10/10', corrected_right='10/10', corrected_left='10/10')
CLINICAL_VALUES['ent'].update(left_normal='5', left_whisper='0.5', right_normal='5', right_whisper='0.5')
CLINICAL_VALUES['dental'].update(upper='Đủ răng', lower='Đủ răng')
RESULT = 'Huyết sắc tố: 135 g/L'


def signature_png():
    image = Image.new('RGBA', (128, 38), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)
    draw.line([(6, 31), (26, 4), (14, 29), (39, 19), (48, 28), (62, 12), (70, 25), (117, 18)],
              fill=(0, 35, 110, 255), width=3)
    stream = BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


def setup_mau03(clients, db, doctor, conclusion, *, number=2, both_exam=False):
    admin, operator = clients['admin'], clients['ksk']
    fixture = setup_group(operator, clients['manager'], doctor)
    group = PREFIX + '/groups/' + str(fixture['group_id'])
    assignment = {'examiners': [doctor, conclusion] if both_exam else [doctor], 'conclusion_doctor': conclusion,
                  'document_number': 'PC-03-GIA-LAP', 'document_date': fixture['today']}
    assert clients['doctor'].put(group + '/assignment', json=assignment).status_code == 403
    assert ok(operator.put(group + '/assignment', json=assignment))['conclusion_doctor'] == conclusion
    assert ok(admin.put(PREFIX + '/settings', json={'symbol': 'MD'}))['symbol'] == 'MD'
    assert operator.put(PREFIX + '/settings', json={'symbol': 'KSK'}).status_code == 403
    for user_id in (doctor, conclusion):
        ok(admin.put(f'/api/users/{user_id}/signature', files={'file': ('ky-gia-lap.png', signature_png(), 'image/png')}))
    records = []
    for i in range(number):
        values = dict(zip(COLUMNS, person(i+1, sex='Nữ' if i == 0 else 'Nam')))
        values['employee_code'] = f'GIAY-{i+1:03d}'
        id_of(operator.post(fixture['group'] + '/members', json=values))
        records.append(values['employee_code'])
    visits = ok(operator.post(fixture['group'] + '/admit', json={}))['visit_ids']
    set_results(db, visits[0], doctor)
    return fixture, group, records


def set_results(db, visit, doctor):
    with db(True) as c:
        order = c.execute('SELECT id FROM orders WHERE visit_id=? ORDER BY id LIMIT 1', (visit,)).fetchone()[0]
        pending = c.execute('SELECT id FROM orders WHERE visit_id=? ORDER BY id DESC LIMIT 1', (visit,)).fetchone()[0]
        assert order != pending
        c.execute("UPDATE orders SET status='approved',result_text=?,approved_by=?,approved_at=created_at WHERE id=?",
                  (RESULT, doctor, order))
        c.execute("UPDATE orders SET status='pending_review',result_text='Kết quả nháp tuyệt đối không in' WHERE id=?", (pending,))


def open_mau03(client, group, code):
    return ok(client.post(group + '/open', json={'code': code}))


def record_url(record):
    return f"{PREFIX}/records/{record['member_id']}"


def save_section(client, record, key, fields):
    return ok(client.put(record_url(record) + '/sections/' + key, json={'revision': record['revision'], 'fields': fields}))


def sign_section(client, record, key, password):
    return ok(client.post(record_url(record) + '/sections/' + key + '/sign',
                          json={'content_hash': record['states'][key]['content_hash'], 'password': password}))


def admin_fields(record):
    return {key: value for key, value in record['fields']['admin'].items() if key != 'age'}


def pdf_text(client, url):
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.headers['content-type'] == 'application/pdf'
    with pymupdf.open(stream=response.content, filetype='pdf') as document:
        pages = [page.get_text() for page in document]
        images = sum(len(page.get_image_info()) for page in document)
        assert all(int(page.rect.width) == 595 and int(page.rect.height) == 841 for page in document)
    return ' '.join(' '.join(pages).split()), images


def check_mau03(clients, db, doctor_id, conclusion_id, passwords, *, postgres=False):
    operator, doctor, closer = (clients[x] for x in ('ksk', 'doctor', 'doctor2'))
    fixture, group, codes = setup_mau03(clients, db, doctor_id, conclusion_id, number=5)
    extra_group = setup_group(operator, clients['manager'], doctor_id)['group_id']
    assert doctor.get(PREFIX + f'/groups/{extra_group}').status_code == 403
    assert doctor.post(PREFIX + f'/groups/{extra_group}/open', json={'code': codes[0]}).status_code == 403
    assert clients['reception'].get(group).status_code == 403
    assert [g['id'] for g in ok(doctor.get(PREFIX + '/groups')) if g['id'] in {fixture['group_id'], extra_group}] == [fixture['group_id']]

    barrier = Barrier(len(codes)+1)

    def create(code):
        barrier.wait()
        return open_mau03(operator, group, code)

    with ThreadPoolExecutor(max_workers=len(codes)+1) as workers:
        created = list(workers.map(create, [*codes, codes[0]]))
    for entry in created:
        assert entry['number'].endswith('/GKSK-MD')
    assert created[0]['number'] == created[-1]['number']
    assert len({entry['number'] for entry in created}) == len(codes)
    numbers = sorted(int(entry['number'].split('/')[0]) for entry in created[:-1])
    assert numbers == list(range(numbers[0], numbers[0]+len(codes)))
    assert ok(clients['admin'].put(PREFIX + '/settings', json={'symbol': 'MD-V2'}))['symbol'] == 'MD-V2'
    assert open_mau03(doctor, group, codes[0])['number'] == created[0]['number']

    female = open_mau03(doctor, group, codes[0])
    male = open_mau03(doctor, group, codes[1])
    female_url, male_url = record_url(female), record_url(male)
    assert clients['reception'].get(female_url + '/pdf').status_code == 403
    assert 'obstetrics' in female['fields'] and 'obstetrics' not in male['fields']
    assert female['fields']['admin']['payer'] == 'Hợp đồng doanh nghiệp'
    assert female['fields']['admin']['workplace'].startswith('Công ty giả lập')
    assert male['ancillary'] == 'periodic' and 'classification' not in male['fields']
    assert doctor.put(male_url + '/sections/obstetrics', json={'revision': male['revision'], 'fields': {}}).status_code == 422
    assert operator.put(female_url + '/sections/circulation', json={'revision': female['revision'], 'fields': {}}).status_code == 403
    assert closer.put(female_url + '/sections/periodic', json={'revision': female['revision'], 'fields': {}}).status_code == 403
    proof = {'content_hash': '0'*64, 'password': passwords['doctor']}
    assert doctor.post(female_url + '/sections/conclusion/sign', json=proof).status_code == 403
    assert doctor.post(female_url + '/sections/physical/sign', json=proof).status_code == 422
    assert doctor.put(female_url + '/sections/conclusion', json={'revision': female['revision'], 'fields': CONCLUSION}).status_code == 403

    male = save_section(doctor, male, 'history', {**HISTORY, 'pregnancy': 'Có', 'pregnancy_detail': 'Không được in'})
    assert 'pregnancy' not in male['fields']['history']
    male = save_section(doctor, male, 'admin', {**admin_fields(male), 'reason': REASONS[2]})
    assert male['ancillary'] == 'classification' and 'periodic' not in male['fields']
    male = save_section(doctor, male, 'classification', {'hematology': 'Kết quả máu giả lập', 'glucose': '5,0 mmol/L',
                           'urea': '4,1', 'creatinine': '75', 'asat': '22', 'alat': '20', 'urinalysis': 'Âm tính',
                           'xray': 'Không thấy tổn thương', 'other': 'Không'})
    male = sign_section(doctor, male, 'classification', passwords['doctor'])
    male_print, male_images = pdf_text(doctor, male_url + '/pdf')
    assert male_images == 1 and 'Khám phân loại sức khỏe để đi học, đi làm' in male_print
    assert 'đi làm thực hiện khám cận lâm sàng sau:' in ' '.join(male_print.split())
    assert all(label in male_print for label in ('Đường máu', 'Urê', 'Creatinin', 'ASAT', 'ALAT', 'XQ tim phổi thẳng'))
    assert all(label not in male_print for label in ('Tiền sử thai sản', 'Sản phụ khoa', 'cận lâm sàng thực hiện theo chỉ định'))

    female = save_section(doctor, female, 'history', {**HISTORY, 'pregnancy': 'Có', 'pregnancy_detail': 'Đã ghi từ giấy'})
    female = save_section(doctor, female, 'physical', PHYSICAL)
    assert female['fields']['physical']['bmi'] == '21.9'
    assert doctor.put(female_url + '/sections/physical', json={'revision': female['revision']-1, 'fields': PHYSICAL}).status_code == 409
    for key, fields in CLINICAL_VALUES.items():
        female = save_section(doctor, female, key, fields)
        female = sign_section(doctor, female, key, passwords['doctor'])
    female = save_section(doctor, female, 'periodic', {})
    assert [r['result'] for r in female['fields']['periodic']['results']] == [RESULT]
    female = sign_section(doctor, female, 'periodic', passwords['doctor'])
    female = save_section(closer, ok(closer.get(female_url)), 'conclusion', CONCLUSION)
    female = sign_section(closer, female, 'conclusion', passwords['doctor2'])
    assert female['locked_at'] and female['states']['conclusion']['signed_by'] == conclusion_id
    assert female['states']['circulation']['signed_by'] == doctor_id
    assert doctor.put(female_url + '/sections/circulation', json={'revision': female['revision'], 'fields': {}}).status_code == 409
    assert doctor.post(female_url + '/unlock', json={'revision': female['revision'], 'reason': 'Đối chiếu lại bản giấy'}).status_code == 403
    assert ok(operator.get(group))['progress'] == {'total': 5, 'records': 5, 'physical': 1, 'clinical': 1,
                                                  'ancillary': 2, 'conclusion': 1, 'signed': 1}

    original, image_count = pdf_text(doctor, female_url + '/pdf')
    marks = ('Mẫu số 03', '/GKSK-MD', TITLE.upper(), '1. Họ và tên', '13. Lý do khám sức khỏe',
             'TIỀN SỬ BỆNH CỦA ĐỐI TƯỢNG KHÁM SỨC KHỎE', 'Bệnh khác (ghi rõ)', 'Tiền sử thai sản',
             'Người khám đã ký cam đoan trên giấy', 'I. KHÁM THỂ LỰC', 'II. KHÁM LÂM SÀNG',
             *CLINICAL.values(), 'III. KHÁM CẬN LÂM SÀNG', RESULT, 'IV. KẾT LUẬN', 'NGƯỜI KẾT LUẬN')
    offsets = [original.index(mark) for mark in marks]
    assert offsets == sorted(offsets)
    assert original.count('Chỗ đóng dấu') == 1
    # Rà #82: phần I in đúng cách trình bày của Mẫu 03 (huyết áp một dòng …/… mmHg).
    flat = ' '.join(original.split())
    assert 'Mạch: 72 lần/phút; - Huyết áp: 120/80 mmHg' in flat
    assert 'Chiều cao: 160 cm; - Cân nặng: 56 kg; - Chỉ số BMI: 21.9' in flat
    assert image_count == len(CLINICAL) + 2
    assert all(text not in original for text in ('Kết quả nháp', 'Lời khuyên', '4×6', 'Khám phân loại sức khỏe để đi học, đi làm'))
    paper, images = pdf_text(doctor, female_url + '/pdf?paper=true')
    assert '/GKSK-MD' in paper and 'NGƯỜI KHÁM ĐOÀN GIẢ LẬP 0001' in paper
    assert images == 0 and RESULT not in paper and CONCLUSION['health'] not in paper and '21.9' not in paper

    female = ok(closer.post(female_url + '/unlock', json={'revision': female['revision'], 'reason': 'Đối chiếu lại bản giấy'}))
    assert not female['locked_at'] and female['states']['conclusion']['signed_by'] == conclusion_id
    female = save_section(doctor, ok(doctor.get(female_url)), 'circulation', {'findings': 'Sửa theo giấy', 'grade': 'II'})
    for key in ('circulation', 'conclusion'):
        assert female['states'][key]['signed_by'] is None
        assert 'cần ký lại' in female['states'][key]['notice']
    changed, images = pdf_text(doctor, female_url + '/pdf')
    assert changed.count('cần ký lại') == 2 and images == image_count-2
    assert ok(operator.get(group))['progress']['signed'] == 0
    female = save_section(doctor, female, 'circulation', CLINICAL_VALUES['circulation'])
    assert female['states']['conclusion']['signed_by'] == conclusion_id
    assert female['states']['circulation']['signed_by'] == doctor_id
    assert ok(operator.get(group))['progress']['signed'] == 1
    assert pdf_text(doctor, female_url + '/pdf') == (original, image_count)

    with db(True) as c:
        events = [dict(row) for row in c.execute("SELECT event,details FROM audit_log WHERE object_type='ksk_m03' AND object_id=? ORDER BY id",
                                                 (female['member_id'],))]
        assert events[0]['event'] == 'ksk_m03_created'
        assert sum(e['event'] == 'ksk_m03_signed' for e in events) == image_count
        assert any(json.loads(e['details']).get('reason') == 'Đối chiếu lại bản giấy' for e in events)
        assert events[-1]['event'] == 'ksk_m03_saved'
        with pytest.raises(ValueError, match='đã có hồ sơ'):
            migrate_mau03(c, postgres=postgres, down=True)
        assert c.execute('SELECT COUNT(*) FROM ksk_m03_records').fetchone()[0] >= len(codes)
        assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 26
        assert c.execute('SELECT 1 FROM schema_migrations WHERE version=24').fetchone()


def check_rollback(c, table_names, *, postgres=False):
    migrate_billing(c, postgres=postgres, down=True)
    migrate_k3a(c, down=True)
    migrate_mau03(c, postgres=postgres, down=True)
    migrate_mau03(c, postgres=postgres, down=True)
    before = table_names()
    assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 23
    migrate_mau03(c, postgres=postgres)
    migrate_mau03(c, postgres=postgres)
    assert set(TABLES) <= table_names() - before
    assert c.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 24
    migrate_mau03(c, postgres=postgres, down=True)
    assert table_names() == before
    migrate_mau03(c, postgres=postgres)
    migrate_k3a(c)


def check_legacy_documents(clients, db, doctor_id):
    operator = clients['ksk']
    fixture = setup_group(operator, clients['manager'], doctor_id)
    tag = secrets.token_hex(4)
    passport = 'P' + tag
    patient = id_of(clients['reception'].post('/api/patients', json={
        'full_name': 'Hồ sơ hộ chiếu giả lập', 'date_of_birth': '1980-01-01', 'sex': 'Nữ',
        'document_type': 'passport', 'document_number': passport.lower(), 'phone': '0900000000',
    }))
    cmnd = f'0{secrets.randbelow(99_999_999):08d}'
    manual = dict(zip(COLUMNS, person(200, doc=cmnd)))
    cmnd_member = id_of(operator.post(fixture['group'] + '/members', json=manual))
    excel = workbook([person(201, doc=passport.upper()), person(202, doc='ZZ'+tag)])
    preview = ok(upload(operator, fixture['group'], excel))
    assert preview['rows'][0]['patient_id'] == patient and preview['counts']['THÊM'] == 2
    ok(upload(operator, fixture['group'], excel, preview['preview_id']))
    members = ok(operator.get(fixture['group']))['members']
    assert len(members) == 3 and members[0]['id'] == cmnd_member and members[0]['document_number'] == cmnd
    assert members[1]['patient_id'] == patient
    with db() as c:
        fresh = c.execute('SELECT document_type,document_number,citizen_id FROM patients WHERE id=?',
                          (members[2]['patient_id'],)).fetchone()
        assert tuple(dict(fresh).values()) == ('passport', ('ZZ'+tag).upper(), None)
