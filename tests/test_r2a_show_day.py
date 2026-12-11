from datetime import date
import logging
from random import Random
import sys
from types import SimpleNamespace
from unicodedata import normalize

import pytest

from app import labels, rust_core


FUNCTION = rust_core.SHOW_DAY
LOG = logging.getLogger('tests.r2a_show_day')
BOUNDARIES = [
    None, False, 0, 20261211, [], '', ' \u2003', '2026-01-01', '0000-00-00', '9999-99-99ghi chú',
    '2026-11-08T16:59:59Z', '2026-11-08T17:00:00Z',
    '2026-11-08T18:30:00.123456+00:00', '2027-01-01T00:00:00+07:00',
    '2026-11-99T18:30:00+00:00', '2026-1-01', '2026–01–01',
    '２０２６-１２-１１', '٢٢٢٢-١٢-௧௧', '𝟚𝟘𝟚𝟞-𝟙𝟚-𝟙𝟙', '²026-12-11',
    '2026-12-11\ud800', '202\ud800-12-11', '\ud800',
    *(normalize(form, value) for form in ('NFC', 'NFD')
      for value in ('  Ngày khám  ', '2026-12-11 Ngày khám', '2026-12-ó1')),
]


def random_dates():
    random = Random(20261211)
    for index in range(10_000):
        text = date.fromordinal(random.randint(1, date.max.toordinal())).isoformat()
        variant = index % 5
        if variant == 1:
            text = text.translate(str.maketrans('0123456789', random.choice([
                '０１２３４５６７８９', '٠١٢٣٤٥٦٧٨٩', '𝟘𝟙𝟚𝟛𝟜𝟝𝟞𝟟𝟠𝟡',
            ])))
        elif variant == 2:
            text += f'T{random.randrange(24):02}:59:59{random.choice(("Z", "+07:00", "-03:00"))}'
        elif variant == 3:
            pos = random.randrange(len(text))
            text = text[:pos] + random.choice('xế–³') + text[pos + 1:]
        elif variant == 4:
            text += normalize(random.choice(['NFC', 'NFD']), ' Ngày khám')
        yield text


def test_show_day_shadow_matches_native_on_boundaries_and_10000_seeded_inputs(monkeypatch):
    native = pytest.importorskip('_minhduc_core')
    assert callable(native.show_day)
    samples = BOUNDARIES + list(random_dates())
    expected = [labels._show_day_python(labels.local_day(value)) for value in samples]
    stats = rust_core.ShadowStats()
    monkeypatch.setattr(labels, '_format_day', rust_core.select(
        FUNCTION, labels._show_day_python, LOG, environ={FUNCTION.env: 'shadow'}, stats=stats))
    assert [labels.show_day(value) for value in samples] == expected
    totals = stats.totals()[FUNCTION.key]
    assert (totals['calls'], totals['mismatches'], totals['rust_errors']) == (len(samples), 0, 0)


def test_show_day_defaults_to_python_and_never_accepts_primary_rust(monkeypatch):
    def forbidden(_value):
        pytest.fail('Native formatter must not run')

    monkeypatch.setitem(sys.modules, rust_core.MODULE, SimpleNamespace(show_day=forbidden))
    for settings in ({}, {FUNCTION.env: '0'}, {FUNCTION.env: '1'}):
        chosen = rust_core.select(FUNCTION, labels._show_day_python, LOG, environ=settings)
        assert chosen is labels._show_day_python
    assert rust_core.switch_state(FUNCTION, {FUNCTION.env: '1'}) == 'invalid'


def test_show_day_shadow_counts_errors_and_mismatches_without_logging_data(monkeypatch, caplog, tmp_path):
    outputs = iter(['native fixture result', ValueError('private fixture error')])

    def fake(_text):
        outcome = next(outputs)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setitem(sys.modules, rust_core.MODULE, SimpleNamespace(show_day=fake))
    stats = rust_core.ShadowStats(tmp_path / rust_core.STATS_NAME)
    monkeypatch.setattr(labels, '_format_day', rust_core.select(
        FUNCTION, labels._show_day_python, LOG, environ={FUNCTION.env: 'shadow'}, stats=stats))
    assert labels.show_day(value='2024-02-29') == '29/02/2024'
    assert labels.show_day('private fixture date') == 'private fixture date'

    class InvalidString:
        def __str__(self):
            raise TypeError('fixture cannot stringify')

    with pytest.raises(TypeError, match='fixture cannot stringify'):
        labels.show_day(InvalidString())
    totals = stats.totals()[FUNCTION.key]
    assert (totals['calls'], totals['mismatches'], totals['rust_errors']) == (2, 1, 1)
    assert rust_core.read_stats(stats.path)[FUNCTION.key] == totals
    assert len(caplog.records) == 2
    output = caplog.text + stats.path.read_text(encoding='utf-8')
    assert not any(secret in output for secret in (
        '2024-02-29', '29/02/2024', 'private fixture', 'native fixture result',
    ))
