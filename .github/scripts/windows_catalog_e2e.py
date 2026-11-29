"""Compare the public patient catalogs loaded from source and from the installed EXE."""
import json
from pathlib import Path
import subprocess
import sys


READ_CATALOGS = r"""
import json
from pathlib import Path
from unittest.mock import patch

from app import patient_catalog

expected = Path.cwd() / Path(sys.argv[1])
assert Path(patient_catalog.__file__).resolve().parent == Path.cwd() / 'app'
assert expected.is_dir(), expected
other = patient_catalog.DATA if expected == patient_catalog.PACKAGED_DATA else patient_catalog.PACKAGED_DATA
assert not other.exists(), other
reads = []
read_bytes = Path.read_bytes

def observe(path):
    reads.append(path)
    return read_bytes(path)

with patch.object(Path, 'read_bytes', observe):
    rows = patient_catalog.bundled_catalog()
assert reads == [expected / 'tinh_xa.csv', expected / 'dan_toc.csv'], reads
print(json.dumps(rows, sort_keys=True))
"""


def read_catalogs(root, relative_dir):
    return json.loads(subprocess.check_output(
        [sys.executable, '-c', 'import sys\n' + READ_CATALOGS, relative_dir],
        cwd=root, text=True, encoding='utf-8',
    ))


if __name__ == '__main__':
    source = Path(__file__).resolve().parents[2]
    installed = Path(sys.argv[1]).resolve()
    assert not (installed / 'du_lieu').exists(), installed
    source_rows = read_catalogs(source, 'du_lieu/danh_muc')
    installed_rows = read_catalogs(installed, 'app/public_catalogs')
    assert len(source_rows) == 3411, len(source_rows)
    assert source_rows == installed_rows, 'Nội dung danh mục của mã nguồn và bộ cài khác nhau'
    print(f'PASS: mã nguồn và bộ cài đọc đúng thư mục, khớp đủ {len(installed_rows)} dòng danh mục')
