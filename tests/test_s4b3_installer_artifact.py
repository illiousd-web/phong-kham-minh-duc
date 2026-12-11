"""The Windows artifact checksum file covers the exact uploaded EXE and manifest."""
from hashlib import sha256
from pathlib import Path
import runpy

import pytest


artifact = runpy.run_path(str(Path(__file__).resolve().parents[1] / '.github/scripts/installer_artifact.py'))


@pytest.mark.parametrize('damaged', ['EXE', 'MANIFEST'])
def test_installer_checksum_matches_and_rejects_changed_bytes(tmp_path, damaged):
    output = tmp_path / 'output'
    output.mkdir()
    manifest = tmp_path / 'manifest.txt'
    manifest.write_bytes(b'program manifest\n')
    exe = b'MZsynthetic executable'
    (output / artifact['EXE']).write_bytes(exe)

    artifact['publish'](output, manifest)
    assert (output / artifact['CHECKSUMS']).read_text(encoding='ascii').splitlines() == [
        f'{sha256(exe).hexdigest()}  {artifact["EXE"]}',
        f'{sha256(manifest.read_bytes()).hexdigest()}  {artifact["MANIFEST"]}',
    ]
    artifact['verify'](output)
    (output / artifact[damaged]).write_bytes(b'changed')
    with pytest.raises(ValueError, match='SHA-256 mismatch'):
        artifact['verify'](output)
