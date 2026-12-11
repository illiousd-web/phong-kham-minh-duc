from dataclasses import replace
import secrets
import shutil
import pytest
from .conftest import db
from .flows_v042 import create_order


def order(clients,visit):
    return create_order(clients,visit,'lab')


def test_low_disk_refuses_upload_without_changing_record(clients,visit,monkeypatch):
    from app import storage
    oid=order(clients,visit)
    monkeypatch.setattr(storage,'free_bytes',lambda path:0)
    response=clients['technician'].post(f'/api/orders/{oid}/attachment',files={'file':('fake.pdf',b'%PDF-1.5\nFAKE','application/pdf')})
    assert response.status_code==507,response.text
    with db() as c:assert c.execute('SELECT file_key FROM orders WHERE id=?',(oid,)).fetchone()[0] is None


def test_replaced_upload_removed_only_after_commit_and_rollback_keeps_old(clients,visit,monkeypatch):
    from app import main
    oid=order(clients,visit)
    tech=clients['technician']
    def upload():return tech.post(f'/api/orders/{oid}/attachment',files={'file':('fake.pdf',b'%PDF-1.5\nFAKE','application/pdf')})
    assert upload().status_code==200
    with db() as c:first=c.execute('SELECT file_key FROM orders WHERE id=?',(oid,)).fetchone()[0]
    assert upload().status_code==200
    with db() as c:second=c.execute('SELECT file_key FROM orders WHERE id=?',(oid,)).fetchone()[0]
    assert not (main.FILES/first).exists() and (main.FILES/second).exists()
    before=set(main.FILES.iterdir())
    def fail(*args,**kwargs):raise RuntimeError('synthetic transaction failure')
    monkeypatch.setattr(main,'audit',fail)
    with pytest.raises(RuntimeError):upload()
    assert set(main.FILES.iterdir())==before
    with db() as c:assert c.execute('SELECT file_key FROM orders WHERE id=?',(oid,)).fetchone()[0]==second


def test_backup_stream_has_no_plain_tar_and_offsite_failure_preserves_old(tmp_path,monkeypatch,capsys):
    from scripts import backup_lan as backup
    key=tmp_path/'backup.key';key.write_bytes(secrets.token_bytes(32))
    directory=tmp_path/'local';offsite=tmp_path/'offsite';offsite.mkdir()
    monkeypatch.setenv('CLINIC_BACKUP_KEEP','2')
    monkeypatch.delenv('CLINIC_BACKUP_OFFSITE_DIR',raising=False)
    original=backup.encrypt_archive
    def checked(members,target,key):
        assert not (target.parent/'payload.tar').exists()
        assert not (target.parent/'attachments').exists() or not any((target.parent/'attachments').iterdir())
        original(members,target,key)
    monkeypatch.setattr(backup,'encrypt_archive',checked)
    first=backup.backup(directory,key)
    for n in ('older1','older2'):shutil.copyfile(first,directory/f'minhduc-{n}.mdbackup')
    before=set(directory.glob('*.mdbackup'))
    monkeypatch.setenv('CLINIC_BACKUP_OFFSITE_DIR',str(tmp_path/'not-mounted'))
    monkeypatch.setenv('CLINIC_BACKUP_KEEP','4')
    monkeypatch.setattr('sys.argv', ['backup_lan', 'backup', '--directory', str(directory), '--key', str(key)])
    backup.main()
    output = capsys.readouterr()
    assert 'Đã chặn cấu hình sao lưu ngoài máy' in output.err
    assert before.issubset(set(directory.glob('*.mdbackup')))
    assert not (tmp_path/'not-mounted').exists()
    monkeypatch.setenv('CLINIC_BACKUP_OFFSITE_DIR',str(offsite))
    monkeypatch.setenv('CLINIC_BACKUP_KEEP','2')
    new=backup.backup(directory,key)
    assert new.exists() and not list(offsite.iterdir())
    verified = tmp_path/'verified'
    verified.mkdir()
    manifest = backup.unpack_verified(new,key,verified)
    assert backup.checksum(verified/'database.dump') == manifest['files']['database.dump']
    assert len(list(directory.glob('*.mdbackup')))==2


def test_backup_budget_and_required_offsite_fail_without_pruning(tmp_path,monkeypatch,capsys):
    from scripts import backup_lan as backup
    key=tmp_path/'key';key.write_bytes(secrets.token_bytes(32))
    monkeypatch.setenv('CLINIC_REQUIRE_OFFSITE','1');monkeypatch.delenv('CLINIC_BACKUP_OFFSITE_DIR',raising=False)
    directory = tmp_path/'required-local'
    monkeypatch.setattr('sys.argv', ['backup_lan', 'backup', '--directory', str(directory), '--key', str(key)])
    backup.main()
    output = capsys.readouterr()
    assert 'Đã chặn cấu hình sao lưu ngoài máy' in output.err
    archive, = directory.glob('*.mdbackup')
    verified = tmp_path/'verified-required'
    verified.mkdir()
    backup.unpack_verified(archive,key,verified)
    monkeypatch.setenv('CLINIC_REQUIRE_OFFSITE','0')
    monkeypatch.setattr(backup,'LIMITS',replace(backup.LIMITS,backup_total_bytes=1))
    with pytest.raises(backup.StorageLimitError):backup.backup(tmp_path/'local',key)
    assert not list((tmp_path/'local').glob('*.mdbackup'))


def test_lost_commit_ack_preserves_referenced_attachment(clients,visit,monkeypatch):
    """COMMIT may succeed even when the connection fails before its response."""
    from app import main
    from contextlib import contextmanager
    import psycopg
    oid=order(clients,visit)
    original=main.db
    failed=False
    @contextmanager
    def ambiguous(write=False):
        nonlocal failed
        with original(write) as c:yield c
        if write and not failed:
            failed=True
            raise psycopg.OperationalError('Synthetic lost COMMIT acknowledgement')
    monkeypatch.setattr(main,'db',ambiguous)
    response=clients['technician'].post(f'/api/orders/{oid}/attachment',files={'file':('fake.pdf',b'%PDF-1.5\nFAKE_COMMIT','application/pdf')})
    assert response.status_code==503
    with original() as c:key=c.execute('SELECT file_key FROM orders WHERE id=?',(oid,)).fetchone()[0]
    assert key and (main.FILES/key).read_bytes()==b'%PDF-1.5\nFAKE_COMMIT'
