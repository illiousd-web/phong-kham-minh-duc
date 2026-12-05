"""S-3 công nợ trên cơ sở dữ liệu PostgreSQL riêng cho từng bài."""
from contextlib import contextmanager

import psycopg
import pytest

from tests.s3_dues_cases import (
    test_s3_dues_lists_overdiscount_visit_without_blocking_other_visits as test_s3_dues_lists_overdiscount_visit_without_blocking_other_visits,
    test_s3_dues_matches_settlement as test_s3_dues_matches_settlement,
    test_s3_dues_query_count_is_constant as test_s3_dues_query_count_is_constant,
    test_s3_dues_still_forbidden_for_reception as test_s3_dues_still_forbidden_for_reception,
)
from . import test_ksk


@pytest.fixture(autouse=True)
def s3_database():
    yield from test_ksk.isolated_ksk_database.__wrapped__()


@pytest.fixture
def database_queries(monkeypatch):
    @contextmanager
    def count():
        queries = []
        execute = psycopg.Cursor.execute

        def traced_execute(cursor, statement, *args, **kwargs):
            queries.append(str(statement))
            return execute(cursor, statement, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(psycopg.Cursor, 'execute', traced_execute)
            yield queries

    return count
