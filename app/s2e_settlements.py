"""Cashier and administrator actions for financial closure."""
from datetime import datetime

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .domain import invoice, invoice_review_reason
from .financial_state import ensure_financial_open
from .labels import VN_TZ
from .self_review import require_current_roles


class SettlementReason(BaseModel):
    reason: str = Field(max_length=500)


def is_legacy_completed(c, visit_id):
    return c.execute('SELECT 1 FROM legacy_completed_visits WHERE visit_id=?', (visit_id,)).fetchone() is not None


def financial_status(c, visit_id):
    row = c.execute('''SELECT id,kind,created_at,waived_amount FROM active_visit_settlements
        WHERE visit_id=?''', (visit_id,)).fetchone()
    return dict(row) if row else None


def pending_requests(c, visit_id):
    # db(True) serializes these reads with all financial proposal writes.
    rows = [dict(row) for row in c.execute("""SELECT a.kind, a.amount, u.full_name, a.proposed_at AS created_at
        FROM adjustments a JOIN users u ON u.id=a.proposed_by
        WHERE a.visit_id=? AND a.status='pending' AND a.kind IN ('discount','refund')""", (visit_id,))]
    rows += [dict(row) for row in c.execute("""SELECT 'price' AS kind, r.new_amount AS amount,
        u.full_name, r.proposed_at AS created_at FROM manual_price_requests r
        JOIN charges ch ON ch.id=r.charge_id JOIN users u ON u.id=r.proposed_by
        WHERE ch.visit_id=? AND r.status='pending'""", (visit_id,))]
    rows += [dict(row) for row in c.execute("""SELECT 'return' AS kind,
        COALESCE((SELECT SUM(ri.quantity * di.unit_price) FROM medication_return_items ri
        JOIN dispensation_items di ON di.id=ri.dispensation_item_id WHERE ri.return_id=r.id), 0) AS amount,
        u.full_name, r.created_at FROM medication_returns r
        JOIN dispensations d ON d.id=r.dispensation_id JOIN users u ON u.id=r.requested_by
        WHERE d.visit_id=? AND r.status='pending'""", (visit_id,))]
    return rows


def pending_message(rows):
    labels = {'discount': 'giảm phí', 'refund': 'hoàn tiền', 'price': 'sửa giá', 'return': 'trả thuốc'}
    details = []
    for row in rows:
        stamp = str(row['created_at'])
        try:
            parsed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(VN_TZ)
            stamp = parsed.strftime('%d/%m/%Y %H:%M')
        except ValueError:
            pass
        amount = f"{row['amount']:,}".replace(',', '.')
        details.append(f"{labels[row['kind']]} {amount} đ ({row['full_name']}, {stamp})")
    return f"Chưa kết thúc được: còn {len(rows)} đề nghị " + '; '.join(details) + ' chờ duyệt.'


def close_visit(c, visit_id, user, audit, now, reason=None):
    visit = c.execute('SELECT status FROM visits WHERE id=?', (visit_id,)).fetchone()
    if not visit:
        raise HTTPException(404, 'Không tìm thấy lượt khám')
    ensure_financial_open(c, visit_id)
    if visit['status'] != 'completed':
        raise HTTPException(409, 'Bác sĩ chưa khóa phiếu')
    if is_legacy_completed(c, visit_id):
        raise HTTPException(409, 'Lượt cũ không cần kết thúc tài chính')
    pending = pending_requests(c, visit_id)
    if pending:
        raise HTTPException(409, pending_message(pending))
    bill = invoice(c, visit_id)
    if bill['unpriced_count']:
        raise HTTPException(409, 'Còn khoản chưa có giá')
    if bill['refund_due']:
        amount = f"{bill['refund_due']:,}".replace(',', '.')
        raise HTTPException(409, f'Còn phải hoàn {amount} đồng')
    if reason is None and bill['due']:
        amount = f"{bill['due']:,}".replace(',', '.')
        raise HTTPException(409, f'Còn phải thu {amount} đồng')
    if reason is not None and bill['due'] == 0:
        raise HTTPException(409, 'Lượt khám đã thu đủ, không có khoản để miễn thu. Dùng Kết thúc thường.')
    if reason is not None and c.execute('SELECT 1 FROM payments WHERE visit_id=? AND created_by=?',
                                       (visit_id, user['id'])).fetchone():
        raise HTTPException(403, 'Người đã thu tiền lượt này không được duyệt miễn thu')

    previous = c.execute('SELECT id FROM visit_settlements WHERE visit_id=? ORDER BY id DESC LIMIT 1',
                         (visit_id,)).fetchone()
    kind = 'du_thu' if reason is None else 'mien_thu'
    waived = bill['due'] if reason is not None else 0
    approved = user['id'] if reason is not None else None
    stamp = now()
    c.execute('''INSERT INTO visit_settlements(visit_id,previous_settlement_id,actor_id,created_at,
                 charged,paid,due,refund_due,kind,waived_amount,reason,approved_by)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
              (visit_id, previous['id'] if previous else None, user['id'], stamp,
               bill['charged'], bill['paid'], bill['due'], bill['refund_due'], kind, waived, reason, approved))
    settlement_id = c.execute('SELECT last_insert_rowid()').fetchone()[0]
    event = 'visit_settlement_waived' if reason is not None else 'visit_settled'
    audit(c, user, event, 'visit', visit_id, reason or '')
    return {'id': settlement_id, 'kind': kind, 'waived_amount': waived, 'created_at': stamp}


def install_settlements(app, db, principal, require, audit, now):
    @app.post('/api/visits/{visit_id}/settle')
    def settle(visit_id: int, user=Depends(principal)):
        require(user, 'cashier', 'admin')
        with db(True) as c:
            require_current_roles(c, user, 'cashier', 'admin')
            return close_visit(c, visit_id, user, audit, now)

    @app.post('/api/visits/{visit_id}/settlement-waiver')
    def waive(visit_id: int, data: SettlementReason, user=Depends(principal)):
        require(user, 'admin')
        reason = data.reason.strip()
        if len(reason) < 10:
            raise HTTPException(422, 'Lý do miễn thu cần ít nhất 10 ký tự')
        with db(True) as c:
            require_current_roles(c, user, 'admin')
            return close_visit(c, visit_id, user, audit, now, reason)

    @app.post('/api/visits/{visit_id}/settlement-reopen')
    def reopen(visit_id: int, data: SettlementReason, user=Depends(principal)):
        require(user, 'admin')
        reason = data.reason.strip()
        if not reason:
            raise HTTPException(422, 'Cần nhập lý do mở lại')
        with db(True) as c:
            require_current_roles(c, user, 'admin')
            if not c.execute('SELECT 1 FROM visits WHERE id=?', (visit_id,)).fetchone():
                raise HTTPException(404, 'Không tìm thấy lượt khám')
            active = financial_status(c, visit_id)
            if not active:
                raise HTTPException(409, 'Lượt chưa kết thúc tài chính')
            c.execute('''INSERT INTO visit_settlement_reopens(settlement_id,visit_id,actor_id,created_at,reason)
                         VALUES(?,?,?,?,?)''', (active['id'], visit_id, user['id'], now(), reason))
            audit(c, user, 'visit_settlement_reopened', 'visit', visit_id, reason)
            return {'status': 'reopened', 'settlement_id': active['id']}

    @app.get('/api/financial-settlements')
    def list_financial_settlements(closed: bool = False, offset: int = Query(0, ge=0), user=Depends(principal)):
        require(user, *(['admin'] if closed else ['manager', 'admin']))
        where = 's.id IS NOT NULL' if closed else 's.id IS NULL'
        order = 's.id' if closed else 'v.id'
        with db() as c:
            rows = [dict(row) for row in c.execute('''WITH page AS (
                SELECT v.id AS visit_id,v.created_at,
                ''' + order + ''' AS sort_id,
                p.code AS patient_code,p.full_name AS patient_name
                FROM visits v JOIN patients p ON p.id=v.patient_id
                LEFT JOIN active_visit_settlements s ON s.visit_id=v.id
                WHERE v.status='completed'
                AND NOT EXISTS (SELECT 1 FROM legacy_completed_visits legacy WHERE legacy.visit_id=v.id)
                AND ''' + where + ''' ORDER BY sort_id DESC LIMIT 51 OFFSET ?)
                SELECT page.visit_id,page.created_at,page.patient_code,page.patient_name,
                    COALESCE((SELECT SUM(amount) FROM effective_charges ch WHERE ch.visit_id=page.visit_id),0)
                    - COALESCE((SELECT SUM(amount) FROM effective_adjustments a WHERE a.visit_id=page.visit_id
                                AND a.kind='discount' AND a.status='approved'),0) AS charged
                FROM page ORDER BY page.sort_id DESC''', (offset,))]
        for row in rows:
            reason = invoice_review_reason(row.pop('charged'))
            row.update(needs_review=reason is not None, review_reason=reason)
        return {'items': rows[:50], 'has_more': len(rows) > 50}
