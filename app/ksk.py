"""Corporate screening contracts, roster and bulk reception."""
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, datetime
import json
import re
from typing import Annotated, Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from .domain import revision
from .labels import VN_TZ, parse_day
from .price_import import key
from .self_review import require_current_roles

ROLES = ('ksk', 'manager', 'admin')
Sex = Literal['Nam', 'Nữ', 'Khác']
Status = Literal['draft', 'active', 'done', 'liquidated']
TRANSITIONS = {'draft': 'active', 'active': 'done', 'done': 'liquidated'}
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=180)]
ID = Annotated[int, Field(gt=0)]
CATALOG = """SELECT sc.id,sc.code,sc.name,sc.active,COALESCE(cat.category,'consultation') AS category
    FROM service_catalog sc LEFT JOIN service_categories cat ON cat.service_id=sc.id"""
GROUP = """SELECT g.*,ct.status AS contract_status,ct.valid_from,ct.valid_to,
    COALESCE(s.closed,0) AS billing_closed FROM ksk_groups g JOIN ksk_contracts ct ON ct.id=g.contract_id
    LEFT JOIN ksk_settlements s ON s.contract_id=ct.id WHERE g.id=?"""
MEMBER = """SELECT m.id,m.id AS member_id,m.patient_id,m.full_name,m.date_of_birth,m.sex,m.document_number,m.phone,
    m.employee_code,m.department,m.differences,p.code AS patient_code,pkg.name AS package_name,
    a.visit_id,a.admitted_at,COALESCE(ab.active,0) AS absent FROM ksk_members m JOIN patients p ON p.id=m.patient_id
    JOIN ksk_packages pkg ON pkg.id=m.package_id LEFT JOIN ksk_admissions a ON a.member_id=m.id
    LEFT JOIN ksk_absences ab ON ab.member_id=m.id WHERE m.group_id=?"""


def required_date(value):
    parsed = parse_day(value)
    if not parsed or not '1900-01-01' <= parsed <= '2100-12-31':
        raise ValueError('Ngày phải trong khoảng 01/01/1900 đến 31/12/2100')
    return parsed


class Company(BaseModel):
    name: Name
    tax_code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^[0-9]{10}(-[0-9]{3})?$')]
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    contact: Name
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class Contract(BaseModel):
    number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    company_id: ID
    valid_from: str
    valid_to: str
    expected_people: int = Field(gt=0, le=2_000_000_000, strict=True)
    payment_terms: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ''

    _dates = field_validator('valid_from', 'valid_to')(required_date)

    @model_validator(mode='after')
    def validate_period(self):
        if self.valid_to < self.valid_from:
            raise ValueError('Ngày hết hiệu lực phải từ ngày bắt đầu trở đi')
        return self


class ContractStatus(BaseModel):
    status: Status


class ServiceRule(BaseModel):
    service_id: ID
    sex: Sex | None = None
    min_age: int | None = Field(default=None, ge=0, le=200, strict=True)
    max_age: int | None = Field(default=None, ge=0, le=200, strict=True)

    @model_validator(mode='after')
    def validate_range(self):
        if self.min_age is not None and self.max_age is not None and self.min_age > self.max_age:
            raise ValueError('Tuổi tối đa phải từ tuổi tối thiểu trở lên')
        return self


class Package(BaseModel):
    name: Name
    price: int = Field(ge=0, le=2_000_000_000, strict=True)
    services: list[ServiceRule] = Field(min_length=1, max_length=2000)


class Group(BaseModel):
    exam_date: str
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)] = 'Tại doanh nghiệp'
    doctor_id: ID
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ''

    _exam_date = field_validator('exam_date')(required_date)


class Member(BaseModel):
    full_name: Name
    date_of_birth: str
    sex: Sex
    document_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=6, max_length=40)]
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^(?:[0-9]{9,12})?$')] = ''
    employee_code: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ''
    department: Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)] = ''
    package_name: Name

    @field_validator('document_number')
    @classmethod
    def document(cls, value):
        if re.fullmatch(r'[0-9]{9}|[0-9]{12}', value):
            return value
        if re.fullmatch(r'[A-Za-z0-9]{6,40}', value) and re.search(r'[A-Za-z]', value):
            return value.upper()
        raise ValueError('Nhập CCCD 12 số, CMND 9 số hoặc hộ chiếu gồm chữ và số')

    @field_validator('date_of_birth')
    @classmethod
    def birthday(cls, value):
        parsed = required_date(value)
        if parsed > datetime.now(VN_TZ).date().isoformat():
            raise ValueError('Ngày sinh không được sau hôm nay')
        return parsed

    @field_validator('full_name')
    @classmethod
    def clean_name(cls, value):
        return ' '.join(value.split())


class Admissions(BaseModel):
    # null or omission means everyone. An empty explicit selection is invalid.
    member_ids: list[ID] | None = Field(default=None, min_length=1)


def get_row(c, sql, args, missing):
    row = c.execute(sql, args).fetchone()
    if not row:
        raise HTTPException(404, missing)
    return row


def contract_row(c, contract_id):
    return get_row(c, 'SELECT * FROM ksk_contracts WHERE id=?', (contract_id,), 'Không tìm thấy hợp đồng')


def group_row(c, group_id):
    return get_row(c, GROUP, (group_id,), 'Không tìm thấy đoàn khám')


def billing_closed(c, contract_id):
    return c.execute('SELECT 1 FROM ksk_settlements WHERE contract_id=? AND closed=1', (contract_id,)).fetchone() is not None


def require_billing_open(closed):
    if closed:
        raise HTTPException(409, 'Hợp đồng đã chốt quyết toán. Cần quản lý mở lại trước khi thay đổi.')


def require_draft(contract):
    if contract['status'] != 'draft':
        raise HTTPException(409, 'Chỉ sửa nội dung hợp đồng và gói khi hợp đồng còn nháp')


def require_editable_roster(group):
    require_billing_open(group['billing_closed'])
    if group['contract_status'] not in ('draft', 'active'):
        raise HTTPException(409, 'Hợp đồng đã xong hoặc đã thanh lý')


def inserted_id(c):
    return c.execute('SELECT last_insert_rowid()').fetchone()[0]


def save_company(c, data, company_id=None):
    found = c.execute('SELECT id FROM ksk_companies WHERE tax_code=?', (data.tax_code,)).fetchone()
    if found and found['id'] != company_id:
        raise HTTPException(409, 'Mã số thuế đã có')
    values = (data.name, data.tax_code, data.address, data.contact, data.phone)
    if company_id is None:
        c.execute('INSERT INTO ksk_companies(name,tax_code,address,contact,phone) VALUES(?,?,?,?,?)', values)
        return inserted_id(c)
    if not c.execute('UPDATE ksk_companies SET name=?,tax_code=?,address=?,contact=?,phone=? WHERE id=?',
                     (*values, company_id)).rowcount:
        raise HTTPException(404, 'Không tìm thấy doanh nghiệp')
    return company_id


def save_contract(c, data, contract_id=None):
    if contract_id is not None:
        require_draft(contract_row(c, contract_id))
        if c.execute('SELECT 1 FROM ksk_groups WHERE contract_id=? AND (exam_date<? OR exam_date>?)',
                     (contract_id, data.valid_from, data.valid_to)).fetchone():
            raise HTTPException(409, 'Ngày khám của đoàn phải nằm trong thời hạn hợp đồng')
    get_row(c, 'SELECT id FROM ksk_companies WHERE id=?', (data.company_id,), 'Không tìm thấy doanh nghiệp')
    found = c.execute('SELECT id FROM ksk_contracts WHERE number=?', (data.number,)).fetchone()
    if found and found['id'] != contract_id:
        raise HTTPException(409, 'Số hợp đồng đã có')
    values = (data.number, data.company_id, data.valid_from, data.valid_to, data.expected_people, data.payment_terms)
    if contract_id is None:
        c.execute('''INSERT INTO ksk_contracts(number,company_id,valid_from,valid_to,expected_people,payment_terms)
            VALUES(?,?,?,?,?,?)''', values)
        return inserted_id(c)
    c.execute('''UPDATE ksk_contracts SET number=?,company_id=?,valid_from=?,valid_to=?,expected_people=?,
        payment_terms=? WHERE id=?''', (*values, contract_id))
    return contract_id


def save_package(c, contract_id, data, package_id=None):
    require_billing_open(billing_closed(c, contract_id))
    require_draft(contract_row(c, contract_id))
    name_key = key(data.name)
    found = c.execute('SELECT id FROM ksk_packages WHERE contract_id=? AND name_key=?',
                      (contract_id, name_key)).fetchone()
    if found and found['id'] != package_id:
        raise HTTPException(409, 'Tên gói đã có trong hợp đồng')
    service_ids = {rule.service_id for rule in data.services}
    active = {row[0] for row in c.execute('SELECT id FROM service_catalog WHERE active=1')}
    if len(service_ids) != len(data.services) or not service_ids <= active:
        raise HTTPException(422, 'Gói có dịch vụ trùng hoặc dịch vụ đã ngừng dùng')
    if package_id is None:
        c.execute('INSERT INTO ksk_packages(contract_id,name,name_key,price) VALUES(?,?,?,?)',
                  (contract_id, data.name, name_key, data.price))
        package_id = inserted_id(c)
    else:
        if not c.execute('UPDATE ksk_packages SET name=?,name_key=?,price=? WHERE id=? AND contract_id=?',
                         (data.name, name_key, data.price, package_id, contract_id)).rowcount:
            raise HTTPException(404, 'Không tìm thấy gói khám của hợp đồng')
        c.execute('DELETE FROM ksk_package_services WHERE package_id=?', (package_id,))
    c.executemany('INSERT INTO ksk_package_services(package_id,service_id,sex,min_age,max_age) VALUES(?,?,?,?,?)',
                  [(package_id, rule.service_id, rule.sex, rule.min_age, rule.max_age) for rule in data.services])
    return package_id


def save_group(c, contract_id, data, ensure_doctor, group_id=None):
    contract = contract_row(c, contract_id)
    require_billing_open(billing_closed(c, contract_id))
    if contract['status'] not in ('draft', 'active'):
        raise HTTPException(409, 'Hợp đồng đã xong hoặc đã thanh lý')
    if not contract['valid_from'] <= data.exam_date <= contract['valid_to']:
        raise HTTPException(422, 'Ngày khám phải nằm trong thời hạn hợp đồng')
    ensure_doctor(c, data.doctor_id)
    values = (data.exam_date, data.location, data.doctor_id, data.notes)
    if group_id is None:
        c.execute('INSERT INTO ksk_groups(contract_id,exam_date,location,doctor_id,notes) VALUES(?,?,?,?,?)',
                  (contract_id, *values))
        return inserted_id(c)
    old = group_row(c, group_id)
    if old['contract_id'] != contract_id:
        raise HTTPException(404, 'Không tìm thấy đoàn khám của hợp đồng')
    if c.execute('''SELECT 1 FROM ksk_members m JOIN ksk_admissions a ON a.member_id=m.id
        WHERE m.group_id=? LIMIT 1''', (group_id,)).fetchone():
        raise HTTPException(409, 'Đoàn đã tiếp nhận, không sửa thông tin đoàn')
    if c.execute('''SELECT 1 FROM ksk_m03_records r JOIN ksk_members m ON m.id=r.member_id
        WHERE m.group_id=? LIMIT 1''', (group_id,)).fetchone():
        raise HTTPException(409, 'Đoàn đã cấp số Mẫu 03, không sửa thông tin đoàn')
    if c.execute('SELECT 1 FROM ksk_members WHERE group_id=? AND date_of_birth>? LIMIT 1',
                 (group_id, data.exam_date)).fetchone():
        raise HTTPException(422, 'Ngày khám phải từ ngày sinh của tất cả người trong đoàn trở đi')
    c.execute('UPDATE ksk_groups SET exam_date=?,location=?,doctor_id=?,notes=? WHERE id=?', (*values, group_id))
    return group_id


def contract_detail(c, contract_id):
    from .ksk_billing import transfer_total

    result = dict(contract_row(c, contract_id))
    result['packages'] = [dict(row) for row in c.execute('SELECT id,name,price FROM ksk_packages WHERE contract_id=? ORDER BY id',
                                                        (contract_id,))]
    rules = defaultdict(list)
    for row in c.execute('''SELECT r.package_id,r.service_id,r.sex,r.min_age,r.max_age,sc.name,sc.active
        FROM ksk_package_services r JOIN ksk_packages p ON p.id=r.package_id JOIN service_catalog sc ON sc.id=r.service_id
        WHERE p.contract_id=? ORDER BY r.service_id''', (contract_id,)):
        rules[row['package_id']].append(dict(row))
    for package in result['packages']:
        package['services'] = rules[package['id']]
    result['groups'] = [dict(row) for row in c.execute('''SELECT g.*,u.full_name AS doctor_name,
        COUNT(m.id) AS members,COUNT(a.member_id) AS admitted
        FROM ksk_groups g JOIN users u ON u.id=g.doctor_id LEFT JOIN ksk_members m ON m.group_id=g.id
        LEFT JOIN ksk_admissions a ON a.member_id=m.id WHERE g.contract_id=?
        GROUP BY g.id,u.full_name ORDER BY g.exam_date,g.id''', (contract_id,))]
    result['debt'] = c.execute('''SELECT COALESCE(SUM(a.package_price),0) FROM ksk_members m
        JOIN ksk_admissions a ON a.member_id=m.id
        LEFT JOIN ksk_absences ab ON ab.member_id=m.id WHERE m.contract_id=? AND COALESCE(ab.active,0)=0''',
                              (contract_id,)).fetchone()[0] - transfer_total(c, contract_id)
    result['billing_closed'] = billing_closed(c, contract_id)
    return result


def matches_rule(member, rule, exam_date):
    born = date.fromisoformat(member['date_of_birth'])
    age = exam_date.year - born.year - ((exam_date.month, exam_date.day) < (born.month, born.day))
    return ((rule['sex'] is None or rule['sex'] == member['sex'])
            and (rule['min_age'] is None or age >= rule['min_age'])
            and (rule['max_age'] is None or age <= rule['max_age']))


def admit(c, group, data, u, audit, now, ensure_doctor):
    require_billing_open(group['billing_closed'])
    selected = set(data.member_ids) if data.member_ids is not None else None
    members = list(c.execute('''SELECT m.*,p.price,a.visit_id,COALESCE(ab.active,0) AS absent FROM ksk_members m
        JOIN ksk_packages p ON p.id=m.package_id LEFT JOIN ksk_admissions a ON a.member_id=m.id
        LEFT JOIN ksk_absences ab ON ab.member_id=m.id WHERE m.group_id=? ORDER BY m.id''', (group['id'],)))
    if selected is not None:
        members = [member for member in members if member['id'] in selected]
        if len(members) != len(selected):
            raise HTTPException(422, 'Có người được chọn không thuộc đoàn khám')
    if selected is not None and any(member['absent'] for member in members):
        raise HTTPException(409, 'Hãy bỏ đánh dấu vắng trước khi tiếp nhận người đã chọn')
    waiting = [m for m in members if m['visit_id'] is None and not m['absent']]
    result = {'admitted': len(waiting), 'already_admitted': sum(m['visit_id'] is not None for m in members), 'visit_ids': []}
    if not waiting:
        return result
    if group['contract_status'] != 'active':
        raise HTTPException(409, 'Chỉ tiếp nhận khi hợp đồng đang thực hiện')
    ensure_doctor(c, group['doctor_id'])
    rules = defaultdict(list)
    for rule in c.execute(f'''SELECT s.*,r.package_id,r.sex,r.min_age,r.max_age FROM ({CATALOG}) s
        JOIN ksk_package_services r ON r.service_id=s.id JOIN ksk_packages p ON p.id=r.package_id
        WHERE p.contract_id=? ORDER BY r.service_id''', (group['contract_id'],)):
        rules[rule['package_id']].append(rule)
    exam_date = date.fromisoformat(group['exam_date'])
    plans = []
    for member in waiting:
        services = [rule for rule in rules[member['package_id']] if matches_rule(member, rule, exam_date)]
        if not services or any(not rule['active'] for rule in services):
            raise HTTPException(409, f"Gói của {member['full_name']} không có dịch vụ phù hợp đang hoạt động")
        plans.append((member, services))

    stamp = now()
    for member, services in plans:
        c.execute('''INSERT INTO visits(patient_id,doctor_id,created_by,status,created_at) VALUES(?,?,?,?,?)''',
                  (member['patient_id'], group['doctor_id'], u['id'], 'waiting_results', stamp))
        visit_id = inserted_id(c)
        revision(c, visit_id, u, lambda: stamp, 'create', 'Tiếp nhận khám sức khỏe đoàn')
        result['visit_ids'].append(visit_id)
        c.execute('INSERT INTO ksk_admissions(member_id,visit_id,package_price,admitted_at,admitted_by) VALUES(?,?,?,?,?)',
                  (member['id'], visit_id, member['price'], stamp, u['id']))
        for service in services:
            c.execute('''INSERT INTO orders(visit_id,category,name,service_id,proposed_price,requested_by,created_at)
                VALUES(?,?,?,?,0,?,?)''', (visit_id, service['category'], service['name'], service['id'], u['id'], stamp))
            order_id = inserted_id(c)
            c.execute('INSERT INTO ksk_orders(order_id,member_id) VALUES(?,?)', (order_id, member['id']))
            # The normal authorization endpoint will return this existing authorization.
            # There is no corresponding charge in the personal ledger.
            c.execute('''INSERT INTO order_authorizations(order_id,service_id,unit_price,authorized_by,authorized_at)
                VALUES(?,?,0,?,?)''', (order_id, service['id'], u['id'], stamp))
    audit(c, u, 'ksk_admitted', 'ksk_group', group['id'], json.dumps({'admitted': len(waiting)}))
    return result


def install_ksk(app, db, principal, require, audit, now, ensure_doctor):
    from .ksk_import import install_import, roster_preview, insert_member

    prefix = '/api/ksk'

    @contextmanager
    def write(u):
        require(u, *ROLES)
        with db(True) as c:
            require_current_roles(c, u, *ROLES)
            yield c

    @app.get(prefix)
    def dashboard(u=Depends(principal)):
        require(u, *ROLES)
        with db() as c:
            return {'companies': [dict(row) for row in c.execute('SELECT * FROM ksk_companies ORDER BY name,id')],
                    'contracts': [dict(row) for row in c.execute('''SELECT ct.id,ct.number,ct.company_id,
                        ct.valid_from,ct.valid_to,ct.status,co.name AS company_name FROM ksk_contracts ct
                        JOIN ksk_companies co ON co.id=ct.company_id ORDER BY ct.id DESC''')],
                    'services': [dict(row) for row in c.execute(CATALOG + ' WHERE sc.active=1 ORDER BY sc.name,sc.id')],
                    'doctors': [dict(row) for row in c.execute('''SELECT u.id,u.full_name FROM users u
                        JOIN user_roles r ON r.user_id=u.id WHERE r.role='doctor' AND u.active=1 ORDER BY u.full_name,u.id''')]}

    @app.post(prefix + '/companies', status_code=201)
    def create_company(data: Company, u=Depends(principal)):
        with write(u) as c:
            return {'id': save_company(c, data)}

    @app.put(prefix + '/companies/{company_id}')
    def edit_company(company_id: int, data: Company, u=Depends(principal)):
        with write(u) as c:
            return {'id': save_company(c, data, company_id)}

    @app.post(prefix + '/contracts', status_code=201)
    def create_contract(data: Contract, u=Depends(principal)):
        with write(u) as c:
            return {'id': save_contract(c, data)}

    @app.get(prefix + '/contracts/{contract_id}')
    def read_contract(contract_id: int, u=Depends(principal)):
        with write(u) as c:
            return contract_detail(c, contract_id)

    @app.put(prefix + '/contracts/{contract_id}')
    def edit_contract(contract_id: int, data: Contract, u=Depends(principal)):
        with write(u) as c:
            return {'id': save_contract(c, data, contract_id)}

    @app.post(prefix + '/contracts/{contract_id}/status')
    def change_status(contract_id: int, data: ContractStatus, u=Depends(principal)):
        with write(u) as c:
            current = contract_row(c, contract_id)['status']
            if current == data.status:
                return {'status': current}
            if TRANSITIONS.get(current) != data.status:
                raise HTTPException(409, 'Chuyển lần lượt từ Nháp đến Đang thực hiện, Đã xong và Đã thanh lý')
            if data.status == 'active' and not c.execute('SELECT 1 FROM ksk_packages WHERE contract_id=?',
                                                        (contract_id,)).fetchone():
                raise HTTPException(409, 'Cần tạo gói khám trước khi bắt đầu hợp đồng')
            c.execute('UPDATE ksk_contracts SET status=? WHERE id=?', (data.status, contract_id))
            audit(c, u, 'ksk_contract_status', 'ksk_contract', contract_id,
                  json.dumps({'from': current, 'to': data.status}))
            return {'status': data.status}

    @app.post(prefix + '/contracts/{contract_id}/packages', status_code=201)
    def create_package(contract_id: int, data: Package, u=Depends(principal)):
        with write(u) as c:
            return {'id': save_package(c, contract_id, data)}

    @app.put(prefix + '/contracts/{contract_id}/packages/{package_id}')
    def edit_package(contract_id: int, package_id: int, data: Package, u=Depends(principal)):
        with write(u) as c:
            return {'id': save_package(c, contract_id, data, package_id)}

    @app.post(prefix + '/contracts/{contract_id}/groups', status_code=201)
    def create_group(contract_id: int, data: Group, u=Depends(principal)):
        with write(u) as c:
            return {'id': save_group(c, contract_id, data, ensure_doctor)}

    @app.put(prefix + '/contracts/{contract_id}/groups/{group_id}')
    def edit_group(contract_id: int, group_id: int, data: Group, u=Depends(principal)):
        with write(u) as c:
            return {'id': save_group(c, contract_id, data, ensure_doctor, group_id)}

    @app.get(prefix + '/groups/{group_id}')
    def read_group(group_id: int, u=Depends(principal)):
        require(u, *ROLES)
        with db() as c:
            result = dict(group_row(c, group_id))
            result['members'] = []
            for member in c.execute(MEMBER + ' ORDER BY m.id', (group_id,)):
                item = dict(member)
                item['differences'] = json.loads(item['differences'])
                result['members'].append(item)
            return result

    @app.post(prefix + '/groups/{group_id}/members', status_code=201)
    def add_member(group_id: int, data: Member, u=Depends(principal)):
        with write(u) as c:
            group = group_row(c, group_id)
            require_editable_roster(group)
            row = roster_preview(c, group, [{'row': 1, 'data': data.model_dump(), 'reasons': []}])['rows'][0]
            if row['status'] != 'THÊM':
                raise HTTPException(409 if row['status'] == 'TRÙNG' else 422, '; '.join(row['reasons']))
            member_id = insert_member(c, group, row, now)
            audit(c, u, 'ksk_member_added', 'ksk_member', member_id,
                  json.dumps({'group_id': group_id, 'source': 'tay'}))
            return {'id': member_id, 'member_id': member_id, 'visit_id': None, 'differences': row['differences']}

    @app.delete(prefix + '/groups/{group_id}/members/{member_id}')
    def remove_member(group_id: int, member_id: int, u=Depends(principal)):
        with write(u) as c:
            require_editable_roster(group_row(c, group_id))
            if c.execute('''SELECT 1 FROM ksk_admissions a JOIN ksk_members m ON m.id=a.member_id
                WHERE a.member_id=? AND m.group_id=?''', (member_id, group_id)).fetchone():
                raise HTTPException(409, 'Người đã tiếp nhận không thể bỏ khỏi danh sách')
            if c.execute('''SELECT 1 FROM ksk_m03_records r JOIN ksk_members m ON m.id=r.member_id
                WHERE r.member_id=? AND m.group_id=?''', (member_id, group_id)).fetchone():
                raise HTTPException(409, 'Người đã có hồ sơ Mẫu 03 không thể bỏ khỏi danh sách')
            if c.execute('SELECT 1 FROM ksk_absences WHERE member_id=? AND active=1', (member_id,)).fetchone():
                raise HTTPException(409, 'Hãy bỏ đánh dấu vắng trước khi bỏ người khỏi danh sách')
            if not c.execute('DELETE FROM ksk_members WHERE id=? AND group_id=?', (member_id, group_id)).rowcount:
                raise HTTPException(404, 'Không tìm thấy người trong đoàn')
            audit(c, u, 'ksk_member_removed', 'ksk_member', member_id, json.dumps({'group_id': group_id, 'source': 'tay'}))
            return {'id': member_id}

    @app.post(prefix + '/groups/{group_id}/admit')
    def receive(group_id: int, data: Admissions, u=Depends(principal)):
        with write(u) as c:
            return admit(c, group_row(c, group_id), data, u, audit, now, ensure_doctor)

    install_import(app, db, principal, require, write, audit, now)
