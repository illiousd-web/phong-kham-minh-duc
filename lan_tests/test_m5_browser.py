"""Real HTTPS structured laboratory entry, review, doctor view and reception print."""
import base64,hashlib,os,secrets
from pathlib import Path
from urllib.parse import urlsplit
import pytest
import re
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import sync_playwright,expect
from .conftest import IDS,PASSWORDS,SERVICE
from .test_tls_chrome_compat import https_server as https_server  # pytest discovers this imported fixture.
from .browser_helpers import settle,go,pick,no_horizontal_scroll
from app.database import db


@pytest.mark.parametrize('width',[1366,390])
def test_m5_numeric_entry_review_snapshot_and_group_print(https_server,clients,request,width):
    suffix=secrets.token_hex(4);a,r,d,t=[clients[k] for k in ('admin','reception','doctor','technician')]
    from app.practitioners import COLUMNS
    old=next(x for x in a.get('/api/practitioners').json()['items'] if x['id']==IDS['doctor'])
    request.addfinalizer(lambda:a.put('/api/practitioners/'+str(IDS['doctor']),json={k:old[k] for k in COLUMNS}))
    assert a.put('/api/practitioners/'+str(IDS['doctor']),json={**{k:old[k] for k in COLUMNS},'practice_scopes':[]}).status_code==200
    test={'code':'BROWSER-'+suffix,'name':'Chỉ số giao diện giả lập '+suffix,'abbreviation':'FAKE','group_name':'hematology','result_type':'number','unit':'đv giả lập','decimals':1,'references':[{'sex':'chung','lower_value':'10','upper_value':'20'}]}
    tid=a.post('/api/lab/catalog',json=test).json()['id']
    with db(True) as c:
        c.execute('INSERT INTO service_catalog(name,price,code) VALUES(?,?,?)',('Xét nghiệm giao diện giả lập '+suffix,12345,'M5-'+suffix));sid=c.execute('SELECT last_insert_rowid()').fetchone()[0]
        c.execute('INSERT INTO service_categories(service_id,category) VALUES(?,?)',(sid,'lab'))
    assert a.put('/api/lab/services/'+str(sid),json={'test_ids':[tid]}).status_code==200
    p=r.post('/api/patients',json={'full_name':'Người giao diện giả lập M5 '+suffix,'date_of_birth':'1990-01-01','sex':'Nữ','phone':'0900000000'}).json()['id']
    vid=r.post('/api/visits',json={'patient_id':p,'doctor_id':IDS['doctor'],'service_id':SERVICE}).json()['id']
    oid=d.post('/api/orders',json={'visit_id':vid,'category':'lab','service_id':sid,'request_key':'m5-ui-'+suffix}).json()['id']
    rid=t.post(f'/api/lab/orders/{oid}/reports').json()['id']
    origin,certdir=https_server;cert=x509.load_pem_x509_certificate((certdir/'server.crt').read_bytes())
    pin=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
    errors=[];target=Path('test_evidence/m5');target.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--ignore-certificate-errors-spki-list='+pin])
        if os.getenv('MINHDUC_EXPECT_CHROMIUM_MAJOR'):assert browser.version.split('.')[0]==os.environ['MINHDUC_EXPECT_CHROMIUM_MAJOR']
        page=browser.new_page(viewport={'width':width,'height':900});page.on('pageerror',lambda e:errors.append(str(e)))
        def login(role):
            response=page.goto(origin)
            assert "script-src 'self'" in response.headers['content-security-policy']
            page.locator('[name=username]').fill('test_'+role);page.locator('[name=password]').fill(PASSWORDS[role]);page.locator('[data-form=login] button').click();page.locator('.account-trigger').wait_for();settle(page)
        def logout():
            # Wait for revocation and the completed UI transition before navigating.
            with page.expect_response(lambda x:x.url.endswith('/api/logout') and x.request.method=='POST') as response:
                page.locator('.account-trigger').click();page.locator('#logout').click()
            assert response.value.status==200
            expect(page.locator('[data-form=login]')).to_be_visible()
        login('technician')
        if width==390:
            queue_requests=[]
            page.on('request',lambda req:queue_requests.append(req.url) if '/api/lab/queue?' in req.url else None)
            page.route('**/api/lab/queue?*',lambda route:route.fulfill(status=500,json={'detail':'Lỗi tải giả lập R4'}))
            page.locator('#navigation [data-page="m5-queue"]').click()
            settle(page)
            expect(page.locator('.r4-state-error')).to_contain_text('Lỗi tải giả lập R4')
            page.unroute('**/api/lab/queue?*')
            page.locator('[data-action=r4-reload]').click()
            settle(page)
            assert len(queue_requests)==6  # One failed list, one retry list, four authorized stage totals.
        else:
            go(page,'m5-queue')
        expect(page.locator('.r4-m5-top h1')).to_have_text('Phiếu xét nghiệm')
        expect(page.locator('.r4-stat')).to_have_count(4)
        expect(page.locator('.r4-person-text b').first).to_have_attribute('title',re.compile('.+'))
        page.screenshot(path=str(target/f'r4-hang-cho-{width}.png'),full_page=True)
        page.locator(f'[data-m5=open][data-id="{rid}"]').click();settle(page)
        form=page.locator('[data-m5-form=result]');expect(form.locator('[name=value]')).to_have_attribute('inputmode','decimal')
        if width == 390:
            # KH_XetNghiem.html:47 and U_PhieuXN.html:95 show the editor in the desktop layout.
            # UI-4a limits the narrow version to viewing. Exercise the original entry below at desktop width.
            expect(form.locator('[name=value]')).to_have_attribute('readonly', '')
            expect(form.locator('button.btn')).to_be_disabled()
            expect(form.locator('[data-m5=submit]')).to_be_disabled()
            writes = []
            page.on('request', lambda req: writes.append(req.url)
                    if '/api/lab/' in req.url and req.method != 'GET' else None)
            form.evaluate("f => f.dispatchEvent(new Event('submit', {bubbles: true, cancelable: true}))")
            settle(page)
            assert writes == []
            page.set_viewport_size({'width': 1366, 'height': 900})
        form.locator('[name=sample_at]').fill('02/01/2026 08:00');form.locator('[name=result_at]').fill('02/01/2026 09:00');form.locator('[name=value]').fill('21,55');expect(form.locator('.m5-rounding')).to_contain_text('Sẽ làm tròn thành 21,6');form.locator('[name=value]').fill('21,5');form.locator('[name=note]').fill('Ghi chú giao diện giả lập');form.locator('[name=comment]').fill('Nhận xét giao diện giả lập')
        page.screenshot(path=str(target/f'r4-nhap-ket-qua-{width}.png'),full_page=True)
        with page.expect_response(lambda x:x.url.endswith('/lab/reports/'+str(rid)) and x.request.method=='PUT') as response:form.locator('button.btn').click()
        assert response.value.status==200;settle(page)
        expect(page.locator('.m5-result-row [name=value]')).to_have_value('21.5');expect(page.locator('.m5-result-row .m5-abnormal')).to_contain_text('H')
        with page.expect_download() as download:page.locator(f'[data-m5=print][data-id="{rid}"][data-fmt=pdf]').click()
        download.value.save_as(str(target/f'nhap-{width}.pdf'))
        with page.expect_response(lambda x:x.url.endswith('/submit')) as response:page.locator('[data-m5=submit]').click()
        assert response.value.status==200;settle(page);no_horizontal_scroll(page)
        assert d.get(f'/api/lab/reports/{rid}').json()['items']==[]
        if width == 390:
            page.set_viewport_size({'width': 390, 'height': 900})
        logout();login('doctor');pick(page,'visit',vid)
        expect(page.locator('#doctor-results')).to_contain_text('Đang làm')
        expect(page.locator('#doctor-results')).not_to_contain_text('21,5')
        review_selector=f'[data-m5=review][data-id="{rid}"]'
        review=page.locator(f'#doctor-results {review_selector}')
        if width==390:
            review_requests=[]
            review_paths={f'/api/lab/reports/{rid}/{action}' for action in ('review','approve')}
            page.on('request',lambda req:review_requests.append(req) if urlsplit(req.url).path in review_paths else None)
            queue_review=page.locator(f'.r3-waiting {review_selector}')
            expect(queue_review).to_have_count(1)
            expect(queue_review).to_be_disabled()
            expect(queue_review).to_be_hidden()
            queue_review.dispatch_event('click')
            blocked=(
                ('results',review),
                ('orders',page.locator(f'#doctor-orders {review_selector}')),
            )
            for tab,button in blocked:
                page.locator(f'[data-action=doctor-tab][data-target={tab}]').click()
                expect(button).to_have_count(1)
                expect(button).to_be_disabled()
                expect(button).to_be_hidden()
                button.dispatch_event('click')
                expect(page.locator('dialog.m5-dialog')).to_have_count(0)
            view=page.locator(f'#doctor-orders [data-m5=view][data-id="{rid}"]')
            view.click()
            expect(page.locator('dialog.m5-dialog')).to_contain_text('chưa có kết quả đã duyệt')
            expect(page.locator('dialog [data-m5=approve]')).to_have_count(0)
            page.locator('dialog [data-m5=close]').click()
            assert len(review_requests)==0
            page.locator('[data-action=doctor-tab][data-target=results]').click()
            page.set_viewport_size({'width':1366,'height':900})
        review.click();expect(page.locator('dialog')).to_contain_text('21,5')
        with page.expect_response(lambda x:x.url.endswith('/approve')) as response:page.locator('dialog [data-m5=approve]').click()
        assert response.value.status==200;settle(page)
        expect(page.locator('#doctor-results .m5-abnormal')).to_contain_text('21,5')
        expect(page.locator(f'[data-scope-warning="{oid}"]')).to_contain_text('Xét nghiệm')
        page.locator('#doctor-results [data-m5=history]').click();expect(page.locator('dialog')).to_contain_text('21,5');page.locator('dialog [data-m5=close]').click()
        state=d.get(f'/api/visits/{vid}').json()
        assert d.put(f'/api/visits/{vid}/clinical',json={'version':state['version'],'diagnosis':'Chẩn đoán đóng lượt giả lập'}).status_code==200
        state=d.get(f'/api/visits/{vid}').json()
        assert d.post(f'/api/visits/{vid}/complete',json={'version':state['version']}).status_code==200
        old_rid=rid
        rid=t.post(f'/api/lab/reports/{old_rid}/adjust',json={'version':3,'reason':'Điều chỉnh sau đóng lượt giả lập'}).json()['id']
        correction={'version':0,'sample_at':'2026-01-02T08:00:00+07:00','result_at':'2026-01-02T09:00:00+07:00','items':[{'test_id':tid,'value':'22.555'}]}
        assert t.put(f'/api/lab/reports/{rid}',json=correction).status_code==200
        assert t.post(f'/api/lab/reports/{rid}/submit',json={'version':1}).status_code==200
        assert d.get(f'/api/visits/{vid}').json()['status']=='completed'
        assert t.get(f'/api/lab/queue?visit_id={vid}&status=pending_review').json()['total']==1
        go(page,'doctor')
        expect(page.locator('#workspace')).to_contain_text('Điều chỉnh sau đóng lượt')
        expect(page.locator('[data-count=lab_pending_review]')).not_to_have_text('0')
        page.locator(f'[data-m5=review][data-id="{rid}"]').first.click()
        with page.expect_response(lambda x:x.url.endswith('/approve')) as response:page.locator('dialog [data-m5=approve]').click()
        assert response.value.status==200;settle(page)
        page.get_by_text('Lượt đã kết thúc (100 gần nhất)',exact=True).click()
        page.locator('#visit_choose').select_option(str(vid));settle(page)
        expect(page.locator('#doctor-results')).to_contain_text('Có kết quả điều chỉnh sau khi đóng lượt')
        expect(page.locator('#doctor-results .m5-abnormal')).to_contain_text('22,6')
        assert d.get(f'/api/visits/{vid}').json()['status']=='completed'
        page.set_viewport_size({'width':width,'height':900})
        next_vid=r.post('/api/visits',json={'patient_id':p,'doctor_id':IDS['doctor'],'service_id':SERVICE}).json()['id']
        go(page,'doctor');pick(page,'visit',next_vid)
        page.locator('[data-action=doctor-tab][data-target=history]').click()
        expect(page.locator('#patient-history')).to_contain_text('Có kết quả điều chỉnh sau khi đóng lượt')
        page.screenshot(path=str(target/f'ket-qua-{width}.png'),full_page=True);no_horizontal_scroll(page)
        logout();login('reception');go(page,'m5-queue');page.locator(f'[data-m5=open][data-id="{rid}"]').click();settle(page)
        assert page.locator('[data-m5-form=result]').count()==0
        assert page.locator('[data-m5=print][data-group=urine]').count()==0
        with page.expect_download() as download:page.locator(f'[data-m5=print][data-id="{rid}"][data-fmt=docx]').click()
        download.value.save_as(str(target/f'da-duyet-{width}.docx'));no_horizontal_scroll(page)
        logout();login('admin');go(page,'m5-admin')
        expect(page.locator('#workspace')).to_contain_text('Khung chỉ số chỉ gợi ý')
        page.locator('[data-m5-test]').select_option(str(tid));settle(page)
        expect(page.locator('[name=code]')).to_have_value(test['code']);expect(page.locator('.m5-reference [name=lower_value]')).to_have_value('10')
        with page.expect_download() as download:page.locator('[data-m5=template]').click()
        download.value.save_as(str(target/f'mau-rong-{width}.xlsx'));no_horizontal_scroll(page)
        from app.m5 import TestInput
        from app.m5_import import workbook
        item=TestInput(code='UI-FILE-'+suffix,name='Chỉ số tệp giả lập',group_name='other').model_dump()
        first=workbook([item]);second=workbook([{**item,'name':'Tệp đổi giả lập'}])
        form=page.locator('[data-m5-form=import]')
        expect(form.locator('.m5-import-confirm')).not_to_be_visible()
        form.locator('[name=file]').set_input_files({'name':'fake.xlsx','mimeType':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','buffer':first})
        with page.expect_response(lambda x:x.url.endswith('/lab/catalog-import')) as response:form.locator('button.btn').click()
        assert response.value.status==200 and response.value.json()['fingerprint']
        expect(form.locator('.m5-import-confirm')).to_be_visible()
        form.locator('[name=commit]').check()
        form.locator('[name=file]').set_input_files({'name':'changed.xlsx','mimeType':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','buffer':second})
        expect(form.locator('.m5-import-confirm')).not_to_be_visible()
        expect(form.locator('[name=commit]')).not_to_be_checked()
        expect(form.locator('[name=commit]')).to_be_disabled()
        with page.expect_response(lambda x:x.url.endswith('/lab/catalog-import')) as response:form.locator('button.btn').click()
        assert response.value.status==200
        form.locator('[name=commit]').check()
        with page.expect_response(lambda x:x.url.endswith('/lab/catalog-import')) as response:form.locator('button.btn').click()
        assert response.value.status==200 and 'rows' not in response.value.json()
        expect(form.locator('.m5-preview')).to_contain_text('Đã nạp 1 chỉ số')
        no_horizontal_scroll(page)
        assert not errors,errors;browser.close()
