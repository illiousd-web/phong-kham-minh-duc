"""Công tắc Rust theo từng hàm (R1b) và số đếm khi chạy đối chiếu.

Mỗi hàm Rust có một biến môi trường riêng; giá trị phải khớp đúng chữ:
- không đặt, để trống, ``0`` hoặc giá trị khác: dùng Python (mặc định);
- ``shadow``: chạy đối chiếu, luôn trả kết quả Python, gọi thêm Rust để so;
- ``1``: dùng Rust nếu hàm hỗ trợ chế độ chạy chính.
Công tắc đọc một lần lúc nạp mô-đun, nên sửa clinic.env xong phải khởi động lại dịch vụ.

Khi chạy đối chiếu, mỗi tiến trình đếm số lần gọi, số lần lệch và số lần Rust báo lỗi.
Ở chế độ LAN, số đếm được cộng dồn vào ``<CLINIC_DATA_DIR>/logs/rust-doi-chieu.json``
để KIEM_TRA đọc. Tệp chỉ có tên hàm, số đếm và mốc giờ UTC; không có tham số hay kết quả,
vì đó là số đo của bệnh nhân. Không ghi được tệp thì số đếm giữ trong bộ nhớ và ghi lại
ở lần gọi sau; thao tác của người dùng không bao giờ hỏng vì phần đếm này.
"""
import atexit
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import localcontext
from datetime import datetime, timezone
import importlib
import json
import logging
import os
from pathlib import Path
import threading
import time

MODULE = '_minhduc_core'
STATS_NAME = 'rust-doi-chieu.json'
STATS_VERSION = 1
COUNTERS = ('calls', 'mismatches', 'rust_errors')
STAMPS = ('since_utc', 'last_call_utc', 'last_problem_utc')
LOCK_ATTEMPTS = 10
LOCK_PAUSE_SECONDS = 0.02

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RustFunction:
    key: str        # tên hàm trong tệp số đếm
    env: str        # biến môi trường của công tắc
    label: str      # tên hiện trong nhật ký và KIEM_TRA
    attribute: str  # tên hàm trong mô-đun Rust
    shadow_only: bool = False
    decimal_result: bool = False  # Compare sign and scale as well as the value.


# BMI giữ MINHDUC_RUST_CORE để không phá hướng dẫn của PR #95.
# Hàm thêm sau dùng công tắc riêng MINHDUC_RUST_<TÊN>.
FUNCTIONS = {
    'bmi': RustFunction(key='bmi', env='MINHDUC_RUST_CORE', label='BMI Mẫu 03', attribute='bmi'),
}

SHOW_DAY = RustFunction(key='show_day', env='MINHDUC_RUST_SHOW_DAY', label='Định dạng ngày',
                        attribute='show_day', shadow_only=True)
PARSE_DAY = RustFunction(key='parse_day', env='MINHDUC_RUST_PARSE_DAY', label='Chuẩn hóa ngày',
                         attribute='parse_day', shadow_only=True)
M5_AGE_AT = RustFunction(key='m5_age_at', env='MINHDUC_RUST_M5_AGE_AT', label='Tuổi khi lấy mẫu',
                         attribute='m5_age_at', shadow_only=True)
MAU03_AGE_AT = RustFunction(key='mau03_age_at', env='MINHDUC_RUST_MAU03_AGE_AT', label='Tuổi khám Mẫu 03',
                            attribute='mau03_age_at', shadow_only=True)
M6_FOLD = RustFunction('m6_fold', 'MINHDUC_RUST_M6_FOLD', 'Chuẩn hóa tên thuốc', 'm6_fold', shadow_only=True)
M6_NORM_STRENGTH = RustFunction('m6_norm_strength', 'MINHDUC_RUST_M6_NORM_STRENGTH',
                               'Chuẩn hóa hàm lượng thuốc', 'm6_norm_strength', shadow_only=True)
MONTHS_OLD = RustFunction('months_old', 'MINHDUC_RUST_MONTHS_OLD', 'Tuổi theo tháng', 'months_old', shadow_only=True)
# Tên giữ tương thích với KIEM_TRA và bộ test R2-B; gồm các hàm chỉ đối chiếu.
DATE_FUNCTIONS = (SHOW_DAY, PARSE_DAY, M5_AGE_AT, MAU03_AGE_AT, MONTHS_OLD, M6_FOLD, M6_NORM_STRENGTH)
M5_NUMBER = RustFunction('m5_number', 'MINHDUC_RUST_M5_NUMBER', 'Đọc số xét nghiệm', 'm5_number',
                         shadow_only=True, decimal_result=True)
M5_ROUNDED_NUMBER = RustFunction('m5_rounded_number', 'MINHDUC_RUST_M5_ROUNDED_NUMBER',
                                 'Làm tròn số xét nghiệm', 'm5_rounded_number',
                                 shadow_only=True, decimal_result=True)
M5_DISPLAY_NUMBER = RustFunction('m5_display_number', 'MINHDUC_RUST_M5_DISPLAY_NUMBER',
                                 'Hiển thị số xét nghiệm', 'm5_display_number', shadow_only=True)
M5_STRICT_UPPER = RustFunction('m5_strict_upper', 'MINHDUC_RUST_M5_STRICT_UPPER',
                               'Đọc cận trên xét nghiệm', 'm5_strict_upper',
                               shadow_only=True, decimal_result=True)
M5_EVALUATE = RustFunction('m5_evaluate', 'MINHDUC_RUST_M5_EVALUATE', 'Cờ và tham chiếu xét nghiệm',
                           'm5_evaluate', shadow_only=True)
M5_FUNCTIONS = (M5_NUMBER, M5_ROUNDED_NUMBER, M5_DISPLAY_NUMBER, M5_STRICT_UPPER)


def switch_state(function, environ=None):
    """Trả trạng thái cho hàm. Hàm chỉ đối chiếu coi '1' là cấu hình không hợp lệ."""
    value = (os.environ if environ is None else environ).get(function.env)
    if value == 'shadow' or (value == '1' and not function.shadow_only):
        return value
    return 'off' if value in (None, '', '0') else 'invalid'


def select(function, python, logger, environ=None, stats=None):
    """Hàm dùng thật cho ``function`` theo công tắc của riêng hàm đó."""
    state = switch_state(function, environ)
    if state not in ('shadow', '1'):
        return python
    try:
        rust = getattr(importlib.import_module(MODULE), function.attribute)
    except (ImportError, OSError, AttributeError):
        logger.warning('Không nạp được mô-đun Rust tính %s. Đang dùng Python.', function.label)
        return python
    if state == '1':
        return rust
    return shadow(function, python, rust, logger, default_stats() if stats is None else stats)


def shadow(function, python, rust, logger, stats):
    """Luôn trả kết quả Python; Rust lệch hoặc lỗi chỉ được đếm và ghi cảnh báo."""

    def compare(*args):
        expected = python(*args)
        try:
            if function == M5_EVALUATE:
                with localcontext():
                    actual = rust(*args)
            else:
                actual = rust(*args)
            if function.decimal_result and expected is not None and actual is not None:
                same = actual.as_tuple() == expected.as_tuple()
            else:
                same = actual == expected
        except Exception as error:  # Rust lỗi không được làm hỏng thao tác
            logger.warning('Rust tính %s báo lỗi %s; đang dùng kết quả Python.', function.label, type(error).__name__)
            stats.record(function.key, rust_error=True)
        else:
            if not same:
                logger.warning('Rust tính %s khác Python; đang dùng kết quả Python.', function.label)
            stats.record(function.key, mismatch=not same)
        return expected

    return compare


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _blank():
    return {'calls': 0, 'mismatches': 0, 'rust_errors': 0,
            'since_utc': None, 'last_call_utc': None, 'last_problem_utc': None}


def _pick(first, second, choose):
    stamps = [value for value in (first, second) if value]
    return choose(stamps, key=datetime.fromisoformat) if stamps else None


def _merge(stored, delta):
    for name in COUNTERS:
        stored[name] += delta[name]
    stored['since_utc'] = _pick(stored['since_utc'], delta['since_utc'], min)
    stored['last_call_utc'] = _pick(stored['last_call_utc'], delta['last_call_utc'], max)
    stored['last_problem_utc'] = _pick(stored['last_problem_utc'], delta['last_problem_utc'], max)


def read_stats(path):
    """Số đếm đã ghi, theo tên hàm.

    Chưa có tệp: FileNotFoundError. Tệp hỏng hoặc sai kiểu: ValueError.
    """
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('version') != STATS_VERSION:
        raise ValueError('Sai phiên bản tệp số đếm')
    functions = data.get('functions')
    if not isinstance(functions, dict):
        raise ValueError('Thiếu danh sách hàm')
    result = {}
    for key, entry in functions.items():
        if not isinstance(entry, dict):
            raise ValueError('Sai kiểu số đếm')
        clean = _blank()
        for name in COUNTERS:
            value = entry.get(name)
            if type(value) is not int or value < 0:
                raise ValueError('Số đếm không hợp lệ')
            clean[name] = value
        for name in STAMPS:
            value = entry.get(name)
            if value is not None:
                if not isinstance(value, str) or datetime.fromisoformat(value).tzinfo is None:
                    raise ValueError('Mốc thời gian không hợp lệ')
                clean[name] = value
        result[str(key)] = clean
    return result


@contextmanager
def _process_lock(path):
    """Khóa giữa các worker. Không chờ lâu: bận thì trả False để lần sau ghi tiếp."""
    with open(path, 'a+b') as guard:
        guard.seek(0, 2)
        if guard.tell() == 0:
            guard.write(b'0')
            guard.flush()
        locked = False
        for _attempt in range(LOCK_ATTEMPTS):
            guard.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                time.sleep(LOCK_PAUSE_SECONDS)
            else:
                locked = True
                break
        try:
            yield locked
        finally:
            if locked:
                guard.seek(0)
                if os.name == 'nt':
                    msvcrt.locking(guard.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(guard.fileno(), fcntl.LOCK_UN)


def _write_atomic(path, data):
    temporary = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    try:
        with open(temporary, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, sort_keys=True, indent=1)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


class ShadowStats:
    """Số đếm đối chiếu của một tiến trình; có ``path`` thì cộng dồn vào tệp dùng chung."""

    def __init__(self, path=None):
        self.path = None if path is None else Path(path)
        self._guard = threading.Lock()
        self._totals = {}
        self._pending = {}
        self._warned = False

    def record(self, key, mismatch=False, rust_error=False):
        try:
            now = _utc_now()
            delta = _blank()
            delta.update(calls=1, mismatches=int(mismatch), rust_errors=int(rust_error),
                         since_utc=now, last_call_utc=now, last_problem_utc=now if mismatch or rust_error else None)
            with self._guard:
                _merge(self._totals.setdefault(key, _blank()), delta)
                if self.path is not None:
                    _merge(self._pending.setdefault(key, _blank()), delta)
                    self._flush()
        except Exception as error:  # đếm hỏng không được làm hỏng thao tác
            self._warn(error)

    def flush(self):
        try:
            with self._guard:
                if self.path is not None and self._pending:
                    self._flush()
        except Exception as error:
            self._warn(error)

    def totals(self):
        with self._guard:
            return {key: dict(entry) for key, entry in self._totals.items()}

    def pending(self):
        with self._guard:
            return {key: dict(entry) for key, entry in self._pending.items()}

    def _flush(self):
        """Gọi khi đang giữ self._guard. Lỗi thì giữ nguyên phần chưa ghi."""
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _process_lock(self.path.with_name(self.path.name + '.lock')) as locked:
            if not locked:
                return
            try:
                stored = read_stats(self.path)
            except FileNotFoundError:
                stored = {}
            except ValueError:
                # Giữ bản hỏng để người hỗ trợ xem, đếm lại từ đầu.
                os.replace(self.path, self.path.with_name(self.path.name + '.hong'))
                log.warning('Tệp số đếm đối chiếu Rust hỏng; đã giữ bản cũ đuôi .hong và đếm lại từ đầu.')
                stored = {}
            for key, delta in self._pending.items():
                _merge(stored.setdefault(key, _blank()), delta)
            _write_atomic(self.path, {'version': STATS_VERSION, 'functions': stored})
            # Xóa ngay sau khi ghi xong: lỗi lúc mở khóa không được làm đếm trùng ở lần sau.
            self._pending.clear()

    def _warn(self, error):
        if not self._warned:
            self._warned = True
            log.warning('Không ghi được số đếm đối chiếu Rust (%s); số đếm vẫn giữ trong bộ nhớ.', type(error).__name__)


_DEFAULT = None
_DEFAULT_GUARD = threading.Lock()


def default_stats():
    """Một bộ đếm cho cả tiến trình; chế độ LAN cộng dồn vào thư mục logs."""
    global _DEFAULT
    with _DEFAULT_GUARD:
        if _DEFAULT is None:
            try:
                from .config import DATA, LAN
                path = DATA / 'logs' / STATS_NAME if LAN else None
            except Exception as error:  # cấu hình hỏng không được chặn việc nạp mô-đun gọi
                log.warning('Không xác định được nơi ghi số đếm đối chiếu Rust (%s); chỉ đếm trong bộ nhớ.',
                            type(error).__name__)
                path = None
            _DEFAULT = ShadowStats(path)
            if path is not None:
                atexit.register(_DEFAULT.flush)
        return _DEFAULT
