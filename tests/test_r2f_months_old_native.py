import importlib
import logging
import os
import random
import sys
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import administrative, rust_core
from app.labels import VN_TZ
from scripts import install_health

FUNCTION = rust_core.MONTHS_OLD
LOG = logging.getLogger(__name__)
BEFORE_MIDNIGHT = datetime(2025, 2, 27, 16, 59, 59, tzinfo=timezone.utc)
AFTER_MIDNIGHT = BEFORE_MIDNIGHT + timedelta(seconds=1)


def native_module():
    try:
        return importlib.import_module(rust_core.MODULE)
    except (ImportError, OSError) as error:
        if os.environ.get('MINHDUC_REQUIRE_NATIVE_MONTHS_OLD_TESTS') == '1':
            pytest.fail(f'Không tải được wheel Rust cho months_old: {type(error).__name__}')
        pytest.skip('Cần cài wheel Rust cho bài kiểm thử native months_old')


def random_pairs():
    rng = random.Random(20261212)
    start = date(1900, 1, 1).toordinal()
    end = date(2100, 12, 31).toordinal()
    for _ in range(10_000):
        birthday = date.fromordinal(rng.randint(start, end)).isoformat()
        day = date.fromordinal(rng.randint(start, end))
        clock = (rng.randrange(24), rng.randrange(60), rng.randrange(60))
        tz = rng.choice((timezone.utc, VN_TZ, timezone(timedelta(hours=-5))))
        yield birthday, datetime(day.year, day.month, day.day, *clock, tzinfo=tz)


def test_native_months_old_matches_python(monkeypatch):
    native_module()
    cases = [
        ('2025-01-31', BEFORE_MIDNIGHT),
        ('2025-01-31', AFTER_MIDNIGHT),
        ('2024-01-31', datetime(2024, 2, 29, tzinfo=VN_TZ)),
        ('2024-02-29', datetime(2025, 2, 28, tzinfo=VN_TZ)),
        ('2024-02-29', datetime(2025, 3, 1, tzinfo=VN_TZ)),
        ('2025-03-01', datetime(2025, 3, 1, tzinfo=VN_TZ)),
        ('2025-03-02', datetime(2025, 3, 1, tzinfo=VN_TZ)),
        ('0001-01-01', datetime(9999, 12, 31, tzinfo=VN_TZ)),
        ('2025-W03-3', datetime(2025, 2, 15, tzinfo=VN_TZ)),
    ]
    cases.extend(random_pairs())
    python = administrative._months_old_python
    monkeypatch.setattr(administrative, '_months_between', python)
    expected = [administrative.months_old(*pair) for pair in cases]
    stats = rust_core.ShadowStats()
    compare = rust_core.select(FUNCTION, python, LOG, environ={FUNCTION.env: 'shadow'}, stats=stats)
    monkeypatch.setattr(administrative, '_months_between', compare)
    assert [administrative.months_old(*pair) for pair in cases] == expected
    counts = stats.totals()[FUNCTION.key]
    assert [counts[key] for key in rust_core.COUNTERS] == [len(cases), 0, 0]
    print(f'months_old: calls={counts["calls"]}, mismatches={counts["mismatches"]}, '
          f'rust_errors={counts["rust_errors"]}')


def test_months_old_reads_clock_once_and_shares_vietnam_day(monkeypatch):
    clock = Mock(side_effect=[BEFORE_MIDNIGHT, AFTER_MIDNIGHT])
    monkeypatch.setattr(administrative, 'datetime', SimpleNamespace(now=clock))
    python = Mock(wraps=administrative._months_old_python)
    rust = Mock(wraps=administrative._months_old_python)
    monkeypatch.setitem(sys.modules, rust_core.MODULE, SimpleNamespace(months_old=rust))
    stats = rust_core.ShadowStats()
    run = rust_core.select(FUNCTION, python, LOG, environ={FUNCTION.env: 'shadow'}, stats=stats)
    monkeypatch.setattr(administrative, '_months_between', run)

    assert administrative.months_old(None) is None
    clock.assert_not_called()
    assert administrative.months_old('2025-01-28') == 0
    clock.assert_called_once_with(VN_TZ)
    python.assert_called_once_with(date(2025, 1, 28), date(2025, 2, 27))
    rust.assert_called_once_with(*python.call_args.args)
    assert python.call_args.args[1] is rust.call_args.args[1]
    assert administrative.months_old('2025-01-28', now=AFTER_MIDNIGHT) == 1
    assert python.call_args.args[1] is rust.call_args.args[1]
    clock.assert_called_once_with(VN_TZ)


def test_months_old_shadow_only_returns_python_on_fault(monkeypatch, caplog):
    rust = Mock(side_effect=[123, ValueError('synthetic hidden detail')])
    monkeypatch.setitem(sys.modules, rust_core.MODULE, SimpleNamespace(months_old=rust))
    python = administrative._months_old_python
    for env in ({}, {FUNCTION.env: '0'}, {FUNCTION.env: '1'}):
        assert rust_core.select(FUNCTION, python, LOG, environ=env) is python
    rust.assert_not_called()
    stats = rust_core.ShadowStats()
    run = rust_core.select(FUNCTION, python, LOG, environ={FUNCTION.env: 'shadow'}, stats=stats)
    monkeypatch.setattr(administrative, '_months_between', run)
    args = ('2025-01-31', AFTER_MIDNIGHT)
    assert administrative.months_old(*args) == administrative.months_old(*args) == 0
    assert [stats.totals()[FUNCTION.key][key] for key in rust_core.COUNTERS] == [2, 1, 1]
    assert 'synthetic' not in caplog.text
    assert '2025' not in caplog.text


def test_kiem_tra_warns_for_months_old(tmp_path, monkeypatch):
    stats = rust_core.ShadowStats(tmp_path / 'logs' / rust_core.STATS_NAME)
    stats.record(FUNCTION.key, mismatch=True)
    monkeypatch.setattr(install_health, '_probe_rust',
                        lambda *_args: {'loaded': True, 'file': '_minhduc_core.pyd', 'missing': []})
    facts = install_health.rust_facts({FUNCTION.env: 'shadow'}, tmp_path, include_dates=True)
    row, = [row for row in install_health.evaluate({'rust': facts})
            if row['muc'].endswith(f'({FUNCTION.env})')]
    assert row['dat'] and row['warning']
    assert '1 lần gọi, 1 lệch, 0 lỗi Rust' in row['chi_tiet']
