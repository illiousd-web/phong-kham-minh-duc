"""Kiểm trạng thái sao lưu chuyển từ cấu hình cũ sang chính sách tại chỗ."""
from datetime import datetime, timezone
import json

import pytest

from scripts import backup_job, install_db, install_env, install_health
from scripts.backup_policy import LOCAL_BACKUP_SETTINGS, OFFSITE_WARNING, offsite_requested


@pytest.mark.parametrize('legacy_enabled', [True, False])
def test_grant_resolves_only_warning_for_configuration_it_corrected(tmp_path, monkeypatch, legacy_enabled):
    clinic, owner = tmp_path / 'clinic.env', tmp_path / 'owner.env'
    state_path = tmp_path / 'backup-status.json'
    config = {**LOCAL_BACKUP_SETTINGS, 'CLINIC_DATA_DIR': str(tmp_path),
              'CLINIC_DATABASE_URL': 'postgresql://fake:fake@127.0.0.1/fake'}
    if legacy_enabled:
        config['CLINIC_EXTERNAL_BACKUP'] = '1'
    install_env.write_env(clinic, config, ['test'])
    install_env.write_env(owner, config, ['test'])
    # Use the normal grant command while replacing only the PostgreSQL operation.
    monkeypatch.setattr(install_db, 'grant', lambda *_: None)
    for key, value in config.items():
        monkeypatch.setenv(key, value)

    now = datetime.now(timezone.utc)
    state = {'last_success_utc': now.isoformat(), 'last_file': 'minhduc-verified.mdbackup',
             'verified_count': 6, 'last_size_bytes': 123, 'last_sha256': '1' * 64,
             'warnings': ['Cảnh báo khác cần giữ'], 'over_budget': True}
    backup_job.write_json(state_path, state)
    backup_job.record_offsite_warning(state_path)
    facts = {'backup_verified_count': 6, 'backup_latest_matches': True}
    facts.update(backup_offsite_requested=offsite_requested(config),
                 backup_state=json.loads(state_path.read_text(encoding='utf-8')))
    before = install_health.evaluate(facts, now)
    assert OFFSITE_WARNING in install_health.render(before, facts, now=now)

    assert install_db.main(['--clinic-env', str(clinic), '--owner-env', str(owner), 'grant']) == 0
    assert not offsite_requested(install_env.read_env(clinic))
    assert not offsite_requested(install_env.read_env(owner))
    actual = json.loads(state_path.read_text(encoding='utf-8'))
    expected = {**state, 'offsite_blocked': not legacy_enabled}
    if not legacy_enabled:
        expected['warnings'] = [OFFSITE_WARNING, *state['warnings']]
    assert actual == expected

    facts.update(backup_offsite_requested=False, backup_state=actual)
    report = install_health.render(install_health.evaluate(facts, now), facts, now=now)
    assert (OFFSITE_WARNING in report) is not legacy_enabled
    assert 'vượt ngân sách dung lượng' in report
