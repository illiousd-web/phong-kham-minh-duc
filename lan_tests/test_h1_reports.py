"""H1 trên PostgreSQL thật: cùng kết quả với bản cũ, số câu SQL không tăng theo số lượt."""
import secrets

import pytest

from app import database
from tests.h1_cases import (check_reports_filter_in_sql_with_same_results, check_unpaid_matches_invoice,
                            check_refunds_and_waiver_match_reference)
from .conftest import db
from .test_v050_migration import create_db, drop_db


@pytest.fixture
def isolated_reports_db(monkeypatch):
    # Kỳ so toàn thời gian chỉ lấy các lượt giả lập do bài H1 tạo.
    name = 'h1_reports_' + secrets.token_hex(6)
    url = create_db(name)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(database, 'DATABASE_URL', url)
            patch.setattr(database, '_pool', None)
            try:
                database.migrate()
                with db(True) as c:
                    c.execute('INSERT INTO users(username,full_name,salt,password_hash) VALUES(?,?,?,?)',
                              ('h1_doctor', 'Bác sĩ H1 giả lập', '00', 'FAKE_ONLY'))
                yield db
            finally:
                if database._pool is not None:
                    database._pool.close()
    finally:
        drop_db(name)


def test_h1_reports_same_results_and_constant_queries(isolated_reports_db):
    check_reports_filter_in_sql_with_same_results(isolated_reports_db)
    check_unpaid_matches_invoice(isolated_reports_db)


def test_h1_refunds_waiver_and_timestamp_formats():
    check_refunds_and_waiver_match_reference(db)
