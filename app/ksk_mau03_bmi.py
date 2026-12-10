"""BMI for validated Mẫu 03 measurements in centimetres and kilograms.

MINHDUC_RUST_CORE: không đặt hoặc giá trị khác = Python; ``1`` = dùng Rust;
``shadow`` = chạy đối chiếu: luôn trả kết quả Python, gọi thêm Rust để so và chỉ
ghi cảnh báo khi lệch (không ghi số đo của bệnh nhân).
"""

import logging
import os
from decimal import Decimal, ROUND_HALF_UP


def _bmi_python(height_cm: str, weight_kg: str) -> str:
    height = Decimal(height_cm) / 100
    return str((Decimal(weight_kg) / height**2).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def _shadow(rust_bmi):
    """Python vẫn là kết quả dùng thật; Rust lệch hoặc lỗi chỉ được ghi lại."""
    log = logging.getLogger(__name__)

    def bmi(height_cm: str, weight_kg: str) -> str:
        expected = _bmi_python(height_cm, weight_kg)
        try:
            same = rust_bmi(height_cm, weight_kg) == expected
        except Exception as error:  # Rust lỗi không được làm hỏng lần lưu phiếu
            log.warning('Rust tính BMI Mẫu 03 báo lỗi %s; đang dùng kết quả Python.', type(error).__name__)
        else:
            if not same:
                log.warning('Rust tính BMI Mẫu 03 khác Python; đang dùng kết quả Python.')
        return expected

    return bmi


def _select_bmi():
    mode = os.environ.get('MINHDUC_RUST_CORE')
    if mode in ('1', 'shadow'):
        try:
            from _minhduc_core import bmi
        except (ImportError, OSError):
            logging.getLogger(__name__).warning('Không nạp được mô-đun Rust tính BMI Mẫu 03. Đang dùng Python.')
        else:
            return bmi if mode == '1' else _shadow(bmi)
    return _bmi_python


calculate_bmi = _select_bmi()
