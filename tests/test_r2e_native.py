from decimal import Decimal, Inexact, Rounded, getcontext, localcontext
import random
import sys
from types import SimpleNamespace

import pytest
import _minhduc_core as native

from app import m5, rust_core
from scripts import install_health
from tests.test_r2e_python import NUMBER, ref

FUNCTION = rust_core.M5_EVALUATE


def bind(monkeypatch, stats):
    compare = rust_core.select(FUNCTION, m5._evaluate_python, m5._log,
                               environ={FUNCTION.env: 'shadow'}, stats=stats)
    monkeypatch.setattr(m5, '_evaluate', compare)


def samples():
    rng = random.Random(20261212)
    for i in range(10_000):
        low = str(Decimal(rng.randint(-50000, 50000)).scaleb(-3))
        high = str(Decimal(rng.randint(50001, 100000)).scaleb(-3))
        value = rng.choice([low, high, str(Decimal(rng.randint(-60000, 120000)).scaleb(-3)), ''])
        definition = dict(NUMBER, decimals=rng.randrange(9))
        rows = [ref(low, high)]
        if i % 5 == 1:
            rows = [ref(None, high)]
        elif i % 5 == 2:
            rows = [ref(low, None)]
        elif i % 5 == 3:
            rows = [ref(None, None, '< ' + high)]
        elif i % 5 == 4:
            definition = {'result_type': rng.choice(['choice', 'text'])}
            rows = [ref(None, None, rng.choice(['Âm tính', '(ghi chú)', '……', 'Giờ 1:', 'Đoạn trung tính']))]
            value = rng.choice([' ÂM TÍNH ', 'Dương tính', ''])
        rows.append(dict(rows[0], sex='Nữ', age_from=12, age_to=24))
        yield definition, rows, value, rng.choice(['Nam', 'Nữ', None]), rng.choice([None, 11, 12, 24, 25])
    yield NUMBER, [], None, None, None
    for value in ('5', '4.995', '4.994', '5.004', '5.005'):
        yield NUMBER, [ref(None, None, '<5')], value, 'Nam', 12
        yield NUMBER, [ref()], value, 'Nam', 12


def test_native_exact_result(monkeypatch):
    stats = rust_core.ShadowStats()
    bind(monkeypatch, stats)
    for args in samples():
        expected = m5._evaluate_python(*args)
        assert native.m5_evaluate(*args) == expected
        assert m5.evaluate(*args) == expected
    counts = stats.totals()[FUNCTION.key]
    assert [counts[key] for key in rust_core.COUNTERS] == [10011, 0, 0]
    print('m5_evaluate: calls=10011, mismatches=0, rust_errors=0')


def outcome(function, *args):
    try:
        result = function(*args)
    except (ValueError, AttributeError, ArithmeticError) as error:
        return type(error)
    return result.as_tuple() if isinstance(result, Decimal) else result


@pytest.mark.parametrize('preset', [True, False])
def test_unicode_decimal_and_context(monkeypatch, preset):
    stats = rust_core.ShadowStats()
    bind(monkeypatch, stats)
    texts = ['1e-12', '1e-13', '1e12', '1e13', '1e-999999', '1e999999', '1.235',
             '1000000000000000.00000000000001']
    for space in ('\u00a0', '\u2003', '\u3000'):
        for digit in ('٣', '３'):
            texts.extend([space + digit + space, digit + space + digit])
    for text in texts:
        with localcontext(Emin=-12, Emax=12) as ctx:
            ctx.flags[Rounded] = ctx.flags[Inexact] = preset
            for name, args in [('number', (text,)), ('rounded_number', (text, 2)),
                               ('display_number', (text, 2)), ('strict_upper', ('<' + text,))]:
                with localcontext():
                    expected = outcome(getattr(m5, name), *args)
                with localcontext():
                    assert outcome(getattr(native, 'm5_' + name), *args) == expected
            args = NUMBER, [ref()], text, 'Nữ', None
            with localcontext() as baseline:
                expected = outcome(m5._evaluate_python, *args)
                flags = baseline.flags.copy()
            with localcontext():
                assert outcome(native.m5_evaluate, *args) == expected
            assert outcome(m5.evaluate, *args) == expected
            assert getcontext() is ctx and ctx.flags.copy() == flags
            assert (ctx.Emin, ctx.Emax) == (-12, 12)
    counts = stats.totals()[FUNCTION.key]
    assert counts['calls'] > 0 and counts['mismatches'] == counts['rust_errors'] == 0


def test_shadow_faults(monkeypatch, caplog):
    def faulty(*args):
        getcontext().clear_flags()
        getcontext().prec = 8
        if args[2] == '4':
            raise ValueError('secret detail')
        return {'flag': 'secret result'}

    monkeypatch.setitem(sys.modules, rust_core.MODULE, SimpleNamespace(m5_evaluate=faulty))
    for env in ({}, {FUNCTION.env: '0'}, {FUNCTION.env: '1'}):
        assert rust_core.select(FUNCTION, m5._evaluate_python, m5._log, environ=env) is m5._evaluate_python
    stats = rust_core.ShadowStats()
    bind(monkeypatch, stats)
    with localcontext(prec=28) as ctx:
        ctx.flags[Rounded] = ctx.flags[Inexact] = True
        for value in ('3', '4'):
            args = NUMBER, [ref()], value, 'secret input', 20
            assert m5.evaluate(*args) == m5._evaluate_python(*args)
            assert ctx.prec == 28 and ctx.flags[Rounded] and ctx.flags[Inexact]
    assert 'secret' not in caplog.text
    assert [stats.totals()[FUNCTION.key][key] for key in rust_core.COUNTERS] == [2, 1, 1]


def test_health_warning(tmp_path, monkeypatch):
    stats = rust_core.ShadowStats(tmp_path / 'logs' / rust_core.STATS_NAME)
    stats.record(FUNCTION.key, mismatch=True)
    monkeypatch.setattr(install_health, '_probe_rust',
                        lambda *_: {'loaded': True, 'file': '_minhduc_core.pyd', 'missing': []})
    facts = install_health.rust_facts({FUNCTION.env: 'shadow'}, tmp_path, include_m5=True)
    row, = [row for row in install_health.evaluate({'rust': facts}) if FUNCTION.env in row['muc']]
    assert row['dat'] and row['warning']
    assert '1 lần gọi, 1 lệch, 0 lỗi Rust' in row['chi_tiet']


@pytest.mark.parametrize(('definition', 'refs', 'value'), [
    ({}, [], ''),
    ({}, [ref()], '3'),
    ({'result_type': 'unknown'}, [], ''),
    ({'result_type': 'unknown'}, [ref()], '3'),
    ({'result_type': 'unknown'}, [ref(), ref(None, None, 'Âm tính')], 'Dương tính'),
], ids=['empty-definition', 'missing-type-with-ref', 'unknown-type-empty',
        'unknown-type-numeric', 'unknown-type-qualitative'])
def test_native_evaluate_result_type_matches_python(definition, refs, value):
    args = definition, refs, value, 'Nữ', 12
    try:
        expected = m5._evaluate_python(*args)
    except KeyError as error:
        with pytest.raises(KeyError) as native_error:
            native.m5_evaluate(*args)
        assert native_error.value.args == error.args
    else:
        assert native.m5_evaluate(*args) == expected
