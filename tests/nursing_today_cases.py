"""Shared SQLite/PostgreSQL coverage for the nurse's VN-day counter."""
from secrets import token_hex


def check_nursing_today(nurse, doctor, new_visit, nurse_id, db, monkeypatch):
    route = '/api/nurse/completed-today'
    assert doctor.get(route).status_code == 403
    # 01:00 ở Việt Nam, trong khi UTC vẫn là ngày trước.
    from datetime import datetime
    import app.workflows_v050 as workflows

    stamp = '2026-06-01T18:00:00+00:00'
    class FrozenDatetime(datetime):
        @classmethod
        def fromisoformat(cls, value):
            return datetime.fromisoformat(stamp)

    monkeypatch.setattr(workflows, 'datetime', FrozenDatetime)
    before = nurse.get(route)
    assert before.status_code == 200, before.text
    count = before.json()['count']

    def add(stamps, *, active=True, other_author=False):
        visit = new_visit()
        assigned = doctor.post(f'/api/visits/{visit}/nurses', json={'nurse_id': nurse_id})
        assert assigned.status_code == 201, assigned.text
        for timestamp in stamps:
            created = nurse.post(f'/api/visits/{visit}/care-notes',
                                 json={'content': 'Ghi nhận giả lập', 'request_key': token_hex(12)})
            assert created.status_code == 201, created.text
            with db(True) as c:
                c.execute('UPDATE nursing_notes SET created_at=? WHERE id=?', (timestamp, created.json()['id']))
                if other_author:
                    c.execute('UPDATE nursing_notes SET nurse_id=(SELECT doctor_id FROM visits WHERE id=?) WHERE id=?',
                              (visit, created.json()['id']))
        if not active:
            with db(True) as c:
                c.execute('UPDATE visit_nurses SET active=0 WHERE visit_id=? AND nurse_id=?', (visit, nurse_id))
        return visit

    start = '2026-06-01T17:00:00+00:00'
    last = '2026-06-02T16:59:59+00:00'
    add([])
    add([start], active=False)
    add([start], other_author=True)
    add(['2026-06-01T16:59:59+00:00'])
    add(['2026-06-02T17:00:00+00:00'])
    assert nurse.get(route).json() == {'count': count}
    add([start, last])
    add([last])
    assert nurse.get(route).json() == {'count': count + 2}
