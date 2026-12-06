"""Group progress, handover and exports for corporate screening."""
from contextlib import contextmanager
import json
from typing import Literal

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import Field, field_validator, model_validator

from .database import PGConnection
from .ksk import ID, ROLES, get_row, group_row, require_billing_open, required_date
from .ksk_k3a_exports import SIGNED, batch_pdf, company_report, pdf_download, select_members
from .ksk_mau03 import ACCESS_ROLES, GROUP_SQL, Input, group_access
from .resources import export_slot
from .self_review import require_current_roles

PREFIX = '/api/ksk/k3a'
GROUP = PREFIX + '/groups/{group_id}'
PRINT_NAMES = {'guide': 'phieu-chi-dan', 'paper': 'mau-03-ghi-tay', 'results': 'ket-qua-mau-03'}
Stage = Literal['total', 'absent', 'admitted', 'lab', 'physical', 'clinical', 'ancillary', 'signed',
                'delivered', 'pending_delivery']
STAGES = ('total', 'absent', 'admitted', 'lab', 'physical', 'clinical', 'ancillary', 'signed',
          'delivered', 'pending_delivery')
PROGRESS_SQL = f'''WITH members AS (
    SELECT m.id,m.full_name,m.employee_code,p.code AS patient_code,pkg.name AS package_name
    FROM ksk_members m JOIN patients p ON p.id=m.patient_id JOIN ksk_packages pkg ON pkg.id=m.package_id
    WHERE m.group_id=?
), clinical AS (
    SELECT DISTINCT s.member_id FROM ksk_m03_sections s JOIN members m ON m.id=s.member_id
    WHERE s.section NOT IN ('admin','history','physical','periodic','classification','conclusion')
), labs AS (
    SELECT DISTINCT a.member_id FROM ksk_admissions a JOIN members m ON m.id=a.member_id
    JOIN orders o ON o.visit_id=a.visit_id
    WHERE o.category='lab' AND o.status='approved'
        AND (TRIM(COALESCE(o.result_text,''))<>'' OR COALESCE(o.file_name,'')<>'')
), progress AS (
    SELECT m.*, a.visit_id, 1 AS total, COALESCE(ab.active,0) AS absent,
        CASE WHEN a.member_id IS NOT NULL THEN 1 ELSE 0 END AS admitted,
        CASE WHEN lab.member_id IS NOT NULL THEN 1 ELSE 0 END AS lab,
        CASE WHEN i.member_id IS NOT NULL THEN 1 ELSE 0 END AS physical,
        CASE WHEN ii.member_id IS NOT NULL THEN 1 ELSE 0 END AS clinical,
        CASE WHEN iii.member_id IS NOT NULL THEN 1 ELSE 0 END AS ancillary,
        CASE WHEN {SIGNED} THEN 1 ELSE 0 END AS signed,
        CASE WHEN d.member_id IS NOT NULL THEN 1 ELSE 0 END AS delivered,
        CASE WHEN {SIGNED} AND d.member_id IS NULL THEN 1 ELSE 0 END AS pending_delivery,
        CASE WHEN ab.active=1 THEN ab.reason ELSE '' END AS absence_reason,
        d.returned_on,d.method,d.recipient,d.notes
    FROM members m LEFT JOIN ksk_absences ab ON ab.member_id=m.id
    LEFT JOIN ksk_admissions a ON a.member_id=m.id LEFT JOIN labs lab ON lab.member_id=m.id
    LEFT JOIN ksk_m03_records r ON r.member_id=m.id
    LEFT JOIN ksk_m03_sections i ON i.member_id=m.id AND i.section='physical'
    LEFT JOIN clinical ii ON ii.member_id=m.id
    LEFT JOIN ksk_m03_sections iii ON iii.member_id=m.id AND iii.section=r.ancillary
    LEFT JOIN ksk_deliveries d ON d.member_id=m.id
) '''


class Selection(Input):
    member_ids: list[ID] | None = Field(default=None, min_length=1, max_length=300)


class Print(Selection):
    kind: Literal['guide', 'paper', 'results']


class Delivery(Selection):
    returned_on: str
    method: Literal['direct', 'company', 'other']
    recipient: str = Field(min_length=1, max_length=180)
    notes: str = Field(default='', max_length=500)

    _returned_on = field_validator('returned_on')(required_date)


class Absence(Input):
    absent: bool
    reason: str = Field(default='', max_length=300)

    @model_validator(mode='after')
    def require_reason(self):
        if self.absent and not self.reason:
            raise ValueError('Cần nhập lý do vắng')
        return self


def install_k3a(app, db, principal, require, audit, now):
    @contextmanager
    def read(u, roles=ROLES):
        require(u, *roles)
        with db() as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ' if isinstance(c, PGConnection) else 'BEGIN')
            yield c

    @contextmanager
    def write(u):
        with db(True) as c:
            require_current_roles(c, u, *ROLES)
            yield c

    def log(c, u, event, member_id, details):
        entry = json.dumps(details, ensure_ascii=False)
        audit(c, u, event, 'ksk_member', member_id, entry, details_limit=len(entry))

    @app.get(GROUP + '/progress')
    def progress(group_id: int, stage: Stage | None = None, u=Depends(principal)):
        with read(u, ACCESS_ROLES) as c:
            data = dict(get_row(c, GROUP_SQL + ' WHERE g.id=?', (group_id,), 'Không tìm thấy đoàn khám'))
            permissions = group_access(c, group_id, u, u['roles'])
            fields = ','.join(f'COALESCE(SUM({key}),0) AS {key}' for key in STAGES)
            data['counts'] = dict(c.execute(PROGRESS_SQL + 'SELECT ' + fields + ' FROM progress', (group_id,)).fetchone())
            data['manage'] = permissions['manage']
            if permissions['manage']:
                group = group_row(c, group_id)
                data['contract_id'] = group['contract_id']
                data['billing_closed'] = bool(group['billing_closed'])
            if stage is not None:
                columns = 'id,id AS member_id,visit_id,full_name,patient_code,employee_code,package_name,absent,admitted,signed,delivered'
                if permissions['manage']:
                    columns += ',absence_reason,returned_on,method,recipient,notes'
                data['members'] = [dict(row) for row in c.execute(
                    PROGRESS_SQL + f'SELECT {columns} FROM progress WHERE {stage}=1 ORDER BY id', (group_id,))]
            return data

    @app.put(GROUP + '/members/{member_id}/absence')
    def absence(group_id: int, member_id: int, data: Absence, u=Depends(principal)):
        with write(u) as c:
            require_billing_open(group_row(c, group_id)['billing_closed'])
            row = get_row(c, '''SELECT a.visit_id,COALESCE(ab.active,0) AS absent,ab.reason FROM ksk_members m
                LEFT JOIN ksk_admissions a ON a.member_id=m.id LEFT JOIN ksk_absences ab ON ab.member_id=m.id
                WHERE m.group_id=? AND m.id=?''', (group_id, member_id), 'Không tìm thấy người trong đoàn')
            if row['visit_id']:
                raise HTTPException(409, 'Người đã tiếp nhận không thể thay đổi trạng thái vắng')
            reason = data.reason if data.absent else ''
            if bool(row['absent']) != data.absent or (data.absent and row['reason'] != reason):
                c.execute('''INSERT INTO ksk_absences(member_id,active,reason,updated_at,updated_by) VALUES(?,?,?,?,?)
                    ON CONFLICT(member_id) DO UPDATE SET active=excluded.active,reason=excluded.reason,
                    updated_at=excluded.updated_at,updated_by=excluded.updated_by''',
                          (member_id, int(data.absent), reason, now(), u['id']))
                log(c, u, 'ksk_absent' if data.absent else 'ksk_absence_cleared', member_id,
                    {'group_id': group_id, 'reason': reason or row['reason']})
            return {'absent': data.absent}

    @app.post(GROUP + '/delivery')
    def delivery(group_id: int, data: Delivery, u=Depends(principal)):
        with write(u) as c:
            group_row(c, group_id)
            rows = list(select_members(c, f'''SELECT m.id, {SIGNED} AS signed, d.member_id AS delivered
                FROM ksk_members m LEFT JOIN ksk_m03_records r ON r.member_id=m.id
                LEFT JOIN ksk_deliveries d ON d.member_id=m.id WHERE m.group_id=?''', (group_id,), data.member_ids))
            unsigned = sum(not row['signed'] for row in rows)
            if data.member_ids is not None and unsigned:
                raise HTTPException(409, 'Chỉ ghi nhận trả kết quả cho hồ sơ đã ký và khóa kết luận')
            stamp = now()
            count = 0
            for row in rows:
                if row['signed'] and not row['delivered']:
                    c.execute('''INSERT INTO ksk_deliveries(member_id,returned_on,method,recipient,notes,recorded_at,recorded_by)
                        VALUES(?,?,?,?,?,?,?)''', (row['id'], data.returned_on, data.method, data.recipient, data.notes, stamp, u['id']))
                    log(c, u, 'ksk_delivered', row['id'], {'group_id': group_id, 'returned_on': data.returned_on,
                                                          'method': data.method, 'recipient': data.recipient,
                                                          'notes': data.notes})
                    count += 1
            return {'delivered': count, 'unsigned': unsigned, 'already_delivered': sum(bool(row['delivered']) for row in rows)}

    @app.post(GROUP + '/print')
    @export_slot
    def print_group(group_id: int, data: Print, u=Depends(principal)):
        with read(u) as c:
            group = dict(get_row(c, GROUP_SQL + ' WHERE g.id=?', (group_id,), 'Không tìm thấy đoàn khám'))
            group['contract_id'] = group_row(c, group_id)['contract_id']
            output = batch_pdf(c, group, data.kind, data.member_ids)
        return pdf_download(output, f'KSK-doan-{group_id}-{PRINT_NAMES[data.kind]}.pdf')

    @app.get(PREFIX + '/report/{scope}/{scope_id}')
    @export_slot
    def report(scope: Literal['group', 'contract'], scope_id: int, fmt: Literal['pdf', 'xlsx'] = 'pdf',
               include_people: bool = False, u=Depends(principal)):
        with read(u) as c:
            output = company_report(c, scope, scope_id, fmt, include_people)
        scope_name = 'doan' if scope == 'group' else 'hop-dong'
        name = f'Bao-cao-KSK-{scope_name}-{scope_id}.{fmt}'
        if fmt == 'pdf':
            return pdf_download(output, name)
        return Response(output, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': f'attachment; filename="{name}"', 'Cache-Control': 'no-store'})
