"""Tách số lượt nền khỏi các lượt do bài kiểm thử tạo."""
from app.charge_queries import CASHIER_WAITING, DUES_CTES
from app.database import db


def cashier_background_count(created_ids):
    placeholders = ','.join('?' for _ in created_ids)
    with db() as c:
        return c.execute(
            DUES_CTES + f' SELECT COUNT(*) FROM t WHERE t.id NOT IN ({placeholders}) AND ' + CASHIER_WAITING,
            tuple(created_ids),
        ).fetchone()[0]
