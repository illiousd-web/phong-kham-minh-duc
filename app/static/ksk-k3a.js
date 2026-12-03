'use strict';
/* global $, LABEL, SCREENS, active:writable, api, auth, authHeader, bindStockTables, esc, notify, render, showDay, stockCell, stockDownload, stockTable, connectedFetch, readConnected, showSaveError, confirmDiscardChanges */
{
 const prefix='/ksk/k3a';
 const stages={total:'Tổng',absent:'Vắng',admitted:'Đã tiếp nhận',lab:'Có kết quả xét nghiệm',
  physical:'Đã nhập I',clinical:'Đã nhập II',ancillary:'Đã nhập III',signed:'Đã ký kết luận',
  delivered:'Đã trả kết quả',pending_delivery:'Chưa trả'};
 const methods={direct:'Trực tiếp',company:'Gửi doanh nghiệp',other:'Khác'};
 const tabs={progress:'Tiến độ',print:'In hàng loạt',delivery:'Trả kết quả',report:'Báo cáo doanh nghiệp'};
 const state={user:null,group:null,contract:null,tab:'progress',stage:'total',back:'ksk',message:'',handover:null};
 Object.assign(LABEL,{ksk_absent:'Đánh dấu vắng khám đoàn',ksk_absence_cleared:'Bỏ đánh dấu vắng khám đoàn',
  ksk_delivered:'Ghi nhận trả kết quả khám đoàn'});

 function path(){
  return prefix+'/groups/'+state.group;
 }

 function button(label,action,attrs='',className='ghost'){
  return `<button class="${className}" type="button" data-k3a="${action}" ${attrs}>${esc(label)}</button>`;
 }

 function roster(members,{manage,selection=false,delivery=false,billingClosed=false}){
  const columns=[['Họ tên',216],['Mã người bệnh',145],['Gói khám',172],['Trạng thái',156,'c']];
  if(manage&&!selection)columns.push(['Ghi nhận',190],['Thao tác',136]);
  const rows=members.map(person=>{
   const name=esc(person.full_name);
   const pick=selection?`<input type="checkbox" name="member_ids" value="${person.id}" aria-label="Chọn ${name}">`:'';
   const status=person.delivered?'Đã trả':person.signed?'Đã ký':person.absent?'Vắng':person.admitted?'Đã tiếp nhận':'Chờ khám';
   const cells=[`<td title="${name}"><label class="ksk-person">${pick}<span>${name}</span></label></td>`,
    stockCell(person.patient_code||'—'),stockCell(person.package_name),stockCell(status,'c')];
   if(manage&&!selection){
    const returned=person.delivered?[showDay(person.returned_on),methods[person.method],person.recipient,person.notes].filter(Boolean).join(' · '):'';
    const action=person.admitted||billingClosed?'':button(person.absent?'Bỏ vắng':'Đánh dấu vắng',person.absent?'clear':'absent',
     `data-member="${person.id}" data-name="${name}"`);
    cells.push(stockCell(returned||person.absence_reason||'—'),`<td>${action}</td>`);
   }
   return `<tr>${cells.join('')}</tr>`;
  });
  return members.length?stockTable(delivery?'k3a-delivery':selection?'k3a-print':'k3a-progress',columns,rows):
   '<p>Không có người ở giai đoạn này.</p>';
 }

 function progress(data){
  const counters=Object.entries(stages).map(([key,label])=>
   `<button type="button" class="ghost" data-k3a="stage" data-stage="${key}" aria-pressed="${state.stage===key}">
    <span>${esc(label)}</span><strong>${data.counts[key]}</strong></button>`).join('');
  const caption=state.stage==='pending_delivery'?'<p>Hồ sơ đã ký kết luận, đang chờ trả.</p>':'';
  return `<section class="card"><h2>Tiến độ đoàn</h2><div class="k3a-counts">${counters}</div></section>
   <section class="card"><h2>${esc(stages[state.stage])} · ${data.counts[state.stage]}</h2>${caption}
   ${roster(data.members,{manage:data.manage,billingClosed:data.billing_closed})}</section>`;
 }

 function selection(members,{delivery=false}={}){
  return `<fieldset class="k3a-scope"><legend>Phạm vi</legend>
    <label class="check"><input name="selection" type="radio" value="all" checked>${delivery?'Cả đoàn đủ điều kiện':'Cả đoàn'}</label>
    <label class="check"><input name="selection" type="radio" value="marked">Người đã đánh dấu</label>
   </fieldset><div data-k3a-pick hidden>${roster(members,{manage:true,selection:true,delivery})}</div>`;
 }

 function printForm(data){
  return `<section class="card"><h2>In hàng loạt</h2><form data-k3a-form="print" class="k3a-form">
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
  return `<section class="card"><h2>Báo cáo doanh nghiệp</h2><form class="k3a-form" data-k3a-form="report">
   <label>Phạm vi báo cáo<select name="scope">${state.group?`<option value="group">Đoàn khám</option>`:''}
    ${state.contract?`<option value="contract">Hợp đồng</option>`:''}</select></label>
   <label class="check"><input name="include_people" type="checkbox">Kèm danh sách từng người (theo thỏa thuận hợp đồng)</label>
   <p>Dữ liệu sức khỏe cá nhân.</p>
   <div class="multi-actions"><button class="btn" name="format" value="xlsx">Tải Excel</button>
    <button class="ghost" name="format" value="pdf">Tải PDF</button></div></form></section>`;
 }

 function openAbsence(root,control){
  const dialog=root.querySelector('dialog');
  dialog.innerHTML=`<form data-k3a-form="absence" data-member="${control.dataset.member}" class="k3a-form">
   <h2>Đánh dấu vắng</h2><p>${esc(control.dataset.name)}</p>
   <label>Lý do vắng<textarea name="reason" required maxlength="300" rows="2"></textarea></label>
   <div class="multi-actions"><button class="btn">Lưu đánh dấu</button>${button('Hủy','cancel')}</div></form>`;
  dialog.showModal();
 }

 async function downloadPrint(form,body){
  const response=await connectedFetch('/api'+path()+'/print',{method:'POST',
   headers:{...authHeader(),'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!response.ok){
   const detail=(await readConnected(response,'POST','json',null))?.detail;
   throw new Error(typeof detail==='string'?detail:'Không tạo được tệp PDF');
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
  if(kind==='absence'){
   await api(path()+'/members/'+form.dataset.member+'/absence',{method:'PUT',body:{absent:true,reason:values.get('reason')}});
   form.closest('dialog').close();
   state.message='Đã lưu đánh dấu vắng.';
  }else if(kind==='report'){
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
   for(const key of ['returned_on','method','recipient','notes'])body[key]=values.get(key);
   state.handover=await api(path()+'/delivery',{method:'POST',body});
  }
  await render();
 }

 function bind(root){
  let busy=false;
  async function run(control,work,retry){
   if(busy)return;
   busy=true;
   const area=control?.closest('form')||control;
   if(area?.nextElementSibling?.matches('.ui6-error'))area.nextElementSibling.remove();
   try{await work();}
   catch(error){
    if(error.network&&control?.isConnected)showSaveError(control,error,retry);
    notify(error.message,true);
   }finally{busy=false;}
  }
  root.addEventListener('click',e=>{
   const control=e.target.closest('[data-k3a]');
   if(!control)return;
   run(control,async()=>{
    const action=control.dataset.k3a;
    if(action==='absent'){
     openAbsence(root,control);
     return;
    }
    if(action==='cancel'){
     control.closest('dialog').close();
     return;
    }
    state.message='';
    state.handover=null;
    if(action==='back')active=state.back;
    if(action==='tab')state.tab=control.dataset.tab;
    if(action==='stage')state.stage=control.dataset.stage;
    if(action==='clear'){
     await api(path()+'/members/'+control.dataset.member+'/absence',{method:'PUT',body:{absent:false}});
     state.message='Đã bỏ đánh dấu vắng.';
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
   const submitter=e.submitter;
   const kind=form.dataset.k3aForm;
   const pdfButton=kind==='print'?form.querySelector('button[type=submit]'):kind==='report'&&submitter?.value==='pdf'?submitter:null;
   run(submitter||form,async()=>{
    if(pdfButton){
     pdfButton.disabled=true;
     pdfButton.setAttribute('aria-busy','true');
    }
    try{
     await submit(form,submitter);
    }finally{
     if(pdfButton){
      pdfButton.disabled=false;
      pdfButton.removeAttribute('aria-busy');
     }
    }
   },()=>form.requestSubmit(submitter||undefined));
  });
  bindStockTables(root);
 }

 SCREENS['ksk-k3a']=async()=>{
  if(state.user!==auth||(!state.group&&!state.contract))return '<section class="card">Chọn đoàn khám từ Hồ sơ Mẫu 03 hoặc Khám sức khỏe đoàn.</section>';
  const stage=state.tab==='print'?'total':state.tab==='delivery'?'pending_delivery':state.stage;
  const data=state.group?await api(path()+'/progress?stage='+stage):null;
  const current=data&&!data.manage?'progress':state.tab;
  if(data?.manage)state.contract=data.contract_id;
  const content=current==='progress'?progress(data):current==='print'?printForm(data):
   current==='delivery'?deliveryForm(data):reportForm();
  const navigation=data?.manage?Object.entries(tabs).map(([key,label])=>
   button(label,'tab',`data-tab="${key}" aria-pressed="${current===key}"`,current===key?'btn':'ghost')).join(''):'';
  const subtitle=data?`<p class="k3a-context">${esc(data.company)} · ${esc(showDay(data.exam_date))} · ${esc(data.location)}</p>`:'';
  const handover=state.handover;
  const message=handover&&current==='delivery'
   ?`Đã ghi nhận ${handover.delivered} người · ${handover.already_delivered} đã trả trước đó · ${handover.unsigned} chưa ký kết luận. Còn ${data.counts.pending_delivery} hồ sơ chưa trả.`
   :state.message;
  return {html:`<div id="k3a-screen"><div class="multi-actions">${button('Quay lại','back')}${navigation}</div>
   ${subtitle}<p class="k3a-message" role="status">${esc(message)}</p>${content}<dialog aria-label="Đánh dấu vắng"></dialog></div>`,
  after(){bind($('k3a-screen'));}};
 };

 document.addEventListener('click',async e=>{
  const control=e.target.closest('[data-k3a-group],[data-k3a-contract]');
  if(!control)return;
  if(document.querySelector('[data-mau03-dirty]')&&!await confirmDiscardChanges(control))return;
  Object.assign(state,{user:auth,group:Number(control.dataset.k3aGroup)||null,contract:Number(control.dataset.k3aContract)||null,
   back:active,stage:'total',tab:control.dataset.k3aGroup?'progress':'report',message:'',handover:null});
  active='ksk-k3a';
  render();
 });
}
