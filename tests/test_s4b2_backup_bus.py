"""Kiểm chính sách bus Windows và cảnh báo từ CLI sao lưu."""
import json
from pathlib import PureWindowsPath
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import backup_lan, backup_policy, install_health


@pytest.fixture
def windows_volume(monkeypatch):
    def mount(path, result, size):
        assert path.value == r'C:\ProgramData\MinhDuc'
        result.value = 'C:\\'
        return 1

    def volume(mount_path, result, size):
        assert mount_path.value == 'C:\\'
        result.value = '\\\\?\\Volume{00000000-0000-0000-0000-000000000001}\\'
        return 1

    kernel = SimpleNamespace(GetDriveTypeW=lambda *_: 3, GetVolumePathNameW=mount,
                             GetVolumeNameForVolumeMountPointW=volume)
    monkeypatch.setattr(backup_policy.ctypes, 'windll', SimpleNamespace(kernel32=kernel), raising=False)
    return PureWindowsPath(r'C:\ProgramData\MinhDuc')


@pytest.mark.parametrize('bus', ['SATA', 'NVMe', 'SAS', 'RAID', 'ATA', 'SCSI'])
def test_windows_fixed_internal_bus_is_allowed(windows_volume, monkeypatch, bus):
    def query(mount, volume):
        assert mount == 'C:\\' and 'Volume{' in volume
        return bus

    monkeypatch.setattr(backup_policy, 'windows_disk_bus', query)
    assert backup_policy.windows_fixed_volume(windows_volume)


@pytest.mark.parametrize('bus', ['USB', '1394', 'SD', 'MMC', 'Unknown', 'Virtual', ''])
def test_windows_fixed_external_or_unknown_bus_is_refused(windows_volume, monkeypatch, bus):
    monkeypatch.setattr(backup_policy, 'windows_disk_bus', lambda *_: bus)
    with pytest.raises(ValueError, match='[Bb]us.*người hỗ trợ'):
        backup_policy.windows_fixed_volume(windows_volume)


@pytest.mark.parametrize('error', [PermissionError(), subprocess.TimeoutExpired('query', 20)])
def test_windows_bus_query_error_is_refused(windows_volume, monkeypatch, error):
    def fail(*_):
        raise error

    monkeypatch.setattr(backup_policy, 'windows_disk_bus', fail)
    with pytest.raises(ValueError, match='lỗi truy vấn hoặc thiếu quyền'):
        backup_policy.windows_fixed_volume(windows_volume)


def test_backup_cli_writes_offsite_warning_without_changing_periodic_result(tmp_path, monkeypatch, capsys):
    data = tmp_path / 'data'
    data.mkdir()
    state_path = data / 'backup-status.json'
    previous = {'last_file': 'minhduc-earlier.mdbackup', 'verified_count': 14, 'warnings': ['Cảnh báo trước']}
    state_path.write_text(json.dumps(previous), encoding='utf-8')
    backup = data / 'backups' / 'minhduc-manual.mdbackup'
    monkeypatch.setattr(backup_lan, 'DATA', data)
    monkeypatch.setattr(backup_lan, 'LAN', True)
    monkeypatch.setattr(backup_lan, 'backup', lambda *_: backup)
    monkeypatch.setenv('CLINIC_BACKUP_OFFSITE_DIR', str(tmp_path / 'outside'))
    monkeypatch.setattr(sys, 'argv', ['backup_lan', 'backup', '--key', 'fake', '--directory', str(backup.parent)])

    for _ in range(2):
        backup_lan.main()
        output = capsys.readouterr()
        assert output.out.strip() == str(backup)
        assert backup_policy.OFFSITE_WARNING in output.err

    state = json.loads(state_path.read_text(encoding='utf-8'))
    assert state == {**previous, 'offsite_blocked': True,
                     'warnings': [backup_policy.OFFSITE_WARNING, 'Cảnh báo trước']}
    rows = install_health.evaluate({'backup_state': state})
    assert backup_policy.OFFSITE_WARNING in install_health.render(rows, {})
