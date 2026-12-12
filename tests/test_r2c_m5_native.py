"""Differential tests for the optional M5 extension with a Python oracle."""
from decimal import Decimal, DecimalException, Inexact, localcontext
import logging
import os
from random import Random
import sys
from types import SimpleNamespace

import pytest

from app import m5, rust_core
from scripts import install_health


LOG = logging.getLogger(__name__)
FUNCTIONS = rust_core.M5_FUNCTIONS


@pytest.fixture
def native():
    if os.getenv('MINHDUC_REQUIRE_NATIVE_M5_TESTS') == '1':
        import _minhduc_core
        return _minhduc_core
    return pytest.importorskip('_minhduc_core')


def outcome(function, *args):
    try:
        result = function(*args)
    except (ValueError, TypeError, AttributeError, DecimalException) as error:
        return 'error', type(error), str(error)
    return 'ok', result.as_tuple() if isinstance(result, Decimal) else result


def samples(name):
    random = Random(20261212)
    for index in range(10_000):
        places = index % 9
        whole = random.randrange(10**15)
        if index % 3 == 0:
            fractional = ''.join(str(random.randrange(10)) for _ in range(places)) + '5'
        else:
            fractional = ''.join(str(random.randrange(10)) for _ in range(random.randint(1, 50)))
        text = f'{whole}.{fractional}'
        if index % 4 == 0:
            text = text.replace('.', ',')
        if name == 'strict_upper':
            yield (f'  <\u2003{text}  ',)
        else:
            if index % 2:
                text = '-' + text
            if index % 5 == 0:
                text = text.translate(str.maketrans('0123456789', '０１２３４５６７８９'))
            yield (text,) if name == 'number' else (text, places)

    boundaries = ['4,5', '1e3', '0', '-0.00', '1e-50', '1e-51', '999999999999999.9999',
                  '1000000000000000', '1000000000000000.00000000000001', '-1000000000000000.00000000000001',
                  'NaN', 'Infinity', None, '', '    ', 'chữ', '\ud800']
    if name == 'strict_upper':
        for value in [*boundaries, '<4,5', '≤4,5', '< 4.50', '<-4.5', '<1e3', '<\ud800',
                      '<1000000000000000.00000000000001', '<４.５']:
            yield (value,)
    else:
        for value in boundaries:
            yield (value,) if name == 'number' else (value, 2)


@pytest.mark.parametrize('function', FUNCTIONS, ids=lambda function: function.key)
def test_m5_native_equivalence_and_shadow_counter(native, monkeypatch, function):
    name = function.key.removeprefix('m5_')
    python = getattr(m5, f'_{name}_python')
    public = getattr(m5, name)
    rust = getattr(native, function.attribute)
    cases = list(samples(name))
    expected = [outcome(python, *args) for args in cases]
    assert [outcome(rust, *args) for args in cases] == expected

    stats = rust_core.ShadowStats()
    shadow = rust_core.select(function, python, LOG, environ={function.env: 'shadow'}, stats=stats)
    monkeypatch.setattr(m5, f'_{name}', shadow)
    assert [outcome(public, *args) for args in cases] == expected
    calls = sum(item[0] == 'ok' for item in expected)
    counters = stats.totals()[function.key]
    assert [counters[key] for key in rust_core.COUNTERS] == [calls, 0, 0]
    assert calls >= 10_000
    print(f'{function.key}: cases={len(cases)}, calls={calls}, mismatches=0, rust_errors=0')


@pytest.mark.parametrize('name', ['rounded_number', 'display_number'])
def test_m5_native_keeps_custom_decimal_context_and_scale(native, name):
    python = getattr(m5, f'_{name}_python')
    rust = getattr(native, f'm5_{name}')
    cases = [('2.125', 2), ('-2.125', 2), ('-0.0001', 2), ('1e15', 9),
             ('3.25', Decimal('2')), ('123.5', -1), ('123456', 2)]
    for precision, trap in [(28, False), (5, False), (28, True)]:
        with localcontext(prec=precision) as context:
            context.traps[Inexact] = trap
            for args in cases:
                expected = outcome(python, *args)
                context.clear_flags()
                assert outcome(rust, *args) == expected
                assert not any(context.flags.values())


@pytest.mark.parametrize('function', FUNCTIONS, ids=lambda function: function.key)
def test_m5_shadow_counts_mismatch_error_and_off_without_input_logging(monkeypatch, caplog, function):
    expected = Decimal('4.50') if function.decimal_result else '4,50'
    wrong = Decimal('4.5') if function.decimal_result else '4,5'
    results = iter([wrong, ValueError('synthetic secret')])

    def rust(_argument):
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return result

    def python(_argument):
        return expected

    monkeypatch.setitem(sys.modules, rust_core.MODULE, SimpleNamespace(**{function.attribute: rust}))
    for settings in ({}, {function.env: '0'}, {function.env: '1'}):
        assert rust_core.select(function, python, LOG, environ=settings) is python
    stats = rust_core.ShadowStats()
    shadow = rust_core.select(function, python, LOG, environ={function.env: 'shadow'}, stats=stats)
    assert shadow('synthetic input') is shadow('synthetic input') is expected
    counters = stats.totals()[function.key]
    assert [counters[key] for key in rust_core.COUNTERS] == [2, 1, 1]
    assert 'synthetic' not in caplog.text


def test_kiem_tra_registers_all_m5_switches_and_warns_without_failing(tmp_path, monkeypatch):
    stats = rust_core.ShadowStats(tmp_path / 'logs' / rust_core.STATS_NAME)
    for function in FUNCTIONS:
        stats.record(function.key, mismatch=True)
    monkeypatch.setattr(install_health, '_probe_rust',
                        lambda *_args: {'loaded': True, 'file': '_minhduc_core.pyd', 'missing': []})
    facts = install_health.rust_facts({function.env: 'shadow' for function in FUNCTIONS},
                                     tmp_path, include_m5=True)
    rows = install_health.evaluate({'rust': facts})
    for function in FUNCTIONS:
        (row,) = [row for row in rows if f'({function.env})' in row['muc']]
        assert row['dat'] and row['warning']
        assert '1 lần gọi, 1 lệch, 0 lỗi Rust' in row['chi_tiet']
        assert f'[CẢNH BÁO] {row["muc"]}' in install_health.render([row], {})
