"""Real HTTPS, configured resource-light worker, three isolated concurrent browser sessions."""
import base64
import hashlib
import os
from pathlib import Path
import ssl
import subprocess
import sys
import time
import httpx
import pytest
from playwright.sync_api import sync_playwright,expect
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from .conftest import ROOT,PASSWORDS,IDS,SERVICE,db
from .browser_helpers import settle,go,pick,send,submit,no_horizontal_scroll,show_queue_list
from .test_tls_chrome_compat import https_server as https_server  # pytest discovers this imported fixture.


def test_real_https_three_browser_roles_and_pdf():
    # Pricing and medicine data must exist before the clinician can order/prescribe.
    with db(True) as c:
        c.execute('INSERT INTO service_catalog(name,price) VALUES(?,?)',('Xét nghiệm HTTPS giả lập',42000))
        srv=c.execute('SELECT last_insert_rowid()').fetchone()[0]
        c.execute('INSERT INTO service_categories(service_id,category) VALUES(?,?)',(srv,'lab'))
        c.execute('INSERT INTO medicines(name,base_unit) VALUES(?,?)',('Thuốc HTTPS giả lập','viên'))
    certdir=ROOT/'certs'
    subprocess.run([sys.executable,'-m','scripts.create_lan_certificate','--name','minhduc.internal','--ip','127.0.0.1','--output',str(certdir)],check=True)
    env=os.environ.copy();env.update(CLINIC_TLS_CERT=str(certdir/'server.crt'),CLINIC_TLS_KEY=str(certdir/'server.key'))
    errors=[]
    origin=env['CLINIC_ORIGIN']
    log=ROOT/'https-server.log'
    with log.open('w') as output:
        server=subprocess.Popen([sys.executable,'-m','scripts.run_lan'],env=env,stdout=output,stderr=output)
        try:
            context=ssl.create_default_context(cafile=str(certdir/'ca.crt'))
            with httpx.Client(verify=context,trust_env=False,timeout=2) as probe:
                for _ in range(100):
                    if server.poll() is not None:pytest.fail(log.read_text())
                    try:
                        response=probe.get(origin+'/api/health')
                        if response.status_code==200:break
                    except (httpx.HTTPError,OSError):pass
                    time.sleep(0.1)
                else:pytest.fail('HTTPS server did not become ready')
                assert response.json()['mode']=='lan'
                assert response.headers['strict-transport-security']
            # Pin only this synthetic test server's public key in Chromium.
            cert=x509.load_pem_x509_certificate((certdir/'server.crt').read_bytes())
            spki=cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
            pin=base64.b64encode(hashlib.sha256(spki).digest()).decode()
            evidence=Path('test_evidence/lan');evidence.mkdir(parents=True,exist_ok=True)
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--ignore-certificate-errors-spki-list='+pin])
                contexts={r:browser.new_context(accept_downloads=True,viewport={'width':1440,'height':1000}) for r in ('reception','doctor','cashier','technician','pharmacy','admin')}
                pages={r:c.new_page() for r,c in contexts.items()}
                for role,page in pages.items():
                    page.on('pageerror',lambda err:errors.append(str(err)))
                    page.goto(origin,wait_until='networkidle')
                    page.locator('input[name="username"]').fill('test_'+role)
                    page.locator('input[name="password"]').fill(PASSWORDS[role])
                    page.locator('[data-form="login"] button').click()
                    page.locator('.account-trigger').wait_for(state='visible')
                    assert page.evaluate("sessionStorage.getItem('md_token')") is None
                    assert '__Host-clinic=' not in page.evaluate('document.cookie')
                # Mỗi vai trò vào thẳng màn hình công việc, chỉ thấy menu của mình, không còn menu mang số phiên bản.
                # S2b: admin xem kho có giá (mục 1 lệnh S2b)
                expected={'reception':['reception','prices','m6-list','m5-queue'],'doctor':['doctor','m6-list'],'cashier':['cashier'],'technician':['lab','m5-queue'],'pharmacy':['pharmacy','m6-list'],'admin':['admin','price-management','settings','m6-admin','m5-admin','s2e-reports','financial-settlements','stock','ksk']}
                for role,page in pages.items():
                    settle(page)
                    nav=page.locator('#navigation [data-action="navigate"]')
                    assert [nav.nth(i).get_attribute('data-page') for i in range(nav.count())]==expected[role]
                    assert 'v0.5' not in page.locator('#navigation').inner_text() and 'Quy trình' not in page.locator('#navigation').inner_text()
                    expect(page.locator('#workspace')).to_have_attribute('data-page',expected[role][0])
                # Bác sĩ đang mở màn hình khám, chưa bấm gì thêm.
                d=go(pages['doctor'],'doctor')
                r=pages['reception']
                # Lễ tân xem bảng giá dịch vụ chỉ đọc để báo giá.
                r=go(r,'prices')
                expect(r.locator('#workspace tr[data-search]').filter(has_text='Khám giả lập')).to_contain_text('150.000')
                assert r.locator('#workspace form').count()==0
                assert r.locator('#workspace button:not([data-r2-group])').count()==0
                r.locator('#price-filter').fill('xét nghiệm https')
                expect(r.locator('#workspace tr[data-search]:visible')).to_have_count(1)
                r=go(r,'reception')
                r.locator('#workspace summary').filter(has_text='Thêm bệnh nhân mới').click()
                r.locator('[data-form="patient"] [name="full_name"]').fill('Bệnh nhân giả lập HTTPS ba máy')
                r.locator('[data-form="patient"] [name="date_of_birth"]').fill('15/03/1985')
                r.locator('[data-form="patient"] [name="sex"]').select_option('Nữ')
                r.locator('[data-form="patient"] [name="phone"]').fill('0900000099')
                submit(r,'patient','Đã lưu bệnh nhân')
                # Bệnh nhân vừa tạo được chọn sẵn ở bước 2.
                expect(r.locator('#visit-step .patient-head')).to_contain_text('Bệnh nhân giả lập HTTPS ba máy')
                r.locator('[data-form="visit"] select[name="doctor_id"]').select_option(str(IDS['doctor']))
                r.on('request',lambda req:print('VISIT REQUEST',req.method,req.url))
                r.on('requestfailed',lambda req:print('VISIT FAILED',req.method,req.url,req.failure))
                r.on('pageerror',lambda err:print('VISIT PAGEERROR',str(err)))
                print('VISIT VALIDITY',r.locator('[data-form=visit]').evaluate("f=>({valid:f.checkValidity(),invalid:[...f.querySelectorAll(':invalid')].map(e=>({name:e.name,message:e.validationMessage})),buttons:[...f.querySelectorAll('button.btn')].map(b=>({text:b.textContent,type:b.type,disabled:b.disabled}))})"))
                vid=str(submit(r,'visit','Đã tiếp nhận lượt khám').json()['id'])
                expect(r.locator(f'[data-kind="intake"][data-id="{vid}"]').first).to_be_visible()
                # Số đếm Tiếp đón đúng bằng số dòng của hàng chờ Tiếp đón.
                rows=r.locator('#workspace [data-kind="intake"][data-format="pdf"]').count()
                expect(r.locator('#navigation [data-count="reception"]')).to_have_text(str(rows))
                # Số đếm tự cập nhật không cần bấm: mô phỏng lần hỏi định kỳ (cùng đường chạy khi quay lại tab).
                with db() as c:open_visits=c.execute("SELECT COUNT(*) FROM visits WHERE doctor_id=? AND status NOT IN ('completed','cancelled')",(IDS['doctor'],)).fetchone()[0]
                d.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                expect(d.locator('#navigation [data-count="doctor"]')).to_have_text(str(open_visits))
                expect(d.locator('#queue-news')).to_contain_text('Hàng chờ có thêm 1 việc mới')
                d.locator('#queue-news button').click();settle(d)
                pick(d,'visit',vid)
                d.locator('[data-form="clinical"] [name="chief_complaint"]').fill('Ghi khám giả lập HTTPS')
                d.locator('[data-form="clinical"] [name="diagnosis"]').fill('Chẩn đoán giả lập')
                d.locator('#v_pulse').fill('88')
                d.locator('#v_bp').fill('150/95')
                expect(d.locator('#vitals-flags')).to_contain_text('Huyết áp cao')
                d.locator('[data-form="clinical"] [name="follow_up"]').fill('01/01/2027')
                submit(d,'clinical','Đã lưu phiếu khám')
                expect(d.locator('#v_bp')).to_have_value('150/95')
                cash=go(pages['cashier'],'cashier')
                # Three authenticated browser contexts stay open together.
                for role in ('reception','doctor','cashier'):
                    assert pages[role].evaluate("fetch('/api/me').then(r=>r.status)")==200
                    pages[role].screenshot(path=str(evidence/(role+'.png')),full_page=True)
                d.locator('.doctor-tabs [data-target=orders]').click()
                d.locator('[data-form="order"] [name="service_id"]').select_option(label='Xét nghiệm – Xét nghiệm HTTPS giả lập')
                submit(d,'order','Đã lập chỉ định')
                tech=go(pages['technician'],'lab')
                tech.locator('[data-action="pick"][data-kind="order"]').filter(has_text='Xét nghiệm HTTPS giả lập').first.click();settle(tech)
                expect(tech.locator('#workspace .patient-head')).to_contain_text('Xét nghiệm HTTPS giả lập')
                tech.locator('[data-form="result"] [name="result_text"]').fill('Glucose | 9,2 | mmol/L | 3,9–5,6 | H\nKết luận: Kết quả giả lập HTTPS')
                submit(tech,'result','Đã chuyển kết quả')
                d=go(d,'doctor')
                d.locator('.doctor-tabs [data-target=orders]').click()
                send(d,d.locator('[data-action="approve"]').first,'Đã duyệt kết quả')
                with d.expect_download() as download:d.locator('[data-kind="lab"][data-format="pdf"]').first.click()
                download.value.save_as(str(evidence/'result.pdf'))
                d.locator('.doctor-tabs [data-target=rx]').click()
                d.get_by_text('Kê / cấp thuốc từ kho (quy trình hiện có)',exact=True).click()
                d.locator('[data-form="rx"] [name="quantity"]').fill('2')
                submit(d,'rx','Đã lưu đơn thuốc')
                with d.expect_download() as download:d.locator('[data-kind="rx"][data-format="pdf"]').first.click()
                download.value.save_as(str(evidence/'rx.pdf'))
                cash=go(cash,'cashier');pick(cash,'cash',vid)
                expect(cash.locator('[data-form="payment"] [name="amount"]')).to_have_value('192000')
                cash.locator('[data-form="payment"] [name="amount"]').fill('150000')
                submit(cash,'payment','Đã thu tiền')
                with cash.expect_download() as download:cash.locator('[data-action="export-receipt"]').first.click()
                download.value.save_as(str(evidence/'receipt.pdf'))
                for name in ('result.pdf','rx.pdf','receipt.pdf'):
                    assert (evidence/name).read_bytes().startswith(b'%PDF-'),name
                admin=pages['admin'];admin.locator('[data-form="account"]').wait_for()
                # Cài đặt: chỉ quản trị thấy; bật/tắt ứng trước lưu phía máy chủ.
                admin=go(admin,'settings')
                expect(admin.locator('[name="advance_payment"]')).not_to_be_checked()
                admin.locator('[name="advance_payment"]').check();submit(admin,'ui-settings','Đã lưu cài đặt')
                expect(admin.locator('[name="advance_payment"]')).to_be_checked()
                cash=go(cash,'cashier');pick(cash,'cash',vid)
                expect(cash.locator('#workspace summary').filter(has_text='Nhận tiền ứng trước')).to_have_count(1)
                admin.locator('[name="advance_payment"]').uncheck();submit(admin,'ui-settings','Đã lưu cài đặt')
                cash=go(cash,'cashier')
                expect(cash.locator('#workspace summary').filter(has_text='Nhận tiền ứng trước')).to_have_count(0)
                # Bác sĩ dùng được trên điện thoại 390px: không tràn ngang.
                d.set_viewport_size({'width':390,'height':844});d=go(d,'doctor')
                no_horizontal_scroll(d)
                # Existing teal/white styles and logo load through HTTPS.
                assert r.locator('img').first.evaluate('(img)=>img.complete && img.naturalWidth>0')
                assert not errors,errors
                for context in contexts.values():context.close()
                browser.close()
        finally:
            server.terminate()
            try:server.wait(timeout=10)
            except subprocess.TimeoutExpired:server.kill();server.wait()


@pytest.mark.parametrize('width', [1366, 390])
def test_u1r1_lost_connection_reload_and_http_error(https_server, width):
    origin, certdir = https_server
    cert = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    pin = base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'), headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors-spki-list=' + pin])
        try:
            page = browser.new_page(viewport={'width': width, 'height': 844})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(origin)
            page.locator('[name=username]').fill('test_technician')
            page.locator('[name=password]').fill(PASSWORDS['technician'])
            page.locator('[data-form=login] button').click()
            page.locator('.account-trigger').wait_for()
            settle(page)
            attempts = []

            def disconnected(route):
                attempts.append(route.request.url)
                route.abort('failed')

            page.route('**/api/orders', disconnected)
            page.locator('#navigation [data-page=lab]').click()
            settle(page)
            state = page.locator('.r4-state-error')
            expect(state).to_contain_text('Mất kết nối tới máy chủ phòng khám. Kiểm tra mạng LAN rồi bấm Tải lại.')
            assert len(attempts) == 1
            state.get_by_role('button', name='Tải lại', exact=True).click()
            settle(page)
            expect(state).to_be_visible()
            assert len(attempts) == 2
            page.unroute('**/api/orders', disconnected)
            state.get_by_role('button', name='Tải lại', exact=True).click()
            settle(page)
            expect(state).to_have_count(0)
            expect(page.locator('.r5-lab-hero')).to_have_css('background-color', 'rgb(0, 105, 199)')
            expect(page.locator('.r5-lab-hero h1')).to_have_text('Xét nghiệm')
            no_horizontal_scroll(page)
            evidence = Path('test_evidence/r5')
            evidence.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(evidence / f'lab-{width}.png'))

            def server_error(route):
                route.fulfill(status=500, json={'detail': 'Lỗi máy chủ giả lập R5'})

            page.route('**/api/orders', server_error)
            page.locator('#navigation [data-page=lab]').click()
            settle(page)
            expect(state).to_contain_text('Không thể tải trang: Lỗi máy chủ giả lập R5')
            expect(state).not_to_contain_text('Mất kết nối')
            page.unroute('**/api/orders', server_error)
            state.get_by_role('button', name='Tải lại', exact=True).click()
            settle(page)
            expect(state).to_have_count(0)
            # An internal TypeError must not be reported as a network failure.
            assert page.evaluate('navigator.onLine') is True
            page.evaluate("""async () => {
                const screen = SCREENS.lab;
                SCREENS.lab = () => { throw new TypeError('Lỗi JS nội bộ giả lập R5'); };
                try { await render(); } finally { SCREENS.lab = screen; }
            }""")
            settle(page)
            expect(state).to_contain_text('Không thể tải trang: Lỗi JS nội bộ giả lập R5')
            expect(state).not_to_contain_text('Mất kết nối')
            state.get_by_role('button', name='Tải lại', exact=True).click()
            settle(page)
            expect(state).to_have_count(0)
            assert not errors, errors
        finally:
            browser.close()


@pytest.mark.parametrize('width,height',[(1366,768),(390,844)])
def test_u1b_glass_login_and_shell(https_server,width,height):
    import re
    origin,certdir=https_server
    cert=x509.load_pem_x509_certificate((certdir/'server.crt').read_bytes())
    pin=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--ignore-certificate-errors-spki-list='+pin])
        try:
            page=browser.new_page(viewport={'width':width,'height':height});errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(origin)
            expect(page.locator('[data-form="login"]')).to_be_visible()
            expect(page.locator('html')).not_to_have_class(re.compile('fonts-pending'))
            expect(page.locator('.login-logo')).to_be_visible()
            assert abs(page.locator('.login-logo').bounding_box()['width']-(220 if width<=900 else 340))<1
            expect(page.locator('.login-logo')).to_have_attribute('src','/assets/MinhDuc_logo_trang.svg')
            assert page.locator('[name="username"]').locator('..').bounding_box()['height']>=56
            no_horizontal_scroll(page)
            evidence=Path('test_evidence/u1b');evidence.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=str(evidence/f'login-{width}.png'),full_page=True)
            page.locator('[name="username"]').fill('test_reception')
            page.locator('[name="password"]').fill(PASSWORDS['reception'])
            page.locator('[data-form="login"] button').click()
            expect(page.locator('.account-trigger')).to_be_visible();settle(page)
            expect(page.locator('.shell-header')).to_be_visible()
            assert page.locator('.shell-header').evaluate('e=>getComputedStyle(e).position')==('static' if width<=900 else 'sticky')
            active=page.locator('.navbutton[aria-current="page"]')
            assert active.evaluate('e=>getComputedStyle(e).backgroundColor')=='rgb(255, 255, 255)'
            no_horizontal_scroll(page)
            if width<=900:
                assert page.locator('#navigation').evaluate('e=>getComputedStyle(e).flexWrap')=='nowrap'
                assert page.locator('#navigation').evaluate('e=>e.scrollWidth>e.clientWidth')
            expect(page.locator('#toast')).to_be_hidden()
            page.screenshot(path=str(evidence/f'shell-{width}.png'),full_page=True)
            assert not errors,errors
        finally: browser.close()


@pytest.mark.parametrize('width,height',[(1366,768),(390,844)])
def test_u1b_doctor_tabs_remain_below_shell_after_scroll(https_server,clients,width,height):
    import secrets
    reception=clients['reception']
    patient=reception.post('/api/patients',json={'full_name':'Người bệnh sticky giả lập '+secrets.token_hex(4),'sex':'Nữ','date_of_birth':'1990-01-01','phone':'0900000000'})
    assert patient.status_code==201,patient.text
    pid=patient.json()['id']
    with db(True) as c:c.execute('UPDATE patients SET allergies=? WHERE id=?',('Dị ứng giả lập sticky',pid))
    visit=reception.post('/api/visits',json={'patient_id':pid,'doctor_id':IDS['doctor'],'service_id':SERVICE})
    assert visit.status_code==201,visit.text
    origin,certdir=https_server
    cert=x509.load_pem_x509_certificate((certdir/'server.crt').read_bytes())
    pin=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--ignore-certificate-errors-spki-list='+pin])
        try:
            page=browser.new_page(viewport={'width':width,'height':height})
            page.goto(origin)
            page.locator('[name="username"]').fill('test_doctor');page.locator('[name="password"]').fill(PASSWORDS['doctor'])
            page.locator('[data-form="login"] button').click();expect(page.locator('.account-trigger')).to_be_visible();settle(page)
            page.set_viewport_size({'width':390,'height':844})
            expect(page.locator('html')).to_have_css('--shell-h','0px')
            page.set_viewport_size({'width':1366,'height':768})
            page.set_viewport_size({'width':width,'height':height})
            pick(page,'visit',visit.json()['id'])
            expect(page.locator('.doctor-patient .allergy-warning')).to_contain_text('Dị ứng giả lập sticky')
            page.locator('.doctor-sticky').scroll_into_view_if_needed()
            start_scroll=page.evaluate('scrollY')
            page.evaluate('window.scrollBy(0,600)')
            expect(page.locator('#toast')).to_be_hidden()
            rectangles=page.evaluate('''()=>{
                const rect=s=>{const r=document.querySelector(s).getBoundingClientRect();return {top:r.top,bottom:r.bottom,left:r.left,right:r.right};};
                return {header:rect('.shell-header'),warning:rect('.doctor-patient .allergy-warning'),tabs:rect('.doctor-tabs'),offset:parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--shell-h')),scroll:scrollY};
            }''')
            assert rectangles['scroll']-start_scroll==600,rectangles
            # KH_Kham.html places the warning in the patient card, outside the tab bar.
            for key in ('tabs',):
                r=rectangles[key]
                assert 0<=r['top']<r['bottom']<=height,rectangles
                assert r['top']>=rectangles['header']['bottom'],rectangles
            if width<=900:
                assert rectangles['offset']==0
                expect(page.locator('.queue-item.current')).to_have_css('background-color','rgb(255, 255, 255)')
                expect(page.locator('.queue-item.current')).to_have_css('border-radius','28px')
                # U_DieuDuong.html:42 shows a 2px border on the selected queue card.
                expect(page.locator('.queue-item.current')).to_have_css('border-top-width','2px')
            else:assert rectangles['offset']>0
            no_horizontal_scroll(page)
            evidence=Path('test_evidence/u1b');evidence.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=str(evidence/f'doctor-sticky-{width}.png'))
            for target in page.locator('.doctor-tabs button').evaluate_all('es=>es.map(e=>e.dataset.target)'):
                tab=page.locator('.doctor-tabs button[data-target="'+target+'"]')
                tab.click()
                if target=='history': expect(page.locator('#patient-history h2')).to_be_visible()
                expect(tab).to_have_attribute('aria-current','true')
                heading=page.locator('#doctor-'+target+' h2, #doctor-'+target+' h3').first
                expect(heading).to_be_visible()
                geometry=heading.evaluate("e=>{const r=e.getBoundingClientRect(),sticky=document.querySelector('.doctor-sticky').getBoundingClientRect();return {top:r.top,bottom:r.bottom,stickyBottom:sticky.bottom,height:innerHeight};}")
                assert geometry['top']>=geometry['stickyBottom'] and geometry['bottom']<=geometry['height'],(target,geometry)
                page.evaluate("window.dispatchEvent(new Event('scroll'))")
                expect(tab).to_have_attribute('aria-current','true')
            page.locator('.doctor-tabs button[data-target="exam"]').click()
            expect(page.locator('.doctor-tabs button[data-target="exam"]')).to_have_attribute('aria-current','true')
            page.mouse.move(width-4,height-10)
            page.mouse.wheel(0,100000)
            expect(page.locator('.doctor-tabs button[data-target="exam"]')).to_have_attribute('aria-current','true')

        finally:browser.close()


@pytest.mark.parametrize('width,height',[(1366,768),(390,844)])
def test_u1c_doctor_queue_and_prescription(https_server,clients,width,height):
    import secrets
    reception=clients['reception']
    patient_name = ('Người bệnh U1c giả lập tên rất dài để kiểm dấu chấm lửng ' * 3) + secrets.token_hex(4)
    patient=reception.post('/api/patients',json={'full_name':patient_name,'sex':'Nữ','date_of_birth':'1990-01-01','phone':'0900000000'})
    assert patient.status_code==201,patient.text
    pid=patient.json()['id']
    with db(True) as c:c.execute('UPDATE patients SET allergies=? WHERE id=?',('Dị ứng giả lập sticky: '+('Chất giả lập gây dị ứng; '*12),pid))
    visit=reception.post('/api/visits',json={'patient_id':pid,'doctor_id':IDS['doctor'],'service_id':SERVICE})
    assert visit.status_code==201,visit.text
    origin,certdir=https_server
    cert=x509.load_pem_x509_certificate((certdir/'server.crt').read_bytes())
    pin=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--ignore-certificate-errors-spki-list='+pin])
        try:
            page=browser.new_page(viewport={'width':width,'height':height})
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            # Queue badges come from list flags, without reading clinical records.
            held=[];page.route('**/api/visits/*',lambda route:held.append(route))
            page.goto(origin)
            page.locator('[name="username"]').fill('test_doctor');page.locator('[name="password"]').fill(PASSWORDS['doctor'])
            page.locator('[data-form="login"] button').click();expect(page.locator('.account-trigger')).to_be_visible();settle(page)
            expect(page.locator('.doctor-waiting .queue-item').first).to_be_visible()
            assert held==[]
            page.unroute('**/api/visits/*')
            queued=page.locator(f'.queue-item[data-kind="visit"][data-id="{visit.json()["id"]}"]')
            queued.scroll_into_view_if_needed()
            expect(queued.locator('.waiting-allergy')).to_contain_text('Dị ứng')
            page.set_viewport_size({'width':390,'height':844})
            expect(page.locator('html')).to_have_css('--shell-h','0px')
            page.set_viewport_size({'width':1366,'height':768})
            page.set_viewport_size({'width':width,'height':height})
            pick(page,'visit',visit.json()['id'])
            expect(page.locator('.doctor-patient .allergy-warning')).to_contain_text('Dị ứng giả lập sticky')
            expect(page.locator('#toast')).to_be_hidden()
            if width>900:
                page.evaluate('window.scrollTo(0,1500)')
                waiting=page.locator('.doctor-waiting').bounding_box()
                assert waiting['y']>=0 and waiting['y']+waiting['height']<=height,waiting
            else:
                page.locator('.doctor-sticky').scroll_into_view_if_needed()
                assert page.locator('.doctor-sticky').bounding_box()['height']<=253
                expect(page.locator('.doctor-patient .allergy-warning')).to_contain_text('DỊ ỨNG')
                assert page.locator('[data-action="patient-details"]').evaluate("e=>!e.closest('.doctor-sticky')")
            show_queue_list(page)
            expect(page.locator('.queue-item.current .waiting-allergy')).to_contain_text('Dị ứng')
            # KH_XetNghiem.html:26 sets the queue number box to 44px.
            assert page.locator('.queue-item.current .queue-ticket').bounding_box()['width']==44
            # KetHopDT.html:32–34 gives the name its own flexible text column. UI-1 caps it at two lines.
            expect(page.locator('.queue-item.current .waiting-name')).to_have_css('-webkit-line-clamp', '2')
            expect(page.locator('.queue-item.current .waiting-name')).to_have_css('text-overflow', 'ellipsis')
            long_name = page.locator('.queue-item.current .waiting-name')
            expect(long_name).to_have_attribute('title', patient_name)
            assert long_name.evaluate('el => el.scrollHeight > el.clientHeight')
            if width <= 480:
                pick(page, 'visit', visit.json()['id'])
            no_horizontal_scroll(page)
            page.locator('.doctor-tabs [data-target="rx"]').click()
            expect(page.locator('[data-m6-form="rx"]')).to_be_visible()
            row=page.locator('.m6-row').first
            if width > 480:
                row.locator('[name="name"]').fill('Thuốc giả lập U1c')
                row.locator('[name="strength"]').fill('10 mg')
            else:
                expect(row.locator('[name="name"]')).not_to_be_editable()
                expect(row.locator('[name="strength"]')).not_to_be_editable()
            if width>900:
                positions=[row.locator('[name="'+key+'"]').bounding_box()['y'] for key in ('dose','frequency','days','quantity')]
                assert max(positions)-min(positions)<1,positions
            assert row.locator('[name="name"]').evaluate('e=>getComputedStyle(e).fontSize')=='16px'
            no_horizontal_scroll(page)
            assert not errors,errors
        finally:browser.close()


@pytest.mark.parametrize('width,height',[(1366,768),(390,844)])
def test_u1c_queue_allergy_flags_do_not_view_records(https_server,clients,width,height):
    import re
    import secrets
    from urllib.parse import urlsplit
    tag='Nhãn dị ứng giả lập '+secrets.token_hex(5)
    ids=[]
    allergies=[None,'Không dị ứng','   ','Chất giả lập A','Chất giả lập B','Chất giả lập C']
    for number,allergy in enumerate(allergies):
        data={'full_name':f'{tag} {number}','sex':'Nữ','date_of_birth':'1990-01-01','phone':'0900000000'}
        if number==3:
            data.update(document_type='passport',document_number='LAB'+secrets.token_hex(6))
        patient=clients['reception'].post('/api/patients',json=data)
        assert patient.status_code==201,patient.text
        pid=patient.json()['id']
        with db(True) as c:c.execute('UPDATE patients SET allergies=? WHERE id=?',(allergy,pid))
        response=clients['reception'].post('/api/visits',json={
            'patient_id':pid,'doctor_id':IDS['doctor'],'service_id':SERVICE})
        assert response.status_code==201,response.text
        ids.append(response.json()['id'])
    def viewed():
        marks=','.join('?' for _ in ids)
        with db() as c:
            return [r['object_id'] for r in c.execute(
                f"SELECT object_id FROM audit_log WHERE event='clinical_viewed' AND user_id=? AND object_type='visit' AND object_id IN ({marks})",
                (IDS['doctor'],*ids))]
    def document_views():
        with db() as c:
            return c.execute(
                "SELECT COUNT(*) FROM audit_log WHERE event='patient_document_viewed' AND user_id=?",
                (IDS['doctor'],),
            ).fetchone()[0]
    assert viewed()==[]
    before_document_views = document_views()
    origin,certdir=https_server
    cert=x509.load_pem_x509_certificate((certdir/'server.crt').read_bytes())
    pin=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--ignore-certificate-errors-spki-list='+pin])
        try:
            if os.getenv('MINHDUC_EXPECT_CHROMIUM_MAJOR'):
                assert browser.version.split('.')[0] == os.environ['MINHDUC_EXPECT_CHROMIUM_MAJOR']
            page=browser.new_page(viewport={'width':width,'height':height})
            details=[]
            page.on('request',lambda request:details.append(request.url) if re.fullmatch(r'/api/visits/\d+',urlsplit(request.url).path) else None)
            patient_requests=[]
            page.on('request',lambda request:patient_requests.append(int(urlsplit(request.url).path.rsplit('/',1)[1]))
                    if re.fullmatch(r'/api/patients/\d+',urlsplit(request.url).path) else None)
            queue_requests = []
            page.on('request', lambda request: queue_requests.append(request.url)
                    if urlsplit(request.url).path == '/api/doctor/queue' else None)
            page.goto(origin)
            page.locator('[name="username"]').fill('test_doctor');page.locator('[name="password"]').fill(PASSWORDS['doctor'])
            page.locator('[data-form="login"] button').click();expect(page.locator('.account-trigger')).to_be_visible();settle(page)
            assert len(queue_requests) == 1
            assert patient_requests == []
            assert document_views() == before_document_views
            queue_requests.clear()
            page.locator('[name="doctor_query"]').fill(tag)
            page.locator('[data-form="doctor-filter"] button').click();settle(page)
            cards=page.locator('.doctor-waiting .queue-item')
            expect(cards).to_have_count(6)
            for i in range(6):cards.nth(i).scroll_into_view_if_needed()
            labels=page.locator('.doctor-waiting .waiting-allergy').filter(has_text='Dị ứng')
            assert viewed()==[]
            expect(labels).to_have_count(3)
            assert details==[]
            assert len(queue_requests) == 1
            assert patient_requests == []
            assert document_views() == before_document_views
            # THIET_KE_UI.md §5.2 and §7c2 require the original allergy text on the chip.
            assert labels.evaluate_all('es => es.map(e => e.title)') == allergies[3:]
            pick(page,'visit',ids[3])
            expect(page.locator('.doctor-patient .allergy-warning')).to_contain_text('Chất giả lập A')
            assert viewed()==[ids[3]]
            assert len(details)==1 and urlsplit(details[0]).path==f'/api/visits/{ids[3]}'
        finally:browser.close()
    for path in ('/api/visits','/api/doctor/queue?q='+tag):
        response=clients['doctor'].get(path)
        assert response.status_code==200,response.text
        payload=response.json()
        rows=payload['visits'] if isinstance(payload,dict) else payload
        selected={r['id']:r for r in rows if r['id'] in ids}
        assert set(selected)==set(ids)
        assert [selected[i]['has_allergy'] for i in ids]==[0,0,0,1,1,1]
        for ident, allergy in zip(ids, allergies):
            row = selected[ident]
            assert 'allergies' not in row and 'patient_allergies' not in row
            if path.startswith('/api/doctor/queue') and allergy in allergies[3:]:
                assert row['allergy_text'] == allergy
            else:
                assert 'allergy_text' not in row
                assert not any(value in str(row) for value in allergies[3:])
    rows=clients['reception'].get('/api/visits').json()
    selected=[r for r in rows if r['id'] in ids]
    assert len(selected)==6
    assert all({'has_allergy', 'allergies', 'patient_allergies', 'allergy_state', 'allergy_text'}.isdisjoint(r)
               for r in selected)


@pytest.mark.parametrize('width,height',[(1366,768),(390,844)])
@pytest.mark.parametrize('role_name',['reception','doctor','cashier'])
def test_u1r1_shared_shell(https_server,clients,width,height,role_name):
    origin,certdir=https_server
    cert=x509.load_pem_x509_certificate((certdir/'server.crt').read_bytes())
    pin=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--ignore-certificate-errors-spki-list='+pin])
        try:
            page=browser.new_page(viewport={'width':width,'height':height})
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            # Synthetic nonzero counts exercise the visible badge even on an empty database.
            def badge_counts(route):
                route.fulfill(json={key:1 for key in ('reception','doctor','cashier','prices','m6-list','m5-queue')})
            page.route('**/api/queue-counts',badge_counts)
            page.goto(origin)
            expect(page.locator('[data-form=login]')).to_be_visible()
            expect(page.locator('.glass-small-copy')).to_have_count(0)
            expect(page.locator('.trial-strip')).to_be_visible()
            expect(page.locator('.trial-strip')).to_have_css('font-size','13px')
            expect(page.locator('.trial-strip')).to_contain_text('Chưa được thẩm định')
            if width<=900:
                assert page.locator('.trial-strip').evaluate("e=>{const s=getComputedStyle(e);return e.scrollWidth<=e.clientWidth && e.clientHeight-parseFloat(s.paddingTop)-parseFloat(s.paddingBottom)<=36}")
            page.evaluate("document.fonts.load('900 40px \"Be Vietnam Pro\"','Phòng khám')")
            assert page.evaluate("document.fonts.check('900 40px \"Be Vietnam Pro\"','Phòng khám')")
            assert page.evaluate("performance.getEntriesByType('resource').some(r=>r.name.includes('/assets/fonts/')&&r.name.includes('900-normal.woff2'))")
            evidence=Path('test_evidence/u1r1');evidence.mkdir(parents=True,exist_ok=True)
            no_horizontal_scroll(page)
            page.screenshot(path=str(evidence/f'login-{role_name}-{width}.png'))
            page.locator('[name=username]').fill('test_'+role_name)
            page.locator('[name=password]').fill(PASSWORDS[role_name])
            page.locator('[data-form=login] button').click()
            expect(page.locator('.account-trigger')).to_be_visible();settle(page)
            expect(page.locator('#navigation .badge').first).to_be_visible()
            for badge in page.locator('#navigation .badge:visible').all():
                expect(badge).to_have_css('background-color','rgb(180, 35, 24)')
                assert badge.evaluate('e=>e.getBoundingClientRect().height>=24')
            expect(page.locator('.trial-strip')).to_have_css('font-size','13px')
            expect(page.locator('.glass-small-copy')).to_have_count(0)
            if width<=900:
                toast=page.locator('#toast').bounding_box();nav=page.locator('#navigation').bounding_box()
                assert toast and toast['y']>=0 and toast['y']+toast['height']<=nav['y'],(toast,nav)
            page.emulate_media(media='print')
            expect(page.locator('.card').first).to_have_css('background-color','rgb(255, 255, 255)')
            expect(page.locator('.card').first).to_have_css('box-shadow','none')
            expect(page.locator('.card').first).to_have_css('backdrop-filter','none')
            page.emulate_media(media='screen')
            expect(page.locator('.sidebar, aside.sidebar')).to_have_count(0)
            expect(page.locator('.eyebrow')).to_have_count(0)
            expect(page.locator('.trial-strip')).to_contain_text('Bản thử nghiệm')
            expect(page.locator('.trial-strip')).to_contain_text('Chưa được thẩm định')
            if width<=900:
                nav=page.locator('#navigation')
                expect(nav).to_have_css('position','fixed')
                box=nav.bounding_box();assert abs(box['x']-16)<1 and abs(box['y']+box['height']-(height-22))<1
                assert page.locator('.trial-strip').evaluate("e=>{const s=getComputedStyle(e);return e.scrollWidth<=e.clientWidth && e.clientHeight-parseFloat(s.paddingTop)-parseFloat(s.paddingBottom)<=36}")
            expect(page.locator('.shell-header img')).to_have_attribute('src','/assets/MinhDuc_logo_mau.svg')
            active=page.locator('#navigation [aria-current=page]')
            expect(active).to_have_css('background-color','rgb(255, 255, 255)')
            assert page.locator('#navigation').evaluate("e=>getComputedStyle(e).flexWrap==='nowrap'")
            assert page.locator('#navigation [data-action=navigate]').evaluate_all('es=>es.map(e=>e.dataset.page)')==page.evaluate('menus[role()].map(p=>p[0])')
            assert page.locator('#navigation [data-count]').count()==page.locator('#navigation [data-action=navigate]').count()
            expect(page.locator('body')).to_have_css('background-image','none')
            expect(page.locator('body')).to_have_css('background-color','rgb(243, 249, 246)')
            expect(page.locator('.card').first).to_have_css(
                'box-shadow','rgba(11, 31, 23, 0.06) 0px 1px 2px 0px, rgba(11, 31, 23, 0.05) 0px 4px 12px 0px'
            )
            page.locator('.account-trigger').click()
            expect(page.locator('#logout')).to_be_visible()
            page.locator('#change-password').click();settle(page)
            expect(page.locator('[data-form=password]')).to_be_visible()
            page.locator('#navigation [data-action=navigate]').first.click();settle(page)
            expect(page.locator('#toast')).to_be_hidden()
            no_horizontal_scroll(page)
            page.screenshot(path=str(evidence/f'{role_name}-{width}.png'))
            if width<=900:
                page.evaluate('window.scrollTo(0,document.documentElement.scrollHeight)')
                footer=page.locator('footer').bounding_box();nav=page.locator('#navigation').bounding_box()
                assert footer['y']+footer['height']<=nav['y'],(footer,nav)
            page.locator('.account-trigger').click();page.locator('#logout').click()
            expect(page.locator('[data-form=login]')).to_be_visible()
            assert not errors,errors
        finally:browser.close()


@pytest.mark.parametrize('width,height',[(1366,768),(390,844)])
def test_u1r2_reception_prices_login_password(https_server,clients,width,height):
    import secrets
    origin,certdir=https_server
    cert=x509.load_pem_x509_certificate((certdir/'server.crt').read_bytes())
    pin=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
    evidence=Path('test_evidence/u1r2');evidence.mkdir(parents=True,exist_ok=True)
    def check(page,name):
        no_horizontal_scroll(page)
        small=page.locator('#workspace *').evaluate_all("es=>es.filter(e=>e.getClientRects().length&&e.textContent.trim()&&parseFloat(getComputedStyle(e).fontSize)<13).map(e=>[e.tagName,e.className,getComputedStyle(e).fontSize])")
        assert not small,small
        page.screenshot(path=str(evidence/f'{name}-{width}.png'),full_page=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--ignore-certificate-errors-spki-list='+pin])
        try:
            page=browser.new_page(viewport={'width':width,'height':height})
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(origin);expect(page.locator('[data-form=login]')).to_be_visible()
            expect(page.locator('.r2-login-brand img')).to_have_attribute('src','/assets/MinhDuc_logo_trang.svg')
            check(page,'login')
            page.locator('[name=username]').fill('test_reception');page.locator('[name=password]').fill(PASSWORDS['reception'])
            page.locator('[data-form=login] button').click();expect(page.locator('.account-trigger')).to_be_visible();settle(page)
            rows=clients['reception'].get('/api/visits').json()
            for status in ['waiting','in_progress']:
                expect(page.locator(f'[data-r2-stat={status}] strong')).to_have_text(str(sum(v['status']==status for v in rows)))
            expect(page.locator('[data-r2-stat=completed]')).to_have_count(0)
            patient_requests=[]
            def many_patients(route):
                patient_requests.append(route.request.url)
                route.fulfill(json=[{'id':900000+i,'code':f'GIA{i}','full_name':f'Người giả lập {i}','sex':'Nữ','date_of_birth':'1990-01-01','phone':'0900000345'} for i in range(65)])
            page.route('**/api/patients',many_patients)
            go(page,'prices');expect(page.locator('[data-r2-group]')).to_have_count(0);go(page,'reception')
            expect(page.locator('[data-r2-patient-card]:visible')).to_have_count(30)
            calls=len(patient_requests);page.locator('[data-r2-more]').click()
            expect(page.locator('[data-r2-patient-card]:visible')).to_have_count(60)
            page.locator('[data-r2-more]').click();expect(page.locator('[data-r2-patient-card]:visible')).to_have_count(65)
            expect(page.locator('[data-r2-more]')).to_be_hidden();assert len(patient_requests)==calls
            page.unroute('**/api/patients',many_patients);go(page,'prices');go(page,'reception')
            page.keyboard.press('F2');expect(page.locator('#search-patients')).to_be_focused()
            expect(page.locator('[data-r2-new]')).to_have_css('background-color','rgb(0, 130, 73)')
            page.locator('[data-r2-new]').hover()
            expect(page.locator('[data-r2-new]')).to_have_css('background-color','rgb(0, 100, 56)')
            page.locator('[data-r2-new]').click()
            form=page.locator('[data-form=patient]');name='Người bệnh giả lập R2 '+secrets.token_hex(4)
            form.locator('[name=full_name]').fill(name);form.locator('[name=date_of_birth]').fill('01/01/1990');form.locator('[name=sex]').select_option('Nữ');form.locator('[name=phone]').fill('0900000345')
            form.locator('button.btn').click();settle(page)
            expect(page.locator('[data-form=visit]')).to_be_visible()
            check(page,'reception')
            dock=page.locator('.r2-dock').bounding_box();assert dock and dock['y']>=0 and dock['y']+dock['height']<=height
            if width<=900:
                nav=page.locator('#navigation').bounding_box();assert dock['y']+dock['height']<=nav['y']
            page.evaluate('window.scrollTo(0,document.documentElement.scrollHeight)')
            footer=page.locator('footer').bounding_box();assert footer['y']+footer['height']<=dock['y'],(footer,dock)
            with page.expect_response(lambda r:r.url.endswith('/api/visits') and r.request.method=='POST') as created:
                page.locator('[data-form=visit] button[type=submit]').click()
            assert created.value.status==201
            vid=created.value.json()['id'];settle(page)
            state = page.evaluate("async id => (await fetch('/api/visits/' + id + '/settlement')).json()", vid)
            assert state['billing'] == {'due': None, 'refund_due': None}
            assert state['payment_status'] == 'restricted'
            expect(page.locator('#workspace')).to_be_visible()
            assert 'Còn phải thu' not in page.locator('#workspace').inner_text()
            assert not errors, errors
            assert any(v['id']==vid for v in clients['reception'].get('/api/visits').json())
            go(page,'prices');check(page,'prices')
            services=clients['reception'].get('/api/services').json()
            for key,n in [('services',len(services)),('fixed',sum(not x['price_at_collection'] for x in services)),('collection',sum(bool(x['price_at_collection']) for x in services))]:
                expect(page.locator(f'[data-r2-stat={key}] strong')).to_have_text(str(n))
            assert page.locator('#workspace [data-form]').count()==0
            page.locator('#price-filter').fill('không có dịch vụ giả lập này');expect(page.locator('tr[data-search]:visible')).to_have_count(0)
            page.locator('#price-filter').fill('');expect(page.locator('tr[data-search]:visible').first).to_be_visible()
            page.locator('.account-trigger').click();page.locator('#change-password').click();settle(page)
            f=page.locator('[data-form=password]');f.locator('[name=current_password]').fill('mat-khau-cu');f.locator('[name=new_password]').fill('mat-khau-moi-gia-lap');f.locator('[name=confirm_password]').fill('mat-khau-moi-gia-lap')
            expect(f.locator('[data-r2-check][data-passed=true]')).to_have_count(3)
            f.locator('[name=confirm_password]').fill('khac');expect(f.locator('[data-r2-check=match]')).to_have_attribute('data-passed','false')
            posts=[];page.on('request',lambda req:posts.append(req.url) if req.method=='POST' and req.url.endswith('/api/password') else None)
            f.locator('button.btn').click()
            expect(f.locator('[role=alert]')).to_contain_text('Hai ô mật khẩu mới không khớp')
            assert not posts
            expect(page.locator('[data-r2-stat=completed]')).to_have_count(0)
            check(page,'password');assert not errors,errors
        finally:browser.close()


@pytest.mark.parametrize('width,height', [(390, 844), (1366, 768)])
def test_u1r2_manager_reception_sees_waiting_visit(https_server, clients, visit, width, height):
    import secrets

    name = 'kham_kiem_nhiem_' + secrets.token_hex(4)
    password = secrets.token_urlsafe(24)
    account = clients['admin'].post('/api/accounts', json={
        'username': name, 'password': password, 'full_name': 'Quản lý kiêm lễ tân giả lập',
        'roles': ['manager', 'reception'],
    })
    assert account.status_code == 201, account.text
    patient = clients['reception'].get(f'/api/visits/{visit}').json()
    origin, certdir = https_server
    cert = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    public_key = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(hashlib.sha256(public_key).digest()).decode()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
            args=['--no-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors-spki-list=' + pin])
        try:
            page = browser.new_page(viewport={'width': width, 'height': height})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(origin)
            page.locator('[name=username]').fill(name)
            page.locator('[name=password]').fill(password)
            page.locator('[data-form=login] button').click()
            expect(page.locator('.account-trigger')).to_be_visible()
            page.locator('[name=role_switch]').select_option('reception')
            with page.expect_response(lambda response: response.url == origin + '/api/visits') as response:
                go(page, 'reception')
            row = next(row for row in response.value.json() if row['id'] == visit)
            for field in ('patient_id', 'patient_code', 'patient_name'):
                assert row[field] == patient[field]
            waiting = page.locator('.r2-reception article').filter(has_text=f'#{visit} ·')
            expect(waiting).to_contain_text(patient['patient_name'])
            expect(waiting).to_contain_text('Chờ khám')
            no_horizontal_scroll(page)
            if width == 390:
                nav = page.locator('#navigation')
                nav.evaluate('nav => { nav.scrollLeft = 0; }')
                expect(nav.get_by_text('Vai trò đang dùng', exact=True)).to_be_visible()
                geometry = nav.evaluate("""nav => {
                    const inner = {left: nav.clientLeft, top: nav.clientTop,
                        width: nav.clientWidth, height: nav.clientHeight};
                    const box = nav.getBoundingClientRect();
                    const label = nav.querySelector('label[for=role_switch]');
                    const range = document.createRange();
                    range.selectNodeContents(label);
                    const text = range.getBoundingClientRect();
                    return {
                        height: box.height,
                        labelFits: range.getClientRects().length === 1
                            && text.left >= box.left + inner.left
                            && text.right <= box.left + inner.left + inner.width
                            && text.top >= box.top + inner.top
                            && text.bottom <= box.top + inner.top + inner.height,
                    };
                }""")
                assert geometry['height'] <= 76, geometry
                assert geometry['labelFits'], geometry
                page.evaluate('window.scrollTo(0, document.documentElement.scrollHeight)')
                clearance = page.locator('footer').evaluate("""footer =>
                    document.querySelector('#navigation').getBoundingClientRect().top
                    - footer.getBoundingClientRect().bottom
                """)
                assert clearance >= 16, clearance
            assert not errors, errors
        finally:
            browser.close()


def test_ui_0b_search_border_feedback_and_pill_spacing():
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
            headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage'],
        )
        page = browser.new_page(viewport={'width': 390, 'height': 844})
        page.set_content("""
            <section class="r2-hero"><form class="searchbar"><input id="search-patients"></form></section>
            <section class="r2-hero r2-ink"><input id="price-filter"></section>
            <div class="notice">Bản thử nghiệm</div>
            <div class="r2-field-error">Lỗi nhập liệu</div>
            <div class="r3-rx-form"><div class="m6-row">
                <div class="notice">Cảnh báo kê đơn</div>
                <div class="m6-errors">Lỗi dòng thuốc</div>
            </div><div class="m6-error">Lỗi đơn thuốc</div></div>
            <div class="r2-service-pills"><button>Khám</button><button>Xét nghiệm</button></div>
            <div class="r2-price-tabs"><button>Tất cả</button><button>Giá cố định</button></div>
        """)
        page.add_style_tag(path=Path(__file__).resolve().parents[1] / 'app/static/styles.css')
        for field in ('#search-patients', '#price-filter'):
            control = page.locator(field)
            expect(control).to_have_css('border-top-color', 'rgb(111, 143, 126)')
            ratios = control.evaluate("""el => {
                const luminance = rgb => rgb.match(/\\d+/g).map(Number).reduce((sum, byte, i) => {
                    const value = byte / 255;
                    const linear = value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
                    return sum + [0.2126, 0.7152, 0.0722][i] * linear;
                }, 0);
                const style = getComputedStyle(el);
                const border = luminance(style.borderTopColor);
                return [style.backgroundColor, getComputedStyle(document.body).backgroundColor].map(color => {
                    const background = luminance(color);
                    return (Math.max(border, background) + 0.05) / (Math.min(border, background) + 0.05);
                });
            }""")
            assert min(ratios) >= 3, (field, ratios)
        for message in page.locator('.notice, .r2-field-error, .m6-error, .m6-errors').all():
            expect(message).to_have_css('font-size', '14px')
        for group in ('.r2-service-pills', '.r2-price-tabs'):
            assert page.locator(group).evaluate('el => parseFloat(getComputedStyle(el).columnGap)') >= 8
        browser.close()


@pytest.fixture
def ui6_page(https_server):
    origin, certdir = https_server
    cert = x509.load_pem_x509_certificate((certdir / 'server.crt').read_bytes())
    key = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(hashlib.sha256(key).digest()).decode()
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv('CHROMIUM_PATH', '/usr/bin/chromium'),
            headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors-spki-list=' + pin],
        )
        major = os.getenv('MINHDUC_EXPECT_CHROMIUM_MAJOR')
        if major:
            assert browser.version.split('.')[0] == major
        page = browser.new_page(viewport={'width': 390, 'height': 844})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))

        def login(role):
            page.goto(origin)
            page.locator('[name=username]').fill('test_' + role)
            page.locator('[name=password]').fill(PASSWORDS[role])
            page.locator('[name=password]').press('Enter')
            expect(page.locator('#workspace')).to_have_attribute('data-page', 'lab' if role == 'technician' else role)
            settle(page)
            return page

        yield login
        assert not errors, errors
        browser.close()


def test_ui6_save_duplicate_error_and_offline(ui6_page):
    page = ui6_page('reception')
    page.locator('summary').filter(has_text='Thêm bệnh nhân mới').click()
    form = page.locator('[data-form=patient]')
    name = form.locator('[name=full_name]')
    name.fill('Người bệnh giả lập UI-6')
    form.locator('[name=date_of_birth]').fill('01/01/1991')
    form.locator('[name=sex]').select_option('Nữ')
    form.locator('[name=phone]').fill('0900000610')
    button = form.locator('button.btn').last
    pending = []
    page.route('**/api/patients', lambda route: pending.append(route) if route.request.method == 'POST' else route.continue_())

    with page.expect_request(lambda request: request.method == 'POST' and request.url.endswith('/api/patients')):
        name.press('Enter')
    expect(button).to_be_disabled()
    expect(button).to_contain_text('Đang lưu…')
    name.press('Enter')
    form.evaluate('(form) => form.requestSubmit()')
    assert len(pending) == 1
    pending[0].fulfill(status=500, json={'detail': 'Lỗi lưu giả lập'})
    expect(form.locator('xpath=following-sibling::*[1]')).to_contain_text('Không lưu được. Lỗi lưu giả lập')
    expect(name).to_have_value('Người bệnh giả lập UI-6')
    expect(button).to_be_enabled()

    page.context.set_offline(True)
    button.click()
    expect(page.locator('#ui6-connection')).to_contain_text('Mất kết nối máy chủ')
    expect(name).to_have_value('Người bệnh giả lập UI-6')
    assert len(pending) == 1
    page.context.set_offline(False)
    page.locator('#ui6-connection button').click()
    expect(page.locator('#ui6-connection')).to_contain_text('Đã kết nối lại')
    page.unroute('**/api/patients')
    with page.expect_response(lambda response: response.url.endswith('/api/patients') and response.request.method == 'POST') as saved:
        page.get_by_role('button', name='Thử lại', exact=True).click()
    assert saved.value.status == 201
    settle(page)
    expect(page.locator('#toast')).to_contain_text('Đã lưu bệnh nhân')
    with db() as connection:
        count = connection.execute(
            'SELECT COUNT(*) FROM patients WHERE full_name=?', ('Người bệnh giả lập UI-6',)
        ).fetchone()[0]
    assert count == 1


def expect_allergy_scroll_end(warning):
    distance = warning.evaluate("""el => new Promise(resolve => {
        const deadline = performance.now() + 5000;
        function check() {
            const distance = Math.abs(el.scrollHeight - el.clientHeight - el.scrollTop);
            if (distance <= 1 || performance.now() >= deadline) {
                resolve(distance);
                return;
            }
            requestAnimationFrame(check);
        }
        check();
    })""")
    assert distance <= 1, distance


def test_ui6_dirty_navigation_dialog_keyboard_and_contrast(ui6_page, clients, visit):
    patient = clients['doctor'].get(f'/api/visits/{visit}').json()['patient_id']
    allergy = 'Thuốc giả lập: phát ban, sưng. ' * 45
    assert clients['doctor'].put(f'/api/patients/{patient}/allergies', json={'allergies': allergy}).status_code == 200
    page = ui6_page('doctor')
    page.keyboard.press('F2')
    expect(page.locator('#doctor_query')).to_be_focused()
    expect(page.locator('.ui6-keys')).to_contain_text('F2: Tìm người bệnh')
    pick(page, 'visit', visit)
    warning = page.locator('.doctor-patient .allergy-warning')
    expect(warning).to_have_attribute('tabindex', '0')
    expect(warning).to_have_css('overflow-y', 'auto')
    scroll_end = warning.evaluate('el => el.scrollHeight - el.clientHeight')
    assert scroll_end > 0
    warning.press('End')
    expect_allergy_scroll_end(warning)

    page.set_viewport_size({'width': 1366, 'height': 768})
    edit = page.locator('[data-action=edit-allergies]')
    expect(edit).to_be_enabled()
    edit.press('Space')
    page.set_viewport_size({'width': 390, 'height': 844})
    page.locator('#m0-dialog [name=allergy_text]').fill('Thay đổi dị ứng giả lập')
    expect(page.locator('#m0-dialog .ui6-draft')).to_have_text('Chưa lưu')
    page.keyboard.press('Escape')
    confirm = page.locator('#ui6-dialog')
    expect(confirm.locator('[data-ui6-cancel]')).to_be_focused()
    no_horizontal_scroll(page)
    measured = confirm.locator('h2, p, button').evaluate_all(r"""els => {
        const light = rgb => rgb.match(/\d+/g).map(Number).reduce((sum, byte, i) => {
            const v = byte / 255;
            return sum + [0.2126, 0.7152, 0.0722][i] *
                (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
        }, 0);
        return els.map(el => {
            const style = getComputedStyle(el);
            const fg = light(style.color);
            const bg = light(el.matches('button') ? style.backgroundColor :
                getComputedStyle(el.closest('dialog')).backgroundColor);
            return {font: parseFloat(style.fontSize),
                ratio: (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05)};
        });
    }""")
    assert min(row['font'] for row in measured) >= 14, measured
    assert min(row['ratio'] for row in measured) >= 4.5, measured
    page.keyboard.press('Escape')
    expect(confirm).not_to_be_visible()
    expect(page.locator('#m0-dialog [name=allergy_text]')).to_have_value('Thay đổi dị ứng giả lập')
    page.keyboard.press('Escape')
    expect(confirm).to_be_visible()
    page.set_viewport_size({'width': 1366, 'height': 768})
    confirm.locator('[data-ui6-discard]').press('Space')
    expect(page.locator('#m0-dialog')).not_to_be_visible()
    expect(edit).to_be_focused()

    diagnosis = page.locator('[data-form=clinical] [name=diagnosis]')
    diagnosis.fill('Chẩn đoán giả lập UI-6')
    assert page.evaluate("""() => !window.dispatchEvent(new Event('beforeunload', {cancelable:true}))""")
    leave = page.locator('.doctor-waiting [data-action=pick]').first
    leave.press('Space')
    expect(confirm.locator('[data-ui6-cancel]')).to_be_focused()
    page.keyboard.press('Escape')
    expect(confirm).not_to_be_visible()
    expect(diagnosis).to_have_value('Chẩn đoán giả lập UI-6')
    leave.press('Space')
    with page.expect_response(lambda response: response.request.method == 'PUT' and response.url.endswith('/clinical')) as saved:
        confirm.locator('[data-ui6-accept]').press('Space')
    assert saved.value.status == 200
    expect(page.locator('.ui6-draft:visible')).to_have_count(0)
    settle(page)
    assert page.evaluate("""() => window.dispatchEvent(new Event('beforeunload', {cancelable:true}))""")

    pick(page, 'visit', visit)
    finish = page.locator('[data-action=complete-visit]')
    finish.press('Space')
    expect(confirm.locator('h2')).to_contain_text(f'phiếu khám #{visit}')
    expect(confirm.locator('[data-ui6-cancel]')).to_be_focused()
    confirm.locator('[data-ui6-accept]').press('Enter')
    expect(confirm).to_be_visible()
    page.keyboard.press('Escape')
    expect(finish).to_be_focused()
    finish.press('Space')
    with page.expect_response(lambda response: response.request.method == 'POST' and response.url.endswith('/complete')) as completed:
        confirm.locator('[data-ui6-accept]').press('Space')
    assert completed.value.status == 200
    settle(page)


def test_ui6_session_expired_preserves_form_without_resending(ui6_page, visit):
    page = ui6_page('doctor')
    page.set_viewport_size({'width': 1366, 'height': 768})
    pick(page, 'visit', visit)
    form = page.locator('[data-form=clinical]')
    diagnosis = form.locator('[name=diagnosis]')
    diagnosis.fill('Chẩn đoán đang nhập khi hết phiên')
    endpoint = f'**/api/visits/{visit}/clinical'
    calls = []

    def expire(route):
        calls.append(route.request.method)
        route.fulfill(status=401, json={'detail': 'Phiên đăng nhập đã hết hạn'})

    page.route(endpoint, expire)
    form.locator('button.btn').press('Space')
    reauth = page.locator('#ui6-session')
    expect(reauth).to_be_visible()
    expect(diagnosis).to_have_value('Chẩn đoán đang nhập khi hết phiên')
    expect(reauth.locator('[name=username]')).to_have_value('test_doctor')
    expect(reauth.locator('[name=password]')).to_be_focused()
    page.unroute(endpoint, expire)
    reauth.locator('[name=password]').fill(PASSWORDS['doctor'])
    reauth.locator('[name=password]').press('Enter')
    expect(reauth).not_to_be_visible()
    expect(diagnosis).to_have_value('Chẩn đoán đang nhập khi hết phiên')
    expect(form.locator('.ui6-draft')).to_have_text('Chưa lưu')
    assert calls == ['PUT']
    with page.expect_response(lambda r: r.request.method == 'PUT' and r.url.endswith('/clinical')) as result:
        form.locator('button.btn').press('Space')
    assert result.value.status == 200
    settle(page)


def test_ui6_refund_review_requires_confirmation(ui6_page, clients, visit):
    from tests.test_self_review import submit_request

    endpoint, request_id, _ = submit_request(clients, visit, 'refund')
    url = f'{endpoint}/{request_id}/review'
    page = ui6_page('manager')
    go(page, 'manager')
    selector = f'[data-action=review-adjustment][data-id="{request_id}"]'
    approve = page.locator(selector + '[data-value=approve]')
    reject = page.locator(selector + '[data-value=reject]')
    dialog = page.locator('#ui6-dialog')
    requests = []
    page.route('**' + url, lambda route: requests.append(route))

    reject.click()
    expect(dialog.get_by_role('button', name='Từ chối hoàn tiền', exact=True)).to_be_visible()
    dialog.get_by_role('button', name='Hủy', exact=True).click()
    expect(reject).to_be_focused()
    assert not requests

    approve.click()
    expect(dialog).to_contain_text('Bệnh nhân giả lập LAN')
    expect(dialog).to_contain_text('500 đ')
    expect(dialog.get_by_role('button', name='Hủy', exact=True)).to_be_focused()
    page.keyboard.press('Escape')
    expect(dialog).to_have_count(0)
    expect(approve).to_be_focused()

    approve.click()
    accept = dialog.get_by_role('button', name='Duyệt hoàn tiền', exact=True)
    accept.press('Enter')
    assert not requests
    dialog.get_by_role('button', name='Hủy', exact=True).click()
    assert not requests
    with db() as connection:
        assert connection.execute('SELECT status FROM adjustments WHERE id=?', (request_id,)).fetchone()[0] == 'pending'

    approve.click()
    with page.expect_request(lambda request: request.url.endswith(url) and request.method == 'POST'):
        accept.press('Space')
    pending = dialog.locator('[data-ui6-accept]')
    expect(pending).to_be_disabled()
    expect(pending).to_have_text('Đang xử lý…')
    page.keyboard.press('Escape')
    expect(dialog).to_be_visible()
    pending.evaluate('button => button.click()')
    assert len(requests) == 1
    with page.expect_response(lambda response: response.url.endswith(url)) as reviewed:
        requests[0].continue_()
    assert reviewed.value.status == 200
    expect(dialog).to_have_count(0)
    with db() as connection:
        assert connection.execute('SELECT status FROM adjustments WHERE id=?', (request_id,)).fetchone()[0] == 'approved'


def test_ui6_m6_replacement_double_click_creates_one_draft(ui6_page, clients, visit):
    doctor = clients['doctor']
    created = doctor.post('/api/clinical-prescriptions', json={
        'visit_id': visit, 'items': [{'name': 'Thuốc giả lập tạo đơn nháp'}],
    })
    assert created.status_code == 201, created.text
    ident = created.json()['id']
    detail = f'/api/clinical-prescriptions/{ident}'
    cancelled = doctor.post(detail + '/cancel', json={'version': 0, 'reason': 'Hủy đơn cũ giả lập'})
    assert cancelled.status_code == 200, cancelled.text

    page = ui6_page('doctor')
    page.set_viewport_size({'width': 1366, 'height': 768})
    pick(page, 'visit', visit)
    page.locator('[data-action=doctor-tab][data-target=rx]').click()
    replace = page.locator(f'[data-m6=replace][data-id="{ident}"]')
    reads, writes = [], []

    def hold_post(route):
        if route.request.method == 'POST':
            writes.append(route)
        else:
            route.continue_()

    page.route('**' + detail, lambda route: reads.append(route))
    page.route('**/api/clinical-prescriptions', hold_post)
    with page.expect_request(lambda request: request.url.endswith(detail)):
        replace.evaluate('button => { button.click(); button.click(); }')
    expect(replace).to_be_disabled()
    assert len(reads) == 1 and not writes
    with page.expect_request(lambda request: request.url.endswith('/api/clinical-prescriptions')
                             and request.method == 'POST'):
        reads[0].continue_()
    expect(replace).to_be_disabled()
    replace.evaluate('button => button.click()')
    assert len(writes) == 1

    with page.expect_response(lambda response: response.url.endswith('/api/clinical-prescriptions')
                              and response.request.method == 'POST') as created_draft:
        writes[0].continue_()
    assert created_draft.value.status == 201
    expect(page.locator('[data-m6-form=rx]')).to_have_attribute('data-id', str(created_draft.value.json()['id']))
    with db() as connection:
        count = connection.execute("SELECT COUNT(*) FROM clinical_prescriptions WHERE visit_id=? AND status='draft'",
                                   (visit,)).fetchone()[0]
    assert count == 1


@pytest.mark.parametrize('role,kind,path', [
    ('reception', 'reception-visit', '**/api/visits'),
    ('doctor', 'visit', '**/api/doctor/queue?*'),
    ('nurse', 'nurse-visit', '**/api/visits'),
    ('technician', 'order', '**/api/orders*'),
    ('pharmacy', 'pharmacy-rx', '**/api/prescriptions?*'),
    ('cashier', 'cash', '**/api/dues'),
])
def test_ui1_queue_keyboard_layout_and_empty(ui6_page, clients, visit, role, kind, path, record_property):
    ident = visit
    if role == 'technician':
        with db(True) as connection:
            connection.execute(
                'INSERT INTO orders(visit_id,category,name,requested_by,created_at) '
                'SELECT id,?,?,doctor_id,created_at FROM visits WHERE id=?',
                ('ecg', 'Điện tim giả lập UI-1', visit),
            )
            ident = connection.execute('SELECT last_insert_rowid()').fetchone()[0]
    elif role == 'pharmacy':
        with db(True) as connection:
            connection.execute(
                'INSERT INTO prescriptions(visit_id,doctor_id,drug_lines,created_at) '
                'SELECT id,doctor_id,?,created_at FROM visits WHERE id=?',
                ('Thuốc giả lập UI-1', visit),
            )
            ident = connection.execute('SELECT last_insert_rowid()').fetchone()[0]
    elif role == 'nurse':
        assignment = clients['doctor'].post(f'/api/visits/{visit}/nurses', json={'nurse_id': IDS['nurse']})
        assert assignment.status_code == 201, assignment.text
    page = ui6_page(role)
    card = page.locator(f'.queue-person[data-action=pick][data-kind="{kind}"][data-id="{ident}"]')
    detail = page.locator('[data-queue-detail]')
    back = page.get_by_role('button', name='Quay lại danh sách', exact=True)
    nav = page.locator('#navigation')

    def geometry():
        assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
        visible = page.locator('#workspace button:visible, #navigation button:visible')
        sizes = visible.evaluate_all('els => els.map(el => [el.innerText, el.offsetWidth, el.offsetHeight])')
        assert sizes and min(size[2] for size in sizes) >= 44, sizes
        if page.viewport_size['width'] == 390:
            assert min(size[1] for size in sizes) >= 88, sizes
        return min(size[2] for size in sizes)

    expect(card).to_be_visible()
    expect(detail).to_be_hidden()
    expect(nav).to_be_visible()
    decorative = page.locator('#workspace .r2-mark, #workspace img:not([data-blob]), #workspace svg:not(.queue-chip-danger svg)')
    expect(decorative).to_have_count(0)
    min_height = geometry()
    card.focus()
    expect(card).to_have_css('outline-width', '3px')
    card.press('Enter')
    settle(page)
    expect(detail).to_be_visible()
    expect(decorative).to_have_count(0)
    expect(back).to_be_focused()
    expect(card).to_be_hidden()
    expect(nav).to_be_hidden()
    assert back.bounding_box()['width'] >= 88
    min_height = min(min_height, geometry())
    back.press('Space')
    settle(page)
    expect(card).to_be_focused()
    expect(detail).to_be_hidden()

    page.set_viewport_size({'width': 1366, 'height': 768})
    card.press('Space')
    settle(page)
    expect(detail).to_be_visible()
    expect(back).to_be_hidden()
    expect(decorative).to_have_count(0)
    expect(card).to_have_attribute('aria-pressed', 'true')
    expect(card).to_have_css('border-top-width', '2px')
    expect(card).to_have_css('border-top-color', 'rgb(11, 31, 23)')
    expect(card.locator('.queue-ticket')).to_have_css('width', '44px')
    expect(card.locator('.waiting-name')).to_have_css('font-size', '16px')
    expect(card.locator('.waiting-name')).to_have_css('font-weight', '700')
    expect(card.locator('.queue-sub')).to_have_css('font-size', '13px')
    assert card.bounding_box()['x'] < detail.bounding_box()['x']
    min_height = min(min_height, geometry())
    record_property('min_button_height', min_height)

    blank = {'day': '', 'visits': []} if role == 'doctor' else []
    page.route(path, lambda route: route.fulfill(json=blank))
    go(page, 'lab' if role == 'technician' else role)
    expect(page.get_by_text('Chưa có ai trong hàng chờ', exact=True).first).to_be_visible()
    if role == 'technician':
        go(page, 'm5-queue')
        expect(page.get_by_role('heading', name='Phiếu xét nghiệm', exact=True)).to_be_visible()
        expect(decorative).to_have_count(0)


def test_ui1_doctor_allergy_uses_server_state_and_preserves_text(ui6_page, clients, visit):
    person = clients['doctor'].get(f'/api/visits/{visit}').json()
    allergy = 'Thuốc giả lập  <A>\nPhản ứng: ' + 'phát ban kéo dài, ' * 18 + 'sưng môi'
    assert clients['doctor'].put(
        f'/api/patients/{person["patient_id"]}/allergies', json={'allergies': allergy},
    ).status_code == 200
    page = ui6_page('doctor')
    responses = clients['doctor'].get('/api/doctor/queue').json()
    row = next(item for item in responses['visits'] if item['id'] == visit)
    assert row['allergy_state'] == 'co' and 'allergies' not in row
    card = page.locator(f'.queue-person[data-id="{visit}"]')
    warning = page.locator('.doctor-patient .queue-chip-danger')
    allergy_chip = card.locator('.queue-chip-danger')
    expect(allergy_chip.locator('svg')).to_be_visible()
    expect(allergy_chip).to_have_css('color', 'rgb(180, 35, 24)')
    assert allergy_chip.get_attribute('title') == allergy
    chip_text = allergy_chip.locator('span')
    assert chip_text.text_content() == 'Dị ứng: ' + allergy
    expect(chip_text).to_have_css('text-overflow', 'ellipsis')
    expect(chip_text).to_have_css('white-space', 'nowrap')
    assert chip_text.evaluate('el => el.scrollWidth > el.clientWidth')
    card.press('Enter')
    settle(page)
    assert warning.locator('span').text_content() == 'DỊ ỨNG: ' + allergy
    expect(warning.locator('svg')).to_be_visible()
    page.get_by_role('button', name='Đơn thuốc', exact=True).click()
    prescription_warning = page.locator('#doctor-rx [role=note].allergy-warning')
    expect(prescription_warning).to_be_visible()
    assert prescription_warning.text_content() == (
        'DỊ ỨNG THUỐC: ' + allergy + 'Cảnh báo để bác sĩ kiểm tra trước khi kê đơn.'
    )

    # Leave the real detail text untouched. Inject contradictory list data to verify the UI
    # uses the server state even when legacy values would lead to a different classification.
    for state in ('khong', 'chua_khai_thac'):
        page.get_by_role('button', name='Quay lại danh sách').press('Space')
        settle(page)
        row.update(allergy_state=state, allergies=allergy, has_allergy=1)
        page.route('**/api/doctor/queue?*', lambda route: route.fulfill(json=responses))
        go(page, 'doctor')
        expect(card.locator('.queue-chip-danger')).to_have_count(0)
        if state == 'khong':
            expect(card).not_to_contain_text('Không dị ứng')
        else:
            expect(card.locator('.queue-chip-warn').get_by_text('Chưa khai thác dị ứng')).to_be_visible()
        card.press('Space')
        settle(page)
        expect(warning).to_have_count(0)
        if state == 'khong':
            expect(page.locator('.doctor-patient .queue-allergy-none')).to_have_text('Không dị ứng')
        else:
            expect(page.locator('.doctor-patient > .queue-chip-warn')).to_have_text('Chưa khai thác dị ứng')
        page.unroute('**/api/doctor/queue?*')

    page.keyboard.press('F2')
    settle(page)
    expect(page.locator('#doctor_query')).to_be_focused()


def test_s2_reception_search_allergy_states(ui6_page, clients):
    from secrets import token_hex

    tag = 'Dị ứng lễ tân giả lập ' + token_hex(5)
    allergy = 'Thuốc giả lập <A> & B\nPhát ban'
    for suffix, value in [('Chưa hỏi', '   '), ('Đã hỏi', '  KHÔNG   DỊ ỨNG '), ('Có phản ứng', allergy)]:
        response = clients['reception'].post('/api/patients', json={
            'full_name': f'{tag} {suffix}', 'sex': 'Nữ', 'date_of_birth': '1990-01-01',
            'phone': '0900000000',
        })
        assert response.status_code == 201, response.text
        with db(True) as c:
            c.execute('UPDATE patients SET allergies=? WHERE id=?', (value, response.json()['id']))

    page = ui6_page('reception')
    page.locator('#search-patients').fill(tag)
    page.locator('[data-form=patient-search] button').first.click()
    settle(page)
    cards = page.locator('[data-r2-patient-card]')
    expect(cards).to_have_count(3)

    red = cards.filter(has_text='Có phản ứng').locator('.queue-chip-danger')
    expect(red).to_be_visible()
    expect(red.locator('svg')).to_be_visible()
    expect(red).to_have_css('color', 'rgb(180, 35, 24)')
    assert red.locator('span').text_content() == 'Dị ứng: ' + allergy
    unknown = cards.filter(has_text='Chưa hỏi').locator('.queue-chip-warn')
    expect(unknown).to_have_text('Chưa khai thác dị ứng')
    expect(unknown).to_be_visible()
    none = cards.filter(has_text='Đã hỏi')
    expect(none.locator('.queue-chip')).to_have_count(0)
    expect(none).not_to_contain_text('Không dị ứng')
    assert page.viewport_size['width'] == 390
    no_horizontal_scroll(page)
    evidence = Path('test_evidence/s2')
    evidence.mkdir(parents=True, exist_ok=True)
    page.locator('.r2-patients').screenshot(path=str(evidence/'le-tan-di-ung-390.png'))
    none.get_by_role('button', name='Chọn', exact=True).click()
    settle(page)
    expect(page.locator('#visit-step .queue-allergy-none')).to_have_text('Không dị ứng')
    expect(page.locator('#visit-step .queue-allergy-none')).to_be_visible()
    expect(page.locator('[data-form=allergies] [name=allergy_state]')).to_have_value('none')
    no_horizontal_scroll(page)


@pytest.mark.parametrize('width,mobile', [(480, True), (481, False)])
def test_ui1_queue_detail_breakpoint(ui6_page, visit, width, mobile):
    page = ui6_page('doctor')
    page.set_viewport_size({'width': width, 'height': 844})
    card = page.locator(f'.queue-person[data-kind=visit][data-id="{visit}"]')
    detail = page.locator('[data-queue-detail]')
    back = page.get_by_role('button', name='Quay lại danh sách', exact=True)
    nav = page.locator('#navigation')
    expect(card).to_be_visible()
    expect(nav).to_be_visible()
    no_horizontal_scroll(page)

    card.press('Enter')
    settle(page)
    expect(detail).to_be_visible()
    if mobile:
        expect(nav).to_be_hidden()
        expect(card).to_be_hidden()
        expect(back).to_be_focused()
        back.press('Space')
        settle(page)
        expect(card).to_be_focused()
        expect(nav).to_be_visible()
        expect(detail).to_be_hidden()
    else:
        expect(nav).to_be_visible()
        expect(card).to_be_visible()
        expect(back).to_be_hidden()
        expect(card).to_have_attribute('aria-pressed', 'true')
    no_horizontal_scroll(page)


def test_ui1_mobile_nav_guards_dirty_form(ui6_page):
    page = ui6_page('reception')
    assert page.viewport_size['width'] == 390
    page.locator('[data-r2-new]').click()
    patient_name = page.locator('[data-form=patient] [name=full_name]')
    patient_name.fill('Người bệnh giả lập chưa lưu')
    assert page.evaluate("() => !window.dispatchEvent(new Event('beforeunload', {cancelable: true}))")
    leave = page.locator('#navigation [data-page=prices]')
    expect(leave).to_be_visible()
    leave.press('Space')
    confirm = page.locator('#ui6-dialog')
    expect(confirm.locator('[data-ui6-cancel]')).to_be_focused()
    page.keyboard.press('Escape')
    expect(confirm).to_be_hidden()
    expect(patient_name).to_have_value('Người bệnh giả lập chưa lưu')
    expect(page.locator('#workspace')).to_have_attribute('data-page', 'reception')

    leave.press('Space')
    expect(confirm).to_be_visible()
    confirm.locator('[data-ui6-discard]').press('Space')
    settle(page)
    expect(page.locator('#workspace')).to_have_attribute('data-page', 'prices')
    expect(leave).to_have_attribute('aria-current', 'page')
    assert page.evaluate("() => window.dispatchEvent(new Event('beforeunload', {cancelable: true}))")


def test_ui1_mobile_queue_end_clears_navigation(ui6_page, clients, visit, record_property):
    page = ui6_page('doctor')
    data = clients['doctor'].get('/api/doctor/queue').json()
    row = next(item for item in data['visits'] if item['id'] == visit)
    # Drive layout with enough synthetic cards to force real page scrolling.
    data['visits'] = [
        dict(row, id=visit + index, daily_number=index + 1, patient_name=f'Lượt giả lập {index + 1}')
        for index in range(24)
    ]
    page.route('**/api/doctor/queue?*', lambda route: route.fulfill(json=data))
    go(page, 'doctor')
    cards = page.locator('.doctor-waiting .queue-person')
    expect(cards).to_have_count(24)
    nav = page.locator('#navigation')
    expect(nav).to_be_visible()
    assert page.viewport_size['width'] == 390
    queue = page.locator('.doctor-waiting .person-queue')
    assert queue.evaluate('el => el.scrollHeight > el.clientHeight')
    queue.evaluate("el => { el.scrollTop = el.scrollHeight; el.scrollIntoView({block: 'end'}); }")
    assert queue.evaluate('el => el.scrollTop + el.clientHeight >= el.scrollHeight - 1')
    last = cards.last.bounding_box()
    bottom = last['y'] + last['height']
    queue_bottom = queue.evaluate('el => el.getBoundingClientRect().top + el.clientHeight')
    nav_top = nav.bounding_box()['y']
    assert last['y'] >= 0 and bottom <= queue_bottom + 1, (last, queue_bottom)
    assert nav_top - bottom >= 16, (last, nav_top)
    record_property('last_queue_card_to_nav_px', nav_top - bottom)
    no_horizontal_scroll(page)


@pytest.mark.parametrize('status,label,tone,color', [
    ('results_ready', 'Đã có kết quả', 'done', 'rgb(0, 100, 56)'),
    ('Chờ chuyển khoa <A>', 'Chờ chuyển khoa <A>', 'neutral', 'rgb(63, 90, 77)'),
    ('constructor', 'constructor', 'neutral', 'rgb(63, 90, 77)'),
])
def test_ui1_queue_status_keeps_server_label(ui6_page, clients, visit, status, label, tone, color):
    page = ui6_page('doctor')
    data = clients['doctor'].get('/api/doctor/queue').json()
    row = next(item for item in data['visits'] if item['id'] == visit)
    data['visits'] = [dict(row, queue_status=status, allergy_state='khong')]
    page.route('**/api/doctor/queue?*', lambda route: route.fulfill(json=data))
    go(page, 'doctor')
    card = page.locator(f'.queue-person[data-id="{visit}"]')
    expect(card.locator('.queue-chip')).to_have_count(1)
    chip = card.locator(f'.queue-chip-{tone}')
    expect(chip).to_have_text(label)
    expect(chip).to_have_css('color', color)

def test_ui1_queue_loading_search_and_retry(ui6_page):
    page = ui6_page('doctor')
    delayed = []
    page.route('**/api/doctor/queue?*', lambda route: delayed.append(route))
    page.locator('#doctor_query').fill('Tên giả lập không có')
    page.locator('[data-form=doctor-filter] button').click()
    skeleton = page.locator('.r4-skeleton')
    expect(skeleton).to_be_visible()
    expect(page.get_by_text('Đang tải…', exact=True)).to_have_count(0)
    assert skeleton.locator('i').evaluate_all('els => els.every(el => getComputedStyle(el).animationName === "none")')
    expect(page.get_by_text('Đang tải…', exact=True)).to_be_visible()
    delayed.pop().fulfill(json={'day': '', 'visits': []})
    settle(page)
    expect(page.get_by_text('Không tìm thấy “Tên giả lập không có”. Kiểm tra lại dấu hoặc tìm theo mã', exact=True)).to_be_visible()

    page.unroute('**/api/doctor/queue?*')
    page.route('**/api/doctor/queue?*', lambda route: route.fulfill(status=500, json={'detail': 'Lỗi giả lập'}))
    page.locator('[data-form=doctor-filter] button').click()
    settle(page)
    alert = page.locator('#workspace .ui6-error[role=alert]')
    expect(alert).to_contain_text('Không tải được hàng chờ.')
    page.unroute('**/api/doctor/queue?*')
    alert.get_by_role('button', name='Tải lại').click()
    settle(page)
    expect(alert).to_have_count(0)


def test_ui1_cancel_visit_reason_is_inside_shared_dialog(ui6_page, visit):
    page = ui6_page('manager')
    page.get_by_role('tab', name='Lượt khám', exact=True).click()
    settle(page)
    page.locator('[data-form=mgr-visit-search] button.btn').click()
    settle(page)
    pick(page, 'mgr-visit', visit)
    form = page.locator('[data-form=cancel-visit]')
    page.get_by_text('Hủy lượt khám', exact=True).click()
    expect(form.locator('[name=reason]')).to_have_count(0)
    form.get_by_role('button', name='Hủy lượt', exact=True).press('Space')
    dialog = page.locator('#ui6-dialog')
    reason = dialog.get_by_label('Lý do hủy lượt')
    expect(reason).to_be_focused()
    accept = dialog.get_by_role('button', name='Hủy lượt khám', exact=True)
    accept.press('Space')
    expect(dialog.get_by_role('alert')).to_contain_text('ít nhất 8 ký tự')
    reason.fill('  Lý do hủy giả lập UI-1  ')
    accept.press('Enter')
    expect(dialog).to_be_visible()
    with page.expect_response(lambda response: response.url.endswith(f'/visits/{visit}/cancel')) as result:
        accept.press('Space')
    assert result.value.status == 200, result.value.text()
    assert result.value.request.post_data_json == {'reason': 'Lý do hủy giả lập UI-1'}
    expect(dialog).to_have_count(0)


def test_ui3_patient_card_full_allergy_and_tab_draft(ui6_page, clients, visit):
    patient = clients['doctor'].get(f'/api/visits/{visit}').json()['patient_id']
    allergy = 'Đầu nội dung <A>\n' + 'Phản ứng phát ban kéo dài.\n' * 35 + 'Cuối nội dung: sưng môi.'
    assert clients['doctor'].put(f'/api/patients/{patient}/allergies', json={'allergies': allergy}).status_code == 200
    page = ui6_page('doctor')
    for width in (390, 1366):
        page.set_viewport_size({'width': width, 'height': 844})
        pick(page, 'visit', visit)
        card = page.locator('.r3-profile')
        expect(card).to_have_css('background-color', 'rgb(255, 255, 255)')
        expect(card.locator('h1')).to_have_css('font-size', '28px')
        expect(card.locator('h1')).to_have_css('font-weight', '900')
        warning = card.locator('.queue-allergy-detail')
        expect(warning).to_have_attribute('tabindex', '0')
        assert warning.locator('.queue-chip > span').text_content() == 'DỊ ỨNG: ' + allergy
        assert warning.get_attribute('title') == allergy
        end = warning.evaluate('node => node.scrollHeight - node.clientHeight')
        assert end > 0
        warning.press('End')
        expect_allergy_scroll_end(warning)
        no_horizontal_scroll(page)
    tab = page.locator('.doctor-tabs')
    expect(tab).to_have_css('gap', '8px')
    vitals = page.locator('[data-form=clinical] .vitals input').first
    expect(vitals).to_have_css('font-size', '24px')
    expect(vitals).to_have_css('font-weight', '800')
    expect(vitals).to_have_css('font-variant-numeric', 'tabular-nums')
    diagnosis = page.locator('[data-form=clinical] [name=diagnosis]')
    diagnosis.fill('Giữ chẩn đoán khi chuyển tab')
    for target in ('orders', 'rx', 'exam'):
        tab.locator(f'[data-target="{target}"]').click()
        expect(page.locator('.doctor-section:visible')).to_have_count(1)
        expect(page.locator(f'#doctor-{target}')).to_be_visible()
    expect(diagnosis).to_have_value('Giữ chẩn đoán khi chuyển tab')


def test_ui3_d0_search_and_signing_password_are_not_drafts(ui6_page, clients, visit, request):
    from tests.s2c_cases import signature_image

    doctor_id = IDS['doctor']
    with db() as c:
        prior_signature = c.execute(
            'SELECT image,media_type,uploaded_at,uploaded_by FROM user_signatures WHERE user_id=?', (doctor_id,),
        ).fetchone()

    def restore_signature():
        with db(True) as c:
            c.execute('DELETE FROM user_signatures WHERE user_id=?', (doctor_id,))
            if prior_signature is not None:
                c.execute(
                    'INSERT INTO user_signatures(user_id,image,media_type,uploaded_at,uploaded_by) VALUES(?,?,?,?,?)',
                    (doctor_id, *prior_signature.values()),
                )

    request.addfinalizer(restore_signature)
    response = clients['admin'].put(
        f'/api/users/{doctor_id}/signature', files={'file': ('fake.png', signature_image(), 'image/png')},
    )
    assert response.status_code == 200, response.text
    from secrets import token_hex

    suffix = token_hex(6)
    service = clients['admin'].post('/api/catalog/services', json={
        'name': 'Điện tim ký UI-3 ' + suffix, 'category': 'ecg', 'price': 1000,
    })
    assert service.status_code == 201, service.text
    order = clients['doctor'].post('/api/orders', json={
        'visit_id': visit, 'service_id': service.json()['id'], 'category': 'ecg', 'request_key': suffix,
    })
    assert order.status_code == 201, order.text
    oid = order.json()['id']
    page = ui6_page('doctor')
    page.set_viewport_size({'width': 1366, 'height': 768})
    pick(page, 'visit', visit)
    page.locator('[data-d0-search="icd10"]').fill('Tìm mã giả lập')
    expect(page.locator('.ui6-draft')).to_have_count(0)
    assert page.evaluate("window.dispatchEvent(new Event('beforeunload', {cancelable:true}))")
    page.locator('.doctor-tabs [data-target=orders]').click()
    page.locator(f'[data-s2c-sign=order][data-id="{oid}"]').click()
    panel = page.locator('.s2c-sign-dialog')
    panel.locator('input[type=password]').fill('Mật khẩu thử nghiệm')
    expect(panel.locator('.ui6-draft')).to_have_count(0)
    panel.locator('[data-s2c-close]').click()
    expect(panel).to_have_count(0)
    expect(page.locator('#ui6-dialog')).to_have_count(0)


def test_ui3_imaging_draft_guard_saves_or_stays(ui6_page, clients, visit):
    from secrets import token_hex

    suffix = token_hex(6)
    service = clients['admin'].post(
        '/api/catalog/services', json={'name': 'Siêu âm UI-3 ' + suffix, 'category': 'ultrasound', 'price': 1000},
    )
    assert service.status_code == 201, service.text
    order = clients['doctor'].post('/api/orders', json={
        'visit_id': visit, 'service_id': service.json()['id'], 'category': 'ultrasound', 'request_key': suffix,
    })
    assert order.status_code == 201, order.text
    oid = order.json()['id']
    page = ui6_page('doctor')
    page.set_viewport_size({'width': 1366, 'height': 768})
    pick(page, 'visit', visit)
    page.locator('.doctor-tabs [data-target=orders]').click()
    page.locator(f'[data-s2d-order="{oid}"]').click()
    editor = page.locator('.s2d-dialog')
    editor.locator('[data-s2d-create]').click()
    editor.locator('[data-s2d-normal="0"]').click()
    expect(editor.locator('.ui6-draft')).to_have_text('Chưa lưu')
    editor.locator('[data-s2d-back]').click()
    guard = page.locator('#ui6-dialog')
    expect(guard.locator('button')).to_have_text(['Ở lại', 'Bỏ thay đổi', 'Lưu'])
    guard.get_by_role('button', name='Ở lại').click()
    result = editor.locator('[data-s2d-conclusion]')
    result.fill('Kết luận hình ảnh giả lập')
    editor_url = '**/api/imaging/reports/*'
    page.route(editor_url, lambda route: route.fulfill(status=500, json={'detail': 'Lỗi lưu giả lập'}))
    page.keyboard.press('Escape')
    guard.get_by_role('button', name='Lưu', exact=True).click()
    expect(editor.locator('.ui6-error')).to_contain_text('Lỗi lưu giả lập')
    expect(result).to_have_value('Kết luận hình ảnh giả lập')
    expect(guard).to_have_count(0)
    page.unroute(editor_url)
    page.keyboard.press('Escape')
    with page.expect_response(lambda response: '/imaging/reports/' in response.url and response.request.method == 'PUT') as saved:
        guard.get_by_role('button', name='Lưu', exact=True).click()
    assert saved.value.status == 200
    expect(editor).to_have_count(0)
    settle(page)
    page.locator(f'[data-s2d-order="{oid}"]').click()
    editor.locator('[data-s2d-read]').click()
    expect(result).to_have_value('Kết luận hình ảnh giả lập')
    result.fill('Nội dung sẽ bỏ')
    editor.locator('[data-s2d-back]').click()
    guard.get_by_role('button', name='Bỏ thay đổi').click()
    editor.locator('[data-s2d-read]').click()
    expect(result).to_have_value('Kết luận hình ảnh giả lập')


@pytest.fixture(scope='module')
def ui4a_csp(https_server):
    origin, certdir = https_server
    ca = ssl.create_default_context(cafile=str(certdir / 'ca.crt'))
    response = httpx.get(origin, verify=ca)
    assert "script-src 'self'" in response.headers['content-security-policy']


@pytest.fixture
def ui4a_medicine(request):
    from datetime import datetime, timedelta

    from app.labels import VN_TZ

    today = datetime.now(VN_TZ).date()
    with db(True) as connection:
        connection.execute("INSERT INTO medicines(name,base_unit,min_stock) VALUES('Thuốc nhóm lô UI-4a','viên',99)")
        medicine = connection.execute('SELECT last_insert_rowid()').fetchone()[0]
        for index in range(16):
            expires = today + timedelta(days=index - 1)
            connection.execute(
                'INSERT INTO stock_lots(medicine_id,lot_number,expiry_date,quantity,unit_cost) VALUES(?,?,?,?,?)',
                (medicine, f'UI4A-{index:02}', expires.isoformat(), 1 + index % 3, 1234567),
            )

    def cleanup():
        with db(True) as connection:
            connection.execute('DELETE FROM stock_lots WHERE medicine_id=?', (medicine,))
            connection.execute('DELETE FROM medicines WHERE id=?', (medicine,))

    request.addfinalizer(cleanup)
    return medicine


@pytest.mark.usefixtures('ui4a_csp')
def test_ui4a_stock_lot_values_chips_sticky_and_narrow_layout(ui6_page, clients, ui4a_medicine):
    medicine = ui4a_medicine
    api_stock = clients['admin'].get('/api/stock').json()
    lots = [item for item in api_stock if item['medicine_id'] == medicine]
    assert len(lots) == 16 and all(lot['below_minimum'] for lot in lots)
    page = ui6_page('admin')
    page.set_viewport_size({'width': 1366, 'height': 768})
    go(page, 'stock')
    table = page.locator('[data-stock-table=lots-true]')
    expect(table).to_have_css('table-layout', 'fixed')
    expect(table.locator('colgroup col')).to_have_count(8)
    expect(table.locator('..')).to_have_css('padding-top', '12px')
    group = table.locator('tr[data-stock-lot]').filter(has_text='Thuốc nhóm lô UI-4a')
    assert [int(value) for value in group.evaluate_all("rows => rows.map(row => row.dataset.stockLot)")] == [
        lot['id'] for lot in lots
    ]
    expect(group.locator('td:first-child')).to_have_count(16)
    expect(table.locator('tr.stock-group-start').filter(has_text='Thuốc nhóm lô UI-4a')).to_have_count(1)
    expect(group.nth(0).locator('.queue-chip')).to_have_text(['Đã hết hạn', 'Sắp hết hàng'])
    expect(group.nth(0).locator('.queue-chip').first).to_have_css('color', 'rgb(180, 35, 24)')
    expect(group.nth(1).locator('.queue-chip')).to_have_text(['Sắp hết hạn', 'Sắp hết hàng'])
    for lot in lots[:2]:
        cells = table.locator(f'[data-stock-lot="{lot["id"]}"] td')
        expect(cells.nth(1)).to_have_text(lot['lot_number'])
        expect(cells.nth(3)).to_have_text(f'{lot["quantity"]} {lot["base_unit"]}')
        expect(cells.nth(4)).to_have_text(f'{int(lot["unit_cost"]):,} đ'.replace(',', '.'))
        expect(cells.nth(4)).to_have_css('text-align', 'right')
        expect(cells.nth(4)).to_have_css('font-variant-numeric', 'tabular-nums')
    grip = table.locator('th:first-child .s2b-grip')
    for _ in range(18):
        grip.press('ArrowRight')
    geometry = table.evaluate("""table => {
        const area = table.parentElement;
        area.scrollTop = 100;
        area.scrollLeft = 100;
        const areaRect = area.getBoundingClientRect();
        const heading = table.tHead.rows[0].cells[0].getBoundingClientRect();
        const first = table.tBodies[0].rows[3].cells[0].getBoundingClientRect();
        return {x: area.scrollLeft, y: area.scrollTop, top: heading.top - areaRect.top, left: first.left - areaRect.left};
    }""")
    assert geometry['x'] == geometry['y'] == 100 and 0 <= geometry['top'] <= 13 and 0 <= geometry['left'] <= 13, geometry
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
    writes = []
    page.on('request', lambda req: writes.append(req.url) if '/api/' in req.url and req.method != 'GET' else None)
    page.locator('[data-action=s2b-filter][data-value=expiring]').click()
    settle(page)
    expect(group.locator('.queue-chip-danger')).to_have_count(0)
    page.locator('[data-action=s2b-filter][data-value=""]').click()
    settle(page)

    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
    expect(table.locator('thead')).to_be_visible()
    minimum = page.locator('[data-form=s2b-minimum]')
    expect(minimum.locator('button')).to_be_enabled()
    expect(page.locator('[data-form=s2b-period] button')).to_be_enabled()
    page.evaluate('window.scrollTo(0, document.documentElement.scrollHeight)')
    assert minimum.evaluate("el => el.getBoundingClientRect().bottom <= document.querySelector('#navigation').getBoundingClientRect().top")
    assert writes == []


@pytest.mark.usefixtures('ui4a_csp')
def test_ui4a_pharmacy_enter_does_not_dispense(ui6_page, clients, visit):
    allergy = 'Thuốc giả lập A <A>\n' + 'Nội dung dị ứng giả lập đầy đủ. ' * 10 + 'Kết thúc.'
    patient = clients['doctor'].get(f'/api/visits/{visit}').json()['patient_id']
    assert clients['reception'].put(f'/api/patients/{patient}/allergies', json={'allergies': allergy}).status_code == 200
    with db(True) as connection:
        connection.execute(
            'INSERT INTO prescriptions(visit_id,doctor_id,drug_lines,created_at) '
            'SELECT id,doctor_id,?,created_at FROM visits WHERE id=?', ('Đơn giả lập UI-4a', visit),
        )
        rx = connection.execute('SELECT last_insert_rowid()').fetchone()[0]

    page = ui6_page('pharmacy')
    writes = []
    page.on('request', lambda req: writes.append(req.url) if '/api/' in req.url and req.method != 'GET' else None)
    card = page.locator(f'[data-kind=pharmacy-rx][data-id="{rx}"]')
    expect(card.locator('.waiting-allergy svg')).to_be_visible()
    expect(card.locator('.waiting-allergy > span')).to_have_css('white-space', 'pre-wrap')
    assert card.locator('.waiting-allergy > span').text_content() == 'Dị ứng: ' + allergy
    pick(page, 'pharmacy-rx', rx)
    expect(page.locator('#r5-rx-detail .pharmacy-allergy')).to_contain_text('Kết thúc.')
    expect(page.locator('#navigation')).to_be_hidden()
    dispense = page.locator('[data-action=dispense]')
    cancel = page.locator('[data-action=cancel-rx]')
    expect(dispense).to_be_enabled()
    expect(cancel).to_be_enabled()
    dispense.press('Enter')
    expect(page.locator('#ui6-dialog')).to_have_count(0)
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth')

    show_queue_list(page)
    page.locator('[data-r5-jump=r5-receipt]').click()
    for kind in ('stock-receipt', 'stock-issue', 'medicine'):
        form = page.locator(f'[data-form="{kind}"]')
        expect(form.locator('button')).to_be_enabled()

    page.set_viewport_size({'width': 1366, 'height': 768})
    expect(dispense).to_be_enabled()
    dispense.press('Enter')
    expect(page.locator('#ui6-dialog')).to_have_count(0)
    dispense.click()
    dialog = page.locator('#ui6-dialog')
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text('Người bệnh dị ứng:')
    expect(dialog).to_contain_text('Kết thúc.')
    dialog.locator('[data-ui6-accept]').press('Enter')
    expect(dialog).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 844})
    dialog.locator('[data-ui6-accept]').press('Enter')
    expect(dialog).to_be_visible()
    assert writes == []
    with db() as connection:
        assert connection.execute('SELECT COUNT(*) FROM dispensations WHERE prescription_id=?', (rx,)).fetchone()[0] == 0
    page.keyboard.press('Escape')
    page.set_viewport_size({'width': 1366, 'height': 768})
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth')


@pytest.mark.usefixtures('ui4a_csp')
def test_ui4a_reception_selected_allergy_survives_search(ui6_page, clients, visit):
    patient = clients['doctor'].get(f'/api/visits/{visit}').json()['patient_id']
    allergy = 'Thuốc giả lập <UI-4a>\nChữ cuối dị ứng.'
    assert clients['reception'].put(f'/api/patients/{patient}/allergies', json={'allergies': allergy}).status_code == 200
    page = ui6_page('reception')
    page.set_viewport_size({'width': 1366, 'height': 768})
    pick(page, 'patient', patient)
    chip = page.locator('#visit-step .patient-head .queue-chip-danger')
    assert chip.locator('span').text_content() == 'DỊ ỨNG: ' + allergy
    page.locator('#search-patients').fill('không thể trùng giao diện UI-4a')
    page.locator('#search-patients').press('Enter')
    settle(page)
    expect(page.locator('[data-r2-patient-card]')).to_have_count(0)
    expect(chip).to_be_visible()
    assert chip.locator('span').text_content() == 'DỊ ỨNG: ' + allergy


@pytest.mark.usefixtures('ui4a_csp')
def test_ui4a_locked_list_renders_summary_and_no_page_overflow(ui6_page, visit):
    from tests.m6_cases import seed_locked_list

    rx = seed_locked_list(db, visit, IDS['doctor'])
    page = ui6_page('pharmacy')
    go(page, 'm6-list')
    row = page.locator(f'tr:has([data-m6=view][data-id="{rx}"])')
    expect(row).to_contain_text('Người bệnh lúc khóa đơn')
    expect(row).to_contain_text(f'Lượt #{visit}')
    expect(row.locator('.locked-rx-summary li')).to_have_text([
        f'Thuốc lúc khóa {i} 5 mg × {i} viên' for i in range(1, 4)
    ] + ['+2'])
    expect(row.locator('.queue-chip')).to_have_text(['Đã khóa', 'Chưa có dữ liệu cấp phát'])
    for width, height in ((390, 844), (1366, 768), (1100, 700)):
        page.set_viewport_size({'width': width, 'height': height})
        assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
        expect(row).to_be_visible()
    page.keyboard.press('F2')
    expect(page.locator('[data-r3-rx-search]')).to_be_focused()
