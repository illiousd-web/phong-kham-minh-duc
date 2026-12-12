from secrets import token_hex

import psycopg

from app import database
from app.drug_key_migration import health, migrate_drug_keys
from .test_v050_migration import create_db, drop_db


def test_postgres_drug_key_upgrade_and_restore(monkeypatch):
    name = 'drug_keys_' + token_hex(5)
    url = create_db(name)
    try:
        monkeypatch.setattr(database, 'DATABASE_URL', url)
        database.migrate()
        with psycopg.connect(url) as raw:
            raw.execute("""INSERT INTO drugs(name,name_key,strength,strength_key)
                           VALUES (%s,%s,'50 mg','50 mg'),('Thuốc B','key1','',''),('Thuốc B','key2','','')""",
                        ('Thuốc\u00a0A\u200bB', 'thuoc\u00a0a\u200bb'))
            before = raw.execute('SELECT * FROM drugs ORDER BY id').fetchall()
        database.migrate()
        database.migrate()
        with psycopg.connect(url) as raw:
            assert health(raw) == {'changed': 1, 'conflicts': [(2, 'Thuốc B'), (3, 'Thuốc B')]}
            assert raw.execute("SELECT id FROM drugs WHERE name_key='thuoc ab'").fetchall() == [(1,)]
            assert raw.execute("SELECT count(*) FROM audit_log WHERE event='drug_keys_normalized'").fetchone() == (1,)
        with psycopg.connect(url, row_factory=database.record_factory) as raw:
            migrate_drug_keys(database.PGConnection(raw), down=True)
        with psycopg.connect(url) as raw:
            assert raw.execute('SELECT * FROM drugs ORDER BY id').fetchall() == before
    finally:
        drop_db(name)
