"""S-3 công nợ trên cơ sở dữ liệu SQLite riêng cho từng bài."""
from contextlib import contextmanager
import sqlite3

import pytest

from app import database, main
from .s3_dues_cases import (
    test_s3_dues_lists_overdiscount_visit_without_blocking_other_visits as test_s3_dues_lists_overdiscount_visit_without_blocking_other_visits,
    test_s3_dues_matches_settlement as test_s3_dues_matches_settlement,
    test_s3_dues_query_count_is_constant as test_s3_dues_query_count_is_constant,
    test_s3_dues_still_forbidden_for_reception as test_s3_dues_still_forbidden_for_reception,
)
from .test_s2e_settlements import clients as clients


@pytest.fixture(autouse=True)
def s3_database(monkeypatch, tmp_path):
    path = tmp_path / 'dues.sqlite3'
    monkeypatch.setattr(main, 'DB', path)
    monkeypatch.setattr(database, 'DB', path)
    main.init_db()


@pytest.fixture
def database_queries(monkeypatch):
    @contextmanager
    def count():
        queries = []
        connect = sqlite3.connect

        def traced_connect(*args, **kwargs):
            connection = connect(*args, **kwargs)
            connection.set_trace_callback(queries.append)
            return connection

        with monkeypatch.context() as patch:
            patch.setattr(sqlite3, 'connect', traced_connect)
            yield queries

    return count
