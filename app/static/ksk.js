'use strict';
/* global SCREENS, menus, api, auth, authHeader, notify, render, esc, empty, reportMoney, stockTable, stockCell, bindStockTables, stockDownload, showDay, stickyOffset, KskBilling, connectedFetch, readConnected, trackWrite, showSaveError, openSharedDialog, canLeave, runSaving, registerDraftSave, formDraft, cleanDraft, updateDraft */
/* exported kskChip, kskTable, kskMemberStatus, kskRosterSearch, kskSearchFields, bindKskSearch */

function kskChip(label,tone){
 return `<span class="queue-chip queue-chip-${tone}">${esc(label)}</span>`;
}

function kskTable(key,columns,rows,message){
 return rows.length?stockTable(key,columns,rows):empty(message);
}

function kskMemberStatus(person,visitId){
 if(person.delivered)return kskChip('Đã trả kết quả','done');
 if(person.signed)return kskChip('Đã ký kết luận','done');
 if(person.absent)return kskChip('Vắng','neutral');
 if(person.admitted||visitId)return kskChip('Đã tiếp nhận'+(visitId?' #'+visitId:''),'info');
 return kskChip('Chờ tiếp nhận','warn');
}

function kskRosterSearch(query=''){
 return `<label class="field ksk-search">Tìm người khám
  <input type="search" data-ksk-search placeholder="Tên, mã người khám hoặc mã nhân viên" value="${esc(query)}"></label>
  <div data-ksk-no-match hidden>${empty('Không tìm thấy người khám. Kiểm tra tên hoặc mã đã nhập.')}</div>`;
}

function kskSearchFields(person){
 return esc([person.full_name,person.patient_code,person.employee_code].filter(Boolean).join('\n'));
}

function bindKskSearch(root,onSearch){
 const search=root.querySelector('[data-ksk-search]');
 if(!search)return;
 const rows=[...root.querySelectorAll('[data-ksk-find]')];
 if(!rows.length)return;
 const frame=rows[0].closest('.s2b-table-wrap');
 const noMatch=root.querySelector('[data-ksk-no-match]');
 const normalize=value=>{
  return value.toLocaleLowerCase('vi').normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'d');
 };
 const keywords=rows.map(item=>normalize(item.dataset.kskFind));
 function apply(){
  onSearch?.(search.value);
  const query=normalize(search.value.trim());
  rows.forEach((item,index)=>{item.hidden=!keywords[index].includes(query);});
  const found=rows.some(item=>!item.hidden);
  frame.hidden=!found;
  noMatch.hidden=found;
 }
 search.addEventListener('input',apply);
 apply();
}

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
 const button=(label,action,id='',enabled=true)=>{
  const style=action==='admit-selected'?'btn':action==='remove-member'?'btn-danger':'ghost';
  return `<button class="${style}" type="button" data-ksk-action="${action}" data-id="${esc(id)}" ${enabled?'':'disabled'}>${esc(label)}</button>`;
 };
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
  const contracts=kskTable('ksk-contracts',
   [['Số hợp đồng',168],['Doanh nghiệp',225],['Hiệu lực từ',130,'c'],['Hiệu lực đến',130,'c'],['Trạng thái',156,'c'],['',116]],
   data.contracts.map(x=>row([
    stockCell(x.number),stockCell(x.company_name),stockCell(showDay(x.valid_from),'c'),
    stockCell(showDay(x.valid_to),'c'),`<td class="c">${kskChip(statusNames[x.status],{draft:'warn',active:'info',done:'done',liquidated:'neutral'}[x.status])}</td>`,
    `<td>${button('Mở hợp đồng','contract',x.id)}</td>`
   ])),'Chưa có hợp đồng. Thêm doanh nghiệp rồi lập hợp đồng khám đoàn.');
  const companies=kskTable('ksk-companies',
   [['Doanh nghiệp',225],['Mã số thuế',150],['Địa chỉ',225],['Người liên hệ',170],['Điện thoại',132]],
   data.companies.map(x=>row([stockCell(x.name),stockCell(x.tax_code),stockCell(x.address),stockCell(x.contact),stockCell(x.phone)])),
   'Chưa có doanh nghiệp. Thêm doanh nghiệp ở bên dưới.');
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
  return kskTable('ksk-packages',[['Gói khám',180],['Đơn giá',146,'r'],['Dịch vụ và điều kiện',380]],
   contract.packages.map(pkg=>row([stockCell(pkg.name),`<td class="r">${reportMoney(pkg.price)}</td>`,stockCell(detail(pkg))])),
   'Chưa có gói khám cho hợp đồng này.')+
   (contract.status==='draft'?packageForm(services)+contract.packages.map(pkg=>packageForm(services,pkg)).join(''):'');
 }

 function groupList(contract,doctors){
  const editable=!contract.billing_closed&&['draft','active'].includes(contract.status);
  return kskTable('ksk-groups',
   [['Ngày khám',130,'c'],['Địa điểm',208],['Bác sĩ trưởng đoàn',190],['Danh sách',110,'r'],['Đã tiếp nhận',135,'r'],['Thao tác',138]],
   contract.groups.map(x=>row([stockCell(showDay(x.exam_date),'c'),stockCell(x.location),stockCell(x.doctor_name),
    stockCell(x.members,'r'),stockCell(x.admitted,'r'),`<td>${button('Mở danh sách','group',x.id)}</td>`])),
   'Chưa có đoàn khám cho hợp đồng này.')+
   (editable?groupForm(doctors):'');
 }

 function contractView(data,contract){
  const company=data.companies.find(x=>x.id===contract.company_id);
  const next=transitions[contract.status];
  return `<div class="multi-actions">${button('Về hợp đồng','back-contracts')}</div>
   <section class="card"><h2>Hợp đồng ${esc(contract.number)}</h2>
   <p class="ksk-context">${esc(company?.name)} · ${esc(statusNames[contract.status])}
    ${auth.user.roles.includes('manager')?KskBilling.status(contract.billing_closed):''}</p>
   <p>Hiệu lực ${esc(showDay(contract.valid_from))} – ${esc(showDay(contract.valid_to))} ·
    Dự kiến ${esc(contract.expected_people)} người</p>
   <p>Công nợ hợp đồng <strong>${reportMoney(contract.debt)}</strong></p>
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

 function rosterTable(group,editable,progress){
  const byMember=new Map(progress.members.map(person=>[person.id,person]));
  return kskTable('ksk-members',[
   ['Họ tên',166],['Mã người khám',136],['Ngày sinh',128,'c'],['Giới',92,'c'],['Số giấy tờ',144],['Điện thoại',140],
   ['Mã nhân viên',128],['Bộ phận',172],['Gói',160],['Trạng thái',178,'c'],['Đối chiếu hồ sơ',315],['Thao tác',110]
  ],group.members.map(x=>{
   const checkbox=x.visit_id||x.absent||!editable||group.contract_status!=='active'?'':`<input type="checkbox" data-ksk-member="${x.id}"
    aria-label="Chọn ${esc(x.full_name)}">`;
   const current=byMember.get(x.id)||x;
   const status=kskMemberStatus(current,x.visit_id);
   const admission=x.visit_id&&(current.signed||current.delivered)?`<div class="ksk-visit-note">Lượt #${esc(x.visit_id)}</div>`:'';
   const cells=[
    `<td title="${esc(x.full_name)}"><label class="ksk-person">${checkbox}<span>${esc(x.full_name)}</span></label></td>`,
    stockCell(x.patient_code),stockCell(showDay(x.date_of_birth),'c'),stockCell(x.sex,'c'),stockCell(x.document_number),stockCell(x.phone),
    stockCell(x.employee_code),stockCell(x.department),stockCell(x.package_name),
    `<td class="c">${status}${admission}</td>`,stockCell(differences(x.differences)),
    `<td><button type="button" class="ghost" data-mau03-member="${x.member_id}" data-group-id="${group.id}"
      data-patient-code="${esc(x.patient_code)}">Mở Mẫu 03</button>
      ${editable&&!x.visit_id&&!x.absent?button('Bỏ người','remove-member',x.id):''}</td>`
   ];
   return `<tr data-ksk-find="${kskSearchFields(x)}">${cells.join('')}</tr>`;
  }),'Chưa có người khám. Thêm từng người hoặc tải tệp lên nếu hợp đồng còn cho phép.');
 }

 function groupView(data,contract,group,progress){
  const editable=!contract.billing_closed&&['draft','active'].includes(contract.status);
  const admitted=group.members.filter(x=>x.visit_id).length;
  const canAdmit=editable&&contract.status==='active'&&group.members.some(x=>!x.visit_id&&!x.absent);
  const doctor=data.doctors.find(x=>x.id===group.doctor_id);
  return `<div class="multi-actions">${button('Về hợp đồng','back-groups')}
   <button type="button" class="btn" data-mau03-group="${group.id}">Hồ sơ Mẫu 03</button>
   <button type="button" class="ghost" data-k3a-group="${group.id}" data-k3a-contract="${contract.id}">Tiến độ đoàn</button></div>
   <section class="card"><h2>Đoàn ngày ${esc(showDay(group.exam_date))}</h2>
   <p class="ksk-context">Hợp đồng ${esc(contract.number)} · ${esc(group.location)}
    ${auth.user.roles.includes('manager')?KskBilling.status(contract.billing_closed):''}</p>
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
   ${group.members.length?kskRosterSearch():''}${rosterTable(group,editable,progress)}
   ${editable&&contract.packages.length?memberForm(contract.packages):''}</section>`;
 }

 function renderPreview(root,response){
  const target=root.querySelector('[data-ksk-preview]');
  const columns=[['Dòng',96,'r'],['Trạng thái',115,'c'],['Họ tên',205],['CCCD/định danh',145],
   ['Gói',160],['Lý do và đối chiếu',380]];
  const heading=document.createElement('h3');
  heading.textContent='Kết quả xem trước';
  const summary=document.createElement('p');
  summary.textContent=Object.entries(response.counts).map(([label,n])=>`${n} ${label}`).join(' · ');
  const frame=document.createElement('div');
  frame.className='s2b-table-wrap';
  frame.tabIndex=0;
  frame.setAttribute('aria-label','Bảng cuộn ngang và dọc');
  const table=document.createElement('table');
  table.className='s2b-table table';
  table.dataset.stockTable='ksk-preview';
  const widths=document.createElement('colgroup');
  table.append(widths);
  const header=table.createTHead().insertRow();
  for(const [label,width,align=''] of columns){
   const col=document.createElement('col');
   col.dataset.stockWidth=width;
   widths.append(col);
   const th=document.createElement('th');
   th.scope='col';
   th.className=align;
   th.title=label;
   th.textContent=label;
   const grip=document.createElement('span');
   grip.className='s2b-grip';
   grip.tabIndex=0;
   grip.setAttribute('role','separator');
   grip.setAttribute('aria-orientation','vertical');
   grip.setAttribute('aria-label','Đổi độ rộng cột '+label);
   th.append(grip);
   header.append(th);
  }
  const body=table.createTBody();
  frame.append(table);
  for(const x of response.rows){
   const details=[...x.reasons];
   if(Object.keys(x.differences).length){
    details.push(differences(x.differences));
   }
   const cells=[x.row,x.status,x.data.full_name,x.data.document_number,x.data.package_name,details.join(' · ')];
   const previewRow=body.insertRow();
   cells.forEach((value,index)=>{
    const cell=previewRow.insertCell();
    cell.className=columns[index][2]||'';
    cell.textContent=value??'';
    cell.title=cell.textContent;
   });
  }
  const hint=document.createElement('p');
  hint.className='hint';
  hint.textContent='Tên dài có dấu …; rê chuột để xem đủ. Kéo vạch tiêu đề để nới cột; bảng hẹp thì vuốt ngang.';
  target.replaceChildren(heading,summary,frame,hint);
  if(response.can_confirm){
   const confirm=document.createElement('button');
   confirm.type='button';
   confirm.className='btn';
   confirm.dataset.kskAction='confirm-import';
   confirm.textContent='Xác nhận nhập';
   target.append(confirm);
  }
  bindStockTables(target);
 }

 async function sendExcel(groupId,file,previewId){
  const headers=authHeader();
  headers['X-File-Name']='DANH_SACH_KSK.xlsx';
  if(previewId){
   headers['X-Preview-Id']=previewId;
  }
  const action=previewId?'confirm':'preview';
  return trackWrite(previewId?'POST':'GET',async()=>{
   const response=await connectedFetch(`/api/ksk/groups/${groupId}/import/${action}`,{method:'POST',headers,body:file});
   if(response.status===401){
    // Delegate handling of an expired session to the common API client.
    await api('/ksk');
   }
   const data=await readConnected(response,'POST');
   if(!response.ok)throw Object.assign(new Error(data.detail),{status:response.status});
   return data;
  });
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
   const area=control.closest('form')||control;
   if(area.nextElementSibling?.matches('.ui6-error'))area.nextElementSibling.remove();
   try{
    await task();
   }catch(error){
    if(sameScreen()){
     if(!area.nextElementSibling?.matches('.ui6-error'))showSaveError(control,error,()=>run(control,task));
     notify(error.message,true);
    }
   }finally{
    busy=false;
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
  async function saveForm(current){
   const id=current.dataset.id,kind=current.dataset.kskForm;
   const body=formBody(current),submitted=JSON.stringify(formDraft(current));
   if(kind==='package'&&!body.services.length)throw new Error('Cần ít nhất một dịch vụ trong gói.');
   const result=await api(paths[kind]+(id?'/'+id:''),{method:id?'PUT':'POST',body});
   cleanDraft(current,submitted);
   if(kind==='contract'&&!id&&sameScreen())selection.contract=result.id;
   return true;
  }
  for(const current of root.querySelectorAll('[data-ksk-form]:not([data-ksk-form="preview"])')){
   registerDraftSave(current,()=>saveForm(current));
  }
  root.addEventListener('submit',event=>{
   const current=event.target;
   if(current.hasAttribute('data-ksk-billing-form')){
    event.preventDefault();
    const trigger=event.submitter||current.querySelector('button[type="submit"]');
    void run(trigger,async ()=>{
     const message=await KskBilling.submit(current,billingPath,trigger);
     if(message)await refresh(message);
    });
    return;
   }
   const kind=current.dataset.kskForm;
   if(!kind){
    return;
   }
   event.preventDefault();
   const trigger=event.submitter||current.querySelector('button[type="submit"]');
   void run(trigger,async ()=>{
    if(kind==='preview'){
     await runSaving(current,trigger,async()=>{
      const input=current.elements.file,uploaded=input.files[0];
      const response=await sendExcel(group.id,uploaded,null);
      if(sameScreen()&&input.files[0]===uploaded){
       file=uploaded;
       preview=response.preview_id;
       renderPreview(root,response);
      }
     },()=>current.requestSubmit(trigger),'Đang kiểm tra…');
     return;
    }
    if(await runSaving(current,trigger,()=>saveForm(current),()=>current.requestSubmit(trigger)))await refresh('Đã lưu.');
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
     const current=control.closest('form');
     current.querySelector('[data-ksk-rules]').insertAdjacentHTML('beforeend',ruleField(data.services));
     updateDraft(current);
     return;
    }
    if(action==='remove-rule'){
     const current=control.closest('form');
     control.closest('.ksk-rule').remove();
     updateDraft(current);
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
     if(!await canLeave(root))return;
     selection.billing=action==='billing';
    }else if(action==='contract'||action==='back-contracts'){
     if(!await canLeave(root))return;
     selection.contract=action==='contract'?Number(id):null;
     selection.group=null;
    }else if(action==='group'||action==='back-groups'){
     if(!await canLeave(root))return;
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
  const [contract,group,progress]=await Promise.all([
   selection.contract?api('/ksk/contracts/'+selection.contract):null,
   selection.group?api('/ksk/groups/'+selection.group):null,
   selection.group?api('/ksk/k3a/groups/'+selection.group+'/progress?stage=total'):null
  ]);
  const billing=selection.billing&&contract?await api('/ksk-billing/contracts/'+contract.id):null;
  const content=billing?KskBilling.view(billing,contract):group?groupView(data,contract,group,progress):
   contract?contractView(data,contract):overview(data);
  return {html:`<div class="ksk-screen">${content}</div>`,after(){
   const root=document.querySelector('.ksk-screen');
   bindStockTables(root);
   bindKskSearch(root);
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
