"""Measure the installed services under synthetic load on the hosted Windows VM."""
import argparse
import asyncio
from base64 import b64encode
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import secrets
import shutil
from statistics import mean
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter, time

import psutil
import psycopg
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.async_api import async_playwright, expect

from windows_e2e import DATA, ENV, ORIGIN, owner_url, read_env, session
from app.storage import tree_bytes


CODE = Path(os.environ.get('MINHDUC_CODE', r'C:\MinhDuc'))
GIB = 1024 ** 3
PROFILES = {
    'shared_buffers': '128MB', 'work_mem': '4MB', 'max_connections': '20',
    'fsync': 'on', 'synchronous_commit': 'on', 'full_page_writes': 'on',
}
BACKUP_BUSY = 'Đang sao lưu, thử lại sau 1 giây'
SESSIONS = 10


def snapshot(pid):
    root = psutil.Process(pid)
    readings = {}
    for process in [root, *root.children(recursive=True)]:
        try:
            cpu = process.cpu_times()
            readings[process.pid, process.create_time()] = (process.memory_info().rss, cpu.user + cpu.system)
        except psutil.NoSuchProcess:
            continue
    assert readings, f'Không đọc được tiến trình dịch vụ {pid}'
    return readings


class ServiceSamples:
    def __init__(self, service_pid, postgres_pid, logical_cpus):
        self.pids = [service_pid, postgres_pid]
        self.logical_cpus = logical_cpus
        self.rows = []
        self.stop = Event()
        self.sampler = Thread(target=self.sample, daemon=True)
        self.error = None

    def read(self):
        return perf_counter(), time(), [snapshot(pid) for pid in self.pids]

    def sample(self):
        try:
            while not self.stop.wait(0.05):
                self.rows.append(self.read())
        except Exception as error:
            self.error = error

    def __enter__(self):
        self.rows.append(self.read())
        self.sampler.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.sampler.join()
        self.rows.append(self.read())

    def result(self):
        if self.error:
            raise self.error
        elapsed = self.rows[-1][0] - self.rows[0][0]
        assert len(self.rows) >= 3 and elapsed > 0
        working_set = [[], [], []]
        cpu_intervals = [[], [], []]
        for _, _, readings in self.rows:
            rss = [sum(item[0] for item in group.values()) for group in readings]
            for sizes, value in zip(working_set, [*rss, sum(rss)]):
                sizes.append(value)
        for previous, current in zip(self.rows, self.rows[1:]):
            interval = current[0] - previous[0]
            cpu_seconds = []
            for old, new in zip(previous[2], current[2]):
                group_seconds = 0
                for key, (_, cpu) in new.items():
                    if key in old:
                        group_seconds += cpu - old[key][1]
                    elif key[1] >= previous[1]:
                        group_seconds += cpu
                cpu_seconds.append(group_seconds)
            for values, seconds in zip(cpu_intervals, [*cpu_seconds, sum(cpu_seconds)]):
                values.append((interval, seconds))
        resources = {}
        for name, sizes, values in zip(('minhduc', 'postgresql', 'combined'), working_set, cpu_intervals):
            resources[name] = {
                'ram_mean_bytes': round(mean(sizes)), 'ram_peak_bytes': max(sizes),
                'cpu_mean_pct': round(100 * sum(seconds for _, seconds in values) / elapsed / self.logical_cpus, 3),
                'cpu_peak_pct': round(100 * max(seconds / interval for interval, seconds in values) / self.logical_cpus, 3),
            }
        return {'samples': len(self.rows), 'duration_seconds': round(elapsed, 3), 'processes': resources}


def create_accounts():
    admin = session()
    credentials = []
    for index in range(SESSIONS):
        username = f'letan.r2b.{index:02}'
        password = secrets.token_urlsafe(24)
        status, _ = admin('POST', '/api/accounts', {
            'username': username, 'password': password, 'full_name': f'Lễ tân giả lập {index:02}',
            'roles': ['reception'],
        })
        assert status == 201
        credentials.append((username, password))
    return credentials


async def open_pages(browser, credentials):
    pages = []
    for username, password in credentials:
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(ORIGIN)
        await page.locator('[name="username"]').fill(username)
        await page.locator('[name="password"]').fill(password)
        await page.locator('[data-form="login"] button').click()
        work = page.locator('#workspace')
        await expect(work).to_have_attribute('data-page', 'reception')
        await expect(work).to_have_attribute('aria-busy', 'false')
        await expect(work).not_to_contain_text('Không thể tải trang')
        pages.append(page)
    return pages


async def write_wave(pages, wave):
    async def write(page, index):
        return await page.evaluate("""async body => {
            const response = await fetch('/api/patients', {
                method: 'POST',
                headers: {...authHeader(), 'Content-Type': 'application/json'},
                body: JSON.stringify(body)
            });
            const payload = await response.json();
            return [response.status, payload.detail ?? null];
        }""", {
            'full_name': f'Bệnh nhân giả lập R2b {wave:03}-{index:02}', 'date_of_birth': '1990-01-01',
            'sex': 'Nữ', 'phone': f'00000{wave:03}{index:02}',
        })
    replies = await asyncio.gather(*(write(page, index) for index, page in enumerate(pages)))
    for status, detail in replies:
        assert status == 201 or (status == 503 and detail == BACKUP_BUSY), (status, detail)
    return Counter(status for status, _ in replies)


async def exercise(args, credentials):
    cert = x509.load_pem_x509_certificate(Path(ENV['CLINIC_TLS_CERT']).read_bytes())
    key = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = b64encode(sha256(key).digest()).decode()
    with TemporaryDirectory(prefix='r2b-backup-', dir=DATA) as scratch:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                executable_path=os.environ.get('CHROMIUM_PATH') or None,
                args=['--ignore-certificate-errors-spki-list=' + pin],
            )
            try:
                pages = await open_pages(browser, credentials)
                result = await measure_writes(args, pages, Path(scratch))
                result['browser'] = browser.version
                return result
            finally:
                await browser.close()


async def measure_writes(args, pages, scratch):
    backup_state = scratch / 'backup-status.json'
    with ServiceSamples(args.service_pid, args.postgres_pid, args.logical_cpus) as samples:
        first = await write_wave(pages, 0)
        assert first == {201: SESSIONS}, first
        started = perf_counter()
        backup = await asyncio.create_subprocess_exec(
            sys.executable, '-m', 'scripts.with_env', str(DATA / 'clinic.env'), 'scripts.backup_job',
            '--key', str(DATA / 'quantri' / 'backup.key'), '--directory', str(scratch),
            '--state', str(backup_state), '--no-prune', cwd=CODE,
        )
        concurrent = Counter()
        wave = 1
        try:
            async with asyncio.timeout(60):
                while backup.returncode is None:
                    concurrent.update(await write_wave(pages, wave))
                    wave += 1
                    await asyncio.sleep(0.025)
                assert await backup.wait() == 0, backup.returncode
        finally:
            if backup.returncode is None:
                backup.terminate()
                await backup.wait()
        backup_seconds = perf_counter() - started
        last = await write_wave(pages, wave)
        assert last == {201: SESSIONS}, last

    # The backup-specific 503 proves a real write reached the server while the
    # snapshot gate was held, rather than racing only backup process startup.
    assert concurrent[503] > 0, concurrent
    committed = first[201] + concurrent[201] + last[201]
    with psycopg.connect(owner_url()) as db:
        rows = db.execute("SELECT count(*) FROM patients WHERE full_name LIKE 'Bệnh nhân giả lập R2b %'").fetchone()[0]
    assert rows == committed, (rows, committed)
    state = json.loads(backup_state.read_text(encoding='utf-8'))
    backups = list(scratch.glob('*.mdbackup'))
    assert len(backups) == 1 and state['verified_count'] == 1
    backup_bytes = backups[0].stat().st_size
    assert state['last_size_bytes'] == backup_bytes and backup_bytes > 0
    return {
        **samples.result(), 'browser_sessions': len(pages), 'write_waves_during_backup': wave - 1,
        'writes_committed': committed, 'writes_deferred_by_backup': concurrent[503],
        'backup_bytes': backup_bytes, 'backup_and_verify_seconds': round(backup_seconds, 3),
    }


def storage():
    super_env = read_env(DATA / 'quantri' / 'postgres.env')
    with psycopg.connect(host='127.0.0.1', user='postgres', dbname='postgres',
                         password=super_env['MINHDUC_PG_SUPER_PASSWORD']) as pg:
        for name, expected in PROFILES.items():
            value, source = pg.execute(
                "SELECT current_setting(name), sourcefile FROM pg_settings WHERE name=%s", (name,),
            ).fetchone()
            assert value == expected and source and Path(source).name == 'minhduc-8gb.conf', (name, value, source)
        pgdata = Path(pg.execute('SHOW data_directory').fetchone()[0])
    with psycopg.connect(owner_url()) as db:
        db_bytes = db.execute('SELECT pg_database_size(current_database())').fetchone()[0]
    disk = shutil.disk_usage(os.environ['SystemDrive'] + '\\')
    return {
        'c_total_bytes': disk.total, 'c_free_bytes': disk.free, 'database_bytes': db_bytes,
        'postgres_data_bytes': tree_bytes(pgdata), 'minhduc_program_bytes': tree_bytes(CODE),
        'minhduc_data_bytes': tree_bytes(DATA), 'attachments_bytes': tree_bytes(DATA / 'attachments'),
    }


def main():
    assert os.name == 'nt' and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted'
    assert ENV['CLINIC_WORKERS'] == '1' and ENV['CLINIC_POOL_MAX'] == '4'
    assert ENV['CLINIC_BACKUP_KEEP'] == '14' and ENV['CLINIC_REQUIRE_OFFSITE'] == '0'
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--service-pid', type=int, required=True)
    parser.add_argument('--postgres-pid', type=int, required=True)
    parser.add_argument('--cpu', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.logical_cpus = psutil.cpu_count()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    before = storage()
    result = asyncio.run(exercise(args, create_accounts()))
    after = storage()
    # Budget the currently installed footprints and durable data plus room for
    # 14 full-size backup estimates, one new backup/dump, and a separate restore.
    estimate = max(after['database_bytes'] + after['attachments_bytes'], result['backup_bytes'])
    minimum = math.ceil((after['minhduc_program_bytes'] + after['postgres_data_bytes']
                         + 18 * estimate + 10 * GIB + 64 * 1024 ** 2) / GIB)
    result.update({
        'windows': platform.platform(), 'cpu': args.cpu, 'logical_cpus': args.logical_cpus,
        'ram_bytes': psutil.virtual_memory().total, 'storage_before': before, 'storage_after': after,
        'retained_backup_estimate_bytes': 14 * estimate, 'app_and_pg_profile': PROFILES,
        'recommended_free_c_gib': max(40, minimum),
    })
    report = json.dumps(result)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print('R2B_RESOURCES ' + report)
    if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
        with Path(summary).open('a', encoding='utf-8') as stream:
            stream.write(f'### R2b — tài nguyên trên runner Windows\n\n`{report}`\n')


if __name__ == '__main__':
    main()
