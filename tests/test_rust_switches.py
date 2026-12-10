"""R1b: công tắc Rust theo từng hàm, số đếm chạy đối chiếu và dòng KIEM_TRA."""
from contextlib import contextmanager
import json
import logging
from random import Random
import sys
import types

import pytest

from app import ksk_mau03_bmi, ksk_mau03_fields, rust_core

BMI = rust_core.FUNCTIONS['bmi']
DEMO = rust_core.RustFunction(key='demo', env='MINHDUC_RUST_DEMO', label='Hàm thử', attribute='demo')
LOG = logging.getLogger('tests.rust_switches')


def _fake_core(monkeypatch, **functions):
    monkeypatch.setitem(sys.modules, rust_core.MODULE, types.SimpleNamespace(**functions))


def _python_demo(value):
    return value.upper()


def _no_switches(monkeypatch):
    monkeypatch.delenv(BMI.env, raising=False)
    monkeypatch.delenv(DEMO.env, raising=False)


# ---------- Công tắc ----------

def test_every_function_has_its_own_switch():
    functions = list(rust_core.FUNCTIONS.values())
    assert len({f.key for f in functions}) == len({f.env for f in functions}) == len(functions)
    assert all(f.env.startswith('MINHDUC_RUST_') for f in functions)
    assert BMI.env == 'MINHDUC_RUST_CORE'  # giữ hướng dẫn của PR #95


@pytest.mark.parametrize('value, state', [
    (None, 'off'), ('', 'off'), ('0', 'off'), ('shadow', 'shadow'), ('1', '1'),
    ('Shadow', 'invalid'), ('SHADOW', 'invalid'), ('shadow ', 'invalid'), ('true', 'invalid'), ('2', 'invalid'),
])
def test_switch_value_must_match_exactly(monkeypatch, caplog, value, state):
    _no_switches(monkeypatch)
    environ = {} if value is None else {BMI.env: value}
    assert rust_core.switch_state(BMI, environ) == state
    monkeypatch.setitem(sys.modules, rust_core.MODULE, None)
    chosen = rust_core.select(BMI, ksk_mau03_bmi._bmi_python, LOG, environ=environ, stats=rust_core.ShadowStats())
    assert chosen is ksk_mau03_bmi._bmi_python  # mô-đun Rust không nạp được
    if state in ('off', 'invalid'):
        assert not caplog.records  # tắt thì không thử nạp Rust
    else:
        assert [record.levelname for record in caplog.records] == ['WARNING']


def test_switches_are_independent_per_function(monkeypatch):
    _no_switches(monkeypatch)
    _fake_core(monkeypatch, bmi=lambda height_cm, weight_kg: '20.1', demo=lambda value: value.upper())
    native = sys.modules[rust_core.MODULE]
    stats = rust_core.ShadowStats()
    only_demo = {DEMO.env: '1'}
    assert rust_core.select(BMI, ksk_mau03_bmi._bmi_python, LOG, environ=only_demo, stats=stats) is ksk_mau03_bmi._bmi_python
    assert rust_core.select(DEMO, _python_demo, LOG, environ=only_demo, stats=stats) is native.demo
    only_bmi = {BMI.env: 'shadow'}
    assert rust_core.select(DEMO, _python_demo, LOG, environ=only_bmi, stats=stats) is _python_demo
    bmi = rust_core.select(BMI, ksk_mau03_bmi._bmi_python, LOG, environ=only_bmi, stats=stats)
    assert bmi not in (ksk_mau03_bmi._bmi_python, native.bmi)
    assert bmi('200', '80.2') == '20.1'
    assert set(stats.totals()) == {'bmi'}


def test_module_without_the_function_falls_back_to_python(monkeypatch, caplog):
    _fake_core(monkeypatch, bmi=lambda height_cm, weight_kg: '20.1')
    chosen = rust_core.select(DEMO, _python_demo, LOG, environ={DEMO.env: 'shadow'}, stats=rust_core.ShadowStats())
    assert chosen is _python_demo
    assert [record.getMessage() for record in caplog.records] == [
        'Không nạp được mô-đun Rust tính Hàm thử. Đang dùng Python.']


# ---------- Số đếm chạy đối chiếu ----------

def _shadow_bmi(monkeypatch, rust, stats):
    _fake_core(monkeypatch, bmi=rust)
    return rust_core.select(BMI, ksk_mau03_bmi._bmi_python, LOG, environ={BMI.env: 'shadow'}, stats=stats)


def test_shadow_counts_calls_mismatches_and_rust_errors(monkeypatch, caplog):
    answers = iter(['21.9', '99.9', ValueError('Chiều cao hoặc cân nặng không hợp lệ')])

    def rust(height_cm, weight_kg):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    stats = rust_core.ShadowStats()
    bmi = _shadow_bmi(monkeypatch, rust, stats)
    assert [bmi('160', '56') for _ in range(3)] == ['21.9'] * 3
    entry = stats.totals()['bmi']
    assert {name: entry[name] for name in rust_core.COUNTERS} == {'calls': 3, 'mismatches': 1, 'rust_errors': 1}
    assert set(entry) == set(rust_core.COUNTERS + rust_core.STAMPS)
    assert entry['since_utc'] <= entry['last_problem_utc'] == entry['last_call_utc']
    assert len(caplog.records) == 2
    assert not any(value in record.getMessage() for record in caplog.records for value in ('160', '56', '21.9', '99.9'))
    assert stats.pending() == {}  # không có đường dẫn: chỉ đếm trong bộ nhớ


def test_python_error_propagates_and_is_not_counted(monkeypatch):
    stats = rust_core.ShadowStats()
    bmi = _shadow_bmi(monkeypatch, lambda height_cm, weight_kg: '1.0', stats)
    with pytest.raises(Exception) as python_error:
        ksk_mau03_bmi._bmi_python('0', '56')
    with pytest.raises(Exception) as shadow_error:
        bmi('0', '56')
    assert type(shadow_error.value) is type(python_error.value)
    assert stats.totals() == {}


def test_two_workers_add_up_in_one_file_without_measurements(monkeypatch, tmp_path):
    path = tmp_path / 'logs' / rust_core.STATS_NAME
    first, second = rust_core.ShadowStats(path), rust_core.ShadowStats(path)
    wrong = _shadow_bmi(monkeypatch, lambda height_cm, weight_kg: '99.9', first)
    right = _shadow_bmi(monkeypatch, ksk_mau03_bmi._bmi_python, second)
    for height, weight in (('173.4', '68.9'), ('166.6', '59.1')):
        assert wrong(height, weight) == ksk_mau03_bmi._bmi_python(height, weight)
    for height, weight in (('173.4', '68.9'), ('181.7', '77.3'), ('158.2', '49.6')):
        assert right(height, weight) == ksk_mau03_bmi._bmi_python(height, weight)
    stored = rust_core.read_stats(path)['bmi']
    assert {name: stored[name] for name in rust_core.COUNTERS} == {'calls': 5, 'mismatches': 2, 'rust_errors': 0}
    assert stored['since_utc'] == first.totals()['bmi']['since_utc']
    assert first.pending() == second.pending() == {}
    text = path.read_text(encoding='utf-8')
    assert not any(value in text for value in ('173', '68.9', '181', '77.3', '158', '49.6', '166', '59.1', '99.9'))
    assert sorted(p.name for p in path.parent.iterdir()) == [rust_core.STATS_NAME, rust_core.STATS_NAME + '.lock']


def test_busy_lock_keeps_counts_for_the_next_call(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(rust_core, 'LOCK_PAUSE_SECONDS', 0)
    path = tmp_path / rust_core.STATS_NAME
    stats = rust_core.ShadowStats(path)
    bmi = _shadow_bmi(monkeypatch, ksk_mau03_bmi._bmi_python, stats)
    with rust_core._process_lock(path.with_name(path.name + '.lock')) as held:
        assert held
        assert bmi('160', '56') == '21.9'
        assert not path.exists()
        assert stats.pending()['bmi']['calls'] == 1
    assert bmi('160', '56') == '21.9'
    assert rust_core.read_stats(path)['bmi']['calls'] == 2
    assert stats.pending() == {}
    assert not caplog.records


def test_unlock_failure_after_a_write_does_not_count_twice(monkeypatch, tmp_path, caplog):
    @contextmanager
    def lock_that_fails_on_release(path):
        yield True
        raise OSError('không mở được khóa')

    monkeypatch.setattr(rust_core, '_process_lock', lock_that_fails_on_release)
    path = tmp_path / rust_core.STATS_NAME
    stats = rust_core.ShadowStats(path)
    bmi = _shadow_bmi(monkeypatch, ksk_mau03_bmi._bmi_python, stats)
    assert [bmi('160', '56'), bmi('160', '56')] == ['21.9', '21.9']
    assert rust_core.read_stats(path)['bmi']['calls'] == 2
    assert stats.pending() == {}
    assert len(caplog.records) == 1


def test_write_failure_warns_once_and_keeps_counts(monkeypatch, tmp_path, caplog):
    blocker = tmp_path / 'logs'
    blocker.write_text('not a directory', encoding='utf-8')
    path = blocker / rust_core.STATS_NAME
    stats = rust_core.ShadowStats(path)
    bmi = _shadow_bmi(monkeypatch, ksk_mau03_bmi._bmi_python, stats)
    assert [bmi('160', '56'), bmi('200', '80.2'), bmi('160', '56')] == ['21.9', '20.1', '21.9']
    assert stats.pending()['bmi']['calls'] == 3
    warnings = [record.getMessage() for record in caplog.records]
    assert len(warnings) == 1 and 'Không ghi được số đếm đối chiếu Rust' in warnings[0]
    blocker.unlink()
    assert bmi('160', '56') == '21.9'
    assert rust_core.read_stats(path)['bmi']['calls'] == 4
    assert len(caplog.records) == 1


def test_corrupt_file_is_kept_aside_and_counting_restarts(monkeypatch, tmp_path, caplog):
    path = tmp_path / rust_core.STATS_NAME
    path.write_text('{"version": 1, "functions": {"bmi": {"calls": -1}}}', encoding='utf-8')
    stats = rust_core.ShadowStats(path)
    bmi = _shadow_bmi(monkeypatch, ksk_mau03_bmi._bmi_python, stats)
    assert bmi('160', '56') == '21.9'
    assert rust_core.read_stats(path)['bmi']['calls'] == 1
    assert '"calls": -1' in path.with_name(path.name + '.hong').read_text(encoding='utf-8')
    assert [record.levelname for record in caplog.records] == ['WARNING']


@pytest.mark.parametrize('content', [
    '', 'not json', '[]', '{"version": 2, "functions": {}}', '{"version": 1}',
    '{"version": 1, "functions": {"bmi": {"calls": true, "mismatches": 0, "rust_errors": 0}}}',
    '{"version": 1, "functions": {"bmi": {"calls": 1, "mismatches": 0, "rust_errors": 0, "since_utc": "2026-12-10T10:00:00"}}}',
])
def test_read_stats_rejects_bad_files(tmp_path, content):
    path = tmp_path / rust_core.STATS_NAME
    path.write_text(content, encoding='utf-8')
    with pytest.raises(ValueError):
        rust_core.read_stats(path)


def test_default_stats_writes_only_in_lan_mode(monkeypatch, tmp_path):
    from app import config
    registered = []
    monkeypatch.setattr(rust_core.atexit, 'register', registered.append)
    monkeypatch.setattr(rust_core, '_DEFAULT', None)
    monkeypatch.setattr(config, 'LAN', False)
    assert rust_core.default_stats().path is None
    assert registered == []
    monkeypatch.setattr(rust_core, '_DEFAULT', None)
    monkeypatch.setattr(config, 'LAN', True)
    monkeypatch.setattr(config, 'DATA', tmp_path)
    stats = rust_core.default_stats()
    assert stats.path == tmp_path / 'logs' / rust_core.STATS_NAME
    assert rust_core.default_stats() is stats
    assert registered == [stats.flush]


def test_shadow_through_mau03_counts_on_the_process_counter(monkeypatch):
    stats = rust_core.ShadowStats()
    monkeypatch.setattr(rust_core, '_DEFAULT', stats)
    monkeypatch.setenv(BMI.env, 'shadow')
    _fake_core(monkeypatch, bmi=lambda height_cm, weight_kg: '99.9')
    monkeypatch.setattr(ksk_mau03_fields, 'calculate_bmi', ksk_mau03_bmi._select_bmi())
    cleaned = ksk_mau03_fields.clean_fields('physical', {'height': '160', 'weight': '56', 'grade': 'III'}, '2026-01-01')
    assert cleaned['bmi'] == '21.9'
    assert {name: stats.totals()['bmi'][name] for name in rust_core.COUNTERS} == {
        'calls': 1, 'mismatches': 1, 'rust_errors': 0}


def test_native_module_shadow_writes_zero_mismatches(monkeypatch, tmp_path):
    native = pytest.importorskip(rust_core.MODULE)
    monkeypatch.setitem(sys.modules, rust_core.MODULE, native)
    path = tmp_path / rust_core.STATS_NAME
    stats = rust_core.ShadowStats(path)
    bmi = rust_core.select(BMI, ksk_mau03_bmi._bmi_python, LOG, environ={BMI.env: 'shadow'}, stats=stats)
    rng = Random(48503)

    def measurement():  # đúng hợp đồng đầu vào của Rust: 0,01..999,00, hai số lẻ
        whole, fraction = divmod(rng.randint(1, 99_900), 100)
        return f'{whole}.{fraction:02d}'

    for _ in range(200):
        height, weight = measurement(), measurement()
        assert bmi(height, weight) == ksk_mau03_bmi._bmi_python(height, weight)
    stored = rust_core.read_stats(path)['bmi']
    assert {name: stored[name] for name in rust_core.COUNTERS} == {'calls': 200, 'mismatches': 0, 'rust_errors': 0}
    assert json.loads(path.read_text(encoding='utf-8'))['version'] == rust_core.STATS_VERSION


# ---------- KIEM_TRA: công tắc Rust và số lệch ----------

from datetime import datetime, timezone  # noqa: E402

from scripts import install_health  # noqa: E402

NOW = datetime(2026, 12, 10, 16, 0, tzinfo=timezone.utc)
LOADED = {'loaded': True, 'file': '_minhduc_core.pyd', 'missing': []}


def _write_counts(monkeypatch, data, answers):
    stats = rust_core.ShadowStats(data / 'logs' / rust_core.STATS_NAME)
    sequence = iter(answers)

    def rust(height_cm, weight_kg):
        answer = next(sequence)
        if isinstance(answer, Exception):
            raise answer
        return answer

    bmi = _shadow_bmi(monkeypatch, rust, stats)
    for _ in answers:
        assert bmi('173.4', '68.9') == '22.9'
    monkeypatch.delitem(sys.modules, rust_core.MODULE)


def _rust_row(monkeypatch, tmp_path, env, probe=LOADED, stale=()):
    root = tmp_path / 'MinhDuc'
    root.mkdir(exist_ok=True)
    for name in stale:
        (root / name).write_bytes(b'R0')
    calls = []

    def fake_probe(probe_root, names, timeout=None):
        calls.append((probe_root, tuple(names)))
        return dict(probe)

    monkeypatch.setattr(install_health, '_probe_rust', fake_probe)
    facts = install_health.rust_facts(env, tmp_path, root=root)
    rows = [r for r in install_health.evaluate({'rust': facts}, NOW) if r['muc'].startswith('Công tắc Rust')]
    assert len(rows) == len(rust_core.FUNCTIONS)
    assert rows[0]['muc'] == 'Công tắc Rust: BMI Mẫu 03 (MINHDUC_RUST_CORE)'
    return rows[0], facts, calls


def test_kiem_tra_default_reports_python_without_loading_rust(monkeypatch, tmp_path):
    row, facts, calls = _rust_row(monkeypatch, tmp_path, {})
    assert row['dat'] and row['chi_tiet'] == 'Tắt: dùng Python (mặc định).'
    assert calls == [] and 'module' not in facts


def test_kiem_tra_shadow_mismatch_fails_with_counts_but_no_measurements(monkeypatch, tmp_path):
    _write_counts(monkeypatch, tmp_path, ['22.9', '99.9', '22.9'])
    row, facts, calls = _rust_row(monkeypatch, tmp_path, {'MINHDUC_RUST_CORE': 'shadow'})
    assert not row['dat']
    assert '3 lần gọi, 1 lệch, 0 lỗi Rust' in row['chi_tiet']
    assert 'dữ liệu không bị ảnh hưởng' in row['chi_tiet']
    assert 'xóa dòng MINHDUC_RUST_CORE trong clinic.env' in row['chi_tiet']
    assert 'Tệp nạp: _minhduc_core.pyd' in row['chi_tiet']
    assert calls and calls[0][1] == tuple(f.attribute for f in rust_core.FUNCTIONS.values())
    stamp = facts['functions'][0]['stats']['since_utc']
    assert datetime.fromisoformat(stamp).astimezone(install_health.VN).strftime('%d/%m/%Y %H:%M') in row['chi_tiet']
    text = install_health.render([row], {'rust': facts}, now=NOW)
    assert not any(value in text for value in ('173', '68.9', '22.9', '99.9'))


def test_kiem_tra_shadow_rust_error_fails(monkeypatch, tmp_path):
    _write_counts(monkeypatch, tmp_path, ['22.9', ValueError('x')])
    row, _facts, _calls = _rust_row(monkeypatch, tmp_path, {'MINHDUC_RUST_CORE': 'shadow'})
    assert not row['dat'] and '2 lần gọi, 0 lệch, 1 lỗi Rust' in row['chi_tiet']


def test_kiem_tra_shadow_without_mismatch_passes(monkeypatch, tmp_path):
    _write_counts(monkeypatch, tmp_path, ['22.9'] * 4)
    row, _facts, _calls = _rust_row(monkeypatch, tmp_path, {'MINHDUC_RUST_CORE': 'shadow'})
    assert row['dat'] and '4 lần gọi, 0 lệch, 0 lỗi Rust' in row['chi_tiet'], row
    assert 'luôn dùng kết quả Python' in row['chi_tiet']


def test_kiem_tra_shadow_before_any_call_passes_with_restart_hint(monkeypatch, tmp_path):
    row, _facts, _calls = _rust_row(monkeypatch, tmp_path, {'MINHDUC_RUST_CORE': 'shadow'})
    assert row['dat'] and 'chưa ghi nhận lần gọi nào' in row['chi_tiet'] and 'khởi động lại dịch vụ' in row['chi_tiet']


def test_kiem_tra_previous_shadow_counts_stay_visible_when_off(monkeypatch, tmp_path):
    _write_counts(monkeypatch, tmp_path, ['99.9'])
    row, _facts, calls = _rust_row(monkeypatch, tmp_path, {'MINHDUC_RUST_CORE': '0'})
    assert row['dat'] and 'Lần chạy đối chiếu trước: 1 lần gọi, 1 lệch' in row['chi_tiet']
    assert calls == []


@pytest.mark.parametrize('probe, stale, reason', [
    ({'loaded': False, 'error': 'ImportError'}, (), 'không nạp được mô-đun Rust (ImportError)'),
    ({'loaded': True, 'file': '_minhduc_core.pyd', 'missing': ['bmi']}, (), 'mô-đun Rust thiếu hàm này'),
    (LOADED, ('_minhduc_core.cp312-win_amd64.pyd',), 'còn tệp Rust cũ _minhduc_core.cp312-win_amd64.pyd'),
])
@pytest.mark.parametrize('switch', ['shadow', '1'])
def test_kiem_tra_flags_rust_that_cannot_run(monkeypatch, tmp_path, probe, stale, reason, switch):
    row, _facts, _calls = _rust_row(monkeypatch, tmp_path, {'MINHDUC_RUST_CORE': switch}, probe=probe, stale=stale)
    assert not row['dat'] and reason in row['chi_tiet'], row


def test_kiem_tra_rust_mode_one_passes_when_loaded(monkeypatch, tmp_path):
    row, _facts, _calls = _rust_row(monkeypatch, tmp_path, {'MINHDUC_RUST_CORE': '1'})
    assert row['dat'] and row['chi_tiet'] == 'Bật: dùng Rust, không chạy đối chiếu. Tệp nạp: _minhduc_core.pyd.'


@pytest.mark.parametrize('value', ['true', 'Shadow', 'bat-roi'])
def test_kiem_tra_invalid_switch_value_fails(monkeypatch, tmp_path, value):
    row, _facts, calls = _rust_row(monkeypatch, tmp_path, {'MINHDUC_RUST_CORE': value})
    assert not row['dat'] and 'Giá trị không hợp lệ' in row['chi_tiet'] and value not in row['chi_tiet']
    assert calls == []


def test_kiem_tra_unreadable_counts_fail_in_shadow(monkeypatch, tmp_path):
    (tmp_path / 'logs').mkdir()
    (tmp_path / 'logs' / rust_core.STATS_NAME).write_text('{', encoding='utf-8')
    row, facts, _calls = _rust_row(monkeypatch, tmp_path, {'MINHDUC_RUST_CORE': 'shadow'})
    assert facts['stats_error'] == 'JSONDecodeError'
    assert not row['dat'] and 'không đọc được tệp số đếm' in row['chi_tiet']


def test_kiem_tra_missing_rust_facts_fail():
    rows = [r for r in install_health.evaluate({}, NOW) if r['muc'].startswith('Công tắc Rust')]
    assert len(rows) == 1 and not rows[0]['dat']
    rows = [r for r in install_health.evaluate({'rust_error': 'PermissionError'}, NOW) if r['muc'].startswith('Công tắc Rust')]
    assert not rows[0]['dat'] and '(PermissionError)' in rows[0]['chi_tiet']


def test_kiem_tra_collect_reports_a_failed_rust_check(monkeypatch, tmp_path):
    def broken(env, data):
        raise PermissionError('denied')

    monkeypatch.setattr(install_health, 'rust_facts', broken)
    facts = install_health.collect({'CLINIC_DATA_DIR': str(tmp_path)}, timeout=1)
    assert 'rust' not in facts and facts['rust_error'] == 'PermissionError'


def test_kiem_tra_collect_includes_rust_switches(tmp_path):
    facts = install_health.collect({'CLINIC_DATA_DIR': str(tmp_path)}, timeout=1)
    assert [item['state'] for item in facts['rust']['functions']] == ['off']


def test_kiem_tra_probe_loads_the_module_from_the_program_folder(tmp_path):
    good, broken = tmp_path / 'good', tmp_path / 'broken'
    good.mkdir()
    broken.mkdir()
    (good / '_minhduc_core.py').write_text('def bmi(height_cm, weight_kg):\n    return "20.1"\n', encoding='utf-8')
    (broken / '_minhduc_core.py').write_text('raise OSError("bị chặn")\n', encoding='utf-8')
    assert install_health._probe_rust(good, ['bmi', 'demo']) == {
        'loaded': True, 'file': '_minhduc_core.py', 'missing': ['demo']}
    assert install_health._probe_rust(broken, ['bmi']) == {'loaded': False, 'error': 'OSError'}
