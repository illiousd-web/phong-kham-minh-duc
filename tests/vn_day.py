"""Giữ kịch bản kiểm thử dài trong cùng một ngày Việt Nam; tính ngày sinh an toàn với 29/02.

Kịch bản C4 "một ngày khám" (lan_tests/test_mot_ngay_kham.py) chốt ``today`` lúc dựng rồi
so báo cáo ngày, phiếu thu và nhật ký với ngày đó. Nếu chạy vắt qua 00:00 giờ Việt Nam
(17:00 UTC), bản ghi tạo sau nửa đêm thuộc ngày mới nên các bài so ngày hỏng dù phần mềm
đúng: CI ngày 12/11/2026 (2 bài) và 10/12/2026 (1 bài), cả hai lần dựng kịch bản lúc
16:59 UTC. Ở đây chỉ chờ sang ngày mới khi ngày hiện tại không còn đủ thời gian,
không nới phép so nào.
"""
from datetime import datetime, timedelta, timezone
import time
import warnings

VN = timezone(timedelta(hours=7))
DAY_SECONDS = 24 * 60 * 60


def utc_now():
    return datetime.now(timezone.utc)


def seconds_left_in_vn_day(now):
    """Số giây từ ``now`` (phải có múi giờ) tới 00:00 hôm sau theo giờ Việt Nam."""
    if now.tzinfo is None:
        raise ValueError('Cần thời điểm có múi giờ')
    local = now.astimezone(VN)
    midnight = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), VN)
    return (midnight - local).total_seconds()


def wait_for_room_in_vn_day(needed_seconds, *, now=utc_now, sleep=time.sleep, say=None):
    """Ngày Việt Nam còn ít hơn ``needed_seconds`` giây thì chờ qua 00:00 rồi mới chạy.

    Trả về tổng số giây đã chờ; 0 nếu ngày còn đủ thời gian.
    """
    if not 0 < needed_seconds < DAY_SECONDS:
        raise ValueError('Thời gian cần phải trong khoảng một ngày')
    waited = 0.0
    while True:
        left = seconds_left_in_vn_day(now())
        if left >= needed_seconds:
            return waited
        pause = left + 1
        message = (f'Còn {left:.0f} giây tới 00:00 giờ Việt Nam, kịch bản cần {needed_seconds} giây: '
                   f'chờ {pause:.0f} giây sang ngày mới rồi mới chạy.')
        (say or _say)(message)
        sleep(pause)
        waited += pause


def assert_same_vn_day(day, *, now=utc_now, what='Kịch bản'):
    """Kịch bản phải kết thúc trong đúng ngày Việt Nam đã chốt lúc bắt đầu."""
    current = now().astimezone(VN).date()
    assert current == day, (
        f'{what} vắt qua 00:00 giờ Việt Nam: chốt ngày {day:%d/%m/%Y}, kết thúc ngày {current:%d/%m/%Y}. '
        'Các bài so theo ngày không còn đúng; tăng số giây chừa trước 00:00.')


def years_before(day, years):
    """Cùng ngày, lùi ``years`` năm; 29/02 sang năm không nhuận thành 28/02."""
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def _say(message):
    # pytest giữ cả stderr gốc (mức fd) của bài đạt; cảnh báo thì hiện ở mục "warnings summary"
    # của log CI, cả khi chạy -q. stacklevel=3 chỉ về chỗ gọi wait_for_room_in_vn_day.
    warnings.warn(message, UserWarning, stacklevel=3)
