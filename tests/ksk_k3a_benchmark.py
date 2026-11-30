"""Reproducible batch benchmark using a 300-person synthetic roster."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from multiprocessing import get_context
from threading import Event, Thread
from time import perf_counter

import psutil
import pymupdf

from app.ksk_k3a_exports import batch_pdf
from app.ksk_mau03 import GROUP_SQL, create_record, digest, signing_snapshot, store_section
from app.ksk_mau03_fields import visible_clinical
from app.ksk_mau03_pdf import printed_model
from tests.ksk_cases import ok, person, setup_group, upload, workbook
from tests.ksk_mau03_cases import CLINICAL_VALUES, CONCLUSION, PHYSICAL, PREFIX, signature_png


def benchmark_batch(clients, db, doctor):
    operator = clients['ksk']
    group = setup_group(operator, clients['manager'], doctor)
    ok(clients['admin'].put(PREFIX + '/settings', json={'symbol': 'MD'}))
    rows = workbook([person(i, sex='Nam' if i % 2 else 'Nữ') for i in range(1, 301)])
    plan = ok(upload(operator, group['group'], rows))
    ok(upload(operator, group['group'], rows, plan['preview_id']))
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    image = signature_png()
    image_hash = sha256(image).hexdigest()
    signer = 'Bác sĩ kết luận giả lập'
    user = {'id': doctor}
    with db(True) as c:
        group_id = group['group_id']
        group_info = dict(c.execute(GROUP_SQL + ' WHERE g.id=?', (group_id,)).fetchone())
        group_info['contract_id'] = int(group['contract'].split('/')[-1])
        members = list(c.execute('SELECT * FROM ksk_members WHERE group_id=? ORDER BY id', (group_id,)))
        assert len(members) == 300
        for member in members:
            record = create_record(c, member, group_info, user, stamp)
            admin = json.loads(c.execute("SELECT data FROM ksk_m03_sections WHERE member_id=? AND section='admin'",
                                         (member['id'],)).fetchone()[0])
            values = {'admin': admin, 'physical': PHYSICAL, 'conclusion': CONCLUSION,
                      'periodic': {'results': [{'name': f'Xét nghiệm giả lập {i}', 'result': 'Trong khoảng tham chiếu'}
                                               for i in range(1, 7)]},
                      **{key: CLINICAL_VALUES[key] for key in visible_clinical(admin)}}
            for key, fields in values.items():
                if key != 'admin':
                    store_section(c, record, key, fields, user, stamp)
            model = printed_model(record, values)
            content, _, _ = signing_snapshot(c, record, model)
            c.execute('''INSERT INTO ksk_m03_signatures(member_id,section,signed_by,signed_at,signer_name,content_hash,image_sha256,image)
                VALUES(?,?,?,?,?,?,?,?)''', (member['id'], 'conclusion', doctor, stamp, signer,
                                             digest([content['conclusion'], signer]), image_hash, image))
            c.execute('UPDATE ksk_m03_records SET locked_at=?,conclusion_valid=1 WHERE member_id=?', (stamp, member['id']))

    # A fresh process for each kind keeps the seeding process and the preceding
    # PDF out of the RSS baseline.
    context = get_context('spawn')
    with context.Pool(1, maxtasksperchild=1) as pool:
        results = dict(pool.starmap(measure_batch, [(group_info, kind) for kind in ('guide', 'paper', 'results')], chunksize=1))
    print(json.dumps(results, ensure_ascii=False))
    return results


def measure_batch(group_info, kind):
    from app.database import db

    process = psutil.Process()
    done = Event()
    baseline = process.memory_info().rss
    rss_peak = baseline

    def sample():
        nonlocal rss_peak
        while not done.wait(.01):
            rss_peak = max(rss_peak, process.memory_info().rss)

    sampler = Thread(target=sample)
    sampler.start()
    started = perf_counter()
    try:
        with db() as c:
            output = batch_pdf(c, group_info, kind, None)
    finally:
        elapsed = perf_counter() - started
        done.set()
        sampler.join()
        rss_peak = max(rss_peak, process.memory_info().rss)
    with output:
        data = output.read()
    with pymupdf.open(stream=data, filetype='pdf') as pdf:
        label = 'PHIẾU CHỈ DẪN KHÁM SỨC KHỎE' if kind == 'guide' else 'Mẫu số 03'
        assert sum(label in page.get_text() for page in pdf) == 300
        return kind, {'seconds': round(elapsed, 2), 'rss_base_mib': round(baseline/2**20, 1),
                      'rss_peak_mib': round(rss_peak/2**20, 1), 'rss_delta_mib': round((rss_peak-baseline)/2**20, 1),
                      'file_mib': round(len(data)/2**20, 2), 'pages': len(pdf)}
