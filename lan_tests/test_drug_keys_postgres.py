from app import database
from tests.drug_key_cases import check_catalog

from .conftest import IDS
from .test_ksk import isolated_ksk_database as isolated_ksk_database


def test_postgres_catalog_upgrade_and_manual_resolution(isolated_ksk_database, clients):
    def schema():
        with database.db() as c:
            return [row[0] for row in c.execute(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid='drugs'::regclass ORDER BY conname")]

    before = schema()
    check_catalog(database.db, clients, IDS['doctor'], database.migrate)
    assert schema() == before
