from hashlib import sha256
import json
import os
from pathlib import Path

from scripts import backup_job


def test_pressure_on_separate_data_volume_keeps_verified_backup(tmp_path, monkeypatch):
    data, backups = tmp_path / 'data', tmp_path / 'backups'
    data.mkdir()
    backups.mkdir()
    package = backups / 'minhduc-fixture.mdbackup'
    package.write_bytes(b'synthetic encrypted package')
    marker = package.with_suffix('.mdbackup.verified')
    marker.write_text(json.dumps({'size': package.stat().st_size,
                                  'sha256': sha256(package.read_bytes()).hexdigest()}))
    before = {path.name: path.read_bytes() for path in backups.iterdir()}
    stat = Path.stat

    def volume_stat(path, *args, **kwargs):
        result = stat(path, *args, **kwargs)
        if path != data:
            return result
        values = list(result)
        values[2] = stat(backups).st_dev + 1
        return os.stat_result(values)

    monkeypatch.setattr(Path, 'stat', volume_stat)
    monkeypatch.setenv('CLINIC_DATA_DIR', str(data))
    monkeypatch.setattr(backup_job, 'disk_free', {data: 32 * 1024 ** 2}.__getitem__)
    state = tmp_path / 'backup-status.json'
    assert backup_job.main(['--key', str(tmp_path / 'unused.key'), '--directory', str(backups),
                            '--state', str(state)]) == 1
    result = json.loads(state.read_text())
    assert result['space_error'] and result['verified_count'] == 1
    assert 'Ổ dữ liệu không đủ chỗ' in result['last_error']
    assert {path.name: path.read_bytes() for path in backups.iterdir()} == before
