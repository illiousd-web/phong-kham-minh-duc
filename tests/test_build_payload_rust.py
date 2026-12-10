"""The installer payload carries the abi3 Rust extension, never the R0 cp312 name."""
import hashlib
import importlib.util
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'deploy' / 'windows' / 'installer' / 'build_payload.py'


def _load():
    spec = importlib.util.spec_from_file_location('build_payload_under_test', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(monkeypatch, *args):
    module = _load()
    monkeypatch.setattr(sys, 'argv', ['build_payload.py', *map(str, args)])
    module.main()
    return module


def test_payload_names_the_abi3_extension():
    # CPython 3.12 on Windows tries '.cp312-win_amd64.pyd' before '.pyd'. Shipping only
    # the untagged abi3 name keeps one loadable file per installation.
    assert _load().RUST_PYD == '_minhduc_core.pyd'


@pytest.mark.parametrize('name', ['_minhduc_core.cp312-win_amd64.pyd', '_minhduc_core.abi3.so', 'minhduc_core.pyd'])
def test_payload_refuses_other_extension_names(monkeypatch, tmp_path, name):
    native = tmp_path / name
    native.write_bytes(b'not a real extension')
    output = tmp_path / 'payload'
    with pytest.raises(SystemExit) as stopped:
        _run(monkeypatch, output, '--rust-pyd', native)
    assert stopped.value.code == 2
    assert not output.exists()


def test_payload_writes_the_extension_and_its_hash(monkeypatch, tmp_path):
    native = tmp_path / '_minhduc_core.pyd'
    native.write_bytes(b'synthetic abi3 extension bytes')
    output = tmp_path / 'payload'
    _run(monkeypatch, output, '--rust-pyd', native)
    with ZipFile(output / 'minhduc-payload.zip') as payload:
        names = payload.namelist()
        assert payload.read('_minhduc_core.pyd') == native.read_bytes()
    assert not [name for name in names if name.startswith('_minhduc_core.') and name != '_minhduc_core.pyd']
    manifest = (output / 'minhduc-program-files.txt').read_text(encoding='utf-8').splitlines()
    digest = hashlib.sha256(native.read_bytes()).hexdigest()
    assert f'{digest} _minhduc_core.pyd' in manifest
    assert not [line for line in manifest if 'cp312' in line]
