'use strict';
/* global SCREENS, menus, api, auth, authHeader, notify, render, esc, money, stockTable, stockCell, bindStockTables, stockDownload, showDay, stickyOffset, KskBilling, connectedFetch, readConnected, showSaveError, openSharedDialog */

{
 const statusNames={draft:'Nháp',active:'Đang thực hiện',done:'Đã xong',liquidated:'Đã thanh lý'};
 const transitions={draft:'active',active:'done',done:'liquidated'};
 const sexes=[['Nam','Nam'],['Nữ','Nữ'],['Khác','Khác']];
 const selection={user:null,contract:null,group:null,billing:false};
 const text=(label,name,value='',attributes='')=>
  `<label class="field"><span>${esc(label)}</span><input name="${name}" value="${esc(value)}" ${attributes}></label>`;
 const dropdown=(label,name,options,value='',attributes='')=>
  `<label class="field"><span>${esc(label)}</span><select name="${name}" ${attributes}>${options.map(([id,title])=>
   `<option value="${esc(id)}" ${String(id)===String(value)?'selected':''}>${esc(title)}</option>`).join('')}</select></label>`;
 const notes=(label,name,value='',limit=1000)=>
  `<label class="field full"><span>${esc(label)}</span><textarea name="${name}" maxlength="${limit}">${esc(value)}</textarea></label>`;
 const button=(label,action,id='',enabled=true)=>
  `<button class="${action.startsWith('admit-')||action==='confirm-import'?'btn':'ghost'}" type="button" data-ksk-action="${action}" data-id="${esc(id)}" ${enabled?'':'disabled'}>${esc(label)}</button>`;
 const submit=(label)=>
  `<button class="btn" type="submit">${esc(label)}</button>`;
 const row=(cells)=>
  `<tr>${cells.join('')}</tr>`;
 const option=(records,formLabel)=>
  records.map(record=>[record.id,formLabel(record)]);
 const form=(title,kind,fields,id='',open=false)=>
  `<details class="ksk-editor" ${open?'open':''}><summary>${esc(title)}</summary>
   <form class="grid ksk-form" data-ksk-form="${kind}" data-id="${esc(id)}">${fields}${submit('Lưu')}</form></details>`;

 function dates(label,name,value){
  return text(label,name,value?showDay(value):'','placeholder="dd/mm/yyyy" inputmode="numeric" maxlength="10" required');
 }

 function companyForm(company={}){
  return form(company.id?'Sửa '+company.name:'Thêm doanh nghiệp','company',[
   text('Tên doanh nghiệp','name',company.name,'required maxlength="180"'),
   text('Mã số thuế','tax_code',company.tax_code,'required maxlength="14"'),
   text('Địa chỉ','address',company.address,'required maxlength="300"'),
   text('Người liên hệ','contact',company.contact,'required maxlength="180"'),
   text('Điện thoại','phone',company.phone,'type="tel" required maxlength="40"')
  ].join(''),company.id);
 }

 function contractForm(companies,contract={}){
  return form(contract.id?'Sửa hợp đồng nháp':'Thêm hợp đồng','contract',[
   text('Số hợp đồng','number',contract.number,'required maxlength="80"'),
   dropdown('Doanh nghiệp','company_id',[['','— Chọn —'],...option(companies,x=>x.name+' · '+x.tax_code)],
    contract.company_id,'required'),
   dates('Hiệu lực từ','valid_from',contract.valid_from),
   dates('Hiệu lực đến','valid_to',contract.valid_to),
   text('Số người dự kiến','expected_people',contract.expected_people,'type="number" min="1" step="1" required'),
   notes('Điều khoản thanh toán','payment_terms',contract.payment_terms,2000)
  ].join(''),contract.id);
 }

 function ruleField(services,rule={}){
  const listed=option(services,x=>[x.code,x.name].filter(Boolean).join(' · '));
  if(rule.service_id&&!listed.some(([id])=>id===rule.service_id)){
   listed.unshift([rule.service_id,rule.name+' (đã ngừng dùng)']);
  }
  return `<fieldset class="ksk-rule grid"><legend>Dịch vụ trong gói</legend>
   ${dropdown('Dịch vụ','service_id',[['','— Chọn —'],...listed],rule.service_id,'required')}
   ${dropdown('Giới áp dụng','sex',[['','Tất cả'],...sexes],rule.sex)}
   ${text('Tuổi tối thiểu','min_age',rule.min_age??'','type="number" min="0" max="200" step="1"')}
   ${text('Tuổi tối đa','max_age',rule.max_age??'','type="number" min="0" max="200" step="1"')}
   ${button('Bỏ dịch vụ','remove-rule')}</fieldset>`;
 }

 function packageForm(services,pkg={}){
  const rules=(pkg.services||[{}]).map(rule=>ruleField(services,rule)).join('');
  return form(pkg.id?'Sửa '+pkg.name:'Thêm gói khám','package',
   text('Tên gói','name',pkg.name,'required maxlength="180"')+
   text('Đơn giá (đồng)','price',pkg.price??'','type="number" min="0" max="2000000000" step="1" required')+
   `<div class="full" data-ksk-rules>${rules}</div>${button('Thêm dịch vụ','add-rule')}`,pkg.id);
 }

 function groupForm(doctors,group={}){
  return form(group.id?'Sửa thông tin đoàn':'Thêm đoàn khám','group',[
   dates('Ngày khám','exam_date',group.exam_date),
   text('Địa điểm','location',group.location||'Tại doanh nghiệp','required maxlength="300"'),
   dropdown('Bác sĩ trưởng đoàn','doctor_id',[['','— Chọn —'],...option(doctors,x=>x.full_name)],group.doctor_id,'required'),
   notes('Ghi chú','notes',group.notes)
  ].join(''),group.id);
 }

 function memberForm(packages){
  return form('Thêm một người','member',[
   text('Họ tên','full_name','','required maxlength="180"'),
   dates('Ngày sinh','date_of_birth',''),
   dropdown('Giới','sex',[['','— Chọn —'],...sexes],'','required'),
   text('Số CCCD, CMND hoặc hộ chiếu','document_number','','maxlength="40" required'),
   text('Điện thoại','phone','','type="tel" pattern="[0-9]{9,12}" maxlength="12"'),
   text('Mã nhân viên','employee_code','','maxlength="80"'),
   text('Bộ phận','department','','maxlength="180"'),
   dropdown('Gói','package_name',[['','— Chọn —'],...packages.map(pkg=>[pkg.name,pkg.name])],'','required')
  ].join(''));
 }

 function overview(data){
  const contracts=stockTable('ksk-contracts',
   [['Số hợp đồng',168],['Doanh nghiệp',225],['Hiệu lực từ',130,'c'],['Hiệu lực đến',130,'c'],['Trạng thái',156,'c'],['',116]],
   data.contracts.map(x=>row([
    stockCell(x.number),stockCell(x.company_name),stockCell(showDay(x.valid_from),'c'),
    stockCell(showDay(x.valid_to),'c'),stockCell(statusNames[x.status],'c'),`<td>${button('Mở hợp đồng','contract',x.id)}</td>`
   ])));
  const companies=stockTable('ksk-companies',
   [['Doanh nghiệp',225],['Mã số thuế',150],['Địa chỉ',225],['Người liên hệ',170],['Điện thoại',132]],
   data.companies.map(x=>row([stockCell(x.name),stockCell(x.tax_code),stockCell(x.address),stockCell(x.contact),stockCell(x.phone)])));
  return `<section class="card"><h2>Hợp đồng</h2>${contracts}
   ${data.companies.length?contractForm(data.companies):'<p>Thêm doanh nghiệp trước khi lập hợp đồng.</p>'}</section>
   <section class="card"><h2>Doanh nghiệp</h2>${companies}${companyForm()}
   ${data.companies.map(companyForm).join('')}</section>`;
 }

 function packageList(contract,services){
  const detail=pkg=>pkg.services.map(service=>{
   const conditions=[service.sex,service.min_age===null?'':'từ '+service.min_age+' tuổi',
    service.max_age===null?'':'đến '+service.max_age+' tuổi',service.active?'':'đã ngừng dùng'].filter(Boolean);
   return service.name+(conditions.length?' ('+conditions.join(', ')+')':'');
  }).join('; ');
  return stockTable('ksk-packages',[['Gói khám',180],['Đơn giá',146,'r'],['Dịch vụ và điều kiện',380]],
   contract.packages.map(pkg=>row([stockCell(pkg.name),stockCell(money(pkg.price),'r'),stockCell(detail(pkg))])))+
   (contract.status==='draft'?packageForm(services)+contract.packages.map(pkg=>packageForm(services,pkg)).join(''):'');
 }

 function groupList(contract,doctors){
  const editable=!contract.billing_closed&&['draft','active'].includes(contract.status);
  return stockTable('ksk-groups',
   [['Ngày khám',130,'c'],['Địa điểm',208],['Bác sĩ trưởng đoàn',190],['Danh sách',110,'r'],['Đã tiếp nhận',135,'r'],['',120]],
   contract.groups.map(x=>row([stockCell(showDay(x.exam_date),'c'),stockCell(x.location),stockCell(x.doctor_name),
    stockCell(x.members,'r'),stockCell(x.admitted,'r'),`<td>${button('Mở danh sách','group',x.id)}</td>`])))+
   (editable?groupForm(doctors):'');
 }

 function contractView(data,contract){
  const company=data.companies.find(x=>x.id===contract.company_id);
  const next=transitions[contract.status];
  return `<div class="multi-actions">${button('Về hợp đồng','back-contracts')}</div>
   <section class="card"><h2>Hợp đồng ${esc(contract.number)}</h2>
   <p>${esc(company?.name)} · ${esc(statusNames[contract.status])}</p>
   <p>Hiệu lực ${esc(showDay(contract.valid_from))} – ${esc(showDay(contract.valid_to))} ·
    Dự kiến ${esc(contract.expected_people)} người</p>
   <p>Công nợ hợp đồng <strong>${money(contract.debt)}</strong></p>
   ${contract.payment_terms?`<p>Điều khoản thanh toán ${esc(contract.payment_terms)}</p>`:''}
   ${contract.status==='draft'?contractForm(data.companies,contract):''}
   ${next?button('Chuyển sang '+statusNames[next],'status',next):''}
   <button type="button" class="ghost" data-k3a-contract="${contract.id}">Báo cáo doanh nghiệp</button>
   ${auth.user.roles.includes('manager')?button('Quyết toán','billing'):''}</section>
   <section class="card"><h2>Gói khám</h2>${packageList(contract,data.services)}</section>
   <section class="card"><h2>Đoàn khám</h2>${groupList(contract,data.doctors)}</section>`;
 }

 function differences(data){
  const fields=Object.values(data);
  if(!fields.length){
   return '—';
  }
  return fields.map(x=>x.label+' ở hồ sơ: '+(x.profile||'(trống)')).join(' · ');
 }

 function rosterTable(group,editable){
  return stockTable('ksk-members',[
   ['Họ tên',215],['Ngày sinh',128,'c'],['Giới',92,'c'],['Số giấy tờ',144],['Điện thoại',140],
   ['Mã nhân viên',128],['Bộ phận',172],['Gói',160],['Trạng thái',160,'c'],['Đối chiếu hồ sơ',315],['',110]
  ],group.members.map(x=>{
   const checkbox=x.visit_id||x.absent||!editable||group.contract_status!=='active'?'':`<input type="checkbox" data-ksk-member="${x.id}"
    aria-label="Chọn ${esc(x.full_name)}">`;
   return row([
    `<td title="${esc(x.full_name)}"><label class="ksk-person">${checkbox}<span>${esc(x.full_name)}</span></label></td>`,
    stockCell(showDay(x.date_of_birth),'c'),stockCell(x.sex,'c'),stockCell(x.document_number),stockCell(x.phone),
    stockCell(x.employee_code),stockCell(x.department),stockCell(x.package_name),
    stockCell(x.visit_id?'Đã tiếp nhận #'+x.visit_id:x.absent?'Vắng':'Chờ tiếp nhận','c'),stockCell(differences(x.differences)),
    `<td>${editable&&!x.visit_id&&!x.absent?button('Bỏ người','remove-member',x.id):''}</td>`
   ]);
  }));
 }

 function groupView(data,contract,group){
  const editable=!contract.billing_closed&&['draft','active'].includes(contract.status);
  const admitted=group.members.filter(x=>x.visit_id).length;
  const canAdmit=editable&&contract.status==='active'&&group.members.some(x=>!x.visit_id&&!x.absent);
  const doctor=data.doctors.find(x=>x.id===group.doctor_id);
  return `<div class="multi-actions">${button('Về hợp đồng','back-groups')}
   <button type="button" class="btn" data-mau03-group="${group.id}">Hồ sơ Mẫu 03</button>
   <button type="button" class="ghost" data-k3a-group="${group.id}" data-k3a-contract="${contract.id}">Tiến độ đoàn</button></div>
   <section class="card"><h2>Đoàn ngày ${esc(showDay(group.exam_date))}</h2>
   <p>Hợp đồng ${esc(contract.number)} · ${esc(group.location)}</p>
   ${doctor?`<p>Bác sĩ trưởng đoàn ${esc(doctor.full_name)}</p>`:''}
   ${group.notes?`<p>${esc(group.notes)}</p>`:''}
   ${editable&&!admitted?groupForm(data.doctors,group):''}</section>
   ${editable?'<section class="card"><h2>Nhập danh sách Excel</h2>'+
    '<div class="multi-actions">'+button('Tải tệp mẫu','template')+'</div>'+
    '<form data-ksk-form="preview" class="ksk-upload">'+
    '<div class="field"><span>Tệp Excel (.xlsx)</span><label class="price-file-picker">'+
    '<span class="ghost">Chọn tệp Excel</span><input name="file" type="file" accept=".xlsx" aria-label="Chọn tệp Excel" required></label>'+
    '<span data-ksk-file-name>Chưa chọn tệp</span></div>'+
    submit('Xem trước')+'</form><div data-ksk-preview></div></section>':''}
   <section class="card"><h2>Danh sách người khám</h2>
   <p>${admitted}/${group.members.length} người đã tiếp nhận</p>
   ${contract.status==='draft'?'<p>Chuyển hợp đồng sang Đang thực hiện để tiếp nhận.</p>':''}
   ${canAdmit?`<div class="multi-actions">${button('Tiếp nhận đã chọn','admit-selected','',false)}
     ${button('Tiếp nhận cả đoàn','admit-all')}</div>`:''}
   ${rosterTable(group,editable)}
   ${editable&&contract.packages.length?memberForm(contract.packages):''}</section>`;
 }

 function renderPreview(root,response){
  const target=root.querySelector('[data-ksk-preview]');
  const columns=[['Dòng',96,'r'],['Trạng thái',115,'c'],['Họ tên',205],['CCCD/định danh',145],
   ['Gói',160],['Lý do và đối chiếu',380]];
  const rows=response.rows.map(x=>{
   const details=[...x.reasons];
   if(Object.keys(x.differences).length){
    details.push(differences(x.differences));
   }
   return row([stockCell(x.row,'r'),stockCell(x.status,'c'),stockCell(x.data.full_name),
    stockCell(x.data.document_number),stockCell(x.data.package_name),stockCell(details.join(' · '))]);
  });
  target.innerHTML=`<h3>Kết quả xem trước</h3>
   <p>${Object.entries(response.counts).map(([label,n])=>`${n} ${esc(label)}`).join(' · ')}</p>
   ${stockTable('ksk-preview',columns,rows)}
   <div class="multi-actions">${response.can_confirm?button('Xác nhận nhập','confirm-import'):''}</div>`;
  bindStockTables(target);
 }

 async function sendExcel(groupId,file,previewId){
  const headers=authHeader();
  headers['X-File-Name']='DANH_SACH_KSK.xlsx';
  if(previewId){
   headers['X-Preview-Id']=previewId;
  }
  const action=previewId?'confirm':'preview';
  const response=await connectedFetch(`/api/ksk/groups/${groupId}/import/${action}`,{method:'POST',headers,body:file});
  if(response.status===401){
   // Delegate handling of an expired session to the common API client.
   await api('/ksk');
  }
  const data=await readConnected(response,'POST');
  if(!response.ok){
   throw new Error(data.detail);
  }
  return data;
 }

 function formBody(formElement){
  const body=Object.fromEntries(new FormData(formElement));
  for(const field of ['company_id','expected_people','price','doctor_id']){
   if(field in body){
    body[field]=Number(body[field]);
   }
  }
  if(formElement.dataset.kskForm==='package'){
   for(const field of ['service_id','sex','min_age','max_age']){
    delete body[field];
   }
   body.services=[...formElement.querySelectorAll('.ksk-rule')].map(rule=>{
    const value=name=>{
     return rule.querySelector(`[name="${name}"]`).value;
    };
    return {service_id:Number(value('service_id')),sex:value('sex')||null,
     min_age:value('min_age')===''?null:Number(value('min_age')),
     max_age:value('max_age')===''?null:Number(value('max_age'))};
   });
  }
  return body;
 }

 function bind(root,data,contract,group){
  let file=null;
  let preview=null;
  let busy=false;
  const groupPath=group?'/ksk/groups/'+group.id:'';
  const contractPath=contract?'/ksk/contracts/'+contract.id:'';
  const billingPath=contract?'/ksk-billing/contracts/'+contract.id:'';
  const sameScreen=()=>{
   return root.isConnected&&auth===selection.user;
  };
  const selected=()=>{
   return [...root.querySelectorAll('[data-ksk-member]:checked')].map(input=>Number(input.dataset.kskMember));
  };

  async function run(control,task){
   if(busy){
    return;
   }
   busy=true;
   control.disabled=true;
   const area=control.closest('form')||control;
   if(area.nextElementSibling?.matches('.ui6-error'))area.nextElementSibling.remove();
   try{
    await task();
   }catch(error){
    if(sameScreen()){
     if(error.network)showSaveError(control,error,()=>run(control,task));
     notify(error.message,true);
    }
   }finally{
    busy=false;
    if(control.isConnected){
     control.disabled=false;
    }
   }
  }

  async function refresh(message,atTop=false){
   if(sameScreen()){
    await render();
    if(atTop){
     window.scrollTo({top:0});
    }
    if(message){
     notify(message,false,6000);
    }
   }
  }

  root.addEventListener('change',event=>{
   if(event.target.name==='file'){
    file=null;
    preview=null;
    root.querySelector('[data-ksk-preview]').replaceChildren();
    root.querySelector('[data-ksk-file-name]').textContent=event.target.files[0]?.name||'Chưa chọn tệp';
   }
   if(event.target.hasAttribute('data-ksk-member')){
    root.querySelector('[data-ksk-action="admit-selected"]').disabled=selected().length===0;
   }
  });
  const paths={company:'/ksk/companies',contract:'/ksk/contracts',package:contractPath+'/packages',
   group:contractPath+'/groups',member:groupPath+'/members'};
  root.addEventListener('submit',event=>{
   const current=event.target;
   if(current.hasAttribute('data-ksk-billing-form')){
    event.preventDefault();
    void run(event.submitter,async ()=>{
     const message=await KskBilling.submit(current,billingPath,event.submitter);
     if(message)await refresh(message);
    });
    return;
   }
   const kind=current.dataset.kskForm;
   if(!kind){
    return;
   }
   event.preventDefault();
   void run(current.querySelector('button[type="submit"]'),async ()=>{
    if(kind==='preview'){
     const input=current.elements.file;
     const uploaded=input.files[0];
     const response=await sendExcel(group.id,uploaded,null);
     if(sameScreen()&&input.files[0]===uploaded){
      file=uploaded;
      preview=response.preview_id;
      renderPreview(root,response);
     }
     return;
    }
    const id=current.dataset.id;
    const body=formBody(current);
    if(kind==='package'&&!body.services.length){
     throw new Error('Cần ít nhất một dịch vụ trong gói.');
    }
    const result=await api(paths[kind]+(id?'/'+id:''),{method:id?'PUT':'POST',body});
    if(kind==='contract'&&!id&&sameScreen()){
     selection.contract=result.id;
    }
    await refresh('Đã lưu.');
   });
  });

  root.addEventListener('click',event=>{
   const control=event.target.closest('[data-ksk-action]');
   if(!control){
    return;
   }
   const action=control.dataset.kskAction;
   const id=control.dataset.id;
   void run(control,async ()=>{
    if(action==='add-rule'){
     control.closest('form').querySelector('[data-ksk-rules]').insertAdjacentHTML('beforeend',ruleField(data.services));
     return;
    }
    if(action==='remove-rule'){
     control.closest('.ksk-rule').remove();
     return;
    }
    if(action==='template'){
     await stockDownload('/ksk/import/template','DANH_SACH_KSK.xlsx');
     return;
    }
    if(action==='billing-export'){
     await stockDownload(billingPath+'/export',`Bang-ke-quyet-toan-KSK-${contract.id}.xlsx`);
     return;
    }
    if(action==='billing'||action==='billing-back'){
     selection.billing=action==='billing';
    }else if(action==='contract'||action==='back-contracts'){
     selection.contract=action==='contract'?Number(id):null;
     selection.group=null;
    }else if(action==='group'||action==='back-groups'){
     selection.group=action==='group'?Number(id):null;
    }else if(action==='status'){
     const label='Chuyển sang '+statusNames[id];
     if(!await openSharedDialog({
      title:label+'?',message:'Hợp đồng '+contract.number,confirmLabel:label,trigger:control,
      run:()=>api(contractPath+'/status',{method:'POST',body:{status:id}})
     }))return;
     await refresh('Đã chuyển trạng thái hợp đồng sang '+statusNames[id]+'.');
     return;
    }else if(action==='remove-member'){
     const member=group.members.find(row=>row.id===Number(id));
     if(!await openSharedDialog({
      title:'Bỏ người khỏi danh sách đoàn?',message:member?.full_name||'Người trong danh sách #'+id,
      confirmLabel:'Bỏ khỏi đoàn',trigger:control,run:()=>api(groupPath+'/members/'+id,{method:'DELETE'})
     }))return;
     await refresh('Đã bỏ người khỏi danh sách đoàn.');
     return;
    }else if(action==='confirm-import'){
     const result=await sendExcel(group.id,file,preview);
     await refresh(`Đã thêm ${result.added} người. Bỏ qua ${result.duplicates} dòng trùng.`);
     return;
    }else if(action==='admit-selected'||action==='admit-all'){
     const ids=action==='admit-selected'?selected():null;
     const count=ids?.length??group.members.filter(x=>!x.visit_id).length;
     let result;
     if(!await openSharedDialog({
      title:`Tiếp nhận ${count} người?`,message:'Tiếp nhận theo danh sách của đoàn đang mở.',
      confirmLabel:'Tiếp nhận',trigger:control,
      run:async()=>{result=await api(groupPath+'/admit',{method:'POST',body:{member_ids:ids}});}
     }))return;
     await refresh(`Đã tiếp nhận ${result.admitted} người. ${result.already_admitted} người đã có lượt.`);
     return;
    }
    await refresh(null,['contract','group','back-contracts','back-groups'].includes(action));
   });
  });
 }

 SCREENS.ksk=async ()=>{
  if(selection.user!==auth){
   Object.assign(selection,{user:auth,contract:null,group:null,billing:false});
  }
  const data=await api('/ksk');
  const [contract,group]=await Promise.all([
   selection.contract?api('/ksk/contracts/'+selection.contract):null,
   selection.group?api('/ksk/groups/'+selection.group):null
  ]);
  const billing=selection.billing&&contract?await api('/ksk-billing/contracts/'+contract.id):null;
  const content=billing?KskBilling.view(billing):group?groupView(data,contract,group):
   contract?contractView(data,contract):overview(data);
  return {html:`<div class="ksk-screen">${content}</div>`,after(){
   const root=document.querySelector('.ksk-screen');
   bindStockTables(root);
   bind(root,data,contract,group);
   root.style.scrollMarginTop=stickyOffset()+'px';
  }};
 };
 menus.ksk=[['ksk','Khám sức khỏe đoàn']];
 menus.manager.push(['ksk','Khám sức khỏe đoàn']);
 document.addEventListener('DOMContentLoaded',()=>{
  menus.admin.push(menus.ksk[0]);
 },{once:true});
}
