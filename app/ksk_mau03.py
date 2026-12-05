"""Entry, assignment and image signatures for the adult health certificate."""
from contextlib import contextmanager
from hashlib import sha256
from hmac import compare_digest
import json
import re

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .auth import verify
from .clinic_profile import read_profile
from .database import PGConnection
from .document_signatures import SignInput
from .doctor_workspace import allergy_fields
from .ksk import ID, ROLES, get_row, group_row, required_date
from .ksk_mau03_fields import (ANCILLARY_TITLES, CLINICAL, FAMILY_PROMPT, HEADINGS, HISTORY_TITLE, REASONS,
                               SECTIONS, SIGNABLE, TITLE, age_at, ancillary_section, clean_fields, visible_clinical)
from .ksk_scan_code import explicit_member_id
from .ksk_mau03_pdf import printed_model, render
from .practitioners import printed_name
from .self_review import require_current_roles

ACCESS_ROLES = (*ROLES, 'doctor')
PREFIX = '/api/ksk/mau-03'
CHANGED = 'Nội dung đã thay đổi sau khi ký, cần ký lại'
RELOAD = 'Hồ sơ vừa thay đổi ở phiên khác, hãy mở lại hồ sơ trước khi lưu hoặc ký'
RECORD_SQL = '''SELECT r.*,m.group_id,p.code AS patient_code,p.allergies AS patient_allergies,a.visit_id FROM ksk_m03_records r
    JOIN ksk_members m ON m.id=r.member_id JOIN patients p ON p.id=m.patient_id
    LEFT JOIN ksk_admissions a ON a.member_id=r.member_id WHERE r.member_id=?'''
GROUP_SQL = '''SELECT g.id,g.exam_date,g.location,co.name AS company FROM ksk_groups g
    JOIN ksk_contracts ct ON ct.id=g.contract_id JOIN ksk_companies co ON co.id=ct.company_id'''
META = {'title': TITLE, 'history_title': HISTORY_TITLE, 'family_prompt': FAMILY_PROMPT, 'headings': HEADINGS,
        'sections': SECTIONS, 'clinical': list(CLINICAL.items()), 'ancillary_titles': ANCILLARY_TITLES}


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Settings(Input):
    symbol: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9.-]{0,29}$')


class Assignment(Input):
    examiners: list[ID] = Field(min_length=1, max_length=100)
    conclusion_doctor: ID
    document_number: str = Field(min_length=1, max_length=100)
    document_date: str

    _document_date = field_validator('document_date')(required_date)


class OpenRecord(Input):
    member_id: ID | None = Field(default=None, le=2**63 - 1)
    code: str | None = Field(default=None, min_length=1, max_length=100)


class Revision(Input):
    revision: int = Field(ge=0)


class Save(Revision):
    fields: dict[str, str] = Field(max_length=35)


class Unlock(Revision):
    reason: str = Field(min_length=3, max_length=300)


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def assigned(c, group_id, user_id):
    row = c.execute('''SELECT a.conclusion_doctor, e.doctor_id FROM ksk_m03_assignments a
        LEFT JOIN ksk_m03_examiners e ON e.group_id=a.group_id AND e.doctor_id=? WHERE a.group_id=?''',
                    (user_id, group_id)).fetchone()
    return (bool(row and row['doctor_id']), bool(row and row['conclusion_doctor'] == user_id))


def group_access(c, group_id, u, roles):
    manager = bool(set(ROLES).intersection(roles))
    examiner, conclusion = assigned(c, group_id, u['id']) if 'doctor' in roles else (False, False)
    if not (manager or examiner or conclusion):
        raise HTTPException(403, 'Bạn không được phân công khám sức khỏe đoàn này')
    return {'manage': manager, 'examine': examiner, 'conclude': conclusion}


def section_access(permissions, key):
    if key == 'conclusion':
        return permissions['conclude']
    if key in SIGNABLE:
        return permissions['examine']
    return any(permissions.values())


def assignment_data(c, group_id):
    row = c.execute('''SELECT a.*,u.full_name AS conclusion_name FROM ksk_m03_assignments a
        JOIN users u ON u.id=a.conclusion_doctor WHERE a.group_id=?''', (group_id,)).fetchone()
    if row is None:
        return None
    examiners = [dict(person) for person in c.execute('''SELECT u.id,u.full_name FROM ksk_m03_examiners e
        JOIN users u ON u.id=e.doctor_id WHERE e.group_id=? ORDER BY u.full_name,u.id''', (group_id,))]
    return {**dict(row), 'examiners': examiners}


def group_progress(c, group_id):
    return dict(c.execute('''SELECT COUNT(*) AS total, COUNT(r.member_id) AS records,
        COUNT(i.member_id) AS physical,
        COALESCE(SUM(CASE WHEN EXISTS (SELECT 1 FROM ksk_m03_sections s WHERE s.member_id=r.member_id
          AND s.section NOT IN ('admin','history','physical','periodic','classification','conclusion'))
          THEN 1 ELSE 0 END),0) AS clinical,
        COUNT(iii.member_id) AS ancillary, COUNT(iv.member_id) AS conclusion,
        COALESCE(SUM(r.conclusion_valid),0) AS signed
        FROM ksk_members m LEFT JOIN ksk_m03_records r ON r.member_id=m.id
        LEFT JOIN ksk_m03_sections i ON i.member_id=r.member_id AND i.section='physical'
        LEFT JOIN ksk_m03_sections iii ON iii.member_id=r.member_id AND iii.section=r.ancillary
        LEFT JOIN ksk_m03_sections iv ON iv.member_id=r.member_id AND iv.section='conclusion'
        WHERE m.group_id=?''', (group_id,)).fetchone())


def record_row(c, member_id):
    return get_row(c, RECORD_SQL, (member_id,), 'Không tìm thấy hồ sơ Mẫu 03')


def results_for(c, record):
    if not record['visit_id']:
        return []
    return [dict(row) for row in c.execute('''SELECT name,TRIM(result_text) AS result FROM orders
        WHERE visit_id=? AND status='approved' AND TRIM(COALESCE(result_text,''))<>'' ORDER BY id''',
                                          (record['visit_id'],))]


def section_rows(c, record):
    entries = {row['section']: dict(row) for row in c.execute('''SELECT s.*,u.full_name AS entered_name
        FROM ksk_m03_sections s JOIN users u ON u.id=s.entered_by WHERE s.member_id=?''', (record['member_id'],))}
    return entries, {key: json.loads(row['data']) for key, row in entries.items()}


def signing_snapshot(c, record, model, *, include_images=False):
    columns = 's.section,s.signed_by,s.signed_at,s.signer_name,s.content_hash,s.image_sha256'
    if include_images:
        columns += ',s.image'
    latest = {row['section']: dict(row) for row in c.execute(f'''SELECT {columns} FROM ksk_m03_signatures s WHERE s.member_id=?
        AND NOT EXISTS (SELECT 1 FROM ksk_m03_signatures newer WHERE newer.member_id=s.member_id
          AND newer.section=s.section AND newer.id>s.id)''', (record['member_id'],))}
    identity = [model['number'], model['facility'], model['governing'], model['exam_date'], model['admin'][:5]]
    blocks = {**model['clinical'], model['ancillary']: model['ancillary_rows']}
    content = {key: [identity, key, rows] for key, rows in blocks.items()}
    signatures, notices = {}, {}

    def evaluate(key):
        signed = latest.get(key)
        if signed:
            expected = digest([content[key], signed['signer_name']])
            if compare_digest(signed['content_hash'], expected):
                signatures[key] = signed
            else:
                notices[key] = CHANGED

    for key in content:
        evaluate(key)
    content['conclusion'] = [model, {key: [s['signed_by'], s['signer_name'], s['image_sha256']]
                                    for key, s in signatures.items()}]
    evaluate('conclusion')
    return content, signatures, notices


def store_section(c, record, key, fields, u, stamp):
    c.execute('''INSERT INTO ksk_m03_sections(member_id,section,data,entered_by,entered_at) VALUES(?,?,?,?,?)
        ON CONFLICT(member_id,section) DO UPDATE SET data=excluded.data,entered_by=excluded.entered_by,
        entered_at=excluded.entered_at''', (record['member_id'], key, json.dumps(fields, ensure_ascii=False), u['id'], stamp))


def roster_admin(member, patient, group):
    return clean_fields('admin', {
        'name': member['full_name'], 'sex': member['sex'], 'birth': member['date_of_birth'],
        'document': member['document_number'], 'ethnicity': patient['ethnicity'] or '',
        'province': patient['province'] or '', 'commune': patient['commune'] or '',
        'address': patient['address_detail'] or patient['address'] or '',
        'occupation': patient['occupation'] or '', 'workplace': group['company'],
        'reason': REASONS[0], 'payer': 'Hợp đồng doanh nghiệp',
    }, group['exam_date'])


def create_record(c, member, group, u, stamp):
    patient = get_row(c, 'SELECT * FROM patients WHERE id=?', (member['patient_id'],), 'Không tìm thấy bệnh nhân')
    profile = read_profile(c)
    data = roster_admin(member, patient, group)
    updated = c.execute('''UPDATE ksk_m03_settings SET last_number=last_number+1 WHERE id=1 AND symbol<>''
        RETURNING last_number,symbol''').fetchone()
    if not updated:
        raise HTTPException(409, 'Quản trị cần đặt ký hiệu GKSK trong Cài đặt trước khi tạo hồ sơ')
    c.execute('''INSERT INTO ksk_m03_records(member_id,number,symbol,exam_date,facility_name,governing_body,created_by,created_at)
        VALUES(?,?,?,?,?,?,?,?)''', (member['id'], updated['last_number'], updated['symbol'], group['exam_date'],
                                     profile['name'] or 'Phòng khám đa khoa Minh Đức', profile['governing_body'], u['id'], stamp))
    record = record_row(c, member['id'])
    store_section(c, record, 'admin', data, u, stamp)
    return record


def visible_sections(admin):
    return ('admin', 'history', 'physical', *visible_clinical(admin), ancillary_section(admin), 'conclusion')


def view_record(c, record, permissions, u):
    entries, values = section_rows(c, record)
    model = printed_model(record, values)
    content, signatures, notices = signing_snapshot(c, record, model)
    visible = visible_sections(values['admin'])
    name = printed_name(c, u['id']) if permissions['examine'] or permissions['conclude'] else ''
    fields = {key: values.get(key, {}) for key in visible}
    fields['admin']['age'] = age_at(fields['admin']['birth'], record['exam_date'])
    if fields['admin']['sex'] != 'Nữ':
        fields['history'] = {k: v for k, v in fields['history'].items() if k not in ('pregnancy', 'pregnancy_detail')}
    can_edit = {key: section_access(permissions, key) and not record['locked_at'] for key in visible}
    states = {}
    for key in visible:
        item = entries.get(key, {})
        signed = signatures.get(key, {})
        states[key] = {k: item.get(k) for k in ('entered_at', 'entered_by', 'entered_name')}
        states[key].update({k: signed.get(k) for k in ('signed_at', 'signed_by', 'signer_name')})
        states[key]['notice'] = notices.get(key, '')
        if key in SIGNABLE and can_edit[key] and item:
            states[key]['content_hash'] = digest([content[key], name])
    return {'member_id': record['member_id'], 'visit_id': record['visit_id'],
            'allergy_text': None, **allergy_fields(record['patient_allergies']),
            'patient_code': record['patient_code'], 'number': model['number'],
            'exam_date': record['exam_date'], 'revision': record['revision'], 'locked_at': record['locked_at'],
            'can_unlock': bool(record['locked_at'] and permissions['conclude']),
            'editable': can_edit, 'fields': fields, 'states': states, 'ancillary': model['ancillary'],
            'latest_results': results_for(c, record) if model['ancillary'] == 'periodic' else [],
            'progress': group_progress(c, record['group_id'])}


def ensure_edit(record, permissions, key, values):
    if not section_access(permissions, key):
        raise HTTPException(403, 'Bạn không được phân công thực hiện mục này')
    if key not in visible_sections(values['admin']):
        raise HTTPException(422, 'Mục này không áp dụng cho người khám hoặc lý do khám hiện tại')
    if record['locked_at']:
        raise HTTPException(409, 'Hồ sơ đã khóa sau khi ký kết luận')


def ensure_revision(record, data):
    if record['revision'] != data.revision:
        raise HTTPException(409, RELOAD)


def install_mau03(app, db, principal, require, audit, now, ensure_doctor):
    @contextmanager
    def write(u, roles=ACCESS_ROLES):
        with db(True) as c:
            current = require_current_roles(c, u, *roles)
            yield c, current

    @contextmanager
    def read(u, roles=ACCESS_ROLES):
        require(u, *roles)
        with db() as c:
            # Metadata, the text of all sections and their signatures describe one revision.
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ' if isinstance(c, PGConnection) else 'BEGIN')
            yield c

    def log(c, u, name, kind, oid, details):
        value = json.dumps(details, ensure_ascii=False)
        audit(c, u, 'ksk_m03_' + name, kind, oid, value, details_limit=len(value))

    def update_record(c, record, values, *, lock):
        model = printed_model(record, values)
        _, signatures, _ = signing_snapshot(c, record, model)
        c.execute('''UPDATE ksk_m03_records SET revision=revision+1,locked_at=?,ancillary=?,conclusion_valid=?
            WHERE member_id=?''', (lock, model['ancillary'], int('conclusion' in signatures), record['member_id']))
        return record_row(c, record['member_id'])

    @app.get(PREFIX + '/settings')
    def settings(u=Depends(principal)):
        with read(u, ('admin',)) as c:
            return dict(c.execute('SELECT symbol FROM ksk_m03_settings WHERE id=1').fetchone())

    @app.put(PREFIX + '/settings')
    def save_settings(data: Settings, u=Depends(principal)):
        with write(u, ('admin',)) as (c, _):
            old = c.execute('SELECT symbol FROM ksk_m03_settings WHERE id=1').fetchone()[0]
            if old != data.symbol:
                c.execute('UPDATE ksk_m03_settings SET symbol=? WHERE id=1', (data.symbol,))
                log(c, u, 'settings', 'ksk_m03_settings', 1, {'old': old, 'new': data.symbol})
            return data.model_dump()

    @app.get(PREFIX + '/groups')
    def groups(u=Depends(principal)):
        with read(u) as c:
            sql = GROUP_SQL
            args = ()
            if not set(ROLES).intersection(u['roles']):
                sql += ''' WHERE EXISTS (SELECT 1 FROM ksk_m03_assignments a WHERE a.group_id=g.id AND a.conclusion_doctor=?)
                    OR EXISTS (SELECT 1 FROM ksk_m03_examiners e WHERE e.group_id=g.id AND e.doctor_id=?)'''
                args = (u['id'], u['id'])
            return [dict(row) for row in c.execute(sql + ' ORDER BY g.exam_date DESC,g.id DESC', args)]

    @app.get(PREFIX + '/groups/{group_id}')
    def group(group_id: int, u=Depends(principal)):
        with read(u) as c:
            permissions = group_access(c, group_id, u, u['roles'])
            data = dict(get_row(c, GROUP_SQL + ' WHERE g.id=?', (group_id,), 'Không tìm thấy đoàn khám'))
            data['permissions'] = permissions
            data['progress'] = group_progress(c, group_id)
            data['assignment'] = assignment_data(c, group_id)
            data['form'] = META
            if permissions['manage']:
                data['doctors'] = [dict(row) for row in c.execute('''SELECT u.id,u.full_name FROM users u
                    JOIN user_roles r ON r.user_id=u.id WHERE r.role='doctor' AND u.active=1 ORDER BY u.full_name,u.id''')]
            return data

    @app.put(PREFIX + '/groups/{group_id}/assignment')
    def assign(group_id: int, data: Assignment, u=Depends(principal)):
        with write(u, ROLES) as (c, _):
            group_row(c, group_id)
            examiners = sorted(set(data.examiners))
            for doctor in set(examiners) | {data.conclusion_doctor}:
                ensure_doctor(c, doctor)
            before = assignment_data(c, group_id)
            stamp = now()
            c.execute('''INSERT INTO ksk_m03_assignments(group_id,conclusion_doctor,document_number,document_date,assigned_by,assigned_at)
                VALUES(?,?,?,?,?,?) ON CONFLICT(group_id) DO UPDATE SET conclusion_doctor=excluded.conclusion_doctor,
                document_number=excluded.document_number,document_date=excluded.document_date,
                assigned_by=excluded.assigned_by,assigned_at=excluded.assigned_at''',
                      (group_id, data.conclusion_doctor, data.document_number, data.document_date, u['id'], stamp))
            c.execute('DELETE FROM ksk_m03_examiners WHERE group_id=?', (group_id,))
            c.executemany('INSERT INTO ksk_m03_examiners(group_id,doctor_id) VALUES(?,?)', [(group_id, i) for i in examiners])
            after = assignment_data(c, group_id)
            log(c, u, 'assigned', 'ksk_group', group_id, {'old': before, 'new': after})
            return after

    @app.post(PREFIX + '/groups/{group_id}/open')
    def open_record(group_id: int, data: OpenRecord, u=Depends(principal)):
        with write(u) as (c, roles):
            permissions = group_access(c, group_id, u, roles)
            group = get_row(c, GROUP_SQL + ' WHERE g.id=?', (group_id,), 'Không tìm thấy đoàn khám')
            code = data.code.upper() if data.code else None
            code_member_id = explicit_member_id(code or '')
            if code is None and data.member_id is None:
                raise HTTPException(422, 'Cần nhập mã hoặc chọn thành viên trong đoàn')
            if code is None or code_member_id is not None:
                matches = c.execute('SELECT * FROM ksk_members WHERE group_id=? AND id=?',
                                    (group_id, code_member_id if code is not None else data.member_id)).fetchall()
                missing = 'Không tìm thấy thành viên trong đoàn này'
            else:
                matches = c.execute('''SELECT m.* FROM ksk_members m JOIN patients p ON p.id=m.patient_id
                    WHERE m.group_id=? AND (UPPER(p.code)=? OR UPPER(m.employee_code)=?) LIMIT 2''',
                                    (group_id, code, code)).fetchall()
                missing = 'Không tìm thấy mã người khám trong đoàn này'
            if code is not None and data.member_id is not None:
                if len(matches) != 1 or matches[0]['id'] != data.member_id:
                    raise HTTPException(409, 'Mã người khám và thành viên đã chọn không cùng chỉ một người trong đoàn')
            if not matches:
                raise HTTPException(404, missing)
            if len(matches) > 1:
                raise HTTPException(409, 'Mã trùng trong đoàn, kiểm tra lại mã người bệnh và mã nhân viên')
            member = matches[0]
            record = c.execute(RECORD_SQL, (member['id'],)).fetchone()
            if not record:
                record = create_record(c, member, group, u, now())
                log(c, u, 'created', 'ksk_m03', member['id'], {'number': record['number'], 'group_id': group_id})
            return view_record(c, record, permissions, u)

    @app.get(PREFIX + '/records/{member_id}')
    def get_record(member_id: int, u=Depends(principal)):
        with read(u) as c:
            record = record_row(c, member_id)
            permissions = group_access(c, record['group_id'], u, u['roles'])
            return view_record(c, record, permissions, u)

    @app.put(PREFIX + '/records/{member_id}/sections/{key}')
    def save_section(member_id: int, key: str, data: Save, u=Depends(principal)):
        with write(u) as (c, roles):
            record = record_row(c, member_id)
            permissions = group_access(c, record['group_id'], u, roles)
            _, values = section_rows(c, record)
            ensure_edit(record, permissions, key, values)
            ensure_revision(record, data)
            fields = clean_fields(key, data.fields, record['exam_date'])
            if key == 'history' and values['admin']['sex'] != 'Nữ':
                old = values.get('history', {})
                fields.update({k: old.get(k, '') for k in ('pregnancy', 'pregnancy_detail')})
            if key == 'periodic':
                fields['results'] = results_for(c, record)
            before = values.get(key, {})
            if fields != before and (key in values or key == 'periodic' or any(fields.values())):
                changes = [k for k, value in fields.items() if value != before.get(k, '')]
                store_section(c, record, key, fields, u, now())
                values[key] = fields
                record = update_record(c, record, values, lock=None)
                log(c, u, 'saved', 'ksk_m03', member_id, {'section': key, 'fields': changes, 'revision': record['revision']})
            return view_record(c, record, permissions, u)

    @app.post(PREFIX + '/records/{member_id}/sections/{key}/sign')
    def sign(member_id: int, key: str, data: SignInput, u=Depends(principal)):
        if key not in SIGNABLE:
            raise HTTPException(422, 'Mục này không có chữ ký bác sĩ')
        with read(u, ('doctor',)) as c:
            record = record_row(c, member_id)
            permissions = group_access(c, record['group_id'], u, u['roles'])
            _, values = section_rows(c, record)
            ensure_edit(record, permissions, key, values)
            account = c.execute('SELECT salt,password_hash FROM users WHERE id=? AND active=1', (u['id'],)).fetchone()
        if not account or not verify(data.password, account['salt'], account['password_hash']):
            raise HTTPException(403, 'Mật khẩu xác nhận không đúng')
        with write(u, ('doctor',)) as (c, roles):
            record = record_row(c, member_id)
            permissions = group_access(c, record['group_id'], u, roles)
            _, values = section_rows(c, record)
            ensure_edit(record, permissions, key, values)
            current = c.execute('SELECT salt,password_hash FROM users WHERE id=?', (u['id'],)).fetchone()
            if dict(account) != dict(current):
                raise HTTPException(409, 'Tài khoản vừa thay đổi, đăng nhập lại trước khi ký')
            if key not in values or (key in (*CLINICAL, 'conclusion') and not values[key].get('grade')):
                raise HTTPException(422, 'Cần lưu nội dung và phân loại trước khi ký')
            if key == 'conclusion' and not values[key].get('health'):
                raise HTTPException(422, 'Cần nhập tình trạng sức khỏe trước khi ký kết luận')
            if key == 'periodic' and values[key]['results'] != results_for(c, record):
                raise HTTPException(409, 'Kết quả chỉ định đã thay đổi, hãy lưu lại mục III trước khi ký')
            model = printed_model(record, values)
            content, _, _ = signing_snapshot(c, record, model)
            signer = printed_name(c, u['id'])
            proof = digest([content[key], signer])
            if not compare_digest(proof, data.content_hash):
                raise HTTPException(409, RELOAD)
            image = c.execute('SELECT image FROM user_signatures WHERE user_id=?', (u['id'],)).fetchone()
            if not image:
                raise HTTPException(409, 'Chưa có ảnh chữ ký của tài khoản, liên hệ quản trị tải ảnh lên')
            stamp = now()
            picture = bytes(image['image'])
            image_hash = sha256(picture).hexdigest()
            c.execute('''INSERT INTO ksk_m03_signatures(member_id,section,signed_by,signed_at,signer_name,content_hash,image_sha256,image)
                VALUES(?,?,?,?,?,?,?,?)''', (member_id, key, u['id'], stamp, signer, proof, image_hash, picture))
            record = update_record(c, record, values, lock=stamp if key == 'conclusion' else None)
            log(c, u, 'signed', 'ksk_m03', member_id, {'section': key, 'content_hash': proof,
                                                       'image_sha256': image_hash})
            return view_record(c, record, permissions, u)

    @app.post(PREFIX + '/records/{member_id}/unlock')
    def unlock(member_id: int, data: Unlock, u=Depends(principal)):
        with write(u, ('doctor',)) as (c, roles):
            record = record_row(c, member_id)
            permissions = group_access(c, record['group_id'], u, roles)
            if not permissions['conclude']:
                raise HTTPException(403, 'Chỉ bác sĩ kết luận được mở khóa hồ sơ')
            ensure_revision(record, data)
            if not record['locked_at']:
                raise HTTPException(409, 'Hồ sơ đang mở')
            _, values = section_rows(c, record)
            record = update_record(c, record, values, lock=None)
            reason = re.sub(r'\b(?:[A-Za-z]{0,3})\d{6,}\b', '[đã ẩn]', data.reason)
            log(c, u, 'unlocked', 'ksk_m03', member_id, {'reason': reason, 'revision': record['revision']})
            return view_record(c, record, permissions, u)

    @app.get(PREFIX + '/records/{member_id}/pdf')
    def pdf(member_id: int, paper: bool = False, u=Depends(principal)):
        with read(u) as c:
            record = record_row(c, member_id)
            group_access(c, record['group_id'], u, u['roles'])
            _, values = section_rows(c, record)
            model = printed_model(record, values, paper=paper)
            _, signatures, notices = ({}, {}, {}) if paper else signing_snapshot(c, record, model, include_images=True)
        output = render(model, signatures, notices, paper=paper)
        name = f"Mau-03-{record['number']:06d}{'-ghi-tay' if paper else ''}.pdf"
        return Response(output, media_type='application/pdf', headers={
            'Content-Disposition': f'attachment; filename="{name}"', 'Cache-Control': 'no-store'})
