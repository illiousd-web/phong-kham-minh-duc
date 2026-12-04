"""M0 through real HTTPS; same test runs on pinned Chromium 109 in CI."""
import base64
import hashlib
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import expect, sync_playwright

from .conftest import IDS, PASSWORDS, db
from .test_tls_chrome_compat import https_server as https_server  # pytest discovers this imported fixture.
from .browser_helpers import settle, pick, no_horizontal_scroll, show_queue_list


def test_m0_five_sections_keyboard_allergies_and_responsive(https_server, clients):
    reception = clients['reception']
    pid = reception.post('/api/patients', json={'full_name': 'Đặng Thị M0 giao diện giả lập', 'sex': 'Nữ',
        'date_of_birth': '1990-01-01', 'phone': '0900000109'}).json()['id']
    visits = []
    with db(True) as c:
        for _ in range(4):
            c.execute('INSERT INTO visits(patient_id,doctor_id,created_by,created_at) VALUES(?,?,?,?)',
                      (pid, IDS['doctor'], IDS['reception'], '2026-11-10T00:00:00+00:00'))
            visits.append(c.execute('SELECT last_insert_rowid()').fetchone()[0])
    with db(True) as c:
        c.execute("UPDATE visits SET created_at='2026-11-11T00:00:00+00:00' WHERE id=?",(visits[1],))
    with db(True) as c:
        c.execute("INSERT INTO charges(visit_id,label,amount,created_at) VALUES(?,'Khám giả lập M0',1000,'2026-11-10')",(visits[0],))
    import secrets
    receipt = clients['cashier'].post('/api/payments',json={'visit_id':visits[0],'amount':200,'method':'cash','idempotency_key':secrets.token_hex(16)})
    assert receipt.status_code == 201, receipt.text
    origin, certdir = https_server
    cert = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    pin = base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
    evidence = Path('test_evidence/m0'); evidence.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'), headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors-spki-list=' + pin])
        if os.getenv('MINHDUC_EXPECT_CHROMIUM_MAJOR'):
            assert browser.version.split('.')[0] == os.environ['MINHDUC_EXPECT_CHROMIUM_MAJOR']
        page = browser.new_page(viewport={'width': 1366, 'height': 900})
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('dialog', lambda dialog: dialog.accept())
        page.goto(origin)
        page.locator('[name="username"]').fill('test_doctor'); page.locator('[name="password"]').fill(PASSWORDS['doctor'])
        page.locator('[data-form="login"] button').click(); page.locator('.account-trigger').wait_for(); settle(page)
        # Date is explicit, independent of the clock on a CI runner.
        page.locator('[name="doctor_day"]').fill('10/11/2026')
        page.locator('[name="doctor_query"]').fill('dang thi m0 giao dien')
        page.locator('[data-form="doctor-filter"] button').click(); settle(page)
        assert page.locator('[data-kind="visit"][data-action="pick"]').count() == 3
        pick(page, 'visit', visits[0])
        with db() as c:
            before = dict(c.execute('SELECT version FROM visits WHERE id=?',(visits[0],)).fetchone())
            revisions = c.execute('SELECT COUNT(*) FROM clinical_revisions WHERE visit_id=?',(visits[0],)).fetchone()[0]
        page.locator('[name="doctor_day"]').fill('11/11/2026')
        page.locator('[data-form="doctor-filter"] button').click(); settle(page)
        expect(page.locator('#workspace')).to_contain_text('Chọn một lượt khám')
        page.keyboard.press('F2'); page.keyboard.press('F8')
        with db() as c:
            assert dict(c.execute('SELECT version FROM visits WHERE id=?',(visits[0],)).fetchone()) == before
            assert c.execute('SELECT COUNT(*) FROM clinical_revisions WHERE visit_id=?',(visits[0],)).fetchone()[0] == revisions
        pick(page, 'visit', visits[1])
        page.locator('[data-form="clinical"] [name="diagnosis"]').fill('Lưu đúng người bệnh B')
        with page.expect_response(lambda r: '/clinical' in r.url and r.request.method == 'PUT'):
            page.locator('[data-form="clinical"] button.btn').press('Space')
        settle(page)
        with db() as c:
            assert c.execute('SELECT diagnosis FROM visits WHERE id=?',(visits[1],)).fetchone()[0] == 'Lưu đúng người bệnh B'
        page.keyboard.press('F4')
        expect(page.locator('[name="doctor_query"]')).to_be_focused()
        page.locator('[name="doctor_query"]').fill('dang thi m0 giao dien')
        page.locator('[data-form="doctor-filter"] button').click(); settle(page)
        for width, vid in zip((1366, 1280, 900, 390), visits):
            page.set_viewport_size({'width': width, 'height': 900})
            show_queue_list(page)
            page.locator('[name="doctor_day"]').fill('11/11/2026' if vid==visits[1] else '10/11/2026')
            page.locator('[data-form="doctor-filter"] button').click(); settle(page)
            pick(page, 'visit', vid)
            expect(page.locator('.doctor-patient')).to_contain_text('Chưa khai thác' if width == 1366 else 'Thuốc A: phát ban')
            if width == 1366:
                page.locator('[data-action="edit-allergies"]').click()
                page.locator('[name="allergy_state"]').select_option('none')
                with page.expect_response(lambda r: '/allergies' in r.url and r.request.method == 'PUT') as saved:
                    page.locator('[data-form="allergies"] button.btn').click()
                assert saved.value.status == 200; settle(page)
                expect(page.locator('.doctor-patient')).to_contain_text('Không dị ứng')
                page.locator('[data-action="edit-allergies"]').click()
                expect(page.locator('#m0-dialog')).to_be_visible()
                page.keyboard.press('Escape'); expect(page.locator('#m0-dialog')).not_to_be_visible()
                page.locator('[data-action="edit-allergies"]').click()
                page.locator('[name="allergy_state"]').select_option('known')
                page.locator('[name="allergy_text"]').fill('Thuốc A: phát ban '+('giả lập dài '*140))
                with page.expect_response(lambda r: '/allergies' in r.url and r.request.method == 'PUT'):
                    page.locator('[data-form="allergies"] button.btn').click()
                settle(page)
                page.set_viewport_size({'width': 390, 'height': 844})
                warning = page.locator('.doctor-patient .allergy-warning')
                assert warning.evaluate('el=>el.scrollHeight>el.clientHeight')
                assert warning.bounding_box()['height'] < 180
                no_horizontal_scroll(page)
                page.set_viewport_size({'width': width, 'height': 900})
                page.locator('[data-action="edit-allergies"]').click()
                page.locator('[name="allergy_text"]').fill('Thuốc A: phát ban')
                with page.expect_response(lambda r: '/allergies' in r.url and r.request.method == 'PUT'):
                    page.locator('[data-form="allergies"] button.btn').click()
                settle(page)
                page.set_viewport_size({'width': width, 'height': 900})
            if width <= 480:
                expect(page.locator('[data-form="clinical"] [name="diagnosis"]')).not_to_be_editable()
                expect(page.locator('.r3-exam-dock')).to_be_hidden()
                page.set_viewport_size({'width': 900, 'height': 900})
            page.locator('[data-form="clinical"] [name="diagnosis"]').fill('Chẩn đoán giả lập M0')
            with page.expect_response(lambda r: '/clinical' in r.url and r.request.method == 'PUT') as saved:
                page.locator('[data-form="clinical"] button.btn').press('Space')
            assert saved.value.status == 200; settle(page)
            # KH_Kham.html shows five tabs and payment only as a read-only status.
            expect(page.locator('.doctor-tabs button')).to_have_count(5)
            strip = page.locator('.r3-progress')
            if vid == visits[0]:
                expect(strip).to_contain_text('Chờ thu')
                expect(strip).not_to_contain_text('200')
                expect(strip).not_to_contain_text('800')
            else:
                expect(strip).not_to_contain_text('Thu tiền')
            expect(strip.locator('button')).to_have_count(0)
            for target in ('exam', 'orders', 'results', 'rx', 'history'):
                page.locator(f'[data-action="doctor-tab"][data-target="{target}"]').click()
                expect(page.locator(f'#doctor-{target}')).to_be_visible()
                if target == 'rx':
                    expect(page.locator('#doctor-rx .allergy-warning')).to_contain_text('Thuốc A: phát ban')
                no_horizontal_scroll(page)
            page.locator('[data-action="doctor-tab"][data-target="exam"]').click()
            if width in (1366, 390):
                page.evaluate('window.scrollTo(0,0)')
                page.screenshot(path=str(evidence / f'doctor-{width}.png'), full_page=True)
            with page.expect_response(lambda r: '/complete' in r.url and r.request.method == 'POST') as completed:
                page.keyboard.press('F8')
                page.locator('#ui6-dialog [data-ui6-accept]').press('Space')
            assert completed.value.status == 200; settle(page)
            expect(page.locator('[data-form="clinical"] button.btn')).to_be_disabled()
        # A date-filtered completed visit remains selectable beyond the legacy
        # 100-item closed-history picker. No widening of clinical permissions.
        old_visits = []
        with db(True) as c:
            for _ in range(101):
                c.execute("INSERT INTO visits(patient_id,doctor_id,created_by,created_at,status) VALUES(?,?,?,?,'completed')",
                          (pid, IDS['doctor'], IDS['reception'], '2020-01-01T00:00:00+00:00'))
                old_visits.append(c.execute('SELECT last_insert_rowid()').fetchone()[0])
        show_queue_list(page)
        page.locator('[name="doctor_day"]').fill('01/01/2020')
        page.locator('[data-form="doctor-filter"] button').click(); settle(page)
        pick(page, 'visit', old_visits[0])
        expect(page.locator('[data-form="clinical"] [name="visit_id"]')).to_have_value(str(old_visits[0]))
        expect(page.locator('[data-form="clinical"] button.btn')).to_be_disabled()
        assert not errors
        browser.close()


def test_mobile_allergy_warning_scrolls_to_end():
    allergy = ('Thuốc thử: phát ban; ' * 20)[:300]
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
            headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage'],
        )
        page = browser.new_page(viewport={'width': 390, 'height': 844})
        page.set_content("""
            <div class="doctor-layout"><div class="doctor-record">
              <div class="doctor-sticky"><div class="doctor-patient">
                <div class="allergy-warning" tabindex="0" aria-label="Dị ứng thuốc">
                  <b>DỊ ỨNG:</b> <span></span>
                </div>
              </div></div>
            </div></div>
        """)
        page.add_style_tag(path=Path(__file__).resolve().parents[1] / 'app/static/styles.css')
        warning = page.locator('.doctor-sticky .allergy-warning')
        text = warning.locator('span')
        text.evaluate('(el, value) => { el.textContent = value; }', allergy)
        expect(text).to_have_text(allergy)
        expect(warning).to_have_css('overflow-y', 'auto')
        expect(warning).to_have_css('-webkit-line-clamp', 'none')
        visible, scrollable, full = warning.evaluate("""el => {
            const full = el.cloneNode(true);
            full.style.maxHeight = 'none';
            el.after(full);
            const heights = [el.clientHeight, el.scrollHeight, full.clientHeight];
            full.remove();
            return heights;
        }""")
        assert scrollable > visible
        assert scrollable == full
        warning.press('End')
        page.wait_for_function("""() => {
            const el = document.querySelector('.doctor-sticky .allergy-warning');
            return Math.abs(el.scrollHeight - el.clientHeight - el.scrollTop) <= 1;
        }""")
        no_horizontal_scroll(page)
        browser.close()


def test_stylesheet_braces_are_balanced():
    css = (Path(__file__).resolve().parents[1] / 'app/static/styles.css').read_text(encoding='utf-8')
    assert css.count('{') == css.count('}')
