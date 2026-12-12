"""Ordered fields shared by entry, validation and the printed Mẫu số 03."""
from datetime import date
from decimal import Decimal, InvalidOperation
import logging

from fastapi import HTTPException

from .ksk import required_date
from . import rust_core
from .ksk_mau03_bmi import calculate_bmi

TITLE = 'Giấy khám sức khỏe và khám sức khỏe định kỳ dùng cho người từ đủ 18 tuổi trở lên'
REASONS = ('Khám sức khỏe định kỳ', 'Khám phân loại sức khỏe để đi học', 'Khám phân loại sức khỏe để đi làm')
GRADES = ('I', 'II', 'III', 'IV', 'V')
DISEASES = (
    'Có bệnh hay bị thương trong 5 năm qua',
    'Có bệnh thần kinh hay bị thương ở đầu',
    'Bệnh mắt hoặc giảm thị lực (trừ trường hợp đeo kính thuốc)',
    'Bệnh ở tai, giảm sức nghe hoặc thăng bằng',
    'Bệnh ở tim, hoặc nhồi máu cơ tim, các bệnh tim mạch khác',
    'Phẫu thuật can thiệp tim - mạch (thay van, bắc cầu nối, tạo hình mạch, máy tạo nhịp, đặt stent mạch, ghép tim)',
    'Tăng huyết áp', 'Khó thở',
    'Bệnh phổi, hen, khí phế thũng, viêm phế quản mạn tính',
    'Bệnh thận, lọc máu', 'Nghiện rượu, bia',
    'Đái tháo đường hoặc kiểm soát tăng đường huyết', 'Bệnh tâm thần',
    'Mất ý thức, rối loạn ý thức', 'Ngất, chóng mặt', 'Bệnh tiêu hóa',
    'Rối loạn giấc ngủ, ngừng thở khi ngủ, ngủ rũ ban ngày, ngáy to',
    'Tai biến mạch máu não hoặc liệt', 'Bệnh hoặc tổn thương cột sống',
    'Sử dụng rượu thường xuyên, liên tục', 'Sử dụng ma túy và chất gây nghiện', 'Bệnh khác (ghi rõ)',
)
CLINICAL = {
    'circulation': 'a) Tuần hoàn', 'respiratory': 'b) Hô hấp', 'digestion': 'c) Tiêu hóa',
    'renal': 'd) Thận-Tiết niệu-Sinh dục', 'endocrine': 'đ) Nội tiết',
    'musculoskeletal': 'e) Cơ-xương-khớp', 'neurology': 'g) Thần kinh', 'mental': 'h) Tâm thần',
    'surgery': '2. Ngoại khoa', 'skin': '3. Da liễu', 'obstetrics': '4. Sản phụ khoa',
    'eyes': '5. Mắt', 'ent': '6. Tai-Mũi-Họng', 'dental': '7. Răng-Hàm-Mặt',
}
INTERNAL = tuple(CLINICAL)[:8]
HISTORY_TITLE = 'Tiền sử bệnh của đối tượng khám sức khỏe'
HEADINGS = ('I. Khám thể lực', 'II. Khám lâm sàng', 'III. Khám cận lâm sàng', 'IV. Kết luận')
ANCILLARY_TITLES = {
    'classification': '1. Khám phân loại sức khỏe để đi học, đi làm thực hiện khám cận lâm sàng sau:',
    'periodic': '2. Khám sức khỏe định kỳ (cận lâm sàng thực hiện theo chỉ định của bác sỹ)',
}
FAMILY_PROMPT = ('Có ai trong gia đình ông (bà) mắc một trong các bệnh: truyền nhiễm, tim mạch, đái tháo đường, '
                 'lao, hen phế quản, ung thư, động kinh, rối loạn tâm thần, bệnh khác?')
PLEDGE = 'Tôi xin cam đoan những điều khai trên đây hoàn toàn đúng với sự thật theo sự hiểu biết của tôi.'


def field(key, label, kind='text', **options):
    return {'key': key, 'label': label, 'kind': kind, **options}


def yes_no(key, label, **options):
    return field(key, label, 'choice', choices=('Có', 'Không'), **options)


GRADE = field('grade', 'Phân loại', 'choice', choices=GRADES)
SECTIONS = {
    'admin': (
        field('name', '1. Họ và tên (viết chữ in hoa)', required=True),
        field('sex', '2. Giới tính', 'choice', choices=('Nam', 'Nữ', 'Khác'), required=True),
        field('birth', '3. Ngày tháng năm sinh', 'date', required=True),
        field('age', 'Tuổi', 'computed'),
        field('document', '4. Số CCCD/Hộ chiếu/Mã định danh'),
        field('issue_date', '5. Cấp ngày', 'date'), field('issue_place', 'Nơi cấp'),
        field('ethnicity', '6. Dân tộc'), field('subject', '7. Đối tượng'),
        field('payer', '8. Nguồn chi trả'), field('blood_group', '9. Nhóm máu (nếu có)'),
        field('province', '10. Nơi ở hiện tại — Tỉnh/thành'), field('commune', 'Phường/xã'),
        field('address', 'Số nhà/thôn/xóm'), field('occupation', '11. Nghề nghiệp'),
        field('workplace', '12. Nơi làm việc, học tập'),
        field('reason', '13. Lý do khám sức khỏe', 'choice', choices=REASONS, required=True),
    ),
    'history': (
        yes_no('family', '1. Tiền sử gia đình'), field('family_detail', 'Tên bệnh trong gia đình'),
        *(yes_no(f'disease_{index}', f'{index}. {name}') for index, name in enumerate(DISEASES, 1)),
        field('other_disease', 'Tên bệnh khác'),
        yes_no('treatment', 'a) Đang điều trị'), field('treatment_detail', 'Tên bệnh, thuốc đang dùng và liều lượng', 'note'),
        yes_no('pregnancy', 'b) Tiền sử thai sản (đối với phụ nữ)'),
        field('pregnancy_detail', 'Tên bệnh, thuốc đang dùng và liều lượng', 'note'),
        field('pledge', 'Người khám đã ký cam đoan trên giấy', 'check'),
    ),
    'physical': (
        field('height', 'Chiều cao (cm)', 'decimal'), field('weight', 'Cân nặng (kg)', 'decimal'),
        field('bmi', 'Chỉ số BMI', 'computed'), field('pulse', 'Mạch (lần/phút)', 'integer'),
        field('systolic', 'Huyết áp tâm thu (mmHg)', 'integer'),
        field('diastolic', 'Huyết áp tâm trương (mmHg)', 'integer'),
        field('grade', 'Phân loại thể lực', 'choice', choices=GRADES),
    ),
    **{name: (field('findings', 'Nội dung khám', 'note'), GRADE) for name in (*INTERNAL, 'surgery', 'skin', 'obstetrics')},
    'eyes': (
        field('bare_right', 'Không kính — Mắt phải'), field('bare_left', 'Không kính — Mắt trái'),
        field('corrected_right', 'Có kính — Mắt phải'), field('corrected_left', 'Có kính — Mắt trái'),
        field('findings', 'Các bệnh về mắt (nếu có)', 'note'), GRADE,
    ),
    'ent': (
        field('left_normal', 'Tai trái — Nói thường (m)', 'distance'),
        field('left_whisper', 'Tai trái — Nói thầm (m)', 'distance'),
        field('right_normal', 'Tai phải — Nói thường (m)', 'distance'),
        field('right_whisper', 'Tai phải — Nói thầm (m)', 'distance'),
        field('findings', 'Các bệnh về tai mũi họng (nếu có)', 'note'), GRADE,
    ),
    'dental': (
        field('upper', 'Hàm trên'), field('lower', 'Hàm dưới'),
        field('findings', 'Các bệnh về răng hàm mặt (nếu có)', 'note'), GRADE,
    ),
    'classification': (
        field('hematology', 'Huyết học — Tổng phân tích tế bào máu ngoại vi', 'note'),
        field('glucose', 'Đường máu'), field('urea', 'Urê'), field('creatinine', 'Creatinin'),
        field('asat', 'ASAT (GOT)'), field('alat', 'ALAT (GPT)'),
        field('urinalysis', 'Tổng phân tích nước tiểu (bằng máy tự động)', 'note'),
        field('urine_other', 'Xét nghiệm nước tiểu khác (nếu có)', 'note'),
        field('xray', 'c) Chẩn đoán hình ảnh (XQ tim phổi thẳng)', 'note'),
        yes_no('other', 'd) Kết quả khám cận lâm sàng khác'),
        field('other_detail', 'Kết quả chi tiết', 'note'),
    ),
    'periodic': (),
    'conclusion': (
        field('health', '1. Tình trạng sức khỏe; mắc các bệnh, tật (nếu có)', 'note'),
        field('grade', '2. Phân loại sức khỏe (theo quy định của Bộ Y tế)', 'choice', choices=GRADES),
    ),
}
SIGNABLE = (*CLINICAL, *ANCILLARY_TITLES, 'conclusion')


def visible_clinical(admin):
    return [key for key in CLINICAL if key != 'obstetrics' or admin.get('sex') == 'Nữ']


def ancillary_section(admin):
    return 'periodic' if admin.get('reason', REASONS[0]) == REASONS[0] else 'classification'


def _age_years_python(born, exam):
    return exam[0] - born[0] - (exam[1:] < born[1:])


_age_years = rust_core.select(rust_core.MAU03_AGE_AT, _age_years_python, logging.getLogger(__name__))


def age_at(birth, when):
    born = date.fromisoformat(birth)
    exam = date.fromisoformat(when)
    return _age_years((born.year, born.month, born.day), (exam.year, exam.month, exam.day))


def clean_number(value, kind):
    number = Decimal(value.replace(',', '.'))
    minimum = 0 if kind == 'distance' else Decimal('0.01')
    if not number.is_finite() or not minimum <= number <= 999:
        raise ValueError
    rounded = number.quantize(Decimal('1' if kind == 'integer' else '0.01'))
    if number != rounded:
        raise ValueError
    return format(rounded.normalize(), 'f')


def clean_fields(section, values, exam_date):
    result = {}
    allowed = {f['key'] for f in SECTIONS[section] if f['kind'] != 'computed'}
    if values.keys() - allowed:
        raise HTTPException(422, 'Có ô không thuộc mục đang lưu')
    for f in SECTIONS[section]:
        key, kind = f['key'], f['kind']
        if kind == 'computed':
            continue
        value = values.get(key, '').strip().replace('\r\n', '\n').replace('\r', '\n')
        if not value and f.get('required'):
            raise HTTPException(422, f"Cần nhập {f['label']}")
        try:
            if value:
                if kind == 'date':
                    value = required_date(value)
                elif kind in ('decimal', 'distance', 'integer'):
                    value = clean_number(value, kind)
                elif kind == 'choice' and value not in f['choices']:
                    raise ValueError
                elif kind == 'check' and value != '1':
                    raise ValueError
                elif len(value) > (1600 if kind == 'note' else 300):
                    raise ValueError
        except (ValueError, InvalidOperation):
            raise HTTPException(422, f"{f['label']} không hợp lệ") from None
        result[key] = value
    if section == 'admin' and age_at(result['birth'], exam_date) < 18:
        raise HTTPException(422, 'Mẫu 03 dùng cho người từ đủ 18 tuổi vào ngày khám')
    if section == 'physical' and result['height'] and result['weight']:
        result['bmi'] = calculate_bmi(result['height'], result['weight'])
    return result
