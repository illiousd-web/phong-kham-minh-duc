from datetime import date, datetime, timedelta, timezone

import pytest

from app.administrative import months_old
from app.labels import VN_TZ


@pytest.mark.parametrize(
    ('birthday', 'day', 'expected'),
    [
        ('2025-01-31', '2025-02-28', 0),
        ('2024-01-31', '2024-02-29', 0),
        ('2024-02-29', '2025-02-28', 11),
        ('2024-02-29', '2025-03-01', 12),
        ('2025-01-30', '2025-04-30', 3),
        ('2025-01-31', '2025-04-30', 2),
        ('2025-01-31', '2025-05-31', 4),
        ('2025-03-01', '2025-03-01', 0),
        ('2025-03-02', '2025-03-01', -1),
        ('2025-01-15', '2025-02-14', 0),
        ('0001-01-01', '9999-12-31', 119987),
        ('20250115', '2025-02-15', 1),
        ('2025-W03-3', '2025-02-15', 1),
        ('', '2025-02-15', None),
        (None, '2025-02-15', None),
    ],
)
def test_months_old_uses_birth_day_number(birthday, day, expected):
    now = datetime.fromisoformat(day).replace(tzinfo=VN_TZ)
    assert months_old(birthday, now) == expected


@pytest.mark.parametrize(
    ('birthday', 'error'),
    [
        ('31/01/2025', ValueError),
        ('2025-02-29', ValueError),
        (' ', ValueError),
        (date(2025, 1, 31), TypeError),
        (datetime(2025, 1, 31, tzinfo=VN_TZ), TypeError),
    ],
)
def test_months_old_invalid_birthday(birthday, error):
    with pytest.raises(error):
        months_old(birthday, datetime(2025, 2, 28, tzinfo=VN_TZ))


def test_months_old_uses_vietnam_midnight():
    before = datetime(2025, 1, 31, 16, 59, 59, tzinfo=timezone.utc)
    after = before + timedelta(seconds=1)

    assert months_old('2025-01-01', before) == 0
    assert months_old('2025-01-01', after) == 1


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason='Cần chốt quy ước kê đơn: nếu lấy ngày cuối tháng làm mốc thì đủ 1 tháng, Python hiện trả 0.',
)
@pytest.mark.parametrize('day', [datetime(2025, 2, 28, tzinfo=VN_TZ), datetime(2024, 2, 29, tzinfo=VN_TZ)])
def test_months_old_end_of_month_anniversary_for_child_prescribing(day):
    birthday = date(day.year, 1, 31).isoformat()
    assert months_old(birthday, day) == 1
