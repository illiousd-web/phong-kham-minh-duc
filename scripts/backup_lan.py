"""Encrypted, consistent PostgreSQL + attachment backups and empty-target restore.

Run as service account on encrypted storage. All app writers and this backup
share a backup gate, separate from the business writer lock. A successful backup is published by atomic rename.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit, unquote
import psycopg
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from app.config import DATABASE_URL, DATA, LAN
from app.database import BACKUP_LOCK_ID
from app.resources import LIMITS
from app.storage import tree_bytes, require_space, free_bytes, StorageLimitError
from app.ui_settings import FILE_NAME as SETTINGS_NAME, settings_path, load_settings, parse_settings, serialize, write_settings, DEFAULTS as SETTINGS_DEFAULTS

from scripts.backup_policy import OFFSITE_COPY_ALLOWED, OFFSITE_WARNING, offsite_requested, require_local_destination

MAGIC = b'MDCLINIC1'
CHUNK = 1024*1024


def key_bytes(path):
    key = Path(path).read_bytes()
    if len(key) != 32:
        raise ValueError('Backup key must be exactly 32 random bytes')
    return key


def checksum(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(CHUNK), b''):
            h.update(block)
    return h.hexdigest()


def decrypt_chunks(inp, key):
    if inp.read(len(MAGIC)) != MAGIC:
        raise ValueError('Invalid backup format')
    nonce = inp.read(12)
    inp.seek(-16, 2)
    tag = inp.read(16)
    remaining = inp.tell()-16-len(MAGIC)-12
    inp.seek(len(MAGIC)+12)
    ctx = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
    ctx.authenticate_additional_data(MAGIC)
    while remaining > 0:
        block = inp.read(min(CHUNK, remaining))
        if not block:
            raise ValueError('Truncated backup')
        remaining -= len(block)
        yield ctx.update(block)
    ctx.finalize()


def crypt_file(source, target, key, decrypt=False):
    """Bounded-memory AES-256-GCM; decrypted output is temporary until verified."""
    with source.open('rb') as inp, target.open('wb') as out:
        if decrypt:
            for block in decrypt_chunks(inp, key):
                out.write(block)
        else:
            nonce = secrets.token_bytes(12)
            out.write(MAGIC+nonce)
            ctx = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
            remaining = source.stat().st_size
            ctx.authenticate_additional_data(MAGIC)
            while remaining > 0:
                block = inp.read(min(CHUNK, remaining))
                if not block:
                    raise ValueError('Truncated backup')
                out.write(ctx.update(block))
                remaining -= len(block)
            out.write(ctx.finalize())
            out.write(ctx.tag)
        out.flush(); os.fsync(out.fileno())
    target.chmod(0o600)


def pg_env(url):
    parts = urlsplit(url)
    if parts.query or parts.fragment:
        raise ValueError('Backup URL must be a plain local PostgreSQL URL; use PGSSLMODE for TLS')
    env = os.environ.copy()
    env.update(PGHOST=parts.hostname or 'localhost', PGPORT=str(parts.port or 5432),
               PGUSER=unquote(parts.username or ''), PGPASSWORD=unquote(parts.password or ''),
               PGDATABASE=unquote(parts.path.lstrip('/')))
    return env


def pg_tool(name, args, url):
    tool = os.getenv('CLINIC_'+name.upper(), name)
    result = subprocess.run([tool,*args], env=pg_env(url), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        # Do not echo connection strings or potentially sensitive dump errors.
        raise RuntimeError(f'{name} failed (exit {result.returncode}); inspect local PostgreSQL/service logs')


@contextmanager
def maintenance_lock(url):
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("SET lock_timeout='60s'")
        c.execute('SELECT pg_advisory_lock(%s)', (BACKUP_LOCK_ID,))
        try:
            yield c
        finally:
            c.execute('SELECT pg_advisory_unlock(%s)', (BACKUP_LOCK_ID,))


def encrypt_archive(members,target,key):
    """Stream TAR directly into GCM: no attachment copy or plaintext TAR file."""
    nonce=secrets.token_bytes(12)
    ctx=Cipher(algorithms.AES(key),modes.GCM(nonce)).encryptor()
    ctx.authenticate_additional_data(MAGIC)
    with target.open('xb') as output:
        output.write(MAGIC+nonce)
        class Writer:
            def write(self,block):
                output.write(ctx.update(block))
                return len(block)
        with tarfile.open(fileobj=Writer(),mode='w|') as tar:
            for path,name in members:tar.add(path,arcname=name)
        output.write(ctx.finalize());output.write(ctx.tag)
        output.flush();os.fsync(output.fileno())
    target.chmod(0o600)


def copy_offsite(source,directory):
    """Publish encrypted copy only after byte verification. Never copy the key."""
    directory=Path(directory).resolve()
    if directory==source.parent.resolve() or directory.is_relative_to(source.parent.resolve()):
        raise ValueError('Offsite destination must be separate from local backups')
    # A network/USB destination must already be mounted. Never create a missing
    # mount directory and accidentally treat the local SSD as the offline device.
    if not directory.is_dir():raise ValueError('Offsite destination is not available')
    if free_bytes(directory)<source.stat().st_size+256*1024*1024:
        raise StorageLimitError('Offsite destination lacks space for a verified copy and 256 MiB reserve')
    pending=directory/('.'+source.name+'.partial')
    try:
        with source.open('rb') as inp,pending.open('xb') as out:
            shutil.copyfileobj(inp,out,CHUNK);out.flush();os.fsync(out.fileno())
        if checksum(source)!=checksum(pending):raise ValueError('Offsite copy checksum mismatch')
        os.replace(pending,directory/source.name)
    finally:pending.unlink(missing_ok=True)


def space_required(destination):
    """Free bytes backup() demands before it starts (same formula as its require_space)."""
    uploads=Path(os.getenv('CLINIC_UPLOAD_DIR',str(DATA/'attachments')))
    with psycopg.connect(DATABASE_URL,connect_timeout=10) as c:
        estimate=c.execute('SELECT pg_database_size(current_database())').fetchone()[0]+tree_bytes(uploads)
    return LIMITS.min_free_bytes+2*estimate+64*1024*1024


def backup(destination, key_path, prune=True, enforce_budget=True):
    """prune/enforce_budget=False: caller (Windows scripts.backup_job) verifies the new
    file first and only then applies retention and the size budget."""
    destination=require_local_destination(destination)
    key=key_bytes(key_path)
    keep=int(os.getenv('CLINIC_BACKUP_KEEP','7'))
    if not 2<=keep<=30:raise ValueError('Retention must keep 2 to 30 backups')
    offsite=os.getenv('CLINIC_BACKUP_OFFSITE_DIR','') if OFFSITE_COPY_ALLOWED else ''
    required=os.getenv('CLINIC_REQUIRE_OFFSITE','0') if OFFSITE_COPY_ALLOWED else '0'
    if required not in ('0','1'):raise ValueError('CLINIC_REQUIRE_OFFSITE must be 0 or 1')
    if required=='1' and not offsite:raise ValueError('An encrypted off-server backup destination is required')
    destination.mkdir(parents=True,exist_ok=True,mode=0o700)
    uploads=Path(os.getenv('CLINIC_UPLOAD_DIR',str(DATA/'attachments')))
    with tempfile.TemporaryDirectory(prefix='.backup-',dir=destination) as temp:
        root=Path(temp)
        with maintenance_lock(DATABASE_URL) as c:
            estimate=c.execute('SELECT pg_database_size(current_database())').fetchone()[0]+tree_bytes(uploads)
            require_space(destination,2*estimate+64*1024*1024)
            current=sum(p.stat().st_size for p in destination.glob('minhduc-*.mdbackup'))
            if enforce_budget and current+estimate>LIMITS.backup_total_bytes:
                raise StorageLimitError('Kho backup đạt ngân sách dung lượng. Giữ bản tốt cũ; quản trị kiểm tra bản ngoài máy trước khi giải phóng chỗ.')
            amcheck = c.execute("""
                SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
                WHERE e.extname = 'amcheck'
            """).fetchone()
            dump_options = ['--format=custom', '--no-owner', '--no-acl', '--file', str(root/'database.dump')]
            if amcheck:
                # Khôi phục dữ liệu bằng tài khoản chủ CSDL không cần quyền cài phần mở rộng.
                dump_options.append('--exclude-extension=amcheck')
            pg_tool('pg_dump', dump_options, DATABASE_URL)
            files={'database.dump':checksum(root/'database.dump')}
            # iterators avoid constructing a list of every attachment in RAM.
            if uploads.exists():
                for path in uploads.rglob('*'):
                    if path.is_symlink():raise ValueError('Attachment storage must not contain symlinks')
                    if path.is_file():files['attachments/'+path.relative_to(uploads).as_posix()]=checksum(path)
            # Cài đặt giao diện đang có hiệu lực (tệp thiếu/hỏng thì là mặc định, đã ghi cảnh báo).
            settings,settings_source=load_settings(settings_path(uploads))
            (root/SETTINGS_NAME).write_bytes(serialize(settings))
            files[SETTINGS_NAME]=checksum(root/SETTINGS_NAME)
            manifest={'format':1,'created_at':datetime.now(timezone.utc).isoformat(),'files':files,'ui_settings_source':settings_source}
            if amcheck:
                manifest['amcheck_schema'] = amcheck[0]
            (root/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False),encoding='utf-8')
            if not uploads.exists():(root/'attachments').mkdir()
            name='minhduc-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4)+'.mdbackup'
            pending=root/'encrypted.tmp'
            encrypt_archive([(root/'database.dump','database.dump'),
                             (uploads if uploads.exists() else root/'attachments','attachments'),
                             (root/SETTINGS_NAME,SETTINGS_NAME),
                             (root/'manifest.json','manifest.json')],pending,key)
            if enforce_budget and current+pending.stat().st_size>LIMITS.backup_total_bytes:raise StorageLimitError('Bản backup mới vượt ngân sách dung lượng')
            target=destination/name
            os.replace(pending,target)
    # A failed offsite copy leaves the new local backup AND all old good copies.
    # This permits manual recovery and never prunes the only known good backup.
    if offsite:
        offsite_keep=int(os.getenv('CLINIC_OFFSITE_KEEP','30'))
        if not 2<=offsite_keep<=90:raise ValueError('Offsite retention must keep 2 to 90 backups')
        copy_offsite(target,offsite)
        for old in sorted(Path(offsite).glob('minhduc-*.mdbackup'),key=lambda p:p.stat().st_mtime,reverse=True)[offsite_keep:]:old.unlink()
    if prune:
        for old in sorted(destination.glob('minhduc-*.mdbackup'),key=lambda p:p.stat().st_mtime,reverse=True)[keep:]:old.unlink()
    return target


def unpack_verified(source, key_path, root):
    archive=root/'payload.tar'
    crypt_file(source,archive,key_bytes(key_path),decrypt=True)
    with tarfile.open(archive) as tar:
        for item in tar.getmembers():
            path=Path(item.name)
            if path.is_absolute() or '..' in path.parts or item.issym() or item.islnk() or not (item.isfile() or item.isdir()):
                raise ValueError('Unsafe archive member')
            if path.parts[0] not in ('database.dump','attachments','manifest.json',SETTINGS_NAME):
                raise ValueError('Unexpected archive member')
        tar.extractall(root, filter='data')
    manifest=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}-{'payload.tar','manifest.json'}
    if manifest['format'] != 1 or actual != set(manifest['files']):
        raise ValueError('Backup manifest mismatch')
    for name, digest in manifest['files'].items():
        if checksum(root/name) != digest:
            raise ValueError('Backup checksum mismatch')
    return manifest


def restore(source, key_path, url, uploads, settings=None, *, restore_amcheck=False):
    """settings: nơi ghi ui_settings.json; mặc định <cha thư mục đính kèm đích>/caidat/,
    đúng chỗ ứng dụng đọc khi CLINIC_UPLOAD_DIR chuyển sang đích này."""
    # No in-place overwrites: operator must create a separate empty target.
    uploads = uploads.resolve()
    settings = Path(settings).resolve() if settings else uploads.parent/'caidat'/SETTINGS_NAME
    uploads.parent.mkdir(parents=True,exist_ok=True)
    if uploads.exists() and any(uploads.iterdir()):
        raise ValueError('Restore attachment destination must be empty')
    with tempfile.TemporaryDirectory(prefix='.restore-',dir=uploads.parent) as temp:
        root=Path(temp)
        manifest=unpack_verified(source,key_path,root)
        restored_settings=None
        if SETTINGS_NAME in manifest['files']:
            try:restored_settings=parse_settings((root/SETTINGS_NAME).read_bytes())
            except ValueError:
                print('CẢNH BÁO: cài đặt giao diện trong bản sao không hợp lệ; ghi giá trị mặc định.',file=sys.stderr)
                restored_settings=dict(SETTINGS_DEFAULTS)
        else:
            print('CẢNH BÁO: bản sao cũ chưa có cài đặt giao diện; giữ nguyên hoặc dùng mặc định. Vào Cài đặt kiểm tra lại.',file=sys.stderr)
        with maintenance_lock(url) as c:
            if c.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public'").fetchone()[0]:
                raise ValueError('Restore database must be empty; never overwrite the running clinic')
            if settings.exists():
                raise ValueError('Restore settings destination already exists; never overwrite live settings')
            # Stage files first; do not expose restored state before both pieces exist.
            staged=root/'attachments'
            pg_tool('pg_restore',['--single-transaction','--exit-on-error','--no-owner','--no-acl','--dbname',unquote(urlsplit(url).path.lstrip('/')),str(root/'database.dump')],url)
            # Restore S2b's private ACL before publishing files or restarting the app.
            # Do not migrate old backups or alter fingerprint/grant policy to mask a mismatch.
            from app.s2b_migration import restore_s2b_function_acl
            restore_s2b_function_acl(c)
            if uploads.exists():
                uploads.rmdir()
            os.replace(staged,uploads)
            if restored_settings is not None:write_settings(settings,restored_settings)
            # Restored browser tokens must not become valid again.
            c.execute('DELETE FROM sessions')
            c.execute('INSERT INTO audit_log(event,object_type,created_at) VALUES(%s,%s,%s)',
                      ('backup_restored','system',datetime.now(timezone.utc).isoformat()))
            if restore_amcheck and manifest.get('amcheck_schema'):
                from scripts.install_db import enable_amcheck

                try:
                    enable_amcheck(url, urlsplit(url).path.lstrip('/'), manifest['amcheck_schema'])
                except psycopg.errors.InsufficientPrivilege:
                    print('CẢNH BÁO: Tài khoản khôi phục không có quyền bật amcheck.', file=sys.stderr)
                except psycopg.Error:
                    print('CẢNH BÁO: Chưa bật được amcheck. Đề nghị người hỗ trợ xem nhật ký PostgreSQL.', file=sys.stderr)
    return uploads


def generate_key(path):
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as f:
        f.write(secrets.token_bytes(32))
    path.chmod(0o600)


class MissingBackupKey(ValueError):
    pass


class UnverifiedBackupKey(ValueError):
    pass


def _exists_strict(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def prepare_install_key(key, directory, state_file, clinic_env, installed_schema):
    """Check all evidence before key creation. Filesystem errors propagate."""
    from cryptography.exceptions import InvalidTag

    data = directory.parent
    backup_dirs = [path for path in data.iterdir()
                   if path.name.casefold().startswith('backups') and stat.S_ISDIR(path.stat().st_mode)]
    if directory not in backup_dirs and _exists_strict(directory):
        # A misconfigured primary path must fail the scan too.
        backup_dirs.append(directory)
    files = sorted((path for folder in backup_dirs for path in folder.iterdir()
                    if path.match('minhduc-*.mdbackup') and stat.S_ISREG(path.stat().st_mode)),
                   key=lambda path: path.name, reverse=True)
    history = (bool(files) or any(folder != directory for folder in backup_dirs)
               or _exists_strict(state_file) or _exists_strict(clinic_env) or installed_schema())
    if history:
        if not _exists_strict(key):
            raise MissingBackupKey('Thiếu khóa sao lưu cũ')
        if not files:
            try:
                key_bytes(key)
            except (FileNotFoundError, ValueError) as exc:
                raise MissingBackupKey('Thiếu khóa sao lưu cũ hoặc khóa sai định dạng') from exc
            return 'kept_no_backup'
        for index, backup_file in enumerate(files, 1):
            print(f'Đang kiểm bản {index}/{len(files)}...', flush=True)
            try:
                with tempfile.TemporaryDirectory(prefix='.verify-', dir=data) as tmp:
                    unpack_verified(backup_file, key, Path(tmp))
            except (OSError, ValueError, InvalidTag, tarfile.TarError, KeyError, TypeError):
                continue
            return 'verified'
        raise UnverifiedBackupKey('Không giải mã và đối chiếu được bản sao lưu cũ')
    if _exists_strict(key):
        key_bytes(key)
        return 'kept'
    generate_key(key)
    return 'created'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['keygen','backup','verify','restore'])
    parser.add_argument('--key',type=Path,required=True)
    parser.add_argument('--directory',type=Path)
    parser.add_argument('--file',type=Path)
    parser.add_argument('--target-url-env', default='CLINIC_RESTORE_DATABASE_URL')
    parser.add_argument('--target-uploads',type=Path)
    parser.add_argument('--target-settings',type=Path,help='mặc định: cạnh --target-uploads, tên ui_settings.json')
    args=parser.parse_args()
    if not LAN:
        parser.error('Requires CLINIC_MODE=lan')
    if args.command=='keygen':
        generate_key(args.key)
        print('Backup key created. Store a separate offline copy.')
    elif args.command=='backup':
        if not args.directory:parser.error('--directory is required')
        if not OFFSITE_COPY_ALLOWED and offsite_requested(os.environ):
            from scripts.backup_job import record_offsite_warning
            print(OFFSITE_WARNING, file=sys.stderr)
            record_offsite_warning(DATA / 'backup-status.json')
        print(backup(args.directory,args.key))
    elif args.command=='verify':
        if not args.file:parser.error('--file is required')
        with tempfile.TemporaryDirectory(dir=DATA) as tmp:
            result=unpack_verified(args.file,args.key,Path(tmp))
            print('Authenticated backup and checksums verified:',result['created_at'])
    else:
        if not args.file or not args.target_uploads:parser.error('--file and --target-uploads required')
        restore(args.file,args.key,os.environ[args.target_url_env],args.target_uploads,args.target_settings,
                restore_amcheck=True)
        print('Restored into separate empty destination; sessions revoked. Validate before switching server configuration.')


if __name__=='__main__':
    main()
