"""Individual passwords and revocable sessions; secure cookies in LAN mode."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Annotated
from fastapi import Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

COOKIE = '__Host-clinic'
CSRF_COOKIE = '__Host-clinic-csrf'
IDLE_MINUTES = 20
INVALID_SESSION = 'Hết hạn phiên hoặc không hợp lệ'


def pw_hash(password, salt):
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000).hex()
    return 'pbkdf2_sha256$600000$' + digest


def verify(password, salt, stored):
    # Legacy hashes only occur in local demo databases; new/reset passwords use 600k.
    actual = pw_hash(password, salt) if stored.startswith('pbkdf2_sha256$') else hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 260_000).hex()
    return hmac.compare_digest(actual, stored)


class Login(BaseModel):
    username: str = Field(min_length=2, max_length=40)
    password: str = Field(min_length=1, max_length=250)


def install_auth(app, db, lan, now):
    dummy_salt=secrets.token_hex(16)
    dummy_hash=pw_hash(secrets.token_urlsafe(32),dummy_salt)
    def log(c, uid, event):
        c.execute('INSERT INTO audit_log(user_id,event,object_type,created_at) VALUES(?,?,?,?)',
                  (uid, event, 'session', now()))

    @app.post('/api/login')
    def login(data: Login, request: Request, response: Response):
        denied = False
        # Expensive password hashing must not hold the clinic write/backup lock.
        with db() as c:
            candidate = c.execute('SELECT * FROM users WHERE username=? AND active=1', (data.username,)).fetchone()
        valid = verify(data.password, candidate['salt'], candidate['password_hash']) if candidate else verify(data.password, dummy_salt, dummy_hash)
        with db('access') as c:
            instant = datetime.now(timezone.utc)
            key = hashlib.sha256(data.username.casefold().encode()).hexdigest()
            if lan:
                # Serialize only this login name, retaining exact lockout counters.
                import psycopg
                previous_timeout = c.execute("SELECT current_setting('lock_timeout')").fetchone()[0]
                c.execute("SELECT set_config('lock_timeout', '250ms', true)")
                try:
                    c.execute('SELECT pg_advisory_xact_lock(?)', (-int(key[:15],16)-1,))
                except psycopg.errors.LockNotAvailable:
                    # The outer transaction rolls back; no attempt/session is changed.
                    raise HTTPException(503, 'Đang xử lý đăng nhập, thử lại', headers={'Retry-After': '1'}) from None
                c.execute("SELECT set_config('lock_timeout', ?, true)", (previous_timeout,))
                attempt = c.execute('SELECT * FROM login_attempts WHERE key=?', (key,)).fetchone()
                if attempt and attempt['locked_until'] > instant.isoformat():
                    raise HTTPException(429, 'Tạm khóa đăng nhập, thử lại sau 15 phút', headers={'Retry-After': '900'})
            u = c.execute('SELECT * FROM users WHERE username=? AND active=1', (data.username,)).fetchone()
            valid = (valid and candidate and u and candidate['id'] == u['id']
                     and candidate['password_hash'] == u['password_hash'] and candidate['salt'] == u['salt'])
            if valid and lan:
                # Rà #72: xếp hàng cùng khóa ghi toàn cục (LOCK_ID) của db(True) trước khi chạm dòng
                # users/sessions. Đặt lại/đổi mật khẩu chạy trong db(True) và giữ khóa đó từ câu đầu,
                # nên không thể đan xen với đoạn tạo phiên này -> không còn vòng chờ khóa chết nào.
                # Đến đây giao dịch đăng nhập chưa giữ khóa dòng nào, nên chờ khóa này không tạo vòng.
                import time
                from .database import LOCK_ID
                deadline = time.monotonic() + 5
                while not c.execute('SELECT pg_try_advisory_xact_lock(?)', (LOCK_ID,)).fetchone()[0]:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise HTTPException(503, 'Hệ thống đang bận, vui lòng thử lại', headers={'Retry-After': '1'})
                    time.sleep(min(.025, remaining))
            if valid:
                token = secrets.token_urlsafe(48)
                digest = hashlib.sha256(token.encode()).hexdigest()
                expires = (instant + timedelta(hours=8)).isoformat()
                account = ' FROM users WHERE id=? AND active=1 AND salt=? AND password_hash=?'
                verified = (u['id'], candidate['salt'], candidate['password_hash'])
                if lan:
                    # Giữ dòng tài khoản đến khi giao dịch kết thúc để lệnh đặt lại
                    # mật khẩu chạy sau phải thu hồi được cả phiên vừa tạo.
                    created = c.execute('INSERT INTO sessions(token_hash,user_id,expires_at,last_seen)'
                                        ' SELECT ?,id,?,?' + account + ' FOR SHARE',
                                        (digest, expires, instant.isoformat(), *verified))
                else:
                    created = c.execute('INSERT INTO sessions(token_hash,user_id,expires_at) SELECT ?,id,?' + account,
                                        (digest, expires, *verified))
                valid = created.rowcount == 1
            if not u or not valid:
                denied = True
                if lan:
                    failures = (attempt['failures'] if attempt and not attempt['locked_until'] else 0) + 1
                    until = (instant + timedelta(minutes=15)).isoformat() if failures >= 5 else ''
                    c.execute('INSERT INTO login_attempts(key,failures,locked_until) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET failures=excluded.failures,locked_until=excluded.locked_until', (key, failures, until))
                log(c, u['id'] if u else None, 'login_failed')
            else:
                if lan:
                    c.execute('DELETE FROM login_attempts WHERE key=?', (key,))
                c.execute('DELETE FROM sessions WHERE expires_at<=?', (now(),))
                if lan:
                    # Rotate the current browser session on each successful login.
                    previous = request.cookies.get(COOKIE)
                    if previous:
                        c.execute('DELETE FROM sessions WHERE token_hash=?', (hashlib.sha256(previous.encode()).hexdigest(),))
                roles = [r[0] for r in c.execute('SELECT role FROM user_roles WHERE user_id=? ORDER BY role', (u['id'],))]
                log(c, u['id'], 'login_succeeded')
                payload = {'user': {'id':u['id'],'username':u['username'],'name':u['full_name'],'roles':roles}}
                if lan:
                    options = dict(secure=True, samesite='strict', max_age=8*3600, path='/')
                    response.set_cookie(COOKIE, token, httponly=True, **options)
                    response.set_cookie(CSRF_COOKIE, secrets.token_urlsafe(32), httponly=False, **options)
                else:
                    payload['access_token'] = token
        # Commit failed-login counters and audit before returning an error.
        if denied:
            raise HTTPException(401, 'Sai tài khoản hoặc mật khẩu')
        return payload

    def authenticate(request, authorization, touch):
        token = request.cookies.get(COOKIE) if lan else (authorization[7:] if authorization and authorization.startswith('Bearer ') else None)
        if not token or len(token) < 48 or len(token) > 200:
            raise HTTPException(401, 'Cần đăng nhập')
        digest = hashlib.sha256(token.encode()).hexdigest()
        with db() as c:
            u = c.execute('SELECT users.*,sessions.expires_at' + (',sessions.last_seen' if lan else '') + ' FROM sessions JOIN users ON users.id=sessions.user_id WHERE token_hash=? AND expires_at>? AND active=1', (digest,now())).fetchone()
            if not u:
                raise HTTPException(401, INVALID_SESSION)
            if lan:
                if not u['last_seen'] or datetime.fromisoformat(u['last_seen']) < datetime.now(timezone.utc)-timedelta(minutes=IDLE_MINUTES):
                    raise HTTPException(401, 'Phiên hết hạn do không hoạt động')
            roles = [r[0] for r in c.execute('SELECT role FROM user_roles WHERE user_id=? ORDER BY role', (u['id'],))]
            result = {'id':u['id'],'username':u['username'],'name':u['full_name'],'roles':roles,'token_hash':digest}
        if lan and touch:
            try:
                with db('access') as c:
                    c.execute('UPDATE sessions SET last_seen=? WHERE token_hash=?', (now(),digest))
            except Exception:
                # Validate expiry above; skipping a busy touch never extends it.
                pass
        return result

    def principal(request: Request, authorization: Annotated[str | None, Header()] = None):
        """Người dùng đã đăng nhập; mỗi lần gọi tính là một thao tác, gia hạn phiên."""
        return authenticate(request, authorization, True)

    def peek(request: Request, authorization: Annotated[str | None, Header()] = None):
        """Như principal nhưng KHÔNG gia hạn phiên: chỉ dùng cho lệnh hỏi định kỳ
        (số đếm hàng chờ), để tự đăng xuất sau IDLE_MINUTES không thao tác vẫn đúng."""
        return authenticate(request, authorization, False)

    principal.peek = peek

    @app.get('/api/me')
    def me(u=Depends(principal)):
        return {k:v for k,v in u.items() if k != 'token_hash'}

    @app.post('/api/logout')
    def logout(response: Response, u=Depends(principal)):
        with db('access') as c:
            c.execute('DELETE FROM sessions WHERE token_hash=?', (u['token_hash'],))
            log(c, u['id'], 'logout')
        for cookie in (COOKIE, CSRF_COOKIE):
            response.delete_cookie(cookie, path='/', secure=True, httponly=cookie == COOKIE, samesite='strict')
        return {'ok':True}

    return principal
