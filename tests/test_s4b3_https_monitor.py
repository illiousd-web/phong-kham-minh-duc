"""The downtime probe tolerates an unhealthy sample when the updater signals stop."""
from contextlib import nullcontext
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize('recovers', [True, False])
def test_monitor_finishes_after_stop_signal(tmp_path, monkeypatch, recovers):
    probe = Path(__file__).resolve().parents[1] / '.github/scripts/windows_upgrade_data.py'
    measure = runpy.run_path(str(probe))['measure']
    clock = 0.0
    samples = 0

    def sleep(seconds):
        nonlocal clock
        clock += seconds

    def get(path, *, timeout):
        nonlocal samples
        assert (path, timeout) == ('/api/health', 1)
        samples += 1
        if samples == 2:
            (tmp_path / 'stop').touch()
        return SimpleNamespace(is_success=samples == 1 or (recovers and samples >= 3))

    globals_ = measure.__globals__
    monkeypatch.setitem(globals_, 'monotonic', lambda: clock)
    monkeypatch.setitem(globals_, 'sleep', sleep)
    monkeypatch.setitem(globals_, 'client', lambda stack, env: stack.enter_context(
        nullcontext(SimpleNamespace(get=get))))
    if recovers:
        measure({}, tmp_path)
        assert (tmp_path / 'seconds').read_text() == '0.50'
    else:
        with pytest.raises(RuntimeError, match='within the final sampling window'):
            measure({}, tmp_path)
        assert clock < 6
        assert not (tmp_path / 'seconds').exists()
    assert (tmp_path / 'ready').is_file()


@pytest.mark.parametrize(('arrival', 'accepted'), [(5.49, True), (5.50, True), (5.51, False)])
def test_monitor_recovery_deadline(tmp_path, monkeypatch, arrival, accepted):
    probe = Path(__file__).resolve().parents[1] / '.github/scripts/windows_upgrade_data.py'
    measure = runpy.run_path(str(probe))['measure']
    clock = 0.0
    samples = 0

    def sleep(duration):
        nonlocal clock
        clock += duration

    def get(path, *, timeout):
        nonlocal samples, clock
        assert (path, timeout) == ('/api/health', 1)
        samples += 1
        if samples == 2:
            (tmp_path / 'stop').touch()
            return SimpleNamespace(is_success=False)
        if samples == 3:
            # The final window starts at t=0.50. Simulate when the response arrives.
            clock = arrival
        return SimpleNamespace(is_success=True)

    globals_ = measure.__globals__
    monkeypatch.setitem(globals_, 'monotonic', lambda: clock)
    monkeypatch.setitem(globals_, 'sleep', sleep)
    monkeypatch.setitem(globals_, 'client', lambda stack, env: stack.enter_context(
        nullcontext(SimpleNamespace(get=get))))
    if accepted:
        measure({}, tmp_path)
        assert (tmp_path / 'seconds').read_text() == f'{arrival:.2f}'
    else:
        with pytest.raises(RuntimeError, match='within the final sampling window'):
            measure({}, tmp_path)
        assert not (tmp_path / 'seconds').exists()
