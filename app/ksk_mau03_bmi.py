"""BMI for validated Mẫu 03 measurements in centimetres and kilograms."""

import logging
import os
from decimal import Decimal, ROUND_HALF_UP


def _bmi_python(height_cm: str, weight_kg: str) -> str:
    height = Decimal(height_cm) / 100
    return str((Decimal(weight_kg) / height**2).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def _select_bmi():
    if os.environ.get('MINHDUC_RUST_CORE') == '1':
        try:
            from _minhduc_core import bmi
        except (ImportError, OSError):
            logging.getLogger(__name__).warning('Không nạp được mô-đun Rust tính BMI Mẫu 03. Đang dùng Python.')
        else:
            return bmi
    return _bmi_python


calculate_bmi = _select_bmi()
