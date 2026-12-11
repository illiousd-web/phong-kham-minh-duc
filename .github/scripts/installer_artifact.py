"""Write or verify the checksums shipped alongside the Windows installer."""
import argparse
from hashlib import file_digest
from pathlib import Path
import shutil


EXE = 'CaiDat_PhongKhamMinhDuc.exe'
MANIFEST = 'minhduc-program-files.txt'
CHECKSUMS = EXE + '.sha256'


def checksum_lines(directory):
    lines = []
    for name in (EXE, MANIFEST):
        with (directory / name).open('rb') as file:
            lines.append(f'{file_digest(file, "sha256").hexdigest()}  {name}')
    return lines


def publish(directory, manifest):
    shutil.copyfile(manifest, directory / MANIFEST)
    (directory / CHECKSUMS).write_text('\n'.join(checksum_lines(directory)) + '\n', encoding='ascii')


def verify(directory):
    if (directory / CHECKSUMS).read_text(encoding='ascii').splitlines() != checksum_lines(directory):
        raise ValueError('Installer EXE or program manifest SHA-256 mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--manifest', type=Path, help='Publish checksums using this program manifest')
    args = parser.parse_args()
    if args.manifest:
        publish(args.directory, args.manifest)
    verify(args.directory)
    print('Installer EXE and program manifest SHA-256 verified.')


if __name__ == '__main__':
    main()
