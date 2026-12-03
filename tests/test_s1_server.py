from app.main import db
from tests.s1_cases import check_allergy_states, check_pending_deductions
from tests.test_m0 import RoleClient
from tests.test_workflows import prepare_visit


def test_s1_sqlite_allergy_states():
    _, vid = prepare_visit()
    check_allergy_states({'doctor': RoleClient('bs_noi'), 'reception': RoleClient('letan')}, db, vid)


def test_s1_sqlite_pending_deductions():
    _, vid = prepare_visit()
    clients = {role: RoleClient(name) for role, name in (
        ('doctor', 'bs_noi'), ('manager', 'quanly'), ('pharmacy', 'duoc'), ('cashier', 'thungan'))}
    check_pending_deductions(clients, vid)
