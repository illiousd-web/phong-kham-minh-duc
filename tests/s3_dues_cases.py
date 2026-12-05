"""Cùng bộ dữ liệu công nợ giả lập cho SQLite và PostgreSQL."""
from app import database, main
from tests.test_s2e_settlements import checked, payment


def seed_dues_visits(clients, amounts):
    doctor = checked(clients['reception'].get('/api/staff'))[0]['id']
    reception = checked(clients['reception'].get('/api/me'))['id']
    stamp = main.NOW()
    ids = []
    with database.db(True) as c:
        c.execute('INSERT INTO patients(full_name,sex,created_at) VALUES(?,?,?)',
                  ('Bệnh nhân công nợ giả lập', 'Nữ', stamp))
        patient = c.execute('SELECT last_insert_rowid()').fetchone()[0]
        for amount in amounts:
            c.execute('INSERT INTO visits(patient_id,doctor_id,created_by,created_at) VALUES(?,?,?,?)',
                      (patient, doctor, reception, stamp))
            vid = c.execute('SELECT last_insert_rowid()').fetchone()[0]
            c.execute('INSERT INTO charges(visit_id,label,amount,created_at) VALUES(?,?,?,?)',
                      (vid, 'Phí khám giả lập', amount, stamp))
            ids.append(vid)
    return ids


def approve_discount(clients, visit_id, amount):
    request = checked(clients['cashier'].post('/api/adjustments', json={
        'visit_id': visit_id, 'kind': 'discount', 'amount': amount,
        'reason': 'Giảm phí giả lập sau khi thu đủ',
    }), 201)
    result = checked(clients['manager'].post(f"/api/adjustments/{request['id']}/review", json={'approve': True}))
    assert result['status'] == 'approved'


def test_s3_dues_matches_settlement(clients):
    unpaid, partial, paid, discounted, unpriced, cancelled = seed_dues_visits(clients, [100_000] * 4 + [None, 100_000])
    cashier, manager = clients['cashier'], clients['manager']
    for visit_id, amount in [(partial, 40_000), (paid, 100_000), (discounted, 100_000), (cancelled, 100_000)]:
        checked(cashier.post('/api/payments', json=payment(visit_id, amount)), 201)
    approve_discount(clients, discounted, 25_000)
    with database.db(True) as c:
        c.execute('UPDATE visits SET created_at=? WHERE id=?', ('2020-01-01T00:00:00+00:00', discounted))
    result = checked(manager.post(f'/api/visits/{cancelled}/cancel', json={'reason': 'Hủy lượt giả lập'}))
    assert result['status'] == 'cancelled'

    expected = {unpaid: (100_000, 0), partial: (60_000, 0), paid: (0, 0),
                discounted: (0, 25_000), unpriced: (None, 0), cancelled: (0, 100_000)}
    dues = {row['visit_id']: row for row in checked(manager.get('/api/dues'))}
    assert set(dues) == set(expected)
    for visit_id, amounts in expected.items():
        settlement = checked(manager.get(f'/api/visits/{visit_id}/settlement'))['billing']
        assert (dues[visit_id]['due'], dues[visit_id]['refund_due']) == amounts
        for field in ('due', 'refund_due', 'charged', 'paid', 'unpriced_count'):
            assert dues[visit_id][field] == settlement[field], (visit_id, field)


def test_s3_dues_query_count_is_constant(clients, database_queries):
    def fetch_dues(count):
        with database_queries() as queries:
            response = clients['manager'].get('/api/dues')
        assert len(checked(response)) == count
        assert queries
        assert sum('pending_close AS' in query for query in queries) == 1
        return len(queries)

    seed_dues_visits(clients, [100_000] * 5)
    five = fetch_dues(5)
    seed_dues_visits(clients, [100_000] * 45)
    fifty = fetch_dues(50)
    print(f'/api/dues: 5 lượt = {five} truy vấn, 50 lượt = {fifty} truy vấn')
    assert five == fifty


def test_s3_dues_still_forbidden_for_reception(clients):
    checked(clients['reception'].get('/api/dues'), 403, 'Không có quyền thực hiện chức năng')
