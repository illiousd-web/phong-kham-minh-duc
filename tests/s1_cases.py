"""Dữ liệu giả lập dùng chung cho kiểm thử S1 trên SQLite và PostgreSQL."""
from datetime import date, timedelta
from secrets import token_hex


def queue_row(client, path, row_id, key=None):
    response = client.get(path)
    assert response.status_code == 200, response.text
    rows = response.json()
    return next(row for row in (rows[key] if key else rows) if row['id'] == row_id)


def check_allergy_states(clients, db, vid):
    doctor = clients['doctor']
    reception = clients['reception']
    with db() as c:
        patient = c.execute('SELECT id,code FROM patients WHERE id=(SELECT patient_id FROM visits WHERE id=?)',
                            (vid,)).fetchone()
    patient_path = f'/api/patients?q={patient["code"]}'
    for value, expected in [
        ('', 'chua_khai_thac'),
        (None, 'chua_khai_thac'),
        ('Không dị ứng', 'khong'),
        ('không dị ứng ', 'khong'),
        ('KHÔNG DỊ ỨNG', 'khong'),
        ('  Không\t dị  ứng  ', 'khong'),
        ('Penicillin', 'co'),
        ('  Penicillin <A>\nPhát ban  ', 'co'),
        ('Chưa khai thác', 'co'),
    ]:
        # Ghi trực tiếp để kiểm cả dữ liệu cũ chưa qua chuẩn hóa khi lưu.
        with db(True) as c:
            c.execute('UPDATE patients SET allergies=? WHERE id=(SELECT patient_id FROM visits WHERE id=?)',
                      (value, vid))
        for path, key in [('/api/visits', None), ('/api/doctor/queue', 'visits')]:
            row = queue_row(doctor, path, vid, key)
            assert row['allergy_state'] == expected
            assert type(row['has_allergy']) is int
            assert row['has_allergy'] == int(expected == 'co')
            assert 'allergies' not in row
            if expected == 'co' and key == 'visits':
                assert row['allergy_text'] == value
            else:
                assert 'allergy_text' not in row
        row = queue_row(reception, patient_path, patient['id'])
        assert row['allergy_state'] == expected
        assert 'allergies' not in row
        if expected == 'co':
            assert row['allergy_text'] == value
        else:
            assert 'allergy_text' not in row
    reception_row = queue_row(reception, '/api/visits', vid)
    assert {'has_allergy', 'allergy_state', 'allergies', 'allergy_text'}.isdisjoint(reception_row)
    assert reception.get('/api/doctor/queue').status_code == 403
    assert {'allergy_state', 'allergy_text'}.isdisjoint(queue_row(doctor, patient_path, patient['id']))
    if 'admin' in clients:
        assert {'allergy_state', 'allergy_text'}.isdisjoint(queue_row(clients['admin'], patient_path, patient['id']))
    if 'doctor2' in clients:
        other_queue = clients['doctor2'].get('/api/doctor/queue')
        assert other_queue.status_code == 200
        assert all(row['id'] != vid for row in other_queue.json()['visits'])


def check_pending_deductions(clients, vid):
    manager, pharmacy, cashier = (clients[role] for role in ('manager', 'pharmacy', 'cashier'))

    def post(client, path, payload=None, status=201):
        response = client.post(path, json=payload)
        assert response.status_code == status, response.text
        return response.json()

    mid = post(manager, '/api/catalog/medicines', {
        'name': 'Thuốc giả lập S1 ' + token_hex(4), 'base_unit': 'viên'})['id']
    price = manager.put(f'/api/medicines/{mid}/price', json={'unit_price': 2500})
    assert price.status_code == 200, price.text
    post(pharmacy, '/api/stock/receipts', {
        'medicine_id': mid, 'lot_number': 'S1-' + token_hex(4),
        'expiry_date': (date.today() + timedelta(days=30)).isoformat(),
        'quantity': 4, 'request_key': token_hex(8)})
    doctor = clients['doctor']
    clinical = doctor.put(f'/api/visits/{vid}/clinical', json={'version': 0, 'diagnosis': 'Chẩn đoán giả lập S1'})
    assert clinical.status_code == 200, clinical.text
    rx = post(doctor, '/api/prescriptions', {'visit_id': vid, 'items': [
        {'medicine_id': mid, 'quantity': 4, 'directions': 'Chỉ dùng thử nghiệm'}]})
    disp = post(pharmacy, f'/api/prescriptions/{rx["id"]}/dispense')
    charges = cashier.get(f'/api/charges/{vid}')
    assert charges.status_code == 200, charges.text
    charge = next(row for row in charges.json() if row['source_type'] == 'dispense_item')
    post(manager, f'/api/charges/{charge["id"]}/reprice', {
        'amount': 10003, 'reason': 'Đối soát giá giả lập', 'request_key': token_hex(8)}, status=200)

    def propose(quantity):
        return post(pharmacy, f'/api/dispensations/{disp["dispensation_id"]}/returns', {
            'items': [{'dispensation_item_id': disp['lots'][0]['id'], 'quantity': quantity}],
            'reason': 'Trả thuốc giả lập', 'request_key': token_hex(8)})['id']

    def financial_state():
        response = cashier.get(f'/api/visits/{vid}/settlement')
        assert response.status_code == 200, response.text
        return response.json()['billing']

    charged = financial_state()['charged']
    payment = post(cashier, '/api/payments', {
        'visit_id': vid, 'amount': charged, 'method': 'cash', 'idempotency_key': token_hex(8)})
    first, second = propose(1), propose(2)
    path = '/api/medication-returns'
    assert queue_row(manager, path, first)['deduction_amount'] == 2500
    assert queue_row(manager, path, second)['deduction_amount'] == 5001
    assert 'deduction_amount' not in queue_row(pharmacy, path, second)
    assert financial_state()['charged'] == charged
    approved = post(manager, f'{path}/{first}/review', {'approve': True}, status=200)
    assert approved['billing']['charged'] == charged - 2500
    assert 'deduction_amount' not in queue_row(manager, path + '?history=true', first)
    assert queue_row(manager, path, second)['deduction_amount'] == 5002
    approved = post(manager, f'{path}/{second}/review', {'approve': True}, status=200)
    assert approved['billing']['charged'] == charged - 7502

    path = '/api/adjustments'
    refund = post(cashier, path, {
        'visit_id': vid, 'payment_id': payment['id'], 'kind': 'refund',
        'amount': 5002, 'reason': 'Hoàn tiền thuốc giả lập'})['id']
    row = queue_row(manager, path, refund)
    assert row['deduction_amount'] == row['amount'] == 5002
    assert 'deduction_amount' not in queue_row(cashier, path, refund)
    assert financial_state()['paid'] == charged
