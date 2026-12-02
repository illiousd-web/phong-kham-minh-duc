"""Quyết toán và ghi nhận tiền chuyển khoản theo hợp đồng KSK."""
from contextlib import contextmanager
import json
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .ksk import contract_row, inserted_id
from .ksk_billing_migration import MAX_AMOUNT
from .ksk_k3a_exports import report_xlsx
from .labels import show_day
from .resources import export_slot
from .self_review import require_current_roles

BILLING_PATH = '/api/ksk-billing/contracts/{contract_id}'
VALID_TRANSFERS = 'active_ksk_transfers'
TRANSFER_LABEL = 'KSK chuyển khoản'


class Reason(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Transfer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    amount: int = Field(strict=True, gt=0, le=MAX_AMOUNT)
    transaction_code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    request_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=120)]

    @field_validator('transaction_code')
    @classmethod
    def normalize_code(cls, value):
        value = value.upper()
        if len(value) > 120 or not value.isprintable():
            raise ValueError('Mã giao dịch không hợp lệ')
        return value


def transfer_total(c, contract_id):
    return c.execute(f'SELECT COALESCE(SUM(amount),0) FROM {VALID_TRANSFERS} WHERE contract_id=?',
                     (contract_id,)).fetchone()[0]


def settlement_rows(c, contract_id):
    return [dict(row) for row in c.execute('''SELECT g.id AS group_id,g.exam_date,g.location,p.name AS package_name,
        CASE WHEN a.member_id IS NULL THEN p.price ELSE a.package_price END AS unit_price,
        SUM(CASE WHEN COALESCE(ab.active,0)=1 THEN 1 ELSE 0 END) AS absent,
        SUM(CASE WHEN COALESCE(ab.active,0)=0 AND a.member_id IS NULL THEN 1 ELSE 0 END) AS waiting,
        SUM(CASE WHEN COALESCE(ab.active,0)=0 AND a.member_id IS NOT NULL THEN 1 ELSE 0 END) AS admitted,
        SUM(CASE WHEN COALESCE(ab.active,0)=0 AND a.member_id IS NOT NULL AND d.member_id IS NULL
            THEN 1 ELSE 0 END) AS not_delivered,
        SUM(CASE WHEN COALESCE(ab.active,0)=0 AND a.member_id IS NOT NULL THEN a.package_price ELSE 0 END) AS amount
        FROM ksk_members m JOIN ksk_groups g ON g.id=m.group_id JOIN ksk_packages p ON p.id=m.package_id
        LEFT JOIN ksk_admissions a ON a.member_id=m.id
        LEFT JOIN ksk_absences ab ON ab.member_id=m.id LEFT JOIN ksk_deliveries d ON d.member_id=m.id
        WHERE m.contract_id=? GROUP BY g.id,g.exam_date,g.location,p.id,p.name,unit_price
        ORDER BY g.exam_date,g.id,p.name,unit_price''', (contract_id,))]


def receipt_rows(c, contract_id):
    return [dict(row) for row in c.execute('''SELECT r.id,r.amount,r.source,r.payment_status,r.transaction_code,r.recorded_at,
        recorder.full_name AS recorded_by,v.reason AS void_reason,v.voided_at,reviewer.full_name AS voided_by
        FROM ksk_transfer_receipts r JOIN users recorder ON recorder.id=r.recorded_by
        LEFT JOIN ksk_transfer_voids v ON v.receipt_id=r.id LEFT JOIN users reviewer ON reviewer.id=v.voided_by
        WHERE r.contract_id=? ORDER BY r.id DESC''', (contract_id,))]


def billing_sheet(c, contract_id):
    contract = contract_row(c, contract_id)
    company = c.execute('SELECT name FROM ksk_companies WHERE id=?', (contract['company_id'],)).fetchone()[0]
    rows = settlement_rows(c, contract_id)
    settled = c.execute('SELECT closed,amount,closed_at FROM ksk_settlements WHERE contract_id=?',
                        (contract_id,)).fetchone()
    closed = bool(settled and settled['closed'])
    accrued = sum(row['amount'] for row in rows)
    amount = settled['amount'] if closed else accrued
    if closed and amount != accrued:
        raise HTTPException(409, 'Số phát sinh không khớp quyết toán. Cần kiểm tra dữ liệu.')
    paid = transfer_total(c, contract_id)
    counts = {key: sum(row[key] for row in rows) for key in ('admitted', 'absent', 'waiting', 'not_delivered')}
    return {'contract_number': contract['number'], 'company_name': company, 'closed': closed,
            'closed_at': settled['closed_at'] if closed else None,
            'can_close': contract['status'] in ('active', 'done') and bool(counts['admitted'])
            and not counts['waiting'] and not counts['not_delivered'],
            'amount': amount, 'paid': paid, 'due': amount - paid, **counts, 'rows': rows}


def billing_xlsx(data):
    headers = ['Ngày khám', 'Đoàn', 'Gói khám', 'Đơn giá (đồng)', 'Đã tiếp nhận', 'Vắng', 'Thành tiền (đồng)']
    count_rows = [[show_day(row['exam_date']), row['location'], row['package_name'], row['unit_price'],
                   row['admitted'], row['absent'], row['amount']] for row in data['rows']]
    count_rows.append(['', '', 'Tổng', None, data['admitted'], data['absent'], data['amount']])
    totals = [['Chỉ tiêu', 'Số tiền (đồng)'], ['Phải thu', data['amount']],
              ['Đã thu', data['paid']], ['Còn phải thu', data['due']]]
    title = 'BẢNG KÊ QUYẾT TOÁN KHÁM SỨC KHỎE ĐOÀN'
    descriptor = f"{data['company_name']} · Hợp đồng {data['contract_number']}"
    sheets = [('Theo đoàn và gói', [17, 30, 30, 21, 18, 12, 22]), ('Tổng tiền', [32, 22])]
    return report_xlsx(title, descriptor, [('Theo đoàn và gói', [headers, *count_rows]), ('Tổng tiền', totals)],
                       sheets=sheets, note='Đơn vị tiền là đồng Việt Nam')


def install_billing(app, db, principal, require, audit, now):
    @contextmanager
    def transaction(user):
        require(user, 'manager')
        with db(True) as c:
            require_current_roles(c, user, 'manager')
            yield c

    def log(c, user, event, object_type, object_id, **values):
        details = json.dumps(values, ensure_ascii=False)
        audit(c, user, event, object_type, object_id, details, details_limit=len(details))

    @app.get(BILLING_PATH)
    def bill(contract_id: int, user=Depends(principal)):
        with transaction(user) as c:
            return {**billing_sheet(c, contract_id), 'receipts': receipt_rows(c, contract_id)}

    @app.get(BILLING_PATH + '/export')
    @export_slot
    def export(contract_id: int, user=Depends(principal)):
        with transaction(user) as c:
            data = billing_sheet(c, contract_id)
            if not data['closed']:
                raise HTTPException(409, 'Hãy chốt quyết toán trước khi tải bảng kê')
        return Response(billing_xlsx(data),
                        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': f'attachment; filename="Bang-ke-quyet-toan-KSK-{contract_id}.xlsx"',
                                 'Cache-Control': 'no-store'})

    @app.post(BILLING_PATH + '/close')
    def close(contract_id: int, user=Depends(principal)):
        with transaction(user) as c:
            data = billing_sheet(c, contract_id)
            if data['closed']:
                return {'closed': True}
            if not data['can_close']:
                raise HTTPException(409, 'Chỉ chốt hợp đồng đang thực hiện hoặc đã xong khi danh sách đã đối chiếu và đã trả kết quả')
            if data['amount'] > MAX_AMOUNT:
                raise HTTPException(409, 'Tổng tiền vượt giới hạn giá trị của bảng kê')
            c.execute('''INSERT INTO ksk_settlements(contract_id,closed,amount,closed_by,closed_at) VALUES(?,1,?,?,?)
                ON CONFLICT(contract_id) DO UPDATE SET closed=1,amount=excluded.amount,
                closed_by=excluded.closed_by,closed_at=excluded.closed_at''',
                      (contract_id, data['amount'], user['id'], now()))
            log(c, user, 'ksk_billing_closed', 'ksk_contract', contract_id, amount=data['amount'])
            return {'closed': True}

    @app.post(BILLING_PATH + '/reopen')
    def reopen(contract_id: int, data: Reason, user=Depends(principal)):
        with transaction(user) as c:
            contract_row(c, contract_id)
            if transfer_total(c, contract_id):
                raise HTTPException(409, 'Còn phiếu chuyển khoản có hiệu lực. Cần đối chiếu trước khi mở lại.')
            if not c.execute('UPDATE ksk_settlements SET closed=0 WHERE contract_id=? AND closed=1',
                             (contract_id,)).rowcount:
                raise HTTPException(409, 'Hợp đồng chưa chốt quyết toán')
            log(c, user, 'ksk_billing_reopened', 'ksk_contract', contract_id, reason=data.reason)
            return {'closed': False}

    @app.post(BILLING_PATH + '/receipts', status_code=201)
    def record(contract_id: int, data: Transfer, user=Depends(principal)):
        with transaction(user) as c:
            old = c.execute('SELECT * FROM ksk_transfer_receipts WHERE request_key=?', (data.request_key,)).fetchone()
            if old:
                if (old['contract_id'], old['recorded_by'], old['amount'], old['transaction_code']) != (
                        contract_id, user['id'], data.amount, data.transaction_code):
                    raise HTTPException(409, 'Mã thao tác đã được sử dụng với dữ liệu khác')
                if c.execute('SELECT 1 FROM ksk_transfer_voids WHERE receipt_id=?', (old['id'],)).fetchone():
                    raise HTTPException(409, 'Phiếu chuyển khoản đã hủy')
                return {'id': old['id'], 'status': 'already_recorded'}
            if c.execute('SELECT 1 FROM ksk_transfer_receipts WHERE transaction_code=?',
                         (data.transaction_code,)).fetchone():
                raise HTTPException(409, 'Mã giao dịch đã được ghi nhận')
            contract_row(c, contract_id)
            settlement = c.execute('SELECT amount FROM ksk_settlements WHERE contract_id=? AND closed=1',
                                   (contract_id,)).fetchone()
            if not settlement:
                raise HTTPException(409, 'Chỉ ghi nhận tiền khi hợp đồng đã chốt quyết toán')
            if data.amount > settlement['amount'] - transfer_total(c, contract_id):
                raise HTTPException(409, 'Số tiền vượt khoản còn phải thu')
            c.execute('''INSERT INTO ksk_transfer_receipts(contract_id,amount,transaction_code,request_key,recorded_by,recorded_at)
                VALUES(?,?,?,?,?,?)''', (contract_id, data.amount, data.transaction_code, data.request_key, user['id'], now()))
            receipt_id = inserted_id(c)
            log(c, user, 'ksk_transfer_recorded', 'ksk_transfer_receipt', receipt_id,
                contract_id=contract_id, amount=data.amount)
            return {'id': receipt_id, 'status': 'recorded'}

    @app.post(BILLING_PATH + '/receipts/{receipt_id}/void')
    def void(contract_id: int, receipt_id: int, data: Reason, user=Depends(principal)):
        with transaction(user) as c:
            if not c.execute('SELECT 1 FROM ksk_transfer_receipts WHERE contract_id=? AND id=?',
                             (contract_id, receipt_id)).fetchone():
                raise HTTPException(404, 'Không tìm thấy phiếu chuyển khoản của hợp đồng')
            if c.execute('SELECT 1 FROM ksk_transfer_voids WHERE receipt_id=?', (receipt_id,)).fetchone():
                raise HTTPException(409, 'Phiếu chuyển khoản đã hủy')
            c.execute('INSERT INTO ksk_transfer_voids(receipt_id,reason,voided_by,voided_at) VALUES(?,?,?,?)',
                      (receipt_id, data.reason, user['id'], now()))
            log(c, user, 'ksk_transfer_voided', 'ksk_transfer_receipt', receipt_id,
                contract_id=contract_id, reason=data.reason)
            return {'id': receipt_id, 'status': 'voided'}
