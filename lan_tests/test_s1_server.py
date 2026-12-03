from .conftest import db
from tests.s1_cases import check_allergy_states, check_pending_deductions


def test_s1_postgres_allergy_states(clients, visit):
    check_allergy_states(clients, db, visit)


def test_s1_postgres_pending_deductions(clients, visit):
    check_pending_deductions(clients, visit)
