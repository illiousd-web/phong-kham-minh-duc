"""Exercise the shared Windows fixture against a freshly migrated PostgreSQL database."""
import json
from pathlib import Path
import runpy

from app import database
from app.drug_key_migration import health
from scripts import install_health

from .test_ksk import isolated_ksk_database as isolated_ksk_database


def test_only_upgrade_seed_inserts_legacy_drug_key(isolated_ksk_database, tmp_path, monkeypatch):
    probe = Path(__file__).resolve().parents[1] / '.github/scripts/windows_upgrade_data.py'
    main = runpy.run_path(str(probe))['main']
    scope = main.__globals__
    monkeypatch.setitem(scope, 'read_env', lambda path: {})
    # This test isolates the fixture's catalog SQL from the shared HTTPS scenario.
    monkeypatch.setitem(scope, 'accounts', lambda *args, **kwargs: {})
    monkeypatch.setitem(scope, 'seed', lambda clients, fixture: fixture.update(visits=[123]))
    monkeypatch.setitem(scope, 'snapshot', lambda clients, fixture: {'visits': fixture['visits']})
    monkeypatch.setitem(scope, 'assert_fixture', lambda *args: None)
    monkeypatch.setitem(scope, 'owner_url', lambda: database.DATABASE_URL)

    def seed(action):
        output = tmp_path / f'{action}.json'
        monkeypatch.setattr('sys.argv', [str(probe), action, str(output)])
        main()
        state = json.loads(output.read_text(encoding='utf-8'))
        assert state['before'] == {'visits': [123]}
        return state['fixture']

    def catalog_health():
        with database.db() as c:
            facts = {'drug_keys': health(c)}
        row, = [row for row in install_health.evaluate(facts) if row['muc'] == 'Khóa danh mục thuốc']
        return row['dat'], facts['drug_keys']

    # The disk-pressure job calls "seed" after installing the current EXE.
    disk_fixture = seed('seed')
    passed, counts = catalog_health()
    assert (passed, counts) == (True, {'duplicate_groups': 0, 'stale_rows': 0})
    assert 'drugs' not in disk_fixture

    # The upgrade matrix intentionally seeds an old lookup key before migration.
    upgraded_fixture = seed('seed-upgrade')
    original, = upgraded_fixture['drugs']
    assert original['name_key'] == scope['OLD_KEY']
    assert catalog_health() == (False, {'duplicate_groups': 0, 'stale_rows': 1})
    database.migrate()
    assert catalog_health() == (True, {'duplicate_groups': 0, 'stale_rows': 0})
    with database.db() as c:
        restored = dict(c.execute('SELECT * FROM drugs WHERE id=?', (original['id'],)).fetchone())
    assert restored == dict(original, name_key=scope['NEW_KEY'])
