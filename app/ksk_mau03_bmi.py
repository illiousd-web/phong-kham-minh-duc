"""BMI for validated Mẫu 03 measurements in centimetres and kilograms.

MINHDUC_RUST_CORE (công tắc của riêng hàm này, xem app/rust_core.py): không đặt hoặc
giá trị khác = Python; ``1`` = dùng Rust; ``shadow`` = chạy đối chiếu: luôn trả kết quả
Python, gọi thêm Rust để so, đếm số lần gọi/lệch và chỉ ghi cảnh báo khi lệch
(không ghi số đo của bệnh nhân).
"""

import logging
from decimal import Decimal, ROUND_HALF_UP

from . import rust_core


def _bmi_python(height_cm: str, weight_kg: str) -> str:
    height = Decimal(height_cm) / 100
    return str((Decimal(weight_kg) / height**2).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def _select_bmi():
    return rust_core.select(rust_core.FUNCTIONS['bmi'], _bmi_python, logging.getLogger(__name__))


calculate_bmi = _select_bmi()
