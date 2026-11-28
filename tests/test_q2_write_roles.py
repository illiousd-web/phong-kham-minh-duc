"""Q2 trên SQLite: quyền bị thu hồi trước giao dịch ghi thì không ghi được."""
import pytest
from fastapi.testclient import TestClient

from app.main import app, db
from tests.q2_cases import (
    CATALOG_WRITE_CASES,
    STOCK_WRITE_CASES,
    VISIT_WRITE_CASES,
    check_account_write_after_restriction,
    check_controlled_prescription_approval_after_role_removed,
    check_controlled_receipt_after_role_removed,
    check_dispense_after_role_removed,
    check_excel_confirm_after_role_removed,
    check_login_after_password_reset,
    check_order_write_after_revocation,
    check_catalog_write_after_role_removed,
    check_stock_write_after_role_removed,
    check_visit_write_after_role_removed,
    check_manager_review_after_session_invalid,
    check_write_after_session_revoked,
    check_write_rechecks_current_roles,
)
from tests.test_m0 import RoleClient


@pytest.fixture
def q2_context():
    names = {'admin': 'quantri', 'reception': 'letan', 'cashier': 'thungan',
             'doctor': 'bs_noi', 'manager': 'quanly'}
    clients = {key: RoleClient(value) for key, value in names.items()}
    doctor_id = next(x['id'] for x in clients['reception'].get('/api/staff').json() if x['username'] == 'bs_noi')
    anon = TestClient(app)
    try:
        yield clients, anon, doctor_id, 1
    finally:
        anon.close()


def test_q2_payment_settlement_waiver_reopen_and_account_recheck_roles_at_write(q2_context):
    clients, anon, doctor_id, service_id = q2_context
    check_write_rechecks_current_roles(clients, anon, db, doctor_id, service_id)


@pytest.mark.parametrize('operation', ['create', 'reset-password'])
@pytest.mark.parametrize('restriction', ['role', 'locked'])
def test_q2_account_write_after_admin_restricted(q2_context, operation, restriction):
    clients, anon, _, _ = q2_context
    check_account_write_after_restriction(clients['admin'], anon, db, operation, restriction)


@pytest.mark.parametrize('revocation', ['logout', 'password-reset'])
def test_q2_payment_after_session_revoked(q2_context, revocation):
    clients, anon, doctor_id, service_id = q2_context
    check_write_after_session_revoked(clients, anon, db, doctor_id, service_id, revocation)


@pytest.mark.parametrize('operation', VISIT_WRITE_CASES)
def test_q2_visit_write_after_role_removed(q2_context, operation):
    clients, anon, doctor_id, service_id = q2_context
    check_visit_write_after_role_removed(clients, anon, db, doctor_id, service_id, operation)


@pytest.mark.parametrize('operation', CATALOG_WRITE_CASES)
def test_q2_catalog_write_after_role_removed(q2_context, operation):
    clients, anon, _, _ = q2_context
    check_catalog_write_after_role_removed(clients['admin'], anon, db, operation)


@pytest.mark.parametrize('operation', STOCK_WRITE_CASES)
def test_q2_stock_write_after_role_removed(q2_context, operation):
    clients, anon, _, _ = q2_context
    check_stock_write_after_role_removed(clients['admin'], anon, db, operation)


@pytest.mark.parametrize('revocation', ['deleted', 'expired'])
def test_q2_manager_review_after_session_invalid(q2_context, revocation):
    clients, anon, doctor_id, service_id = q2_context
    check_manager_review_after_session_invalid(clients, anon, db, doctor_id, service_id, revocation)


@pytest.mark.parametrize('operation', ['cancel-review', 'authorize'])
def test_q2_second_order_write_after_revocation(q2_context, operation):
    clients, anon, doctor_id, service_id = q2_context
    check_order_write_after_revocation(clients, anon, db, doctor_id, service_id, operation)


def test_q2_second_excel_confirm_after_role_removed(q2_context):
    clients, anon, _, _ = q2_context
    check_excel_confirm_after_role_removed(clients['admin'], anon, db)


@pytest.mark.parametrize('controlled', [False, True], ids=['regular', 'controlled'])
def test_q2_second_dispense_after_role_removed(q2_context, controlled):
    clients, anon, doctor_id, service_id = q2_context
    check_dispense_after_role_removed(clients, anon, db, doctor_id, service_id, controlled)


@pytest.mark.parametrize('operation', ['create', 'review'])
def test_q2_second_controlled_receipt_after_role_removed(q2_context, operation):
    clients, anon, _, _ = q2_context
    check_controlled_receipt_after_role_removed(clients['admin'], anon, db, operation)


def test_q2_second_controlled_prescription_approval_after_role_removed(q2_context):
    clients, anon, doctor_id, service_id = q2_context
    check_controlled_prescription_approval_after_role_removed(clients, anon, db, doctor_id, service_id)


def test_q2_second_login_after_password_reset(q2_context):
    clients, anon, _, _ = q2_context
    check_login_after_password_reset(clients['admin'], anon, db)
