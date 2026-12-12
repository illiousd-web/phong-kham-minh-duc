"""Synthetic upgrade fixture, HTTPS snapshots, and downtime samples for Windows CI."""
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import ssl
import sys
from time import monotonic, sleep
from urllib.parse import urlsplit, urlunsplit

import httpx
import psycopg
from psycopg.rows import dict_row


DATA = Path(r'C:\ProgramData\MinhDuc')
ROLES = ('doctor', 'cashier', 'manager', 'pharmacy', 'technician')
ATTACHMENT = b'%PDF-1.5\nSynthetic S4b3 attachment\n%%EOF'


def read_env(path):
    return dict(line.split('=', 1) for line in path.read_text(encoding='utf-8-sig').splitlines()
                if line and not line.startswith('#'))


def client(stack, env):
    tls = ssl.create_default_context(cafile=str(DATA / 'tls' / 'ca.crt'))
    return stack.enter_context(httpx.Client(
        base_url=env['CLINIC_ORIGIN'], verify=tls, trust_env=False,
        headers={'Origin': env['CLINIC_ORIGIN'], 'X-Clinic-Request': '1'},
    ))


def request(client, method, path, expected=200, **options):
    response = client.request(method, path, **options)
    assert response.status_code == expected, (method, path, response.status_code)
    return response.json()


def login(client, username, password):
    request(client, 'POST', '/api/login', json={'username': username, 'password': password})
    client.headers['X-CSRF-Token'] = client.cookies['__Host-clinic-csrf']


def accounts(stack, env, fixture, create=False):
    admin = client(stack, env)
    login(admin, os.environ['MINHDUC_ADMIN_USER'], os.environ['MINHDUC_ADMIN_PASSWORD'])
    result = {'admin': admin}
    for role in ROLES:
        account = {'username': 's4b3.' + role, 'password': fixture['password']}
        if create:
            row = request(admin, 'POST', '/api/accounts', 201,
                          json={**account, 'full_name': 'Nhân viên giả lập ' + role, 'roles': [role]})
            fixture[role] = row['id']
        result[role] = client(stack, env)
        login(result[role], **account)
    return result


def seed(clients, fixture):
    admin, manager, cashier, pharmacy, technician = (
        clients[role] for role in ('admin', 'manager', 'cashier', 'pharmacy', 'technician')
    )
    service = request(manager, 'POST', '/api/catalog/services', 201, json={
        'name': 'Khám giả lập S4b3', 'category': 'consultation', 'price': 100_000,
    })['id']
    visits = []
    for index in range(6):
        patient = request(admin, 'POST', '/api/patients', 201, json={
            'full_name': f'Người bệnh giả lập S4b3 {index}', 'sex': 'Nữ', 'date_of_birth': '1990-01-01',
            'phone': f'090000001{index}',
        })['id']
        visits.append(request(admin, 'POST', '/api/visits', 201, json={
            'patient_id': patient, 'doctor_id': fixture['doctor'], 'service_id': service,
        })['id'])
    unpaid, partial, paid, overpaid, review, closed = visits
    fixture['visits'] = visits
    receipts = {}
    for visit, amount in ((partial, 40_000), (paid, 100_000), (overpaid, 100_000), (closed, 100_000)):
        receipts[visit] = request(cashier, 'POST', '/api/payments', 201, json={
            'visit_id': visit, 'amount': amount, 'method': 'cash', 'idempotency_key': secrets.token_hex(16),
        })['id']
    for visit, kind, amount, extra in (
        (overpaid, 'discount', 25_000, {}),
        (overpaid, 'refund', 5_000, {'payment_id': receipts[overpaid]}),
        (review, 'discount', 25_000, {}),
    ):
        proposal = request(cashier, 'POST', '/api/adjustments', 201, json={
            'visit_id': visit, 'kind': kind, 'amount': amount, 'reason': 'Điều chỉnh giả lập S4b3', **extra,
        })['id']
        assert request(manager, 'POST', f'/api/adjustments/{proposal}/review', json={'approve': True})['status'] == 'approved'
    for visit in (paid, closed):
        prefix = f'/api/visits/{visit}'
        version = request(clients['doctor'], 'PUT', prefix + '/clinical',
                          json={'version': 0, 'diagnosis': 'Chẩn đoán giả lập'})['version']
        version = request(clients['doctor'], 'PUT', prefix + '/diagnosis-codes',
                          json={'version': version, 'primary': 'J00', 'secondary': []})['version']
        request(clients['doctor'], 'POST', prefix + '/complete', json={'version': version})
    assert request(cashier, 'POST', f'/api/visits/{closed}/settle')['kind'] == 'du_thu'

    # Recreate the historical over-discount and ordered attachment fixture used by S-4b-1.
    with psycopg.connect(owner_url()) as db:
        stamp = datetime.now(timezone.utc).isoformat()
        db.execute('''INSERT INTO charge_voids(charge_id,approved_by,reason,created_at)
            SELECT id,%s,%s,%s FROM charges WHERE visit_id=%s''',
                   (fixture['manager'], 'Hủy phí giả lập S4b3', stamp, review))
        order = db.execute("""INSERT INTO orders(visit_id,category,name,status,requested_by,created_at)
            VALUES(%s,'lab','Xét nghiệm giả lập','ordered',%s,%s) RETURNING id""",
                           (unpaid, fixture['doctor'], stamp)).fetchone()[0]
    fixture['attachment'] = f'/api/orders/{order}/attachment'
    request(technician, 'POST', fixture['attachment'],
            files={'file': ('s4b3.pdf', ATTACHMENT, 'application/pdf')})

    fixture['medicine'] = request(pharmacy, 'POST', '/api/catalog/medicines', 201,
                                  json={'name': 'Vật tư giả lập S4b3', 'base_unit': 'cái'})['id']
    for suffix, expires, quantity in (('A', '2098-01-01', 10), ('B', '2099-01-01', 20)):
        request(pharmacy, 'POST', '/api/stock/receipts', 201, json={
            'medicine_id': fixture['medicine'], 'lot_number': 'S4B3-' + suffix, 'expiry_date': expires,
            'quantity': quantity, 'request_key': secrets.token_hex(12),
        })
    request(pharmacy, 'POST', '/api/stock/issues', 201, json={
        'medicine_id': fixture['medicine'], 'quantity': 12, 'purpose': 'Xuất kho giả lập S4b3',
        'request_key': secrets.token_hex(12),
    })


def snapshot(clients, fixture):
    manager = clients['manager']
    visits = request(manager, 'GET', '/api/visits') + request(manager, 'GET', '/api/visits?history=true')
    visits = sorted((row['id'], row['status']) for row in visits)
    payments = request(manager, 'GET', '/api/payments')
    adjustments = request(manager, 'GET', '/api/adjustments?history=true')
    attachment = clients['technician'].get(fixture['attachment'])
    assert attachment.status_code == 200, attachment.status_code
    return {
        'visit_count': len(visits),
        'visits': visits,
        'payments': sorted(payments, key=lambda row: row['id']),
        'adjustments': sorted(adjustments, key=lambda row: row['id']),
        'collected': sum(row['amount'] for row in payments),
        'refunded': sum(row['amount'] for row in adjustments if row['kind'] == 'refund' and row['status'] == 'approved'),
        'dues': sorted([(row['visit_id'], row['due'], row['refund_due'], row['needs_review'])
                        for row in request(manager, 'GET', '/api/dues')]),
        'settlement': request(manager, 'GET', f"/api/visits/{fixture['visits'][-1]}/settlement")['financial_settlement'],
        'stock': sorted([(row['id'], row['lot_number'], row['quantity'])
                         for row in request(manager, 'GET', '/api/stock') if row['medicine_id'] == fixture['medicine']]),
        'attachment_sha256': sha256(attachment.content).hexdigest(),
    }


def assert_fixture(snapshot, fixture):
    unpaid, partial, paid, overpaid, review, closed = fixture['visits']
    assert snapshot['visit_count'] == 6
    assert [row[0] for row in snapshot['visits']] == sorted(fixture['visits'])
    assert snapshot['visits'][-1] == (closed, 'completed')
    assert snapshot['collected'] == 340_000 and snapshot['refunded'] == 5_000
    assert snapshot['dues'] == [(unpaid, 100_000, 0, False), (partial, 60_000, 0, False),
                               (paid, 0, 0, False),
                               (overpaid, 0, 20_000, False), (review, None, None, True)]
    assert snapshot['settlement']['kind'] == 'du_thu'
    assert [row[1:] for row in snapshot['stock']] == [('S4B3-A', 0), ('S4B3-B', 18)]
    assert snapshot['attachment_sha256'] == sha256(ATTACHMENT).hexdigest()


def owner_url():
    return read_env(DATA / 'quantri' / 'owner.env')['CLINIC_DATABASE_URL']


DRUG_NAME = 'Thuốc giả lập S4B3 A\u200bB'
OLD_KEY = 'thuoc gia lap s4b3 a\u200bb'
NEW_KEY = 'thuoc gia lap s4b3 ab'


def drug_catalog(db):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute('SELECT * FROM drugs ORDER BY id').fetchall()


def verify_drug_keys(db, original, *, upgraded):
    expected = [dict(row, name_key=NEW_KEY) if upgraded and row['name'] == DRUG_NAME else row
                for row in original]
    assert drug_catalog(db) == expected, 'Unexpected drug catalog data after upgrade or rollback'


def verify_migration_rollback(original):
    url = urlsplit(owner_url())
    prefix = url.path.lstrip('/') + '_loi_'
    query = "SELECT to_regclass('public.ci_s4b3_after_migration') IS NOT NULL"
    with psycopg.connect(owner_url()) as live:
        verify_drug_keys(live, original, upgraded=False)
        assert not live.execute("SELECT 1 FROM audit_log WHERE event='drug_keys_normalized'").fetchone()
        assert not live.execute(query).fetchone()[0], 'Migration probe leaked into the restored database'
        kept = live.execute('SELECT datname FROM pg_database WHERE starts_with(datname, %s)', (prefix,)).fetchall()
    assert len(kept) == 1, 'Rollback must retain the failed upgrade database'
    with psycopg.connect(urlunsplit(url._replace(path='/' + kept[0][0]))) as failed:
        verify_drug_keys(failed, original, upgraded=True)
        assert failed.execute(query).fetchone()[0], 'Fault occurred before the migration probe was committed'
    print('PASS: migration probe exists only in the retained failed database')


def measure(env, folder):
    """Sample HTTPS while the updater runs, with the same CA as the data probes."""
    with ExitStack() as stack:
        web = client(stack, env)
        last_ok = None
        down = None
        intervals = []
        ready = folder / 'ready'
        stop = folder / 'stop'
        stop_deadline = None
        while True:
            if stop_deadline is None and stop.exists():
                stop_deadline = monotonic() + 5
            try:
                healthy = web.get('/api/health', timeout=1).is_success
            except httpx.HTTPError:
                healthy = False
            stamp = monotonic()
            if stop_deadline is not None and stamp > stop_deadline:
                raise RuntimeError('HTTPS did not return within the final sampling window')
            if healthy:
                if down is not None:
                    intervals.append(stamp - down)
                    down = None
                if last_ok is None:
                    ready.touch()
                last_ok = stamp
            elif last_ok is not None and down is None:
                down = last_ok
            if stop_deadline is not None:
                if healthy:
                    (folder / 'seconds').write_text(f'{sum(intervals):.2f}', encoding='ascii')
                    return
                if stamp >= stop_deadline:
                    raise RuntimeError('HTTPS did not return within the final sampling window')
            sleep(0.25)


def main():
    action, path = sys.argv[1:]
    path = Path(path)
    env = read_env(DATA / 'clinic.env')
    if action == 'measure':
        measure(env, path)
        return
    if action == 'verify-migration-rollback':
        verify_migration_rollback(json.loads(path.read_text(encoding='utf-8'))['fixture']['drugs'])
        return
    with ExitStack() as stack:
        if action in ('seed', 'seed-upgrade'):
            fixture = {'password': secrets.token_urlsafe(24)}
            clients = accounts(stack, env, fixture, create=True)
            seed(clients, fixture)
            if action == 'seed-upgrade':
                # Only the upgrade matrix starts with a deliberately stale key.
                with psycopg.connect(owner_url()) as db:
                    db.execute("INSERT INTO drugs(name,name_key,strength_key) VALUES(%s,%s,'')",
                               (DRUG_NAME, OLD_KEY))
                    fixture['drugs'] = drug_catalog(db)
            before = snapshot(clients, fixture)
            assert_fixture(before, fixture)
            path.write_text(json.dumps({'fixture': fixture, 'before': before}), encoding='utf-8')
        elif action in ('compare', 'compare-upgraded'):
            data = json.loads(path.read_text(encoding='utf-8'))
            clients = accounts(stack, env, data['fixture'])
            if action == 'compare-upgraded':
                with psycopg.connect(owner_url()) as db:
                    verify_drug_keys(db, data['fixture']['drugs'], upgraded=True)
                found = request(clients['admin'], 'GET', '/api/drugs', params={'q': NEW_KEY})
                assert [row['name'] for row in found] == [DRUG_NAME]
            actual = snapshot(clients, data['fixture'])
            actual = json.loads(json.dumps(actual))
            for key, value in data['before'].items():
                assert actual[key] == value, f'S4b3 HTTPS comparison differs for {key}'
        else:
            raise ValueError(f'Unknown action: {action}')
    print(f'PASS: S4b3 {action} via HTTPS')


if __name__ == '__main__':
    main()
