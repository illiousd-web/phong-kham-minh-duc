"""Xem trước và nhập danh sách đoàn từ Excel trong bộ nhớ."""
from collections import defaultdict
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

from fastapi import Depends, HTTPException, Request
from fastapi.responses import Response
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from .ksk import Member, ROLES, group_row, inserted_id, require_editable_roster
from .price_import import MAX_BYTES, MAX_ROWS, clean, key

COLUMNS = {
    'full_name': 'Họ tên', 'date_of_birth': 'Ngày sinh', 'sex': 'Giới',
    'document_number': 'Số CCCD/định danh', 'phone': 'Điện thoại',
    'employee_code': 'Mã nhân viên', 'department': 'Bộ phận', 'package_name': 'Gói',
}
PROFILE_FIELDS = ('full_name', 'date_of_birth', 'sex', 'phone')
SHEET = 'DANH_SACH'
MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def template_bytes():
    book = Workbook()
    sheet = book.active
    sheet.title = SHEET
    sheet.append(['Điền từ dòng 3. Ngày sinh theo ngày/tháng/năm. Gói ghi đúng tên đã tạo trong hợp đồng. Số giấy tờ nhập dạng văn bản.'])
    sheet.append(list(COLUMNS.values()))
    for index, header in enumerate(sheet[2], 1):
        header.font = Font(bold=True, color='FFFFFF')
        header.fill = PatternFill('solid', fgColor='008249')
        column = sheet.column_dimensions[get_column_letter(index)]
        column.width = 27
        column.number_format = '@'
    sheet.freeze_panes = 'A3'
    out = BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


def text_value(value):
    if isinstance(value, datetime):
        value = value.date()
    return value.isoformat() if isinstance(value, date) else clean(value)


def read_sheet(sheet):
    rows = []
    headers = None
    sheet.reset_dimensions()
    for number, cells in enumerate(sheet.iter_rows(max_col=len(COLUMNS) + 1), 1):
        if number > MAX_ROWS + 2:
            raise HTTPException(422, 'Tệp vượt giới hạn 2.000 dòng dữ liệu')
        values = [cell.value for cell in cells]
        if all(value in (None, '') for value in values):
            continue
        if headers is None:
            if number == 1 and sum(value not in (None, '') for value in values) == 1:
                continue
            headers = [clean(value) for value in values if value not in (None, '')]
            if tuple(values[:len(COLUMNS)]) != tuple(COLUMNS.values()) or len(headers) != len(COLUMNS):
                raise HTTPException(422, 'Tiêu đề cần đúng thứ tự và đủ tám cột của tệp mẫu')
            continue
        raw = {field: text_value(value) for field, value in zip(COLUMNS, values)}
        reasons = []
        if any(cell.data_type in ('f', 'e') for cell in cells[:len(COLUMNS)]):
            reasons.append('Không dùng công thức hoặc ô lỗi; hãy dán giá trị')
        if values[-1] not in (None, ''):
            reasons.append('Có dữ liệu ngoài tám cột của tệp mẫu')
        if values[4] is not None and not isinstance(values[4], str):
            reasons.append('Điện thoại phải ở dạng văn bản để giữ số 0 đầu')
        raw['sex'] = {'nam': 'Nam', 'nữ': 'Nữ', 'nu': 'Nữ', 'khác': 'Khác', 'khac': 'Khác'}.get(
            key(raw['sex']), raw['sex'])
        try:
            data = Member(**raw).model_dump()
        except ValidationError as exc:
            data = {field: value[:180] for field, value in raw.items()}
            for error in exc.errors(include_input=False):
                reasons.append(f"{COLUMNS[error['loc'][0]]} thiếu hoặc không hợp lệ")
        rows.append({'row': number, 'data': data, 'reasons': reasons})
    if not rows:
        raise HTTPException(422, 'Tệp chưa có danh sách người khám')
    return rows


def read_rows(content):
    try:
        with ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > 100 or sum(entry.file_size for entry in entries) > 16 * 1024 * 1024:
                raise HTTPException(422, 'Tệp Excel có nội dung giải nén quá lớn')
            types = archive.read('[Content_Types].xml')
            if (b'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml' not in types
                    or any('vbaproject' in entry.filename.casefold() for entry in entries)):
                raise HTTPException(415, 'Chỉ nhận tệp .xlsx, không nhận tệp có macro')
            for entry in entries:
                if entry.filename.endswith(('.xml', '.rels')):
                    xml = archive.read(entry)
                    if b'<!DOCTYPE' in xml or b'<!ENTITY' in xml:
                        raise HTTPException(422, 'Tệp Excel có khai báo XML không được phép')
        book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
        try:
            if book.sheetnames != [SHEET]:
                raise HTTPException(422, 'Dùng tệp mẫu có đúng một trang DANH_SACH')
            return read_sheet(book[SHEET])
        finally:
            book.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, 'Không đọc được tệp .xlsx; kiểm tra tệp mẫu và định dạng') from exc


def matched_patients(c, documents):
    patients = defaultdict(list)
    for offset in range(0, len(documents), 400):
        batch = documents[offset:offset + 400]
        slots = ','.join('?' for _ in batch)
        keys = set(batch)
        passports = [value for value in batch if not value.isdigit()]
        sql = f"document_number IN ({slots}) OR citizen_id IN ({slots})"
        args = [*batch, *batch]
        if passports:
            markers = ','.join('?' for _ in passports)
            sql += f" OR UPPER(document_number) IN ({markers}) OR UPPER(citizen_id) IN ({markers})"
            args += [*passports, *passports]
        for p in c.execute(f'''SELECT id,code,full_name,date_of_birth,sex,phone,document_number,citizen_id
            FROM patients WHERE {sql} ORDER BY id''', args):
            values = {(p[column] or '').upper() for column in ('document_number', 'citizen_id')}
            for value in values & keys:
                patients[value].append(p)
    return patients


def profile_differences(data, patient):
    differences = {}
    for field in PROFILE_FIELDS:
        old = clean(patient[field])
        if key(old) != key(data[field]):
            differences[field] = {'label': COLUMNS[field], 'profile': old}
    return differences


def roster_preview(c, group, incoming):
    packages = {p['name_key']: p['id'] for p in c.execute(
        'SELECT id,name_key FROM ksk_packages WHERE contract_id=?', (group['contract_id'],))}
    docs = sorted({row['data']['document_number'] for row in incoming if not row['reasons']})
    patients = matched_patients(c, docs)
    roster = list(c.execute('SELECT patient_id,document_number FROM ksk_members WHERE group_id=?', (group['id'],)))
    seen_docs = {row['document_number'].upper() for row in roster}
    seen_patients = {row['patient_id'] for row in roster}
    for row in incoming:
        data = row['data']
        doc = data['document_number']
        choices = patients[doc]
        package_id = packages.get(key(data['package_name']))
        row.update(package_id=package_id, patient_id=None, patient_code=None, differences={})
        if not package_id:
            row['reasons'].append('Tên gói không có trong hợp đồng')
        if not row['reasons'] and data['date_of_birth'] > group['exam_date']:
            row['reasons'].append('Ngày sinh sau ngày khám của đoàn')
        if len(choices) > 1:
            row['reasons'].append('Số định danh khớp nhiều hồ sơ; cần kiểm tra trước khi nhập')
        if row['reasons']:
            row['status'] = 'LỖI'
            continue
        if doc in seen_docs or (choices and choices[0]['id'] in seen_patients):
            row['status'] = 'TRÙNG'
            row['reasons'].append('Người này đã có trong đoàn hoặc đã xuất hiện ở dòng trên')
            continue
        seen_docs.add(doc)
        row['status'] = 'THÊM'
        if choices:
            patient = choices[0]
            seen_patients.add(patient['id'])
            row.update(patient_id=patient['id'], patient_code=patient['code'], differences=profile_differences(data, patient))
            row['reasons'].append('Nối hồ sơ ' + (patient['code'] or '#' + str(patient['id'])))
            if row['differences']:
                fields = ', '.join(item['label'] for item in row['differences'].values())
                row['reasons'].append('Khác hồ sơ: ' + fields)
        else:
            row['reasons'].append('Tạo hồ sơ bệnh nhân')
    counts = {status: sum(row['status'] == status for row in incoming) for status in ('THÊM', 'TRÙNG', 'LỖI')}
    fingerprint = sha256(json.dumps([dict(group), incoming], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {'rows': incoming, 'counts': counts, 'preview_id': fingerprint,
            'can_confirm': bool(counts['THÊM'] and not counts['LỖI'])}


def insert_member(c, group, row, now):
    data = row['data']
    patient_id = row['patient_id']
    doc = data['document_number']
    if patient_id is None:
        citizen_id = doc if doc.isdigit() else None
        document_type = 'identity' if citizen_id else 'passport'
        c.execute('''INSERT INTO patients(full_name,date_of_birth,sex,phone,citizen_id,document_type,document_number,created_at)
            VALUES(?,?,?,?,?,?,?,?)''',
                  (data['full_name'], data['date_of_birth'], data['sex'], data['phone'] or None,
                   citizen_id, document_type, doc, now()))
        patient_id = inserted_id(c)
        c.execute('UPDATE patients SET code=? WHERE id=?', (f'MD{patient_id:06d}', patient_id))
    values = [data[field] for field in COLUMNS if field != 'package_name']
    c.execute('''INSERT INTO ksk_members(group_id,contract_id,package_id,patient_id,full_name,date_of_birth,sex,
        document_number,phone,employee_code,department,differences) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
              (group['id'], group['contract_id'], row['package_id'], patient_id, *values,
               json.dumps(row['differences'], ensure_ascii=False)))
    return inserted_id(c)


def install_import(app, db, principal, require, write, audit, now):
    path = '/api/ksk/groups/{group_id}/import'

    @app.get('/api/ksk/import/template')
    def template(u=Depends(principal)):
        require(u, *ROLES)
        return Response(template_bytes(), media_type=MIME,
                        headers={'Content-Disposition': 'attachment; filename="DANH_SACH_KSK.xlsx"'})

    def process(group_id, u, content, expected):
        rows = read_rows(content)
        if expected is None:
            with db() as c:
                return roster_preview(c, group_row(c, group_id), rows)
        with write(u) as c:
            group = group_row(c, group_id)
            require_editable_roster(group)
            result = roster_preview(c, group, rows)
            if result['counts']['LỖI']:
                raise HTTPException(422, 'Tệp có dòng lỗi. Hãy sửa và xem trước lại')
            if expected != result['preview_id']:
                raise HTTPException(409, 'Tệp hoặc dữ liệu đã thay đổi. Hãy xem trước lại')
            for row in result['rows']:
                if row['status'] == 'THÊM':
                    member_id = insert_member(c, group, row, now)
                    audit(c, u, 'ksk_member_added', 'ksk_member', member_id,
                          json.dumps({'group_id': group['id'], 'source': 'excel', 'preview_id': expected}))
            audit(c, u, 'ksk_roster_imported', 'ksk_group', group_id,
                  json.dumps({'rows': len(rows), 'preview_id': expected, **result['counts']}, ensure_ascii=False))
            return {'added': result['counts']['THÊM'], 'duplicates': result['counts']['TRÙNG']}

    async def upload(group_id, request, u, confirm):
        require(u, *ROLES)
        if not request.headers.get('x-file-name', '').casefold().endswith('.xlsx'):
            raise HTTPException(415, 'Chỉ nhận tệp .xlsx')
        expected = request.headers.get('x-preview-id') if confirm else None
        if confirm and not expected:
            raise HTTPException(422, 'Cần xem trước tệp trước khi xác nhận')
        content = bytearray()
        async for chunk in request.stream():
            if len(content) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, 'Tệp vượt giới hạn 2 MB')
            content.extend(chunk)
        return await run_in_threadpool(process, group_id, u, bytes(content), expected)

    @app.post(path + '/preview')
    async def preview(group_id: int, request: Request, u=Depends(principal)):
        return await upload(group_id, request, u, False)

    @app.post(path + '/confirm')
    async def confirm(group_id: int, request: Request, u=Depends(principal)):
        return await upload(group_id, request, u, True)
