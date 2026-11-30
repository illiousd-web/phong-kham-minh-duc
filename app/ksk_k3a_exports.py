"""Offline PDFs and the employer's occupational health totals."""
from collections import Counter, defaultdict
from datetime import date
from functools import partial
from io import BytesIO
from itertools import groupby
import json
from tempfile import TemporaryFile

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle
from starlette.background import BackgroundTask

from .clinic_profile import read_profile
from .forms import WATERMARK, fmt_date, pdf_safe
from .ksk import CATALOG, get_row, matches_rule
from .ksk_mau03 import RECORD_SQL, roster_admin, section_rows, signing_snapshot
from .ksk_mau03_fields import CLINICAL, age_at
from .ksk_mau03_pdf import printed_model, render
from .ksk_scan_code import draw_scan_code, scan_code
from .s2c_forms import print_font

CATEGORIES = {'consultation': 'Khám', 'lab': 'Xét nghiệm', 'ultrasound': 'Siêu âm',
              'xray': 'X-quang', 'ecg': 'Điện tim'}
GRADES = ('I', 'II', 'III', 'IV', 'V')
SEXES = ('Nam', 'Nữ', 'Khác')
HEALTH_DATA = 'Dữ liệu sức khỏe cá nhân. Chỉ sử dụng theo thỏa thuận hợp đồng.'
SIGNED = '(r.conclusion_valid=1 AND r.locked_at IS NOT NULL)'
ROSTER_PRINT = '''SELECT m.*,p.code,p.ethnicity,p.province,p.commune,p.address_detail,p.address,p.occupation,
    pkg.name AS package_name,r.conclusion_valid,r.locked_at,
    CASE WHEN p.code IS NULL THEN FALSE ELSE EXISTS (
        SELECT 1 FROM ksk_members other JOIN patients op ON op.id=other.patient_id
        WHERE other.group_id=m.group_id AND other.id<>m.id
        AND (UPPER(other.employee_code)=UPPER(p.code) OR UPPER(op.code)=UPPER(p.code))
    ) END AS ambiguous
    FROM ksk_members m JOIN patients p ON p.id=m.patient_id JOIN ksk_packages pkg ON pkg.id=m.package_id
    LEFT JOIN ksk_m03_records r ON r.member_id=m.id WHERE m.group_id=?'''
REPORT_SQL = '''SELECT g.id,g.exam_date,g.location,ct.number,co.name AS company
    FROM ksk_groups g JOIN ksk_contracts ct ON ct.id=g.contract_id JOIN ksk_companies co ON co.id=ct.company_id'''


def select_members(c, sql, args, member_ids):
    if member_ids is not None:
        wanted = sorted(set(member_ids))
        sql += ' AND m.id IN (' + ','.join('?' for _ in wanted) + ')'
        args = (*args, *wanted)
        if c.execute('SELECT COUNT(*) FROM (' + sql + ') AS selected', args).fetchone()[0] != len(wanted):
            raise HTTPException(422, 'Có người được chọn không thuộc đoàn khám')
    return c.execute(sql + ' ORDER BY m.id', args)


def pdf_download(output, name):
    def read():
        try:
            while chunk := output.read(256 * 1024):
                yield chunk
        finally:
            output.close()

    return StreamingResponse(read(), media_type='application/pdf', background=BackgroundTask(output.close), headers={
        'Content-Disposition': f'attachment; filename="{name}"', 'Cache-Control': 'no-store'})


def finish_pdf(output, canvas):
    canvas.save()
    output.seek(0)
    return output


def paragraph(text, *, title=False, size=None, center=False):
    size = size or (16 if title else 10)
    style = ParagraphStyle('KSK', fontName=print_font(), fontSize=size, leading=size + 4,
                           spaceAfter=5, alignment=1 if center else 0)
    value = pdf_safe(text)
    return Paragraph(f'<b>{value}</b>' if title else value, style)


def page_footer(canvas, doc):
    canvas.setFont(print_font(), 7)
    canvas.drawCentredString(A4[0]/2, 20, WATERMARK)


def build_pages(canvas, story, *, top=36, on_page=page_footer):
    doc = BaseDocTemplate(None, pagesize=A4)
    frame = Frame(36, 36, A4[0]-72, A4[1]-36-top, id='ksk')
    doc.addPageTemplates(PageTemplate(id='ksk', frames=[frame], onPage=on_page))
    doc._doSave = False
    doc.build(story, canvasmaker=lambda *a, **kw: canvas)


def guide_page(canvas, member, group, code, services):
    story = [paragraph('PHIẾU CHỈ DẪN KHÁM SỨC KHỎE', title=True),
             paragraph(group['company']), paragraph(f"{fmt_date(group['exam_date'])} · {group['location']}"),
             Spacer(1, 10), paragraph('Họ và tên: ' + member['full_name']),
             paragraph('Mã người bệnh: ' + (member['code'] or '—')),
             paragraph('Gói khám: ' + member['package_name']), Spacer(1, 8),
             paragraph('Các mục cần thực hiện', title=True, size=12)]
    for category, label in CATEGORIES.items():
        names = [service['name'] for service in services if service['category'] == category]
        if names:
            story.append(paragraph(label, title=True, size=10))
            story.extend(paragraph(f'□  {name}') for name in names)
    if not services:
        story.append(paragraph('Gói không có mục phù hợp với giới và tuổi tại ngày khám.'))

    def header(out, doc):
        page_footer(out, doc)
        if doc.page == 1:
            draw_scan_code(out, A4[0]-119, A4[1]-125, 82, code)
        else:
            out.setFont(print_font(), 9)
            out.drawString(42, A4[1]-44, f"{member['full_name']} · {member['code'] or member['employee_code']}")

    build_pages(canvas, story, top=134, on_page=header)


def batch_pdf(c, group, kind, member_ids):
    members = select_members(c, ROSTER_PRINT, (group['id'],), member_ids)
    exam_date = date.fromisoformat(group['exam_date'])
    rules = defaultdict(list)
    profile = None
    if kind == 'guide':
        for rule in c.execute(f'''SELECT s.*,r.package_id,r.sex,r.min_age,r.max_age FROM ({CATALOG}) s
            JOIN ksk_package_services r ON r.service_id=s.id JOIN ksk_packages p ON p.id=r.package_id
            WHERE p.contract_id=? ORDER BY r.service_id''', (group['contract_id'],)):
            rules[rule['package_id']].append(rule)
    elif kind == 'paper':
        profile = read_profile(c)
        symbol = c.execute('SELECT symbol FROM ksk_m03_settings WHERE id=1').fetchone()[0]

    output = TemporaryFile(mode='w+b')
    canvas = Canvas(output, pagesize=A4, pageCompression=1)
    canvas.setTitle('Khám sức khỏe đoàn')
    skipped = []
    any_member = False
    try:
        for member in members:
            any_member = True
            code = scan_code(member['id'], member['code'], ambiguous=bool(member['ambiguous']))
            label = f"{member['full_name']} · {member['code'] or member['employee_code']}"
            if kind == 'guide':
                services = [rule for rule in rules[member['package_id']] if matches_rule(member, rule, exam_date)]
                guide_page(canvas, member, group, code, services)
                continue
            if kind == 'results' and not (member['conclusion_valid'] and member['locked_at']):
                skipped.append((label, 'Chưa ký và khóa kết luận'))
                continue
            record = c.execute(RECORD_SQL, (member['id'],)).fetchone()
            if record:
                _, values = section_rows(c, record)
            elif kind == 'paper' and age_at(member['date_of_birth'], group['exam_date']) < 18:
                skipped.append((label, 'Chưa đủ 18 tuổi tại ngày khám'))
                continue
            else:
                record = {'number': None, 'symbol': symbol, 'exam_date': group['exam_date'],
                          'facility_name': profile['name'] or 'Phòng khám đa khoa Minh Đức',
                          'governing_body': profile['governing_body']}
                values = {'admin': roster_admin(member, member, group)}

            paper = kind == 'paper'
            model = printed_model(record, values, paper=paper)
            signatures, notices = {}, {}
            if not paper:
                _, signatures, notices = signing_snapshot(c, record, model, include_images=True)
                if 'conclusion' not in signatures:
                    skipped.append((label, 'Chữ ký kết luận cần kiểm tra lại'))
                    continue
            qr = partial(draw_scan_code, code=code) if paper else None
            render(model, signatures, notices, paper=paper, shared_canvas=canvas, draw_qr=qr)
        if not any_member:
            raise HTTPException(422, 'Đoàn chưa có người khám để in')
        if skipped:
            story = [paragraph('DANH SÁCH CHƯA IN', title=True)]
            for label, reason in skipped:
                story.append(paragraph(f'{label} · {reason}'))
            build_pages(canvas, story)
        return finish_pdf(output, canvas)
    except BaseException:
        output.close()
        raise


def data_for_company(c, scope, scope_id, include_people):
    if scope == 'group':
        group = get_row(c, REPORT_SQL + ' WHERE g.id=?', (scope_id,), 'Không tìm thấy đoàn khám')
        company, number = group['company'], group['number']
        where = 'm.group_id=?'
        days = [group['exam_date']]
    else:
        ct = get_row(c, '''SELECT ct.number,co.name AS company FROM ksk_contracts ct
            JOIN ksk_companies co ON co.id=ct.company_id WHERE ct.id=?''', (scope_id,), 'Không tìm thấy hợp đồng')
        company, number = ct['company'], ct['number']
        where = 'm.contract_id=?'
        days = [r[0] for r in c.execute('SELECT DISTINCT exam_date FROM ksk_groups WHERE contract_id=? ORDER BY exam_date',
                                        (scope_id,))]
    # One person per examination date. Prefer the current signed conclusion
    # if several rosters under the same contract include the same person.
    sections_with_grades = ('admin', 'conclusion', *CLINICAL)
    placeholders = ','.join('?' for _ in sections_with_grades)
    rows = c.execute(f"""WITH eligible AS (
        SELECT m.id,m.patient_id,m.sex,g.exam_date,{SIGNED} AS signed,
            ROW_NUMBER() OVER(PARTITION BY m.patient_id,g.exam_date
                ORDER BY CASE WHEN {SIGNED} THEN 0 ELSE 1 END,
                COALESCE(r.locked_at,'') DESC,m.id DESC) AS preference
            {",m.full_name,p.code" if include_people else ""}
        FROM ksk_members m JOIN ksk_groups g ON g.id=m.group_id
        LEFT JOIN ksk_admissions a ON a.member_id=m.id
        LEFT JOIN ksk_m03_records r ON r.member_id=m.id
        {"JOIN patients p ON p.id=m.patient_id" if include_people else ""}
        WHERE {where} AND (a.member_id IS NOT NULL OR {SIGNED})
    )
    SELECT e.*,s.section,s.data FROM eligible e
    LEFT JOIN ksk_m03_sections s ON s.member_id=e.id AND e.signed AND s.section IN ({placeholders})
    WHERE e.preference=1 ORDER BY e.exam_date,e.id,s.section""", (scope_id, *sections_with_grades))
    examined, grades, specialties = defaultdict(Counter), defaultdict(Counter), defaultdict(set)
    people = []
    for _, entries in groupby(rows, key=lambda row: row['id']):
        member = next(entries)
        sections = {}
        for row in (member, *entries):
            if row['section']:
                sections[row['section']] = json.loads(row['data'])
        day = member['exam_date']
        admin = sections.get('admin', {})
        sex = admin.get('sex', member['sex'])
        examined[day][sex] += 1
        grade = sections.get('conclusion', {}).get('grade')
        if grade in GRADES:
            grades[day][sex, grade] += 1
            if include_people:
                people.append([fmt_date(day), admin.get('name', member['full_name']), member['code'] or '', sex, grade])
        for key in CLINICAL:
            if key == 'obstetrics' and sex != 'Nữ':
                continue
            if sections.get(key, {}).get('grade') in ('III', 'IV', 'V'):
                specialties[key].add(member['patient_id'])
    title = 'BÁO CÁO KHÁM SỨC KHỎE DOANH NGHIỆP'
    descriptor = f'{company} · Hợp đồng {number}'
    if scope == 'group':
        descriptor += f" · {group['location']}"
    official = [['Ngày, tháng, năm', 'Số khám sức khỏe định kỳ', 'Tổng cộng', *GRADES]]
    detailed = [['Ngày khám', 'Giới', 'Số người khám', *GRADES, 'Chưa phân loại']]
    for day in days:
        counts, classified = examined[day], grades[day]
        sex_counts = f"Nam: {counts['Nam']}\nNữ: {counts['Nữ']}"
        if counts['Khác']:
            sex_counts += f"\nKhác: {counts['Khác']}"
        official.append([fmt_date(day), sex_counts, sum(counts.values()),
                         *(sum(classified[sex, grade] for sex in SEXES) for grade in GRADES)])
        for sex in SEXES if counts['Khác'] else SEXES[:2]:
            results = [classified[sex, grade] for grade in GRADES]
            detailed.append([fmt_date(day), sex, counts[sex], *results, counts[sex]-sum(results)])
    sections = [
        ('Số liệu chép sang Biểu mẫu 2, Phụ lục 2, Thông tư 19/2016/TT-BYT', official),
        ('Phân loại sức khỏe theo giới', detailed),
        ('Chuyên khoa có phân loại từ III trở xuống', [
            ['Chuyên khoa', 'Số người'], *[[label, len(specialties[key])] for key, label in CLINICAL.items()]]),
    ]
    if include_people:
        sections.append(('Danh sách từng người đã ký kết luận', [
            ['Ngày khám', 'Họ và tên', 'Mã người bệnh', 'Giới', 'Phân loại'], *people]))
    return title, descriptor, sections


def report_table(rows):
    columns = len(rows[0])
    width = A4[0] - 84
    widths = {8: [82, 136, 62, *([46]*5)], 9: [66, 46, 70, *([50]*5), 76],
              2: [width-98, 98], 5: [69, 195, 89, 68, 90]}[columns]
    normalized = [width*w/sum(widths) for w in widths]
    converted = [[paragraph(str(value), size=9, center=isinstance(value, int)) for value in row] for row in rows]
    table = Table(converted, colWidths=normalized, repeatRows=1, hAlign='LEFT')
    table.setStyle(TableStyle([
        ('GRID', (0, 0), (-1, -1), .4, colors.HexColor('#6F8F7E')),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#EAF4EF')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    return table


def report_xlsx(title, descriptor, sections, *, sheets=None, note=HEALTH_DATA):
    output = BytesIO()
    workbook = Workbook(write_only=True)
    header_fill = PatternFill('solid', fgColor='EAF4EF')
    bold = Font(bold=True, color='0B1F17')
    wrapped = Alignment(wrap_text=True, vertical='center')
    if sheets is None:
        sheets = [
            ('Biểu mẫu 2', [21, 27, 15, 10, 10, 10, 10, 10]),
            ('Theo giới', [16, 12, 18, 10, 10, 10, 10, 10, 20]),
            ('Chuyên khoa', [39, 16]),
            ('Từng người', [16, 35, 20, 12, 16]),
        ]
    for (label, rows), (name, widths) in zip(sections, sheets):
        sheet = workbook.create_sheet(name)
        sheet.freeze_panes = 'B6'
        for column, width in enumerate(widths, start=1):
            sheet.column_dimensions[get_column_letter(column)].width = width
        for number, row in enumerate([[title], [descriptor], [note], [label], *rows], start=1):
            cells = []
            for value in row:
                cell = WriteOnlyCell(sheet, value=value)
                if isinstance(value, str):
                    cell.data_type = 's'  # Roster text must never become a spreadsheet formula.
                    if '\n' in value:
                        cell.alignment = wrapped
                        sheet.row_dimensions[number].height = 17 * len(value.splitlines())
                if number in (1, 4, 5):
                    cell.font = bold
                if number == 5:
                    cell.fill = header_fill
                    cell.alignment = wrapped
                    sheet.row_dimensions[number].height = 30
                cells.append(cell)
            sheet.append(cells)
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def company_report(c, scope, scope_id, fmt, include_people):
    title, descriptor, sections = data_for_company(c, scope, scope_id, include_people)
    if fmt == 'xlsx':
        return report_xlsx(title, descriptor, sections)
    output = TemporaryFile(mode='w+b')
    try:
        canvas = Canvas(output, pagesize=A4, pageCompression=1)
        canvas.setTitle(title)
        story = [paragraph(title, title=True), paragraph(descriptor), paragraph(HEALTH_DATA)]
        for label, rows in sections:
            heading = paragraph(label, title=True, size=11)
            heading.style.keepWithNext = True
            story.extend([Spacer(1, 9), heading, report_table(rows)])
        build_pages(canvas, story)
        return finish_pdf(output, canvas)
    except BaseException:
        output.close()
        raise
