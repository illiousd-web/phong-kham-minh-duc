"""Migration 022 (H3/H4) trên PostgreSQL thật: lên/xuống, giữ chỉ mục thanh toán có sẵn."""
import secrets

import psycopg
import pytest

from app.database import PGConnection, record_factory
from app.index_migration import migrate_indexes
from app.s2b_migration import migrate_s2b
from app.stock_request_key_migration import migrate_stock_request_keys
from tests.test_s2b_migration import legacy, old_snapshot
from .test_s2b_migration import ROOT, schema_snapshot
from .test_v050_migration import create_db, drop_db


def test_postgres_022_indexes_up_down_keep_existing_payment_index():
    name = 'h3h4_' + secrets.token_hex(5)
    url = create_db(name)
    try:
        with psycopg.connect(url, row_factory=record_factory) as raw:
            raw.execute((ROOT/'schema.postgresql.sql').read_text())
            c = PGConnection(raw)
            legacy(c)
            migrate_s2b(c, postgres=True)
            migrate_stock_request_keys(c, postgres=True)
            before, data = schema_snapshot(raw), old_snapshot(c)
            index = "SELECT indexdef FROM pg_indexes WHERE indexname=%s"
            assert raw.execute(index, ('idx_payments_visit',)).fetchone()
            migrate_indexes(c, postgres=True)
            migrate_indexes(c, postgres=True)
            assert 'created_at' in raw.execute(index, ('idx_visits_created_at',)).fetchone()['indexdef']
            assert old_snapshot(c) == data
            with pytest.raises(ValueError, match='quay lui migration 022'):
                migrate_stock_request_keys(c, postgres=True, down=True)
            migrate_indexes(c, postgres=True, down=True)
            migrate_indexes(c, postgres=True, down=True)
            assert schema_snapshot(raw) == before and old_snapshot(c) == data
            assert raw.execute(index, ('idx_payments_visit',)).fetchone(), 'chỉ mục có sẵn của schema phải còn'
    finally:
        drop_db(name)
