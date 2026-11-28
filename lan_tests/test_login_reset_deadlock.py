"""Rà #72: đăng nhập lại bằng cookie cũ đan xen với đặt lại mật khẩu — hai kết nối PostgreSQL thật.

Hai trường hợp: tự đặt lại (vòng của lần rà #71) và quản trị đặt lại cho người khác (vòng Rin nêu khi rà #72).
Kết nối A mô phỏng đúng thứ tự khóa của POST /api/accounts/{id}/password (db(True)):
khóa ghi toàn cục -> require_current_roles (FOR KEY SHARE phiên cũ) -> UPDATE users -> DELETE sessions.
Kết nối B là đăng nhập thật qua API, chen vào giữa UPDATE users và DELETE sessions.
Tiêu chí (theo ChatGPT/Rin): không 40P01, không tạo phiên bằng mật khẩu cũ, phiên cũ không sống sót.
"""
import hashlib
import secrets
import threading
import time

import psycopg
import pytest

from app.auth import COOKIE, pw_hash
from app.accounts import AccountInput, create_account
from app.database import LOCK_ID, db
from .conftest import URL, client_for


@pytest.mark.parametrize('login_first', [True, False], ids=['dang-nhap-truoc', 'cap-nhat-truoc'])
@pytest.mark.parametrize('self_reset', [True, False], ids=['tu-dat-lai', 'quan-tri-dat-lai'])
def test_relogin_with_old_cookie_during_password_reset_no_deadlock(self_reset, login_first):
    password = secrets.token_urlsafe(24)
    username = 'deadlock_' + secrets.token_hex(4)
    with db(True) as c:
        uid = create_account(c, AccountInput(username=username, full_name='Tài khoản giả lập khóa chết',
                                             password=password, roles=['cashier']), pw_hash)
    client = client_for()
    assert client.post('/api/login', json={'username': username, 'password': password}).status_code == 200
    old_digest = hashlib.sha256(client.cookies[COOKIE].encode()).hexdigest()
    admin = client_for('admin')
    admin_digest = hashlib.sha256(admin.cookies[COOKIE].encode()).hexdigest()
    new_salt = secrets.token_hex(16)
    new_hash = pw_hash(secrets.token_urlsafe(24), new_salt)

    result = {}
    with psycopg.connect(URL, autocommit=True) as a:
        a.execute("SET deadlock_timeout = '200ms'")
        with a.transaction():
            a.execute('SELECT pg_advisory_xact_lock(%s)', (LOCK_ID,))
            # Tự đặt lại: require_current_roles khóa chính phiên cũ. Quản trị đặt lại cho người khác:
            # khóa phiên của quản trị (dòng khác), phiên cũ của người dùng để trống — vòng Rin nêu ở #72.
            actor = old_digest if self_reset else admin_digest
            a.execute('SELECT 1 FROM sessions WHERE token_hash=%s FOR KEY SHARE', (actor,))
            def relogin():
                try:
                    result['response'] = client.post('/api/login', json={'username': username, 'password': password})
                except Exception as error:  # noqa: BLE001 - ghi lại để khẳng định bên dưới
                    result['error'] = error
            worker = threading.Thread(target=relogin)
            update = ('UPDATE users SET salt=%s,password_hash=%s WHERE id=%s', (new_salt, new_hash, uid))
            if login_first:
                # Đăng nhập chạy trước UPDATE users (vòng lần rà #71: đăng nhập giữ users rồi chờ phiên cũ).
                worker.start()
                time.sleep(1.0)
                a.execute(*update)
            else:
                # UPDATE users trước, đăng nhập chen giữa UPDATE và DELETE (vòng Rin nêu khi rà #72).
                a.execute(*update)
                worker.start()
                time.sleep(1.0)
            a.execute('DELETE FROM sessions WHERE user_id=%s', (uid,))
        worker.join(30)
    assert not worker.is_alive()
    assert 'error' not in result, result.get('error')
    response = result['response']
    # 200: đăng nhập xong trọn trước khi đặt lại bắt đầu (phiên sau đó bị thu hồi); 401: mật khẩu đã đổi.
    # Không được 503/500 do khóa chết (40P01) hay hết giờ chờ.
    assert response.status_code in (200, 401), response.text
    with db() as c:
        assert not c.execute('SELECT 1 FROM sessions WHERE user_id=?', (uid,)).fetchone(), \
            'không được còn phiên nào (phiên cũ phải bị thu hồi, không tạo phiên bằng mật khẩu cũ)'
