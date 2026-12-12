from io import BytesIO
import json

from openpyxl import Workbook
import pytest

from app import database, main
from app.drug_key_migration import APPLIED, BACKUP, REVERTED, health, migrate_drug_keys
from app.m6_import import HEADERS
from scripts import install_health
from tests.test_m0 import RoleClient


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    path = tmp_path / 'legacy.sqlite3'
    monkeypatch.setattr(database, 'DB', path)
    monkeypatch.setattr(main, 'DB', path)
    main.init_db()
    with database.db(True) as c:
        c.executemany('''INSERT INTO drugs(name,strength,ingredient,brand_name,
                         name_key,strength_key,ingredient_key,brand_key) VALUES(?,?,?,?,?,?,?,?)''', [
            ('Thuốc\u00a0A\u200bB', '5\u200b mg', 'Đỏ', 'Hãng', 'thuoc\u00a0a\u200bb', '5\u200b mg', 'cũ', 'cũ'),
            ('Trùng', '1', '', '', 'tay1', '1', '', ''),
            ('Trù\u200bng', '1', '', '', 'tay2', '1', '', ''),
            ('Khác', '1', '', '', 'khac', '1', '', ''),
        ])
    return RoleClient('quantri')


def rows():
    with database.db() as c:
        return [dict(row) for row in c.execute('SELECT * FROM drugs ORDER BY id')]


def upload(client, name, strength):
    book = Workbook()
    sheet = book.active
    sheet.title = 'DanhMucThuoc'
    sheet.append(HEADERS)
    sheet.append([1, name, 'Đỏ', strength, '', '', '', '', '', ''])
    buf = BytesIO()
    book.save(buf)
    response = client.post('/api/drugs/import', data={'preview': 'false'},
                           files={'file': ('gia-lap.xlsx', buf.getvalue())})
    assert response.status_code == 200, response.text
    return response.json()


def test_upgrade_search_import_and_conflict(catalog):
    before = rows()
    main.init_db()
    after = rows()
    assert after[1:] == before[1:]
    assert after[0] == dict(before[0], name_key='thuoc ab', strength_key='5 mg', ingredient_key='do', brand_key='hang')
    for query in ('Thuốc AB', 'Đỏ', 'Hãng'):
        assert [r['id'] for r in catalog.get('/api/drugs', params={'q': query}).json()] == [1]
    main.init_db()
    assert rows() == after
    with database.db() as c:
        facts = {'drug_keys': health(c)}
        events = c.execute('SELECT * FROM audit_log WHERE event IN (?,?) ORDER BY id', (BACKUP, APPLIED)).fetchall()
        backup, summary = events
        assert backup['event'] == BACKUP and backup['object_id'] == 1
        assert json.loads(backup['details'])['old'] == ['thuoc\u00a0a\u200bb', '5\u200b mg', 'cũ', 'cũ']
        assert summary['created_at'] and summary['event'] == APPLIED
        details = json.loads(summary['details'])
        assert (details['changed'], details['skipped'], details['ids']) == (1, 2, [2, 3])
    report = install_health.render(install_health.evaluate(facts), facts)
    assert '[CẢNH BÁO] Trùng khóa thuốc cần xử lý tay' in report
    assert 'Đã chuẩn hóa 1 dòng' in report and '#2 Trùng' in report and '#3 Trù\u200bng' in report
    assert upload(catalog, 'Thuốc AB', '5 mg') == {'added': 0, 'updated': 1, 'skipped': 0}
    assert upload(catalog, 'Trùng', '1') == {'added': 0, 'updated': 0, 'skipped': 1}
    assert len(rows()) == 4 and rows()[1:] == before[1:]


def test_restore_only_saved_keys_and_reapply(catalog):
    before = rows()
    main.init_db()
    with database.db(True) as c:
        c.execute("UPDATE drugs SET notes='ghi chú' WHERE id=4")
        migrate_drug_keys(c, down=True)
        migrate_drug_keys(c, down=True)
        assert c.execute('SELECT COUNT(*) FROM audit_log WHERE event=?', (REVERTED,)).fetchone()[0] == 1
    before[3]['notes'] = 'ghi chú'
    assert rows() == before
    main.init_db()
    assert rows()[0]['name_key'] == 'thuoc ab'


def test_swap_and_refuse_overwrite_after_edit(catalog):
    with database.db(True) as c:
        c.execute("UPDATE drugs SET name_key='thuoc ab',strength_key='5 mg' WHERE id=4")
        c.execute("UPDATE drugs SET name_key='khac',strength_key='1' WHERE id=1")
    before = rows()
    main.init_db()
    assert rows()[0]['name_key'] == 'thuoc ab'
    with database.db(True) as c:
        migrate_drug_keys(c, down=True)
    assert rows() == before
    main.init_db()
    with database.db(True) as c:
        c.execute("UPDATE drugs SET name_key='mới' WHERE id=4")
    edited = rows()
    with pytest.raises(ValueError, match='đã thay đổi'), database.db(True) as c:
        migrate_drug_keys(c, down=True)
    assert rows() == edited
