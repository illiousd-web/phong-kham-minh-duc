import pytest

from app import database, main
from app.drug_key_migration import migrate_drug_keys
from scripts import manage
from tests.drug_key_cases import check_catalog, rows
from tests.test_administrative import context


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    path = tmp_path / 'legacy.sqlite3'
    monkeypatch.setattr(database, 'DB', path)
    monkeypatch.setattr(main, 'DB', path)
    main.init_db()


def test_sqlite_catalog_upgrade_and_manual_resolution(catalog):
    def schema():
        with database.db() as c:
            return [tuple(row) for row in c.execute(
                'SELECT type,name,sql FROM sqlite_master ORDER BY type,name')]

    clients, ids = context()
    before = schema()
    check_catalog(database.db, clients, ids['doctor'], main.init_db)
    assert schema() == before


def test_sqlite_swaps_keys_atomically(catalog):
    with database.db(True) as c:
        c.execute("""INSERT INTO drugs(name,name_key,strength_key) VALUES
                  ('Thuốc A','thuoc b',''),('Thuốc B','thuoc a','')""")
        assert migrate_drug_keys(c)['changed'] == 2
        assert migrate_drug_keys(c)['changed'] == 0
    assert [(row['name'], row['name_key']) for row in rows(database.db)] == [
        ('Thuốc A', 'thuoc a'), ('Thuốc B', 'thuoc b')]


def test_manage_normalize_without_partial_rollback(catalog, monkeypatch, capsys):
    with database.db(True) as c:
        c.execute("INSERT INTO drugs(name,name_key,strength_key) VALUES('Thuốc A','key-cu','')")
    monkeypatch.setattr('sys.argv', ['manage', 'normalize-drug-keys'])
    manage.main()
    assert 'Đã chuẩn hóa 1 dòng' in capsys.readouterr().out
    manage.main()
    assert 'Đã chuẩn hóa 0 dòng' in capsys.readouterr().out
    monkeypatch.setattr('sys.argv', ['manage', 'rollback-drug-keys'])
    with pytest.raises(SystemExit) as error:
        manage.main()
    assert error.value.code == 2
    assert 'invalid choice' in capsys.readouterr().err
