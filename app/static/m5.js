'use strict';
/* global connectedFetch, readConnected, openSharedDialog, showSaveError, r4Queue, queueBack */
const M5={
 afterCloseLabel:'Có kết quả điều chỉnh sau khi đóng lượt',importPreviews:new WeakMap(),
 roundedPreview(value,decimals){const m=String(value).trim().replace(',','.').match(/^([+-]?)(\d*)(?:\.(\d*))?(?:e([+-]?\d+))?$/i);if(!m||!(m[2]||m[3]))return null;const e=Number(m[4]||0);if(!Number.isInteger(e)||Math.abs(e)>50)return null;const scale=(m[3]||'').length-e;if(scale<=decimals)return null;let n=BigInt((m[2]||'0')+(m[3]||''));const divisor=10n**BigInt(scale-decimals);n=(n+divisor/2n)/divisor;const digits=String(n).padStart(decimals+1,'0');return (m[1]==='-'&&n!==0n?'-':'')+(decimals?digits.slice(0,-decimals)+','+digits.slice(-decimals):digits)},
 roundingHint(row){const hint=row.querySelector('.m5-rounding');if(!hint)return;const value=this.roundedPreview(row.querySelector('[name=value]').value,Number(row.dataset.decimals));hint.textContent=value===null?'':'Sẽ làm tròn thành '+value},
 async reviewQueue(){
  if(this.reviewUser!==auth.user.id){
   this.reviewUser=auth.user.id;
   this.reviewOffset=0;
  }
  const q=await api('/lab/queue?status=pending_review&limit=30&offset='+this.reviewOffset);
  const rows=q.items.map(x=>({
   id:x.report_id,number:x.order_id,name:x.patient_name,sub:x.name,status:'pending_review',
   note:`Duyệt phiếu #${x.report_id}${x.visit_status==='completed'&&x.replaces_id?' · Điều chỉnh sau đóng lượt':''}`
  }));
  const pager=`<div class="toolbar-actions"><button data-m5="review-prev" ${this.reviewOffset?'':'disabled'}>Trang trước</button>
   <button data-m5="review-next" ${this.reviewOffset+30<q.total?'':'disabled'}>Trang sau</button></div>`;
  return `<div data-clinical-view>`+card('<p>Chờ duyệt: <b data-count="lab_pending_review">'+q.total+'</b></p>'+
   r4Queue(rows,'m5-review',null)+pager,'Chờ duyệt xét nghiệm')+'</div>';
 },
 selected:null,status:'',offset:0,review:false,testId:null,serviceId:null,catalog:[],groups:{hematology:'Huyết học',biochemistry:'Sinh hóa',urine:'Nước tiểu',other:'Khác'},stages:{waiting_sample:'Chờ lấy mẫu',working:'Đang làm',pending_review:'Chờ duyệt',approved:'Đã duyệt'},
 input(label,name,value='',numeric=false){return `<label class="field">${esc(label)}<input name="${name}" value="${esc(value??'')}" ${numeric?'inputmode="decimal"':''}></label>`},
 select(label,name,values,value){return `<label class="field">${esc(label)}<select name="${name}">${values.map(([v,l])=>`<option value="${esc(v)}" ${String(value)===String(v)?'selected':''}>${esc(l)}</option>`).join('')}</select></label>`},
 table(p,history=false){return t(p.items.map(x=>`<tr class="${x.flag?'m5-abnormal':''}"><td>${esc(x.name)} (${esc(x.abbreviation)})${x.note?'<p>'+esc(x.note)+'</p>':''}</td><td>${esc(x.display_value??x.value)}</td><td>${esc(x.flag)}</td><td>${esc(x.reference_text)}</td><td>${esc(x.unit)}</td>${history?`<td><button data-m5="history" data-test="${x.test_id}" data-decimals="${x.decimals}" data-visit="${sel.visit}">Lịch sử chỉ số</button></td>`:''}</tr>`),['Tên chỉ số','Kết quả','Cờ','Khoảng tham chiếu','Đơn vị',...(history?['Lịch sử']:[])])},
 prints(p){return `<div class="multi-actions">${cap('doctor')&&p.status==='approved'&&p.approved_by===auth.user.id?`<button type="button" class="ghost" data-s2c-sign="lab_report" data-id="${p.id}">Ký</button>`:''}${[...new Set(p.items.map(x=>x.group_name))].map(g=>['pdf','docx'].map(fmt=>`<button data-m5="print" data-id="${p.id}" data-group="${g}" data-fmt="${fmt}">${fmt==='pdf'?'PDF':'Word'} ${this.groups[g]}</button>`).join('')).join('')}</div>`},
 async visit(vid){const result=await api('/lab/visits/'+vid+'/results');return (result.adjusted_after_close?'<p class="notice m5-after-close">'+this.afterCloseLabel+'</p>':'')+(result.waiting?'<p>Đang làm: '+result.waiting+' chỉ định xét nghiệm chưa duyệt.</p>':'')+result.reports.map(p=>`<article><h3>Phiếu XN-${p.id}${p.replaces_id?' · BẢN ĐIỀU CHỈNH, thay thế phiếu XN-'+p.replaces_id:''}</h3>${this.table(p,true)}<p>Nhận xét: ${esc(p.comment)} · Duyệt: ${esc(p.approver_name)} · ${showDay(p.approved_at)}</p>${this.prints(p)}</article>`).join('')},
 async queue(){
  if(this.listUser!==auth.user.id){
   this.listUser=auth.user.id;this.selected=null;this.status='';this.offset=0;this.review=false;
  }
  const result=await api('/lab/queue?'+new URLSearchParams({status:this.status,offset:this.offset,limit:30}));
  const stages=Object.entries(this.stages);
  const counts=await Promise.all(stages.map(async ([stage])=>{
   const page=await api('/lab/queue?'+new URLSearchParams({status:stage,limit:1}));
   return page.total;
  }));
  const summary=stages.map(([stage,label],i)=>{
   return `<div class="r2-stat r4-stat r4-stage-${stage}"><span>${esc(label)}</span><b>${counts[i]}</b></div>`;
  }).join('');
  const filters=[['','Tất cả'],...stages].map(([value,label])=>{
   return `<button type="button" data-r4-stage="${value}" aria-pressed="${this.status===value}">${esc(label)}</button>`;
  }).join('');
  const rows=result.items.map(x=>({
   id:x.report_id,number:x.order_id,orderId:x.order_id,
   name:x.patient_name,sub:x.name+' · Chỉ định #'+x.order_id,
   status:x.stage==='approved'?'reviewed':x.stage,
   note:(x.visit_status==='completed'&&x.replaces_id?'Điều chỉnh sau đóng lượt · ':'')+
    (x.report_id?'Mở phiếu':'Lập phiếu theo chỉ số')
  }));
  const list=`<section class="card r4-m5-list" data-queue-list><div class="r4-tabs">${filters}</div>
   <p>${result.total} chỉ định</p>${r4Queue(rows,'lab-report',this.selected)}
   <div class="toolbar-actions"><button data-m5="prev" ${this.offset?'':'disabled'}>Trang trước</button><button data-m5="next" ${this.offset+30<result.total?'':'disabled'}>Trang sau</button></div></section>`;
  const detail=this.selected?`<div class="r4-m5-editor" data-clinical-view data-queue-detail="${this.selected}">${queueBack}<p class="r3-narrow-note">Màn hẹp chỉ để xem. Mở trên máy tính để nhập kết quả xét nghiệm.</p>${await this.editor(this.selected)}</div>`:'';
  return `<div class="r4-m5-top" data-queue-list><section class="r2-hero r4-blue"><h1>Phiếu xét nghiệm</h1>
   <p>Nhập kết quả theo từng chỉ số; bác sĩ duyệt trước khi trả.</p><p class="stock-narrow-note">Màn hẹp chỉ để xem. Mở trên máy tính để lập phiếu xét nghiệm.</p></section>${summary}</div><div class="r4-layout">${list}${detail}</div>`;
 },
 async open(button){
  this.review=false;
  this.selected=Number(button.dataset.id)||(await M6.request('/lab/orders/'+button.dataset.order+'/reports',{method:'POST'})).id;
 },
 async editor(id){const p=await api('/lab/reports/'+id+(this.review?'/review':''));if(!p.items.length)return empty('Đang làm, chưa có kết quả đã duyệt.');this.current=p;const editable=cap('technician')&&p.status!=='approved';const identity=`<div class="patient-head"><span class="r4-name" title="${esc(p.patient.full_name)}">${esc(p.patient.full_name)}</span> · ${esc(p.patient.code)} · Phiếu XN-${p.id}</div>`;const annotation=p.replaces_id?`<p>BẢN ĐIỀU CHỈNH, thay thế phiếu XN-${p.replaces_id} · ${esc(p.adjustment_reason)}</p>`:'';
 if(!editable)return card(identity+annotation+this.table(p)+`<p>Người thực hiện: ${esc(p.performer_name)} · Người duyệt: ${esc(p.approver_name)}</p><p>${esc(p.comment)}</p>`+(p.status==='approved'?this.prints(p):'')+(this.review?`<button data-m5="approve" data-id="${id}" data-version="${p.version}">Duyệt và khóa phiếu</button>`:'')+(cap('technician')&&p.status==='approved'?`<button data-m5="adjust" data-id="${id}" data-version="${p.version}">Tạo phiếu điều chỉnh</button>`:''),'Kết quả xét nghiệm');
 return card(identity+annotation+`<p>${p.status==='pending_review'?'Chờ duyệt':'NHÁP – CHƯA DUYỆT'}</p><form data-m5-form="result" data-id="${id}" data-version="${p.version}" class="fields"><div class="wide">Nhập ngày giờ Việt Nam dạng dd/mm/yyyy HH:mm.</div>${this.input('Thời điểm lấy mẫu','sample_at',p.sample_at?showDay(p.sample_at):'')}${this.input('Thời điểm có kết quả','result_at',p.result_at?showDay(p.result_at):'')}<div class="wide m5-result-rows">${p.items.map(x=>{
  return this.resultRow(x);
 }).join('')}</div><label class="field wide">Nhận xét chung<textarea name="comment">${esc(p.comment)}</textarea></label><p class="wide">Người thực hiện được ghi theo tài khoản kỹ thuật viên lưu phiếu.</p><div class="r4-result-actions wide"><span>${p.items.filter(x=>x.flag).length} chỉ số bất thường</span><button class="btn">Lưu nháp kết quả</button><button type="button" class="btn-blue" data-m5="submit" data-id="${id}" data-version="${p.version}">Gửi chờ duyệt</button></div><div class="m5-errors wide" role="alert"></div></form>`+this.prints(p),'Nhập kết quả theo chỉ số')},
 resultRow(x){
  const value=x.result_type==='choice'?this.select('Kết quả','value',[['','Chưa nhập'],...x.choices.map(choice=>{
   return [choice,choice];
  })],x.value):this.input('Kết quả','value',x.result_type==='number'?(x.raw_value??x.value):x.value,x.result_type==='number');
  const rounded=this.roundedPreview(x.raw_value??x.value,x.decimals);
  return `<fieldset class="m5-result-row r4-index-row" data-test="${x.test_id}" data-decimals="${x.decimals}"><legend>${esc(x.name)}</legend><div class="r4-index"><b title="${esc(x.name)}">${esc(x.name)}</b><span>${esc(x.abbreviation)}</span></div><div class="r4-value">${value}<span class="${x.flag?'m5-abnormal':'muted'}">${esc(x.flag)}</span></div><span class="r4-reference">${esc(x.reference_text)}</span><span>${esc(x.unit)}</span>${x.result_type==='number'?'<span class="m5-rounding wide" role="status">'+(rounded!==null?'Sẽ làm tròn thành '+rounded:'')+'</span>':''}<div class="r4-index-note wide">${this.input('Ghi chú chỉ số','note',x.note)}</div></fieldset>`;
 },
 reference(r={}){return `<fieldset class="m5-reference fields">${this.select('Giới','sex',[['chung','Chung'],['Nam','Nam'],['Nữ','Nữ']],r.sex||'chung')}${[['Tuổi từ (tháng)','age_from'],['Tuổi đến (tháng)','age_to'],['Cận dưới','lower_value'],['Cận trên','upper_value']].map(([l,k])=>this.input(l,k,r[k]??'',true)).join('')}${this.input('Giá trị bình thường (định tính/chữ)','normal_value',r.normal_value||'')}<button type="button" data-m5="remove-ref">Bỏ tham chiếu</button></fieldset>`},
 async admin(){const data=await api('/lab/catalog');this.catalog=data.items;const services=await api('/lab/services');const test=this.catalog.find(x=>x.id===this.testId)||null;const link=services.find(x=>x.id===this.serviceId)||services[0];this.serviceId=link?.id;
 return card(`<button data-m5="template">Tải Excel mẫu rỗng</button><button data-m5="export">Xuất danh mục và tham chiếu</button><p>Khung chỉ số chỉ gợi ý tên/đơn vị. Quản trị phải rà soát; không có sẵn khoảng tham chiếu y khoa.</p><form data-m5-form="import"><label>Excel chỉ số / tham chiếu<input name="file" type="file" accept=".xlsx" required></label><label class="m5-import-confirm hidden"><input type="checkbox" name="commit" disabled> Nạp sau khi đã xem trước đúng tệp</label><button class="btn">Xem trước / Nạp danh mục</button><div class="m5-preview" role="alert"></div></form>`,'Danh mục chỉ số xét nghiệm')+card(`<label>Chọn chỉ số để sửa<select data-m5-test><option value="">Tạo chỉ số mới</option>${this.catalog.map(x=>`<option value="${x.id}" ${test?.id===x.id?'selected':''}>${esc(x.code)} · ${esc(x.name)}${x.active?'':' (ngừng dùng)'}</option>`).join('')}</select></label><form data-m5-form="test" data-id="${test?.id||''}" class="fields">${[['Mã nội bộ','code'],['Tên chỉ số','name'],['Viết tắt','abbreviation'],['Đơn vị','unit'],['Số thập phân','decimals'],['Thứ tự in','print_order']].map(([l,k])=>this.input(l,k,test?.[k]??(['decimals','print_order'].includes(k)?0:''))).join('')}${this.select('Nhóm','group_name',Object.entries(this.groups),test?.group_name||'other')}${this.select('Kiểu kết quả','result_type',[['number','Số'],['choice','Định tính chọn danh sách'],['text','Chữ']],test?.result_type||'number')}<label class="field">Các lựa chọn định tính (mỗi dòng một giá trị)<textarea name="choices">${esc((test?.choices||[]).join('\n'))}</textarea></label><label><input name="active" type="checkbox" ${!test||test.active?'checked':''}> Đang dùng</label><div class="wide"><h3>Khoảng tham chiếu</h3><p>Để trống khi chưa cấu hình. Không tự suy đoán cận y khoa. Tuổi tính bằng số tháng tròn tại ngày lấy mẫu, bao gồm hai đầu.</p><div class="m5-references">${(test?.references||[]).map(x=>this.reference(x)).join('')}</div><button type="button" data-m5="add-ref">Thêm khoảng tham chiếu</button></div><button class="btn">Lưu chỉ số và tham chiếu</button></form>`,'Sửa chỉ số / ngừng dùng')+card(services.length?`<label>Dịch vụ xét nghiệm<select data-m5-service>${services.map(x=>`<option value="${x.id}" ${link?.id===x.id?'selected':''}>${esc(x.name)}</option>`).join('')}</select></label><form data-m5-form="link" data-id="${link.id}"><div class="m5-link-list">${this.catalog.map(x=>`<label><input type="checkbox" name="test_ids" value="${x.id}" ${link.test_ids.includes(x.id)?'checked':''}> ${esc(this.groups[x.group_name])} · ${esc(x.abbreviation)} · ${esc(x.name)}${x.active?'':' (ngừng dùng, cần bỏ liên kết)'}</label>`).join('')}</div><button class="btn">Lưu liên kết chỉ số</button><p>Chỉ đổi liên kết, không đổi giá hay khoản phí.</p></form>`:'Chưa có dịch vụ xét nghiệm trong danh mục dịch vụ.','Liên kết dịch vụ ↔ chỉ số')},
 async dialog(id,review=false){
  if(review&&narrowClinical.matches)return;
  this.review=review;
  const dialog=document.createElement('dialog');
  dialog.className='m5-dialog';
  dialog.innerHTML='<button data-m5="close">Đóng</button>'+await this.editor(id);
  if(review&&narrowClinical.matches){
   this.review=false;
   return;
  }
  dialog.setAttribute('data-clinical-view','');
  document.body.append(dialog);
  applyNarrowClinicalView(document.body);
  dialog.showModal();
 },
 error(e){notify(e.message,true);const node=document.querySelector('.m5-errors,.m5-preview');if(node)node.textContent=(e.errors||[]).map(x=>(x.sheet||'')+' dòng '+x.row+': '+x.message).join(' · ')||e.message},
 time(v){if(!v.trim())return null;const m=v.trim().match(/^(\d{1,2}\/\d{1,2}\/\d{4})\s+(\d{2}):(\d{2})$/);if(!m||+m[2]>23||+m[3]>59)throw Error('Ngày giờ cần dạng dd/mm/yyyy HH:mm');return parseDay(m[1])+'T'+m[2]+':'+m[3]+':00+07:00'},
 async download(path,name){
  const response=await connectedFetch('/api'+path,{headers:authHeader()});
  if(!response.ok){
   const body=await readConnected(response,'GET','json',null);
   throw new Error(typeof body?.detail==='string'?body.detail:'Không tải được phiếu');
  }
  const url=URL.createObjectURL(await readConnected(response,'GET','blob'));
  const link=document.createElement('a');
  link.href=url;
  link.download=name;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
};
SCREENS['m5-queue']=()=>M5.queue();SCREENS['m5-admin']=()=>M5.admin();
menus.technician.push(['m5-queue','Xét nghiệm theo chỉ số']);menus.reception.push(['m5-queue','Phiếu xét nghiệm']);menus.admin.push(['m5-admin','Chỉ số xét nghiệm']);
Object.assign(LABEL,{lab_catalog_previewed:'Xem trước danh mục xét nghiệm',lab_adjusted_after_close:'Điều chỉnh kết quả sau đóng lượt',lab_report:'Phiếu xét nghiệm',lab_test:'Chỉ số xét nghiệm',lab_draft_updated:'Nhập / sửa / gửi kết quả nháp',lab_approved:'Duyệt phiếu xét nghiệm',lab_adjusted:'Lập phiếu điều chỉnh',lab_printed:'In phiếu xét nghiệm',lab_catalog_updated:'Sửa danh mục / tham chiếu xét nghiệm',lab_history_viewed:'Xem lịch sử chỉ số',lab_review_viewed:'Mở phiếu để duyệt'});
document.addEventListener('submit',async event=>{const form=event.target.closest('[data-m5-form]');if(!form)return;event.preventDefault();event.stopImmediatePropagation();if(form.dataset.busy)return;form.dataset.busy='1';
 const trigger=event.submitter||form.querySelector('button:not([type]),button[type=submit]');
 const previousError=form.nextElementSibling;
 if(previousError?.matches('.ui6-error'))previousError.remove();
 try{const f=new FormData(form),kind=form.dataset.m5Form;
 if(kind==='result'){const body={version:Number(form.dataset.version),sample_at:M5.time(f.get('sample_at')),result_at:M5.time(f.get('result_at')),comment:f.get('comment'),items:[...form.querySelectorAll('.m5-result-row')].map(r=>({test_id:Number(r.dataset.test),value:r.querySelector('[name=value]').value,note:r.querySelector('[name=note]').value}))};await M6.request('/lab/reports/'+form.dataset.id,{method:'PUT',body});await render();}
 if(kind==='test'){const body=Object.fromEntries(f);body.decimals=Number(body.decimals);body.print_order=Number(body.print_order);body.active=f.has('active');body.choices=body.choices.split('\n').map(s=>s.trim()).filter(Boolean);body.references=[...form.querySelectorAll('.m5-reference')].map(r=>Object.fromEntries([...r.querySelectorAll('input,select')].map(x=>[x.name,['age_from','age_to'].includes(x.name)?(x.value===''?null:Number(x.value)):x.value||(['lower_value','upper_value'].includes(x.name)?null:'')])));for(const key of ['sex','age_from','age_to','lower_value','upper_value','normal_value'])delete body[key];const id=form.dataset.id;const result=await M6.request('/lab/catalog'+(id?'/'+id:''),{method:id?'PUT':'POST',body});M5.testId=result.id;await render();}
 if(kind==='link'){await M6.request('/lab/services/'+form.dataset.id,{method:'PUT',body:{test_ids:f.getAll('test_ids').map(Number)}});await render();}
 if(kind==='import'){const input=form.querySelector('[name=file]'),file=input.files[0],proof=M5.importPreviews.get(form),commit=f.has('commit');if(commit&&(!proof||proof.file!==file))throw Error('Cần xem trước lại đúng tệp trước khi nạp');const body=new FormData();body.append('file',file);body.append('preview',commit?'false':'true');if(commit)body.append('fingerprint',proof.fingerprint);const r=await M6.request('/lab/catalog-import',{method:'POST',body});if(!form.isConnected||input.files[0]!==file)throw Error('Tệp đã thay đổi; cần xem trước lại');form.querySelector('.m5-preview').innerHTML=r.rows?`<p>${r.count} chỉ số hợp lệ, xem tối đa 50 dòng:</p>`+t(r.rows.slice(0,50).map(x=>`<tr><td>${x.row}</td><td>${esc(x.test.code)}</td><td>${esc(x.test.name)}</td><td>${x.test.references.length}</td></tr>`),['Dòng','Mã','Chỉ số','Số tham chiếu']):'Đã nạp '+r.count+' chỉ số';if(r.rows){M5.importPreviews.set(form,{file,fingerprint:r.fingerprint});form.querySelector('.m5-import-confirm').classList.remove('hidden');form.querySelector('[name=commit]').disabled=false;labelTables(form.querySelector('.m5-preview'))}}

 notify('Đã lưu / kiểm tra kết quả xét nghiệm');
 }catch(error){
  if(error.network&&form.isConnected)showSaveError(trigger||form,error,()=>form.requestSubmit(trigger||undefined));
  M5.error(error);
 }finally{delete form.dataset.busy}},true);
document.addEventListener('click',async event=>{const b=event.target.closest('[data-m5]');if(!b||b.matches('[data-action=pick]'))return;event.preventDefault();event.stopImmediatePropagation();if(b.disabled)return;
 const area=b.closest('form')||b;
 if(area.nextElementSibling?.matches('.ui6-error'))area.nextElementSibling.remove();
 if(narrowClinical.matches&&b.closest('[data-clinical-view]')&&b.matches(clinicalWrites))return;
 try{const action=b.dataset.m5,id=Number(b.dataset.id),version=Number(b.dataset.version);
 if(action==='close'){b.closest('dialog').remove();M5.review=false;return}
 if(action==='history'){const rows=await api('/lab/visits/'+b.dataset.visit+'/history/'+b.dataset.test);const d=document.createElement('dialog');d.className='m5-dialog';d.innerHTML='<button data-m5="close">Đóng</button><h2>Lịch sử chỉ số</h2>'+t(rows.map(x=>`<tr><td>${showDay(x.sample_at)}${x.adjusted_after_close?'<p>'+M5.afterCloseLabel+'</p>':''}</td><td>${esc(x.display_value??x.value)} ${esc(x.unit)}</td><td>${esc(x.flag)}</td></tr>`),['Ngày lấy mẫu','Giá trị','Cờ']);document.body.append(d);d.showModal();return}
 if(action==='review'){await M5.dialog(id,true);return}
 if(action==='view'){await M5.dialog(id);return}
 if(action==='print'){await M5.download('/lab/reports/'+id+'/form?'+new URLSearchParams({group:b.dataset.group,fmt:b.dataset.fmt}),'Xet_nghiem_'+id+'_'+b.dataset.group+'.'+b.dataset.fmt);return}
 if(action==='template'||action==='export'){await M5.download('/lab/catalog-file?template='+(action==='template'),'DANH_MUC_CHI_SO.xlsx');return}
 if(action==='add-ref'){b.closest('form').querySelector('.m5-references').insertAdjacentHTML('beforeend',M5.reference());return}
 if(action==='remove-ref'){b.closest('fieldset').remove();return}
 if(action==='submit'){if(b.closest('form').dataset.dirty)throw Error('Lưu các thay đổi trước khi gửi duyệt');await M6.request('/lab/reports/'+id+'/submit',{method:'POST',body:{version}});}
 if(action==='approve'){const result=await M6.request('/lab/reports/'+id+'/approve',{method:'POST',body:{version}});const warning=(result.warnings||[]).join(' ');if(warning){scopeWarnings.set(M5.current.order_id,warning);notify(warning,true)}b.closest('dialog').remove();M5.review=false;}
 if(action==='adjust'){
  if(!await openSharedDialog({
   title:'Lập phiếu điều chỉnh #'+id+'?',message:'Ghi lý do điều chỉnh kết quả xét nghiệm.',
   confirmLabel:'Lập phiếu điều chỉnh',reasonLength:8,trigger:b,
   run:async reason=>{
    if(narrowClinical.matches)throw Error('Mở trên máy tính để lập phiếu điều chỉnh.');
    M5.selected=(await M6.request('/lab/reports/'+id+'/adjust',{method:'POST',body:{version,reason}})).id;}
  }))return;
  await render();
  notify('Đã lập phiếu điều chỉnh',false,6000);
  return;
 }
 if(action==='review-prev')M5.reviewOffset=Math.max(0,M5.reviewOffset-30);if(action==='review-next')M5.reviewOffset+=30;
 if(action==='prev')M5.offset=Math.max(0,M5.offset-30);if(action==='next')M5.offset+=30;
 await render();
 }catch(error){
  if(error.network&&b.isConnected)showSaveError(b,error,()=>b.click());
  M5.error(error);
 }},true);
document.addEventListener('input',event=>{const f=event.target.closest('[data-m5-form=result]');if(f){f.dataset.dirty='1';const row=event.target.closest('.m5-result-row');if(row&&event.target.name==='value')M5.roundingHint(row)}});
document.addEventListener('change',async event=>{const el=event.target;try{const form=el.closest('[data-m5-form=import]');if(form&&el.name==='file'){M5.importPreviews.delete(form);form.querySelector('.m5-import-confirm').classList.add('hidden');const confirm=form.querySelector('[name=commit]');confirm.checked=false;confirm.disabled=true;form.querySelector('.m5-preview').textContent='';}if(el.matches('[data-m5-filter]')){M5.status=el.value;M5.offset=0;await render()}if(el.matches('[data-m5-test]')){M5.testId=Number(el.value)||null;await render()}if(el.matches('[data-m5-service]')){M5.serviceId=Number(el.value);await render()}}catch(e){M5.error(e)}});

document.addEventListener('click',async event=>{
 const tab=event.target.closest('[data-r4-stage]');
 if(!tab)return;
 M5.status=tab.dataset.r4Stage;M5.offset=0;
 await render();
});
