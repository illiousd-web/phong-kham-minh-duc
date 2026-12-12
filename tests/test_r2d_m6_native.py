import importlib
import logging
import os
import random
import sys
import unicodedata
from types import SimpleNamespace

import pytest

from app import m6, rust_core
from scripts import install_health

LOG = logging.getLogger(__name__)
FUNCTIONS = (
    (rust_core.M6_FOLD, m6._fold_python),
    (rust_core.M6_NORM_STRENGTH, m6._norm_strength_python),
)
STRESS_TEXT = (
    '', ' \t\n', 'ĐỎ', 'Đ\u0301\u0323', 'A\u00a0B', 'A\u200bB', 'A\u034fB',
    '500 mg/5ml', '0,5 g', '1.000 mg', '1.3e-10 µg', '\ud800Đ',
    'A\U00013440B', 'A\U0001e4ecB', 'A\u1c89B',  # Casing/combining/format across Unicode versions.
    'ΟΣ', 'ΟΣ\u200b ΑΣ', 'İIıi', 'A\x1cB', 'A\u202fB', '\ufeffA\u2060B',
)


def native_module():
    try:
        return importlib.import_module(rust_core.MODULE)
    except (ImportError, OSError) as error:
        if os.environ.get('MINHDUC_REQUIRE_NATIVE_M6_TESTS') == '1':
            pytest.fail(f'Không tải được wheel Rust cho M6: {type(error).__name__}')
        pytest.skip('Cần cài wheel Rust cho bài kiểm thử native M6')


def random_samples():
    rng = random.Random(20261212)
    alphabet = tuple('AaZz đĐàẮộưởỸỵêΣΙẞ0,5./mg') + (
        '\u00a0', '\u200b', '\u200c', '\u200d', '\u2060', '\ufeff', '\u034f',
        '\ufe0f', '\U000e0100', '\n', '\t', '\u0301', '\u0323', '\u202f',
        '\ud800', '\U00013440', '\U0001e4ec', '\u1c89',
    )
    for i in range(10_000):
        value = ''.join(rng.choices(alphabet, k=rng.randint(0, 36)))
        yield unicodedata.normalize('NFD' if i % 2 else 'NFC', value)


@pytest.mark.parametrize(('function', 'python'), FUNCTIONS, ids=['fold', 'norm_strength'])
def test_native_m6_exact_text_and_shadow_counts(function, python):
    native = getattr(native_module(), function.attribute)
    stats = rust_core.ShadowStats()
    shadow = rust_core.select(function, python, LOG, environ={function.env: 'shadow'}, stats=stats)
    samples = (*STRESS_TEXT, *random_samples())
    for value in samples:
        expected = python(value)
        assert shadow(value) == expected
    for value in (None, 5, b'500mg'):
        with pytest.raises((AttributeError, TypeError)) as expected:
            python(value)
        with pytest.raises(type(expected.value)):
            native(value)
        with pytest.raises(type(expected.value)):
            shadow(value)
    counts = stats.totals()[function.key]
    assert [counts[key] for key in rust_core.COUNTERS] == [len(samples), 0, 0]
    print(f'{function.key}: Unicode={unicodedata.unidata_version}, calls={counts["calls"]}, '
          f'mismatches={counts["mismatches"]}, rust_errors={counts["rust_errors"]}')


@pytest.mark.parametrize(('function', 'python'), FUNCTIONS, ids=['fold', 'norm_strength'])
def test_m6_shadow_only_returns_python_on_mismatch_and_error(function, python, monkeypatch, caplog):
    calls = iter(['synthetic foreign result', ValueError('synthetic hidden detail')])

    def rust(_value):
        result = next(calls)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setitem(sys.modules, rust_core.MODULE, SimpleNamespace(**{function.attribute: rust}))
    for env in ({}, {function.env: '0'}, {function.env: '1'}):
        assert rust_core.select(function, python, LOG, environ=env) is python

    stats = rust_core.ShadowStats()
    run = rust_core.select(function, python, LOG, environ={function.env: 'shadow'}, stats=stats)
    value = 'synthetic\u200b, 5'
    assert run(value) == run(value) == python(value)
    assert [stats.totals()[function.key][key] for key in rust_core.COUNTERS] == [2, 1, 1]
    assert 'synthetic' not in caplog.text


def test_kiem_tra_warns_for_each_m6_switch(tmp_path, monkeypatch):
    stats = rust_core.ShadowStats(tmp_path / 'logs' / rust_core.STATS_NAME)
    monkeypatch.setattr(install_health, '_probe_rust',
                        lambda *_args: {'loaded': True, 'file': '_minhduc_core.pyd', 'missing': []})
    stats.record(rust_core.M6_FOLD.key, mismatch=True)
    stats.record(rust_core.M6_NORM_STRENGTH.key, rust_error=True)
    env = {function.env: 'shadow' for function, _ in FUNCTIONS}
    facts = install_health.rust_facts(env, tmp_path, include_dates=True)
    rows = install_health.evaluate({'rust': facts})
    for (function, _), detail in zip(FUNCTIONS, ('1 lệch, 0 lỗi Rust', '0 lệch, 1 lỗi Rust'), strict=True):
        row, = [row for row in rows if row['muc'].endswith(f'({function.env})')]
        assert row['dat'] and row['warning']
        assert detail in row['chi_tiet']
