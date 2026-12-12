"""One-time drug catalog data migration. Caller owns the write transaction."""
from collections import Counter
from datetime import datetime, timezone
import json
from uuid import uuid4

from .m6 import _fold_python as fold

APPLIED = 'drug_keys_normalized'
REVERTED = 'drug_keys_restored'
BACKUP = 'drug_keys_backup'
LATEST = """SELECT event,details FROM audit_log
            WHERE event IN ('drug_keys_normalized','drug_keys_restored') ORDER BY id DESC LIMIT 1"""
ROWS = """SELECT id,name,strength,ingredient,brand_name,name_key,strength_key,ingredient_key,brand_key
          FROM drugs ORDER BY id"""


def last_run(c):
    row = c.execute(LATEST).fetchone()
    return json.loads(row[1]) if row and row[0] == APPLIED else None


def plan(c):
    rows = c.execute(ROWS).fetchall()
    old = {row[0]: tuple(row[i] for i in range(5, 9)) for row in rows}
    new = {row[0]: tuple(fold(row[i]) for i in range(1, 5)) for row in rows}
    counts = Counter(keys[:2] for keys in new.values())
    blocked = {did for did, keys in new.items() if counts[keys[:2]] > 1}
    # A skipped row keeps its old unique key. Propagate that reservation to
    # any other row targeting it, including chains of manually edited keys.
    targets = {keys[:2]: did for did, keys in new.items() if did not in blocked}
    pending = list(blocked)
    while pending:
        owner = pending.pop()
        other = targets.get(old[owner][:2])
        if other is not None and other not in blocked:
            blocked.add(other)
            pending.append(other)
    changes = {did: (old[did], keys) for did, keys in new.items()
               if did not in blocked and old[did] != keys}
    conflicts = [(row[0], row[1]) for row in rows if row[0] in blocked]
    return changes, conflicts


def audit(c, event, details, did=None):
    c.execute('INSERT INTO audit_log(event,object_type,object_id,details,created_at) VALUES(?,?,?,?,?)',
              (event, 'drug', did, json.dumps(details, ensure_ascii=False), datetime.now(timezone.utc).isoformat()))


def write_keys(c, updates):
    # Stage unique keys so a swap does not violate UNIQUE(name_key,strength_key).
    prefix = uuid4().hex
    c.executemany('UPDATE drugs SET name_key=? WHERE id=?', [(prefix + str(did), did) for did in updates])
    c.executemany('UPDATE drugs SET name_key=?,strength_key=?,ingredient_key=?,brand_key=? WHERE id=?',
                  [(*keys, did) for did, keys in updates.items()])


def migrate_drug_keys(c, *, down=False):
    previous = last_run(c)
    if down:
        if not previous:
            return
        restore = {}
        for row in c.execute('SELECT object_id,details FROM audit_log WHERE event=?', (BACKUP,)).fetchall():
            entry = json.loads(row[1])
            if entry['run'] != previous['run']:
                continue
            did = row[0]
            current = c.execute('SELECT name_key,strength_key,ingredient_key,brand_key FROM drugs WHERE id=?',
                                (did,)).fetchone()
            if not current or [current[i] for i in range(4)] != entry['new']:
                raise ValueError(f'Thuốc #{did} đã thay đổi sau chuẩn hóa, cần kiểm tra trước khi quay lui.')
            restore[did] = entry['old']
        if len(restore) != previous['changed']:
            raise ValueError('Thiếu bản sao khóa thuốc, không thể quay lui.')
        for did, keys in restore.items():
            owner = c.execute('SELECT id FROM drugs WHERE name_key=? AND strength_key=?', keys[:2]).fetchone()
            if owner and owner[0] not in restore:
                raise ValueError(f'Khóa cũ của thuốc #{did} đã được dùng, cần xử lý tay.')
        write_keys(c, restore)
        audit(c, REVERTED, {'run': previous['run'], 'restored': len(restore)})
        return
    if previous or not c.execute('SELECT 1 FROM drugs LIMIT 1').fetchone():
        return
    changes, conflicts = plan(c)
    run = uuid4().hex
    for did, (old, new) in changes.items():
        audit(c, BACKUP, {'run': run, 'old': old, 'new': new}, did)
    write_keys(c, {did: new for did, (_, new) in changes.items()})
    audit(c, APPLIED, {'run': run, 'changed': len(changes), 'skipped': len(conflicts),
                       'ids': [did for did, _ in conflicts]})


def reserved_keys(c):
    """Prevent another insert under a normalized key awaiting manual review."""
    run = last_run(c)
    if not run or not run['skipped']:
        return set()
    _, conflicts = plan(c)
    ids = {did for did, _ in conflicts}
    return {(fold(row[1]), fold(row[2])) for row in c.execute('SELECT id,name,strength FROM drugs')
            if row[0] in ids}


def health(c):
    run = last_run(c)
    _, conflicts = plan(c)
    return {'changed': run['changed'] if run else 0, 'conflicts': conflicts}
