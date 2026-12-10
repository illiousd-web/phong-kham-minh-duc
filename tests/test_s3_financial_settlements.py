"""Lượt cần kiểm tra trên màn Kết thúc tài chính."""
from app import database
from .s3_dues_cases import OVERDISCOUNT_REASON, overdiscount_visit, seed_dues_visits
from .test_s2e_settlements import checked, clients as clients
from .test_s3_dues import s3_database as s3_database


def test_financial_settlement_list_reports_review_without_offering_closure(clients):
    flagged, normal = seed_dues_visits(clients, [100_000, 100_000])
    overdiscount_visit(clients, flagged)
    with database.db(True) as c:
        c.execute("UPDATE visits SET status='completed' WHERE id IN (?,?)", (flagged, normal))

    manager, admin, cashier = (clients[role] for role in ('manager', 'admin', 'cashier'))
    items = checked(manager.get('/api/financial-settlements'))['items']
    assert checked(admin.get('/api/financial-settlements'))['items'] == items
    assert [row['visit_id'] for row in items] == [normal, flagged]
    assert [(row['needs_review'], row['review_reason']) for row in items] == [
        (False, None), (True, OVERDISCOUNT_REASON),
    ]
    checked(admin.get(f'/api/visits/{flagged}/settlement'), 409, OVERDISCOUNT_REASON)
    checked(cashier.post(f'/api/visits/{flagged}/settle'), 409, OVERDISCOUNT_REASON)
    checked(admin.post(f'/api/visits/{flagged}/settlement-waiver', json={
        'reason': 'Miễn thu giả lập để kiểm tra chặn quyết toán',
    }), 409, OVERDISCOUNT_REASON)
    assert checked(admin.get('/api/financial-settlements?closed=true'))['items'] == []
