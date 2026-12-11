"""Native equivalence through the public date functions and the shadow counters."""
from datetime import date
import logging
import os
from random import Random
import sys
from types import SimpleNamespace
from unicodedata import normalize

from fastapi import HTTPException
import pytest

from app import ksk_mau03_fields, labels, m5, rust_core
from scripts import install_health
from tests.test_windows_installer import _good_facts


LOG = logging.getLogger(__name__)
SAMPLES = 10_000
FUNCTIONS = rust_core.DATE_FUNCTIONS


@pytest.fixture
def native():
    if os.getenv('MINHDUC_REQUIRE_NATIVE_DATE_TESTS') == '1':
        import _minhduc_core
        return _minhduc_core
    return pytest.importorskip('_minhduc_core')


def bind(monkeypatch, module, slot, function, python, stats):
    monkeypatch.setattr(module, slot, rust_core.select(
        function, python, LOG, environ={function.env: 'shadow'}, stats=stats))


def outcome(call, *args):
    try:
        return call(*args)
    except HTTPException as error:
        return type(error), error.status_code, error.detail
    except (TypeError, ValueError) as error:
        return type(error), str(error)


def check_counts(stats, function, calls):
    counters = stats.totals()[function.key]
    assert [counters[key] for key in rust_core.COUNTERS] == [calls, 0, 0]
    print(f"{function.key}: calls={calls}, mismatches=0, rust_errors=0")


def test_native_parse_and_show_day(native, monkeypatch):
    random = Random(20261212)
    samples = [None, '', '  ', ' 29/02/2000 ', '29/02/1900', '29/02/2100', '1900-01-01',
               '2100-12-31', '2000-12-31', '2001-01-01', '2.3-2020', '0000-01-01',
               '2024-00-01', '2024-01-00', '2024-04-31', '1/1/2026\ud800', '２０２４-０２-２９']
    samples.extend(normalize(form, 'Ngày khám') for form in ('NFC', 'NFD'))
    for index in range(SAMPLES):
        generated = date.fromordinal(random.randint(1, date.max.toordinal()))
        year, month, day = generated.year, generated.month, generated.day
        if index % 2:
            text = f'{year:04}-{month:02}-{day:02}'
        else:
            text = f'{day}/{month}.{year:04}'
        if index % 5 == 0:
            text = text.translate(str.maketrans('0123456789', '٠١٢٣٤٥٦٧٨٩'))
        samples.append(text)
        if index % 5 == 0:
            samples.append(f'{year:04}-{random.randint(13, 99):02}-{day:02}')
    samples.extend(['2026-12-31T16:59:59Z', '2026-12-31T17:00:00Z', '2027-01-01T01:00:00+07:00'])

    parse_expected = [outcome(labels.parse_day, value) for value in samples]
    show_expected = [labels.show_day(value) for value in samples]
    for value, expected in zip(samples, parse_expected, strict=True):
        assert outcome(native.parse_day, str(value or '').strip()) == expected
    assert callable(native.show_day)

    stats = rust_core.ShadowStats()
    bind(monkeypatch, labels, '_parse_date', rust_core.PARSE_DAY, labels._parse_day_python, stats)
    bind(monkeypatch, labels, '_format_day', rust_core.SHOW_DAY, labels._show_day_python, stats)
    assert [outcome(labels.parse_day, value) for value in samples] == parse_expected
    assert [labels.show_day(value) for value in samples] == show_expected
    check_counts(stats, rust_core.PARSE_DAY, sum(not isinstance(value, tuple) for value in parse_expected))
    check_counts(stats, rust_core.SHOW_DAY, len(samples))
    print(f'parse_day: {len(samples)} native comparisons including expected validation errors')


def test_native_m5_and_mau03_keep_distinct_age_semantics(native, monkeypatch):
    random = Random(20261213)
    dates = (
        ('2000-02-29', '2024-02-29'), ('2000-02-29', '2100-02-28'),
        ('1900-01-01', '2100-01-01'), ('2026-12-31', '2027-01-01'),
        ('2026-12-31', '2026-12-31'), ('2027-01-01', '2026-12-31'),
        ('2000-02-29', '2025-03-01'), ('2020-W01-3', '2026-01-01'),
        (None, '2026-01-01'), ('', ''), (' ', '2026-01-01'),
        ('2025-02-29', '2026-01-01'), ('2025-01-01', ' 2026-01-01 '),
        ('01/01/2025', '2026-01-01'), ('2025-01-01', None), ('2025-01-01', 'sai'),
    )
    low, high = date(1900, 1, 1).toordinal(), date(2100, 12, 31).toordinal()
    pairs = list(dates) + [(date.fromordinal(random.randint(low, high)).isoformat(),
                           date.fromordinal(random.randint(low, high)).isoformat()) for _ in range(SAMPLES)]
    lab_pairs = [(born, sample + 'T16:59:59Z' if sample and sample[:4].isdigit() and len(sample) == 10 else sample)
                 for born, sample in pairs]
    lab_pairs += [('2027-01-01', '2026-12-31T16:59:59Z'), ('2027-01-01', '2026-12-31T17:00:00Z')]
    expected_months = [outcome(m5.age_at, *pair) for pair in lab_pairs]
    expected_years = [outcome(ksk_mau03_fields.age_at, *pair) for pair in pairs]
    assert expected_months[-2:] == [(HTTPException, 422, 'Ngày lấy mẫu trước ngày sinh'), 0]
    assert expected_years[4:6] == [0, -1]
    assert callable(native.m5_age_at) and callable(native.mau03_age_at)

    stats = rust_core.ShadowStats()
    bind(monkeypatch, m5, '_age_months', rust_core.M5_AGE_AT, m5._age_months_python, stats)
    bind(monkeypatch, ksk_mau03_fields, '_age_years', rust_core.MAU03_AGE_AT,
         ksk_mau03_fields._age_years_python, stats)
    assert [outcome(m5.age_at, *pair) for pair in lab_pairs] == expected_months
    assert [outcome(ksk_mau03_fields.age_at, *pair) for pair in pairs] == expected_years
    check_counts(stats, rust_core.M5_AGE_AT,
                 sum(isinstance(value, int) or (isinstance(value, tuple) and value[0] is HTTPException)
                     for value in expected_months))
    check_counts(stats, rust_core.MAU03_AGE_AT, sum(isinstance(value, int) for value in expected_years))


@pytest.mark.parametrize('function', FUNCTIONS, ids=lambda f: f.key)
def test_date_switch_is_shadow_only_and_counts_faults(function, monkeypatch, caplog):
    calls = iter(['synthetic mismatch', ValueError('synthetic secret')])

    def rust(_value):
        result = next(calls)
        if isinstance(result, Exception):
            raise result
        return result

    def python(_value):
        return 'python'

    monkeypatch.setitem(sys.modules, rust_core.MODULE, SimpleNamespace(**{function.attribute: rust}))
    for settings in ({}, {function.env: '0'}, {function.env: '1'}):
        assert rust_core.select(function, python, LOG, environ=settings) is python
    stats = rust_core.ShadowStats()
    run = rust_core.select(function, python, LOG, environ={function.env: 'shadow'}, stats=stats)
    assert run('synthetic input') == run('synthetic input') == 'python'
    counts = stats.totals()[function.key]
    assert [counts[key] for key in rust_core.COUNTERS] == [2, 1, 1]
    assert 'synthetic' not in caplog.text


def test_kiem_tra_reports_all_switches_counts_and_warnings(tmp_path, monkeypatch):
    stats = rust_core.ShadowStats(tmp_path / 'logs' / rust_core.STATS_NAME)
    stats.record(rust_core.PARSE_DAY.key, mismatch=True)
    stats.record(rust_core.M5_AGE_AT.key, rust_error=True)
    monkeypatch.setattr(install_health, '_probe_rust',
                        lambda *_args: {'loaded': True, 'file': '_minhduc_core.pyd', 'missing': []})
    env = {'CLINIC_DATA_DIR': str(tmp_path), rust_core.PARSE_DAY.env: 'shadow',
           rust_core.MAU03_AGE_AT.env: '1'}
    facts = install_health.rust_facts(env, tmp_path, include_dates=True)
    rows = {row['muc'].rsplit('(', 1)[-1][:-1]: row for row in install_health.evaluate({'rust': facts})
            if row['muc'].startswith('Công tắc Rust:')}
    assert set(rows) == {f.env for f in (*rust_core.FUNCTIONS.values(), *FUNCTIONS)}
    assert '1 lần gọi, 1 lệch, 0 lỗi Rust' in rows[rust_core.PARSE_DAY.env]['chi_tiet']
    assert 'CẢNH BÁO' in rows[rust_core.PARSE_DAY.env]['chi_tiet']
    assert rows[rust_core.PARSE_DAY.env]['dat'] and rows[rust_core.PARSE_DAY.env]['warning']
    assert '1 lần gọi, 0 lệch, 1 lỗi Rust' in rows[rust_core.M5_AGE_AT.env]['chi_tiet']
    assert 'CẢNH BÁO' in rows[rust_core.M5_AGE_AT.env]['chi_tiet']
    assert not rows[rust_core.M5_AGE_AT.env].get('warning')  # Chỉ dòng đang shadow có nhãn riêng.
    assert '0 lần gọi, 0 lệch, 0 lỗi Rust' in rows[rust_core.SHOW_DAY.env]['chi_tiet']
    invalid = rows[rust_core.MAU03_AGE_AT.env]['chi_tiet']
    assert 'không hợp lệ' in invalid and 'hoặc 1' not in invalid


def test_kiem_tra_cli_writes_one_line_per_switch(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('CLINIC_DATA_DIR', str(tmp_path))
    output = tmp_path / 'health.txt'
    install_health.main(['--output', str(output)])
    rendered = output.read_text(encoding='utf-8-sig')
    assert rendered == capsys.readouterr().out
    for function in (*rust_core.FUNCTIONS.values(), *FUNCTIONS):
        assert rendered.count(f'({function.env})') == 1


@pytest.mark.parametrize(('fault', 'other_failure', 'label', 'exit_code'), [
    ('mismatch', False, 'CẢNH BÁO', 0),
    ('rust_error', False, 'CẢNH BÁO', 0),
    (None, False, 'ĐẠT      ', 0),
    ('mismatch', True, 'CẢNH BÁO', 1),
])
def test_kiem_tra_shadow_warning_does_not_block_health(
        tmp_path, monkeypatch, capsys, fault, other_failure, label, exit_code):
    function = rust_core.PARSE_DAY
    stats = rust_core.ShadowStats(tmp_path / 'logs' / rust_core.STATS_NAME)
    stats.record(function.key, mismatch=fault == 'mismatch', rust_error=fault == 'rust_error')
    monkeypatch.setenv('CLINIC_DATA_DIR', str(tmp_path))
    monkeypatch.setenv(function.env, 'shadow')
    monkeypatch.setattr(install_health, '_probe_rust',
                        lambda *_args: {'loaded': True, 'file': '_minhduc_core.pyd', 'missing': []})
    facts = _good_facts()
    now = install_health.datetime.now(install_health.timezone.utc)
    facts['backup_state']['last_success_utc'] = now.isoformat()
    facts['cert_not_after'] = date(now.year + 1, 12, 31).isoformat() + 'T00:00:00+00:00'
    if other_failure:
        facts['login_page'] = False
    monkeypatch.setattr(install_health, 'collect', lambda env, state: facts)

    assert install_health.main([]) == exit_code
    report = capsys.readouterr().out
    assert f'[{label}] Công tắc Rust: {function.label} ({function.env})' in report
    assert f'1 lần gọi, {int(fault == "mismatch")} lệch, {int(fault == "rust_error")} lỗi Rust' in report
    total = sum(line.startswith('[') for line in report.splitlines())
    assert f'Tổng: {total - exit_code}/{total} mục ĐẠT.' in report
    assert ('Có mục KHÔNG ĐẠT:' in report) is other_failure
