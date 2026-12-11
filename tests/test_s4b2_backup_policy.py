"""Chính sách giữ bản sao lưu trên máy chủ."""
import json
from types import SimpleNamespace

import pytest

from scripts import backup_job, backup_lan, install_health
from scripts.backup_policy import OFFSITE_WARNING


def job_args(tmp_path, directory):
    return SimpleNamespace(directory=directory, state=tmp_path / 'backup-status.json',
                           alert_file=None, key=tmp_path / 'key', external_config=tmp_path / 'legacy.json')


@pytest.mark.parametrize('setting,value', [
    ('CLINIC_EXTERNAL_BACKUP', '1'),
    ('CLINIC_BACKUP_OFFSITE_DIR', 'outside'),
    ('CLINIC_REQUIRE_OFFSITE', '1'),
])
def test_enabled_legacy_setting_is_blocked_and_reported(tmp_path, monkeypatch, setting, value):
    args = job_args(tmp_path, tmp_path / 'backups')
    args.external_config.write_text('invalid legacy configuration', encoding='utf-8')

    def backup(directory, key, **options):
        target = directory / 'minhduc-test.mdbackup'
        target.write_bytes(b'fake encrypted archive')
        return target

    def reject_external(*args, **kwargs):
        pytest.fail('Không được dò hoặc ghi lên đích ngoài máy')

    monkeypatch.setenv(setting, value)
    monkeypatch.setattr(backup_job, 'space_required', lambda directory: 0)
    monkeypatch.setattr(backup_lan, 'backup', backup)
    monkeypatch.setattr(backup_lan, 'unpack_verified', lambda *args: {'files': []})
    monkeypatch.setattr(backup_job, 'candidate_roots', reject_external)
    monkeypatch.setattr(backup_lan, 'copy_offsite', reject_external)
    assert backup_job.run(args) == 3
    state = json.loads(args.state.read_text(encoding='utf-8'))
    assert state['verified_count'] == 1 and state['offsite_blocked'] is True
    assert OFFSITE_WARNING in state['warnings']
    rows = install_health.evaluate({'backup_state': state})
    assert OFFSITE_WARNING in install_health.render(rows, {})


@pytest.mark.parametrize('destination', [r'\\server\share\backups', '//server/share/backups'])
def test_unc_destination_refused_before_creating_archive(tmp_path, monkeypatch, destination):
    args = job_args(tmp_path, destination)
    args.key.write_bytes(bytes(32))
    monkeypatch.setattr(backup_job, 'space_required', lambda *_: pytest.fail('Đích không được truy cập'))
    monkeypatch.setattr(backup_lan, 'maintenance_lock', lambda *_: pytest.fail('Không được khóa CSDL'))
    with pytest.raises(ValueError, match='ổ cục bộ'):
        backup_lan.backup(destination, args.key)
    assert backup_job.run(args) == 1
    assert 'ổ cục bộ' in json.loads(args.state.read_text(encoding='utf-8'))['last_error']


def test_grant_policy_replaces_legacy_values_without_touching_other_settings(tmp_path):
    from scripts.backup_policy import LOCAL_BACKUP_SETTINGS
    from scripts.install_env import apply_managed, read_env

    config = tmp_path / 'settings.env'
    config.write_text('CLINIC_EXTERNAL_BACKUP=1\nCLINIC_BACKUP_OFFSITE_DIR=outside\n'
                      'CLINIC_REQUIRE_OFFSITE=1\nCLINIC_BACKUP_KEEP=14\n', encoding='utf-8')
    assert set(apply_managed(config, LOCAL_BACKUP_SETTINGS)) == set(LOCAL_BACKUP_SETTINGS)
    assert read_env(config) == {**LOCAL_BACKUP_SETTINGS, 'CLINIC_BACKUP_KEEP': '14'}
    original = config.read_bytes()
    assert apply_managed(config, LOCAL_BACKUP_SETTINGS) == []
    assert config.read_bytes() == original


def test_linux_network_mount_uses_innermost_volume(monkeypatch):
    from pathlib import Path
    from scripts.backup_policy import linux_network_mount

    table = (r'1 0 0:1 / / rw - ext4 /dev/root rw' '\n'
             r'2 1 0:2 / /mnt/network\040share rw - cifs //example/share rw' '\n'
             r'3 2 0:3 / /mnt/network\040share/local rw - ext4 /dev/local rw' '\n')
    monkeypatch.setattr(Path, 'read_text', lambda *args, **kwargs: table)
    assert linux_network_mount(Path('/mnt/network share/backups'))
    assert not linux_network_mount(Path('/mnt/network share/local/backups'))
