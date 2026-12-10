"""Kiểm hàm giữ kịch bản trong một ngày Việt Nam và hàm lùi năm an toàn với 29/02."""
from datetime import date, datetime, timedelta, timezone

import pytest

from tests.vn_day import VN, assert_same_vn_day, seconds_left_in_vn_day, wait_for_room_in_vn_day, years_before


class FakeClock:
    def __init__(self, start):
        self.current = start
        self.sleeps = []
        self.messages = []

    def now(self):
        return self.current

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.current += timedelta(seconds=seconds)

    def say(self, message):
        self.messages.append(message)


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


@pytest.mark.parametrize('moment, left', [
    (datetime(2026, 12, 10, 23, 59, 0, tzinfo=VN), 60),
    (utc(2026, 12, 10, 16, 59, 0), 60),
    (datetime(2026, 12, 11, 0, 0, 0, tzinfo=VN), 86400),
    (utc(2026, 12, 10, 17, 0, 1), 86399),
    (utc(2026, 12, 31, 16, 59, 59), 1),
])
def test_seconds_left_counts_to_vietnam_midnight(moment, left):
    assert seconds_left_in_vn_day(moment) == left


def test_seconds_left_refuses_a_time_without_zone():
    with pytest.raises(ValueError):
        seconds_left_in_vn_day(datetime(2026, 12, 10, 23, 59))


@pytest.mark.parametrize('needed', [0, -1, 86400, 90000])
def test_needed_seconds_must_fit_in_one_day(needed):
    clock = FakeClock(utc(2026, 12, 10, 5, 0))
    with pytest.raises(ValueError):
        wait_for_room_in_vn_day(needed, now=clock.now, sleep=clock.sleep, say=clock.say)
    assert clock.sleeps == []


@pytest.mark.parametrize('moment', [utc(2026, 12, 10, 5, 0), utc(2026, 12, 10, 16, 50, 0), utc(2026, 12, 10, 17, 0, 0)])
def test_no_wait_while_the_day_has_room(moment):
    # 16:50:00 UTC còn đúng 600 giây: đủ, không chờ.
    clock = FakeClock(moment)
    assert wait_for_room_in_vn_day(600, now=clock.now, sleep=clock.sleep, say=clock.say) == 0
    assert clock.sleeps == [] and clock.messages == []


def test_ci_failure_of_10_12_2026_is_replayed_then_avoided():
    # Lượt CI 48598302166 lần 1: fixture C4 bắt đầu 16:59:54 UTC, dựng xong 17:01:11 UTC.
    start, built = utc(2026, 12, 10, 16, 59, 54), utc(2026, 12, 10, 17, 1, 11)
    # Không chờ: ngày chốt là 10/12, bản ghi lúc dựng xong mang ngày 11/12 -> bài so ngày hỏng.
    assert start.astimezone(VN).date() == date(2026, 12, 10)
    assert built.astimezone(VN).date() == date(2026, 12, 11)
    with pytest.raises(AssertionError, match='vắt qua 00:00 giờ Việt Nam: chốt ngày 10/12/2026, kết thúc ngày 11/12/2026'):
        assert_same_vn_day(start.astimezone(VN).date(), now=lambda: built, what='Kịch bản C4')

    clock = FakeClock(start)
    waited = wait_for_room_in_vn_day(600, now=clock.now, sleep=clock.sleep, say=clock.say)
    assert waited == 7 and clock.sleeps == [7]
    assert clock.messages == ['Còn 6 giây tới 00:00 giờ Việt Nam, kịch bản cần 600 giây: '
                              'chờ 7 giây sang ngày mới rồi mới chạy.']
    today = clock.now().astimezone(VN).date()
    assert today == date(2026, 12, 11) and clock.now() == utc(2026, 12, 10, 17, 0, 1)
    # Lần chạy lâu nhất đo được trên CI là 138 giây; cả kịch bản vẫn trong ngày 11/12.
    assert_same_vn_day(today, now=lambda: clock.now() + timedelta(seconds=138))


def test_wait_happens_once_even_one_second_before_midnight():
    clock = FakeClock(utc(2026, 12, 31, 16, 59, 59))
    assert wait_for_room_in_vn_day(600, now=clock.now, sleep=clock.sleep, say=clock.say) == 2
    assert clock.now().astimezone(VN).date() == date(2027, 1, 1) and len(clock.messages) == 1


def test_default_notice_is_a_warning_that_ci_logs_show():
    # pytest giữ stderr của bài đạt; cảnh báo thì luôn hiện ở mục "warnings summary".
    clock = FakeClock(utc(2026, 12, 10, 16, 59, 0))
    with pytest.warns(UserWarning, match='Còn 60 giây tới 00:00 giờ Việt Nam.*chờ 61 giây sang ngày mới') as notices:
        assert wait_for_room_in_vn_day(600, now=clock.now, sleep=clock.sleep) == 61
    assert len(notices) == 1 and notices[0].filename == __file__


def test_same_day_check_passes_inside_the_day():
    assert_same_vn_day(date(2026, 12, 11), now=lambda: utc(2026, 12, 11, 16, 59, 59))


@pytest.mark.parametrize('day, years, expected', [
    (date(2026, 12, 10), 5, date(2021, 12, 10)),
    (date(2028, 2, 29), 5, date(2023, 2, 28)),
    (date(2028, 2, 29), 4, date(2024, 2, 29)),
    (date(2028, 3, 1), 5, date(2023, 3, 1)),
])
def test_years_before_keeps_the_day_except_29_february(day, years, expected):
    assert years_before(day, years) == expected


def test_plain_replace_breaks_on_29_february():
    # Cách tính cũ ở tests/test_s2c.py: ngày 29/02/2028 sẽ báo lỗi thay vì chạy bài kiểm.
    with pytest.raises(ValueError):
        date(2028, 2, 29).replace(year=2023)
