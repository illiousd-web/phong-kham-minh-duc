"""Migration 025: theo dõi vắng và bàn giao kết quả theo người."""

VERSION = 25
TABLES = ('ksk_absences', 'ksk_deliveries')


def migrate_k3a(c, *, down=False):
    applied = c.execute('SELECT 1 FROM schema_migrations WHERE version=?', (VERSION,)).fetchone()
    if bool(applied) == (not down):
        return
    if down:
        if (any(c.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone() for table in TABLES)
                or c.execute("SELECT 1 FROM audit_log WHERE event IN ('ksk_absent','ksk_absence_cleared') LIMIT 1").fetchone()):
            raise ValueError('Không thể quay lui migration 025 khi đã ghi nhận vắng hoặc trả kết quả.')
        if c.execute('SELECT 1 FROM schema_migrations WHERE version=26').fetchone():
            raise ValueError('Chưa quay lui migration 025: quay lui migration 026 (quyết toán KSK) trước.')
        for table in reversed(TABLES):
            c.execute(f'DROP TABLE {table}')
        c.execute('DELETE FROM schema_migrations WHERE version=?', (VERSION,))
        return
    if not c.execute('SELECT 1 FROM schema_migrations WHERE version=24').fetchone():
        return
    c.execute("""CREATE TABLE ksk_absences (
        member_id BIGINT PRIMARY KEY REFERENCES ksk_members(id) ON DELETE CASCADE,
        active INTEGER NOT NULL CHECK(active IN (0,1)),
        reason TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by INTEGER NOT NULL REFERENCES users(id))""")
    c.execute("""CREATE TABLE ksk_deliveries (
        member_id BIGINT PRIMARY KEY REFERENCES ksk_m03_records(member_id),
        returned_on TEXT NOT NULL,
        method TEXT NOT NULL CHECK(method IN ('direct','company','other')),
        recipient TEXT NOT NULL, notes TEXT NOT NULL,
        recorded_at TEXT NOT NULL, recorded_by INTEGER NOT NULL REFERENCES users(id))""")
    c.execute('INSERT INTO schema_migrations(version) VALUES(?)', (VERSION,))
