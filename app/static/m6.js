'use strict';
/* global bindManagementTables, connectedFetch, readConnected, openSharedDialog, runSaving, showSaveError, savingButton, stockDownload */
const M6={
 fields:[['Tên thuốc','name'],['Hoạt chất','ingredient'],['Tên thương mại','brand_name'],['Hàm lượng','strength'],['Đơn vị','unit'],['Số lượng','quantity'],['Liều mỗi lần','dose'],['Đơn vị liều (để trống dùng đơn vị thuốc)','dose_unit'],['Số lần/ngày','frequency'],['Đường dùng','route'],['Thời điểm dùng','timing'],['Số ngày dùng','days'],['Ghi chú','notes'],['Lý do vẫn kê khi đã biết dị ứng','allergy_reason'],['Lý do số lượng khác cách dùng','quantity_reason'],['Lý do xác nhận tên gần chất kiểm soát','controlled_reason']],
 statuses:{draft:'Nháp',locked:'Đã khóa',cancelled:'Đã hủy'},
 selected:null,edit:null,filter:'locked',offset:0,listUser:null,drugOffset:0,drugQuery:'',
 input(label,key,value=''){return `<label class="field m6-field m6-field-${key}">${esc(label)}<input name="${key}" value="${esc(value)}" autocomplete="off" ${key==='name'?'required':''}><span class="m6-suggestions"></span><span class="m6-error" role="alert"></span></label>`},
 row(item={}){return `<fieldset class="m6-row fields${item.allergy_message?' m6-allergy':''}"><legend class="r3-drug-number">Dòng thuốc</legend>${item.controlled_warning?`<p class="notice wide">${esc(item.controlled_warning)}</p>`:''}${item.controlled_label?`<p class="notice wide">${esc(item.controlled_label)}</p>`:''}${item.quantity_warning?`<p class="notice wide">${esc(item.quantity_warning)}</p>`:''}${item.allergy_message?`<p class="m6-errors wide" role="alert">${esc(item.allergy_message)}</p>`:''}${['name','strength','ingredient','brand_name','unit','route'].map(key=>{const [label]=this.fields.find(([,k])=>k===key);return this.input(label,key,item[key]||'')}).join('')+`<div class="m6-dose-grid wide">${['dose','frequency','days','quantity'].map(key=>{const [label]=this.fields.find(([,k])=>k===key);return this.input(label,key,item[key]||'')}).join('')}</div>`+this.fields.filter(([,k])=>!['name','strength','ingredient','brand_name','unit','route','dose','frequency','days','quantity'].includes(k)).map(([l,k])=>this.input(l,k,item[k]||'')).join('')}<label class="check wide"><input type="checkbox" name="allergy_acknowledged" ${item.allergy_acknowledged?'checked':''}> Đã biết dị ứng, vẫn kê</label><label class="check wide"><input type="checkbox" name="quantity_acknowledged" ${item.quantity_acknowledged?'checked':''}> Số lượng khác cách dùng</label><label class="check wide"><input type="checkbox" name="controlled_acknowledged" ${item.controlled_acknowledged?'checked':''}> Đã rà soát tên gần chất kiểm soát</label><button type="button" data-m6="remove">Xóa dòng</button></fieldset>`},
 async request(path,options={}){
  const file=options.body instanceof FormData;
  const response=await connectedFetch('/api'+path,{
   ...options,headers:{...authHeader(),...(file?{}:{'Content-Type':'application/json'})},
   body:options.body?(file?options.body:JSON.stringify(options.body)):undefined
  });
  const body=await readConnected(response,options.method||'GET');
  if(!response.ok){
   const error=new Error(typeof body.detail==='string'?body.detail:body.detail?.message||'Không lưu được');
   error.errors=body.detail?.errors||[];
   throw error;
  }
  return body;
 },
 async replace(id){
  const rx=await api('/clinical-prescriptions/'+id);
  const body={
   visit_id:rx.visit_id,replaces_id:rx.locked_at?id:null,
   items:rx.items.map(x=>Object.fromEntries(this.fields.map(([,k])=>[k,k==='allergy_reason'?'':x[k]||'']))),
   lifestyle_advice:rx.lifestyle_advice,follow_up_advice:rx.follow_up_advice,purchase_advice:rx.purchase_advice
  };
  const result=await this.request('/clinical-prescriptions',{method:'POST',body});
  this.selected=result.id;
  await render();
  notify('Đã tạo đơn nháp',false,6000);
 },
 async download(id,format,printWindow){
  try{
   const path='/api/clinical-prescriptions/'+id+(format==='json'?'/json':'/form?fmt='+format);
   const response=await connectedFetch(path,{headers:authHeader()});
   if(!response.ok){
    const body=await readConnected(response,'GET','json',null);
    throw new Error(typeof body?.detail==='string'?body.detail:'Không xuất được đơn');
   }
   const url=URL.createObjectURL(await readConnected(response,'GET','blob'));
   if(printWindow)printWindow.location.href=url;
   else{
    const link=document.createElement('a');
    link.href=url;
    link.download='Don_thuoc_'+id+'.'+format;
    link.click();
   }
   setTimeout(()=>URL.revokeObjectURL(url),printWindow?60000:1000);
  }catch(error){
   printWindow?.close();
   throw error;
  }
 },
 async lock(button,id,version){
  const form=button.closest('form');
  if(form?.dataset.dirty==='1')throw new Error('Lưu nháp các thay đổi trước khi khóa');
  const print=button.dataset.print==='true';
  let printWindow=null;
  const accepted=await openSharedDialog({
   title:'Khóa đơn thuốc #'+id+'?',message:'Sau khi khóa, muốn thay đổi cần lập đơn thay thế.',
   confirmLabel:print?'Khóa đơn và in':'Khóa đơn',trigger:button,
   run:async()=>{
    if(print)printWindow=window.open('','_blank');
    try{await this.request('/clinical-prescriptions/'+id+'/lock',{method:'POST',body:{version}});}
    catch(error){
     printWindow?.close();
     printWindow=null;
     this.showErrors(error);
     throw error;
    }
   }
  });
  if(!accepted)return;
  await render();
  notify('Đã khóa đơn thuốc',false,6000);
  if(print){
   try{await this.download(id,'pdf',printWindow);}
   catch(error){
    const anchor=document.querySelector(`[data-m6-download="${id}"][data-fmt="pdf"]`);
    if(anchor)showSaveError(anchor,error,()=>anchor.click());
    notify(error.message,true);
   }
  }
 },
 async visit(vid,done){const list=await api('/clinical-prescriptions?visit_id='+vid+'&limit=100');let selected=list.items.find(x=>x.id===this.selected)||list.items[0];let rx=selected?await api('/clinical-prescriptions/'+selected.id):null;this.edit=rx;
 const ingredientCounts=new Map();for(const item of rx?.items||[])for(const name of (item.ingredient||'').split('+').map(x=>x.trim()).filter(Boolean)){const key=name.normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'d').replace(/Đ/g,'D').toLowerCase().trim();ingredientCounts.set(key,{name,count:(ingredientCounts.get(key)?.count||0)+1})}
 const duplicates=[...ingredientCounts.values()].filter(x=>x.count>1).map(x=>x.name);
 const duplicateNotice=duplicates.length?`<p class="notice m6-warning" role="alert">Trùng hoạt chất trong đơn: ${esc(duplicates.join(', '))}</p>`:'';
 const history=duplicateNotice+list.items.map(x=>`<button type="button" class="ghost" data-m6="select" data-id="${x.id}">#${x.id} · ${this.statuses[x.status]}</button>`).join('');
 const print=rx?this.printButtons(rx.id,rx.status==='locked'):'';
 if(rx&&rx.status!=='draft')return history+`<p>${this.statuses[rx.status]} · ${esc(rx.local_code||'MÃ NHÁP – CHƯA CÓ MÃ CƠ SỞ')} · CHƯA LIÊN THÔNG</p>`+this.lockedContent(rx)+print+`<button type="button" data-m6="replace" data-id="${rx.id}">Kê đơn mới thay thế</button>`+(rx.status!=='cancelled'?`<button type="button" class="btn-danger smallbtn" data-m6="cancel" data-id="${rx.id}" data-version="${rx.version}">Hủy đơn có lý do</button>`:'');
 if(done)return history+empty('Lượt đã hoàn tất; không sửa đơn nháp.');
 return history+`<header class="r3-rx-heading"><h2>Kê đơn</h2><span>Đơn nháp · chưa liên thông</span></header><form class="r3-rx-form" data-m6-form="rx" data-visit="${vid}" data-id="${rx?.id||''}" data-version="${rx?.version||0}" data-replaces="${rx?.replaces_id||''}"><p>CHƯA LIÊN THÔNG · Nháp được thiếu hoạt chất. Khi khóa phải bổ sung hoạt chất; tách nhiều hoạt chất bằng dấu +.</p><label class="r3-drug-search field"><input placeholder="Thêm thuốc: gõ tên hoặc hoạt chất, không dấu cũng được" data-r3-drug-search autocomplete="off" aria-label="Thêm thuốc: gõ tên hoặc hoạt chất"><span class="m6-suggestions"></span></label><div class="m6-rows">${(rx?.items||[{}]).map(x=>this.row(x)).join('')}</div><button type="button" class="ghost" data-m6="add">Thêm dòng thuốc</button><div class="fields">${[['Chế độ dinh dưỡng, sinh hoạt','lifestyle_advice'],['Lịch tái khám','follow_up_advice'],['Thời hạn tốt nhất để mua thuốc','purchase_advice']].map(([l,k])=>this.input(l,k,rx?.[k]||'')).join('')}</div><div class="r2-dock r3-rx-dock"><button type="submit" class="btn ${rx?'r3-rx-secondary':''}">Lưu đơn</button>${rx?`<button type="button" class="ghost" data-m6-download="${rx.id}" data-fmt="pdf" data-r3-print="true">In nháp</button><button type="button" class="r3-lock-primary" data-m6="lock" data-print="true" data-id="${rx.id}" data-version="${rx.version}">Khóa đơn và in</button><button type="button" class="btn-danger smallbtn" data-m6="cancel" data-id="${rx.id}" data-version="${rx.version}">Hủy đơn nháp</button>`:''}</div><div class="m6-errors" role="alert"></div></form>`+print},
 itemTable(rx){return t((rx.printed_items||rx.items).map((x,i)=>`<tr><td>${i+1}</td><td>${esc(x.display_name||x.name)} ${esc(x.strength)}</td><td>${esc(x.quantity)} ${esc(x.unit)}</td><td>${esc(x.dose)} ${esc(x.dose_unit||x.unit)} × ${esc(x.frequency)} lần/ngày; ${esc(x.route)}; ${esc(x.timing)}; ${esc(x.days)} ngày${x.notes?`<p class="r3-rx-advice">${esc(x.notes)}</p>`:''}</td></tr>`),['STT','Thuốc','Số lượng','Cách dùng'])},
 lockedContent(rx){
  const advice=[['Chế độ dinh dưỡng, sinh hoạt',rx.lifestyle_advice],['Lịch tái khám',rx.follow_up_advice],
   ['Thời hạn tốt nhất để mua thuốc',rx.purchase_advice]].filter(([,text])=>text);
  return this.itemTable(rx)+advice.map(([label,text])=>`<p class="r3-rx-advice"><b>${label}</b><br>${esc(text)}</p>`).join('');
 },
 printButtons(id,locked=false){return `<div class="multi-actions">${locked?`<button type="button" class="btn" data-m6-download="${id}" data-fmt="pdf" data-r3-print="true">In đơn</button>`:''}${cap('doctor')?`<button type="button" class="ghost" data-s2c-sign="clinical_rx" data-id="${id}">Ký</button>`:''}<button class="ghost" data-m6-download="${id}" data-fmt="pdf">Tải PDF đơn</button><button class="ghost" data-m6-download="${id}" data-fmt="docx">Tải Word đơn</button>${cap('doctor')?`<button class="ghost" data-m6-download="${id}" data-fmt="json">Xuất JSON đơn đã khóa</button>`:''}</div>`},
 listRow(rx){
  const key=[rx.local_code,rx.id,rx.visit_id,rx.visit_code,rx.patient_name].filter(Boolean).join(' ');
  const medications=(rx.medication_summary||[]).map(item=>{
   const label=`${item.name} × ${item.quantity} ${item.unit}`;
   return `<li title="${esc(label)}">${esc(label)}</li>`;
  });
  if(rx.medication_more)medications.push(`<li>+${rx.medication_more}</li>`);
  const tone={locked:'done',draft:'warn',cancelled:'neutral'}[rx.status];
  const status=`<span class="queue-chip queue-chip-${tone}">${this.statuses[rx.status]}</span>`;
  const dispensing=rx.locked_at&&rx.dispensation_status===null?'<span class="queue-chip queue-chip-neutral">Chưa có dữ liệu cấp phát</span>':'';
  return `<tr data-r3-rx-key="${esc(key)}">
   <td><b>${esc(rx.local_code||'#'+rx.id)}</b><div class="muted">Lượt ${esc(rx.visit_code||'#'+rx.visit_id)}</div></td>
   <td><b class="waiting-name" title="${esc(rx.patient_name||'')}">${esc(rx.patient_name||'—')}</b></td>
   <td>${medications.length?'<ul class="locked-rx-summary">'+medications.join('')+'</ul>':'—'}</td>
   <td>${status}<br>${esc(rx.local_code||'CHƯA CÓ MÃ ĐƠN')}<br>CHƯA LIÊN THÔNG<div>${dispensing}</div></td>
   <td><button data-m6="view" data-id="${rx.id}">Xem nội dung đơn</button>${this.printButtons(rx.id,rx.status==='locked')}</td>
  </tr>`;
 },
 async list(){
  if(this.listUser!==auth.user.id){
   this.listUser=auth.user.id;
   this.filter='locked';
   this.offset=0;
  }
  const q=new URLSearchParams({status:this.filter,limit:30,offset:this.offset});
  const result=await api('/clinical-prescriptions?'+q);
  const filters=Object.entries(this.statuses).filter(([key])=>cap('doctor')||key==='locked').map(([key,label])=>{
   return `<option value="${key}" ${key===this.filter?'selected':''}>${label}</option>`;
  }).join('');
  const toolbar=`<div class="toolbar-actions"><label>Lọc trạng thái <select data-m6-filter>${filters}</select></label>
   <span>${result.total} đơn</span><input data-r3-rx-search placeholder="Tìm tên, mã đơn hoặc mã lượt trên trang này"
    aria-label="Tìm tên, mã đơn hoặc mã lượt trên trang này"></div>`;
  const columns=['Số đơn','Người bệnh','Thuốc','Trạng thái','In / xuất'];
  const rows=result.items.length?
   `<div class="tablebox" tabindex="0" aria-label="Danh sách đơn thuốc"><table class="table">
    <colgroup>${columns.map(()=>'<col>').join('')}</colgroup>
    <thead><tr>${columns.map(label=>`<th scope="col">${label}</th>`).join('')}</tr></thead>
    <tbody>${result.items.map(rx=>this.listRow(rx)).join('')}</tbody></table></div>`:
   empty('Chưa có đơn trong danh sách này. Chọn trạng thái khác nếu có.');
  const pager=`<div class="toolbar-actions"><button data-m6="prev" ${this.offset?'':'disabled'}>Trang trước</button>
   <button data-m6="next" ${this.offset+30<result.total?'':'disabled'}>Trang sau</button></div>`;
  return `<section class="r3-locked"><div class="r2-top"><section class="r2-hero"><h1>Đơn thuốc đã khóa</h1>
   <p>Đơn đã xác nhận không sửa được. Muốn thay đổi: tạo đơn thay thế có lý do.</p></section>
   ${r2Stats([['prescriptions',this.statuses[this.filter],result.total]])}</div>
   ${card(toolbar+rows+pager,'Danh sách đơn thuốc')}</section>`;
 },
 async admin(){const s=await api('/prescription-settings');const drugs=await api('/drugs?status=unreviewed&limit=100&offset='+this.drugOffset+'&q='+encodeURIComponent(this.drugQuery));this.drugs=drugs;return card(`<form data-m6-form="settings" class="fields">${[['Mã cơ sở KCB (5 ký tự)','clinic_facility_code'],['Tên đơn vị','clinic_name'],['Địa chỉ cơ sở','clinic_address'],['Điện thoại cơ sở','clinic_phone']].map(([l,k])=>this.input(l,k,s[k])).join('')}<button class="btn">Lưu thông tin cơ sở</button></form>`,'Cài đặt đơn thuốc')+card(`<button type="button" class="ghost" data-m6="template">Tải Excel mẫu giả lập</button><form data-m6-form="import"><label>Excel thuốc (sheet DanhMucThuoc)<input type="file" name="file" accept=".xlsx" required></label><label><input type="checkbox" name="commit"> Nạp sau khi đã xem trước đúng tệp</label><button class="btn">Xem trước / Nạp thuốc</button><div class="m6-preview"></div></form><p>Chỉ dùng tệp của cơ sở; dòng tên bắt đầu VÍ DỤ được bỏ qua. Thuốc đã rà soát không bị Excel ghi đè.</p>`,'Nhập Excel tùy chọn')+card(`<form data-m6-form="search"><label>Tìm thuốc chưa rà soát<input name="q" value="${esc(this.drugQuery)}"></label><button class="ghost">Tìm thuốc</button></form>`+drugs.map(x=>`<details><summary>#${x.id} · ${esc(x.name)} ${esc(x.strength)}</summary><form data-m6-form="drug" data-id="${x.id}" class="fields">${[['Tên thuốc','name'],['Hoạt chất','ingredient'],['Tên thương mại','brand_name'],['Hàm lượng','strength'],['Dạng bào chế','dosage_form'],['Đường dùng','route'],['Đơn vị','unit'],['Số đăng ký','registration_number'],['Mã thuốc quốc gia','national_code'],['Nhà sản xuất','manufacturer'],['Ghi chú','notes']].map(([l,k])=>this.input(l,k,x[k]||'')).join('')}<label>Trạng thái<select name="review_status"><option value="unreviewed">Chưa rà soát</option><option value="reviewed">Đã rà soát</option><option value="inactive">Ngừng dùng</option></select></label><label>Thuốc độc<input type="checkbox" name="toxic" ${x.toxic?'checked':''}></label><label>Thuốc N/H<select name="controlled_type">${[['','Không khai cờ N/H'],['N','Gây nghiện'],['H','Hướng thần'],['precursor','Tiền chất']].map(([v,l])=>`<option value="${v}" ${v===x.controlled_type?'selected':''}>${l}</option>`).join('')}</select></label><button class="btn">Lưu rà soát</button></form><label>Mã mục giữ lại<input name="merge_target_${x.id}" inputmode="numeric"></label><button data-m6="merge" data-id="${x.id}">Gộp vào mục giữ lại</button></details>`).join('')+`<button data-m6="drugs-prev" ${this.drugOffset?'':'disabled'}>Trang trước</button><button data-m6="drugs-next" ${drugs.length===100?'':'disabled'}>Trang sau</button>`,'Thuốc chưa rà soát')},
 showErrors(error){const form=document.querySelector('[data-m6-form="rx"]');if(!form){const preview=document.querySelector('.m6-preview');if(preview)preview.textContent=(error.errors||[]).map(e=>'Dòng '+e.row+': '+e.message).join(' · ')||error.message;notify(error.message,true);return}form.querySelectorAll('.m6-row').forEach(r=>r.classList.remove('m6-invalid'));form.querySelectorAll('.m6-error').forEach(x=>x.textContent='');form.querySelectorAll('[aria-invalid]').forEach(x=>x.removeAttribute('aria-invalid'));for(const e of error.errors||[]){if(e.row){const row=form.querySelectorAll('.m6-row')[e.row-1];row?.classList.add('m6-invalid');const input=row?.querySelector(`[name="${e.field}"]`);if(input){input.setAttribute('aria-invalid','true');input.closest('label').querySelector('.m6-error').textContent=e.message}}}form.querySelector('.m6-errors').textContent=(error.errors||[]).map(e=>(e.row?'Dòng '+e.row+': ':'')+e.message).join(' · ')||error.message;notify(error.message,true)}
};
SCREENS['m6-list']=()=>M6.list();SCREENS['m6-admin']=()=>M6.admin();
for(const role of ['doctor','reception','pharmacy'])menus[role].push(['m6-list','Đơn thuốc']);menus.admin.push(['m6-admin','Thuốc chưa rà soát']);
// Capture our events before the existing financial/stock workflow handlers.
document.addEventListener('submit',async event=>{const form=event.target.closest('[data-m6-form]');if(!form)return;event.preventDefault();event.stopImmediatePropagation();if(form.dataset.busy)return;form.dataset.busy='1';const trigger=event.submitter||form.querySelector('button:not([type]),button[type=submit]');
 const enabled=[...form.querySelectorAll('button:not(:disabled)')].filter(button=>button!==trigger);
 enabled.forEach(button=>button.disabled=true);
 const release=savingButton(trigger,'Đang lưu…');
 const previousError=form.nextElementSibling;
 if(previousError?.matches('.ui6-error'))previousError.remove();
 try{const f=new FormData(form),kind=form.dataset.m6Form;let result;
 if(kind==='search'){M6.drugQuery=f.get('q')||'';M6.drugOffset=0;await render();return}
 if(kind==='rx'){const items=[...form.querySelectorAll('.m6-row')].map(row=>Object.fromEntries(M6.fields.map(([,k])=>[k,row.querySelector(`[name="${k}"]`).value.trim()]).concat(['allergy_acknowledged','quantity_acknowledged','controlled_acknowledged'].map(k=>[k,row.querySelector('[name='+k+']').checked]))));const body={visit_id:Number(form.dataset.visit),version:Number(form.dataset.version),replaces_id:Number(form.dataset.replaces)||null,items};for(const k of ['lifestyle_advice','follow_up_advice','purchase_advice'])body[k]=f.get(k)||'';const id=form.dataset.id;result=await M6.request('/clinical-prescriptions'+(id?'/'+id:''),{method:id?'PUT':'POST',body});M6.selected=result.id;await render();if(result.allergy_warnings?.length)M6.showErrors({message:'Cảnh báo dị ứng thuốc',errors:result.allergy_warnings});else notify('Đã lưu nháp đơn thuốc. '+(result.warnings||[]).join(' '));return}
 if(kind==='settings')result=await M6.request('/prescription-settings',{method:'PUT',body:Object.fromEntries(f)});
 if(kind==='drug'){const body=Object.fromEntries(f);body.toxic=f.has('toxic');body.national_code=body.national_code||null;result=await M6.request('/drugs/'+form.dataset.id,{method:'PUT',body});}
 if(kind==='import'){const fd=new FormData();fd.append('file',f.get('file'));fd.append('preview',f.has('commit')?'false':'true');result=await M6.request('/drugs/import',{method:'POST',body:fd});form.querySelector('.m6-preview').innerHTML=result.rows?`<p>Xem ${Math.min(50,result.rows.length)} dòng đầu / ${result.rows.length} dòng hợp lệ. Kiểm toàn bộ tệp trước khi nạp.</p>`+t(result.rows.slice(0,50).map(x=>`<tr><td>${x.row}</td><td>${esc(x.drug.name)}</td><td>${esc(x.drug.ingredient)}</td><td>${esc(x.drug.strength)}</td></tr>`),['Dòng','Tên thuốc','Hoạt chất','Hàm lượng']):`Đã thêm ${result.added||0}, cập nhật ${result.updated||0}, bỏ qua ${result.skipped||0} mục`;bindManagementTables(form.querySelector('.m6-preview'),'m6-import');notify(f.has('commit')?'Đã nạp danh mục thuốc':'Đã xem trước; kiểm lại từng dòng trước khi nạp');return}
 await render();notify('Đã lưu thông tin');
 }catch(error){
  if(error.network&&form.isConnected)showSaveError(trigger||form,error,()=>form.requestSubmit(trigger||undefined));
  M6.showErrors(error);
 }finally{
  delete form.dataset.busy;
  release();
  enabled.forEach(button=>button.disabled=false);
 }},true);
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-m6],[data-m6-download]');
 if(!button)return;
 event.preventDefault();
 event.stopImmediatePropagation();
 if(button.disabled)return;
 const action=button.dataset.m6,id=Number(button.dataset.id),version=Number(button.dataset.version);
 const previousError=button.nextElementSibling;
 if(previousError?.matches('.ui6-error'))previousError.remove();
 try{
 if(button.dataset.m6Download){
  const printWindow=button.dataset.r3Print==='true'?window.open('','_blank'):null;
  await M6.download(button.dataset.m6Download,button.dataset.fmt,printWindow);
  return;
 }
 if(action==='template'){
  await stockDownload('/drugs/template','DANH_MUC_THUOC_GIA_LAP.xlsx');
  return;
 }
 if(action==='add'){button.closest('form').querySelector('.m6-rows').insertAdjacentHTML('beforeend',M6.row());return}
 if(action==='remove'){const row=button.closest('.m6-row');if(row.parentElement.children.length>1)row.remove();return}
 if(action==='view'){const rx=await api('/clinical-prescriptions/'+id);const panel=document.createElement('dialog');panel.innerHTML=`<button type="button" data-m6="close-dialog">Đóng</button><h2>Nội dung đơn #${id}</h2>`+M6.lockedContent(rx);document.body.append(panel);panel.showModal();return}
 if(action==='close-dialog'){button.closest('dialog').close();button.closest('dialog').remove();return}
 if(action==='select'){M6.selected=id;await render();return}
 if(action==='replace'){
  await runSaving(button,button,()=>M6.replace(id),()=>button.click());
  return;
 }
 if(action==='lock'){await M6.lock(button,id,version);return;}
 if(action==='cancel'){
  if(!await openSharedDialog({
   title:'Hủy đơn thuốc #'+id+'?',message:'Đơn sẽ chuyển sang trạng thái Đã hủy.',
   confirmLabel:'Hủy đơn',reasonLength:8,trigger:button,
   run:reason=>M6.request('/clinical-prescriptions/'+id+'/cancel',{method:'POST',body:{version,reason}})
  }))return;
  await render();
  notify('Đã hủy đơn thuốc',false,6000);
  return;
 }
 if(action==='merge'){const keep=Number(document.querySelector(`[name="merge_target_${id}"]`).value);await M6.request('/drugs/'+id+'/merge',{method:'POST',body:{keep_id:keep}});}
 if(action==='drugs-prev')M6.drugOffset=Math.max(0,M6.drugOffset-100);if(action==='drugs-next')M6.drugOffset+=100;
 if(action==='prev')M6.offset=Math.max(0,M6.offset-30);if(action==='next')M6.offset+=30;
 await render();notify('Đã cập nhật đơn thuốc / danh mục');
 }catch(error){
  if(error.network&&button.isConnected)showSaveError(button,error,()=>button.click());
  M6.showErrors(error);
 }},true);
let m6Timer;const m6Sequence=new WeakMap();
document.addEventListener('input',event=>{let input=event.target;if(input.matches('[data-r3-drug-search]')){m6Suggest(input,false,item=>m6AddFromSearch(input,item));return}const row=input.closest('.m6-row');const form=input.closest('[data-m6-form="rx"]');if(form)form.dataset.dirty='1';if(!row)return;
 if(['name','ingredient','brand_name'].includes(input.name)){row.querySelector('[name=allergy_acknowledged]').checked=false;row.querySelector('[name=allergy_reason]').value='';}
 if(['dose','frequency','days'].includes(input.name)&&!row.dataset.manualQuantity){const number=k=>Number(row.querySelector(`[name="${k}"]`).value.replace(',','.'));const total=number('dose')*number('frequency')*number('days');row.querySelector('[name="quantity"]').value=Number.isFinite(total)&&total>0&&total<=1000000?String(Math.round(total*1000000)/1000000):'';}
 if(['dose','frequency','days','quantity','unit','dose_unit'].includes(input.name)){row.querySelector('[name=quantity_acknowledged]').checked=false;row.querySelector('[name=quantity_reason]').value='';}
 if(['name','ingredient','strength'].includes(input.name)){row.querySelector('[name=controlled_acknowledged]').checked=false;row.querySelector('[name=controlled_reason]').value='';}
 if(input.name==='quantity')row.dataset.manualQuantity='1';
 if(!['name','ingredient'].includes(input.name))return;
 m6Suggest(input,input.name==='ingredient',item=>{const values=input.name==='ingredient'?{ingredient:item.ingredient}:{name:item.name,ingredient:item.ingredient,brand_name:item.brand_name,strength:item.strength,unit:item.unit,route:item.route};row.querySelector('[name=allergy_acknowledged]').checked=false;row.querySelector('[name=allergy_reason]').value='';for(const [key,value]of Object.entries(values))row.querySelector(`[name="${key}"]`).value=value;});
});
function m6Suggest(input,ingredient,onPick){clearTimeout(m6Timer);const seq=(m6Sequence.get(input)||0)+1;m6Sequence.set(input,seq);const result=input.closest('label').querySelector('.m6-suggestions');result.replaceChildren();if(!input.value.trim())return;m6Timer=setTimeout(async()=>{try{const items=await api('/drugs?q='+encodeURIComponent(input.value)+'&limit=15');if(!input.isConnected||m6Sequence.get(input)!==seq)return;result.replaceChildren();for(const item of items){const b=document.createElement('button');b.type='button';b.className='ghost';b.textContent=ingredient?item.ingredient:item.name+' '+item.strength;if(!b.textContent.trim())continue;b.onmousedown=e=>e.preventDefault();b.onclick=e=>{e.preventDefault();onPick(item);result.replaceChildren()};result.append(b)}}catch(e){notify(e.message,true)}},180)}
function m6AddFromSearch(input,item){const name=input.value.trim();if(!item&&!name)return;const form=input.closest('form');let row=[...form.querySelectorAll('.m6-row')].find(r=>!r.querySelector('[name=name]').value.trim());if(!row){form.querySelector('.m6-rows').insertAdjacentHTML('beforeend',M6.row());row=form.querySelector('.m6-row:last-child')}const values=item?{name:item.name,ingredient:item.ingredient,brand_name:item.brand_name,strength:item.strength,unit:item.unit,route:item.route}:{name};for(const [k,v]of Object.entries(values))row.querySelector(`[name="${k}"]`).value=v||'';form.dataset.dirty='1';row.querySelector('[name=controlled_acknowledged]').checked=false;row.querySelector('[name=controlled_reason]').value='';row.querySelector('[name=allergy_acknowledged]').checked=false;row.querySelector('[name=allergy_reason]').value='';clearTimeout(m6Timer);m6Sequence.set(input,(m6Sequence.get(input)||0)+1);input.value='';input.closest('label').querySelector('.m6-suggestions').replaceChildren();row.querySelector('[name=dose]').focus()}
document.addEventListener('keydown',e=>{if(!e.isComposing&&e.key==='Enter'&&e.target.matches('[data-r3-drug-search]')){e.preventDefault();m6AddFromSearch(e.target,null)}});
// Wait for all deferred workflow scripts (including M5) before restoring a session.
document.addEventListener('DOMContentLoaded',boot,{once:true});
document.addEventListener('change',async event=>{const form=event.target.closest('[data-m6-form=rx]');if(form)form.dataset.dirty='1';if(event.target.matches('[data-m6-filter]')){M6.filter=event.target.value;M6.offset=0;await render()}});
// Facility fields are also available in the existing Settings screen.
const m6PreviousSettings=SCREENS.settings;
SCREENS.settings=async()=>{const original=await m6PreviousSettings();const s=await api('/prescription-settings');return original+card(`<form data-m6-form="settings" class="fields">${[['Mã cơ sở KCB (5 ký tự)','clinic_facility_code'],['Tên đơn vị','clinic_name'],['Địa chỉ cơ sở','clinic_address'],['Điện thoại cơ sở','clinic_phone']].map(([l,k])=>M6.input(l,k,s[k])).join('')}<button class="btn">Lưu thông tin cơ sở kê đơn</button></form>`,'Thông tin trên đơn thuốc')};

// TT18 catalog review and explicit administrator aliases, no network gateway.
const s1DrugAdmin=M6.admin.bind(M6);
M6.admin=async()=>{const html=await s1DrugAdmin();const result=await api('/controlled-substances');return html+card(`<div class="s1-controlled"><form data-s1-alias class="fields"><label>Dược chất<select name="substance_key">${result.items.map(x=>`<option value="${esc(x.source_key)}">${esc(x.name)} · ${esc(x.controlled_type)}</option>`).join('')}</select></label><label>Tên gọi khác<input name="alias" required minlength="2"></label><button>Thêm tên gọi khác có nhật ký</button></form>`+result.items.map(x=>`<details><summary>${esc(x.name)} · ${esc(x.controlled_type)}</summary><p>${esc(x.aliases.join('; '))}</p><ul>${JSON.parse(x.limits_json).map(l=>`<li>Phụ lục ${esc(l.phu_luc)}: ${esc(l.ham_luong_toi_da_mg_moi_don_vi_chia_lieu||'Chưa ghi')} mg/đơn vị chia liều; nồng độ theo tệp gốc: ${esc(l.nong_do_toi_da_chua_chia_lieu||'Chưa ghi')}</li>`).join('')}</ul></details>`).join('')+'</div>','Dược chất kiểm soát TT18')};
document.addEventListener('submit',async event=>{const form=event.target.closest('[data-s1-alias]');if(!form)return;event.preventDefault();event.stopImmediatePropagation();try{await M6.request('/controlled-substances/aliases',{method:'POST',body:Object.fromEntries(new FormData(form))});await render();notify('Đã thêm tên gọi khác và rà soát cờ danh mục')}catch(error){notify(error.message,true)}},true);

document.addEventListener('input',e=>{if(!e.target.matches('[data-r3-rx-search]'))return;const q=e.target.value.trim().toLocaleLowerCase('vi');document.querySelectorAll('[data-r3-rx-key]').forEach(row=>row.classList.toggle('hidden',!row.dataset.r3RxKey.toLocaleLowerCase('vi').includes(q)))});
