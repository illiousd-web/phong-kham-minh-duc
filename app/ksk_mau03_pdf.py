"""A4 Mẫu số 03. Build the visible text once for both printing and signing."""
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, Image, Paragraph, Spacer, Table, TableStyle

from .form_pagination import KeepEnd, build_pdf
from .forms import WATERMARK, fmt_date, pdf_safe
from .ksk_mau03_fields import (ANCILLARY_TITLES, CLINICAL, DISEASES, FAMILY_PROMPT, HEADINGS, HISTORY_TITLE,
                               INTERNAL, PLEDGE, SECTIONS, TITLE, age_at, ancillary_section, visible_clinical)
from .s2c_forms import print_font


def answer(data, key, detail):
    value = data.get(key, '')
    return value + (' — ' + data[detail] if value == 'Có' and data.get(detail) else '')


def printed_model(record, values, *, paper=False):
    admin = dict(values['admin'])
    admin['name'] = admin['name'].upper()
    admin['age'] = str(age_at(admin['birth'], record['exam_date']))
    history = {} if paper else values.get('history', {})
    physical = {} if paper else values.get('physical', {})
    ancillary = ancillary_section(admin)

    def text(section, fields=None):
        saved = admin if section == 'admin' else ({} if paper else values.get(section, {}))
        return [(f['label'], fmt_date(saved[f['key']]) if f['kind'] == 'date' and saved.get(f['key']) else saved.get(f['key'], ''))
                for f in SECTIONS[section] if fields is None or f['key'] in fields]

    ancillary_rows = text(ancillary)
    if ancillary == 'periodic' and not paper:
        ancillary_rows = [(row['name'], row['result']) for row in values.get(ancillary, {}).get('results', [])]
    if ancillary == 'classification':
        ancillary_rows = text(ancillary, {'hematology', 'glucose', 'urea', 'creatinine', 'asat', 'alat',
                                         'urinalysis', 'urine_other', 'xray'})
        source = {} if paper else values.get(ancillary, {})
        ancillary_rows.append(('d) Kết quả khám cận lâm sàng khác', answer(source, 'other', 'other_detail')))
    return {
        'number': f"{record['number']:06d}/GKSK-{record['symbol']}" if record['number'] else '…………/GKSK-' + record['symbol'],
        'facility': record['facility_name'], 'governing': record['governing_body'], 'exam_date': record['exam_date'],
        'admin': text('admin'),
        'family': answer(history, 'family', 'family_detail'),
        'diseases': [answer(history, f'disease_{i}', 'other_disease' if i == 22 else '') for i in range(1, 23)],
        'treatment': answer(history, 'treatment', 'treatment_detail'),
        'pregnancy': answer(history, 'pregnancy', 'pregnancy_detail') if admin['sex'] == 'Nữ' else None,
        'pledge': history.get('pledge') == '1',
        'physical': [(f['label'], physical.get(f['key'], '')) for f in SECTIONS['physical']],
        'clinical': {key: text(key) for key in visible_clinical(admin)},
        'ancillary': ancillary, 'ancillary_rows': ancillary_rows,
        'conclusion': text('conclusion'),
    }


class HeaderQR(Flowable):
    def __init__(self, draw_code):
        super().__init__()
        self.width = self.height = 56
        self.draw_code = draw_code

    def draw(self):
        self.draw_code(self.canv, 0, 0, self.width)



def render(model, signatures, notices, *, paper, shared_canvas=None, draw_qr=None):
    font = print_font()
    style = ParagraphStyle('GKSK', fontName=font, fontSize=9, leading=11, spaceAfter=2)
    center = ParagraphStyle('GKSKCenter', parent=style, alignment=1)
    title = ParagraphStyle('GKSKTitle', parent=center, fontSize=12, leading=15, spaceAfter=6)
    heading = ParagraphStyle('GKSKHeading', parent=style, fontSize=10, leading=12, spaceBefore=5, spaceAfter=3,
                             keepWithNext=True)
    small = ParagraphStyle('GKSKSmall', parent=style, fontSize=8, leading=9.5, spaceAfter=1)
    small_center = ParagraphStyle('GKSKSmallCenter', parent=small, alignment=1)
    width = A4[0] - 80
    dots = '………………………'

    def par(value, st=style):
        return Paragraph(pdf_safe(value), st)

    def bold(value, st=style):
        return Paragraph(f'<b>{pdf_safe(value)}</b>', st)

    def pairs(rows):
        return '    '.join(f'{label}: {value or dots}' for label, value in rows)

    def grid(rows, widths, *, ruled=False, repeat=0):
        table = Table(rows, colWidths=widths, hAlign='LEFT', splitInRow=1, repeatRows=repeat)
        commands = [('VALIGN', (0, 0), (-1, -1), 'TOP'), ('TOPPADDING', (0, 0), (-1, -1), 2),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 2)]
        if ruled:
            commands += [('GRID', (0, 0), (-1, -1), .35, colors.HexColor('#56645D')),
                         ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#EFF2EF'))]
        table.setStyle(TableStyle(commands))
        return table

    def signature(key, *, final=False):
        signed = signatures.get(key)
        if notices.get(key):
            return [par(notices[key], small)]
        if not signed:
            return [Spacer(1, 43 if final else 17)]
        image = Image(BytesIO(bytes(signed['image'])), 84 if final else 68, 30 if final else 14, kind='proportional')
        return [image, par(signed['signer_name'], center if final else small_center)]

    header = [
        par('\n'.join(p for p in (model['governing'], model['facility'], 'Số: ' + model['number']) if p)),
        bold('CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\nĐộc lập - Tự do - Hạnh phúc', center),
    ]
    header_widths = [width*.39, width*.61]
    if draw_qr:
        header.append(HeaderQR(draw_qr))
        header_widths = [width*.32, width*.68-68, 68]
    story = [bold('Mẫu số 03', center), grid([header], header_widths), Spacer(1, 6), bold(TITLE.upper(), title)]
    admin = model['admin']
    for start, end in ((0, 1), (1, 4), (4, 5), (5, 7), (7, 9), (9, 11), (11, 14), (14, 16), (16, 17)):
        story.append(par(pairs(admin[start:end])))
    story += [bold(HISTORY_TITLE.upper(), heading), bold('1. Tiền sử gia đình'), par(FAMILY_PROMPT),
              par(model['family'] or 'Không [  ]     Có [  ]     Tên bệnh: ' + dots), bold('2. Tiền sử bản thân')]
    history_rows = [[bold('TT', small), bold('Tên bệnh, tật', small), bold('Có / Không', small)]
                    + [bold('TT', small), bold('Tên bệnh, tật', small), bold('Có / Không', small)]]
    for index in range(11):
        row = []
        for i in (index, index+11):
            reply, _, detail = model['diseases'][i].partition(' — ')
            name = DISEASES[i] + (' — ' + detail if detail else (' ' + dots if i == 21 and paper else ''))
            row += [par(str(i+1), small), par(name, small), par(reply or '[  ]    [  ]', small)]
        history_rows.append(row)
    story += [grid(history_rows, [23, width/2-77, 54]*2, ruled=True, repeat=1), bold('3. Câu hỏi khác (nếu có)', heading),
              par(pairs([('a) Ông (bà) có đang điều trị bệnh gì không?', model['treatment'])]))]
    if model['pregnancy'] is not None:
        story.append(par(pairs([('b) Tiền sử thai sản (đối với phụ nữ)', model['pregnancy'])])))
    pledge = [par('Người khám đã ký cam đoan trên giấy', center)] if model['pledge'] else [
        par('…… ngày …… tháng …… năm ……', center), bold('Người đề nghị khám sức khỏe', center),
        par('(Ký và ghi rõ họ, tên)', center), Spacer(1, 26)]
    story += [grid([[par(PLEDGE), pledge]], [width*.54, width*.46]), bold(HEADINGS[0].upper(), heading)]
    # In đúng cách trình bày của Mẫu 03: hai trường nhập tâm thu/tâm trương in chung "Huyết áp: …/… mmHg".
    p = dict(zip((f['key'] for f in SECTIONS['physical']), (v for _, v in model['physical'])))
    story += [par(f"- Chiều cao: {p['height'] or dots} cm; - Cân nặng: {p['weight'] or dots} kg; "
                  f"- Chỉ số BMI: {p['bmi'] or dots}"),
              par(f"- Mạch: {p['pulse'] or dots} lần/phút; - Huyết áp: {p['systolic'] or dots}/"
                  f"{p['diastolic'] or dots} mmHg"),
              par(f"- Phân loại thể lực: {p['grade'] or dots}")]
    story.append(bold(HEADINGS[1].upper(), ParagraphStyle('GKSKClinical', parent=heading, keepWithNext=False)))
    widths = [width*.77, width*.23]
    rows = [[bold('Nội dung khám'), bold('Họ tên và chữ ký của Bác sỹ', small)]]
    rows.append([bold('1. Nội khoa'), ''])
    for key, fields in model['clinical'].items():
        # Simple sections present the findings under the specialty's own label.
        lines = [bold(CLINICAL[key], small)]
        if key in (*INTERNAL, 'surgery', 'skin', 'obstetrics'):
            lines += [par(fields[0][1] or dots, small), par(pairs(fields[1:]), small)]
        else:
            lines += [par(pairs(fields[i:i+2]), small) for i in range(0, len(fields)-2, 2)]
            lines += [par(pairs([row]), small) for row in fields[-2:]]
        if paper:
            lines.append(Spacer(1, 8))
        rows.append([lines, signature(key)])
    story += [grid(rows, widths, ruled=True, repeat=1), bold(HEADINGS[2].upper(), heading)]
    cls = model['ancillary']
    story.append(bold(ANCILLARY_TITLES[cls], heading))
    cls_rows = [[bold('Nội dung khám'), bold('Họ tên, chữ ký của Bác sỹ', small)]]
    if cls == 'periodic':
        cls_lines = [par(pairs([row]), small) for row in model['ancillary_rows']] or [par('Kết quả: ' + dots)]
    else:
        data = model['ancillary_rows']
        cls_lines = [bold('a) Xét nghiệm máu', small), par(pairs(data[:1]), small),
                     par('Sinh hóa máu — ' + pairs(data[1:4]), small), par(pairs(data[4:6]), small),
                     bold('b) Xét nghiệm nước tiểu', small), *[par(pairs([row]), small) for row in data[6:]]]
    if paper:
        cls_lines.append(Spacer(1, 24))
    cls_rows.append([cls_lines, signature(cls)])
    story += [grid(cls_rows, widths, ruled=True, repeat=1), bold(HEADINGS[3].upper(), heading),
              par(pairs(model['conclusion'][:1]))]
    signed = signatures.get('conclusion')
    stamp = fmt_date(signed['signed_at']) if signed else '…… / …… / …………'
    seal = [par(stamp, center), bold('NGƯỜI KẾT LUẬN', center), par('(Ký, ghi rõ họ tên và đóng dấu)', center),
            *signature('conclusion', final=True), Spacer(1, 8)]
    conclusion_signature = grid([[par('Chỗ đóng dấu', center), seal]], [width*.5, width*.5])
    story.append(KeepEnd(par(pairs(model['conclusion'][1:])), conclusion_signature, gap=2))

    out = BytesIO()

    def footer(canvas, doc):
        canvas.setFont(font, 7)
        canvas.drawCentredString(A4[0]/2, 16, WATERMARK)
        if shared_canvas:
            canvas.drawRightString(A4[0]-40, 14, f'Trang {doc.page}')
        if doc.page > 1:
            canvas.drawString(40, A4[1]-24, f"{model['number']}   ·   {model['admin'][0][1]}")

    build_pdf(out, story, font=font, pagesize=A4, left=34, right=34, first_top=26, later_top=32, bottom=28,
              first_header=footer, later_header=footer, shared_canvas=shared_canvas, title=TITLE)
    return out.getvalue()
