'use strict';
/* global $, LABEL, SCREENS, active:writable, api, auth, authHeader, bindStockTables, esc, empty, notify, render, showDay, stockCell, stockDownload, connectedFetch, readConnected, canLeave, runSaving, openSharedDialog, kskMemberStatus, kskTable, kskRosterSearch, kskSearchFields, bindKskSearch, registerDraftSave, formDraft, cleanDraft */
{
 const prefix='/ksk/k3a';
 const stages={total:'Tổng',absent:'Vắng',admitted:'Đã tiếp nhận',lab:'Có kết quả xét nghiệm',
  physical:'Đã nhập I',clinical:'Đã nhập II',ancillary:'Đã nhập III',signed:'Đã ký kết luận',
  delivered:'Đã trả kết quả',pending_delivery:'Chưa trả'};
 const methods={direct:'Trực tiếp',company:'Gửi doanh nghiệp',other:'Khác'};
 const tabs={progress:'Tiến độ',print:'In hàng loạt',delivery:'Trả kết quả',report:'Báo cáo doanh nghiệp'};
 const state={user:null,group:null,contract:null,tab:'progress',stage:'total',query:'',back:'ksk',message:'',handover:null};
 Object.assign(LABEL,{ksk_absent:'Đánh dấu vắng khám đoàn',ksk_absence_cleared:'Bỏ đánh dấu vắng khám đoàn',
  ksk_delivered:'Ghi nhận trả kết quả khám đoàn'});

 function path(){
  return prefix+'/groups/'+state.group;
 }

 function button(label,action,attrs='',className='ghost'){
  return `<button class="${className}" type="button" data-k3a="${action}" ${attrs}>${esc(label)}</button>`;
 }

 function roster(members,{manage,selection=false,delivery=false,billingClosed=false}){
  const columns=[['Họ tên',166],['Mã người khám',148],['Mã nhân viên',134],['Gói khám',172],['Trạng thái',184,'c']];
  if(manage&&!selection)columns.push(['Ghi nhận',190],['Thao tác',136]);
  const rows=members.map(person=>{
   const name=esc(person.full_name);
   const pick=selection?`<input type="checkbox" name="member_ids" value="${person.id}" aria-label="Chọn ${name}">`:'';
   const cells=[`<td title="${name}"><label class="ksk-person">${pick}<span>${name}</span></label></td>`,
    stockCell(person.patient_code||'—'),stockCell(person.employee_code||'—'),stockCell(person.package_name),
    `<td class="c">${kskMemberStatus(person)}</td>`];
   if(manage&&!selection){
    const returned=person.delivered?[showDay(person.returned_on),methods[person.method],person.recipient,person.notes].filter(Boolean).join(' · '):'';
    const action=person.admitted||billingClosed?'':button(person.absent?'Bỏ vắng':'Đánh dấu vắng',person.absent?'clear':'absent',
     `data-member="${person.id}" data-name="${name}"`);
    cells.push(stockCell(returned||person.absence_reason||'—'),`<td>${action}</td>`);
   }
   return `<tr${selection?'':` data-ksk-find="${kskSearchFields(person)}"`}>${cells.join('')}</tr>`;
  });
  return kskTable(delivery?'k3a-delivery':selection?'k3a-print':'k3a-progress',columns,rows,
   'Không có người ở giai đoạn này. Chọn giai đoạn khác để xem.');
 }

 function progress(data){
  const counters=Object.entries(stages).map(([key,label])=>
   `<button type="button" class="ghost" data-k3a="stage" data-stage="${key}" aria-pressed="${state.stage===key}">
    <span>${esc(label)}</span><strong>${data.counts[key]}</strong></button>`).join('');
  const caption=state.stage==='pending_delivery'?'<p>Hồ sơ đã ký kết luận, đang chờ trả.</p>':'';
  return `<section class="card"><h2>Tiến độ đoàn</h2><div class="k3a-counts">${counters}</div></section>
   <section class="card"><h2>${esc(stages[state.stage])} · ${data.counts[state.stage]}</h2>${caption}
   ${data.members.length?kskRosterSearch(state.query):''}${roster(data.members,{manage:data.manage,billingClosed:data.billing_closed})}</section>`;
 }

 function selection(members,{delivery=false}={}){
  return `<fieldset class="k3a-scope"><legend>Phạm vi</legend>
    <label class="check"><input name="selection" type="radio" value="all" checked>${delivery?'Cả đoàn đủ điều kiện':'Cả đoàn'}</label>
    <label class="check"><input name="selection" type="radio" value="marked">Người đã đánh dấu</label>
   </fieldset><div data-k3a-pick hidden>${roster(members,{manage:true,selection:true,delivery})}</div>`;
 }

 function printForm(data){
  return `<section class="card"><h2>In hàng loạt</h2><form data-k3a-form="print" class="k3a-form" data-no-draft>
   <label>Loại giấy<select name="kind"><option value="guide">Phiếu chỉ dẫn</option>
    <option value="paper">Mẫu 03 để ghi tay</option><option value="results">Kết quả Mẫu 03 đã ký</option></select></label>
   ${selection(data.members)}
   <div><button type="submit" class="btn" ${data.members.length?'':'disabled'}>Tải PDF</button></div>
   <p role="status" data-k3a-download-status></p></form></section>`;
 }

 function deliveryForm(data){
  return `<section class="card"><h2>Trả kết quả</h2>
   <p>${data.counts.pending_delivery} hồ sơ đã ký đang chờ trả.</p>
   <form data-k3a-form="delivery" class="k3a-form"><div class="mau03-fields">
    <label>Ngày trả<input name="returned_on" placeholder="dd/mm/yyyy" maxlength="10" inputmode="numeric" required></label>
    <label>Hình thức<select name="method">${Object.entries(methods).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select></label>
    <label>Người nhận<input name="recipient" maxlength="180" required></label>
    <label>Ghi chú<textarea name="notes" maxlength="500" rows="2"></textarea></label></div>
   ${selection(data.members,{delivery:true})}
   <div><button class="btn" ${data.counts.pending_delivery?'':'disabled'}>Ghi nhận đã trả</button></div></form></section>`;
 }

 function reportForm(){
  return `<section class="card"><h2>Báo cáo doanh nghiệp</h2><form class="k3a-form" data-k3a-form="report" data-no-draft>
   <label>Phạm vi báo cáo<select name="scope">${state.group?`<option value="group">Đoàn khám</option>`:''}
    ${state.contract?`<option value="contract">Hợp đồng</option>`:''}</select></label>
   <label class="check"><input name="include_people" type="checkbox">Kèm danh sách từng người (theo thỏa thuận hợp đồng)</label>
   <p>Dữ liệu sức khỏe cá nhân.</p>
   <div class="multi-actions"><button class="btn" name="format" value="xlsx">Tải Excel</button>
    <button class="ghost" name="format" value="pdf">Tải PDF</button></div></form></section>`;
 }

 async function downloadPrint(form,body){
  const response=await connectedFetch('/api'+path()+'/print',{method:'POST',
   headers:{...authHeader(),'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!response.ok){
   const detail=(await readConnected(response,'POST','json',null))?.detail;
   throw Object.assign(new Error(typeof detail==='string'?detail:'Không tạo được tệp PDF'),{status:response.status});
  }
  const blob=await readConnected(response,'POST','blob');
  const url=URL.createObjectURL(blob);
  const link=document.createElement('a');
  link.href=url;
  const filename=response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/);
  link.download=filename?.[1]||`KSK-doan-${state.group}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),10000);
  form.querySelector('[data-k3a-download-status]').textContent='Đã tải PDF. Nếu có người chưa in, xem danh sách cuối tệp.';
 }

 async function submit(form,submitter){
  const values=new FormData(form), kind=form.dataset.k3aForm;
  if(kind==='report'){
   const scope=values.get('scope'), format=submitter.value, id=scope==='group'?state.group:state.contract;
   await stockDownload(`${prefix}/report/${scope}/${id}?fmt=${format}&include_people=${values.has('include_people')}`,
    `Bao-cao-KSK-${scope==='group'?'doan':'hop-dong'}-${id}.${format}`);
   return;
  }else{
   const body={};
   if(values.get('selection')==='marked'){
    body.member_ids=values.getAll('member_ids').map(Number);
    if(!body.member_ids.length)throw new Error('Hãy đánh dấu ít nhất một người');
   }
   if(kind==='print'){
    body.kind=values.get('kind');
    await downloadPrint(form,body);
    return;
   }
   const submitted=JSON.stringify(formDraft(form));
   for(const key of ['returned_on','method','recipient','notes'])body[key]=values.get(key);
   state.handover=await api(path()+'/delivery',{method:'POST',body});
   cleanDraft(form,submitted);
  }
  return true;
 }

 function bind(root){
  let busy=false;
  async function run(work){
   if(busy)return;
   busy=true;
   try{await work();}
   catch(error){notify(error.message,true);}
   finally{busy=false;}
  }
  const delivery=root.querySelector('[data-k3a-form="delivery"]');
  if(delivery)registerDraftSave(delivery,()=>submit(delivery));
  root.addEventListener('click',e=>{
   const control=e.target.closest('[data-k3a]');
   if(!control)return;
   void run(async()=>{
    const action=control.dataset.k3a;
    if(!await canLeave(root))return;
    state.message='';
    state.handover=null;
    if(action==='back')active=state.back;
    if(action==='tab')state.tab=control.dataset.tab;
    if(action==='stage')state.stage=control.dataset.stage;
    if(action==='absent'||action==='clear'){
     const absent=action==='absent',endpoint=path()+'/members/'+control.dataset.member+'/absence';
     if(absent){
      if(!await openSharedDialog({title:'Đánh dấu vắng?',message:control.dataset.name,trigger:control,
       confirmLabel:'Lưu đánh dấu',reasonLength:1,reasonMax:300,reasonLabel:'Lý do vắng',lockEmptyReason:true,
       run:reason=>api(endpoint,{method:'PUT',body:{absent,reason}})}))return;
     }else if(!await runSaving(control,control,async()=>{
      await api(endpoint,{method:'PUT',body:{absent}});
      return true;
     },()=>control.click()))return;
     state.message=absent?'Đã lưu đánh dấu vắng.':'Đã bỏ đánh dấu vắng.';
    }
    await render();
   });
  });
  root.addEventListener('change',e=>{
   if(e.target.name==='selection'){
    const picker=e.target.form.querySelector('[data-k3a-pick]');
    picker.hidden=e.target.value!=='marked';
   }
  });
  root.addEventListener('submit',e=>{
   const form=e.target.closest('[data-k3a-form]');
   if(!form)return;
   e.preventDefault();
   const submitter=e.submitter||form.querySelector('button[type="submit"],button:not([type])');
   const kind=form.dataset.k3aForm;
   void run(async()=>{
    const saved=await runSaving(form,submitter,()=>submit(form,submitter),()=>form.requestSubmit(submitter));
    if(saved&&kind==='delivery')await render();
   });
  });
  bindStockTables(root);
  bindKskSearch(root,query=>{state.query=query;});
 }

 SCREENS['ksk-k3a']=async()=>{
  if(state.user!==auth||(!state.group&&!state.contract))return empty('Chọn đoàn khám từ Hồ sơ Mẫu 03 hoặc Khám sức khỏe đoàn.');
  const stage=state.tab==='print'?'total':state.tab==='delivery'?'pending_delivery':state.stage;
  const data=state.group?await api(path()+'/progress?stage='+stage):null;
  const current=data&&!data.manage?'progress':state.tab;
  if(data?.manage)state.contract=data.contract_id;
  const content=current==='progress'?progress(data):current==='print'?printForm(data):
   current==='delivery'?deliveryForm(data):reportForm();
  const navigation=data?.manage?Object.entries(tabs).map(([key,label])=>
   button(label,'tab',`data-tab="${key}" aria-pressed="${current===key}"`)).join(''):'';
  const subtitle=data?`<p class="k3a-context">${esc(data.company)} · ${esc(showDay(data.exam_date))} · ${esc(data.location)}</p>`:'';
  const handover=state.handover;
  const message=handover&&current==='delivery'
   ?`Đã ghi nhận ${handover.delivered} người · ${handover.already_delivered} đã trả trước đó · ${handover.unsigned} chưa ký kết luận. Còn ${data.counts.pending_delivery} hồ sơ chưa trả.`
   :state.message;
  return {html:`<div id="k3a-screen"><div class="multi-actions">${button('Quay lại','back')}${navigation}</div>
   ${subtitle}<p class="k3a-message" role="status">${esc(message)}</p>${content}</div>`,
  after(){bind($('k3a-screen'));}};
 };

 document.addEventListener('click',async e=>{
  const control=e.target.closest('[data-k3a-group],[data-k3a-contract]');
  if(!control)return;
  if(!await canLeave($('workspace'))||!control.isConnected)return;
  Object.assign(state,{user:auth,group:Number(control.dataset.k3aGroup)||null,contract:Number(control.dataset.k3aContract)||null,
   back:active,stage:'total',query:'',tab:control.dataset.k3aGroup?'progress':'report',message:'',handover:null});
  active='ksk-k3a';
  render();
 });
}
