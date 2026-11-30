"""K3a on a disposable SQLite database."""
from tests.ksk_k3a_cases import check_k3a_migration, check_operations
from tests.test_ksk_mau03 import mau03_clients as mau03_clients, sqlite_mau03 as sqlite_mau03


def test_ksk_k3a_sqlite(mau03_clients, sqlite_mau03, tmp_path):
    clients, ids, passwords = mau03_clients
    check_operations(clients, sqlite_mau03, ids['doctor'], ids['doctor2'], passwords['doctor2'], tmp_path)


def test_ksk_k3a_migration_sqlite(sqlite_mau03):
    with sqlite_mau03(True) as c:
        def names():
            return {row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        check_k3a_migration(c, names)
        assert c.execute('PRAGMA foreign_key_check').fetchall() == []
