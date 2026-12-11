"""Chính sách bản sao lưu trên ổ cố định của máy chủ."""
import ctypes
import os
from pathlib import Path
import re
import subprocess
import sys

# Giữ hai đường sao chép cũ để có thể quay lại bằng một bản phát hành khác.
OFFSITE_COPY_ALLOWED = False
LOCAL_BACKUP_SETTINGS = {
    'CLINIC_EXTERNAL_BACKUP': '0',
    'CLINIC_BACKUP_OFFSITE_DIR': '',
    'CLINIC_REQUIRE_OFFSITE': '0',
}
OFFSITE_WARNING = 'Đã chặn cấu hình sao lưu ngoài máy. Bản sao chỉ được lưu trên máy chủ.'
DESTINATION_ERROR = 'Đích sao lưu phải nằm trên ổ cục bộ cố định của máy chủ. Không dùng ổ mạng, UNC hoặc ổ rời.'


def offsite_requested(env):
    return any(env.get(key, default).strip() != default for key, default in LOCAL_BACKUP_SETTINGS.items())


INTERNAL_WINDOWS_BUSES = {'sata', 'nvme', 'sas', 'raid', 'ata', 'scsi'}
BUS_HELP = 'Chọn ổ nội bộ của máy chủ hoặc báo người hỗ trợ kiểm tra quyền và thông tin đĩa trong Windows.'
WINDOWS_BUS_QUERY = r"""
$ErrorActionPreference = 'Stop'
$parts = @(Get-Partition | Where-Object {
    $_.AccessPaths -contains $env:MINHDUC_BACKUP_MOUNT -or
    $_.AccessPaths -contains $env:MINHDUC_BACKUP_VOLUME
})
if ($parts.Count -ne 1) { throw 'Backup volume does not identify one partition' }
(Get-Disk -Number $parts[0].DiskNumber).BusType
"""


def windows_disk_bus(mount, volume):
    powershell = Path(os.environ['SystemRoot']) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    result = subprocess.run(
        [str(powershell), '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', WINDOWS_BUS_QUERY],
        env={**os.environ, 'MINHDUC_BACKUP_MOUNT': mount, 'MINHDUC_BACKUP_VOLUME': volume},
        check=True, capture_output=True, text=True, timeout=20,
    )
    return result.stdout.strip()


def windows_fixed_volume(path):
    kernel = ctypes.windll.kernel32
    mount = ctypes.create_unicode_buffer(32768)
    if not kernel.GetVolumePathNameW(ctypes.c_wchar_p(str(path)), mount, len(mount)):
        raise ValueError('Không xác định được volume của đích sao lưu. ' + BUS_HELP)
    if kernel.GetDriveTypeW(mount) != 3:  # DRIVE_FIXED
        return False
    volume = ctypes.create_unicode_buffer(50)
    if not kernel.GetVolumeNameForVolumeMountPointW(mount, volume, len(volume)):
        raise ValueError('Không xác định được đĩa chứa volume sao lưu. ' + BUS_HELP)
    try:
        bus = windows_disk_bus(mount.value, volume.value)
    except (OSError, KeyError, subprocess.SubprocessError) as error:
        raise ValueError('Không xác định được bus của đĩa sao lưu (lỗi truy vấn hoặc thiếu quyền). ' + BUS_HELP) from error
    if bus.casefold() not in INTERNAL_WINDOWS_BUSES:
        reason = f'Bus của đĩa sao lưu không được phép ({bus}).' if bus else 'Không xác định được bus của đĩa sao lưu.'
        raise ValueError(reason + ' ' + BUS_HELP)
    return True


def linux_network_mount(path):
    """Find the innermost mount, including network filesystems mounted on local paths."""
    remote_types = {'cifs', 'smb3', 'smbfs', 'nfs', 'nfs4', '9p', 'ceph', 'glusterfs', 'davfs', 'fuse.sshfs', 'fuse.rclone'}
    selected = -1
    remote = False
    for row in Path('/proc/self/mountinfo').read_text(encoding='utf-8', errors='surrogateescape').splitlines():
        mount, filesystem = row.split(' - ', 1)
        point = Path(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), mount.split()[4]))
        kind, source, _ = filesystem.split(maxsplit=2)
        if len(point.parts) >= selected and path.is_relative_to(point):
            selected = len(point.parts)
            remote = kind in remote_types or source.startswith('//')
    return remote


def require_local_destination(destination):
    path = Path(destination)
    if str(path).replace('\\', '/').startswith('//'):
        raise ValueError(DESTINATION_ERROR)
    path = path.absolute()
    # Reject mapped network drives before resolving the path.
    if os.name == 'nt' and ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) != 3:
        raise ValueError(DESTINATION_ERROR)
    path = path.resolve()
    if os.name == 'nt':
        existing = path
        while not existing.exists() and existing != existing.parent:
            existing = existing.parent
        if not windows_fixed_volume(existing):
            raise ValueError(DESTINATION_ERROR)
    elif sys.platform.startswith('linux') and linux_network_mount(path):
        raise ValueError(DESTINATION_ERROR)
    return path
