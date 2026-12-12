"""Vietnamese health report for the Windows LAN server (installer step m, KIEM_TRA).

Windows-only facts (services, firewall, scheduled task, RAM, page file, ACL)
are collected by PowerShell and passed as a JSON file; this module adds the
checks Python can do itself (database, HTTPS, certificate, backups, disk) and
renders ĐẠT / KHÔNG ĐẠT per item.

The report never contains passwords, connection strings or patient data: the
renderer only receives the derived facts below.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import urllib.request

from app import rust_core
from scripts.backup_job import MIN_VERIFIED, list_backups
from scripts.backup_policy import OFFSITE_WARNING, offsite_requested

VN = timezone(timedelta(hours=7))
VN_OFFSET_MINUTES = 7 * 60
CERT_WARNING_DAYS = 60  # cùng ngưỡng với lịch sao lưu (scripts.backup_job)
GIB = 1024 ** 3
CODE_ROOT = Path(__file__).resolve().parents[1]
RUST_PROBE_SECONDS = 30
# Nạp thử mô-đun Rust ở tiến trình riêng, tìm từ thư mục chương trình như dịch vụ.
# Tệp .pyd hỏng chỉ làm hỏng tiến trình thử, không làm mất báo cáo.
RUST_PROBE = (
    'import json, os, sys\n'
    'sys.path.insert(0, sys.argv[1])\n'
    'import _minhduc_core as core\n'
    'missing = [name for name in sys.argv[2:] if not callable(getattr(core, name, None))]\n'
    'print(json.dumps({"file": os.path.basename(getattr(core, "__file__", "") or ""), "missing": missing}))\n'
)


def collect(env, state_file=None, ca_file=None, timeout=15, local_now=None):
    """Python-side facts. Every failure becomes a short reason, never a secret."""
    facts = {}
    # Múi giờ Windows: lịch sao lưu 20:00 và đồng hồ nhân viên nhìn đều theo múi giờ này.
    try:
        offset = (local_now or datetime.now().astimezone()).utcoffset()
        facts['utc_offset_minutes'] = int(offset.total_seconds() // 60)
    except (OSError, OverflowError, ValueError):
        pass  # thiếu dữ kiện thì mục múi giờ KHÔNG ĐẠT
    data = Path(env.get('CLINIC_DATA_DIR', '.'))
    try:
        import psycopg
        with psycopg.connect(env['CLINIC_DATABASE_URL'], connect_timeout=5) as c:
            facts['db_ok'] = True
            facts['schema_version'] = c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0]
            facts['db_size_mib'] = round(c.execute('SELECT pg_database_size(current_database())').fetchone()[0] / 1048576, 1)
    except Exception as error:
        facts['db_ok'] = False
        facts['db_error'] = type(error).__name__
    if facts.get('db_ok'):
        try:
            from app.drug_key_migration import health
            with psycopg.connect(env['CLINIC_DATABASE_URL'], connect_timeout=5) as c:
                facts['drug_keys'] = health(c)
        except Exception as error:
            facts['drug_keys_error'] = type(error).__name__
    origin = env.get('CLINIC_ORIGIN', '')
    facts['origin'] = origin
    ca_file = ca_file or str(data / 'tls' / 'ca.crt')
    try:
        context = ssl.create_default_context(cafile=ca_file)
        with urllib.request.urlopen(origin + '/api/health', context=context, timeout=timeout) as response:
            health = json.load(response)
        facts['https_health'] = health.get('status') == 'lan-pilot'
        facts['app_version'] = health.get('version')
        with urllib.request.urlopen(origin + '/', context=context, timeout=timeout) as response:
            page = response.read().decode('utf-8', 'replace')
        facts['login_page'] = response.status == 200 and 'app.js' in page and 'PHÒNG KHÁM' in page
    except Exception as error:
        facts['https_health'] = False
        facts['login_page'] = False
        facts['https_error'] = type(error).__name__
    try:
        from cryptography import x509
        cert = x509.load_pem_x509_certificate(Path(env['CLINIC_TLS_CERT']).read_bytes())
        facts['cert_not_after'] = cert.not_valid_after_utc.isoformat()
    except Exception as error:
        facts['cert_error'] = type(error).__name__
    try:
        facts['disk_free_gib'] = round(shutil.disk_usage(data).free / GIB, 1)
    except OSError:
        pass
    # Cài đặt giao diện: tệp thiếu/hỏng thì phần mềm dùng mặc định, ở đây phải báo.
    uploads = Path(env.get('CLINIC_UPLOAD_DIR', str(data / 'attachments')))
    settings = Path(env['CLINIC_UI_SETTINGS']) if env.get('CLINIC_UI_SETTINGS') else uploads.parent / 'caidat' / 'ui_settings.json'
    facts['ui_settings_path'] = str(settings)
    try:
        stored = json.loads(settings.read_text(encoding='utf-8'))
        ok = isinstance(stored, dict) and all(isinstance(stored.get(k), bool) for k in ('advance_payment', 'addendum', 'controlled_drugs'))
        facts['ui_settings'] = 'file' if ok else 'invalid'
    except FileNotFoundError:
        facts['ui_settings'] = 'missing'
    except (OSError, ValueError):
        facts['ui_settings'] = 'invalid'
    facts['backup_offsite_requested'] = offsite_requested(env)
    backups = Path(env.get('CLINIC_BACKUP_DIR', str(data / 'backups')))
    try:
        backups_on_disk = list_backups(backups)
    except OSError:
        backups_on_disk = []
        facts['backup_scan_failed'] = True
    facts['backup_verified_count'] = sum(item['verified'] for item in backups_on_disk)
    facts['backup_corrupt'] = [item['name'] for item in backups_on_disk if item['corrupt']]
    if state_file:
        try:
            state = json.loads(Path(state_file).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            state = {}
        if isinstance(state, dict):
            facts['backup_state'] = {k: state.get(k) for k in (
                'last_success_utc', 'last_error', 'external_present', 'external_last_copy_utc', 'warnings',
                'over_budget', 'corrupt', 'offsite_blocked')}
            last_success = next((item for item in backups_on_disk if item['name'] == state.get('last_file')), None)
            facts['backup_latest_matches'] = bool(last_success and last_success['verified'] and
                last_success['size'] == state.get('last_size_bytes') and
                ('last_sha256' not in state or last_success['sha256'] == state['last_sha256']) and
                backups_on_disk[0]['verified'])
    try:
        facts['rust'] = rust_facts(env, data)
    except Exception as error:
        facts['rust_error'] = type(error).__name__  # thiếu dữ kiện thì mục công tắc Rust KHÔNG ĐẠT
    return facts


def log_usage(facts, data):
    """Count only log files and report inaccessible groups without exposing paths."""
    def sum_files(paths):
        try:
            return sum(path.stat().st_size for path in paths if path.is_file())
        except OSError:
            return None

    service = Path(facts.get('service_log_dir', data / 'logs' / 'service'))
    app_logs = data / 'logs'
    postgres = facts.get('postgres_log_dir')
    transcripts = facts.get('transcript_dirs', [data / 'nhatky', data / 'capnhat'])
    return {
        'ứng dụng': sum_files(path for path in app_logs.rglob('*')
                             if service not in path.parents and path.name != '.access-reserve'),
        'dịch vụ': sum_files(service.rglob('*.log*')),
        'PostgreSQL': sum_files(Path(postgres).rglob('*.log*')) if postgres else None,
        'transcript': sum_files(path for directory in transcripts
                               for path in Path(directory).glob('*.log')),
    }


def _probe_rust(root, names, timeout=RUST_PROBE_SECONDS):
    try:
        done = subprocess.run([sys.executable, '-I', '-c', RUST_PROBE, str(root), *names], cwd=root,
                              capture_output=True, encoding='utf-8', errors='replace', timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        return {'loaded': False, 'error': type(error).__name__}
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        reason = lines[-1].split(':', 1)[0].strip() if lines else ''
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.]{0,79}', reason):
            reason = f'mã thoát {done.returncode}'
        return {'loaded': False, 'error': reason}
    try:
        result = json.loads(done.stdout.strip().splitlines()[-1])
        return {'loaded': True, 'file': str(result['file'])[:120], 'missing': [str(n) for n in result['missing']]}
    except (IndexError, KeyError, TypeError, ValueError):
        return {'loaded': False, 'error': 'không đọc được kết quả nạp thử'}


def rust_facts(env, data, root=CODE_ROOT, timeout=RUST_PROBE_SECONDS, *, include_dates=False, include_m5=False):
    """Công tắc Rust từng hàm, số đếm chạy đối chiếu và tệp mô-đun. Không có dữ liệu bệnh nhân."""
    facts = {'functions': []}
    functions = tuple(rust_core.FUNCTIONS.values())
    if include_dates:
        functions += rust_core.DATE_FUNCTIONS
        facts['show_all_counts'] = True
    if include_m5:
        functions += (*rust_core.M5_FUNCTIONS, rust_core.M5_EVALUATE)
        facts['show_all_counts'] = True
    try:
        stored = rust_core.read_stats(Path(data) / 'logs' / rust_core.STATS_NAME)
    except FileNotFoundError:
        stored = {}
    except (OSError, ValueError) as error:
        stored = {}
        facts['stats_error'] = type(error).__name__
    for function in functions:
        facts['functions'].append({
            'key': function.key, 'label': function.label, 'env': function.env, 'attribute': function.attribute,
            'state': rust_core.switch_state(function, env), 'stats': stored.get(function.key),
            'shadow_only': function.shadow_only,
        })
    if any(item['state'] in ('shadow', '1') for item in facts['functions']):
        root = Path(root)
        facts['stale_files'] = sorted(path.name for path in root.glob(rust_core.MODULE + '.*.pyd'))
        facts['module'] = _probe_rust(root, [f.attribute for f in functions], timeout)
    return facts


def _offset_text(minutes):
    sign = '+' if minutes >= 0 else '-'
    hours, rest = divmod(abs(minutes), 60)
    return f'UTC{sign}{hours:02d}:{rest:02d}'


def _age_hours(value, now):
    return (now - datetime.fromisoformat(value)).total_seconds() / 3600


def _vn_time(value):
    return datetime.fromisoformat(value).astimezone(VN).strftime('%d/%m/%Y %H:%M') if value else '?'


def _rust_counts(stats):
    return (f"{stats['calls']} lần gọi, {stats['mismatches']} lệch, {stats['rust_errors']} lỗi Rust "
            f"(đếm từ {_vn_time(stats.get('since_utc'))}, lần gọi gần nhất {_vn_time(stats.get('last_call_utc'))})")


def _rust_rows(rust, add, error=None):
    """Một dòng cho mỗi hàm Rust. Thiếu dữ kiện thì KHÔNG ĐẠT."""
    if not isinstance(rust, dict) or not rust.get('functions'):
        add('Công tắc Rust (hàm tính thử nghiệm)', False, 'Không đọc được công tắc Rust'
            + (f' ({error})' if error else '') + ' — gửi báo cáo cho người hỗ trợ')
        return
    module = rust.get('module') or {}
    stale = rust.get('stale_files') or []
    for item in rust['functions']:
        title = f"Công tắc Rust: {item['label']} ({item['env']})"
        state, stats = item.get('state'), item.get('stats') or {}
        show_all = rust.get('show_all_counts')
        counts = _rust_counts(stats) if stats.get('calls') else '0 lần gọi, 0 lệch, 0 lỗi Rust'
        has_faults = bool(stats.get('mismatches') or stats.get('rust_errors'))
        warning = (' CẢNH BÁO: đã ghi nhận lệch hoặc lỗi Rust.'
                   if show_all and has_faults else '')
        shadow_warning = state == 'shadow' and bool(show_all) and has_faults
        turn_off = f"muốn tắt: xóa dòng {item['env']} trong clinic.env rồi khởi động lại dịch vụ MinhDuc"
        if state == 'off':
            add(title, True, 'Tắt: dùng Python (mặc định).' + (
                f' Lần chạy đối chiếu trước: {counts}.' if show_all or stats.get('calls') else '') + warning)
            continue
        if state not in ('shadow', '1'):
            allowed = 'shadow (chạy đối chiếu)' if item.get('shadow_only') else 'shadow (chạy đối chiếu) hoặc 1 (dùng Rust)'
            add(title, False, f'Giá trị không hợp lệ nên phần mềm đang dùng Python. Chỉ nhận {allowed}; {turn_off}.'
                + (f' Số đếm: {counts}.' if show_all else '') + warning)
            continue
        problems = []
        if not module.get('loaded'):
            problems.append(f"không nạp được mô-đun Rust ({module.get('error', 'không rõ')}), phần mềm đang dùng Python")
        elif item.get('attribute') in (module.get('missing') or []):
            problems.append('mô-đun Rust thiếu hàm này, phần mềm đang dùng Python')
        if stale:
            problems.append('còn tệp Rust cũ ' + ', '.join(stale) + ' trong thư mục chương trình, '
                            'Python có thể nạp nhầm tệp này — chạy lại CAP_NHAT')
        if state == 'shadow':
            detail = 'Chạy đối chiếu, phần mềm luôn dùng kết quả Python: ' + (
                counts if stats.get('calls') else
                'chưa ghi nhận lần gọi nào (nếu vừa sửa clinic.env thì khởi động lại dịch vụ MinhDuc)')
            if show_all and not stats.get('calls'):
                detail += f'. Số đếm: {counts}'
            if rust.get('stats_error'):
                problems.append(f"không đọc được tệp số đếm {rust_core.STATS_NAME} ({rust['stats_error']})")
            if has_faults:
                fault = (f"Rust khác Python hoặc báo lỗi, lần gần nhất {_vn_time(stats.get('last_problem_utc'))}; "
                         'kết quả lưu vẫn là của Python, dữ liệu không bị ảnh hưởng')
                if shadow_warning:
                    detail += '. ' + fault
                else:
                    problems.append(fault)
        else:
            detail = 'Bật: dùng Rust, không chạy đối chiếu'
            if show_all:
                detail += f'. Số đếm: {counts}'
        if module.get('file'):
            detail += f". Tệp nạp: {module['file']}"
        if problems:
            detail += '. KHÔNG ĐẠT vì: ' + '; '.join(problems) + f'. Gửi báo cáo cho người hỗ trợ; {turn_off}'
        add(title, not problems, detail + '.' + warning, warning=shadow_warning and not problems)


def evaluate(facts, now=None):
    """Turn facts into (title, passed, detail) rows. Missing facts fail."""
    now = now or datetime.now(timezone.utc)
    rows = []

    def add(title, passed, detail, *, warning=False):
        row = {'muc': title, 'dat': bool(passed), 'chi_tiet': detail}
        if warning:
            row['warning'] = True
        rows.append(row)

    service = facts.get('service') or {}
    add('Dịch vụ web "MinhDuc" đang chạy và tự khởi động',
        service.get('status') == 'Running' and service.get('start') == 'Automatic',
        f"Trạng thái: {service.get('status', 'không đọc được')}, khởi động: {service.get('start', '?')}")
    pg = facts.get('postgres_service') or {}
    add('Dịch vụ PostgreSQL 17 đang chạy', pg.get('status') == 'Running' and pg.get('start') == 'Automatic',
        f"Trạng thái: {pg.get('status', 'không đọc được')}, phiên bản: {facts.get('postgres_version', '?')}")
    listeners = facts.get('pg_listeners')
    add('PostgreSQL chỉ nhận kết nối trong máy (127.0.0.1)',
        isinstance(listeners, list) and bool(listeners) and all(a in ('127.0.0.1', '::1') for a in listeners),
        'Địa chỉ đang nghe: ' + (', '.join(listeners) if listeners else 'không thấy'))
    version = facts.get('schema_version')
    add('Kết nối cơ sở dữ liệu bằng tài khoản ứng dụng', facts.get('db_ok') and (version or 0) >= 3,
        f'Phiên bản cấu trúc dữ liệu: {version}' if facts.get('db_ok') else f"Lỗi: {facts.get('db_error', 'không rõ')}")
    if 'drug_keys' in facts:
        keys = facts['drug_keys']
        problems = []
        if keys['duplicate_groups']:
            problems.append(f"{keys['duplicate_groups']} nhóm trùng. Gộp bằng chức năng gộp thuốc "
                            "rồi chạy normalize-drug-keys.")
        if keys['stale_rows']:
            problems.append(f"{keys['stale_rows']} dòng lệch ngoài nhóm trùng. Chạy normalize-drug-keys.")
        add('Khóa danh mục thuốc', not problems, ' '.join(problems) or 'Mọi dòng đang dùng có khóa chuẩn.')
    elif 'drug_keys_error' in facts:
        add('Khóa danh mục thuốc', False, 'Không kiểm tra được khóa thuốc: ' + facts['drug_keys_error'])
    add('Trang đăng nhập mở được qua HTTPS (chứng chỉ hợp lệ)', facts.get('https_health') and facts.get('login_page'),
        f"Địa chỉ: {facts.get('origin', '?')}" + (f" — lỗi: {facts['https_error']}" if facts.get('https_error') else ''))
    title = f'Chứng chỉ HTTPS còn hạn trên {CERT_WARNING_DAYS} ngày'
    if facts.get('cert_not_after'):
        days = (datetime.fromisoformat(facts['cert_not_after']) - now).days
        add(title, days >= CERT_WARNING_DAYS, f'Còn {days} ngày' + (
            '' if days >= CERT_WARNING_DAYS else ' — bấm GIA_HAN_CHUNG_CHI.bat (máy trạm không phải cài lại)'))
    else:
        add(title, False, 'Không đọc được chứng chỉ (thiếu hoặc hỏng) — bấm GIA_HAN_CHUNG_CHI.bat (tự phục hồi từ khóa CA, '
            'máy trạm không phải cài lại); nếu báo mất ca.key thì gọi người hỗ trợ: phải cài lại CA cho mọi máy trạm')
    fw = facts.get('firewall') or {}
    add('Tường lửa chỉ mở cổng web cho mạng nội bộ', fw.get('exists') and fw.get('enabled') and fw.get('scoped'),
        f"Cổng {fw.get('port', '?')} cho {fw.get('remote', '?')}")
    task = facts.get('backup_task') or {}
    add('Lịch sao lưu 20:00 hằng ngày đã đăng ký', task.get('exists') and task.get('enabled', True),
        f"Lần chạy tiếp theo: {task.get('next_run', '?')}; kết quả lần trước: {task.get('last_result', '?')}")
    offset = facts.get('utc_offset_minutes')
    known = isinstance(offset, int) and not isinstance(offset, bool)
    add('Múi giờ máy chủ là giờ Việt Nam (UTC+07:00)', known and offset == VN_OFFSET_MINUTES,
        (f'Đang đặt {_offset_text(offset)}' if known else 'Không đọc được múi giờ')
        + ('' if known and offset == VN_OFFSET_MINUTES else
           ' — vào Settings → Time & language → Date & time, mục Time zone chọn (UTC+07:00) Bangkok, Hanoi, Jakarta, '
           'rồi chạy lại KIEM_TRA; lịch sao lưu 20:00 chạy theo giờ của máy chủ'))
    state = facts.get('backup_state') or {}
    newest = state.get('last_success_utc')
    title = f'Sao lưu: bản mới nhất dưới 36 giờ, có từ {MIN_VERIFIED} bản đã kiểm, không vượt ngân sách'
    if newest:
        hours = _age_hours(newest, now)
        verified = facts.get('backup_verified_count', 0)
        corrupt = set(facts.get('backup_corrupt', ())) | set(state.get('corrupt') or ())
        problems = []
        if hours > 36:
            problems.append(f'bản mới nhất đã {hours:.0f} giờ — kiểm tra lịch sao lưu 20:00, máy có bật lúc 20:00 không')
        if state.get('last_error'):
            problems.append(f"lần sao lưu cuối LỖI: {state['last_error']}")
        if facts.get('backup_scan_failed'):
            problems.append('không đọc được thư mục sao lưu — báo người hỗ trợ')
        if verified < MIN_VERIFIED:
            problems.append(f'mới có {verified} bản đã kiểm, cần ít nhất {MIN_VERIFIED}'
                            + (' — máy mới cài: tự đạt sau các đêm sao lưu 20:00 tiếp theo, giữ máy bật lúc 20:00'
                               if not corrupt and not state.get('over_budget') else
                               ' — báo người hỗ trợ'))
        if facts.get('backup_latest_matches') is not True:
            problems.append('bản gần nhất hoặc bản thành công gần nhất không xác minh được — báo người hỗ trợ')
        if corrupt:
            problems.append(f'{len(corrupt)} bản HỎNG (không khớp kích thước hoặc SHA-256) — báo người hỗ trợ kiểm tra ổ đĩa')
        if state.get('over_budget'):
            problems.append('vượt ngân sách dung lượng, không xóa thêm được vì phải giữ bản đã kiểm — '
                            'báo người hỗ trợ dọn ổ đĩa hoặc tăng CLINIC_BACKUP_TOTAL_MB')
        detail = f'Cách đây {hours:.0f} giờ. Số bản đã kiểm trên đĩa: {verified}'
        if problems:
            detail += '. KHÔNG ĐẠT vì: ' + '; '.join(problems) + '.'
        add(title, not problems, detail)
    else:
        add(title, False, 'Chưa xác nhận được lần sao lưu thành công gần nhất — chạy sao lưu hoặc báo người hỗ trợ')
    external = facts.get('external_declared')
    if facts.get('backup_offsite_requested') or state.get('offsite_blocked'):
        add('Sao lưu chỉ trên máy chủ', False, OFFSITE_WARNING + ' Báo người hỗ trợ kiểm tra cấu hình.')
    elif external:
        copied = state.get('external_last_copy_utc')
        hours = _age_hours(copied, now) if copied else None
        add('Ổ sao lưu ngoài nhận bản sao trong 3 ngày qua', hours is not None and hours <= 72,
            f'Lần chép gần nhất cách đây {hours:.0f} giờ' if hours is not None else 'Chưa chép được lần nào')
    free = facts.get('disk_free_gib')
    add('Ổ dữ liệu còn trống từ 20 GB', free is not None and free >= 20, f'Còn trống {free} GB')
    memory = facts.get('memory') or {}
    add('RAM tổng từ 8 GB và còn trống từ 1 GB',
        memory.get('total_mib', 0) >= 7168 and memory.get('available_mib', 0) >= 1024,
        f"Tổng {memory.get('total_mib', '?')} MB, trống {memory.get('available_mib', '?')} MB")
    page = facts.get('pagefile') or {}
    add('Tệp hoán đổi (page file) do Windows tự quản lý', page.get('auto') is True, page.get('detail', 'không đọc được'))
    add('Tệp cấu hình chỉ quản trị và dịch vụ đọc được', facts.get('env_acl_ok') is True,
        facts.get('env_acl_detail', 'không đọc được'))
    ui = facts.get('ui_settings')
    add('Tệp cài đặt chức năng phụ (ui_settings.json) đọc được', ui == 'file',
        'Đọc được' if ui == 'file' else
        ('Chưa có tệp' if ui == 'missing' else 'Tệp hỏng' if ui == 'invalid' else 'Không kiểm được')
        + ': phần mềm đang dùng giá trị mặc định (ứng trước TẮT, phụ lục BẬT, thuốc kiểm soát BẬT). '
          'Quản trị vào menu Cài đặt, kiểm tra rồi bấm Lưu cài đặt; nếu vừa khôi phục, báo người hỗ trợ.')
    _rust_rows(facts.get('rust'), add, facts.get('rust_error'))
    return rows


def render(rows, facts, title='KẾT QUẢ KIỂM TRA SỨC KHỎE', now=None):
    now = (now or datetime.now(timezone.utc)).astimezone(VN)
    passed = sum(r['dat'] for r in rows)
    lines = [f'PHÒNG KHÁM ĐA KHOA MINH ĐỨC — {title}',
             f'Thời điểm: {now:%d/%m/%Y %H:%M} (giờ Việt Nam)',
             f"Phần mềm: {facts.get('app_version') or '0.5.0'} | Windows: {facts.get('windows', '?')} | "
             f"Python: {facts.get('python_version', '?')} | PostgreSQL: {facts.get('postgres_version', '?')}",
             f"Dung lượng CSDL: {facts.get('db_size_mib', '?')} MB", '']
    if 'log_usage' in facts:
        usage = facts['log_usage']
        total = sum(usage.values()) if all(value is not None for value in usage.values()) else None
        detail = ' | '.join(f'{label} {value} byte' if value is not None else f'{label} chưa đo được'
                            for label, value in usage.items())
        label = f'{total} byte' if total is not None else 'chưa đo được'
        lines.insert(-1, f'Dung lượng nhật ký: tổng {label} | {detail}')
    for row in rows:
        mark = 'ĐẠT      ' if row['dat'] else 'KHÔNG ĐẠT'
        if row.get('warning'):
            mark = 'CẢNH BÁO'
        lines.append(f"[{mark}] {row['muc']}")
        lines.append(f"            {row['chi_tiet']}")
    lines += ['', f'Tổng: {passed}/{len(rows)} mục ĐẠT.']
    if passed < len(rows):
        lines.append('Có mục KHÔNG ĐẠT: gửi tệp này cho người hỗ trợ. Không tắt tường lửa hay phần mềm diệt virus để thử.')
    lines.append('Báo cáo không chứa mật khẩu hay thông tin bệnh nhân.')
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--windows-facts', help='JSON do PowerShell thu thập')
    parser.add_argument('--state', help='backup-status.json')
    parser.add_argument('--output', help='Lưu báo cáo .txt')
    parser.add_argument('--title', default='KẾT QUẢ KIỂM TRA SỨC KHỎE')
    args = parser.parse_args(argv)
    facts = {}
    if args.windows_facts:
        facts.update(json.loads(Path(args.windows_facts).read_text(encoding='utf-8-sig')))
    collected = collect(os.environ, args.state)
    data = Path(os.environ.get('CLINIC_DATA_DIR', '.'))
    if 'rust' in collected:
        try:
            collected['rust'] = rust_facts(os.environ, data, include_dates=True, include_m5=True)
        except Exception as error:
            del collected['rust']
            collected['rust_error'] = type(error).__name__
    facts.update(collected)
    facts['log_usage'] = log_usage(facts, data)
    rows = evaluate(facts)
    text = render(rows, facts, args.title)
    if args.output:
        Path(args.output).write_text(text, encoding='utf-8-sig', newline='\r\n')  # Notepad-friendly
    sys.stdout.buffer.write(text.encode('utf-8'))
    sys.stdout.flush()
    return 0 if all(r['dat'] for r in rows) else 1


if __name__ == '__main__':
    sys.exit(main())
