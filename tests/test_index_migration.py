"""Migration 022 (H3/H4): chỉ mục lọc lượt theo ngày và tổng thu theo lượt — SQLite."""
import sqlite3

import pytest

from app.index_migration import migrate_indexes
from app.s2b_migration import migrate_s2b
from app.stock_request_key_migration import migrate_stock_request_keys
from tests.test_s2b_migration import ROOT, legacy, old_snapshot, sqlite_schema


def plan(c, sql, args=()):
    return ' | '.join(row[-1] for row in c.execute('EXPLAIN QUERY PLAN ' + sql, args))


def test_sqlite_022_indexes_up_down_keep_data(tmp_path):
    with sqlite3.connect(tmp_path/'h3h4.db') as c:
        c.executescript((ROOT/'schema.sql').read_text())
        c.execute('CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY)')
        legacy(c)
        migrate_s2b(c)
        migrate_indexes(c)  # chưa có 021: không áp, giữ thứ tự phiên bản
        assert not c.execute('SELECT 1 FROM schema_migrations WHERE version=22').fetchone()
        migrate_stock_request_keys(c)
        before_schema, before = sqlite_schema(c), old_snapshot(c)
        by_day = "SELECT id FROM visits WHERE created_at>=? AND created_at<?"
        by_visit = 'SELECT COALESCE(SUM(amount),0) FROM payments WHERE visit_id=?'
        assert 'SCAN visits' in plan(c, by_day, ('2026-11-01', '2026-11-02'))
        assert 'SCAN payments' in plan(c, by_visit, (1,))

        migrate_indexes(c)
        migrate_indexes(c)
        assert c.execute('SELECT 1 FROM schema_migrations WHERE version=22').fetchone()
        assert 'idx_visits_created_at' in plan(c, by_day, ('2026-11-01', '2026-11-02'))
        assert 'idx_payments_visit' in plan(c, by_visit, (1,))
        # Bộ lọc kỳ thật của báo cáo (H1/H2) phải dùng được chỉ mục H3, không quét toàn bảng
        # (rà #77: bọc TRIM quanh cột làm mất chỉ mục).
        from app.stock import text_bounds
        bounds, bound_args = text_bounds('created_at', '2026-11-01', '2026-11-30')
        report_plan = plan(c, 'SELECT id FROM visits WHERE ' + bounds, bound_args)
        assert 'idx_visits_created_at' in report_plan and 'SCAN visits' not in report_plan, report_plan
        assert old_snapshot(c) == before  # không đổi dòng dữ liệu nào

        with pytest.raises(ValueError, match='quay lui migration 022'):
            migrate_stock_request_keys(c, down=True)
        migrate_indexes(c, down=True)
        migrate_indexes(c, down=True)
        assert sqlite_schema(c) == before_schema and old_snapshot(c) == before
        assert not c.execute('SELECT 1 FROM schema_migrations WHERE version=22').fetchone()
