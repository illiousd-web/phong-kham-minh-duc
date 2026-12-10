import sys
import types
from decimal import Decimal, ROUND_HALF_UP
from random import Random

import pytest
from fastapi import HTTPException

from app import ksk_mau03_bmi, ksk_mau03_fields


def _legacy_bmi(height_cm, weight_kg):
    height = Decimal(height_cm) / 100
    return str((Decimal(weight_kg) / height**2).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def _physical_results(cases):
    results = []
    for height, weight in cases:
        try:
            cleaned = ksk_mau03_fields.clean_fields(
                'physical', {'height': height, 'weight': weight, 'grade': 'III'}, '2026-01-01',
            )
        except HTTPException as exc:
            results.append((exc.status_code, exc.detail))
        else:
            results.append(cleaned)
    return results


_EDGE_CASES = [
    ('', ''), ('', '56'), ('160', ''), ('  ', '56'), ('160', '  '),
    ('0', '56'), ('160', '0'), ('-0', '56'), ('-160', '56'), ('160', '-56'),
    ('160,00', ' 56,00 '), ('+160', '5.6e1'), ('１６０', '5_6'),
    ('199.99', '80.20'), ('200', '80.20'), ('200.01', '80.20'),
    ('200', '80.19'), ('200', '80.21'), ('400', '0.80'),
    ('0.01', '999'), ('999', '0.01'), ('999', '999'),
    ('999.01', '56'), ('160', '999.01'), ('1e10000', '56'), ('160', '1e10000'),
    ('0.001', '56'), ('160', '56.001'), ('0.009', '56'), ('NaN', '56'),
    ('160', 'Infinity'), ('160', '56,,0'), ('abc', '56'),
]


def test_python_bmi_matches_original_field_behavior(monkeypatch):
    monkeypatch.setattr(ksk_mau03_fields, 'calculate_bmi', _legacy_bmi)
    legacy = _physical_results(_EDGE_CASES)
    monkeypatch.setattr(ksk_mau03_fields, 'calculate_bmi', ksk_mau03_bmi._bmi_python)
    assert _physical_results(_EDGE_CASES) == legacy
    assert ksk_mau03_bmi._bmi_python('200', '80.2') == '20.1'
    assert ksk_mau03_bmi._bmi_python('400', '0.8') == '0.1'


def test_rust_bmi_matches_python_on_10000_seeded_inputs_and_edges(monkeypatch):
    native = pytest.importorskip('_minhduc_core')
    rng = Random(48503)

    def measurement():
        whole, fraction = divmod(rng.randint(1, 99_900), 100)
        return f'{whole}{rng.choice((".", ","))}{fraction:02d}'

    cases = _EDGE_CASES + [(measurement(), measurement()) for _ in range(10_000)]
    monkeypatch.setattr(ksk_mau03_fields, 'calculate_bmi', ksk_mau03_bmi._bmi_python)
    expected = _physical_results(cases)
    monkeypatch.setenv('MINHDUC_RUST_CORE', '1')
    rust_bmi = ksk_mau03_bmi._select_bmi()
    assert rust_bmi is native.bmi
    monkeypatch.setattr(ksk_mau03_fields, 'calculate_bmi', rust_bmi)
    for case, actual, original in zip(cases, _physical_results(cases), expected, strict=True):
        assert actual == original, case


@pytest.mark.parametrize('flag', [None, '0', 'true'])
def test_default_does_not_load_rust(monkeypatch, caplog, flag):
    if flag is None:
        monkeypatch.delenv('MINHDUC_RUST_CORE', raising=False)
    else:
        monkeypatch.setenv('MINHDUC_RUST_CORE', flag)
    monkeypatch.setitem(sys.modules, '_minhduc_core', None)
    assert ksk_mau03_bmi._select_bmi() is ksk_mau03_bmi._bmi_python
    assert not caplog.records


def test_rust_import_failure_warns_once_and_leaves_python_available(monkeypatch, caplog):
    monkeypatch.setenv('MINHDUC_RUST_CORE', '1')
    monkeypatch.setitem(sys.modules, '_minhduc_core', None)
    bmi = ksk_mau03_bmi._select_bmi()
    assert bmi is ksk_mau03_bmi._bmi_python
    assert bmi('160', '56') == bmi('160', '56') == '21.9'
    assert len(caplog.records) == 1
    assert caplog.records[0].levelname == 'WARNING'


# ---------- Chế độ chạy đối chiếu (MINHDUC_RUST_CORE=shadow) ----------

def _fake_core(monkeypatch, bmi):
    monkeypatch.setitem(sys.modules, '_minhduc_core', types.SimpleNamespace(bmi=bmi))


def _seeded_cases(count=10_000):
    rng = Random(48503)

    def measurement():
        whole, fraction = divmod(rng.randint(1, 99_900), 100)
        return f'{whole}{rng.choice((".", ","))}{fraction:02d}'

    return _EDGE_CASES + [(measurement(), measurement()) for _ in range(count)]


def test_shadow_returns_python_and_reports_mismatch_without_measurements(monkeypatch, caplog):
    monkeypatch.setenv('MINHDUC_RUST_CORE', 'shadow')
    calls = []

    def wrong(height_cm, weight_kg):
        calls.append((height_cm, weight_kg))
        return '99.9'

    _fake_core(monkeypatch, wrong)
    bmi = ksk_mau03_bmi._select_bmi()
    assert bmi('160', '56') == '21.9'
    assert calls == [('160', '56')]
    assert [record.levelname for record in caplog.records] == ['WARNING']
    message = caplog.records[0].getMessage()
    assert 'khác Python' in message
    assert not any(value in message for value in ('160', '56', '21.9', '99.9'))


def test_shadow_keeps_python_when_rust_raises(monkeypatch, caplog):
    monkeypatch.setenv('MINHDUC_RUST_CORE', 'shadow')

    def broken(height_cm, weight_kg):
        raise ValueError('Chiều cao hoặc cân nặng không hợp lệ')

    _fake_core(monkeypatch, broken)
    bmi = ksk_mau03_bmi._select_bmi()
    assert bmi('200', '80.2') == '20.1'
    assert len(caplog.records) == 1
    assert 'ValueError' in caplog.records[0].getMessage()


def test_shadow_keeps_python_errors_unchanged(monkeypatch):
    monkeypatch.setenv('MINHDUC_RUST_CORE', 'shadow')
    _fake_core(monkeypatch, lambda height_cm, weight_kg: '1.0')
    bmi = ksk_mau03_bmi._select_bmi()
    with pytest.raises(Exception) as python_error:
        ksk_mau03_bmi._bmi_python('0', '56')
    with pytest.raises(Exception) as shadow_error:
        bmi('0', '56')
    assert type(shadow_error.value) is type(python_error.value)


@pytest.mark.parametrize('flag', ['Shadow', 'shadow ', 'SHADOW'])
def test_shadow_flag_is_exact(monkeypatch, caplog, flag):
    monkeypatch.setenv('MINHDUC_RUST_CORE', flag)
    _fake_core(monkeypatch, lambda height_cm, weight_kg: '99.9')
    assert ksk_mau03_bmi._select_bmi() is ksk_mau03_bmi._bmi_python
    assert not caplog.records


def test_shadow_import_failure_warns_once_and_uses_python(monkeypatch, caplog):
    monkeypatch.setenv('MINHDUC_RUST_CORE', 'shadow')
    monkeypatch.setitem(sys.modules, '_minhduc_core', None)
    assert ksk_mau03_bmi._select_bmi() is ksk_mau03_bmi._bmi_python
    assert len(caplog.records) == 1
    assert caplog.records[0].levelname == 'WARNING'


def test_shadow_with_native_module_matches_python_through_mau03(monkeypatch, caplog):
    pytest.importorskip('_minhduc_core')
    cases = _seeded_cases()
    monkeypatch.setattr(ksk_mau03_fields, 'calculate_bmi', ksk_mau03_bmi._bmi_python)
    expected = _physical_results(cases)
    monkeypatch.setenv('MINHDUC_RUST_CORE', 'shadow')
    monkeypatch.setattr(ksk_mau03_fields, 'calculate_bmi', ksk_mau03_bmi._select_bmi())
    assert _physical_results(cases) == expected
    assert not [record for record in caplog.records if record.name == ksk_mau03_bmi.__name__]
