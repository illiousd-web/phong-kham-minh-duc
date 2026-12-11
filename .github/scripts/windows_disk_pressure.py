"""HTTPS and audit assertions for the disposable Windows disk-pressure drill."""
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

import psycopg

from windows_upgrade_data import DATA, accounts, owner_url, read_env, request, snapshot


def audit_prefix(db, watermark):
    digest = sha256()
    for row, in db.execute('SELECT row_to_json(a)::text FROM audit_log a WHERE id <= %s ORDER BY id', (watermark,)):
        digest.update(row.encode('utf-8') + b'\n')
    return digest.hexdigest()


def check(action, fixture_file):
    state = json.loads(fixture_file.read_text(encoding='utf-8'))
    env = read_env(DATA / 'clinic.env')
    fixture = state['fixture']
    with ExitStack() as stack, psycopg.connect(owner_url()) as db:
        clients = accounts(stack, env, fixture)
        current = json.loads(json.dumps(snapshot(clients, fixture)))
        assert current == state['before'], 'S-4b-1 data changed under disk pressure'
        if action == 'before':
            state['audit_id'] = db.execute('SELECT max(id) FROM audit_log').fetchone()[0]
            state['audit_sha256'] = audit_prefix(db, state['audit_id'])
            fixture_file.write_text(json.dumps(state), encoding='utf-8')
            return
        watermark = state['audit_id']
        assert audit_prefix(db, watermark) == state['audit_sha256'], 'Pre-existing audit rows changed'
        patient = {'full_name': 'Giả lập S4b4 kiểm tra ghi', 'sex': 'Nam',
                   'date_of_birth': '1990-01-01', 'phone': '0900004420'}
        if action == 'full':
            assert request(clients['admin'], 'GET', '/api/me')['username']
            request(clients['admin'], 'POST', '/api/patients', 507, json=patient)
            assert db.execute("SELECT 1 FROM audit_log WHERE id > %s AND event = 'login_succeeded'",
                              (watermark,)).fetchone(), 'Login audit missing during pressure'
            assert not db.execute("SELECT 1 FROM patients WHERE full_name = %s",
                                  (patient['full_name'],)).fetchone(), 'Blocked creation persisted'
        elif action == 'recovered':
            patient_id = request(clients['admin'], 'POST', '/api/patients', 201, json=patient)['id']
            assert db.execute("SELECT 1 FROM audit_log WHERE id > %s AND event = 'patient_created' AND object_id = %s",
                              (watermark, str(patient_id))).fetchone(), 'Recovered write audit missing'
        else:
            raise ValueError(action)
    print(f'PASS: disk pressure {action}')


def fill(root):
    root = root.resolve()
    assert root.drive and root.drive.casefold() != DATA.drive.casefold(), 'Refusing to fill system data drive'
    # Allocate real blocks, leaving headroom for operating logs under the 256 MiB business reserve.
    target = 64 * 1024 * 1024
    block = bytes(4 * 1024 * 1024)
    with (root / 's4b4-filler.bin').open('xb', buffering=0) as file:
        while shutil.disk_usage(root).free > target + len(block):
            file.write(block)
    free = shutil.disk_usage(root).free
    assert target <= free < target + len(block), free
    print(f'PASS: data VHD has {free} free bytes')


if __name__ == '__main__':
    action, value = sys.argv[1:]
    if action == 'fill':
        fill(Path(value))
    else:
        check(action, Path(value))
