"""Dòng "Ngày in" trên phiếu in (app/print_forms.py) theo giờ Việt Nam.

Trước đây giờ in lấy từ đồng hồ máy chủ (datetime.now() không múi giờ). Máy chủ đặt
sai múi giờ thì phiếu ghi sai ngày, sai giờ in. Test giả lập máy chủ chậm đúng 24 giờ
so với Việt Nam (TZ=XXX17, tức UTC-17) như tests/test_vn_date_expiry.py. Dữ liệu giả lập.
"""
import io
import re
import time
from datetime import datetime, timedelta

import pytest
from pypdf import PdfReader

from app import print_forms
from app.labels import VN_TZ
from tests.test_workflows import client, prepare_visit, token


@pytest.fixture
def server_day_behind(monkeypatch):
    if not hasattr(time, 'tzset'):
        pytest.skip('Cần time.tzset để giả lập múi giờ máy chủ')
    monkeypatch.setenv('TZ', 'XXX17')
    time.tzset()
    try:
        assert datetime.now().date() == datetime.now(VN_TZ).date() - timedelta(days=1)
        yield
    finally:
        monkeypatch.undo()
        time.tzset()


def _printed_at(pdf):
    text = ' '.join(page.extract_text() or '' for page in PdfReader(io.BytesIO(pdf)).pages)
    found = re.search(r'in: (\d{2}/\d{2}/\d{4} \d{2}:\d{2})', text)
    assert found, text
    return datetime.strptime(found.group(1), '%d/%m/%Y %H:%M').replace(tzinfo=VN_TZ)


def _within_print_window(make_pdf):
    before = datetime.now(VN_TZ).replace(second=0, microsecond=0)
    printed = _printed_at(make_pdf())
    after = datetime.now(VN_TZ)
    assert before <= printed <= after, (before, printed, after)


def test_print_time_is_vietnam_time_when_server_clock_is_a_day_behind(server_day_behind):
    _within_print_window(lambda: print_forms.pdf_document(
        'follow_up', {'code': 'MD-V-R1', 'patient_name': 'Bệnh nhân giả lập'}))


def test_printed_intake_form_uses_vietnam_time(server_day_behind):
    _, visit = prepare_visit()
    reception = token('letan')

    def printed():
        response = client.get(f'/api/print/intake/{visit}', headers=reception)
        assert response.status_code == 200, response.text
        return response.content

    _within_print_window(printed)
