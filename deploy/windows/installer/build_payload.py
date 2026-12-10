"""Build the Inno payload from committed source, with public reference files by name."""

import argparse
import hashlib
import io
import subprocess
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[3]
# abi3 (CPython 3.12+). CPython tries the tagged name _minhduc_core.cp312-win_amd64.pyd
# before this one, so the old R0 file must never ship next to it.
RUST_PYD = '_minhduc_core.pyd'
SOURCE_FILES = {
    'requirements.lock', 'requirements.txt', 'schema.postgresql.sql', 'schema.sql',
    'deploy/postgresql/minhduc-8gb.conf', 'deploy/postgresql-roles.sql',
    'docs/CAI_DAT_TUNG_BUOC.md',
}
WINDOWS_FILES = {
    'CAI_DAT.bat', 'CAI_MAY_TRAM.bat', 'CAP_NHAT.bat', 'CaiDat.ps1', 'CapNhat.ps1',
    'DanhMucGoc.ps1', 'Firewall.ps1', 'GIA_HAN_CHUNG_CHI.bat', 'GiaHanChungChi.ps1',
    'KIEM_TRA.bat', 'KiemTra.ps1', 'MayTram.vbs', 'MinhDuc.Install.psm1',
    'Preflight.Core.psm1', 'Preflight.bat', 'Preflight.ps1', 'Run-Clinic.ps1',
    'Start-LAN.bat', 'TuGoBaoTri.ps1',
}
PROGRAM_DIRS = {
    'app': {'.py', '.js', '.css', '.html', '.ico', '.png', '.svg', '.woff2', '.txt', '.docx'},
    'assets': {'.docx', '.png'},
    'migrations': {'.sql'},
    'scripts': {'.py'},
    'templates': {'.docx', '.png', '.xlsx', '.csv'},
}
EXCLUDED_DIRS = {
    'data', 'du_lieu', 'backups', 'tests', 'lan_tests', 'test_evidence', 'attachments',
    'uploads', 'exports', 'secrets', 'credentials', '__pycache__',
}
PUBLIC_REFERENCES = {
    **{
        f'data/danh_muc_goc/{name}': f'reference/danh_muc_goc/{name}'
        for name in (
            'DVHC_XA_CV1027_2025.csv', 'ICD10_TT06_2026.csv',
            'QD1227_MA_DUNG_CHUNG_CLS_DOT1.csv', 'TT18_2026_DUOC_CHAT_KIEM_SOAT.csv',
            'TT18_2026_GIOI_HAN_PHOI_HOP.csv', 'TT23_PL01_DANH_MUC_KY_THUAT.csv',
            'TT23_PL02_DANH_MUC_KY_THUAT_TU_01072026.csv', 'mau_ket_qua_28.json',
        )
    },
    'du_lieu/danh_muc/dan_toc.csv': 'app/public_catalogs/dan_toc.csv',
    'du_lieu/danh_muc/tinh_xa.csv': 'app/public_catalogs/tinh_xa.csv',
}


def is_program_file(name):
    if name in SOURCE_FILES:
        return True
    if name.startswith('deploy/windows/'):
        return name.removeprefix('deploy/windows/') in WINDOWS_FILES
    path = PurePosixPath(name)
    if any(part.startswith('.') or part.lower() in EXCLUDED_DIRS for part in path.parts):
        return False
    return path.suffix.lower() in PROGRAM_DIRS.get(path.parts[0], ())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output_dir', type=Path)
    parser.add_argument('--rust-pyd', type=Path, help=f'Compiled Windows extension ({RUST_PYD})')
    args = parser.parse_args()
    if args.rust_pyd and (args.rust_pyd.name != RUST_PYD or not args.rust_pyd.is_file() or args.rust_pyd.is_symlink()):
        parser.error(f'--rust-pyd must point to a regular file named {RUST_PYD}')
    args.output_dir.mkdir(parents=True, exist_ok=True)
    windows_paths = {f'deploy/windows/{name}' for name in WINDOWS_FILES}
    required = SOURCE_FILES | windows_paths | PUBLIC_REFERENCES.keys()
    archive = subprocess.check_output(
        ['git', 'archive', '--format=zip', 'HEAD', '--', *sorted(required | PROGRAM_DIRS.keys())],
        cwd=ROOT,
    )
    manifest = []
    with ZipFile(io.BytesIO(archive)) as source, ZipFile(
        args.output_dir / 'minhduc-payload.zip', 'w', compression=ZIP_DEFLATED
    ) as payload:
        missing = required.difference(source.namelist())
        if missing:
            raise SystemExit(f'Missing required installer sources: {sorted(missing)}')
        for entry in source.infolist():
            name = entry.filename
            target = PUBLIC_REFERENCES.get(name)
            if entry.is_dir() or (target is None and not is_program_file(name)):
                continue
            if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise SystemExit(f'Symlink in installer sources: {name}')
            raw = source.read(entry)
            destination = target or name
            payload.writestr(destination, raw)
            if not destination.startswith('reference/'):
                manifest.append(f'{hashlib.sha256(raw).hexdigest()} {destination}')
        if args.rust_pyd:
            native = args.rust_pyd.read_bytes()
            payload.writestr(RUST_PYD, native)
            manifest.append(f'{hashlib.sha256(native).hexdigest()} {RUST_PYD}')
    (args.output_dir / 'minhduc-program-files.txt').write_text(
        '\n'.join(manifest) + '\n', encoding='utf-8',
    )


if __name__ == '__main__':
    main()
