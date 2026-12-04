'use strict';
/* global $, LABEL, SCREENS, active:writable, api, auth, card, empty, esc, notify, render, role, showDay, stickyOffset, stockDownload, confirmDiscardChanges, formDraft, canLeave, registerDraftSave, rememberDrafts, cleanDraft, isDirty, dirtyForms, narrowClinicalNote, applyNarrowClinicalView, progressStep, doctorAllergy, runSaving */
{
 const prefix='/ksk/mau-03';
 const progressLabels={total:'Số người',records:'Có hồ sơ',physical:'Có I',clinical:'Có II',ancillary:'Có III',conclusion:'Có IV',signed:'Đã ký kết luận'};
 const state={user:null,group:null,groupData:null,record:null,patient:null,visitAllergy:null,prefill:false,entryError:'',back:null};
 Object.assign(LABEL,{
  ksk_m03:'Hồ sơ Mẫu 03',ksk_m03_settings:'Ký hiệu GKSK',ksk_m03_created:'Tạo hồ sơ Mẫu 03',
  ksk_m03_saved:'Sửa hồ sơ Mẫu 03',ksk_m03_signed:'Ký Mẫu 03',ksk_m03_unlocked:'Mở khóa Mẫu 03',
  ksk_m03_assigned:'Phân công bác sĩ khám đoàn',
 });

 function path(){
  return prefix+'/groups/'+state.group;
 }

 function recordPath(){
  return prefix+'/records/'+state.record.member_id;
 }

 function button(label,action,attrs='',style='ghost'){
  return `<button type="button" class="${style}" data-mau03="${action}" ${attrs}>${esc(label)}</button>`;
 }

 function choices(value,options){
  return options.map(([id,label])=>`<option value="${esc(id)}" ${String(value??'')===String(id)?'selected':''}>${esc(label)}</option>`).join('');
 }

 function input(field,value,key,disabled){
  const id='mau03-'+key+'-'+field.key;
  const label=`<label for="${id}">${esc(field.label)}</label>`;
  const attrs=`id="${id}" name="${field.key}" ${disabled?'disabled':''} ${field.required?'required':''}`;
  let control;
  if(field.kind==='computed'){
   control=`<output id="${id}">${esc(value)}</output>`;
  }else if(field.kind==='choice'){
   control=`<select ${attrs}>${choices(value,[['','— Chọn —'],...field.choices.map(s=>[s,s])])}</select>`;
  }else if(field.kind==='check'){
   return `<label class="check wide"><input type="checkbox" ${attrs} value="1" ${value==='1'?'checked':''}>${esc(field.label)}</label>`;
  }else if(field.kind==='note'){
   control=`<textarea ${attrs} rows="2" maxlength="1600">${esc(value)}</textarea>`;
  }else{
   const date=field.kind==='date', number=['decimal','distance','integer'].includes(field.kind);
   control=`<input ${attrs} type="text" value="${esc(date&&value?showDay(value):value)}" autocomplete="off"
    maxlength="${date?10:number?8:300}" ${date?'placeholder="dd/mm/yyyy" inputmode="numeric"':number?'inputmode="decimal"':''}>`;
  }
  const full=['note'].includes(field.kind)||field.key.startsWith('disease_');
  return `<div class="field${full?' wide':''}">${label}${control}</div>`;
 }

 function progress(data){
  return `<dl class="mau03-progress" aria-label="Tiến độ đoàn">${Object.entries(progressLabels).map(([k,label])=>
   `<div><dt>${label}</dt><dd data-mau03-progress="${k}">${Number(data[k])}</dd></div>`).join('')}</dl>`;
 }

 function assignment(data){
  const a=data.assignment;
  const caption=a?`<p>${esc(a.document_number)} · ${esc(showDay(a.document_date))}</p>
   <p>Bác sĩ khám: ${a.examiners.map(d=>esc(d.full_name)).join(', ')}<br>Bác sĩ kết luận: ${esc(a.conclusion_name)}</p>`:
   '<p>Đoàn chưa có phân công bác sĩ cho Mẫu 03.</p>';
  if(!data.permissions.manage){
   return `<details class="card"><summary>Phân công khám và kết luận</summary>${caption}</details>`;
  }
  const selected=new Set(a?.examiners.map(d=>d.id));
  const options=choices(a?.conclusion_doctor,[['','— Chọn bác sĩ —'],...data.doctors.map(d=>[d.id,d.full_name])]);
  return `<details class="card" ${a?'':'open'}><summary>Phân công khám và kết luận</summary>${caption}
   <form data-mau03-form="assignment" class="mau03-fields">
    <label>Số văn bản phân công<input name="document_number" value="${esc(a?.document_number)}" required maxlength="100"></label>
    <label>Ngày văn bản phân công<input name="document_date" value="${a?esc(showDay(a.document_date)):''}" required maxlength="10" placeholder="dd/mm/yyyy" inputmode="numeric"></label>
    <label>Bác sĩ kết luận<select name="conclusion_doctor" required>${options}</select></label>
    <fieldset class="wide mau03-doctors"><legend>Bác sĩ khám</legend>${data.doctors.map(d=>
     `<label class="check"><input type="checkbox" name="examiners" value="${d.id}" ${selected.has(d.id)?'checked':''}>${esc(d.full_name)}</label>`).join('')}</fieldset>
    <div class="wide"><button class="btn">Lưu phân công</button></div>
   </form></details>`;
 }

 function groupView(groups,data){
  const groupOptions=choices(state.group,[['','— Chọn đoàn —'],...groups.map(g=>[g.id,g.company+' · '+showDay(g.exam_date)+' · '+g.location])]);
  const controls=`<div class="mau03-fields"><label for="mau03-group">Đoàn khám<select id="mau03-group" ${groups.length?'':'disabled'}>${groupOptions}</select></label>
   ${data?`<form data-mau03-form="scan"><label>Mã người khám<input name="code" placeholder="Quét mã hoặc gõ mã" required maxlength="100" autocomplete="off" autocapitalize="characters" data-ksk-search value="${esc(state.patient?.code)}"></label>
   <button class="btn">Mở hồ sơ</button></form>`:''}</div>`;
  const info=data?`<p>${esc(data.company)} · ${esc(showDay(data.exam_date))} · ${esc(data.location)}</p>${progress(data.progress)}
   <button type="button" class="ghost" data-k3a-group="${state.group}">Tiến độ đoàn</button>`:'';
  const error=state.entryError?`<p class="ui6-error" role="alert" data-mau03-entry-error>${esc(state.entryError)}</p>`:'';
  return card(controls+info+error+(groups.length?'':empty('Chưa có đoàn khám được phân công.')),'Hồ sơ Mẫu 03')+(data?assignment(data):'');
 }

 function historyFields(fields,values,enabled,female){
  const entry=f=>input(f,values[f.key],'history',!enabled);
  const diseases=fields.slice(2,24);
  const other=fields.slice(25).filter(f=>female||!f.key.startsWith('pregnancy'));
  return `<p class="wide">${esc(state.groupData.form.family_prompt)}</p>${fields.slice(0,2).map(entry).join('')}
   <fieldset class="wide mau03-history"><legend>2. Tiền sử bản thân</legend><div>${diseases.map(entry).join('')}${entry(fields[24])}</div></fieldset>
   <fieldset class="wide mau03-fields"><legend>3. Câu hỏi khác (nếu có)</legend>${other.map(entry).join('')}</fieldset>`;
 }

 function resultList(results){
  return results.length?`<ul class="mau03-results">${results.map(r=>`<li><strong>${esc(r.name)}</strong><br>${esc(r.result)}</li>`).join('')}</ul>`:
   '<p>Chưa có kết quả đã duyệt trong lượt khám.</p>';
 }

 function sectionStatus(key){
  const info=state.record.states[key];
  const status=info.notice?`<span class="status error" role="status">${esc(info.notice)}</span>`:
   info.signed_at?`<span class="status">Đã ký · ${esc(info.signer_name)} · ${esc(showDay(info.signed_at))}</span>`:'';
  const entered=info.entered_at?`<span class="muted">Đã lưu · ${esc(info.entered_name)} · ${esc(showDay(info.entered_at))}</span>`:'';
  return entered+status;
 }

 function sectionControls(key){
  if(!state.record.editable[key])return '';
  const info=state.record.states[key];
  const sign=info.content_hash?button(key==='conclusion'?'Ký kết luận':'Ký mục này','sign-open',`data-key="${key}"`):'';
  const title=({admin:'Lưu hành chính',history:'Lưu tiền sử',physical:'Lưu phần I',periodic:'Lưu kết quả mục III',
   classification:'Lưu phần III',conclusion:'Lưu phần IV'})[key]||'Lưu mục này';
  return `<button class="btn" type="submit">${title}</button>${sign}`;
 }

 function section(key,title=''){
  const record=state.record, form=state.groupData.form;
  const values=record.fields[key], enabled=record.editable[key];
  let fields;
  if(key==='periodic'){
   const saved=values.results;
   const changed=saved&&JSON.stringify(saved)!==JSON.stringify(record.latest_results);
   fields=`<div class="wide"><h4>Kết quả theo chỉ định của lượt khám</h4>${resultList(saved??record.latest_results)}
    ${changed&&enabled?`<p role="status" class="notice">Có kết quả mới trong phần mềm. Lưu mục III để cập nhật bản in.</p>${resultList(record.latest_results)}`:''}</div>`;
  }else if(key==='history'){
   fields=historyFields(form.sections.history,values,enabled,record.fields.admin.sex==='Nữ');
  }else{
   fields=form.sections[key].map(f=>input(f,values[f.key],key,!enabled)).join('');
  }
  const compact=form.sections[key].length===2?' mau03-compact':'';
  return `<form data-mau03-form="section" ${enabled?'':'data-no-draft'} data-key="${key}" class="mau03-section${compact}">
   ${title?`<h3>${esc(title)}</h3>`:''}<div class="mau03-fields">${fields}</div>
   <div class="mau03-actions" data-mau03-controls>${sectionControls(key)}</div>
   <div class="mau03-state" data-mau03-state>${sectionStatus(key)}</div></form>`;
 }

 function recordProgress(record,form){
  const clinical=form.clinical.map(([key])=>key);
  return [['Hành chính','Lễ tân',['admin']],['Tiền sử','Bác sĩ',['history']],['I. Thể lực','Điều dưỡng / Bác sĩ',['physical']],
   ['II. Lâm sàng','Bác sĩ',clinical],['III. Cận lâm sàng','Kỹ thuật viên / Bác sĩ',[record.ancillary]],
   ['IV. Kết luận','Bác sĩ',['conclusion']]].map(([label,staff,keys])=>{
   const states=keys.map(key=>record.states[key]).filter(Boolean);
   const signed=states.length&&states.every(info=>info.signed_at);
   const entered=states.some(info=>info.entered_at);
   const [tone,status]=signed?['done',keys[0]==='conclusion'?'Đã ký kết luận':'Đã ký']:
    entered?['info','Đã lưu']:['warn','Chờ'];
   return progressStep(label,staff,`<span class="queue-chip queue-chip-${tone}">${status}</span>`);
  }).join('');
 }

 function recordView(){
  const record=state.record,form=state.groupData.form;
  const title=record.fields.admin.name;
  const jump=[['admin','Hành chính'],['history','Tiền sử'],['physical','I. Thể lực'],['clinical','II. Lâm sàng'],
   ['ancillary','III. Cận lâm sàng'],['conclusion','IV. Kết luận']];
  const anchor=(key,label,body)=>`<section class="card mau03-part" id="mau03-part-${key}"><h2>${esc(label)}</h2>${body}</section>`;
  const clinical=form.clinical.filter(([key])=>record.fields[key]).map(([key,label],i)=>
   (i===0?'<h3 class="mau03-internal">1. Nội khoa</h3>':'')+section(key,label)).join('');
  const unlock=record.can_unlock?button('Mở khóa để sửa','unlock-open'):'';
  return `<div class="mau03-record-layout" data-clinical-view><p class="r3-narrow-note">${narrowClinicalNote}</p>
   <aside class="doctor-patient r3-profile mau03-identity"><h1 class="doctor-name" title="${esc(title)}">${esc(title)}</h1>
   <ul class="r3-progress" aria-label="Tiến độ lượt khám, chỉ đọc">${recordProgress(record,form)}</ul>
   <p>Số: ${esc(record.number)} · Mã người khám ${esc(record.patient_code)} · Ngày khám ${esc(showDay(record.exam_date))}</p>
   <div data-mau03-allergy></div>
   ${record.locked_at?'<p class="status" role="status">Đã ký kết luận và khóa hồ sơ</p>':''}
   <div class="mau03-actions">${button('In PDF Mẫu 03','pdf', '', 'btn')}${button('Mẫu 03 để ghi tay','paper')}${unlock}${button('Quét mã tiếp','next')}</div>
   <p data-mau03-print-status role="status"></p></aside>
   <div class="mau03-record-sections"><nav class="mau03-jump" aria-label="Các phần của Mẫu 03">${jump.map(([key,label])=>
    button(label,'jump',`data-key="${key}"`)).join('')}</nav>
   ${anchor('admin','Hành chính',section('admin'))}
   ${anchor('history',form.history_title,section('history'))}
   ${anchor('physical',form.headings[0],section('physical'))}
   ${anchor('clinical',form.headings[1],clinical)}
   ${anchor('ancillary',form.headings[2],section(record.ancillary,form.ancillary_titles[record.ancillary]))}
   ${anchor('conclusion',form.headings[3],section('conclusion'))}</div></div>`;
 }

 function replaceMarkup(target,markup){
  const range=document.createRange();
  range.selectNodeContents(target);
  target.replaceChildren(range.createContextualFragment(markup));
 }

 function paintAllergy(root){
  const target=root.querySelector('[data-mau03-allergy]');
  const {record,visitAllergy}=state;
  if(record.allergy_state){
   showAllergy(target,record);
   return;
  }
  const warning=document.createElement('p');
  warning.className='ui6-error';
  warning.setAttribute('role','alert');
  warning.textContent='Chưa xác định được tình trạng dị ứng — kiểm tra hồ sơ';
  target.append(warning);
  if(visitAllergy?.memberId===record.member_id&&(record.visit_id==null||record.visit_id===visitAllergy.visitId)){
   const source=document.createElement('div');
   const label=document.createElement('p');
   label.textContent='Thông tin từ lượt khám #'+visitAllergy.visitId+' vừa mở';
   target.append(label,source);
   showAllergy(source,visitAllergy);
  }
 }

 function showAllergy(target,{allergy_state,allergy_text}){
  replaceMarkup(target,doctorAllergy(allergy_state,''));
  if(allergy_state==='co'&&allergy_text){
   target.querySelector('.queue-chip > span').append(' '+allergy_text);
   target.querySelector('.queue-allergy-detail').title=allergy_text;
  }
 }

 function paint(root,focus){
  replaceMarkup(root.querySelector('[data-mau03-record]'),state.record?recordView():'');
  if(state.record)paintAllergy(root);
  for(const form of root.querySelectorAll('[data-mau03-form="section"]:not([data-no-draft])')){
   registerDraftSave(form,()=>save(root,form,new FormData(form),true));
  }
  rememberDrafts(root);
  applyNarrowClinicalView(root);
  const offset=stickyOffset()+document.querySelector('.trial-strip').getBoundingClientRect().height;
  root.querySelectorAll('.mau03-part, .mau03-identity, [data-mau03-form=scan]').forEach(p=>{
   p.style.scrollMarginTop=offset+'px';
  });
  if(focus)root.querySelector(focus)?.focus({preventScroll:true});
 }

 function refreshStates(root,form){
  for(const f of root.querySelectorAll('[data-mau03-form="section"]')){
   const key=f.dataset.key;
   replaceMarkup(f.querySelector('[data-mau03-state]'),sectionStatus(key));
   replaceMarkup(f.querySelector('[data-mau03-controls]'),sectionControls(key));
  }
  form.querySelector('button[type="submit"]')?.focus({preventScroll:true});
 }

 function refreshProgress(root){
  const progress=state.record.progress;
  state.groupData.progress=progress;
  replaceMarkup(root.querySelector('.mau03-identity .r3-progress'),recordProgress(state.record,state.groupData.form));
  for(const element of root.querySelectorAll('[data-mau03-progress]')){
   element.textContent=String(progress[element.dataset.mau03Progress]);
  }
 }

 function dirty(root,except){
  return dirtyForms(root).some(f=>f!==except);
 }

 function confirmDiscard(root,except){
  return !dirty(root,except)||confirmDiscardChanges();
 }

 function modal(root,action,key,label){
  const dialog=root.querySelector('dialog');
  replaceMarkup(dialog,`<form data-mau03-form="${action}" data-key="${esc(key)}" class="mau03-fields">
   <h2 class="wide">${esc(label)}</h2>
   ${action==='sign'?'<label class="wide">Mật khẩu xác nhận<input type="password" name="password" required maxlength="250" autocomplete="current-password"></label>':
    '<label class="wide">Lý do mở khóa<textarea name="reason" required minlength="3" maxlength="300"></textarea></label>'}
   <div class="wide mau03-actions"><button class="btn">${action==='sign'?'Xác nhận ký':'Mở khóa hồ sơ'}</button>${button('Hủy','close')}</div></form>`);
  dialog.showModal();
 }

 async function save(root,form,values,leaving=false){
  const key=form.dataset.key;
  const old=state.record;
  const fields=Object.fromEntries(values);
  const switches=key==='admin'&&(fields.sex!==old.fields.admin.sex||fields.reason!==old.fields.admin.reason);
  if(switches&&dirty(root,form)){
   if(leaving){
    notify('Lưu các mục khác trước khi đổi giới tính hoặc lý do khám.',true);
    return false;
   }
   if(!await confirmDiscard(root,form))return false;
  }
  const submitted=JSON.stringify(formDraft(form));
  state.record=await api(`${recordPath()}/sections/${key}`,{method:'PUT',body:{revision:old.revision,fields}});
  cleanDraft(form,submitted);
  if(switches){
   paint(root,'[data-mau03-form="section"][data-key="admin"] button[type="submit"]');
  }else{
   if(key==='admin')root.querySelector('.mau03-identity h1').textContent=state.record.fields.admin.name;
   if(key==='admin')root.querySelector('#mau03-admin-age').textContent=state.record.fields.admin.age;
   if(key==='physical')root.querySelector('#mau03-physical-bmi').textContent=state.record.fields.physical.bmi??'';
   if(key==='periodic'){
    const range=document.createRange();
    range.selectNode(form);
    const replacementForm=range.createContextualFragment(section(key,state.groupData.form.ancillary_titles[key])).firstElementChild;
    form.replaceWith(replacementForm);
    form=replacementForm;
    if(!form.hasAttribute('data-no-draft'))registerDraftSave(form,()=>save(root,form,new FormData(form),true));
    rememberDrafts(root);
   }
   refreshStates(root,form);
  }
  notify('Đã lưu Mẫu 03');
  refreshProgress(root);
  return true;
 }

 async function saveAssignment(form){
  const values=new FormData(form),submitted=JSON.stringify(formDraft(form));
  await api(path()+'/assignment',{method:'PUT',body:{document_number:values.get('document_number'),
   document_date:values.get('document_date'),conclusion_doctor:Number(values.get('conclusion_doctor')),
   examiners:values.getAll('examiners').map(Number)}});
  cleanDraft(form,submitted);
  notify('Đã lưu phân công');
  return true;
 }

 function memberScanCode(id){
  return `KSK-${id}`.padEnd(81,':');
 }

 async function groupMembers(group){
  const progress=await api(`/ksk/k3a/groups/${group}/progress?stage=total`);
  return progress.members;
 }

 function chooseMember(root,members){
  const dialog=document.createElement('dialog');
  const title='Có '+members.length+' người cùng mã trong đoàn — chọn đúng người';
  dialog.setAttribute('aria-label',title);
  replaceMarkup(dialog,`<h2>${title}</h2><form method="dialog" class="mau03-fields" data-no-draft>
   <label>Người khám<select name="member" required autofocus>${choices('',[
    ['','— Chọn người khám —'],...members.map(member=>[member.id,
     [member.full_name,member.employee_code,'#'+member.id].filter(Boolean).join(' · ')])
   ])}</select></label>
   <div class="multi-actions"><button type="submit" class="btn">Mở hồ sơ</button>
   <button type="submit" class="ghost" value="cancel" formnovalidate>Hủy</button></div></form>`);
  const select=dialog.querySelector('select');
  root.append(dialog);
  return new Promise(resolve=>{
   dialog.addEventListener('close',()=>{
    dialog.remove();
    resolve(dialog.returnValue==='cancel'?null:members.find(member=>String(member.id)===select.value));
   },{once:true});
   dialog.addEventListener('cancel',()=>{dialog.returnValue='cancel';});
   dialog.showModal();
  });
 }

 async function openRecord(root,form,code,entry){
  const group=state.group, url=path()+'/open';
  let members=entry?.members;
  let memberId=entry?.memberId;
  let scanCode=entry?.code||code;
  const explicit=/^KSK-([1-9][0-9]{0,18}):+$/.exec(code.toUpperCase());
  if(!entry&&explicit&&code.length===81){
   memberId=Number(explicit[1]);
  }else if(!entry){
   const key=code.toUpperCase();
   members=(await groupMembers(group)).filter(member=>
    member.patient_code?.toUpperCase()===key||member.employee_code?.toUpperCase()===key);
  }
  if(!root.isConnected||group!==state.group)return null;
  if(members?.length>1){
   const member=await chooseMember(root,members);
   if(!member)return null;
   memberId=member.id;
   scanCode=memberScanCode(memberId);
  }else if(members?.length===1){
   memberId=members[0].id;
   scanCode=memberScanCode(memberId);
  }
  if(!root.isConnected||group!==state.group)return null;
  const record=await api(url,{method:'POST',body:{code:scanCode}});
  if(memberId==null)throw new Error('Không tìm thấy mã người khám trong danh sách đoàn.');
  if(record.member_id!==memberId)throw new Error('Hồ sơ trả về không khớp thành viên đã chọn.');
  if(!root.isConnected||group!==state.group)return null;
  state.visitAllergy=entry?.visitAllergy?{...entry.visitAllergy,memberId}:null;
  state.record=record;
  state.prefill=false;
  state.entryError='';
  root.querySelector('[data-mau03-entry-error]')?.remove();
  if(form.elements.code.value.trim()===code)form.elements.code.value='';
  paint(root,state.record.editable.admin?'#mau03-admin-name':'.mau03-identity button');
  root.querySelector('.mau03-identity').scrollIntoView({block:'start'});
  refreshProgress(root);
  return true;
 }

 async function submit(root,form,entry){
  const values=new FormData(form), kind=form.dataset.mau03Form;
  if(kind==='scan'){
   return openRecord(root,form,values.get('code').trim(),entry);
  }else if(kind==='assignment'){
   return saveAssignment(form);
  }else if(kind==='section'){
   return save(root,form,values);
  }else if(kind==='sign'){
   const key=form.dataset.key;
   const body={password:values.get('password'),content_hash:state.record.states[key].content_hash};
   state.record=await api(`${recordPath()}/sections/${key}/sign`,{method:'POST',body});
   form.closest('dialog').close();
   form.reset();
   if(key==='conclusion'){
    paint(root,'.mau03-identity button');
    root.querySelector('.mau03-identity').scrollIntoView({block:'center'});
   }else{
    refreshStates(root,root.querySelector(`[data-mau03-form="section"][data-key="${key}"]`));
   }
   notify(key==='conclusion'?'Đã ký kết luận và khóa hồ sơ':'Đã ký mục khám');
   refreshProgress(root);
  }else if(kind==='unlock'){
   state.record=await api(recordPath()+'/unlock',{method:'POST',body:{revision:state.record.revision,reason:values.get('reason')}});
   form.closest('dialog').close();
   paint(root,'.mau03-identity button');
   notify('Đã mở khóa hồ sơ');
   refreshProgress(root);
  }
 }

 async function click(root,control){
  const action=control.dataset.mau03,key=control.dataset.key;
  if(action==='jump'){
   const target=root.querySelector('#mau03-part-'+key);
   target.scrollIntoView({block:'start'});
   target.querySelector('input:not(:disabled),select:not(:disabled),textarea:not(:disabled),button')?.focus({preventScroll:true});
  }else if(action==='sign-open'){
   if(isDirty(control.closest('form'))||(key==='conclusion'&&dirty(root))){
    notify('Cần lưu các ô đã sửa trước khi ký',true);
    return;
   }
   modal(root,'sign',key,key==='conclusion'?'Ký kết luận Mẫu 03':'Ký mục khám');
  }else if(action==='next'){
   const scan=root.querySelector('[name=code]');
   scan.closest('form').scrollIntoView({block:'start'});
   scan.focus({preventScroll:true});
  }else if(action==='unlock-open'){
   modal(root,'unlock','','Mở khóa hồ sơ Mẫu 03');
  }else if(action==='close'){
   const dialog=control.closest('dialog');
   if(await canLeave(dialog,{refresh:false}))dialog.close();
  }else if(action==='pdf'||action==='paper'){
   const number=state.record.number.split('/')[0];
   const paper=action==='paper';
   await stockDownload(recordPath()+'/pdf'+(paper?'?paper=true':''),`Mau-03-${number}${paper?'-ghi-tay':''}.pdf`);
   root.querySelector('[data-mau03-print-status]').textContent=paper?'Đã tải Mẫu 03 để ghi tay.':'Đã tải PDF Mẫu 03.';
  }
 }

 function bind(root,prefill){
  let busy=false;
  async function run(work){
   if(busy)return;
   busy=true;
   try{await work();}catch(error){notify(error.message,true);}finally{busy=false;}
  }
  root.addEventListener('change',async e=>{
   if(e.target.id!=='mau03-group')return;
   const next=e.target.value?Number(e.target.value):null;
   if(next===state.group)return;
   if(!await canLeave(root)){
    e.target.value=state.group??'';
    return;
   }
   state.group=next;
   state.record=null;
   state.visitAllergy=null;
   state.prefill=false;
   state.entryError='';
   render();
  });
  root.addEventListener('input',e=>{
   if(e.target.name==='code'&&e.target.form?.dataset.mau03Form==='scan')prefill=null;
   const form=e.target.closest('[data-mau03-form="section"]');
   if(!form)return;
   if(form.dataset.key==='physical'){
    const height=Number(form.elements.height.value.replace(',','.'))/100;
    const weight=Number(form.elements.weight.value.replace(',','.'));
    form.querySelector('output').textContent=height>0&&weight>0?(weight/(height*height)).toFixed(1):'';
   }
  });
  root.addEventListener('submit',e=>{
   const form=e.target.closest('[data-mau03-form]');
   if(!form)return;
   e.preventDefault();
   e.stopPropagation();
   const trigger=e.submitter||form.querySelector('button:not([type]),button[type="submit"]');
   const scan=form.dataset.mau03Form==='scan';
   void run(async()=>{
    try{
     if(scan){
      if(!await canLeave(root))return;
      form.elements.code.readOnly=true;
     }
     const saved=await runSaving(form,trigger,()=>submit(root,form,scan?prefill:null),()=>form.requestSubmit(trigger));
     if(saved&&scan)prefill=null;
     if(saved&&form.dataset.mau03Form==='assignment')await render();
    }finally{
     if(scan)form.elements.code.readOnly=false;
    }
   });
  });
  root.addEventListener('click',e=>{
   const control=e.target.closest('[data-mau03]');
   if(control)run(()=>click(root,control));
  });
  root.querySelector('[name=code]')?.focus({preventScroll:true});
  const assignmentForm=root.querySelector('[data-mau03-form="assignment"]');
  if(assignmentForm)registerDraftSave(assignmentForm,()=>saveAssignment(assignmentForm));
 }

 async function prefilledMember(group,patient,{admittedOnly=false}={}){
  const roster=await groupMembers(group);
  const code=patient.code.toUpperCase();
  const matches=roster.filter(person=>person.patient_code?.toUpperCase()===code);
  if(!matches.length||(admittedOnly&&!matches.some(person=>person.admitted)))return null;
  if(matches.length>1)return {group,members:matches};
  const [member]=matches;
  // The API also matches employee codes, so qualify the patient code if they overlap.
  const collision=roster.some(person=>person.id!==member.id&&person.employee_code?.toUpperCase()===code);
  return {group,memberId:member.id,code:collision?memberScanCode(member.id):patient.code,
   visitAllergy:patient.visitId&&patient.allergy_state?patient:null};
 }

 async function locateGroup(groups,patient){
  let match=null;
  for(const group of groups){
   const candidate=await prefilledMember(group.id,patient,{admittedOnly:true});
   if(!candidate)continue;
   if(match)return {error:'Mã người khám có trong nhiều đoàn. Hãy chọn đúng đoàn khám.'};
   match=candidate;
  }
  return match||{error:'Không tìm thấy mã người khám trong các đoàn được phân công.'};
 }

 SCREENS['ksk-mau03']=async()=>{
  const account=auth;
  const groups=await api(prefix+'/groups');
  if(account!==auth||active!=='ksk-mau03')return '';
  if(!groups.some(g=>g.id===state.group)){
   if(state.prefill&&state.group)state.entryError='Không tìm thấy đoàn đã chọn hoặc bạn không có quyền xem đoàn này.';
   state.group=null;
   state.record=null;
  }
  let entry=null;
  if(state.prefill&&!state.entryError){
   const patient=state.patient;
   const group=state.group;
   const result=patient.memberId?{group,memberId:patient.memberId,code:memberScanCode(patient.memberId)}:
    group?await prefilledMember(group,patient):await locateGroup(groups,patient);
   if(account!==auth||active!=='ksk-mau03'||state.patient!==patient)return '';
   state.group=result?.group??group;
   state.entryError=result?.error??(result?'':'Không tìm thấy mã người khám trong đoàn đã chọn.');
   if(!state.entryError)entry=result;
  }
  state.groupData=state.group?await api(path()):null;
  if(state.record)state.record=await api(recordPath());
  const back=button(role()==='doctor'?'Về hàng chờ khám':'Về khám sức khỏe đoàn','back');
  return {html:`<div id="mau03-entry">${back}${groupView(groups,state.groupData)}${state.groupData?
   '<div data-mau03-record></div><dialog aria-label="Xác nhận thao tác Mẫu 03"></dialog>':''}</div>`,after(){
   const root=$('mau03-entry');
   if(state.groupData)paint(root);
   bind(root,entry);
   if(entry&&state.groupData){
    state.prefill=false;
    const scan=root.querySelector('[data-mau03-form="scan"]');
    scan.requestSubmit();
   }
  }};
 };

 const doctorScreen=SCREENS.doctor;
 SCREENS.doctor=async()=>{
  const [out,groups]=await Promise.all([doctorScreen(),api(prefix+'/groups')]);
  if(groups.length)out.html=`<div class="mau03-launch"><button type="button" class="ghost" data-mau03-group="">Hồ sơ Mẫu 03</button></div>`+out.html;
  return out;
 };

 const settingsScreen=SCREENS.settings;
 SCREENS.settings=async()=>{
  const [html,settings]=await Promise.all([settingsScreen(),api(prefix+'/settings')]);
  return html+card(`<form data-mau03-settings class="mau03-settings"><label>Ký hiệu cơ sở sau GKSK-
   <input name="symbol" required maxlength="30" value="${esc(settings.symbol)}" pattern="[A-Za-z0-9][A-Za-z0-9.\\-]{0,29}"></label>
   <button class="btn">Lưu ký hiệu GKSK</button></form>`,'Mẫu 03');
 };

 document.addEventListener('click',async e=>{
  const go=e.target.closest('[data-mau03-group],[data-mau03-member]');
  const back=e.target.closest('[data-mau03="back"]');
  if(!go&&!back)return;
  const root=$('mau03-entry');
  if(!await canLeave(root||$('workspace'))||!e.target.isConnected)return;
  if(state.user!==auth){
   Object.assign(state,{user:auth,group:null,groupData:null,record:null,patient:null,visitAllergy:null,prefill:false,entryError:'',back:null});
  }
  if(go){
   state.group=Number(go.dataset.groupId||go.dataset.mau03Group)||null;
   state.record=null;
   state.visitAllergy=null;
   state.prefill=false;
   state.entryError='';
   if(active!=='ksk-mau03')state.back=active;
   state.patient=go.dataset.patientCode?{
    code:go.dataset.patientCode,memberId:Number(go.dataset.mau03Member)||null,visitId:Number(go.dataset.visitId)||null,
    allergy_state:go.dataset.allergyState,allergy_text:go.dataset.allergyText
   }:null;
   state.prefill=Boolean(state.patient);
  }
  const next=go?'ksk-mau03':state.back||(role()==='doctor'?'doctor':'ksk');
  if(active!==next||go){
   active=next;
   render();
  }
 });

 document.addEventListener('submit',async e=>{
  const form=e.target.closest('[data-mau03-settings]');
  if(!form)return;
  e.preventDefault();
  const btn=form.querySelector('button');
  void runSaving(form,btn,async()=>{
   await api(prefix+'/settings',{method:'PUT',body:{symbol:new FormData(form).get('symbol')}});
   cleanDraft(form);
   notify('Đã lưu ký hiệu GKSK');
  },()=>form.requestSubmit(btn));
 });
}
