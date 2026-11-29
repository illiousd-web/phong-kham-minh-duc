"""Migration 022: chỉ mục tăng tốc (rà soát 25/11/2026, H3 và H4).

- H3: visits(created_at) — lọc lượt khám theo ngày không phải quét toàn bảng.
- H4: payments(visit_id) — tính tổng thu của một lượt. PostgreSQL đã có sẵn
  idx_payments_visit trong schema.postgresql.sql nên chỉ thêm trên SQLite.
Chỉ thêm/bỏ chỉ mục, không đổi dòng dữ liệu nào. Quay lui an toàn bất cứ lúc nào.
"""

VERSION = 22


def owned_indexes(postgres):
    indexes = [('idx_visits_created_at', 'visits(created_at)')]
    if not postgres:
        indexes.append(('idx_payments_visit', 'payments(visit_id)'))
    return indexes


def migrate_indexes(c, postgres=False, *, down=False):
    applied = bool(c.execute(f'SELECT 1 FROM schema_migrations WHERE version={VERSION}').fetchone())
    if applied == (not down):
        return
    if not down and not c.execute('SELECT 1 FROM schema_migrations WHERE version=21').fetchone():
        return  # Áp sau 021, giữ thứ tự phiên bản liên tục.
    if down:
        if c.execute('SELECT 1 FROM schema_migrations WHERE version=23').fetchone():
            raise ValueError('Chưa quay lui migration 022: quay lui migration 023 (khám sức khỏe đoàn) trước.')
        for name, _ in owned_indexes(postgres):
            c.execute(f'DROP INDEX IF EXISTS {name}')
        c.execute(f'DELETE FROM schema_migrations WHERE version={VERSION}')
        return
    for name, target in owned_indexes(postgres):
        c.execute(f'CREATE INDEX IF NOT EXISTS {name} ON {target}')
    c.execute(f'INSERT INTO schema_migrations(version) VALUES({VERSION})')
