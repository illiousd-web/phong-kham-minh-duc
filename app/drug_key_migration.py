"""Drug key normalization. Call inside the catalog write transaction."""
from collections import defaultdict
from datetime import datetime, timezone
import json
from uuid import uuid4

from .m6 import _fold_python as fold

APPLIED = 'drug_keys_normalized'
BACKUP = 'drug_keys_backup'
ACTIVE = "review_status <> 'inactive' AND merged_into IS NULL"
KEYS = ('name_key', 'strength_key', 'ingredient_key', 'brand_key')
FIELDS = ('name', 'strength', 'ingredient', 'brand_name')
ROWS = f"SELECT id,{','.join(FIELDS + KEYS)},({ACTIVE}) AS active FROM drugs"
# fold treats this control character as whitespace, so it cannot occur in a
# canonical key. The ID makes retired rows distinct under the existing UNIQUE.
SEPARATOR = '\x1f'


def active_groups(c):
    groups = defaultdict(list)
    for row in c.execute(f'SELECT id,name,strength FROM drugs WHERE {ACTIVE}'):
        groups[(fold(row[1]), fold(row[2]))].append(row[0])
    return groups


def retired_key(key, did, occupied):
    name, strength = key
    if key in occupied:
        name += SEPARATOR + str(did)
        while (name, strength) in occupied:
            name += SEPARATOR
    return name, strength


def catalog_keys(c, *, active_only=False):
    where = f' WHERE {ACTIVE}' if active_only else ''
    rows = c.execute(ROWS + where + ' ORDER BY id').fetchall()
    old = {row[0]: tuple(row[i] for i in range(5, 9)) for row in rows}
    new = {row[0]: tuple(fold(row[i]) for i in range(1, 5)) for row in rows}
    active = [row[0] for row in rows if row[9]]
    groups = defaultdict(list)
    for did in active:
        groups[new[did][:2]].append(did)
    return old, new, active, groups


def key_health(old, new, groups):
    stale = [ids for ids in groups.values() if any(old[did] != new[did] for did in ids)]
    return {
        'duplicate_groups': sum(len(ids) > 1 for ids in stale),
        'stale_rows': sum(len(ids) == 1 for ids in stale),
    }


def plan(c):
    old, new, active, groups = catalog_keys(c)
    blocked = {did for ids in groups.values() if len(ids) > 1 for did in ids}
    # A physically occupied key of an unresolved active row must stay put.
    pending = list(blocked)
    while pending:
        owner = pending.pop()
        for did in groups.get(old[owner][:2], ()):
            if did not in blocked:
                blocked.add(did)
                pending.append(did)
    targets = {did: old[did] if did in blocked else new[did] for did in active}
    occupied = {keys[:2] for keys in targets.values()}
    for did, keys in new.items():
        if did not in targets:
            key = retired_key(keys[:2], did, occupied)
            targets[did] = (*key, *keys[2:])
            occupied.add(key)
    changes = {did: (old[did], keys) for did, keys in targets.items() if keys != old[did]}
    return changes, {**key_health(targets, new, groups), 'skipped': len(blocked)}


def audit(c, event, details, did=None):
    c.execute('INSERT INTO audit_log(event,object_type,object_id,details,created_at) VALUES(?,?,?,?,?)',
              (event, 'drug', did, json.dumps(details, ensure_ascii=False), datetime.now(timezone.utc).isoformat()))


def apply_keys(c, changes, counts):
    run = uuid4().hex
    for did, (old, new) in changes.items():
        audit(c, BACKUP, {'run': run, 'old': old, 'new': new}, did)
    # Stage keys before updating the real ones, including swaps.
    c.executemany('UPDATE drugs SET name_key=? WHERE id=?', [(run + str(did), did) for did in changes])
    c.executemany('UPDATE drugs SET name_key=?,strength_key=?,ingredient_key=?,brand_key=? WHERE id=?',
                  [(*new, did) for did, (_, new) in changes.items()])
    audit(c, APPLIED, {'run': run, 'changed': len(changes), **counts})


def migrate_drug_keys(c, *, upgrade=False):
    row = c.execute('SELECT details FROM audit_log WHERE event=? ORDER BY id DESC LIMIT 1', (APPLIED,)).fetchone()
    previous = json.loads(row[0]) if row else {}
    if upgrade and previous.get('active_keys_only'):
        return
    changes, counts = plan(c)
    if changes or (counts['skipped'] and any(previous.get(key) != count for key, count in counts.items())):
        apply_keys(c, changes, {**counts, 'active_keys_only': True})
    return {'changed': len(changes), **counts}


def health(c):
    old, new, _, groups = catalog_keys(c, active_only=True)
    return key_health(old, new, groups)


def lookup_drug(c, groups, key):
    """Return a catalog row or the reason a canonical key is unsafe to use."""
    ids = groups.get(key, ())
    if len(ids) > 1:
        return None, 'trùng khóa thuốc, cần quản trị gộp thuốc rồi chạy normalize-drug-keys'
    row = c.execute('SELECT * FROM drugs WHERE name_key=? AND strength_key=?', key).fetchone()
    if ids and (row is None or row['id'] != ids[0]):
        return None, 'khóa thuốc chưa chuẩn hóa, cần chạy normalize-drug-keys'
    if not ids and row and (fold(row['name']), fold(row['strength'])) != key:
        return None, 'khóa thuốc chưa chuẩn hóa, cần chạy normalize-drug-keys'
    return row, None


def review_keys(c, did, values, *, active):
    """Allocate the requested keys without taking a canonical key from live drugs."""
    from fastapi import HTTPException

    keys = tuple(fold(values[field]) for field in FIELDS)
    key = keys[:2]
    old, new, active_ids, groups = catalog_keys(c)
    occupied = {stored[:2] for owner, stored in old.items() if owner != did}
    reserved = {pair for pair, ids in groups.items() if any(owner != did for owner in ids)}
    if not active:
        return (*retired_key(key, did, occupied), *keys[2:])
    if key in reserved:
        raise HTTPException(409, 'Tên và hàm lượng đã có; dùng chức năng gộp')
    for owner, stored in old.items():
        if owner == did or stored[:2] != key:
            continue
        if owner in active_ids:
            raise HTTPException(409, 'Khóa thuốc đang được dùng; chạy normalize-drug-keys rồi thử lại')
        canonical = new[owner]
        replacement = (*retired_key(canonical[:2], owner, occupied | {key}), *canonical[2:])
        apply_keys(c, {owner: (stored, replacement)}, {'skipped': 0})
        break
    return keys
