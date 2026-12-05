'use strict';
/* global S2ESettlement */
/* exported bindManagementTables */
const $=id=>document.getElementById(id);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const moneyFormat=new Intl.NumberFormat('vi-VN');
const money=n=>n===null?'CHƯA CÓ GIÁ':moneyFormat.format(Number(n||0))+' đ';
const servicePrice=s=>s.price_at_collection?'Giá nhập khi thu':money(s.price);
function requestId(){if(globalThis.crypto?.randomUUID)return globalThis.crypto.randomUUID();if(globalThis.crypto?.getRandomValues){const b=new Uint8Array(16);crypto.getRandomValues(b);return [...b].map(v=>v.toString(16).padStart(2,'0')).join('');}return 'demo-'+Date.now()+'-'+Math.random().toString(36).slice(2);}
const roles={ksk:'Khám sức khỏe đoàn',stock_owner:'Chủ kho thuốc',controlled_prescriber:'Bác sĩ thuốc kiểm soát',controlled_pharmacy:'Dược kiểm soát',controlled_reviewer:'Duyệt kiểm soát',admin:'Quản trị',manager:'Quản lý',reception:'Lễ tân',doctor:'Bác sĩ',technician:'Kỹ thuật viên',nurse:'Điều dưỡng',pharmacy:'Dược',cashier:'Thu ngân'};
// Mỗi vai trò chỉ thấy menu công việc của mình; mỗi menu là một màn hình bắt đầu bằng hàng chờ.
const menus={
 reception:[['reception','Tiếp đón'],['prices','Bảng giá']],
 doctor:[['doctor','Khám bệnh']],
 nurse:[['nurse','Điều dưỡng']],
 technician:[['lab','Cận lâm sàng']],
 pharmacy:[['pharmacy','Nhà thuốc']],
 cashier:[['cashier','Thu ngân']],
 manager:[['manager','Quản lý']],
 stock_owner:[['stock','Kho thuốc']],
 admin:[['admin','Quản trị'],['price-management','Quản lý'],['settings','Cài đặt']]
};
// M6/M5 đăng ký menu trong các script defer sau app.js; thêm kho sau các mục đó, trước boot.
document.addEventListener('DOMContentLoaded',()=>{
 menus.admin.push(['stock','Kho thuốc']);
},{once:true});
let serverMode='demo',selectedRole=null,auditOffset=0;
const pendingOrderKeys=new Map();
const scopeWarnings=new Map();
let auth=null,active=null,patientList=[],orderList=[],dueList=[],accountList=[];
let priceFile=null,pricePreview=null,priceResult=null,manualReportDay=null;
// Lựa chọn đang mở trên từng màn hình (lượt khám, chỉ định, phiếu cấp...).
const sel={visit:null,patient:null,patientQuery:'',nurseVisit:null,order:null,dispense:null,cashVisit:null,mgrVisit:null,account:null,mgrTab:'approve',adminTab:'accounts'};
// Cài đặt bật/tắt chức năng phụ, đọc từ máy chủ sau khi đăng nhập.
let ui={advance_payment:false,addendum:true,controlled_drugs:true},uiLoaded=false;
let toastTimer=null;
function notify(message,bad=false,duration=bad?6000:3700){if(!message)return;$('toast').textContent=message;$('toast').className='toast'+(bad?' error':'');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').className='toast hidden',duration)}
const saves = new WeakSet();
const drafts = new WeakMap();
const draftSavers = new WeakMap();
let deferDraftRender=false;
const readForms = new Set(['login','patient-search','doctor-filter','manual-report','mgr-visit-search','s2b-period','price-preview','cashier-lookup']);
const financialForms = new Set(['payment','advance','adjustment','reprice','cancel-visit','close-abandoned','manual-price','manual-price-change','return']);
const writeActions = new Set(['price-confirm','review-manual-price','review-adjustment','review-cancel','review-addendum','review-return','review-controlled-receipt','authorize-order','approve','cancel-rx','dispense','complete-visit','cancel-order','execute-task','cancel-task','reverse-discount']);

function savingButton(button,busyLabel) {
 if(!button||button.dataset.saving)return ()=>{};
 const disabled=button.disabled;
 button.disabled=true;
 button.dataset.saving='1';
 button.setAttribute('aria-busy','true');
 const label=document.createElement('span');
 label.className='ui6-saving-text';
 const previousLabel=button.textContent;
 label.textContent=busyLabel||'Đang lưu…';
 if(busyLabel)button.replaceChildren(label);
 else button.append(label);
 return ()=>{
  if(busyLabel)button.textContent=previousLabel;
  else label.remove();
  delete button.dataset.saving;
  button.removeAttribute('aria-busy');
  button.disabled=disabled;
 };
}

function showSaveError(anchor,error,retry) {
 const area=anchor.closest('form')||anchor.closest('#ui6-dialog label')||anchor;
 if(area.nextElementSibling?.matches('.ui6-error'))area.nextElementSibling.remove();
 const box=document.createElement('div');
 box.className='ui6-error';
 box.setAttribute('role','alert');
 const message=document.createElement('span');
 message.textContent=error.network||error.reload?error.message:'Không lưu được. '+error.message;
 box.append(message);
 if((error.unsent||error.retryable)&&retry){
  const button=document.createElement('button');
  button.type='button';
  button.className='ghost';
  button.textContent='Thử lại';
  button.onclick=retry;
  box.append(button);
 }
 if(error.reload||error.status===409){
  const button=document.createElement('button');
  button.type='button';
  button.className='ghost';
  button.textContent=error.reload?'Tải lại lượt':'Tải lại';
  button.onclick=error.reload||(async()=>{if(await canLeave($('workspace')))await render();});
  box.append(button);
 }
 const close=document.createElement('button');
 close.type='button';
 close.className='ghost';
 close.textContent='Đóng lỗi';
 close.onclick=()=>{box.remove();anchor.focus()};
 box.append(close);
 area.after(box);
}

async function runSaving(owner,button,operation,retry,busyLabel) {
 if(saves.has(owner))return false;
 saves.add(owner);
 const hadFocus=document.activeElement===button;
 const release=savingButton(button,busyLabel||(owner===sharedDialog?'Đang xử lý…':undefined));
 const errorArea=owner===sharedDialog?button:owner;
 if(errorArea?.nextElementSibling?.matches('.ui6-error'))errorArea.nextElementSibling.remove();
 try{
  return await operation();
 }catch(error){
  if(owner.isConnected)showSaveError(button||owner,error,retry);
  notify(error.message,true);
  return false;
 }finally{
  release();
  if(hadFocus&&button.isConnected&&document.activeElement===document.body)button.focus();
  saves.delete(owner);
 }
}

function formDraft(form) {
 return [...form.elements].filter(el=>el.matches('input:not([type=button]):not([type=submit]),select,textarea')&&!el.matches('[data-draft-ignore],[data-d0-search]:not([name]),[data-d0-link-search],[data-d0-link-filter]'))
  .map(el=>[el.name,el.type,el.type==='file'?[...el.files].map(file=>[file.name,file.size,file.lastModified]):
   el.type==='checkbox'||el.type==='radio'?el.checked:el.value]);
}

function tracksDraft(form) {
 return !readForms.has(form.dataset.form)&&!form.matches(
  '.searchbar,[data-no-draft],[data-ksk-mau03-scan],[data-mau03-form="scan"],[data-mau03-form="sign"],'+
  '[data-d0="search"],[data-m6-form="search"],[data-s2c-sign-form],#ui6-session form'
 )&&[...form.elements].some(el=>el.matches('input:not([type=hidden]),select,textarea')&&!el.disabled&&!el.readOnly);
}

function registerDraftSave(form,save) {
 draftSavers.set(form,save);
}

function rememberDrafts(root) {
 for(const form of root.querySelectorAll('form')){
  if(tracksDraft(form)&&!drafts.has(form))drafts.set(form,JSON.stringify(formDraft(form)));
 }
}

function isDirty(form) {
 return drafts.has(form)&&drafts.get(form)!==JSON.stringify(formDraft(form));
}

function updateDraft(form) {
 if(!form||!drafts.has(form))return;
 const mark=form.querySelector(':scope > .ui6-draft');
 if(isDirty(form)&&!mark)form.insertAdjacentHTML('afterbegin','<span class="ui6-draft" role="status">Chưa lưu</span>');
 if(!isDirty(form))mark?.remove();
}

function cleanDraft(form,submitted) {
 if(drafts.has(form))drafts.set(form,submitted??JSON.stringify(formDraft(form)));
 updateDraft(form);
}

function dirtyForms(root) {
 if(!root)return [];
 return [...root.querySelectorAll('form')].filter(form=>!form.closest('dialog:not([open])')&&isDirty(form));
}

let sharedDialog=null;
/* exported openSharedDialog, confirmDiscardChanges, connectedFetch, readConnected, showSaveError, savingButton, stockDownload, runSaving */
function openSharedDialog({title,message,confirmLabel,cancelLabel='Hủy',useSave=false,run,reasonLength=0,
 reasonLabel='Lý do bắt buộc',reasonMax,lockEmptyReason=false,trigger=document.activeElement,returnOnReload=false}) {
 if(sharedDialog)return Promise.resolve(false);
 sharedDialog=document.createElement('dialog');
 sharedDialog.id='ui6-dialog';
 if(returnOnReload)sharedDialog.classList.add('cashier-confirmation');
 sharedDialog.setAttribute('aria-labelledby','ui6-title');
 sharedDialog.setAttribute('aria-describedby','ui6-description');
 sharedDialog.innerHTML=`<h2 id="ui6-title">${esc(title)}</h2><p id="ui6-description">${esc(message)}</p>
 ${reasonLength?`<label class="field">${esc(reasonLabel)}<textarea rows="3" required minlength="${reasonLength}" ${reasonMax?'maxlength="'+reasonMax+'"':''}></textarea></label>`:''}
 <div class="ui6-actions"><button type="button" class="ghost" data-ui6-cancel>${esc(cancelLabel)}</button>
 ${useSave?'<button type="button" class="ghost" data-ui6-discard>Bỏ thay đổi</button>':''}
 <button class="btn" type="button" data-ui6-accept>${esc(confirmLabel)}</button></div>`;
 const cancel=sharedDialog.querySelector('[data-ui6-cancel]');
 const confirm=sharedDialog.querySelector('[data-ui6-accept]');
 const reason=sharedDialog.querySelector('textarea');
 if(reason&&lockEmptyReason){
  const update=()=>{confirm.disabled=reason.value.trim().length<reasonLength;};
  reason.addEventListener('input',update);
  update();
 }
 return new Promise(resolve=>{
  let reloadRequired=false;
  const finish=result=>{
   sharedDialog.oncancel=null;
   sharedDialog.close();
   sharedDialog.remove();
   sharedDialog=null;
   if(trigger?.isConnected){
    if(trigger.disabled)requestAnimationFrame(()=>trigger.focus());
    else trigger.focus();
   }
   resolve(result);
  };
  sharedDialog.oncancel=event=>{
   event.preventDefault();
   if(!saves.has(sharedDialog))finish(false);
  };
  cancel.onclick=()=>finish(false);
  const discard=sharedDialog.querySelector('[data-ui6-discard]');
  if(discard)discard.onclick=()=>finish('discard');
  confirm.onclick=async()=>{
   if(reloadRequired||saves.has(sharedDialog))return;
   if(reason&&reason.value.trim().length<reasonLength){
    showSaveError(reason,new Error(reasonLength===1?'Cần nhập '+reasonLabel.toLowerCase()+'.':'Cần nhập ít nhất '+reasonLength+' ký tự.'));
    reason.focus();
    return;
   }
   const validationError=reason?.closest('label').nextElementSibling;
   if(validationError?.matches('.ui6-error'))validationError.remove();
   if(run){
    cancel.disabled=true;
    if(reason)reason.readOnly=true;
    try{
     const saved=await runSaving(sharedDialog,confirm,async()=>{
      try{return await run(reason?.value.trim());}
      catch(error){
       if(returnOnReload&&error.reload){
        reloadRequired=true;
        error.reload=()=>finish(false);
       }
       throw error;
      }
     },()=>confirm.click());
     if(saved===false)return;
    }finally{
     cancel.disabled=false;
     if(reloadRequired)confirm.disabled=true;
     if(reason)reason.readOnly=false;
    }
   }
   finish(true);
  };
  document.body.append(sharedDialog);
  sharedDialog.showModal();
  (reason||cancel).focus();
 });
}

function confirmDiscardChanges(trigger) {
 return openSharedDialog({
  title:'Bạn có thay đổi chưa lưu',
  message:'Các thay đổi chưa lưu sẽ bị bỏ nếu tiếp tục.',
  confirmLabel:'Bỏ thay đổi',cancelLabel:'Ở lại',trigger
 });
}

async function canLeave(root,{refresh=true}={}) {
 const forms=[...root.querySelectorAll('form')];
 if(forms.some(form=>saves.has(form)))return false;
 const dirty=dirtyForms(root);
 if(!dirty.length)return true;
 const answer=await openSharedDialog({
  title:'Bạn có thay đổi chưa lưu',
  message:'Lưu các thay đổi trước khi rời, hoặc bỏ thay đổi để tiếp tục.',
  confirmLabel:'Lưu',cancelLabel:'Ở lại',useSave:true
 });
 if(answer==='discard')return true;
 if(!answer)return false;
 const financial=form=>financialForms.has(form.dataset.form)||form.matches('[data-ksk-billing-form]');
 if(dirty.some(form=>financial(form)||!form.matches('[data-form]')&&!draftSavers.has(form))){
  if(dirty.length===1&&!financial(dirty[0]))dirty[0].requestSubmit();
  else dirty[0].querySelector('button[type=submit],button:not([type])')?.focus();
  return false;
 }
 deferDraftRender=true;
 try{
  for(const form of dirty){
   const button=form.querySelector('button[type=submit],button:not([type])');
   if(button?.disabled||!form.reportValidity())return false;
   const save=draftSavers.get(form);
   if(await (save?runSaving(form,button,save):saveForm(form,button))===false||isDirty(form))return false;
  }
 }finally{
  deferDraftRender=false;
 }
 if(refresh&&root.matches('dialog')&&!dirtyForms($('workspace')).length)await render();
 return true;
}

function connectionStatus(connected) {
 const banner=$('ui6-connection');
 clearTimeout(connectionStatus.timer);
 if(!connected){
  banner.hidden=false;
  banner.querySelector('span').textContent='Mất kết nối máy chủ. Kiểm tra mạng LAN.';
  banner.querySelector('button').hidden=false;
  return;
 }
 if(banner.hidden)return;
 banner.querySelector('span').textContent='Đã kết nối lại';
 banner.querySelector('button').hidden=true;
 connectionStatus.timer=setTimeout(()=>{banner.hidden=true},5000);
}

$('ui6-connection').querySelector('button').onclick=async()=>{
 try{await api('/health');connectionStatus(true)}catch(error){if(!error.network)connectionStatus(true)}
};
window.addEventListener('offline',()=>connectionStatus(false));
window.addEventListener('beforeunload',event=>{
 if(!dirtyForms(document).length)return;
 event.preventDefault();
 event.returnValue='';
});
for(const name of ['input','change']){
 document.addEventListener(name,event=>window.queueMicrotask(()=>updateDraft(event.target.form)));
}
document.addEventListener('focusin',event=>{
 const form=event.target.closest('dialog form');
 if(form&&tracksDraft(form)&&!drafts.has(form))drafts.set(form,JSON.stringify(formDraft(form)));
});
const closeConfirmed=new WeakSet();
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-m5="close"],[data-s2c-close],[data-s2d-close]');
 if(!button||closeConfirmed.has(button))return;
 const dialog=button.closest('dialog');
 if(!dialog||!dirtyForms(dialog).length&&!dialog.querySelector('[data-saving]'))return;
 event.preventDefault();
 event.stopImmediatePropagation();
 if(dialog.querySelector('[data-saving]')||!await canLeave(dialog,{refresh:!dialog.matches('.s2d-dialog')}))return;
 closeConfirmed.add(button);
 button.click();
 closeConfirmed.delete(button);
},true);
document.addEventListener('cancel',async event=>{
 const dialog=event.target;
 if(dialog===sharedDialog)return;
 if(!dirtyForms(dialog).length&&!dialog.querySelector('[data-saving]'))return;
 event.preventDefault();
 event.stopImmediatePropagation();
 if(!dialog.querySelector('[data-saving]')&&await canLeave(dialog,{refresh:!dialog.matches('.s2d-dialog')})&&dialog.open)dialog.close();
},true);
function authHeader(){
 const h={'X-Clinic-Request':'1'};
 const csrf=serverMode==='lan' && document.cookie.split('; ').find(v=>v.startsWith('__Host-clinic-csrf='));
 if(csrf)h['X-CSRF-Token']=decodeURIComponent(csrf.split('=')[1]);
 if(auth?.token)h.Authorization='Bearer '+auth.token;
 return h;
}
function reauthenticate() {
 if($('ui6-session'))return;
 const dialog=document.createElement('dialog');
 dialog.id='ui6-session';
 dialog.className='ui6-session';
 dialog.setAttribute('aria-labelledby','ui6-session-title');
 dialog.innerHTML=`<h2 id="ui6-session-title">Đăng nhập lại</h2>
 <p>Phiên đã hết hạn. Đăng nhập lại để tiếp tục với dữ liệu đang nhập.</p>
 <form><label class="field">Tài khoản<input name="username" autocomplete="username" required readonly></label>
 <label class="field">Mật khẩu<input type="password" name="password" autocomplete="current-password" required></label>
 <div class="ui6-actions"><button type="submit" class="btn">Đăng nhập lại</button></div></form>`;
 const form=dialog.querySelector('form');
 form.elements.username.value=auth.user.username;
 const button=form.querySelector('button');
 const origin=document.activeElement;
 form.addEventListener('submit',event=>{
  event.preventDefault();
  const fields=new FormData(form);
  void runSaving(form,button,async()=>{
   const next=await api('/login',{method:'POST',body:{username:fields.get('username'),password:fields.get('password')}});
   if(next.user.id!==auth.user.id)throw new Error('Hãy đăng nhập bằng tài khoản đang mở màn hình này.');
   Object.assign(auth,{token:next.access_token,user:next.user});
   if(next.access_token)sessionStorage.setItem('md_token',next.access_token);
   dialog.remove();
   if(origin?.isConnected)origin.focus();
   notify('Đã đăng nhập lại. Bấm Lưu để gửi dữ liệu đang nhập.');
  });
 });
 dialog.addEventListener('cancel',event=>event.preventDefault());
 document.body.append(dialog);
 dialog.showModal();
 form.elements.password.focus();
}

// Some screens register their own handlers but send through the common API.
let writeEvent;
for(const name of ['submit','click']){
 document.addEventListener(name,event=>{
  const owner=event.type==='submit'?event.target:event.target.closest('button');
  if(owner&&saves.has(owner)){
   event.preventDefault();
   event.stopImmediatePropagation();
   return;
  }
  writeEvent=event;
  setTimeout(()=>{if(writeEvent===event)writeEvent=null},0);
 },true);
}

function api(path,options={}) {
 return trackWrite(options.method,()=>callApi(path,options));
}

async function trackWrite(method='GET',operation) {
 const event=writeEvent;
 const button=event?.eventPhase&&(
  event.type==='submit'?event.submitter:event.target.closest('button[type=button],button:not([type])')
 );
 const owner=event?.type==='submit'?event.target:button;
 if(!button||!owner||saves.has(owner)||button.closest('#ui6-dialog')||['GET','HEAD'].includes(method.toUpperCase())){
  return operation();
 }
 // The handler has already built its payload. The temporary disable cannot
 // omit successful form controls from that payload.
 const before=owner.matches('form')?JSON.stringify(formDraft(owner)):null;
 saves.add(owner);
 const release=savingButton(button);
 if(owner.nextElementSibling?.matches('.ui6-error'))owner.nextElementSibling.remove();
 try{
  const response=await operation();
  if(before!==null&&before===JSON.stringify(formDraft(owner)))cleanDraft(owner);
  return response;
 }catch(error){
  // Dialogs with their own alert display the error in the calling handler.
  const dialogAlert=owner.closest('dialog')?.querySelector('[role=alert]:not(.ui6-error)');
  if(owner.isConnected&&!dialogAlert)showSaveError(button,error);
  throw error;
 }finally{
  release();
  saves.delete(owner);
 }
}

function connectionError(method,unsent=false) {
 connectionStatus(false);
 const retryable=['GET','HEAD'].includes(method.toUpperCase());
 const message=unsent?'Chưa gửi được vì mất kết nối máy chủ. Kiểm tra mạng LAN rồi bấm Thử lại.'
  :retryable?'Không tải được vì mất kết nối máy chủ. Kiểm tra mạng LAN rồi bấm Thử lại.'
  :'Chưa rõ đã lưu — kiểm tra lại';
 return Object.assign(new Error(message),{network:true,unsent,retryable});
}

async function connectedFetch(url,options={}) {
 const method=options.method||'GET';
 if(navigator.onLine===false)throw connectionError(method,true);
 let response;
 try{response=await fetch(url,options);}
 catch{throw connectionError(method);}
 connectionStatus(true);
 return response;
}

async function readConnected(response,method,format='json',fallback) {
 try{return await response[format]();}
 catch(error){
  if(error.name==='TypeError'||error.name==='AbortError')throw connectionError(method);
  if(fallback!==undefined)return fallback;
  throw new Error('Máy chủ không trả được dữ liệu');
 }
}

async function callApi(path,{method='GET',body=null,isFile=false}={}){
 const options={method,headers:authHeader()};if(body!==null){if(isFile){options.body=body;}else{options.headers['Content-Type']='application/json';options.body=JSON.stringify(body)}}
 const canRetry=!isFile&&!['GET','HEAD'].includes(method.toUpperCase())&&typeof body?.idempotency_key==='string'&&body.idempotency_key.length>0;
 for(let attempt=0;attempt<2;attempt++){
  const r=await connectedFetch('/api'+path,options);
  const payload=await readConnected(r,method,'json',{detail:'Máy chủ không trả được dữ liệu'});
  if(r.status===503&&canRetry&&attempt===0){
   const after=r.headers.get('Retry-After');
   const seconds=after===null?NaN:(/^\d+(?:\.\d+)?$/.test(after)?Number(after):(Date.parse(after)-Date.now())/1000);
   if(Number.isFinite(seconds)){await new Promise(resolve=>setTimeout(resolve,Math.max(0,seconds)*1000));continue;}
  }
  if(!r.ok){if(r.status===401&&path!=='/login'){
   sessionStorage.removeItem('md_token');
   if(auth&&dirtyForms(document).length)reauthenticate();
   else{auth=null;renderLogin()}
  }throw Object.assign(new Error(typeof payload.detail==='string'?payload.detail:JSON.stringify(payload.detail)),{status:r.status})}
  return payload;
 }
}
function field(name,id,type='text',placeholder='',required=false){return `<div class="field"><label for="${esc(id)}">${esc(name)}</label><input id="${esc(id)}" name="${esc(id)}" type="${esc(type)}" placeholder="${esc(placeholder)}" ${required?'required':''}></div>`}
function selectField(name,id,options){return `<div class="field"><label for="${esc(id)}">${esc(name)}</label><select id="${esc(id)}" name="${esc(id)}">${options.map(([v,t])=>`<option value="${esc(v)}">${esc(t)}</option>`).join('')}</select></div>`}
function textarea(name,id,placeholder=''){return `<div class="field full"><label for="${esc(id)}">${esc(name)}</label><textarea id="${esc(id)}" name="${esc(id)}" placeholder="${esc(placeholder)}"></textarea></div>`}
function card(content,title=''){return `<section class="card">${title?`<h2>${esc(title)}</h2>`:''}${content}</section>`}
function t(rows,headers){return `<div class="tablebox"><table class="table"><thead><tr>${headers.map(x=>`<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${rows.length?rows.join(''):`<tr><td colspan="${headers.length}">${renderState('empty','Chưa có dữ liệu')}</td></tr>`}</tbody></table></div>`}
function role(){return selectedRole||auth?.user.roles.find(r=>menus[r])||'reception'}
const cap=r=>!!auth?.user.roles.includes(r);
// Nhãn tiếng Việt cho mã trạng thái lưu trong CSDL; không để mã tiếng Anh lọt ra màn hình.
const LABEL={ksk_contract_status:'Đổi trạng thái hợp đồng KSK',ksk_contract:'Hợp đồng KSK',ksk_group:'Đoàn khám sức khỏe',ksk_roster_imported:'Nhập danh sách đoàn',ksk_member_added:'Thêm người vào đoàn KSK',ksk_member_removed:'Bỏ người khỏi đoàn KSK',ksk_member:'Người khám đoàn',ksk_admitted:'Tiếp nhận đoàn khám',restricted:'Theo phân quyền',requested:'Chờ bác sĩ duyệt chỉ định',waiting_results:'Chờ kết quả',returned:'Đã trả thuốc',partially_returned:'Đã trả một phần',not_prescribed:'Chưa kê đơn',not_dispensed:'Chưa cấp thuốc',waiting:'Chờ khám',in_progress:'Đang khám',completed:'Đã hoàn tất',dispensed:'Đã cấp phát',done:'Đã khám xong',cancelled:'Đã hủy',booked:'Đã đặt lịch',arrived:'Đã đến khám',
 ordered:'Chờ thực hiện',pending_review:'Chờ duyệt kết quả',approved:'Đã duyệt',draft:'Đơn nháp',pending:'Chờ quản lý duyệt',rejected:'Bị từ chối',
 clinic_profile_changed:'Đổi thông tin phòng khám',user_signature_changed:'Đổi ảnh chữ ký',clinic_profile:'Thông tin phòng khám',manual_price_entered:'Nhập giá khoản phải thu',manual_price_change_requested:'Đề nghị sửa giá nhập tay',manual_price_change_approved:'Duyệt sửa giá nhập tay',manual_price_change_rejected:'Từ chối sửa giá nhập tay',charge:'Khoản phải thu',procedure:'Thủ thuật',unpriced:'CHƯA CÓ GIÁ',consultation:'Khám',service:'Dịch vụ',service_import:'Lần nhập bảng giá',service_price_imported:'Đổi giá từ Excel',service_prices_imported:'Nhập bảng giá từ Excel',
 lab:'Xét nghiệm',ultrasound:'Siêu âm',xray:'X-quang',ecg:'Điện tim',cash:'Tiền mặt',transfer:'Chuyển khoản',discount:'Giảm phí',refund:'Hoàn tiền'};
Object.assign(LABEL,{patient_catalog_seeded:'Nạp danh mục có sẵn',patient_document_viewed:'Xem đủ số giấy tờ',patient_administrative_updated:'Sửa hồ sơ hành chính',patient_catalog_imported:'Nạp danh mục hồ sơ',child_visit_updated:'Sửa cân nặng và người đưa trẻ',practitioner_updated:'Sửa hồ sơ người hành nghề',practitioner_scope_warning:'Cảnh báo phạm vi chuyên môn',patient:'Người bệnh',user:'Nhân viên',catalog:'Danh mục'});
Object.assign(LABEL,{clinical_rx_replaced:'Vô hiệu đơn cũ do thay thế',clinical_rx_allergy_acknowledged:'Xác nhận vẫn kê khi đã biết dị ứng',clinical_rx_created:'Tạo đơn thuốc nháp',clinical_rx_updated:'Sửa đơn thuốc nháp',clinical_rx_locked:'Khóa đơn thuốc',clinical_rx_cancelled:'Hủy đơn thuốc',clinical_rx_printed:'In / in lại đơn thuốc',clinical_rx_json_exported:'Xuất dữ liệu đơn thuốc',clinical_prescription:'Đơn thuốc',prescription_settings:'Cài đặt đơn thuốc',prescription_settings_changed:'Đổi thông tin cơ sở kê đơn',drug:'Thuốc',drug_updated:'Rà soát thuốc',drug_merged:'Gộp danh mục thuốc',drugs_imported:'Nhập danh mục thuốc'});
LABEL.results_ready='Đã có kết quả';
LABEL.patient_allergies_updated='Sửa dị ứng thuốc';
LABEL.visit_allergies_recorded='Ghi dị ứng thuốc theo lượt khám';
Object.assign(LABEL,{stock_legacy_cost_added:'Bổ sung giá lô chưa có giá',stock_minimum_changed:'Đặt tồn tối thiểu',stock_received_demo:'Lưu phiếu nhập kho',stock_issued_demo:'Lưu phiếu xuất kho',stock_lot:'Lô kho',medicine:'Thuốc/vật tư'});
LABEL.patient_history_viewed='Xem lịch sử khám';
const vi=code=>code==null?'—':(LABEL[code]||String(code));
const TONE={waiting:'warn',ordered:'warn',pending_review:'warn',pending:'warn',rejected:'error',cancelled:'error'};
const pill=code=>`<span class="status ${TONE[code]||''}">${esc(vi(code))}</span>`;
// Ngày hiển thị và nhập theo dd/mm/yyyy; gửi máy chủ theo ISO yyyy-mm-dd.
function showDay(v){const raw=String(v||'');if(/T\d{2}:\d{2}(:\d{2})?(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})$/.test(raw)){const parsed=new Date(raw);if(!isNaN(parsed)){const d=new Date(parsed.getTime()+7*60*60*1000),z=n=>String(n).padStart(2,'0');return `${z(d.getUTCDate())}/${z(d.getUTCMonth()+1)}/${d.getUTCFullYear()} ${z(d.getUTCHours())}:${z(d.getUTCMinutes())}`}}const m=String(v||'').match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/);return m?`${m[3]}/${m[2]}/${m[1]}${m[4]?' '+m[4]+':'+m[5]:''}`:esc(v||'')}
function parseDay(v,label='Ngày'){const t=String(v||'').trim();if(!t)return null;let m=t.match(/^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{4})$/);let y,mo,d;
 if(m){d=+m[1];mo=+m[2];y=+m[3]}else if((m=t.match(/^(\d{4})-(\d{2})-(\d{2})$/))){y=+m[1];mo=+m[2];d=+m[3]}else throw new Error(label+' phải theo dạng ngày/tháng/năm, ví dụ 05/12/2026');
 const dt=new Date(Date.UTC(y,mo-1,d));if(dt.getUTCFullYear()!==y||dt.getUTCMonth()!==mo-1||dt.getUTCDate()!==d)throw new Error(label+' không có thật: '+t);
 return `${y}-${String(mo).padStart(2,'0')}-${String(d).padStart(2,'0')}`}
function ageOf(dob){if(!dob)return'';const b=new Date(dob+'T00:00:00'),n=new Date();let a=n.getFullYear()-b.getFullYear();if(n.getMonth()<b.getMonth()||(n.getMonth()===b.getMonth()&&n.getDate()<b.getDate()))a--;return a}
function dateField(name,id,required=false,value=''){return `<div class="field"><label for="${esc(id)}">${esc(name)}</label><input id="${esc(id)}" name="${esc(id)}" class="date-vn" type="text" inputmode="numeric" autocomplete="off" placeholder="dd/mm/yyyy" maxlength="10" value="${esc(value?showDay(value):'')}" ${required?'required':''}></div>`}
// Sinh hiệu có cấu trúc, lưu thành một dòng chuẩn để biểu mẫu in đọc được và đọc ngược lại được.
const VITALS=[['pulse','Mạch','l/p',20,250],['bp','HA','mmHg'],['temp','Nhiệt độ','°C',34,43],['rr','Nhịp thở','l/p',5,60],['weight','Cân nặng','kg',0.5,300],['height','Chiều cao','cm',30,250],['spo2','SpO2','%',50,100]];
function vitalsFields(){return `<div class="field full"><label>Dấu hiệu sinh tồn</label><div class="vitals">${VITALS.map(([k,l,u])=>`<div class="field"><label for="v_${k}">${esc(l)} (${esc(u)})</label><input id="v_${k}" name="v_${k}" inputmode="decimal" autocomplete="off" placeholder="${k==='bp'?'120/80':''}"></div>`).join('')}</div><div id="vitals-flags" class="vitals-flags"></div></div>${textarea('Ghi chú sinh hiệu khác','v_note')}`}
function composeVitals(get){const parts=[];for(const [k,l,u,lo,hi] of VITALS){const raw=get('v_'+k).replace(',','.');if(!raw)continue;
 if(k==='bp'){if(!/^\d{2,3}\/\d{2,3}$/.test(raw))throw new Error('Huyết áp nhập theo dạng tâm thu/tâm trương, ví dụ 120/80');}
 else{const n=Number(raw);if(!Number.isFinite(n)||n<lo||n>hi)throw new Error(`${l} ngoài khoảng hợp lý (${lo}–${hi} ${u})`);}
 parts.push(`${l} ${raw} ${u}`)}const note=get('v_note');if(note)parts.push('Ghi chú: '+note);return parts.join('; ')}
function parseVitals(text){const out={},rest=[];for(const part of String(text||'').split(/;\s*/)){if(!part.trim())continue;let hit=false;
 for(const [k,l,u] of VITALS){const pre=l+' ',suf=' '+u;if(part.startsWith(pre)&&part.endsWith(suf)){out[k]=part.slice(pre.length,part.length-suf.length);hit=true;break}}
 if(!hit)rest.push(part.replace(/^Ghi chú: /,''))}out.note=rest.join('; ');return out}
function vitalsFlags(){const g=k=>String(($('v_'+k)||{}).value||'').replace(',','.');const f=[];const bp=g('bp').match(/^(\d{2,3})\/(\d{2,3})$/);
 if(bp){const s=+bp[1],d=+bp[2];if(s>=140||d>=90)f.push('Huyết áp cao');if(s<90||d<60)f.push('Huyết áp thấp')}
 const p=+g('pulse');if(g('pulse')&&(p>100||p<50))f.push(p>100?'Mạch nhanh':'Mạch chậm');
 if(g('temp')&&+g('temp')>=38)f.push('Sốt');if(g('spo2')&&+g('spo2')<94)f.push('SpO2 thấp');
 const w=+g('weight'),h=+g('height');let bmi='';if(w&&h){const b=w/Math.pow(h/100,2);bmi=`BMI ${b.toFixed(1)}`;if(b>=25)f.push('Thừa cân (BMI ≥ 25)');if(b<18.5)f.push('Thiếu cân (BMI < 18,5)')}
 const box=$('vitals-flags');if(box)box.innerHTML=(bmi?`<span class="status">${bmi}</span> `:'')+f.map(x=>`<span class="status warn">${esc(x)}</span>`).join(' ')}

async function exportMedicalForm(kind,id,fmt='pdf'){
  const url=`/api/forms/${encodeURIComponent(kind)}/${Number(id)}?fmt=${encodeURIComponent(fmt)}`;
  const response=await fetch(url,{headers:authHeader(),cache:'no-store'});
  if(!response.ok){let e=await response.json().catch(()=>({detail:'Không xuất được biểu mẫu'}));throw new Error(e.detail||'Không xuất được biểu mẫu')}
  const blob=await response.blob();
  const expected=fmt==='pdf'?'application/pdf':'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
  if(blob.size<500||!blob.type.includes(expected))throw new Error('Máy chủ không trả về biểu mẫu đúng định dạng');
  const fileUrl=URL.createObjectURL(blob);
  let a=document.createElement('a');a.href=fileUrl;a.download=`MinhDuc_DEMO_${kind}_${id}.${fmt}`;document.body.appendChild(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(fileUrl),10000);
  notify('Đã tải biểu mẫu '+fmt.toUpperCase()+' từ cơ sở dữ liệu');
}
function formButtons(kind,id){
 const sign=cap('doctor')&&['rx','order','lab'].includes(kind)?` <button type="button" class="ghost smallbtn" data-s2c-sign="${kind}" data-id="${Number(id)}">Ký</button>`:'';
 return `<span class="printactions"><button type="button" class="ghost smallbtn" data-action="export-form" data-kind="${esc(kind)}" data-id="${Number(id)}" data-format="pdf">Tải PDF</button> <button type="button" class="ghost smallbtn" data-action="export-form" data-kind="${esc(kind)}" data-id="${Number(id)}" data-format="docx">Tải Word</button>${sign}</span>`;
}
const taskStatus=s=>({pending:'Chưa thực hiện',done:'Đã thực hiện',cancelled:'Đã hủy'})[s]||vi(s);
const OPEN=v=>!['completed','cancelled'].includes(v.status);
const hidden=(name,value)=>`<input type="hidden" name="${esc(name)}" value="${esc(value)}">`;
const btn=(label,action,attrs='',cls='ghost smallbtn')=>`<button type="button" class="${cls}" data-action="${esc(action)}" ${attrs}>${esc(label)}</button>`;
const step=(n,title)=>`<span class="stepno">${n}</span>${esc(title)}`;
function stepCard(n,title,content,extra=''){return `<section class="card" ${extra}><h2>${step(n,title)}</h2>${content}</section>`}
function details(summary,content,open=false){return `<details class="card fold" ${open?'open':''}><summary>${esc(summary)}</summary><div class="fold-body">${content}</div></details>`}
function renderState(kind='empty',message='Chưa có dữ liệu') {
 const loading=kind==='loading',failed=kind==='error';
 const skeleton=loading?'<div class="r4-skeleton" aria-hidden="true"><i></i><i></i><i></i></div>':'';
 return `<section class="r4-state r4-state-${kind}" role="${failed?'alert':'status'}" aria-busy="${loading}"><span class="r4-state-icon" aria-hidden="true">${failed?'!':loading?'…':'☷'}</span><h3>${esc(message)}</h3>${skeleton}${failed?'<p>Không tải được dữ liệu. Vui lòng thử lại.</p><button type="button" data-action="r4-reload">Tải lại</button>':''}</section>`;
}
function empty(text) {
 return renderState('empty',text);
}
const PATIENT_SEARCH='#search-patients,#doctor_query,[data-r5-search],[data-r3-rx-search],#vs_q,#cashier-search,[data-ksk-search]';
const QUEUE_PAGES=new Set(['reception','doctor','nurse','lab','m5-queue','pharmacy','cashier']);
const QUEUE_STATUS={
 waiting:['warn','Chờ khám'],in_progress:['working','Đang khám'],
 waiting_results:['info','Chờ kết quả cận lâm sàng'],results_ready:['done','Đã có kết quả'],
 completed:['done','Đã khám xong'],absent:['neutral','Vắng'],cancelled:['neutral','Đã hủy'],
 ordered:['working','Đang làm'],pending_review:['info','Chờ duyệt'],approved:['done','Đã trả kết quả'],
 draft:['warn','Chờ cấp thuốc'],needs_review:['warn','Cần kiểm tra'],unpriced:['warn','Chưa có giá'],unpaid:['warn','Chưa thu'],partial:['info','Thu một phần'],
 paid:['done','Đã thu'],waiting_sample:['warn','Chờ lấy mẫu'],working:['working','Đang làm'],reviewed:['done','Đã duyệt']
};
const allergyIcon='<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3 2 21h20L12 3zm0 6v5m0 2v2"/></svg>';

function queueStatus(status) {
 if(status==null||status==='')return '';
 const [tone,label]=Object.hasOwn(QUEUE_STATUS,status)?QUEUE_STATUS[status]:['neutral',status];
 return `<span class="queue-chip queue-chip-${tone}">${esc(label)}</span>`;
}

function queueAllergy(state,text,detail=false) {
 if(state==='co'){
  const title=!detail&&text?` title="${esc(text)}"`:'';
  const label=detail?'<b>DỊ ỨNG:</b>':text?'Dị ứng:':'Dị ứng';
  return `<span class="queue-chip queue-chip-danger${detail?'':' waiting-allergy'}"${title}>${allergyIcon}<span>${label}${text?' '+esc(text):''}</span></span>`;
 }
 if(state==='chua_khai_thac')return '<span class="queue-chip queue-chip-warn">Chưa khai thác dị ứng</span>';
 if(state==='khong'&&detail)return '<span class="queue-allergy-none">Không dị ứng</span>';
 return '';
}

function doctorAllergy(state,text) {
 const chip=queueAllergy(state,text,true);
 if(state==='co')return `<div class="allergy-warning queue-allergy-detail" tabindex="0" aria-label="Dị ứng thuốc" title="${esc(text)}">${chip}</div>`;
 return chip;
}

function queueEmpty(query) {
 return empty(query?.trim()?`Không tìm thấy “${query.trim()}”. Kiểm tra lại dấu hoặc tìm theo mã`:'Chưa có ai trong hàng chờ');
}

function queuePerson(x,kind,current) {
 const selected=x.id===current&&current!=null;
 const reviewId=kind==='m5-review'?Number(x.id):null;
 const reviewSummary=reviewId===null?'':'m5-review-summary-'+reviewId;
 const chips=queueStatus(x.status)+queueAllergy(x.allergyState,x.allergyText)+
  (x.warning?`<span class="queue-chip queue-chip-danger">${allergyIcon}${esc(x.warning)}</span>`:'');
 return `<button type="button" class="queue-item r4-person queue-person${selected?' current':''}"
  ${reviewId===null?`data-action="pick" data-kind="${esc(kind)}"`:`data-m5="review" aria-label="Duyệt phiếu #${reviewId}" aria-describedby="${reviewSummary}"`} data-id="${x.id==null?'':Number(x.id)}" ${x.patientId?`data-patient-id="${Number(x.patientId)}"`:''}
  ${x.orderId?`data-m5="open" data-order="${Number(x.orderId)}"`:''} ${reviewId===null?`aria-pressed="${selected}"`:''}>
  <span class="r4-number queue-ticket">${esc(x.number??x.id)}</span>
  <span class="r4-person-text"${reviewSummary?` id="${reviewSummary}"`:''}><b class="waiting-name" title="${esc(x.name)}">${esc(x.name)}</b>
  <span class="queue-sub" title="${esc(x.sub)}">${esc(x.sub)}</span>
  ${chips?`<span class="queue-chips">${chips}</span>`:''}
  ${x.note?`<span class="queue-card-note">${esc(x.note)}</span>`:''}</span>
  ${x.amount?`<strong>${esc(x.amount)}</strong>`:''}</button>`;
}

function r4Queue(items,kind,current,emptyText,query) {
 if(!items.length)return emptyText?empty(emptyText):queueEmpty(query);
 return `<div class="queue r4-queue person-queue">${items.map((x,i)=>queuePerson({...x,number:x.number??i+1},kind,current)).join('')}</div>`;
}

/* exported r4Queue, queueBack */
const queueBack=btn('Quay lại danh sách','queue-back','','ghost queue-back');
let queueSelection=null;

function presentQueue(page) {
 const workspace=$('workspace');
 const detail=workspace.querySelector('[data-queue-detail]:not([hidden])');
 const show=queueSelection?.page===page&&detail&&String(queueSelection.id)===detail.dataset.queueDetail;
 document.body.toggleAttribute('data-queue-open',Boolean(show));
}

async function returnToQueue(search=false) {
 const selector=search?PATIENT_SEARCH:queueSelection?.selector;
 queueSelection=null;
 await render();
 const target=selector&&document.querySelector(selector);
 (target||$('workspace').querySelector('[data-action="pick"]'))?.focus();
}

const KSK_PAGES=new Set(['ksk','ksk-k3a','ksk-mau03']);
function queueLoadError(error, subject=KSK_PAGES.has(active)?'dữ liệu khám sức khỏe đoàn':'hàng chờ') {
 const message=error.network?'Mất kết nối tới máy chủ phòng khám. Kiểm tra mạng LAN rồi bấm Tải lại.':
  error.status===403?'Tài khoản của bạn không có quyền làm việc này.':
  error.status===409?'Lượt này vừa được cập nhật ở máy khác.':
  'Không tải được '+subject+'. Bấm Tải lại để tải lại dữ liệu.';
 const detail=!error.network&&![403,409].includes(error.status)?
  `<div class="hint">Mã lỗi: ${error.status||esc(error.name)} · Không thể tải trang: ${esc(error.message)}</div>`:'';
 return `<div class="ui6-error r4-state-error" role="alert"><span>${esc(message)}${detail}</span>
  ${error.status===403?'':btn('Tải lại','r4-reload','','ghost')}</div>`;
}

function stats(list){return `<div class="cards">${list.map(([name,value])=>`<div class="stat"><span>${esc(name)}</span><b>${esc(value)}</b></div>`).join('')}</div>`}
function tabs(current,list,kind){return `<div class="tabs" role="tablist">${list.map(([id,label])=>`<button type="button" role="tab" class="tab" data-action="tab" data-kind="${esc(kind)}" data-tab="${esc(id)}" aria-selected="${current===id}">${esc(label)}</button>`).join('')}</div>`}
function patientHead(v){return `<div class="patient-head"><div><b>${esc(v.patient_name)}</b> <span class="muted">${esc(v.patient_code||'')}</span></div><div class="muted">${esc(v.patient_sex||'—')} · ${v.patient_dob?ageOf(v.patient_dob)+' tuổi · sinh '+showDay(v.patient_dob):'chưa có ngày sinh'} · lượt #${v.id} ngày ${showDay(v.created_at)}</div><div>${pill(v.status)}</div></div>`}
// Bảng tự chuyển thành thẻ trên màn hình hẹp: gắn nhãn cột cho từng ô.
function labelTables(root){root.querySelectorAll('table.table').forEach(table=>{const heads=[...table.querySelectorAll('thead th')].map(th=>th.textContent);table.querySelectorAll('tbody tr').forEach(tr=>[...tr.children].forEach((td,i)=>{if(heads[i]&&td.colSpan<2)td.setAttribute('data-label',heads[i])}))})}

// ---------- Khung trang, menu, số đếm hàng chờ ----------
const shellHeader=document.querySelector('.shell-header');
function stickyOffset(){return (parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--shell-h'))||0)+(document.querySelector('.doctor-sticky')?.getBoundingClientRect().height||0)+12;}
function measureShellHeader(){
 const height=shellHeader&&!window.matchMedia('(max-width:900px)').matches?shellHeader.getBoundingClientRect().height:0;
 document.documentElement.style.setProperty('--shell-h',height+'px');
 const nav=document.getElementById('navigation');document.documentElement.style.setProperty('--role-nav-h',(nav?nav.getBoundingClientRect().height:0)+'px');
}
new ResizeObserver(measureShellHeader).observe(document.getElementById('navigation'));
if(shellHeader){new ResizeObserver(measureShellHeader).observe(shellHeader);window.addEventListener('resize',measureShellHeader);measureShellHeader();}

function pagesFor(r){
 const pages=[...(menus[r]||menus.reception),['password','Đổi mật khẩu']];
 if(['doctor','ksk','manager','admin'].includes(r))pages.push(['ksk-mau03','Hồ sơ Mẫu 03'],['ksk-k3a','Khám sức khỏe đoàn']);
 return pages;
}
function viewInit(){if(!auth){renderLogin();return}document.body.classList.remove('login-view');const r=role();const m=pagesFor(r);
 if(!m.some(x=>x[0]===active))active=m[0][0];if(queueSelection?.page!==active)queueSelection=null;document.body.dataset.screen=active;$('page-title').textContent=m.find(x=>x[0]===active)[1];$('user-label').textContent=auth.user.name;document.querySelector('.account-trigger').setAttribute('aria-label',auth.user.name+' · '+roles[r]);document.querySelector('.account-initial').textContent=auth.user.name.trim().split(/\s+/).pop().charAt(0).toUpperCase();$('logout').classList.remove('hidden');$('change-password').classList.remove('hidden');
 const switcher=auth.user.roles.filter(k=>menus[k]).length>1?selectField('Vai trò đang dùng','role_switch',auth.user.roles.filter(k=>menus[k]).map(k=>[k,roles[k]])):'';
 $('navigation').innerHTML=switcher+(menus[r]||[]).map(([id,label])=>`<button class="navbutton" data-action="navigate" data-page="${esc(id)}" aria-current="${active===id?'page':'false'}"><span>${esc(label)}</span><span class="badge hidden" data-count="${esc(id)}"></span></button>`).join('');
 if($('role_switch'))$('role_switch').value=r;}
async function loadUi(){try{ui=await api('/ui-settings');uiLoaded=true}catch(e){uiLoaded=false}}
// Số việc đang chờ và cảnh báo dành cho quản trị. /api/queue-counts KHÔNG gia hạn phiên,
// nên hỏi định kỳ không làm mất tự đăng xuất sau 20 phút không thao tác.
const lastCounts={};let countEpoch=0;
function showStartupDataWarning(message){
 const warning=$('startup-data-warning');
 warning.textContent=message||'';
 warning.classList.toggle('hidden',!message);
}
async function refreshCounts(){if(!auth)return;const epoch=++countEpoch;let counts;
 try{counts=await api('/queue-counts')}catch(e){return}
 if(epoch!==countEpoch||!auth)return;
 showStartupDataWarning(counts.startup_data_warning);
 for(const el of document.querySelectorAll('[data-count]')){const page=el.dataset.count,n=counts[page];if(n==null)continue;
  el.textContent=String(n);el.classList.toggle('hidden',!n);el.setAttribute('aria-label',n?n+' việc đang chờ':'');
  // Hàng chờ của màn hình đang mở có thêm việc: báo ngay trên màn hình, không tự vẽ lại để khỏi mất chữ đang gõ.
  const before=lastCounts[page];
  if(page===active&&before!=null&&n>before&&$('workspace').getAttribute('aria-busy')==='false'&&!$('queue-news'))$('workspace').insertAdjacentHTML('afterbegin',`<div id="queue-news" class="queue-news" role="status"><span>Hàng chờ có thêm ${n-before} việc mới.</span><button type="button" class="btn smallbtn" data-action="navigate" data-page="${esc(page)}">Tải lại hàng chờ</button></div>`);
  lastCounts[page]=n}}
const COUNT_EVERY_MS=60000;let countTimer=null;
function scheduleCounts(){clearInterval(countTimer);countTimer=setInterval(()=>{if(auth&&!document.hidden)refreshCounts()},COUNT_EVERY_MS)}
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&auth)refreshCounts()});
scheduleCounts();
let renderEpoch=0;
const SCREENS={stock:stockScreen,reception:receptionScreen,prices:pricesScreen,doctor:doctorScreen,nurse:nurseScreen,lab:labScreen,pharmacy:pharmacyScreen,cashier:cashierScreen,manager:managerScreen,'price-management':priceManagementScreen,admin:adminScreen,settings:settingsScreen,password:passwordPage};
async function render(){
 if(deferDraftRender)return;
 if(!auth){renderLogin();return}
 viewInit();
 const page=active,epoch=++renderEpoch,workspace=$('workspace');
 const isQueue=QUEUE_PAGES.has(page);
 const management=managementPages.has(page)||page==='s2e-reports';
 const listState=isQueue||management||page==='stock'||page==='m6-list'||KSK_PAGES.has(page);
 workspace.setAttribute('aria-busy','true');
 workspace.dataset.page=page;
 workspace.innerHTML=listState?
  '<div class="r4-state r4-state-loading"><div class="r4-skeleton" aria-hidden="true"><i></i><i></i><i></i></div><p role="status"></p></div>':
  renderState('loading','Đang tải danh sách…');
 const loadingText=listState&&workspace.querySelector('.r4-state-loading [role="status"]');
 const timer=loadingText&&setTimeout(()=>{loadingText.textContent='Đang tải…';},3000);
 try{
  if(!uiLoaded)await loadUi();
  const out=await SCREENS[page]();if(epoch!==renderEpoch||!auth)return;
  const html=typeof out==='string'?out:out.html;workspace.classList.remove('r6-screen','r6-report','r6-visits','r6-audit');workspace.innerHTML=html;r6Present(page);labelTables(workspace);if(managementPages.has(page))bindManagementTables(workspace,page+'-'+(page==='manager'?sel.mgrTab:page==='admin'?sel.adminTab:''));if(out&&out.after)out.after();
  presentQueue(page);
  const search=document.querySelector(PATIENT_SEARCH);
  workspace.insertAdjacentHTML('afterbegin',`<p class="ui6-keys">${search?'F2: Tìm người bệnh. ':''}Tab: Chuyển mục. Space: Bấm nút. Enter: Lưu trong ô một dòng (không áp cho thu tiền, hủy, chốt, hoàn tiền). Esc: Đóng hộp thoại hoặc menu.</p>`);
  rememberDrafts(workspace);
  applyNarrowClinicalView(workspace);
 }catch(e){
  if(epoch!==renderEpoch||!auth)return;
  const uncertain=page==='cashier'&&cashierUncertain.has(sel.cashVisit)?
   '<p class="ui6-error" role="alert">Chưa rõ đã thu chưa — kiểm tra lại.</p>':'';
  workspace.innerHTML=uncertain+(listState?queueLoadError(e,page==='stock'?'danh sách kho':page==='m6-list'?'danh sách đơn thuốc':management?'dữ liệu màn hình':undefined):renderState('error',e.network===true||navigator.onLine===false?'Mất kết nối tới máy chủ phòng khám. Kiểm tra mạng LAN rồi bấm Tải lại.':'Không thể tải trang: '+e.message));
  presentQueue(page);
 }finally{
  clearTimeout(timer);
  if(epoch===renderEpoch){await refreshCounts();if(epoch===renderEpoch)workspace.setAttribute('aria-busy','false')}
 }
}
const r2Mark='<svg class="r2-mark" aria-hidden="true" width="240" height="240" viewBox="0 0 100 100"><path fill="#FFFFFF" d="M50 2l9 12 15-4 2 15 14 6-6 14 8 13-13 8 1 15-15 1-8 13-12-9-13 6-5-14-15-3 3-15-11-10 11-10-3-15 15-3 5-14 13 6z"></path></svg>';
function renderLogin(){queueSelection=null;selectedReceptionAllergy=null;document.body.removeAttribute('data-queue-open');$('workspace').classList.remove('r6-screen','r6-report','r6-visits','r6-audit');delete $('workspace').dataset.r6Page;document.body.classList.add('login-view');scopeWarnings.clear();priceFile=null;pricePreview=null;priceResult=null;auth=null;uiLoaded=false;for(const k in lastCounts)delete lastCounts[k];$('navigation').innerHTML='';$('page-title').textContent='Đăng nhập';$('user-label').textContent='Chưa đăng nhập';$('logout').classList.add('hidden');$('change-password').classList.add('hidden');$('workspace').setAttribute('aria-busy','false');
 showStartupDataWarning('');
 const users=[['letan','Lễ tân'],['bs_noi','Bác sĩ Nội'],['bs_san','Bác sĩ Sản'],['kythuat','Kỹ thuật viên'],['duoc','Nhân viên dược'],['thungan','Thu ngân'],['quanly','Quản lý'],['quantri','Quản trị viên'],['dieuduong','Điều dưỡng']];
 $('workspace').innerHTML=`<div class="r2-login-layout"><section class="r2-hero r2-login-brand">${r2Mark}<img class="login-logo" src="/assets/MinhDuc_logo_trang.svg" alt="Phòng khám đa khoa Minh Đức"><div><b>Phòng khám đa khoa</b><h1>Minh Đức</h1><p class="r2-description">Phần mềm quản lý phòng khám nội bộ · chạy trong mạng LAN của phòng khám</p><p class="r2-mobile-description">Phần mềm nội bộ</p><div class="r2-features">${["Tiếp đón","Khám bệnh","Cận lâm sàng","Nhà thuốc","Thu ngân"].map(x=>`<span>${x}</span>`).join('')}</div></div></section><section class="card login-card"><h2>Đăng nhập</h2><p class="login-subtitle">Đăng nhập bằng tài khoản của bạn</p><form data-form="login" class="fields">${serverMode==='lan'?field('Tài khoản nhân viên','username','text','',true):selectField('Tài khoản mô phỏng','username',users)}${field('Mật khẩu','password','password','',true)}<div class="field full"><button class="btn" type="submit">Đăng nhập</button><p class="hint">${serverMode==='lan'?'Dùng tài khoản riêng do quản trị cấp. Phiên kết thúc sau 20 phút không hoạt động hoặc tối đa 8 giờ.':'Nhập mật khẩu đã chọn khi khởi động bản demo cục bộ.'}</p></div></form></section></div>`;}

let patientCatalog=[];
const ADMIN_FIELDS=[['ethnicity','Dân tộc'],['occupation','Nghề nghiệp'],['workplace','Nơi làm việc / học tập'],['province','Tỉnh / thành'],['commune','Xã / phường / đặc khu'],['address_detail','Địa chỉ chi tiết']];
function valueField(label,name,value='',type='text'){return `<div class="field"><label>${esc(label)}<input name="${name}" type="${type}" ${name==='weight_kg'?'step="any" min="0.01" max="500"':''} value="${esc(value??'')}"></label></div>`}
const catalogTimers=new WeakMap(),catalogRequests=new WeakMap();
function catalogCombo(kind,label,p={}){
 const id='catalog-'+kind+'-'+(p.id||'new'),value=p[kind]||'',number=p[kind+'_code']||'';
 const parent=p.province_code||(!p.id&&patientCatalog.some(x=>x.code===ui.default_province_code)?ui.default_province_code:'');
 return `<div class="field catalog-combo" data-catalog-combo="${kind}">${hidden(kind,value)}${hidden(kind+'_code',number)}<label for="${id}">${label}</label><input id="${id}" name="${kind}_search" data-catalog-search="${kind}" value="${esc(value)}" autocomplete="off" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="${id}-results" ${kind==='commune'&&!parent?'disabled':''} placeholder="${kind==='commune'?'Chọn tỉnh rồi gõ tên xã không dấu':'Gõ tên hoặc tên gọi khác không dấu'}"><div id="${id}-results" class="catalog-results hidden" role="listbox"></div><small class="muted" data-catalog-hint>${kind==='commune'?'Mã xã trong danh mục là mã thuế TMS; huyện cũ chỉ để tham khảo.':'Để trống khi chưa có thông tin; không tự chọn dân tộc.'}</small></div>`
}
function patientAdministrative(p={}){
 const type=p.document_type||(p.citizen_id?'identity':'none'),provinceCode=p.province_code||(!p.id&&patientCatalog.some(x=>x.code===ui.default_province_code)?ui.default_province_code:'')||'';
 const provinceName=p.province||patientCatalog.find(x=>x.code===provinceCode)?.name||'';
 const province=`<div class="field">${hidden('province',provinceName)}<label>Tỉnh / thành<select name="province_code" data-catalog="province"><option value="">${esc(p.province&&!provinceCode?p.province+' (hồ sơ cũ)':'— Chọn —')}</option>${provinceCode&&!patientCatalog.some(x=>x.code===provinceCode)?`<option value="${esc(provinceCode)}" selected>${esc(provinceName)} (ngừng dùng)</option>`:''}${patientCatalog.map(x=>`<option value="${esc(x.code)}" data-name="${esc(x.name)}" ${x.code===provinceCode?'selected':''}>${esc(p.id&&p.province_code===x.code&&p.province?p.province+(p.province!==x.name?' (hiện nay: '+x.name+')':''):x.name)}</option>`).join('')}</select></label></div>`;
 return `<div class="field"><label>Loại giấy tờ<select name="document_type">${[['none','Không có'],['identity','CCCD / số định danh'],['passport','Hộ chiếu']].map(([k,v])=>`<option value="${k}" ${type===k?'selected':''}>${v}</option>`).join('')}</select></label></div>`+valueField('Số giấy tờ (nếu có)','document_number',p.document_number||p.citizen_id||'')+catalogCombo('ethnicity','Dân tộc',p)+D0.occupation(p)+valueField('Nơi làm việc / học tập','workplace',p.workplace)+province+catalogCombo('commune','Xã / phường / đặc khu',p)+valueField('Địa chỉ chi tiết','address_detail',p.address_detail);
}
function patientAdministrativeForm(p){return `<form class="fields" data-form="patient-administrative">${hidden('patient_id',p.id)}${patientAdministrative(p)}<p class="hint wide">Địa chỉ cũ: ${esc(p.address||'Chưa có')}</p><div class="wide"><button class="btn">Lưu hồ sơ hành chính</button></div></form>`}
function administrativeBody(value){const b={document_type:value('document_type'),document_number:value('document_number')||null};for(const [k,label] of ADMIN_FIELDS){b[k]=value(k)||null;if(['province','commune','ethnicity'].includes(k)){b[k+'_code']=value(k+'_code')||null;if(k!=='province'&&value(k+'_search')&&!b[k])throw new Error('Chọn '+label+' từ kết quả tìm kiếm')}}b.occupation_code=value('occupation_code')||null;return b}
async function lookupCatalog(input){
 if(!input.isConnected||input.disabled)return;
 const kind=input.dataset.catalogSearch,box=input.closest('[data-catalog-combo]'),list=box.querySelector('[role=listbox]');
 const serial=(catalogRequests.get(input)||0)+1;catalogRequests.set(input,serial);
 const province=input.form.querySelector('[name=province_code]')?.value||'';
 const rows=await api('/patient-catalog?'+new URLSearchParams({kind,province_code:kind==='commune'?province:'',q:input.value,limit:'30'}));
 if(!input.isConnected||catalogRequests.get(input)!==serial)return;
 list.innerHTML=rows.length?rows.map((x,i)=>`<button type="button" role="option" tabindex="-1" id="${input.id}-option-${i}" data-action="catalog-pick" data-code="${esc(x.code)}" data-name="${esc(x.name)}" data-reference="${esc(kind==='ethnicity'?x.aliases:x.legacy_district)}"><span>${esc(x.name)}</span>${(kind==='ethnicity'?x.aliases:x.legacy_district)?`<small class="muted">${esc(kind==='ethnicity'?x.aliases:'Huyện cũ (tham khảo): '+x.legacy_district)}</small>`:''}</button>`).join(''):'<p>Không có kết quả. Kiểm tra tỉnh hoặc từ khóa.</p>';
 list.classList.remove('hidden');input.setAttribute('aria-expanded','true');input.dataset.optionIndex='-1';
}
function chooseCatalog(button){const box=button.closest('[data-catalog-combo]'),kind=box.dataset.catalogCombo,input=box.querySelector('[data-catalog-search]');box.querySelector(`[name="${kind}"]`).value=button.dataset.name;box.querySelector(`[name="${kind}_code"]`).value=button.dataset.code;input.value=button.dataset.name;box.querySelector('[role=listbox]').classList.add('hidden');input.setAttribute('aria-expanded','false');input.removeAttribute('aria-activedescendant');box.querySelector('[data-catalog-hint]').textContent=kind==='ethnicity'?(button.dataset.reference||''):'Mã thuế TMS: '+button.dataset.code+(button.dataset.reference?' · Huyện cũ (tham khảo): '+button.dataset.reference:'');input.focus();}
function patientAge(birthday,months){if(months!=null&&months<72)return months+' tháng';return (birthday?ageOf(birthday):'Chưa rõ')+' tuổi'}
function childDetails(v){return `<form class="fields" data-form="child-details">${hidden('visit_id',v.id)}${hidden('version',v.version)}${valueField('Cân nặng khi khám (kg)','weight_kg',v.weight_kg,'number')}${valueField('Họ tên người đưa trẻ đi khám','escort_name',v.escort_name)}${valueField('Quan hệ với trẻ','escort_relationship',v.escort_relationship)}${valueField('Điện thoại người đưa trẻ','escort_phone',v.escort_phone,'tel')}<p class="hint wide">Trẻ dưới 72 tháng phải có đủ các thông tin này trước khi kê đơn.</p><div class="wide"><button class="btn">Lưu cân nặng và người đưa trẻ</button></div></form>`}
function practitionerForm(u,scopes){return `<form class="fields" data-form="practitioner">${hidden('uid',u.id)}${[['printed_name','Họ tên in trên giấy tờ'],['printed_title','Chức danh in'],['practice_license','Số giấy phép hành nghề'],['certificate_provider','Nhà cung cấp chứng thư số'],['certificate_serial','Số sê-ri chứng thư số']].map(([k,l])=>valueField(l,k,u[k])).join('')}${valueField('Hạn dùng chứng thư số (dd/mm/yyyy)','certificate_expiry',u.certificate_expiry?showDay(u.certificate_expiry):'')}<fieldset class="wide"><legend>Phạm vi chuyên môn</legend>${scopes.map(x=>`<label class="check"><input type="checkbox" name="practice_scopes" value="${esc(x)}" ${u.practice_scopes.includes(x)?'checked':''}>${esc(x)}</label>`).join('')}</fieldset><p class="hint wide">Thông tin mô tả; chưa ký số.</p><div class="wide"><button class="btn">Lưu hồ sơ người hành nghề</button></div></form>`}
function catalogImport(){return card(`<p>Phần mềm đã có sẵn danh mục tỉnh/xã và 54 dân tộc. Nạp lại cập nhật theo mã; mục bị bỏ được ngừng dùng, hồ sơ cũ giữ nguyên. Bỏ trống tệp để nạp lại bản đi kèm.</p><form data-form="patient-catalog" class="fields">${selectField('Danh mục cần nạp lại','catalog_kind',[['all','Cả hai bản đi kèm'],['geography','Tỉnh/xã'],['ethnicity','Dân tộc']])}<label>Tệp công khai cập nhật (CSV UTF-8 hoặc Excel .xlsx)<input type="file" name="file" accept=".csv,.xlsx"></label><div class="wide"><button class="btn">Nạp lại danh mục</button></div></form>`,'Nạp lại danh mục')}


// ---------- Lễ tân: tìm/tạo bệnh nhân → tạo lượt ----------
function r2MaskedDocument(value){return value?('••••'+(String(value).length>4?String(value).slice(-4):'')):''}
function maskedPhone(phone){return phone&&phone.length>5?phone.slice(0,2)+'xx…'+phone.slice(-3):phone||'Chưa có SĐT'}
function r2Stats(items){return `<div class="r2-stats">${items.map(([key,label,n],i)=>`<div class="stat r2-stat r2-stat-${i}" data-r2-stat="${key}"><span>${label}</span><strong>${n}</strong></div>`).join('')}</div>`}
let selectedReceptionAllergy=null;
function patientTable(ps){return `<div class="r2-patients">${ps.slice(0,30).map(p=>`<article class="r2-person" data-r2-patient-card><span class="r2-avatar">${esc(p.full_name.trim().split(/\s+/).pop().charAt(0))}</span><div class="r2-person-text"><b>${esc(p.full_name)}</b><span>${esc(p.code)} · ${esc(patientAge(p.date_of_birth))} · ${esc(p.sex||'')} · ${esc(maskedPhone(p.phone))}</span><span>${esc(r2MaskedDocument(p.document_number||p.citizen_id))}</span>${queueAllergy(p.allergy_state,p.allergy_text)}</div>${btn(sel.patient===p.id?'Đang chọn':'Chọn','pick',`data-kind="patient" data-id="${p.id}"`,sel.patient===p.id?'btn smallbtn':'ghost smallbtn')}</article>`).join('')}</div>${ps.length>30?'<button type="button" class="ghost" data-r2-more>Xem thêm 30</button>':''}`}
async function receptionScreen(){
 const q=sel.patientQuery;patientCatalog=await api('/patient-catalog?kind=province&limit=100');
 const [patients,doctors,services,visits,appts]=await Promise.all([api('/patients'+(q?'?q='+encodeURIComponent(q):'')),api('/staff'),api('/services'),api('/visits'),api('/appointments')]);
 patientList=patients;let chosen=null;
 const selectedResult=patients.find(p=>p.id===sel.patient);
 if(sel.patient){
  chosen=await api('/patients/'+sel.patient).catch(error=>{
   if(error.status!==404)throw error;
   return null;
  });
  if(!chosen)sel.patient=null;
 }
 if(selectedResult&&chosen){
  const {id,allergy_state,allergy_text}=selectedResult;
  selectedReceptionAllergy={id,allergy_state,allergy_text,allergies:chosen.allergies};
 }
 const allergies=chosen?.allergies;
 const savedAllergy=selectedReceptionAllergy?.id===chosen?.id&&selectedReceptionAllergy?.allergies===allergies
  ?selectedReceptionAllergy:null;
 const allergyState=savedAllergy?.allergy_state||
  (allergies?.trim()?(r5SearchText(allergies.trim()).replace(/\s+/g,' ')==='khong di ung'?'khong':'co'):'chua_khai_thac');
 const allergyText=savedAllergy?savedAllergy.allergy_text:allergies;
 const allergyPatient=chosen?{...chosen,allergies:allergyState==='khong'?'Không dị ứng':allergyState==='co'?allergyText:null}:null;
 const waiting=visits;
 const receptionDetail=waiting.find(v=>v.id===sel.receptionVisit&&v.patient_id===chosen?.id);
 const intakeVisit=receptionDetail||visits.find(v=>v.patient_id===chosen?.id);
 const search=`<form data-form="patient-search" class="searchbar"><input name="q" id="search-patients" value="${esc(q)}" placeholder="Tên, mã, điện thoại hoặc đủ số giấy tờ" aria-label="Tìm bệnh nhân"><button class="btn">Tìm</button>${q?btn('Xóa tìm','clear-search','','ghost'):''}</form>`;
 const newPatient=`<form class="fields" data-form="patient">${field('Họ và tên','full_name','text','',true)}${dateField('Ngày sinh','date_of_birth',true)}<div class="field"><label for="sex">Giới tính</label><select id="sex" name="sex" required><option value="">— Chọn —</option><option value="Nam">Nam</option><option value="Nữ">Nữ</option><option value="Khác">Khác</option></select></div>${field('Điện thoại','phone','tel','0912345678',true)}${patientAdministrative()}${field('Địa chỉ','address')}<div class="wide"><button class="btn" type="submit">Lưu bệnh nhân mới</button></div></form>`;
 const visitForm=chosen?`<div class="patient-head"><div><b>${esc(chosen.full_name)}</b> <span class="muted">${esc(chosen.code)}</span></div><div class="muted">${esc(chosen.sex||'')} · sinh ${showDay(chosen.date_of_birth)} · ${esc(maskedPhone(chosen.phone))}</div>${queueAllergy(allergyState,allergyText,true)}</div><form class="fields" data-form="visit">${hidden('patient_id',chosen.id)}${selectField('Bác sĩ phụ trách','doctor_id',doctors.map(d=>[d.id,d.full_name]))}${selectField('Dịch vụ khám','service_id',services.map(s=>[s.id,`${s.name} – ${servicePrice(s)}`]))}<div class="wide r2-service-pills">${services.map((x,i)=>`<button type="button" class="ghost" data-r2-service="${x.id}" aria-pressed="${i===0}">${esc(x.name)}</button>`).join('')}</div><div class="r2-dock"><div>Tiền khám <b data-r2-fee>${services[0]?servicePrice(services[0]):'—'}</b><span data-r2-doctor>${esc(doctors[0]?.full_name||'')}</span></div>${intakeVisit?formButtons('intake',intakeVisit.id):'<button type="button" class="ghost" disabled title="Lưu lượt trước khi in phiếu">In phiếu</button>'}<button class="btn" type="submit">Lưu, vào hàng chờ</button></div></form>`:empty('Chọn bệnh nhân ở bước 1 hoặc thêm bệnh nhân mới.');
 const queueHtml=waiting.length?`<div class="person-queue">${waiting.map((v,i)=>`<article>
  ${queuePerson({id:v.id,number:i+1,patientId:v.patient_id,name:v.patient_name,sub:`#${v.id} · ${showDay(v.created_at)} · ${v.patient_code}`,status:v.status},'reception-visit',sel.receptionVisit)}
  <div class="actions queue-row-actions">${formButtons('intake',v.id)}${btn('Đóng lượt bỏ dở','close-abandoned',`data-id="${v.id}"`)}</div></article>`).join('')}</div>`:queueEmpty();
 const visitSummary=receptionDetail?`<div class="patient-head"><b>${esc(receptionDetail.patient_name)} · lượt #${receptionDetail.id}</b> ${queueStatus(receptionDetail.status)}</div>`:'';
 const apptForm=`<form data-form="appointment" class="fields">${selectField('Bệnh nhân','patient_id',patients.map(p=>[p.id,p.code+' – '+p.full_name]))}${selectField('Bác sĩ','doctor_id',doctors.map(d=>[d.id,d.full_name]))}${dateField('Ngày hẹn','appt_day',true)}${field('Giờ hẹn (24 giờ)','appt_time','text','08:30',true)}${field('Lý do khám','reason')}<div class="wide"><button class="btn" ${patients.length?'':'disabled'}>Đặt lịch</button></div></form>`+t(appts.map(x=>`<tr><td>${esc(x.patient_name)}</td><td>${esc(x.doctor_name)}</td><td>${showDay(x.scheduled_at)}</td><td>${pill(x.status)}</td></tr>`),['Bệnh nhân','Bác sĩ','Thời gian','Trạng thái']);
 const hero=`<section class="r2-hero"><span>${esc(new Date().toLocaleDateString('vi-VN',{weekday:'long',day:'2-digit',month:'2-digit',timeZone:'Asia/Ho_Chi_Minh'}))}</span><h1>Tiếp đón</h1>${search}<button class="btn r2-lime" type="button" data-r2-new>+ Người bệnh mới</button></section>`;
 return {html:`<div class="r2-reception"><div class="r2-top" data-queue-list>${hero}<div>${r2Stats([['waiting','Chờ khám',visits.filter(v=>v.status==='waiting').length],['in_progress','Đang khám',visits.filter(v=>v.status==='in_progress').length]])}${card(patients.length?patientTable(patients):q?queueEmpty(q):empty('Chưa có người bệnh'),'Kết quả tìm người bệnh')}</div></div><details class="inline-fold card" id="r2-new-patient" data-queue-list ${q&&!patients.length?'open':''}><summary>Thêm bệnh nhân mới</summary>${newPatient}</details><div class="reception-queue-layout"><aside data-queue-list>${card(queueHtml,`Lượt đang chờ (${waiting.length})`)}</aside><div ${chosen?(sel.receptionDraft?'':`data-queue-detail="${chosen.id}"`):'data-queue-secondary'}>${queueBack}${stepCard(2,'Người bệnh đang chọn',visitSummary+visitForm,'id="visit-step"')}${chosen?card(patientAdministrativeForm(chosen)+allergyEditor(allergyPatient),'Hồ sơ hành chính và dị ứng'):''}</div></div><div id="r2-appointments" data-queue-list>${details('Lịch hẹn',apptForm)}</div></div>`,
 after(){if(chosen)setAllergyState(allergyPatient);if(chosen&&$('patient_id'))$('patient_id').value=String(chosen.id);const ap=document.querySelector('[data-form="appointment"] [name="patient_id"]');if(ap&&chosen)ap.value=String(chosen.id);
 const f=document.querySelector('[data-form=visit]');if(f){const update=()=>{const service=services.find(x=>String(x.id)===f.elements.service_id.value);f.querySelector('button[type=submit]').disabled=!service||!f.elements.doctor_id.value;f.querySelector('[data-r2-fee]').textContent=service?servicePrice(service):'—';f.querySelector('[data-r2-doctor]').textContent=f.elements.doctor_id.selectedOptions[0]?.textContent||'';f.querySelectorAll('[data-r2-service]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.r2Service===f.elements.service_id.value))};f.addEventListener('change',update);update();f.querySelectorAll('[data-r2-service]').forEach(b=>b.onclick=()=>{f.elements.service_id.value=b.dataset.r2Service;update()});}
 document.querySelector('[data-r2-new]').onclick=()=>{const d=$('r2-new-patient');d.open=true;d.querySelector('[name=full_name]').focus()}}}}

// Bảng giá dịch vụ chỉ đọc, để lễ tân báo giá cho người bệnh.
async function pricesScreen(){const list=await api('/services');
 return {html:`<div><section class="management-heading"><h1>Bảng giá</h1><p>Chỉ xem. Giá do quản lý cập nhật trong menu Quản lý › Danh mục.</p><input id="price-filter" placeholder="Gõ tên hoặc mã dịch vụ để lọc" aria-label="Lọc bảng giá"></section>${r2Stats([['services','Dịch vụ',list.length],['fixed','Giá cố định',list.filter(x=>!x.price_at_collection).length],['collection','Giá khi thu',list.filter(x=>x.price_at_collection).length]])}</div>`+card(t(list.map(x=>`<tr data-search="${esc(((x.code||'')+' '+x.name).toLowerCase())}" data-group="${esc(x.category||'Chưa phân nhóm')}"><td>${esc(x.code||'')}</td><td><b>${esc(x.name)}</b></td><td class="price">${servicePrice(x)}</td></tr>`),['Mã','Dịch vụ','Giá'])+'<p data-price-empty role="status" hidden>Không tìm thấy dịch vụ phù hợp. Kiểm tra tên hoặc mã đã nhập.</p>','Dịch vụ đang áp dụng'),after(){document.querySelectorAll('[data-r2-group]').forEach(b=>b.onclick=()=>{document.querySelectorAll('[data-r2-group]').forEach(x=>x.setAttribute('aria-pressed',x===b));r2FilterPrices()})}}}
function r2FilterPrices(){
 const q=$('price-filter')?.value.trim().toLowerCase()||'';
 const group=document.querySelector('[data-r2-group][aria-pressed=true]')?.dataset.r2Group||'';
 let matches=0;
 document.querySelectorAll('tr[data-search]').forEach(tr=>{
  const visible=tr.dataset.search.includes(q)&&(!group||tr.dataset.group===group);
  tr.classList.toggle('hidden',!visible);
  if(visible)matches++;
 });
 const emptyNotice=document.querySelector('[data-price-empty]');
 if(emptyNotice)emptyNotice.hidden=matches>0;
}
function allergyEditor(p,visitId){return `<form class="fields" data-form="allergies">${hidden('patient_id',p.id)}${visitId?hidden('visit_id',visitId):''}${selectField('Khai thác dị ứng thuốc','allergy_state',[['unknown','Chưa khai thác'],['none','Không dị ứng'],['known','Có dị ứng (ghi tên thuốc)']])}<div class="field"><label for="allergy_text">Thuốc / phản ứng đã biết</label><textarea id="allergy_text" name="allergy_text" maxlength="2000">${esc(p.allergies==='Không dị ứng'?'':p.allergies||'')}</textarea></div><div class="wide"><button class="btn">Lưu dị ứng thuốc</button></div></form>`}
function setAllergyState(p){const input=document.querySelector('[data-form="allergies"] [name="allergy_state"]');if(input)input.value=p.allergies==='Không dị ứng'?'none':p.allergies?'known':'unknown'}
function showM0Dialog(content,trigger=document.activeElement) {
 $('m0-dialog')?.remove();
 document.body.insertAdjacentHTML('beforeend',`<dialog id="m0-dialog"><button class="ghost" type="button" data-action="close-m0-dialog">Đóng (Esc)</button>${content}</dialog>`);
 const dialog=$('m0-dialog');
 dialog.addEventListener('close',()=>{
  if(trigger?.isConnected&&!trigger.disabled&&trigger.getClientRects().length)trigger.focus({preventScroll:true});
 },{once:true});
 dialog.showModal();
 rememberDrafts(dialog);
}
// ---------- Bác sĩ: hàng chờ → phiếu khám, chỉ định, đơn thuốc, hoàn tất ----------
function rxItemRow(meds){return `<div class="rx-line fields r3-stock-row">${selectField('Thuốc trong danh mục','medicine_id',meds.map(x=>[x.id,`${x.name} (${x.base_unit})`]))}${selectField('Đơn vị kê','unit_id',[['','Đơn vị cơ sở'],...(meds[0]?.units||[]).map(u=>[u.id,u.name+' = '+u.base_factor+' đơn vị cơ sở'])])}${field('Số lượng','quantity','number','1',true)}${field('Cách dùng','directions','text','Ví dụ: uống sau ăn')}<div class="wide"><button class="ghost smallbtn" type="button" data-action="remove-rx-row">Xóa dòng</button></div></div>`}
function prescribable(meds){return meds.filter(x=>!x.controlled||(ui.controlled_drugs&&cap('controlled_prescriber')))}
async function controlledReviewCard(){
 if(!(ui.controlled_drugs&&cap('controlled_reviewer')))return '';
 const list=await api('/controlled-review-queue');
 return card(t(list.map(q=>`<tr><td>#${q.id} / ${esc(q.patient_code)}</td><td>${esc(q.diagnosis)}</td><td>${esc(q.drug_lines)}</td></tr>`),['Đơn','Chẩn đoán','Thuốc kiểm soát'])+
  `<form data-form="controlled-approve" class="fields">${selectField('Đơn chờ duyệt','prescription_id',list.map(q=>[q.id,'#'+q.id]))}${field('Lý do duyệt','reason','text','',true)}${field('Tham chiếu sổ kiểm soát','register_ref','text','',true)}<div class="wide"><button class="btn" ${list.length?'':'disabled'}>Duyệt đơn kiểm soát</button></div></form>`,`Đơn thuốc kiểm soát chờ bác sĩ thứ hai duyệt (${list.length})`)}
async function doctorScreen(){
 const [open,visitHistory,daily]=await Promise.all([api('/visits'),api('/visits?history=true'),api('/doctor/queue?'+new URLSearchParams({day:sel.doctorDay||'',q:sel.doctorQuery||''}))]);
 const visits=[...open,...visitHistory,...daily.visits];
 if(!daily.visits.some(v=>v.id===sel.visit))sel.visit=null;
 const review=(await M5.reviewQueue())+await controlledReviewCard();
 const filter=`<form data-form="doctor-filter" class="fields">${dateField('Ngày tiếp đón (bỏ trống: mọi lượt chờ)','doctor_day',false,daily.day)}${field('Tìm tên không dấu','doctor_query')}<div class="wide"><button class="btn">Tìm người bệnh (F4)</button></div></form>`;
 const head=card(filter+r4Queue(daily.visits.map(v=>({
  id:v.id,number:v.daily_number,name:v.patient_name,status:v.queue_status,allergyState:v.allergy_state,
  allergyText:v.allergy_text,
  sub:`${patientAge(v.date_of_birth,v.age_months)} · ${v.sex||''} · ${showDay(v.created_at)}`
 })),'visit',sel.visit,null,sel.doctorQuery),`Danh sách khám · ${open.length} lượt chưa hoàn tất`)+
  details('Lượt đã kết thúc (100 gần nhất)',(visitHistory.length?`<div class="toolbar-actions">${selectField('Mở lượt khác (đã xong)','visit_choose',[['','— Chọn —'],...visitHistory.map(v=>[v.id,`#${v.id} – ${v.patient_name} (${vi(v.status)})`])])}</div>`:empty('Chưa có lượt đã kết thúc.')));
 if(!sel.visit)return {html:`<div class="doctor-layout r3-layout" data-r3-tab="exam"><aside class="doctor-waiting r3-waiting" data-queue-list><section class="r2-hero r3-queue-hero"><span>${esc(auth.user.name)}</span><h2>Hàng chờ</h2><span>${daily.visits.filter(x=>x.queue_status==='waiting').length} chờ khám · ${daily.visits.filter(x=>x.queue_status==='results_ready').length} có kết quả</span></section>${head}</aside><section class="card" data-queue-secondary>Chọn một lượt khám</section></div><div data-queue-list>${review}</div>`,after(){if($('doctor_query'))$('doctor_query').value=sel.doctorQuery||''}};
 const vid=sel.visit;
 if(sel.doctorTabVisit!==vid){sel.doctorTabVisit=vid;sel.doctorTab=null}
 const queueVisit=daily.visits.find(item=>item.id===vid);
 const [v,history]=await Promise.all([api('/visits/'+vid),api('/visits/'+vid+'/revisions')]);
 const done=!OPEN(v);
 // The admission revision identifies KSK visits in the existing visit read model.
 if(history.some(r=>r.kind==='create'&&r.reason==='Tiếp nhận khám sức khỏe đoàn')){
  return doctorRecord({v,queueVisit,head,review,steps:doctorProgress(v,queueVisit),parts:[
   ['exam','Khám',`<p>Lượt khám sức khỏe đoàn dùng hồ sơ Mẫu 03, phần I–IV.</p>
    <button type="button" class="ghost" data-mau03-group data-patient-code="${esc(v.patient_code)}" data-visit-id="${vid}">Mở hồ sơ Mẫu 03</button>`]],
   after:()=>{}});
 }
 const [ords,rxs,cls,meds,care,nurses,assigned,addenda,payment]=await Promise.all([
  api('/orders?visit_id='+vid),api('/prescriptions?visit_id='+vid),api('/cls-services'),
  api('/dispensable-medicines'),api('/visits/'+vid+'/care'),done?[]:api('/nurses'),
  done?[]:api('/visits/'+vid+'/nurses'),done&&ui.addendum?api('/visits/'+vid+'/addenda'):[],
  api('/visits/'+vid+'/payment-status').catch(()=>null)
 ]);
 const mine=ords.filter(o=>o.visit_id===vid),rx=rxs.find(x=>x.visit_id===vid&&x.status!=='cancelled')||rxs.find(x=>x.visit_id===vid);
 const labReviews=mine.filter(o=>o.lab_report_id&&o.lab_report_status==='pending_review');
 if(sel.doctorTab===null){
  sel.doctorTab=labReviews.length||mine.some(o=>o.lab_report_status==='approved')?'results':'exam';
 }
 const labReviewButton=o=>{
  return `<button type="button" data-m5="review" data-id="${o.lab_report_id}">Duyệt phiếu theo chỉ số</button>`;
 };
 const labsToReview=labReviews.length?card(t(labReviews.map(o=>
  `<tr><td>${esc(o.name)}</td><td>${labReviewButton(o)}</td></tr>`
 ),['Dịch vụ','Duyệt']),'Chờ duyệt xét nghiệm'):'';
 const codesForm=await D0.clinical(v);
 const exam=`<form data-form="clinical" class="fields r3-exam-form">${hidden('visit_id',vid)}${hidden('version',v.version)}${vitalsFields()}${textarea('Lý do khám và triệu chứng','chief_complaint')}${textarea('Bệnh sử, tiền sử','history')}${textarea('Chẩn đoán','diagnosis','Mô tả chẩn đoán của bác sĩ; mã bệnh chọn riêng phía trên')}${textarea('Hướng điều trị, lời dặn','treatment')}${dateField('Hẹn tái khám','follow_up')}<div class="wide actions r2-dock r3-exam-dock"><button class="btn" type="submit">Lưu</button><button type="button" class="ghost" data-action="doctor-jump" data-target="orders">Chỉ định cận lâm sàng</button><button type="button" class="ghost" data-action="doctor-jump" data-target="rx">Kê đơn</button><span class="r3-exam-export-buttons"> <button class="ghost" type="button" data-action="export-form" data-kind="visit" data-id="${vid}" data-format="pdf">Phiếu khám PDF</button> <button class="ghost" type="button" data-action="export-form" data-kind="visit" data-id="${vid}" data-format="docx">Phiếu khám Word</button> <button class="ghost" type="button" data-action="export-form" data-kind="followup" data-id="${vid}" data-format="pdf">Giấy hẹn tái khám</button></span></div></form>`+codesForm;
 const orderRows=mine.map(o=>`<tr><td>${esc(o.name)}${scopeWarnings.has(o.id)?`<div class="notice" role="alert" data-scope-warning="${o.id}">${esc(scopeWarnings.get(o.id))}</div>`:''}${o.unpriced?' <span class="status warn">CHƯA CÓ GIÁ</span>':''}<div class="muted">${esc(vi(o.category))}</div>${o.result_text?`<div class="result-text">${esc(o.result_text).replace(/\n/g,'<br>')}</div>`:''}</td><td>${pill(o.status)}</td><td><div class="multi-actions">${['ultrasound','xray'].includes(o.category)&&(o.imaging_report_id||!(o.result_text||o.file_name))?`<button type="button" data-s2d-order="${o.id}">Phiếu hình ảnh</button>`:''}${o.status==='requested'?btn('Duyệt chỉ định / ghi phí','authorize-order',`data-id="${o.id}"`,'btn smallbtn'):''}${o.lab_report_status==='pending_review'&&o.lab_report_id?labReviewButton(o):o.status==='pending_review'?btn('Duyệt kết quả','approve',`data-id="${o.id}"`,'btn smallbtn'):''}${o.file_name?btn('Tệp đính kèm','file',`data-id="${o.id}"`):''}${o.lab_report_id?`<button data-m5="view" data-id="${o.lab_report_id}">Xem phiếu theo chỉ số</button>`:o.status==='approved'&&['lab','ultrasound','xray','ecg'].includes(o.category)?formButtons(o.category,o.id):formButtons('order',o.id)}${!done&&!['cancelled'].includes(o.status)?btn('Đề nghị hủy','cancel-order',`data-id="${o.id}"`):''}</div></td></tr>`);
 const orders=(done?'':`<form class="fields" data-form="order">${hidden('visit_id',vid)}${selectField('Dịch vụ theo bảng giá','service_id',cls.map(x=>[x.id,`${vi(x.category)} – ${x.name}`]))}${selectField('Ghi phí','defer_approval',[['0','Xác nhận và ghi phí ngay'],['1','Lưu nháp, chưa phát sinh tiền']])}<div class="wide actions r2-dock r3-order-dock"><button type="submit" class="btn btn-blue" ${cls.length?'':'disabled'}>Gửi chỉ định</button></div></form>`)+t(orderRows,['Chỉ định / kết quả','Trạng thái','Thao tác']);
 const pmeds=prescribable(meds);
 const warehouseRxHtml=rx?`<div class="rx-view"><p>${esc(rx.drug_lines).replace(/\n/g,'<br>')}</p><p>${pill(rx.status)}</p><div class="multi-actions">${formButtons('rx',rx.id)}${rx.status==='draft'?btn('Hủy đơn nháp','cancel-rx',`data-id="${rx.id}"`,'btn-danger smallbtn'):''}</div>${rx.status==='cancelled'?'<p class="hint">Đơn đã hủy được lưu, không lập lại đơn mới cho lượt này.</p>':''}</div>`:
  done?empty('Lượt này không có đơn thuốc.'):`<form data-form="rx" class="fields">${hidden('visit_id',vid)}<div class="field full"><div class="rx-items" id="rx-items">${rxItemRow(pmeds)}</div><button class="ghost" type="button" data-action="add-rx-row">Thêm dòng thuốc</button></div>${textarea('Lời dặn','instructions')}${dateField('Ngày hẹn tái khám','rx_follow_up')}<p class="hint wide">Lưu chẩn đoán ở bước 1 trước khi lưu đơn. Nhà thuốc cấp đúng theo đơn này.</p><div class="wide"><button class="btn" ${pmeds.length?'':'disabled'}>Lưu đơn thuốc</button></div></form>`;
 const rxHtml=await M6.visit(vid,done)+details('Kê / cấp thuốc từ kho (quy trình hiện có)',warehouseRxHtml,!!rx);
 const tasks=t(care.tasks.map(task=>`<tr><td>${esc(task.description)}</td><td>${esc(taskStatus(task.status))}</td><td>${esc(task.execution_content||'')}<div class="muted">${showDay(task.executed_at||task.created_at)}</div></td><td>${task.status==='pending'&&!done?btn('Hủy y lệnh','cancel-task',`data-id="${task.id}"`,'btn-danger smallbtn'):''}</td></tr>`),['Y lệnh','Trạng thái','Ghi nhận','']);
 const nursing=(done?'':`<form class="fields" data-form="assign-nurse">${hidden('visit_id',vid)}${selectField('Phân công điều dưỡng','nurse_id',nurses.map(n=>[n.id,n.full_name]))}<div class="wide"><button class="ghost" ${nurses.length?'':'disabled'}>Phân công</button></div></form>`+
  (assigned.length?`<form class="fields" data-form="nursing-task">${hidden('visit_id',vid)}${selectField('Điều dưỡng thực hiện','nurse_id',assigned.map(n=>[n.nurse_id,n.full_name]))}${textarea('Nội dung y lệnh','content')}<div class="wide"><button class="btn">Giao y lệnh</button></div></form>`:'<p class="hint">Phân công điều dưỡng trước khi giao y lệnh.</p>'))+tasks+
  (care.notes.length?t(care.notes.map(n=>`<tr><td>${esc(n.nurse_name)}</td><td>${esc(n.content)}</td><td>${showDay(n.created_at)}</td></tr>`),['Điều dưỡng','Ghi nhận chăm sóc','Thời gian']):'');
 const finish=done?(ui.addendum&&v.status==='completed'?`<p class="hint">Hồ sơ đã khóa. Bổ sung hoặc đính chính phải lập phụ lục, quản lý khác duyệt.</p>${addenda.length?t(addenda.map(a=>`<tr><td>${esc(a.reason)}</td><td>${esc(a.content)}</td><td>${pill(a.status)}</td></tr>`),['Lý do','Nội dung','Duyệt']):''}<form data-form="addendum" class="fields">${hidden('visit_id',vid)}${field('Lý do bổ sung/đính chính','reason','text','',true)}${textarea('Nội dung bổ sung','content')}<div class="wide"><button class="btn">Gửi phụ lục chờ duyệt</button></div></form>`:'<p class="hint">Hồ sơ đã khóa.</p>'):
  `<button type="button" class="btn" data-action="complete-visit" data-id="${vid}" data-version="${v.version}">Hoàn tất và khóa phiếu khám (F8)</button><p class="hint">Cần có chẩn đoán, không còn chỉ định hoặc y lệnh đang chờ. Hoàn tất khám không có nghĩa đã thu tiền hay đã cấp thuốc.</p>`;
 const hist=details('Lịch sử sửa phiếu khám',t(history.map(r=>{let old={};try{old=JSON.parse(r.snapshot)}catch(e){}return `<tr><td>${r.version}</td><td>${esc(r.reason)}</td><td>${esc(old.diagnosis||'')}</td><td>${showDay(r.created_at)}</td></tr>`}),['Phiên bản','Thao tác','Chẩn đoán','Thời gian']));
 const parts=[['exam','Khám',exam+(!done?childDetails(v):'')+details('Điều dưỡng',nursing,true)+card(finish,done?'Hồ sơ đã khóa':'Hoàn tất khám')+(!done?btn('Đóng lượt bỏ dở','close-abandoned',`data-id="${vid}"`):'')+hist+'<section class="r3-exam-documents"><h3>Xuất chứng từ</h3></section>'],
 ['orders','Chỉ định',orders],
 ['results','Kết quả',labsToReview+(await M5.visit(vid))+card(t(mine.filter(o=>o.result_text).map(o=>`<tr><td>${esc(o.name)}</td><td>${esc(o.result_text)}</td><td>${pill(o.status)}</td></tr>`),['Dịch vụ','Kết quả / kết luận','Trạng thái']),'Kết quả cận lâm sàng')],
 ['rx','Đơn thuốc',`<div class="allergy-warning notice" role="note"><b>DỊ ỨNG THUỐC:</b> ${esc(v.patient_allergies||'Chưa khai thác')}<br>Cảnh báo để bác sĩ kiểm tra trước khi kê đơn.</div>`+rxHtml],
 ['history','Lịch sử','<div id="patient-history">Chọn Lịch sử khám để tải các lượt trước trong phạm vi được phân quyền.</div>']];
 return doctorRecord({
  v,queueVisit,head,review,parts,steps:doctorProgress(v,queueVisit,{payment,mine,rx}),
  after(){
   setClinicalForm(v);
   if(done)document.querySelectorAll('[data-form="clinical"] input,[data-form="clinical"] textarea,[data-form="clinical"] button.btn').forEach(e=>e.disabled=true);
  }
 });
}

function progressStep(label,roleName,chip) {
 return `<li><b>${esc(label)}</b> · ${esc(roleName)} · ${chip}</li>`;
}

function doctorProgress(v,queueVisit,ordinary) {
 const clinical=queueStatus(queueVisit?.queue_status||v.status);
 const steps=progressStep('Tiếp nhận','Lễ tân','<span class="queue-chip queue-chip-info">Đã tiếp nhận</span>');
 if(!ordinary)return steps+progressStep('Khám sức khỏe đoàn','Bác sĩ',clinical);
 const {payment,mine,rx}=ordinary;
 const cls=mine.some(o=>o.status==='pending_review')?'pending_review':
  mine.some(o=>o.status==='ordered'||o.status==='requested')?'waiting_results':
  mine.some(o=>o.status==='approved')?'approved':null;
 const received=payment?.status==='Đã thu đủ'||payment?.status==='Cần hoàn';
 const paymentChip=received?queueStatus('paid'):payment&&payment.status!=='Chưa phát sinh thu'?
  '<span class="queue-chip queue-chip-warn">Chờ thu</span>':'';
 return steps+progressStep('Khám, kê đơn','Bác sĩ',clinical)+
  (cls?progressStep('Cận lâm sàng','Kỹ thuật viên',queueStatus(cls)):'')+
  (rx&&['draft','dispensed'].includes(rx.status)?progressStep('Phát thuốc','Nhà thuốc',rx.status==='dispensed'?
   '<span class="queue-chip queue-chip-done">Đã cấp thuốc</span>':queueStatus('draft')):'')+
  (paymentChip?progressStep('Thu tiền','Thu ngân',paymentChip):'');
}

function doctorRecord({v,queueVisit,head,review,parts,steps,after}) {
 const vid=v.id;
 const target=parts.some(([id])=>id===sel.doctorTab)?sel.doctorTab:'exam';
 const allergy=doctorAllergy(queueVisit?.allergy_state,v.patient_allergies);
 const profile=`<section class="doctor-patient r3-profile"><p class="muted">Số ${queueVisit?.daily_number||vid} · ${showDay(v.created_at)}</p>
  <h1 class="doctor-name" title="${esc(v.patient_name)}">${esc(v.patient_name)}</h1>
  <ul class="r3-progress" aria-label="Tiến độ lượt khám, chỉ đọc">${steps}</ul>
  <p>${esc(patientAge(v.patient_dob,v.age_months))} · ${esc(v.patient_sex)} · ${esc(v.patient_code)} · ${esc(v.patient_phone||'Chưa có điện thoại')}</p>
  ${allergy}<div class="patient-actions">${btn('Xem hồ sơ hành chính','patient-details',`data-id="${v.patient_id}"`)}${btn('Sửa dị ứng','edit-allergies',`data-id="${v.patient_id}" data-visit-id="${OPEN(v)?v.id:''}"`,'allergy-edit smallbtn')}</div></section>`;
 const navigation=parts.length>1?`<nav class="doctor-tabs" aria-label="Các phần hồ sơ">${parts.map(([id,label])=>
  btn(label,'doctor-tab',`data-target="${id}" aria-controls="doctor-${id}" aria-current="${id===target}"`)).join('')}</nav>`:'';
 return {html:`<div class="doctor-layout r3-layout" data-r3-tab="${target}">
  <aside class="doctor-waiting r3-waiting"><div class="r3-desktop-profile"></div><div data-queue-list>${head}${review}</div></aside>
  <div class="doctor-record" data-queue-detail="${vid}" data-clinical-view>${queueBack}<div class="r3-mobile-profile"></div>
  <p class="r3-narrow-note">${narrowClinicalNote}</p><div class="doctor-sticky">${navigation}</div>
  ${parts.map(([id,label,body])=>`<section id="doctor-${id}" class="doctor-section r3-section" aria-label="${label}" ${id===target?'':'hidden'}>
   <h2 class="section-heading">${esc(label)}</h2>${body}</section>`).join('')}</div></div>`,
  after(){
   document.querySelector('.r3-desktop-profile').innerHTML=profile;
   placeDoctorProfile();
   placeDoctorExports();
   after();
   if($('doctor_query'))$('doctor_query').value=sel.doctorQuery||'';
   if(target==='history')loadDoctorHistory(vid).catch(error=>notify(error.message,true));
  }};
}


// ---------- Kỹ thuật viên: chỉ định chờ làm → nhập kết quả ----------
async function labScreen(){
 const [pendingOrders,pastOrders]=await Promise.all([api('/orders'),api('/orders?history=true')]);
 orderList=[...pendingOrders,...pastOrders.filter(o=>['ultrasound','xray'].includes(o.category)&&o.status==='approved'&&o.imaging_report_id)];const todo=orderList.filter(o=>o.status==='ordered'),sent=orderList.filter(o=>o.status==='pending_review');
 const editable=[...todo,...sent,...orderList.filter(o=>['ultrasound','xray'].includes(o.category)&&o.status==='approved'&&o.imaging_report_id)];if(!editable.some(o=>o.id===sel.order))sel.order=todo[0]?.id??null;
 const o=orderList.find(x=>x.id===sel.order);
 const form=o&&['ultrasound','xray'].includes(o.category)?`<div class="patient-head"><b>${esc(o.patient_name)}</b><span>${esc(o.patient_code)} · ${esc(o.name)}</span></div><button type="button" data-s2d-order="${o.id}">Mở phiếu Siêu âm/X-quang</button>`:o?`<div class="patient-head"><div><b>${esc(o.name)}</b> <span class="muted">${esc(vi(o.category))}</span></div><div class="muted"><span class="r4-name" title="${esc(o.patient_name)}">${esc(o.patient_name)}</span> · ${esc(o.patient_code)} · chỉ định #${o.id}</div><div>${pill(o.status)}</div></div><button type="button" data-s1-result-history="${o.id}">Xem các phiên bản kết quả</button><form data-form="result" class="fields">${hidden('order_id',o.id)}${hidden('result_version',o.result_version||0)}${textarea('Nội dung kết quả','result_text','Mỗi chỉ số một dòng: Tên | Kết quả | Đơn vị | Tham chiếu | Đánh dấu\nVí dụ: Glucose | 9,2 | mmol/L | 3,9–5,6 | H\nDòng cuối: Kết luận: ...')}<p class="hint wide">Xét nghiệm: mỗi chỉ số một dòng, ngăn bằng dấu |. Siêu âm, X-quang, điện tim: mô tả tự do. Dòng bắt đầu bằng "Kết luận:" được in vào mục Kết luận.</p><div class="wide"><button class="btn">Gửi kết quả cho bác sĩ duyệt</button></div></form><form data-form="attach" class="fields" enctype="multipart/form-data">${hidden('attach_order',o.id)}<div class="field"><label for="attachment">Tệp kết quả PDF/PNG/JPG (tối đa 5 MB)</label><input id="attachment" type="file" name="attachment" accept=".pdf,.png,.jpg,.jpeg" required></div><div class="field"><button class="ghost">Đính kèm tệp</button></div></form>`:empty('Chọn một chỉ định trong hàng chờ.');
 const items=editable.map(x=>{
  return {id:x.id,name:x.patient_name,sub:x.name+' · chỉ định #'+x.id,status:x.status};
 });
 return {html:`<div class="r4-layout r4-lab"><aside data-queue-list><div class="r2-hero r4-blue r5-lab-hero"><h1>Xét nghiệm</h1><p>${todo.length} chỉ định đang làm · ${sent.length} chờ duyệt</p></div><div class="r4-tabs"><span>Đang làm ${todo.length}</span><span>Chờ duyệt ${sent.length}</span></div>${r4Queue(items,'order',sel.order)}</aside><section class="card r4-editor" ${o?`data-queue-detail="${o.id}"`:'data-queue-secondary'}>${queueBack}${form}</section></div>`,
  after(){if(o&&$('result_text'))$('result_text').value=o.result_text||''}}}


// ---------- Điều dưỡng: lượt được giao → sinh hiệu, y lệnh ----------
function r5Hero(title,description,extra='') {
 return `<section class="r2-hero r5-hero"><span class="r5-hero-date">${esc(new Date().toLocaleDateString('vi-VN',{weekday:'long',day:'2-digit',month:'2-digit',timeZone:'Asia/Ho_Chi_Minh'}))}</span><span class="r5-hero-staff">${esc(auth.user.name)}</span><h1>${esc(title)}</h1><p>${esc(description)}</p>${extra}</section>`;
}
function r5SearchText(value) {
 return String(value).normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/gi,'d').toLowerCase();
}
async function nurseScreen(){
 const [open,today]=await Promise.all([api('/visits'),api('/nurse/completed-today')]);
 const visits=open;
 if(!visits.some(v=>v.id===sel.nurseVisit))sel.nurseVisit=open[0]?.id??null;
 const top=`<div class="r5-top" data-queue-list>${r5Hero('Điều dưỡng','Lượt được bác sĩ giao: đo sinh hiệu, làm thủ thuật, ghi chép.')}<div>${r2Stats([['assigned','Được giao',open.length],['working','Đang làm',open.filter(x=>x.status==='in_progress').length],['completed','Đã xong hôm nay',today.count]])}<p class="r5-stat-note">Lượt được giao có ghi nhận chăm sóc hôm nay.</p></div></div>`;
 const head=card(r4Queue(open.map(v=>({id:v.id,name:v.patient_name,sub:v.patient_code+' · lượt #'+v.id,status:v.status})),'nurse-visit',sel.nurseVisit),`Lượt được giao (${open.length})`);
 if(!sel.nurseVisit)return `<div class="r5-nurse">${top}<div class="r5-nurse-layout"><aside data-queue-list>${head}</aside><div data-queue-secondary>${empty('Chọn lượt được giao để ghi nhận chăm sóc.')}</div></div></div>`;
 const vid=sel.nurseVisit;const [v,care,cls,orders]=await Promise.all([api('/visits/'+vid),api('/visits/'+vid+'/care'),api('/cls-services'),api('/orders?visit_id='+vid)]);const done=!OPEN(v);
 const pending=care.tasks.filter(x=>x.status==='pending');
 const nursingOrders=(done?'':`<form data-form="order" class="fields">${hidden('visit_id',vid)}${selectField('Dịch vụ theo bảng giá','service_id',cls.map(x=>[x.id,`${vi(x.category)} – ${x.name} (${servicePrice(x)})`]))}<div class="wide"><button class="btn" ${cls.length?'':'disabled'}>Thêm chỉ định</button></div></form>`)+t(orders.filter(o=>o.visit_id===vid).map(o=>`<tr><td>${esc(o.name)}</td><td>${pill(o.status)}${o.unpriced?' · CHƯA CÓ GIÁ':''}</td></tr>`),['Chỉ định','Trạng thái']);
 const vitals=`<form class="fields" data-form="nurse-vitals">${hidden('visit_id',vid)}${hidden('version',v.version)}${vitalsFields()}<div class="wide"><button class="btn" ${done?'disabled':''}>Lưu sinh hiệu</button><p class="hint">Điều dưỡng không xem, không sửa chẩn đoán và đơn thuốc.</p></div></form>`;
 const tasks=t(care.tasks.map(task=>`<tr><td>${esc(task.description)}</td><td>${esc(taskStatus(task.status))}</td><td>${esc(task.execution_content||'')}<div class="muted">${showDay(task.executed_at||task.created_at)}</div></td><td>${task.status==='pending'&&!done?btn('Ghi nhận đã làm','execute-task',`data-id="${task.id}"`,'btn smallbtn'):''}</td></tr>`),['Y lệnh','Trạng thái','Ghi nhận','']);
 const notes=(done?'':`<form data-form="care-note" class="fields">${hidden('visit_id',vid)}${textarea('Nội dung chăm sóc','content')}<div class="wide"><button class="btn">Lưu ghi nhận chăm sóc</button></div></form>`)+t(care.notes.map(n=>`<tr><td>${esc(n.nurse_name)}</td><td>${esc(n.content)}</td><td>${showDay(n.created_at)}</td></tr>`),['Điều dưỡng','Ghi nhận','Thời gian']);
 return {html:`<div class="r5-nurse">${top}<div class="r5-nurse-layout"><aside data-queue-list>${head}</aside><div class="r5-nurse-record" data-queue-detail="${vid}">${queueBack}`+stepCard(1,'Sinh hiệu · '+v.patient_name,`<div class="r5-patient-meta">${esc(v.patient_code||'')} · lượt #${v.id} · ${pill(v.status)}</div>`+vitals)+stepCard(2,`Y lệnh (${pending.length} chưa làm)`,tasks)+stepCard(3,'Ghi nhận chăm sóc',notes)+stepCard(4,'Chỉ định dịch vụ',nursingOrders)+'</div></div></div>',
  after(){setVitals(v.vitals)}}}

// Kho S2b: dùng chung phép chiếu dữ liệu từ máy chủ cho màn hình, Excel và bản in.
const stockState={filter:'',query:'',receipt:null,issue:null};
function stockMoneyAllowed() {
 return cap('admin')||cap('stock_owner');
}
function stockMoney(value) {
 return value===null?'chưa có giá':moneyFormat.format(typeof value==='string'?BigInt(value):value)+' đ';
}
function reportMoneyText(value,missing='CHƯA CÓ GIÁ') {
 if(value==null)return missing;
 if(Number(value)===0)return '0';
 return moneyFormat.format(typeof value==='string'?BigInt(value):value).replace(/^-/,'−')+' đ';
}
function reportMoney(value,missing='CHƯA CÓ GIÁ') {
 const display=esc(reportMoneyText(value,missing));
 return Number(value)<0?`<span class="report-negative">${display}</span>`:display;
}
function reportStats(items) {
 return `<div class="cards report-stats">${items.map(([label,value])=>`<div class="stat"><span>${esc(label)}</span><b>${value}</b></div>`).join('')}</div>`;
}
function bindManagementTables(root,key) {
 root.querySelectorAll('.tablebox > .table').forEach((table,index)=>{
  const headings=[...table.tHead.rows[0].cells];
  if(table.querySelector('colgroup'))return;
  const columns=document.createElement('colgroup');
  headings.forEach((heading,i)=>{
   const label=heading.textContent.trim();
   const cells=[...table.tBodies[0].rows].map(row=>row.cells[i]).filter(cell=>cell?.colSpan===1);
   const number=/^(Số tiền|Giá|Phải thu|Đã thu|Chênh lệch|Tồn$|Dòng$|Số tham chiếu)/.test(label);
   const centered=/^(Trạng thái|Hiệu lực|Hạn dùng|Thời gian|Ngày)/.test(label);
   const align=number?'r':centered?'c':'';
   const controls=cells.some(cell=>cell.querySelector('button, details, a'));
   if(align)heading.classList.add(align);
   heading.scope='col';
   heading.title=label;
   const col=document.createElement('col');
   const identifier=/^(Mã|ID|Dòng)/.test(label)||(key==='manager-report'&&label==='Lượt');
   const width=controls?164:number||centered?144:identifier?110:200;
   col.dataset.stockWidth=String(Math.max(width,Math.min(250,label.length*8+32)));
   columns.append(col);
   for(const cell of cells){
    if(align)cell.classList.add(align);
    if(!controls)cell.title=cell.textContent.trim();
    if(!number&&(controls||cell.querySelector('div, p')))cell.classList.add('management-cell-wrap');
   }
   heading.insertAdjacentHTML('beforeend',`<span class="s2b-grip" role="separator" aria-orientation="vertical" tabindex="0" aria-label="Đổi độ rộng cột ${esc(label)}"></span>`);
  });
  table.prepend(columns);
  table.classList.add('s2b-table');
  table.dataset.stockTable=key+'-'+index;
  const box=table.parentElement;
  box.className='s2b-table-wrap management-table-wrap';
  box.tabIndex=0;
  box.setAttribute('aria-label','Bảng cuộn ngang và dọc');
  const emptyState=table.querySelector('.r4-state-empty h3');
  if(emptyState?.textContent==='Chưa có dữ liệu')emptyState.textContent='Chưa có dữ liệu. Kiểm tra kỳ báo cáo hoặc bộ lọc đang chọn.';
 });
 bindStockTables(root);
}
function stockCell(value,kind='') {
 return `<td class="${kind}" title="${esc(value)}">${esc(value)}</td>`;
}
function stockTable(key,columns,rows,{emptyLabel='Chưa có dữ liệu',showHint=true,stockLayout=false,stockLotLayout=false}={}) {
 const colgroup=columns.map(([,width])=>`<col data-stock-width="${width}">`).join('');
 const headings=columns.map(([title,,kind=''])=>{
  return `<th class="${kind}" scope="col" title="${esc(title)}">${esc(title)}<span class="s2b-grip" role="separator" aria-orientation="vertical" tabindex="0" aria-label="Đổi độ rộng cột ${esc(title)}"></span></th>`;
 }).join('');
 const body=rows.length?rows.join(''):`<tr><td colspan="${columns.length}"><div class="hint" role="status">${esc(emptyLabel)}</div></td></tr>`;
 const hint=showHint?`<p class="hint">Tên dài có dấu …; rê chuột để xem đủ. Kéo vạch tiêu đề để nới cột; bảng hẹp thì vuốt ngang.</p>`:'';
 const viewport=`<div class="s2b-table-wrap${stockLayout?' stock-table-wrap':''}" tabindex="0" aria-label="Bảng cuộn ngang và dọc">
  <table class="s2b-table table" data-stock-table="${key}"><colgroup>${colgroup}</colgroup><thead><tr>${headings}</tr></thead>
  <tbody>${body}</tbody></table></div>`;
 return (stockLotLayout?`<div class="stock-table-wrap stock-lot-frame">${viewport}</div>`:viewport)+hint;
}
function bindStockTables(root) {
 root.querySelectorAll('[data-stock-table]').forEach(table=>{
  if(table.dataset.columnsBound)return;
  table.dataset.columnsBound='1';
  const cols=[...table.querySelectorAll('col')],headers=[...table.querySelectorAll('th')];
  const key='minhduc.stock.columns.v1.'+table.dataset.stockTable;
  const minimum=cols.map((col,index)=>{
   const cells=[headers[index],...[...table.rows].slice(1).map(row=>row.cells[index]).filter(Boolean)];
   if(!headers[index].classList.contains('r'))return 88;
   return Math.max(110,...cells.map(cell=>{
    const span=document.createElement('span');
    span.textContent=cell.textContent;
    const style=getComputedStyle(cell);
    for(const property of ['fontFamily','fontSize','fontWeight','fontStyle','fontVariantNumeric','letterSpacing'])span.style[property]=style[property];
    span.style.whiteSpace='nowrap';span.style.display='inline-block';
    document.body.appendChild(span);const width=Math.ceil(span.getBoundingClientRect().width)+38;span.remove();return width;
   }));
  });
  const apply=widths=>{
   cols.forEach((col,index)=>col.style.width=Math.max(minimum[index],Number(widths[index])||Number(col.dataset.stockWidth))+'px');
   table.style.width=cols.reduce((sum,col)=>sum+parseFloat(col.style.width),0)+'px';
  };
  try{apply(JSON.parse(localStorage.getItem(key)||'[]'));}catch{apply([]);}
  const save=()=>{
   try{localStorage.setItem(key,JSON.stringify(cols.map(col=>parseFloat(col.style.width))));}catch{/* Bộ nhớ có thể bị khóa. */}
  };
  headers.forEach((header,index)=>{
   const grip=header.querySelector('.s2b-grip');
   grip.addEventListener('pointerdown',event=>{
    event.preventDefault();const start=event.clientX,width=parseFloat(cols[index].style.width);
    grip.setPointerCapture(event.pointerId);
    const move=next=>{
     const widths=cols.map(col=>parseFloat(col.style.width));widths[index]=width+next.clientX-start;apply(widths);
    };
    const end=()=>{
     grip.removeEventListener('pointermove',move);grip.removeEventListener('pointerup',end);grip.removeEventListener('pointercancel',end);save();
    };
    grip.addEventListener('pointermove',move);grip.addEventListener('pointerup',end);grip.addEventListener('pointercancel',end);
   });
   grip.addEventListener('keydown',event=>{
    if(!['ArrowLeft','ArrowRight'].includes(event.key))return;
    event.preventDefault();const widths=cols.map(col=>parseFloat(col.style.width));widths[index]+=event.key==='ArrowRight'?20:-20;apply(widths);save();
   });
  });
 });
}
function stockStatus(row,today) {
 const chips=[
  [row.expiry_date<today,'danger','Đã hết hạn'],
  [row.expiring,'warn','Sắp hết hạn'],
  [row.below_minimum,'info','Sắp hết hàng'],
  [row.quarantined,'danger','Cách ly']
 ];
 if(!chips.some(([visible])=>visible))chips.push([true,'done','Bán được']);
 return chips.filter(([visible])=>visible).map(([,tone,label])=>{
  return `<span class="queue-chip queue-chip-${tone}">${label}</span>`;
 }).join('');
}
function stockLotRows(lots,financial) {
 const groups=new Map();
 for(const lot of lots){
  if(!groups.has(lot.medicine_id))groups.set(lot.medicine_id,[]);
  groups.get(lot.medicine_id).push(lot);
 }
 const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Ho_Chi_Minh'}).format(new Date());
 return [...groups.values()].flatMap(group=>group.map((row,index)=>{
  return `<tr data-stock-lot="${row.id}" data-medicine-id="${row.medicine_id}"${index===0?' class="stock-group-start"':''}>`+
   stockCell(row.name)+stockCell(row.lot_number)+stockCell(showDay(row.expiry_date),'c')+
   stockCell(row.quantity+' '+row.base_unit,'r')+(financial?stockCell(stockMoney(row.unit_cost),'r'):'')+
   stockCell(stockMoney(row.sale_price),'r')+(financial?stockCell(stockMoney(row.inventory_value),'r'):'')+
   `<td class="c"><div class="stock-lot-chips">${stockStatus(row,today)}</div></td></tr>`;
 }));
}
async function stockPanel(stockList,meds) {
 const financial=stockMoneyAllowed(),write=cap('pharmacy');
 const [summary,report,receipts,issues]=await Promise.all([api('/stock/summary'),api('/reports/stock'+stockState.query),api('/stock/documents/receipts'),api('/stock/documents/issues')]);
 const visibleRows=stockList.filter(x=>(ui.controlled_drugs||!x.controlled)&&(!stockState.filter||x[stockState.filter==='expiring'?'expiring':'below_minimum']));
 const columns=[['Thuốc',225],['Số lô',105],['Hạn dùng',120,'c'],['Tồn',110,'r']];
 if(financial)columns.push(['Giá nhập',110,'r']);
 columns.push(['Giá bán',110,'r']);
 if(financial)columns.push(['Giá trị tồn',130,'r']);
 columns.push(['Trạng thái',170,'c']);
 const rows=stockLotRows(visibleRows,financial);
 const cards=[];
 if(financial)cards.push(['Giá trị tồn kho',summary.inventory_value==null?'chưa có giá':reportMoney(summary.inventory_value),summary.unknown_cost_lots?summary.unknown_cost_lots+' lô chưa có giá':'theo giá nhập',stockMoney(summary.inventory_value)]);
 cards.push(['Lô sắp hết hạn',summary.expiring_lots,'trong 60 ngày'],['Dưới tồn tối thiểu',summary.below_minimum,'mặt hàng']);
 if(financial)cards.push(['Lãi gộp tháng '+new Intl.DateTimeFormat('vi-VN',{month:'numeric',timeZone:'Asia/Ho_Chi_Minh'}).format(new Date()),summary.gross_profit==null?'chưa có giá':reportMoney(summary.gross_profit),'doanh thu thuốc − giá vốn',stockMoney(summary.gross_profit)]);
 const statsHtml=`<div class="s2b-stats">${cards.map(([label,value,hint,full=value])=>`<div><span>${label}</span><b title="${esc(full)}">${value}</b><i>${esc(hint)}</i></div>`).join('')}</div>`;
 const inventory=card(stockTable('lots-'+financial,columns,rows,{
  stockLotLayout:true,emptyLabel:stockState.filter?'Không có lô phù hợp. Bấm Bỏ lọc để xem tất cả.':'Chưa có lô thuốc trong kho. Xem phiếu nhập kho hoặc thêm lô khi có quyền.'
 })+`<div class="multi-actions">${btn('Lọc: sắp hết hạn','s2b-filter','data-value="expiring"')}${btn('Lọc: dưới tồn tối thiểu','s2b-filter','data-value="below_minimum"')}${stockState.filter?btn('Bỏ lọc','s2b-filter','data-value=""'):''}${btn('Xuất Excel','s2b-export-stock')}</div>`,'Tồn kho theo lô · có giá nhập, giá bán');
 const plain=meds.filter(m=>!m.controlled),options=plain.map(m=>[m.id,m.name]);
 const printButtons=(kind,list)=>list.length?`<div class="s2b-documents"><label>Phiếu đã lưu (không sửa)<select data-s2b-document="${kind}">${list.map(row=>`<option value="${row.id}" ${stockState[kind==='receipts'?'receipt':'issue']===row.id?'selected':''}>${esc(row.document_no)} · ${showDay(row.created_at)}</option>`).join('')}</select></label>${btn(kind==='receipts'?'In phiếu nhập kho':'In phiếu xuất kho','s2b-print-document',`data-kind="${kind}"`)}</div>`:'<p class="hint">Lưu phiếu để in.</p>';
 const receipt=`<section class="card r5-stock-form s2b-form" id="r5-receipt"><h2>${step('+','Nhập lô mới (phiếu nhập kho)')}</h2>${write?`<form data-form="stock-receipt" class="fields">${field('Nhà cung cấp','supplier')}${field('Số hóa đơn','invoice_no')}${dateField('Ngày hóa đơn','invoice_date')}${selectField('Mặt hàng','medicine_id',options)}${field('Số lô','lot_number','text','LO-001',true)}${dateField('Hạn sử dụng','expiry_date',true)}${field('Số lượng (đơn vị cơ sở)','quantity','number','',true)}${financial?field('Giá nhập / đơn vị cơ sở (trước VAT)','unit_cost','number')+field('VAT (%)','vat_rate','number')+'<div class="field"><label>Thành tiền (gồm VAT)</label><output data-s2b-total>chưa có giá</output></div>':''}<div class="wide"><button class="btn">Lưu phiếu nhập</button></div></form>`:''}${printButtons('receipts',receipts)}</section>`;
 const expired=stockList.filter(l=>!l.controlled&&!l.quarantined&&l.quantity>0&&l.expiry_date<new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Ho_Chi_Minh'}));
 const issue=`<section class="card r5-stock-form s2b-form" id="r5-issue"><h2>Xuất kho</h2>${write?`<form data-form="stock-issue" class="fields">${selectField('Mặt hàng','medicine_id',options)}${field('Số lượng (đơn vị cơ sở)','quantity','number','',true)}${selectField('Loại xuất','reason',[['internal','Sử dụng nội bộ'],['supplier_return','Trả nhà cung cấp'],['expired_disposal','Hủy hết hạn']])}${field('Lý do xuất kho','purpose','text','Sử dụng nội bộ',true)}${field('Người nhận','recipient','text','',true)}${selectField('Lô hủy hết hạn (chỉ dùng khi hủy)','lot_id',[['','Chọn lô đã hết hạn'],...expired.map(l=>[l.id,l.name+' · '+l.lot_number])])}<div class="wide"><button class="btn">Lưu phiếu xuất</button></div></form>`:''}${printButtons('issues',issues)}</section>`;
 const reportCols=[['Thuốc',290],['Tồn đầu',130,'r'],['Nhập',130,'r'],['Xuất',130,'r'],['Tồn cuối',130,'r']];
 if(financial)reportCols.push(['Giá vốn bán',190,'r'],['Xuất nội bộ',190,'r'],['Trả NCC',190,'r'],['Hủy hết hạn',190,'r']);
 reportCols.push(['Trả lại (giảm doanh thu)',240,'r'],['Doanh thu thuần',190,'r']);
 if(financial)reportCols.push(['Lãi gộp',190,'r']);
 const reportMoneyFields=[
  ...(financial?['cogs_sold','cost_internal','cost_supplier_return','cost_expired']:[]),
  'returns_revenue','revenue',...(financial?['gross_profit']:[])
 ];
 const reportRows=report.rows.map(row=>{
  const quantities=['opening','received','issued','closing'].map(key=>stockCell(row[key],'r'));
  const amounts=reportMoneyFields.map(key=>`<td class="r">${reportMoney(row[key],'chưa có giá')}</td>`);
  return '<tr>'+stockCell(row.name)+quantities.join('')+amounts.join('')+'</tr>';
 });
 const reporting=`<section class="card s2b-form" id="r5-report"><h2>Báo cáo xuất nhập tồn · ${showDay(report.date_from)}–${showDay(report.date_to)}</h2><form data-form="s2b-period" class="fields">${selectField('Chọn kỳ','period',[['month','Tháng'],['quarter','Quý'],['range','Từ ngày–đến ngày']])}${field('Tháng (yyyy-mm)','month','month')}${selectField('Quý','quarter',[[1,'Quý I'],[2,'Quý II'],[3,'Quý III'],[4,'Quý IV']])}${field('Năm','year','number','yyyy')}${dateField('Từ ngày','date_from')}${dateField('Đến ngày','date_to')}<div class="wide"><button class="btn">Xem báo cáo</button></div></form>${stockTable('report-'+financial,reportCols,reportRows,{stockLayout:true,emptyLabel:'Không có dữ liệu xuất nhập tồn. Chọn kỳ khác rồi bấm Xem báo cáo.'})}<div class="multi-actions">${btn('In báo cáo','s2b-report-export','data-format="pdf"')}${btn('Xuất Excel','s2b-report-export','data-format="xlsx"')}</div><p class="notice">Giá nhập, giá vốn, giá trị tồn và lãi chỉ dành cho Quản trị / Chủ kho thuốc. Lô chưa biết giá không được tính bằng 0.</p></section>`;
 const unknown=stockList.filter(l=>l.unit_cost===null);
 const legacy=financial&&unknown.length?`<section class="card s2b-form"><h2>Bổ sung giá lô cũ · chưa có giá</h2><form data-form="s2b-legacy-cost" class="fields">${selectField('Lô cũ','lot_id',unknown.map(l=>[l.id,l.name+' · '+l.lot_number]))}${field('Giá nhập / đơn vị cơ sở','unit_cost','number','',true)}${field('Căn cứ bổ sung giá','reason','text','',true)}<div class="wide"><button class="btn">Bổ sung giá và ghi nhật ký</button><p class="hint">Giá vốn của giao dịch đã lưu được giữ nguyên.</p></div></form></section>`:'';
 const minimum=financial?`<form data-form="s2b-minimum" class="fields">${selectField('Đặt tồn tối thiểu cho thuốc','medicine_id',meds.map(m=>[m.id,m.name]))}${field('Tồn tối thiểu (trống = không cảnh báo)','min_stock','number')}<div class="wide"><button class="ghost">Lưu tồn tối thiểu</button></div></form>`:'';
 const medicine=`<section class="card r5-stock-form s2b-form" id="r5-medicine"><h2>Thêm thuốc/vật tư</h2>${write?`<form data-form="medicine" class="fields">${field('Thêm thuốc/vật tư mới','name','text','',true)}${field('Đơn vị cơ sở','base_unit','text','viên / cái',true)}${financial?field('Tồn tối thiểu (trống = không cảnh báo)','min_stock','number'):''}<div class="wide"><button class="ghost">Thêm vào danh mục</button></div></form>`:''}${minimum}</section>`;
 return `${statsHtml}<div class="r5-stock-layout s2b-layout">${inventory}${receipt}${issue}${reporting}${medicine}${legacy}</div>`;
}
function bindStock(root) {
 bindStockTables(root);
 const periodForm=root.querySelector('[data-form=s2b-period]'),query=new URLSearchParams(stockState.query);
 if(periodForm){
  periodForm.elements.namedItem('period').value=query.has('date_from')?'range':query.has('quarter')?'quarter':'month';
  for(const name of ['month','quarter','year','date_from','date_to']){
   if(query.has(name))periodForm.elements.namedItem(name).value=name.startsWith('date_')?showDay(query.get(name)):query.get(name);
  }
 }
 const receipt=root.querySelector('[data-form=stock-receipt]');
 if(receipt?.querySelector('[name=vat_rate]'))receipt.elements.namedItem('vat_rate').step='0.01';
 if(receipt?.querySelector('[name=unit_cost]'))receipt.addEventListener('input',()=>{
  const get=name=>receipt.elements.namedItem(name).value;
  const total=get('unit_cost')===''?null:Math.round(Number(get('quantity'))*Number(get('unit_cost'))*(1+Number(get('vat_rate'))/100));
  receipt.querySelector('[data-s2b-total]').textContent=stockMoney(total);
 });
}
async function stockScreen() {
 const [rows,meds]=await Promise.all([api('/stock'),api('/medicines')]);
 return {html:`<div class="s2b-standalone">${await stockPanel(rows,meds)}</div>`,after(){bindStock($('workspace'));}};
}
async function stockDownload(path,filename) {
 const response=await connectedFetch('/api'+path,{headers:authHeader()});
 if(response.status===401){auth=null;sessionStorage.removeItem('md_token');renderLogin();throw new Error('Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại');}
 if(!response.ok){const data=await readConnected(response,'GET','json',null);throw new Error(data?.detail||'Không xuất được phiếu kho');}
 const url=URL.createObjectURL(await readConnected(response,'GET','blob')),a=document.createElement('a');
 a.href=url;a.download=filename;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);
}

// ---------- Nhà thuốc: đơn chờ cấp → cấp → in ----------
async function pharmacyScreen(){
 const offset=sel.rxOffset||0;
 const [rxs,disp,stockList,meds]=await Promise.all([api('/prescriptions?status=draft&limit=101&offset='+offset),api('/dispensations'),api('/stock'),api('/medicines')]);
 if(!rxs.length&&offset){sel.rxOffset=Math.max(0,offset-100);return pharmacyScreen()}
 const waiting=rxs.slice(0,100);
 const pager=`<div class="toolbar-actions"><span>Trang ${1+offset/100}</span>${offset?btn('Trang trước','rx-page',`data-id="${Math.max(0,offset-100)}"`):''}${rxs.length>100?btn('Trang sau','rx-page',`data-id="${offset+100}"`):''}</div>`;
 if(!waiting.some(x=>x.id===sel.pharmacyRx))sel.pharmacyRx=waiting[0]?.id??null;
 const selected=waiting.find(x=>x.id===sel.pharmacyRx);
 const allergyText=selected?.allergy_state==='co'?selected.allergy_text:'';
 const allergy=selected?.allergy_state==='co'
  ? `<div class="pharmacy-allergy" role="note">${allergyIcon}<b>DỊ ỨNG:</b> ${esc(allergyText)}</div>`
  : queueAllergy(selected?.allergy_state,selected?.allergy_text,true);
 const rxDetail=selected?`<section class="card r5-rx-detail" id="r5-rx-detail" data-queue-detail="${selected.id}">${queueBack}<h2>${step(1,'Cấp thuốc · '+selected.patient_name)}</h2>${allergy}<p class="r5-patient-meta">${esc(selected.patient_code)} · đơn #${selected.id} · lượt #${selected.visit_id}</p>${t(selected.items.length?selected.items.map(x=>`<tr><td><b>${esc(x.name)}</b><div class="muted">${esc(x.directions)}</div></td><td><b>${esc(x.quantity)} ${esc(x.base_unit)}</b></td></tr>`):[`<tr><td colspan="2">${esc(selected.drug_lines).replace(/\n/g,'<br>')}</td></tr>`],['Thuốc','Kê (đơn vị cơ sở)'])}${selected.instructions?`<p>${esc(selected.instructions)}</p>`:''}<p class="hint">Khi cấp, hệ thống chọn lô còn hạn gần nhất trước (FEFO).</p><div class="multi-actions r5-rx-actions">${btn('Hủy đơn','cancel-rx',`data-id="${selected.id}"`,'ghost smallbtn')}${formButtons('rx',selected.id)}${btn('Cấp thuốc','dispense',`data-id="${selected.id}" data-patient="${esc(selected.patient_name)}" data-allergies="${esc(allergyText)}"`,'btn smallbtn')}</div></section>`:'';
 let returnHtml='';
 if(sel.dispense&&disp.some(d=>d.id===sel.dispense)){const items=await api('/dispensations/'+sel.dispense+'/items');const left=items.filter(i=>i.quantity>i.returned);
  returnHtml=card(t(items.map(i=>`<tr><td>${esc(i.name)}</td><td>${esc(i.lot_number)}</td><td>${i.quantity}</td><td>${i.returned}</td></tr>`),['Thuốc','Lô','Đã cấp','Đã trả'])+
  (left.length?`<form data-form="return" class="fields">${hidden('dispensation_id',sel.dispense)}${selectField('Dòng thuốc trả','item_id',left.map(i=>[i.id,`${i.name}, lô ${i.lot_number}, còn ${i.quantity-i.returned}`]))}${field('Số lượng trả (đơn vị cơ sở)','quantity','number','',true)}${field('Lý do trả','reason','text','',true)}<div class="wide"><button class="btn">Gửi phiếu trả chờ quản lý duyệt</button><p class="hint">Thuốc trả vào lô cách ly, không tự hoàn tiền.</p></div></form>`:'<p class="hint">Đã trả hết.</p>'),`Trả thuốc — phiếu cấp #${sel.dispense}`)}
 const recent=disp.slice(0,15);
 const visibleStock=stockList.filter(x=>ui.controlled_drugs||!x.controlled);
 const today=new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Ho_Chi_Minh'});
 const soon=x=>{
  return x.expiring;
 };
 const stockHtml=await stockPanel(stockList,meds);
 let controlled='';
 if(ui.controlled_drugs&&cap('controlled_pharmacy')){const cm=meds.filter(m=>m.controlled);const ledger=await api('/controlled-ledger');
  controlled=details('Thuốc kiểm soát đặc biệt',`<form data-form="controlled-receipt" class="fields">${selectField('Thuốc kiểm soát','medicine_id',cm.map(m=>[m.id,m.name]))}${field('Số lô','lot_number','text','',true)}${dateField('Hạn dùng','expiry_date')}${field('Số lượng cơ sở','quantity','number','',true)}${field('Tham chiếu sổ','register_ref','text','',true)}${field('Lý do nhập','reason','text','',true)}<div class="wide"><button class="btn">Đề nghị nhập (quản lý duyệt)</button></div></form>`+t(ledger.map(l=>`<tr><td>${l.id}</td><td>${esc(l.event)}</td><td>${l.quantity}</td><td>${esc(l.register_ref)}</td><td>${showDay(l.created_at)}</td></tr>`),['Dòng sổ','Nghiệp vụ','Số lượng','Tham chiếu','Thời gian']))}
 const search=`<input class="r5-search" type="search" data-r5-search placeholder="Tìm người bệnh, số đơn" aria-label="Tìm người bệnh, số đơn trên trang này" value="${esc(sel.rxQuery||'')}">`;
 const dispensedToday=disp.filter(x=>new Date(x.dispensed_at).toLocaleDateString('en-CA',{timeZone:'Asia/Ho_Chi_Minh'})===today).length;
 const top=`<div class="r5-top" data-queue-list><div class="r5-hero-wrap">${r5Hero('Nhà thuốc','Cấp thuốc theo đơn · xuất theo hạn dùng gần nhất trước (FEFO).',`<span class="r5-mobile-summary">${waiting.length} đơn trên trang · ${visibleStock.filter(soon).length} lô sắp hết hạn</span>`)}${search}</div><div>${r2Stats([['waiting','Đơn chờ cấp (trang này)',waiting.length],['dispensed','Đã cấp hôm nay',disp.length>=100?'≥ '+dispensedToday:dispensedToday],['expiring','Lô sắp hết hạn',visibleStock.filter(soon).length]])}<p class="r5-stat-note">Lô sắp hết hạn trong 60 ngày</p></div></div>`;
 const nav=`<nav class="r4-tabs r5-tabs" aria-label="Công việc nhà thuốc" data-queue-list>${[['r5-dispensing','Cấp thuốc'],['r5-recent','Đã cấp gần đây'],['r5-stock','Kho thuốc'],['r5-receipt','Nhập lô'],['r5-issue','Xuất kho'],['r5-report','Báo cáo xuất nhập tồn'],['r5-medicine','Thêm thuốc/vật tư']].map(([target,label])=>`<button type="button" data-r5-jump="${target}" aria-pressed="${(sel.rxSection||'r5-dispensing')===target}">${label}</button>`).join('')}</nav>`;
 return {html:`<div class="r5-pharmacy">${top}${nav}<div class="r5-dispensing" id="r5-dispensing"><aside class="card r5-rx-queue" data-queue-list><h2>Đơn chờ cấp</h2>${r4Queue(waiting.map((x,i)=>({id:x.id,number:offset+i+1,name:x.patient_name,sub:x.patient_code+' · đơn #'+x.id+' · '+(x.items.length?x.items.length+' thuốc':'đơn văn bản'),status:x.status,allergyState:x.allergy_state,allergyText:x.allergy_text})),'pharmacy-rx',sel.pharmacyRx)}<div data-r5-no-match hidden>${queueEmpty(sel.rxQuery)}</div>${pager}</aside><div><div data-r5-choose-rx hidden>${empty('Chọn một đơn trong kết quả tìm kiếm')}</div>${rxDetail}</div></div><div id="r5-recent" data-queue-list>`+
  card(t(recent.map(d=>`<tr><td>#${d.id}</td><td>${esc(d.patient_name)}<div class="muted">${showDay(d.dispensed_at)}</div></td><td><div class="multi-actions">${formButtons('rx',d.prescription_id)}${btn(sel.dispense===d.id?'Đang mở':'Trả thuốc','pick',`data-kind="dispense" data-id="${d.id}"`)}</div></td></tr>`),['Phiếu cấp','Bệnh nhân','In / trả']),'Đã cấp gần đây')+returnHtml+
  `</div><details class="r5-stock" id="r5-stock" data-queue-list ${sel.rxSection?.startsWith('r5-')&&!['r5-dispensing','r5-recent'].includes(sel.rxSection)?'open':''}><summary>Kho thuốc</summary>${stockHtml}</details>${controlled?`<div data-queue-list>${controlled}</div>`:''}</div>`,
  after(){
   const root=document.querySelector('.r5-pharmacy'),input=root.querySelector('[data-r5-search]');
   bindStock(root);
   if(disp.length>=100)root.querySelector('[data-r2-stat=dispensed]').title='Đếm trong 100 phiếu gần nhất';
   const filter=()=>{
    sel.rxQuery=input.value;const q=r5SearchText(input.value.trim());let shown=0;
    root.querySelectorAll('[data-kind=pharmacy-rx]').forEach(button=>{
     const rx=waiting.find(x=>x.id===Number(button.dataset.id));
     button.hidden=!r5SearchText(rx.patient_name+' '+rx.patient_code+' '+rx.id).includes(q);if(!button.hidden)shown++;
    });
    const noMatch=root.querySelector('[data-r5-no-match]');
    noMatch.hidden=!q||shown>0;
    noMatch.querySelector('h3').textContent=`Không tìm thấy “${input.value.trim()}”. Kiểm tra lại dấu hoặc tìm theo mã`;
    const blank=root.querySelector('.r5-rx-queue > .r4-state-empty');
    if(blank)blank.hidden=Boolean(q);
    const chosen=root.querySelector('[data-kind=pharmacy-rx][aria-pressed=true]'),detail=root.querySelector('#r5-rx-detail');
    const hiddenSelection=!!chosen&&chosen.hidden;
    if(detail){detail.hidden=hiddenSelection;detail.querySelectorAll('button').forEach(button=>button.disabled=hiddenSelection);}
    root.querySelector('[data-r5-choose-rx]').hidden=!hiddenSelection;
    presentQueue('pharmacy');
   };
   input.addEventListener('input',filter);filter();
   root.querySelectorAll('[data-r5-jump]').forEach(button=>button.onclick=()=>{
    sel.rxSection=button.dataset.r5Jump;
    root.querySelectorAll('[data-r5-jump]').forEach(b=>b.setAttribute('aria-pressed',b===button));
    const target=$(button.dataset.r5Jump);if(target.closest('details'))target.closest('details').open=true;
    const tabHeight=root.querySelector('.r5-tabs').getBoundingClientRect().height;
    window.scrollTo({top:window.scrollY+target.getBoundingClientRect().top-stickyOffset()-tabHeight-12});
   });
  }}
}

// ---------- Thu ngân: lượt còn nợ → thu → in phiếu thu ----------
function manualChargeForms(lines){
 return lines.filter(x=>x.price_at_collection&&!x.void_reason).map(x=>{
  const initial=x.amount===null;
  const body=`<p><b>${esc(x.label)}</b> · ${money(x.amount)}${x.description?' · '+esc(x.description):''}</p><form data-form="${initial?'manual-price':'manual-price-change'}" class="fields">${hidden('charge_id',x.id)}${field('Số tiền (đồng, số nguyên > 0)','amount','number','',true)}${field('Nội dung dịch vụ cụ thể','description','text','Ví dụ: tên thủ thuật cụ thể',true)}${initial?'':field('Lý do đề nghị sửa giá','reason','text','Tối thiểu 8 ký tự',true)}<div class="wide"><button class="btn">${initial?'Nhập giá khoản này':'Gửi đề nghị sửa giá'}</button></div></form>`;
  return initial?card(body,'CHƯA CÓ GIÁ — nhập trước khi thu đủ'):details('Đề nghị sửa giá: '+x.label,body);
 }).join('');
}
// Nút in theo LOẠI ĐÃ LƯU lúc thu; máy chủ cũng chỉ in theo loại đã lưu.
const RECEIPT_LABEL={provisional:'In phiếu thu tạm (PDF)',advance:'In phiếu ứng trước (PDF)',regular:'In phiếu thu (PDF)'};
const PAYMENT_KIND={provisional:'Thu tạm',advance:'Ứng trước',regular:'Thu thường'};
function receiptButton(x,small=false){return btn(RECEIPT_LABEL[x.kind]||RECEIPT_LABEL.regular,'export-receipt',`data-id="${x.id}"`,small?'ghost smallbtn':'btn smallbtn')}
const CAP={total:5000000,multiple:3};
// Thu tạm cộng dồn của lượt vượt 5.000.000 đ hoặc 3 lần tổng khoản đã có giá thì phải xác nhận trong trang.
function capCheck(form){if(!form||form.dataset.unpriced!=='1')return false;const amount=Number(form.querySelector('[name="amount"]').value)||0;
 const total=Number(form.dataset.before)+amount,priced=Number(form.dataset.priced),over=form.dataset.forceCap==='1'||total>CAP.total||total>CAP.multiple*priced;
 const box=form.querySelector('[data-cap-confirm]');box.classList.toggle('hidden',!over);if(!over)box.querySelector('[name="confirm_over_limit"]').checked=false;
 box.querySelector('[data-cap-text]').textContent=`Tổng thu tạm của lượt sẽ là ${money(total)}, vượt trần (5.000.000 đ hoặc 3 lần ${money(priced)} đã có giá). `;return over}
const cashierReadOnly=window.matchMedia('(max-width: 480px)');
const cashierUncertain=new Map();
let cashierNotice=null;

function r5PaymentChange(form) {
 const box=form.querySelector('[data-r5-cash]'),given=box.querySelector('input'),amount=form.querySelector('[name=amount]');
 box.hidden=form.querySelector('[name=method]:checked')?.value!=='cash';given.disabled=box.hidden;
 const delta=Number(given.value)-Number(amount.value);
 box.querySelector('output').textContent=given.value===''||amount.value===''?'—':delta<0?'Thiếu '+money(-delta):money(delta);
 const short=!box.hidden&&given.value!==''&&delta<0;
 box.querySelector('[data-r5-cash-short]').hidden=!short;
 const button=form.querySelector('button[type=submit]');
 if(!saves.has(form)){
  button.textContent=box.hidden?'Ghi nhận chuyển khoản':form.dataset.unpriced==='1'?'Thu tạm một phần':'Thu tiền';
 }
 button.disabled=short||saves.has(form);
 return short;
}

function cashierStatus(state,hasCounterCharges,pending) {
 const {clinical_status:clinical,billing:bill,cashier}=state;
 const approval=pending?queueStatus('pending_review'):'';
 if(clinical==='cancelled')return queueStatus(clinical)+approval;
 let payment;
 if(cashier.ksk_package&&!hasCounterCharges)payment='<span class="queue-chip queue-chip-info">Không thu tại quầy</span>';
 else if(bill.paid>0&&(bill.unpriced_count||bill.due>0)){
  const due=bill.due===null?money(bill.known_due)+' đã biết':money(bill.due);
  payment='<span class="queue-chip queue-chip-info">Thu một phần · Còn phải thu '+esc(due)+'</span>';
 }else payment=queueStatus(bill.due===0?'paid':'unpaid');
 return queueStatus(clinical)+payment+approval;
}

function cashierBill(lines,bill,kskPackage) {
 const rows=lines.map(x=>{
  const label=[x.label,x.description,x.void_reason&&'Đã hủy – '+x.void_reason].filter(Boolean).join(' · ');
  return '<tr>'+stockCell(label)+stockCell(money(x.amount),'r')+'</tr>';
 });
 if(kskPackage)rows.unshift('<tr class="cashier-package">'+stockCell('Gói KSK · '+kskPackage)+stockCell('0 ₫','r')+'</tr>');
 const totals=[['Phải thu',bill.charged,'charged'],['Đã thu',bill.paid,'paid'],['Còn phải thu',bill.due,'due']];
 if(bill.refund_due)totals.push(['Cần hoàn',bill.refund_due,'refund_due']);
 const summary=totals.map(([label,amount,key])=>`<div><dt>${label}</dt><dd data-cashier-total="${key}">${money(amount)}</dd></div>`).join('');
 return stockTable('cashier-charges',[['Khoản thu',160],['Số tiền',155,'r']],rows,{emptyLabel:'Chưa có khoản thu',showHint:false})+
  (kskPackage?'<p class="cashier-ksk-note">Tiền gói do doanh nghiệp chuyển khoản; Quản lý ghi nhận ở màn quyết toán hợp đồng</p>':'')+
  '<dl class="cashier-totals">'+summary+'</dl>';
}

function cashierReceiptHistory(receipts) {
 const rows=receipts.map(x=>{
  const stamp=showDay(x.created_at),label=`Phiếu #${x.id} · ${PAYMENT_KIND[x.kind]||''}`;
  return `<tr><td class="c cashier-receipt" title="${esc(stamp+' · '+label)}"><div>${esc(stamp)}</div>
   <div class="muted">${esc(label)}</div>${receiptButton(x,true)}</td>
   ${stockCell(money(x.amount),'r')}${stockCell(vi(x.method))}${stockCell(x.cashier_name)}</tr>`;
 });
 return stockTable('cashier-receipts',[['Giờ và phiếu thu',225,'c'],['Số tiền',130,'r'],['Hình thức',135],['Người thu',180]],rows,
  {emptyLabel:'Chưa có lần thu trước',showHint:false});
}

function cashierReceiptMessage(receipt) {
 return 'Phiếu thu #'+receipt.id+' · Giờ thu '+showDay(receipt.created_at)+' · Người thu '+receipt.cashier_name;
}

function cashierPaymentForm(vid,unpriced,priced,provisionalBefore) {
 return `<form data-form="payment" class="cashier-payment" data-unpriced="${unpriced?'1':'0'}" data-priced="${priced}" data-before="${provisionalBefore}">${hidden('visit_id',vid)}
  <div class="fields cashier-fields">
   ${field(unpriced?'Số tiền thu tạm (VNĐ)':'Số tiền thu (VNĐ)','amount','number','',true)}
   <fieldset class="r4-method"><legend>Hình thức</legend>
    <label><input type="radio" name="method" value="cash" checked required><span>Tiền mặt</span></label>
    <label title="Chuyển khoản đã đối chiếu"><input type="radio" name="method" value="transfer" required><span>Chuyển khoản</span></label>
   </fieldset>
   <div class="r5-cash-change wide" data-r5-cash>
    <label for="r5-cash-given">Khách đưa<input id="r5-cash-given" type="number" min="0" step="1" inputmode="numeric"></label>
    <span>Trả lại<output for="r5-cash-given amount" aria-live="polite">—</output></span>
    <p class="hint" data-r5-cash-short role="status" hidden>Khách đưa chưa đủ</p>
   </div>
   ${field('Mã giao dịch (nếu chuyển khoản)','external_ref')}
   ${unpriced?'<p class="hint wide">Còn khoản CHƯA CÓ GIÁ: chỉ thu tạm; chưa thể xác định tổng tiền hoặc hết nợ.</p>':''}
   <div class="approve-box hidden wide" data-cap-confirm><span data-cap-text></span>
    <label class="check"><input type="checkbox" name="confirm_over_limit" value="1"> <b>Tôi xác nhận thu tạm vượt trần cho lượt này</b></label>
   </div>
  </div>
  <div class="cashier-dock"><button type="submit" class="btn">${unpriced?'Thu tạm một phần':'Thu tiền'}</button></div>
 </form>`;
}

async function cashierSettlement(vid) {
 const pending=cashierUncertain.get(vid);
 const query=pending?'?receipt_key='+encodeURIComponent(pending.key):'';
 return api('/visits/'+vid+'/settlement'+query);
}

function cashierOwingRows(owing,pending) {
 const query=sel.cashQuery||'',search=r5SearchText(query.trim());
 const filtered=search?owing.filter(d=>r5SearchText(`${d.patient_name} ${d.patient_code} #${d.visit_id}`).includes(search)):owing;
 const pages=Math.max(1,Math.ceil(filtered.length/100));
 const page=Math.min(sel.cashPage||1,pages);
 sel.cashPage=page;
 const visible=filtered.slice((page-1)*100,page*100);
 const pager=`<div class="toolbar-actions"><span>Trang ${page}/${pages} · ${filtered.length} lượt</span>${page>1?btn('Trang trước','cash-page',`data-id="${page-1}"`):''}${page<pages?btn('Trang sau','cash-page',`data-id="${page+1}"`):''}</div>`;
 return r4Queue(visible.map((d,i)=>({
  id:d.visit_id,number:(page-1)*100+i+1,name:d.patient_name,
  status:d.needs_review?'needs_review':pending.has(d.visit_id)?'pending_review':d.unpriced_count?'unpriced':d.paid>0?'partial':'unpaid',
  sub:d.patient_code+' · lượt #'+d.visit_id,amount:d.needs_review?'CHƯA XÁC ĐỊNH':d.unpriced_count?'CHƯA CÓ GIÁ':money(d.charged-d.paid)
 })),'cash',sel.cashVisit,undefined,query)+pager;
}

async function cashierScreen(){
 const [dues,pays,adj,manualRequests,adjHistory,manualHistory]=await Promise.all([api('/dues'),api('/payments'),api('/adjustments'),manualPending(),api('/adjustments?history=true'),api('/manual-price-requests?limit=50')]);dueList=dues;
 const owing=dues.filter(d=>d.cashier_waiting);
 if(!dues.some(d=>d.visit_id===sel.cashVisit)&&sel.cashVisit!==sel.cashLookup&&
    sel.cashVisit!==cashierNotice?.vid&&!cashierUncertain.has(sel.cashVisit)){
  sel.cashVisit=owing[0]?.visit_id??dues.find(d=>d.financial_pending)?.visit_id??null;
 }
 const pending=new Set([...adj,...manualRequests].map(x=>x.visit_id));
 const bindSearch=()=>{
  const search=$('cashier-search');
  search.value=sel.cashQuery||'';
  search.addEventListener('input',()=>{
   sel.cashQuery=search.value;
   sel.cashPage=1;
   $('cashier-owing').innerHTML=cashierOwingRows(owing,pending);
  });
 };
 const head=`<aside class="r4-cash-waiting" data-queue-list><section class="card"><h1>Thu tiền</h1><p>${owing.length} lượt chờ thu</p>
  ${field('Tìm người bệnh chờ thu','cashier-search','search','Tên, mã người bệnh hoặc mã lượt')}<div id="cashier-owing">${cashierOwingRows(owing,pending)}</div>`+
  `<div class="toolbar-actions">${selectField('Chọn lượt khác','cash_choose',[['','— Chọn —'],...dues.map(d=>[d.visit_id,`#${d.visit_id} – ${d.patient_name} (${d.needs_review?'CHƯA XÁC ĐỊNH · Cần kiểm tra':d.unpriced_count?'CHƯA CÓ GIÁ':'còn '+money(d.charged-d.paid)})`])])}</div>
  <form class="cashier-lookup" data-form="cashier-lookup">${field('Mã lượt KSK','cash_ksk_visit','number','',true)}<button class="ghost" type="submit">Mở lượt</button></form>
  </section>${S2ESettlement.cashierQueue(dues,sel.cashVisit)}</aside>`;
 const payHistory=details('Lịch sử thu',t(pays.map(x=>`<tr><td>#${x.id}</td><td>${esc(x.patient_name)}<div class="muted">lượt #${x.visit_id} · ${showDay(x.created_at)}</div></td><td>${money(x.amount)}<div class="muted">${PAYMENT_KIND[x.kind]||''}</div></td><td>${esc(vi(x.method))}</td><td>${receiptButton(x,true)}</td></tr>`),['Mã thu','Bệnh nhân','Số tiền','Hình thức','']));
 const myRequests=details('Đề nghị giảm phí / hoàn tiền đang chờ',t(adj.map(x=>`<tr><td>#${x.id}</td><td>${esc(x.patient_name)}<div class="muted">lượt #${x.visit_id}</div></td><td>${esc(vi(x.kind))} — ${money(x.amount)}</td><td>${pill(x.status)}</td></tr>`),['Mã','Bệnh nhân','Loại','Trạng thái']))+
  details('Đề nghị sửa giá nhập tay đang chờ',t(manualRequests.map(x=>`<tr><td>#${x.id} · lượt #${x.visit_id}</td><td>${esc(x.description)}</td><td>${money(x.previous_amount)} → ${money(x.new_amount)}</td><td>${pill(x.status)}</td></tr>`),['Đề nghị','Nội dung','Giá','Trạng thái']));
 const requestHistory=details('Lịch sử đề nghị đã xử lý',t([...adjHistory,...manualHistory.filter(x=>x.status!=='pending')].map(x=>`<tr><td>#${x.id}</td><td>${esc(x.reason)}</td><td>${pill(x.status)}</td></tr>`),['Mã','Lý do','Trạng thái']));
 const histories=myRequests+requestHistory+payHistory;
 if(!sel.cashVisit)return {html:`<div class="r4-layout r4-cash">${head}<div data-queue-list>${histories}</div></div>`,after:bindSearch};
 const vid=sel.cashVisit;
 const selected=dues.find(d=>d.visit_id===vid);
 if(selected?.needs_review){
  const review=card(`<p>CHƯA XÁC ĐỊNH</p><p>${esc(selected.review_reason)}</p>`,'Cần kiểm tra');
  return {html:`<div class="r4-layout r4-cash">${head}<div><div data-queue-detail="${vid}">${queueBack}${review}</div><div data-queue-list>${histories}</div></div></div>`,after:bindSearch};
 }
 const [lines,state]=await Promise.all([api('/charges/'+vid),cashierSettlement(vid)]);
 const {billing:bill,cashier,clinical_status:clinical}=state;
 const unpriced=bill.unpriced_count>0,mine=cashier.receipts;
 const financiallyClosed=Boolean(state.financial_settlement);
 const noCounterCharge=Boolean(cashier.ksk_package)&&!lines.some(x=>!x.void_reason);
 const hasPaymentForm=!financiallyClosed&&!noCounterCharge&&(bill.due>0||unpriced)&&clinical!=='cancelled';
 const recovering=cashierUncertain.get(vid);
 const reconciled=mine.find(x=>x.matches_request);
 if(reconciled){
  actionKeys.delete(recovering.fingerprint);
  cashierUncertain.delete(vid);
  cashierNotice={vid,id:reconciled.id};
 }
 const saved=vid===cashierNotice?.vid&&mine.find(x=>x.id===cashierNotice.id);
 const feedback=saved?`<p class="cashier-feedback" role="status" tabindex="-1" data-kind="${esc(saved.kind)}">Đã ghi nhận · ${esc(cashierReceiptMessage(saved))}</p>`:
  recovering?'<p class="ui6-error cashier-feedback" role="alert" tabindex="-1">Chưa rõ đã thu chưa — kiểm tra lại. Chưa thấy phiếu khớp với lần gửi. Kiểm tra các lần thu trước khi bấm thu lại.</p>':'';
 const priced=lines.reduce((s,x)=>s+(x.amount==null?0:Number(x.amount)),0);
 const provisionalBefore=mine.filter(x=>x.kind==='provisional').reduce((s,x)=>s+Number(x.amount),0);
 const payment=hasPaymentForm?cashierPaymentForm(vid,unpriced,priced,provisionalBefore):'';
 const advance=ui.advance_payment&&!noCounterCharge&&!unpriced&&OPEN({status:clinical})?details('Nhận tiền ứng trước',`<form data-form="advance" class="fields">${hidden('visit_id',vid)}${field('Số tiền ứng trước','amount','number','',true)}${selectField('Hình thức','method',[['cash','Tiền mặt'],['transfer','Chuyển khoản']])}<div class="wide"><button class="btn">Nhận ứng trước</button></div></form>`):'';
 const adjust=card(`<form data-form="adjustment" class="fields" data-patient="${esc(cashier.patient_name)}" data-visit="${vid}">${hidden('visit_id',vid)}<div class="wide adjust-for">Cho bệnh nhân <b>${esc(cashier.patient_name)}</b> · lượt <b>#${vid}</b></div>${selectField('Loại đề nghị','kind',[['discount','Giảm phí'],['refund','Hoàn phần trả thừa']])}${field('Số tiền (VNĐ)','amount','number','',true)}${selectField('Phiếu thu cần hoàn (chỉ khi hoàn tiền)','payment_id',[['','Không áp dụng'],...mine.map(x=>[x.id,`#${x.id}: ${money(x.amount)}`])])}${field('Lý do','reason','text','Tối thiểu 5 ký tự',true)}<div class="approve-box hidden wide" data-adjust-confirm></div><div class="wide"><button class="btn">Xem lại đề nghị</button></div></form>`,'Đề nghị giảm phí / hoàn tiền cho lượt này');
 const hero=`<section class="r4-cash-hero"><span class="r4-name" title="${esc(cashier.patient_name)}">${esc(cashier.patient_name)} · Lượt #${vid} · Mã NB ${esc(cashier.patient_code)}</span>
  <div class="cashier-chips">${cashierStatus(state,!noCounterCharge,pending.has(vid))}</div>
  <span>Cần thu${unpriced?' (chưa đủ giá)':''}</span><h1>${money(bill.due)}</h1></section>`;
 const desktop=!cashierReadOnly.matches;
 const writeOptions=financiallyClosed?'':manualChargeForms(lines)+advance+adjust;
 const noPayment=noCounterCharge?'Lượt này không có khoản thu tại quầy':!hasPaymentForm&&!financiallyClosed?'Lượt này không còn khoản phải thu.':'';
 const detail=queueBack+hero+feedback+'<p class="cashier-mobile">Mở trên máy tính để thu tiền</p>'+
  card(cashierBill(lines,bill,cashier.ksk_package),'Bảng khoản thu')+
  card(cashierReceiptHistory(mine),'Các lần thu trước')+(noPayment?`<p class="cashier-no-payment">${esc(noPayment)}</p>`:'')+
  (desktop?`${payment}<div class="cashier-writes">${writeOptions}${S2ESettlement.actions(vid,state,cashier.patient_name)}</div>`:'');
 return {html:`<div class="r4-layout r4-cash${desktop?'':' cashier-mobile-render'}">${head}<div><div class="r4-cash-record" data-queue-detail="${vid}" data-patient="${esc(cashier.patient_name)}">${detail}</div><div data-queue-list>${histories}</div></div></div>`,
  after(){
   bindSearch();
   bindStockTables($('workspace').querySelector('.r4-cash-record'));
   const form=document.querySelector('[data-form=payment]');
   if(form){
    const previous=cashierUncertain.get(vid)?.body;
    form.elements.amount.value=previous?.amount??(unpriced?'':bill.due);
    if(previous&&!previous.prepayment){
     form.elements.method.value=previous.method;
     form.elements.external_ref.value=previous.external_ref||'';
     form.elements.confirm_over_limit.checked=previous.confirm_over_limit;
    }
    form.addEventListener('input',()=>r5PaymentChange(form));
    form.addEventListener('change',()=>r5PaymentChange(form));
    r5PaymentChange(form);
   }
  }};
}

cashierReadOnly.addEventListener('change',()=>{
 if(!cashierReadOnly.matches&&active==='cashier'&&document.querySelector('.cashier-mobile-render'))void render();
});

const managementPages=new Set(['manager','admin','price-management','prices','password','settings','m6-admin','m5-admin']);
function managementHeading(title,description='') {
 const box=document.createElement('div');
 box.className='management-heading';
 box.innerHTML=`<h1>${esc(title)}</h1>${description?`<p>${esc(description)}</p>`:''}`;
 return box;
}
function r6Present(page) {
 if(!managementPages.has(page))return;
 const root=$('workspace');root.classList.add('r6-screen');root.dataset.r6Page=page;
 root.querySelectorAll('.tabs').forEach(tabs=>tabs.classList.add('r4-tabs'));
 const group=(className,nodes)=>{
  const box=document.createElement('div');box.className=className;
  for(const node of nodes)if(node)box.append(node);
  return box;
 };
 if(page==='manager'&&sel.mgrTab==='approve'){
  const cards=[...root.querySelectorAll(':scope>.card')];
  for(const c of cards){
   const table=c.querySelector('table');if(!table)continue;
   const list=document.createElement('div');list.className='r6-approval-list';
   for(const row of table.tBodies[0].rows){
    if(!row.querySelector('button')){list.append(...row.firstElementChild.childNodes);continue;}
    const item=document.createElement('article');item.className='r4-person r6-approval';
    const text=document.createElement('div');text.className='r4-person-text';
    for(const cell of row.cells){
     if(cell.querySelector('button'))item.append(...cell.childNodes);
     else{const line=document.createElement('div');line.append(...cell.childNodes);text.append(line);}
    }
    const lines=[...text.children];
    if(lines.length===4){
     const title=document.createElement('div'),meta=document.createElement('div');
     title.append(...lines[1].childNodes,' · ',...lines[2].childNodes);
     meta.append(...lines[0].childNodes,' · ',...lines[3].childNodes);text.replaceChildren(title,meta);
    }
    item.prepend(text);const actions=item.querySelector('.multi-actions');if(actions)actions.prepend(actions.querySelector('[data-value=reject]'));list.append(item);
   }
   table.closest('.tablebox').replaceWith(list);
  }
  const panel=document.createElement('section');panel.className='card r6-approvals';
  panel.append(root.querySelector('.tabs'));
  let populated=false;
  for(const c of cards){
   if(c.querySelector('button')){c.classList.add('r6-approval-group');panel.append(c);populated=true;}
   else c.remove();
  }
  if(!populated)panel.insertAdjacentHTML('beforeend',renderState('empty','Không có đề nghị chờ duyệt. Chọn Lượt khám để tiếp tục tra cứu.'));
  root.append(panel);
  const n=root.querySelector('[data-tab=approve]')?.textContent.match(/\d+/)?.[0]||'0';
  root.prepend(managementHeading('Quản lý','Duyệt các đề nghị trước khi thực hiện. Mỗi quyết định ghi nhật ký.'));
  root.firstElementChild.insertAdjacentHTML('afterend',r2Stats([['pending','Cần duyệt',n],['revenue','Doanh thu hôm nay','—'],['visits','Lượt hôm nay',sel.managerToday]]));
 }
 if(page==='admin'&&sel.adminTab==='accounts'){
  const cards=[...root.querySelectorAll(':scope>.card')];
  const [create,edit,people]=cards;
  if(people&&create){
   for(const row of people.querySelectorAll('tbody tr')){
    const cells=row.cells;if(cells.length!==4)continue;
    const names=cells[2].textContent.split(', ');cells[2].textContent='';
    for(const name of names){const badge=document.createElement('span');badge.className='status';badge.textContent=name;cells[2].append(badge,' ');}
    const state=document.createElement('span');state.className='status'+(cells[3].textContent==='Đã khóa'?' error':'');state.textContent=cells[3].textContent;cells[3].replaceChildren(state);
   }
   people.querySelector('h2').textContent='Nhân viên · '+people.querySelectorAll('tbody tr').length+' tài khoản';
   root.append(group('r6-accounts',[group('r6-account-list',[people,edit]),create]));
  }
 }
 if(page==='admin'&&sel.adminTab==='audit'){
  root.classList.add('r6-audit');
  const table=root.querySelector('table');
  if(table)for(const row of table.rows)if(row.cells.length>1)row.prepend(row.lastElementChild);
  const search=document.createElement('input');search.type='search';search.placeholder='Lọc nhật ký trên trang này';search.setAttribute('aria-label',search.placeholder);
  const noMatches=document.createElement('p');noMatches.setAttribute('role','status');noMatches.hidden=true;
  noMatches.textContent='Không có sự kiện phù hợp. Đổi từ khóa hoặc xem trang khác.';
  table.closest('.tablebox').after(noMatches);
  search.oninput=()=>{
   for(const row of table.tBodies[0].rows)row.hidden=!r5SearchText(row.textContent).includes(r5SearchText(search.value));
   noMatches.hidden=[...table.tBodies[0].rows].some(row=>!row.hidden);
  };
  root.querySelector('.card h2')?.after(search);
 }
 if(page==='price-management'||(page==='manager'&&sel.mgrTab==='import')){
  root.querySelector('.tabs')?.after(managementHeading('Nhập bảng giá','Xem trước thay đổi trước khi áp dụng.'));
 }
 if(page==='settings'){
  root.prepend(managementHeading('Cài đặt','Áp dụng cho toàn phòng khám.'));
 }
 if(page==='manager'&&sel.mgrTab==='visits'){
  root.classList.add('r6-visits');const cards=[...root.querySelectorAll(':scope>.card')];
  if(cards.length>=2)root.querySelector('.tabs').after(group('r6-visits-layout',cards.slice(0,2)));
 }
 if(page==='manager'&&sel.mgrTab==='report'){
  root.classList.add('r6-report');
  for(const warning of root.querySelectorAll('[data-dues-review]')){
   warning.textContent='Cần kiểm tra';
  }
  for(const balance of root.querySelectorAll('[data-dues-unknown]')){
   balance.textContent='CHƯA XÁC ĐỊNH';
  }
  const form=root.querySelector('[data-form=manual-report]');
  if(form){const aside=document.createElement('section');aside.className='card r6-report-period';aside.innerHTML='<h2>Kỳ báo cáo</h2>';aside.append(form);const contents=group('r6-report-data',[...root.children].filter(x=>!x.classList.contains('tabs')));root.append(group('r6-report-layout',[aside,contents]));}
 }
 if(page==='m5-admin'){
  const cards=[...root.querySelectorAll(':scope>.card')];
  const list=document.createElement('div');list.innerHTML=t(M5.catalog.map(x=>`<tr><td><b>${esc(x.code)}</b></td><td>${esc(x.name)}</td><td>${esc(x.unit)}</td><td>${x.references.length?'Đã đặt':'Chưa đặt'}</td></tr>`),['Mã','Chỉ số','Đơn vị','Tham chiếu']);
  cards[0]?.append(list);root.prepend(managementHeading('Chỉ số xét nghiệm','Khung chỉ số gợi ý cần quản trị rà soát; không tự có khoảng tham chiếu.'));
  root.append(group('r6-index-layout',cards));
 }
 if(page==='m6-admin'){
  const cards=[...root.querySelectorAll(':scope>.card')],review=cards.find(c=>c.querySelector('[data-m6-form=search]'));
  if(review){
   const entries=[...review.querySelectorAll('details')],list=document.createElement('section');list.className='card r6-drug-list';list.innerHTML='<h2>Thuốc chưa rà soát</h2>';
   const search=review.querySelector('[data-m6-form=search]');list.append(search);
   const editors=group('r6-drug-editors',entries);
   const choose=index=>{
    entries.forEach((entry,i)=>{entry.hidden=i!==index;entry.open=i===index;});
    list.querySelectorAll('[data-r6-drug]').forEach((b,i)=>{b.classList.toggle('current',i===index);b.setAttribute('aria-pressed',String(i===index));});
   };
   entries.forEach((entry,i)=>{
    const b=document.createElement('button');b.type='button';b.className='r4-person';b.dataset.r6Drug=String(i);b.textContent=entry.querySelector('summary').textContent;b.onclick=()=>choose(i);list.append(b);
   });
   if(!entries.length)list.insertAdjacentHTML('beforeend',renderState('empty','Không còn thuốc chờ rà soát.'));
   list.append(...review.querySelectorAll('[data-m6=drugs-prev],[data-m6=drugs-next]'));
   const main=group('r6-drug-layout',[list,editors]);review.replaceWith(main);choose(0);
   const heading=managementHeading('Thuốc chưa rà soát','Rà soát danh mục để gợi ý đúng cho lần sau.');
   root.prepend(heading);
   heading.insertAdjacentHTML('afterend',r2Stats([['unreviewed','Chưa rà soát (trang này)',entries.length],['reviewed','Đã rà soát','—'],['substances','Dược chất TT18',root.querySelectorAll('.s1-controlled>details').length]]));
   heading.nextElementSibling.after(main);
  }
 }
}

// ---------- Quản lý: duyệt, lượt khám, danh mục, báo cáo ----------
async function manualPending(){
 const {count}=await api('/manual-price-requests/count?status=pending');const rows=[];
 for(let offset=0;offset<count;offset+=200)rows.push(...await api('/manual-price-requests?status=pending&limit=200&offset='+offset));
 return rows}
async function pendingApprovals(){
 const tasks=[api('/adjustments'),api('/orders/cancellation-requests'),ui.addendum?api('/visits/addenda/pending'):[],api('/medication-returns'),ui.controlled_drugs&&cap('controlled_reviewer')?api('/controlled-receipts'):[]];
 tasks.push(manualPending(),api('/manual-price-requests/count?status=pending'));
 const [adj,cancel,addenda,returns,receipts,manual,manualCount]=await Promise.all(tasks);
 const r={manual,manualCount:manualCount.count,adj:adj.filter(x=>x.status==='pending'),allAdj:adj,cancel:cancel.filter(x=>x.status==='pending'),addenda,returns:returns.filter(x=>x.status==='pending'),receipts:receipts.filter(x=>x.status==='pending')};
 r.total=r.manualCount+r.adj.length+r.cancel.length+r.addenda.length+r.returns.length+r.receipts.length;return r}
function decide(action,row,yes='Duyệt'){
 const attributes=`data-id="${row.id}" data-visit="${row.visit_id||''}" data-patient="${esc(row.patient_name||'')}"
  data-deduction="${esc(row.deduction_amount??'')}" data-review-kind="${esc(row.kind||'')}" data-amount="${row.amount??''}" data-order="${row.order_id||''}" data-dispensation="${row.dispensation_id||''}"
  data-lot="${esc(row.lot_number||'')}" data-quantity="${row.quantity??''}"
  data-old-price="${row.previous_amount??''}" data-new-price="${row.new_amount??''}"`;
 return `<div class="multi-actions" data-review-pair>${btn(yes,action,attributes+' data-value="approve"','btn smallbtn')}${btn('Từ chối',action,attributes+' data-value="reject"')}</div>`;
}
function financialDecision(action,row,yes='Duyệt'){
 const reason=row.can_self_review
  ? '<label class="field">Lý do tự duyệt<textarea data-self-review-reason required minlength="10" rows="2"></textarea></label>'
  : '';
 return '<div class="financial-decision">'+reason+decide(action,row,yes)+'</div>';
}
function financialReviewBody(element,approve){
 const input=element.closest('.financial-decision')?.querySelector('[data-self-review-reason]');
 if(!input)return {approve};
 const reason=input.value.trim();
 const length=Array.from(reason).length;
 if(length<10){
  input.focus();
  throw new Error('Tự duyệt cần ghi lý do (ít nhất 10 ký tự)');
 }
 if(length>500){
  input.focus();
  throw new Error('Lý do tự duyệt không được quá 500 ký tự');
 }
 return {approve,reason};
}
async function catalogSection(){
 const [data,meds]=await Promise.all([api('/catalog'),api('/dispensable-medicines')]);const manager=role()==='manager';
 const cats=[['consultation','Khám bệnh'],['lab','Xét nghiệm'],['ultrasound','Siêu âm'],['xray','X-quang'],['ecg','Điện tim'],['procedure','Thủ thuật']];
 let html=card(`<form data-form="service" class="fields">${field('Tên dịch vụ','name','text','',true)}${field('Đơn giá VNĐ (để trống nếu giá nhập khi thu)','price','number')}${selectField('Cách tính giá','price_at_collection',[['0','Giá cố định'],['1','Giá nhập khi thu']])}${selectField('Nhóm','category',cats)}<div class="wide"><button class="btn">Thêm dịch vụ</button><p class="hint">Mã dịch vụ tự sinh.</p></div></form>`+
  t(data.services.map(x=>`<tr><td>${esc(x.code||'')}</td><td>${esc(x.name)}</td><td>${servicePrice(x)}</td><td>${esc(vi(x.category))}</td><td>${x.active===0||x.active===false?'Ngừng dùng':'Đang dùng'}</td></tr>`),['Mã','Dịch vụ','Giá','Nhóm','Hiệu lực']),'Dịch vụ')+
  details('Sửa dịch vụ (không đổi chứng từ cũ)',`<form data-form="service-update" class="fields">${selectField('Dịch vụ','service_id',data.services.map(s=>[s.id,`${s.code||''} ${s.name}`]))}${field('Mã dịch vụ','code','text','',true)}${field('Tên dịch vụ','name','text','',true)}${field('Đơn giá mới (để trống nếu giá nhập khi thu)','price','number')}${selectField('Cách tính giá','price_at_collection',[['0','Giá cố định'],['1','Giá nhập khi thu']])}${selectField('Nhóm','category',cats)}${selectField('Hiệu lực','active',[['1','Đang dùng'],['0','Ngừng dùng']])}<div class="wide"><button class="btn">Lưu thay đổi</button></div></form>`);
 html+=card(`<form data-form="medicine" class="fields">${field('Tên thuốc/vật tư','name','text','',true)}${field('Đơn vị cơ sở','base_unit','text','viên / cái',true)}<div class="wide"><button class="btn">Thêm thuốc/vật tư</button></div></form>`+
  t(data.medicines.filter(x=>ui.controlled_drugs||!x.controlled).map(x=>`<tr><td>${esc(x.name)}${x.controlled?' <span class="status warn">Kiểm soát</span>':''}</td><td>${esc(x.base_unit)}</td><td>${x.unit_price?money(x.unit_price):'Chưa có giá'}</td></tr>`),['Mặt hàng','Đơn vị','Giá bán']),'Thuốc và vật tư')+
  details('Giá bán và đơn vị quy đổi',`<form data-form="medicine-price" class="fields">${selectField('Thuốc','medicine_id',meds.filter(x=>!x.controlled).map(x=>[x.id,x.name]))}${field('Giá một đơn vị cơ sở (VNĐ)','unit_price','number','',true)}<div class="wide"><button class="btn">Cập nhật giá</button></div></form><form data-form="unit" class="fields">${selectField('Thuốc','medicine_id',data.medicines.filter(x=>!x.controlled).map(m=>[m.id,m.name]))}${field('Tên đơn vị quy đổi','name','text','Hộp / vỉ',true)}${field('Số đơn vị cơ sở','base_factor','number','10',true)}<div class="wide"><button class="btn">Thêm quy đổi</button><p class="hint">Hệ số chụp lại lúc kê, không đổi đơn cũ.</p></div></form>`);
 if(manager&&ui.controlled_drugs&&cap('controlled_reviewer')){const cm=data.medicines.filter(m=>m.controlled);
  html+=details('Thuốc kiểm soát đặc biệt',`<form data-form="controlled-medicine" class="fields">${field('Mã thuốc kiểm soát','code','text','',true)}${field('Tên thuốc','name','text','',true)}${field('Đơn vị cơ sở','base_unit','text','viên',true)}<div class="wide"><button class="btn">Thêm thuốc kiểm soát</button></div></form><form data-form="controlled-price" class="fields">${selectField('Thuốc kiểm soát','medicine_id',cm.map(m=>[m.id,m.name]))}${field('Giá mỗi đơn vị cơ sở','unit_price','number','',true)}${field('Lý do phê duyệt giá','reason','text','',true)}<div class="wide"><button class="btn">Duyệt giá</button></div></form>`)}
 return html}
function priceManagementScreen(){return tabs('import',[['import','Nhập bảng giá']],'mgr')+priceImportSection()}
function priceImportSection(){
 let html=stepCard(1,'Tải tệp bảng giá',`<p>Chỉ nhận .xlsx, tối đa 2 MB và 2.000 dòng. Nhóm: Khám, Xét nghiệm, Siêu âm, X-quang, Điện tim, Thủ thuật. Giá trống = giá nhập khi thu; giá 0 vẫn là 0. Không dùng công thức. Tệp tổng hợp chỉ nhập BANG_GIA; CAN_XEM_LAI là ghi chú.</p>${btn('Tải tệp mẫu','price-template','','ghost')}<form data-form="price-preview" class="fields"><div class="field full"><span>Tệp bảng giá (.xlsx)</span><label for="price-file" class="price-file-picker"><span class="ghost">Chọn tệp Excel</span><input id="price-file" name="price_file" type="file" accept=".xlsx" aria-label="Chọn tệp Excel"></label><span id="price-file-name" class="muted">${esc(priceFile?.name||'Chưa chọn tệp')}</span></div><div class="wide"><button class="btn" type="submit">Xem trước</button></div></form>`);
 if(priceResult)html+=card(`<p role="status">Đã nhập ${priceResult.rows} dòng: ${priceResult.added} thêm mới, ${priceResult.changed} đổi giá, ${priceResult.unchanged} không đổi.</p>`,'Kết quả nhập bảng giá');
 if(!pricePreview)return html;
 const p=pricePreview;
 html+='<div id="price-review">'+stepCard(2,'Xem trước từng dòng',`<p>${esc(priceFile.name)} · ${p.rows.length} dòng. ${p.can_confirm?'Đã kiểm tra, có thể xác nhận.':'Có dòng lỗi: chưa nhập dòng nào. Sửa tệp rồi tải lại.'}</p>`+t(p.rows.map(r=>`<tr><td>${r.row}</td><td>${esc(r.code||r.matched_code||'Tự cấp mã')}</td><td>${esc(r.name)}</td><td>${esc(r.group)}</td><td>${r.service_id?(r.old_price_at_collection?'Giá nhập khi thu':money(r.old_price)):'—'} → ${r.price_at_collection?'Giá nhập khi thu':money(r.price)}</td><td><b>${esc(r.status)}</b><div>${r.errors.map(esc).join('; ')}</div></td></tr>`),['Dòng','Mã','Tên dịch vụ','Nhóm','Giá cũ → giá mới','Kết quả / lý do']));
 html+=details('Dịch vụ trong hệ thống không có trong tệp ('+p.missing.length+')',`<p>Các dịch vụ này được giữ nguyên.</p>`+t(p.missing.map(s=>`<tr><td>${esc(s.code||'')}</td><td>${esc(s.name)}</td><td>${servicePrice(s)}</td></tr>`),['Mã','Dịch vụ','Giá hiện có']));
 if(p.can_confirm)html+=stepCard(3,'Xác nhận nhập',`<p>Nhập toàn bộ trong một lần. Giá mới chỉ áp dụng cho khoản phát sinh mới; khoản phải thu, phiếu thu và chỉ định đã có giữ giá cũ. Không xóa dịch vụ.</p>${btn('Xác nhận nhập bảng giá','price-confirm','','btn')}`);
 return html+'</div>';
}
async function uploadPriceFile(confirm=false){
 const headers={...authHeader(),'Content-Type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','X-File-Name':encodeURIComponent(priceFile.name)};
 if(confirm)headers['X-Preview-Id']=pricePreview.preview_id;
 const r=await connectedFetch('/api/catalog/services/import/'+(confirm?'confirm':'preview'),{method:'POST',headers,body:priceFile});
 const result=await readConnected(r,'POST','json',{});
 if(!r.ok){
  const message=r.status===403?'Tài khoản của bạn không có quyền làm việc này.':
   r.status>=500?`Không xử lý được tệp bảng giá. Kiểm tra kết nối rồi thử lại (mã lỗi ${r.status}).`:
   result.detail||'Không xử lý được tệp bảng giá. Kiểm tra tệp rồi thử lại.';
  throw Object.assign(new Error(message),{status:r.status});
 }
 return result;
}
function reportTotals(items) {
 return `<dl class="report-totals">${items.map(([label,value])=>`<div><dt>${esc(label)}</dt><dd>${value}</dd></div>`).join('')}</dl>`;
}
function manualReport(r){
 return card(`<form data-form="manual-report" class="fields">${dateField('Ngày báo cáo (giờ Việt Nam)','report_day',true,r.day)}<div class="wide"><button class="btn">Xem báo cáo ngày</button></div></form>`+reportStats([['Thu thường',reportMoney(r.payments.regular.total)+' · '+r.payments.regular.count+' phiếu'],['Thu tạm',reportMoney(r.payments.provisional.total)+' · '+r.payments.provisional.count+' phiếu'],['Ứng trước',reportMoney(r.payments.advance.total)+' · '+r.payments.advance.count+' phiếu'],['KSK chuyển khoản',reportMoney(r.ksk_transfer.total)+' · '+r.ksk_transfer.count+' phiếu']])+reportTotals([['Nhập giá lần đầu',reportMoney(r.total_entered)],['Điều chỉnh tăng / giảm',reportMoney(r.adjustment_delta)],['Khoản chưa có giá trong ngày',r.unpriced.length]])+t(r.entries.map(x=>`<tr><td>${showDay(x.occurred_at)}</td><td>#${x.charge_id} · lượt #${x.visit_id}<div>${esc(x.patient_name)}</div></td><td>${esc(x.label)}<div>${esc(x.description)}</div></td><td>${x.previous_amount==null?reportMoney(x.amount):reportMoney(x.previous_amount)+' → '+reportMoney(x.amount)}</td><td>${esc(x.actor_name)}${x.reviewer_name?'<div>Duyệt: '+esc(x.reviewer_name)+'</div>':''}</td><td>${x.kind==='entry'?'Nhập lần đầu':'Sửa đã duyệt'}${x.void_reason?'<div>Đã hủy: '+esc(x.void_reason)+'</div>':''}</td></tr>`),['Thời gian','Khoản / người bệnh','Nội dung cụ thể','Số tiền','Người nhập / người duyệt','Nghiệp vụ'])+(r.unpriced.length?t(r.unpriced.map(x=>`<tr><td>#${x.charge_id} · lượt #${x.visit_id}</td><td>${esc(x.patient_name)}</td><td>${esc(x.label)}</td><td>CHƯA CÓ GIÁ</td></tr>`),['Khoản','Người bệnh','Dịch vụ','Trạng thái']):''),'Khoản giá nhập tay — '+r.day)
}
// Quản lý → Lượt khám: tìm theo khoảng ngày (mặc định 7 ngày gần nhất, giờ Việt Nam), mã/tên/điện thoại,
// trạng thái lượt, tình trạng tiền; 50 dòng một trang. Không dùng /api/dues (hàng chờ thu ngân chỉ có lượt còn việc).
const MONEY_STATUS={owing:'Còn nợ',settled:'Đã đủ',unpriced:'Có khoản chưa có giá',refund:'Cần hoàn'};
const MONEY_TONE={owing:'warn',unpriced:'warn',refund:'error'};
let mgrSearch={date_from:'',date_to:'',q:'',status:'',money:'',page:1};
function moneyCell(x){const label=`<span class="status ${MONEY_TONE[x.money_status]||''}">${esc(MONEY_STATUS[x.money_status])}</span>`;
 const detail=x.money_status==='unpriced'?`đã biết ${money(x.charged)} · đã thu ${money(x.paid)}`:x.money_status==='owing'?`còn ${money(x.due)}`:x.money_status==='refund'?`hoàn ${money(x.refund_due)}`:`đã thu ${money(x.paid)}`;
 return `${label}<div class="muted">${detail}</div>`}
async function managerVisitsTab(head){
 const qs=new URLSearchParams();for(const k of ['date_from','date_to','q','status','money'])if(mgrSearch[k])qs.set(k,mgrSearch[k]);qs.set('page',String(mgrSearch.page));
 const res=await api('/manager/visits?'+qs.toString());
 const form=`<form data-form="mgr-visit-search" class="fields">${dateField('Từ ngày','vs_from',true,res.date_from)}${dateField('Đến ngày','vs_to',true,res.date_to)}${field('Mã, tên hoặc số điện thoại bệnh nhân','vs_q')}${selectField('Trạng thái lượt','vs_status',[['','Tất cả'],...['waiting','in_progress','waiting_results','completed','cancelled'].map(s=>[s,vi(s)])])}${selectField('Tình trạng tiền','vs_money',[['','Tất cả'],...Object.entries(MONEY_STATUS)])}<div class="wide"><button class="btn">Tìm lượt khám</button><p class="hint">Mặc định 7 ngày gần nhất. Tìm lượt cũ hơn: sửa ô Từ ngày (dd/mm/yyyy).</p></div></form>`;
 const rows=res.items.map(x=>`<tr><td>#${x.visit_id}<div class="muted">${showDay(x.created_at)}</div></td><td>${esc(x.patient_name)}<div class="muted">${esc(x.patient_code||'')}</div></td><td>${pill(x.status)}</td><td>${moneyCell(x)}</td><td>${btn(sel.mgrVisit===x.visit_id?'Đang xem':'Xem lượt này','pick',`data-kind="mgr-visit" data-id="${x.visit_id}" aria-pressed="${sel.mgrVisit===x.visit_id}"`,sel.mgrVisit===x.visit_id?'btn smallbtn':'ghost smallbtn')}</td></tr>`);
 const pager=`<div class="toolbar-actions"><span id="mgr-visit-count">Trang ${res.page}/${res.pages} · ${res.total} lượt</span>${res.page>1?btn('Trang trước','mgr-page',`data-id="${res.page-1}"`):''}${res.page<res.pages?btn('Trang sau','mgr-page',`data-id="${res.page+1}"`):''}</div>`;
 let html=head+card(form,'Tìm lượt khám')+card((res.items.length?t(rows,['Lượt / ngày','Bệnh nhân','Trạng thái lượt','Tiền','']):empty('Không có lượt khám phù hợp. Lượt cũ hơn: sửa ô Từ ngày.'))+pager,'Kết quả');
 const after=()=>{if($('vs_q'))$('vs_q').value=mgrSearch.q;if($('vs_status'))$('vs_status').value=mgrSearch.status;if($('vs_money'))$('vs_money').value=mgrSearch.money};
 if(!sel.mgrVisit)return {html,after};
 const vid=sel.mgrVisit;const [lines,state,info]=await Promise.all([api('/charges/'+vid),api('/visits/'+vid+'/settlement'),api('/manager/visits/'+vid)]);
 const v=info.visit;
 // Mọi thứ của lượt đang xem nằm trong một khung có tiêu đề và nút Đóng; chuyển trang, đổi bộ lọc, tìm mới đều đóng khung này.
 html+=`<div id="mgr-visit-detail"><div class="patient-head"><div><b id="mgr-visit-title">Đang xem lượt #${v.id} – ${esc(v.patient_name)}</b> <span class="muted">${esc(v.patient_code||'')}</span></div><div class="muted">ngày ${showDay(v.created_at)}</div><div class="multi-actions">${pill(v.status)}${btn('Đóng','mgr-close')}</div></div>`;
 html+=stats([['Chuyên môn',vi(state.clinical_status)],['Còn phải thu',money(state.billing.due)],['Cần hoàn',money(state.billing.refund_due)],['Cấp thuốc',vi(state.dispensing_status)]]);
 html+=card(t(lines.map(l=>`<tr><td>${esc(l.label)}</td><td>${money(l.amount)}</td><td>${esc(l.void_reason||'Còn hiệu lực')}</td></tr>`),['Khoản','Số tiền','Trạng thái'])+`<form data-form="reprice" class="fields" data-patient="${esc(v.patient_name)}" data-prices="${esc(JSON.stringify(Object.fromEntries(lines.map(line=>[line.id,line.amount]))))}">${selectField('Khoản cần điều chỉnh','charge_id',lines.filter(l=>!l.void_reason&&!l.price_at_collection).map(l=>[l.id,l.label]))}${field('Số tiền mới','amount','number','',true)}${field('Lý do','reason','text','Tối thiểu 8 ký tự',true)}<div class="wide"><button class="btn" ${lines.some(l=>!l.void_reason&&!l.price_at_collection)?'':'disabled'}>Điều chỉnh giá</button><p class="hint">Có nhật ký, giữ chứng từ gốc.</p></div></form>`,'Bảng kê và điều chỉnh giá');
 html+=manualChargeForms(lines);
 html+=card(t(info.payments.map(x=>`<tr><td>#${x.id}</td><td>${money(x.amount)}<div class="muted">${PAYMENT_KIND[x.kind]||''} · ${showDay(x.created_at)}</div></td><td>${esc(vi(x.method))}<div class="muted">${esc(x.cashier_name)}</div></td><td>${receiptButton(x,true)}</td></tr>`),['Mã thu','Số tiền','Hình thức / người thu','']),'Phiếu thu của lượt');
 const discounts=info.adjustments.filter(a=>a.kind==='discount'&&a.status==='approved'&&!a.reversed);
 if(discounts.length)html+=card(t(discounts.map(a=>`<tr><td>#${a.id}</td><td>${money(a.amount)}</td><td>${esc(a.reason)}</td><td>${btn('Hoàn tác giảm phí','reverse-discount',`data-id="${a.id}" data-patient="${esc(v.patient_name)}" data-amount="${a.amount}"`)}</td></tr>`),['Mã','Số tiền','Lý do','']),'Giảm phí đã duyệt');
 if(OPEN({status:state.clinical_status}))html+=details('Hủy lượt khám',`<form data-form="cancel-visit" class="fields" data-patient="${esc(v.patient_name)}" data-total="${esc(money(state.billing.charged))}">${hidden('visit_id',vid)}<div class="wide"><button class="btn-danger">Hủy lượt</button><p class="hint">Chỉ hủy được khi chỉ định đã hủy, y lệnh đã xử lý và thuốc đã đối soát.</p></div></form>`);
 return {html:html+'</div>',after}}
// Bỏ lượt đang xem ngay trên trang (không vẽ lại, để khỏi mất chữ đang gõ trong ô lọc).
function closeMgrVisit(){sel.mgrVisit=null;const box=$('mgr-visit-detail');if(box)box.remove();
 document.querySelectorAll('[data-action="pick"][data-kind="mgr-visit"]').forEach(b=>{b.setAttribute('aria-pressed','false');b.textContent='Xem lượt này';b.className='ghost smallbtn'})}
function vietnamToday() {
 const parts=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Ho_Chi_Minh',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date());
 const day={};
 for(const part of parts)day[part.type]=part.value;
 return day.year+'-'+day.month+'-'+day.day;
}
function managerDueRows(dues) {
 return dues.filter(row=>row.needs_review||row.due>0||row.refund_due>0||row.unpriced_count>0).map(row=>{
  const identity=`<td>#${row.visit_id}</td><td>${esc(row.patient_name)}</td>`;
  if(row.needs_review){
   return `<tr>${identity}<td>—</td><td>—</td><td><span data-dues-unknown></span><div><span class="status warn" data-dues-review title="${esc(row.review_reason)}"></span></div></td></tr>`;
  }
  const balance=row.unpriced_count?'CHƯA CÓ GIÁ':reportMoney(row.refund_due>0?-row.refund_due:row.due);
  return `<tr>${identity}<td>${reportMoney(row.charged)}</td><td>${reportMoney(row.paid)}</td><td>${balance}</td></tr>`;
 });
}
async function managerScreen(){
 const today=vietnamToday();
 const [p,todayVisits]=await Promise.all([
  pendingApprovals(),sel.mgrTab==='approve'?api('/manager/visits?date_from='+today+'&date_to='+today):null
 ]);
 if(todayVisits)sel.managerToday=todayVisits.total;
 const head=tabs(sel.mgrTab,[['approve',`Cần duyệt (${p.total})`],['visits','Lượt khám'],['catalog','Danh mục'],['import','Nhập bảng giá'],['report','Báo cáo'],['financial','Kết thúc tài chính']],'mgr');
 if(sel.mgrTab==='import')return head+priceImportSection();
 if(sel.mgrTab==='catalog')return head+await catalogSection();
 if(sel.mgrTab==='report'){const [o,stockList,dues,manual]=await Promise.all([api('/overview'),api('/stock'),api('/dues'),api('/reports/manual-prices'+(manualReportDay?'?day='+encodeURIComponent(manualReportDay):''))]);
  const dueRows=managerDueRows(dues);
  return head+manualReport(manual)+(o.unpriced_count?card(`<p>Còn ${o.unpriced_count} khoản CHƯA CÓ GIÁ. Tổng phải thu hiện chỉ gồm phần đã biết, chưa phải tổng cuối.</p>`):'')+card(reportTotals([['Lượt khám',o.visits],[o.unpriced_count?'Phải thu đã biết':'Phải thu',reportMoney(o.charged)],['Đã thu',reportMoney(o.paid)],['Còn phải thu',reportMoney(o.outstanding)],['Phải hoàn',reportMoney(o.refund_due)],['Lô thuốc cần chú ý',o.stock_warning]]),'Tổng quan')+
   card('<p class="hint">Số liệu phục vụ kiểm thử, chưa dùng cho kế toán hoặc khai thuế.</p>'+t(dueRows,['Lượt','Bệnh nhân','Phải thu','Đã thu','Chênh lệch (âm là trả thừa)']),'Công nợ theo lượt')+
   card(t(stockList.filter(x=>ui.controlled_drugs||!x.controlled).map(x=>`<tr><td>${esc(x.name)}</td><td>${esc(x.lot_number)}</td><td>${showDay(x.expiry_date)}</td><td>${esc(x.quantity)} ${esc(x.base_unit)}</td><td>${x.quarantined?'<span class="status error">Cách ly</span>':'<span class="status">Bán được</span>'}</td></tr>`),['Thuốc','Số lô','Hạn dùng','Tồn','Trạng thái']),'Tồn kho')}
 if(sel.mgrTab==='visits')return managerVisitsTab(head);
 if(sel.mgrTab==='financial')return head+(await S2ESettlement.screen()).html;
 let html=head+card(t(p.manual.map(x=>`<tr><td>#${x.id} · lượt #${x.visit_id}</td><td>${esc(x.patient_name)}<div>${esc(x.description)}</div></td><td>${money(x.previous_amount)} → ${money(x.new_amount)}</td><td>${esc(x.reason)}<div>${esc(x.proposed_name)}</div></td><td>${financialDecision('review-manual-price',x,'Duyệt sửa giá')}</td></tr>`),['Đề nghị','Dịch vụ','Giá','Lý do / người đề nghị','Quyết định']),`Sửa giá nhập tay (${p.manualCount})`);
 html+=card(t(p.adj.map(x=>`<tr><td>#${x.id} · lượt #${x.visit_id}</td><td>${esc(x.patient_name)}</td><td>${esc(vi(x.kind))} — ${money(x.amount)}</td><td>${esc(x.reason)}<div class="muted">${esc(x.proposed_name||'')}</div></td><td>${financialDecision('review-adjustment',x)}</td></tr>`),['Mã','Bệnh nhân','Loại','Lý do','Quyết định']),`Giảm phí / hoàn tiền (${p.adj.length})`);
 html+=card(t(p.cancel.map(x=>`<tr><td>#${x.order_id} · lượt #${x.visit_id}</td><td>${esc(x.order_name)}</td><td>${esc(x.reason)}</td><td>${decide('review-cancel',x,'Duyệt hủy')}</td></tr>`),['Chỉ định','Dịch vụ','Lý do','Quyết định']),`Hủy chỉ định (${p.cancel.length})`);
 html+=card(t(p.returns.map(r=>`<tr><td>#${r.id} · lượt #${r.visit_id}</td><td>${esc(r.reason)}</td><td>${financialDecision('review-return',r,'Duyệt trả vào cách ly')}</td></tr>`),['Phiếu trả','Lý do','Quyết định']),`Trả thuốc (${p.returns.length})`);
 if(ui.addendum)html+=card(t(p.addenda.map(x=>`<tr><td>#${x.visit_id}</td><td>${esc(x.reason)}</td><td>${esc(x.content)}</td><td>${decide('review-addendum',x,'Duyệt phụ lục')}</td></tr>`),['Lượt','Lý do','Nội dung','Quyết định']),`Phụ lục hồ sơ (${p.addenda.length})`);
 if(ui.controlled_drugs&&cap('controlled_reviewer'))html+=card(t(p.receipts.map(r=>`<tr><td>#${r.id}</td><td>${esc(r.lot_number)} / ${r.quantity}</td><td>${esc(r.register_ref)}</td><td>${decide('review-controlled-receipt',r)}</td></tr>`),['Phiếu nhập','Lô / số lượng','Sổ','Quyết định']),`Nhập thuốc kiểm soát (${p.receipts.length})`);
 return html}

// ---------- Quản trị và cài đặt ----------
function auditDetails(entry){
 if(entry.event==='ksk_delivered'){
  try{
   const data=JSON.parse(entry.details);
   const methods={direct:'Trực tiếp',company:'Gửi doanh nghiệp',other:'Khác'};
   return [data.group_id?'Đoàn #'+data.group_id:'',data.returned_on?showDay(data.returned_on):'',
    methods[data.method],data.recipient?'Người nhận: '+data.recipient:'',
    data.notes?'Ghi chú: '+data.notes:''].filter(Boolean).join(' · ');
  }catch{return vi(entry.event);}
 }
 if(entry.event.startsWith('ksk_billing_')||entry.event.startsWith('ksk_transfer_')){
  try{
   const data=JSON.parse(entry.details);
   return [data.contract_id?'Hợp đồng #'+data.contract_id:'',
    data.amount!==undefined?money(data.amount):'',data.reason].filter(Boolean).join(' · ');
  }catch{return vi(entry.event);}
 }
 if(['ksk_contract_status','ksk_roster_imported','ksk_admitted','ksk_member_added','ksk_member_removed'].includes(entry.event)){
  try{
   const data=JSON.parse(entry.details);
   if(entry.event==='ksk_contract_status'){
    const statuses={draft:'Nháp',active:'Đang thực hiện',done:'Đã xong',liquidated:'Đã thanh lý'};
    return statuses[data.from]+' → '+statuses[data.to];
   }
   if(entry.event==='ksk_member_added'||entry.event==='ksk_member_removed'){
    return `Đoàn #${data.group_id}`+(data.source==='excel'?' · từ Excel':data.source==='tay'?' · nhập tay':'');
   }
   if(entry.event==='ksk_roster_imported'){
    return `${data.rows} dòng · ${data['THÊM']} thêm · ${data['TRÙNG']} trùng`;
   }
   return `Đã tiếp nhận ${data.admitted} người`;
  }catch{return vi(entry.event);}
 }
 if(entry.event==='account_updated'){
  try{return JSON.parse(entry.details).summary??entry.details;}
  catch{return entry.details;}
 }
 if(entry.event==='stock_legacy_cost_added'){
  try{const data=JSON.parse(entry.details);return 'Giá nhập: '+stockMoney(data.old)+' → '+stockMoney(data.new)+'; căn cứ: '+data.reason;}catch{return 'Bổ sung giá lô chưa có giá';}
 }
 if(entry.event==='stock_minimum_changed')return entry.details==='None'?'Không cảnh báo tồn tối thiểu':'Tồn tối thiểu: '+entry.details;
 if(entry.event==='clinic_profile_changed'){
  try{
   const data=JSON.parse(entry.details),changes=[];
   for(const [key,label] of [['name','Tên phòng khám'],['governing_body','Cơ quan chủ quản'],['address','Địa chỉ'],['phone','Điện thoại'],['email','Email']]){
    if(data.old[key]!==data.new[key])changes.push(label+': '+(data.old[key]||'Chưa khai')+' → '+(data.new[key]||'Chưa khai'));
   }
   return changes.join('; ');
  }catch{return 'Đổi thông tin phòng khám';}
 }
 if(entry.event==='user_signature_changed'){
  try{
   const data=JSON.parse(entry.details);
   return (data.old_sha256?'Thay ảnh chữ ký':'Tải ảnh chữ ký lần đầu')+' · '+(data.media_type==='image/png'?'PNG':'JPG')+' · '+data.bytes+' byte';
  }catch{return 'Đổi ảnh chữ ký';}
 }
 if(entry.event==='clinical_rx_replaced'){try{const d=JSON.parse(entry.details);return 'Thay thế bởi đơn '+(d.code||'#'+d.replacement_id)}catch{return 'Đơn đã được thay thế'}}
 if(entry.event==='clinical_rx_allergy_acknowledged'){try{const d=JSON.parse(entry.details);return 'Dòng '+d.row+': '+d.reason}catch{return 'Xác nhận dị ứng thuốc'}}
 if(entry.event==='prescription_settings_changed'){try{const d=JSON.parse(entry.details);return 'Mã cơ sở: '+(d.old_facility_code||'Chưa khai')+' → '+(d.new_facility_code||'Chưa khai')}catch{return 'Đổi cài đặt đơn thuốc'}}
 if(entry.event==='drug_updated')return 'Cập nhật thông tin danh mục thuốc';
 if(entry.event==='drug_merged'){try{return 'Gộp vào mục #'+JSON.parse(entry.details).keep_id}catch{return 'Gộp danh mục thuốc'}}
 if(entry.event==='drugs_imported'){try{const d=JSON.parse(entry.details);return `Thêm ${d.added}, cập nhật ${d.updated} mục`}catch{return 'Nhập danh mục thuốc'}}
 if(entry.event==='patient_administrative_updated'){try{const d=JSON.parse(entry.details);const labels={document_type:'Loại giấy tờ',document_number:'Số giấy tờ',citizen_id:'Số căn cước / định danh',ethnicity:'Dân tộc',ethnicity_code:'Mã dân tộc',occupation:'Nghề nghiệp',workplace:'Nơi làm việc / học tập',province:'Tỉnh / thành',province_code:'Mã tỉnh',commune:'Xã / phường / đặc khu',commune_code:'Mã xã',address_detail:'Địa chỉ chi tiết'};return d.fields.length?d.fields.map(k=>{const change=d.changes?.[k];return (labels[k]||'Trường hồ sơ')+(change?' ['+(change.old||'Chưa khai')+' → '+(change.new||'Chưa khai')+']':'')}).join('; '):'Không có trường thay đổi'}catch{return 'Không đọc được chi tiết thay đổi'}}
 if(['patient_catalog_seeded','patient_catalog_imported'].includes(entry.event)){try{const d=JSON.parse(entry.details);return `Nạp ${d.provinces||0} tỉnh, ${d.communes||0} xã, ${d.ethnicities||0} dân tộc; thêm ${d.added||0}, cập nhật ${d.updated||0}, ngừng dùng ${d.inactive||0} mục`}catch{return entry.details}}
 if(entry.event==='practitioner_updated'){try{const d=JSON.parse(entry.details);return [['printed_name','Họ tên in'],['printed_title','Chức danh'],['practice_license','Giấy phép'],['practice_scopes','Phạm vi'],['certificate_provider','Nhà cung cấp chứng thư'],['certificate_serial','Sê-ri chứng thư'],['certificate_expiry','Hạn chứng thư']].map(([k,l])=>{const fmt=v=>k==='certificate_expiry'?showDay(v):Array.isArray(v)?v.join(', '):v||'Chưa khai';return l+': '+fmt(d.old[k])+' → '+fmt(d.new[k])}).join('; ')}catch{return 'Không đọc được chi tiết thay đổi'}}
 if(['manual_price_entered','manual_price_change_requested','manual_price_change_approved','manual_price_change_rejected'].includes(entry.event)){try{const d=JSON.parse(entry.details);return `${d.amount!=null?money(d.amount):money(d.old_price)+' → '+money(d.new_price)}; ${d.description}`;}catch{return entry.details}}
 if(!['service_price_imported','service_prices_imported'].includes(entry.event))return entry.details;
 try{const d=JSON.parse(entry.details);return entry.event==='service_price_imported'?`Dòng ${d.row}: ${d.code} — ${d.name}; ${money(d.old_price)} → ${money(d.new_price)}`:`${d.rows} dòng: ${d.added} thêm mới, ${d.changed} đổi giá, ${d.unchanged} không đổi`;}catch{return entry.details}
}
async function adminScreen(){
 const head=tabs(sel.adminTab,[['accounts','Tài khoản'],['audit','Nhật ký'],['catalog','Danh mục']],'admin');
 if(sel.adminTab==='catalog')return head+await D0.admin()+catalogImport()+await catalogSection();
 if(sel.adminTab==='audit'){const entries=await api('/audit?offset='+auditOffset+'&limit=100');return head+card(t(entries.map(x=>`<tr><td>${x.id}</td><td>${esc(x.username||x.user_id||'Hệ thống')}</td><td>${esc(vi(x.event))}</td><td>${esc(vi(x.object_type))} #${esc(x.object_id??'')}</td><td>${esc(auditDetails(x))}</td><td>${showDay(x.created_at)}</td></tr>`),['ID','Nhân viên','Sự kiện','Đối tượng','Chi tiết','Thời gian (giờ Việt Nam)'])+`<div class="toolbar-actions"><button class="ghost" data-action="audit-prev" ${auditOffset===0?'disabled':''}>Trang trước</button><span>Từ dòng ${auditOffset+1}</span><button class="ghost" data-action="audit-next" ${entries.length<100?'disabled':''}>Trang sau</button></div>`,'Nhật ký sự kiện')}
 const users=accountList=await api('/accounts');const practitioners=await api('/practitioners');const practitioner=practitioners.items.find(x=>x.id===sel.account);const certWarnings=practitioners.items.filter(x=>x.certificate_warning).map(x=>`<p class="notice">${esc(x.full_name)}: ${esc(x.certificate_warning)}</p>`).join('');
 if(!users.some(u=>u.id===sel.account))sel.account=null;
 const u=users.find(x=>x.id===sel.account);
 const create=`<form data-form="account" class="fields">${field('Tài khoản (chữ thường, không dấu)','username','text','',true)}${field('Họ tên nhân viên','full_name','text','',true)}${field('Mật khẩu riêng (ít nhất 12 ký tự)','password','password','',true)}${roleChecks([],'new')}<div class="wide"><button class="btn">Tạo tài khoản</button></div></form>`;
 const pick=`<div class="toolbar-actions">${selectField('Chọn nhân viên cần sửa','account_choose',[['','— Chọn nhân viên —'],...users.map(x=>[x.id,`${x.full_name} (${x.username})`])])}</div>`;
 const edit=u?`<div class="patient-head"><div><b>${esc(u.full_name)}</b> <span class="muted">${esc(u.username)}</span></div><div class="muted">Quyền hiện có: ${u.roles.map(r=>esc(roles[r])).join(', ')}</div><div>${u.active?'<span class="status">Hoạt động</span>':'<span class="status error">Đã khóa</span>'}</div></div>`+
  `<form data-form="account-edit" class="fields" data-had-admin="${u.roles.includes('admin')?'1':'0'}">${hidden('uid',u.id)}<div class="field full"><label for="edit_full_name">Họ tên</label><input id="edit_full_name" name="full_name" value="${esc(u.full_name)}" required></div>${roleChecks(u.roles,'edit')}<div class="wide"><button class="btn">Lưu họ tên và quyền</button><p class="hint">Đổi quyền sẽ đăng xuất mọi phiên cũ của người đó.${ui.controlled_drugs?'':' Quyền thuốc kiểm soát hiện có được giữ nguyên.'}</p></div></form>`+
  practitionerForm(practitioner,practitioners.scopes)+`<form data-form="account-lock" class="fields">${hidden('uid',u.id)}${hidden('active',u.active?'0':'1')}<div class="wide"><button class="${u.active?'btn danger':'btn'}">${u.active?'Khóa tài khoản':'Mở khóa tài khoản'}</button><p class="hint">Khóa/mở chỉ đổi trạng thái, giữ nguyên mọi quyền.</p></div></form>`+
  `<form data-form="account-reset" class="fields">${hidden('uid',u.id)}${field('Mật khẩu mới (ít nhất 12 ký tự)','password','password','',true)}<div class="wide"><button class="ghost">Đặt lại mật khẩu</button></div></form>`:empty('Chọn một nhân viên để sửa họ tên, quyền, khóa/mở hoặc đặt lại mật khẩu.');
 return {html:`<button type="button" data-s2d-catalog>Danh mục mẫu siêu âm / X-quang</button>`+head+certWarnings+card(create,'Tạo tài khoản')+card(pick+edit,'Sửa tài khoản')+card(t(users.map(x=>`<tr><td>${esc(x.username)}</td><td>${esc(x.full_name)}</td><td>${x.roles.map(r=>esc(roles[r])).join(', ')}</td><td>${x.active?'Hoạt động':'Đã khóa'}</td></tr>`),['Tài khoản','Họ tên','Quyền','Trạng thái']),'Nhân viên'),
  after(){if(u&&$('account_choose'))$('account_choose').value=String(u.id)}}}
// Ô chọn vai trò: không chọn sẵn gì khi tạo mới; khi sửa thì đánh dấu đúng quyền hiện có.
function roleChecks(current,prefix){
 const base=Object.entries(roles).filter(([r])=>!r.startsWith('controlled_')&&r!=='stock_owner'),extra=Object.entries(roles).filter(([r])=>r.startsWith('controlled_'));
 const box=([r,n])=>`<label class="check"><input type="checkbox" name="roles" value="${r}" ${current.includes(r)?'checked':''}> ${esc(n)}</label>`;
 return `<fieldset class="field full roles"><legend>Vai trò (chọn ít nhất một)</legend>${base.map(box).join('')}</fieldset>`+
  `<fieldset class="field full roles"><legend>Quyền phụ kho thuốc</legend>${box(['stock_owner',roles.stock_owner])}</fieldset>`+
  (ui.controlled_drugs?`<fieldset class="field full roles"><legend>Quyền phụ thuốc kiểm soát</legend>${extra.map(box).join('')}</fieldset>`:'')+
  `<div class="approve-box hidden wide" data-admin-confirm><label class="check"><input type="checkbox" name="confirm_admin" value="1"> <b>Tôi xác nhận <span data-admin-verb>cấp</span> quyền Quản trị</b> (toàn quyền tài khoản, cài đặt, nhật ký).</label></div>`}
// Cấp hoặc bỏ quyền Quản trị phải đánh dấu ô xác nhận ngay trong trang.
function adminChange(form){const had=form.dataset.hadAdmin==='1',has=!!form.querySelector('[name="roles"][value="admin"]:checked');
 const box=form.querySelector('[data-admin-confirm]');if(box){box.classList.toggle('hidden',had===has);box.querySelector('[data-admin-verb]').textContent=has?'cấp':'bỏ';if(had===has)box.querySelector('[name="confirm_admin"]').checked=false}
 return had!==has}
const SETTINGS=[['block_practitioner_scope','Chặn duyệt ngoài phạm vi chuyên môn','Mặc định tắt: vẫn duyệt nhưng hiện cảnh báo và ghi nhật ký. Bật sẽ chặn ở API.'],['advance_payment','Ứng trước tiền','Thu ngân nhận tiền trước khi có chỉ định hoặc cấp thuốc.'],['addendum','Phụ lục đính chính','Bác sĩ bổ sung hồ sơ đã khóa, quản lý duyệt.'],['controlled_drugs','Thuốc kiểm soát đặc biệt','Kê, duyệt, nhập, cấp và sổ theo dõi thuốc kiểm soát.']];
async function settingsScreen(){await loadUi();
 const [provinces,profile,accounts]=await Promise.all([api('/patient-catalog?kind=province&limit=100'),api('/clinic-profile'),api('/accounts')]);
 const clinic=card(`<form data-form="clinic-profile" class="fields">${[['name','Tên phòng khám'],['governing_body','Cơ quan chủ quản'],['address','Địa chỉ'],['phone','Điện thoại'],['email','Email']].map(([key,label])=>field(label,'clinic_'+key).replace('type="text"',`type="text" value="${esc(profile[key])}" maxlength="${key==='address'?500:key==='phone'?100:250}"`)).join('')}<div class="wide"><button class="btn">Lưu thông tin phòng khám</button></div></form>`,'Thông tin phòng khám');
 const signatures=card(`<form data-form="user-signature" class="fields">${selectField('Tài khoản nhận chữ ký','signature_user_id',accounts.map(x=>[x.id,x.full_name+' · '+x.username]))}<div class="field"><label for="signature_file">Ảnh chữ ký PNG/JPG (tối đa 300 KB)</label><label for="signature_file" class="price-file-picker"><span class="ghost">Chọn ảnh PNG/JPG</span><input id="signature_file" name="signature_file" type="file" accept="image/png,image/jpeg" aria-label="Chọn ảnh PNG/JPG" required></label><span id="signature-file-name" class="muted">Chưa chọn ảnh</span></div><div class="wide"><button class="btn">Tải lên chữ ký</button><button type="button" class="ghost" data-action="view-user-signature">Xem chữ ký tài khoản đã chọn</button><p class="hint">Lưu trên máy chủ và có trong bản sao lưu. Chờ S2b: chưa chèn chữ ký vào phiếu in.</p></div><div class="wide" id="signature-preview"></div></form>`,'Ảnh chữ ký');
 const warn=ui.source&&ui.source!=='file'?`<div class="notice">${ui.source==='missing'?'Chưa có tệp cài đặt trên máy chủ':'Tệp cài đặt trên máy chủ bị hỏng'}: đang dùng giá trị mặc định. Kiểm tra rồi bấm Lưu cài đặt để ghi lại.</div>`:'';
 return warn+card(`<form data-form="ui-settings" class="settings">${selectField('Tỉnh / thành mặc định của phòng khám','default_province_code',[['','— Chưa đặt —'],...provinces.map(x=>[x.code,x.name])]).replace('value="'+esc(ui.default_province_code||'')+'"','value="'+esc(ui.default_province_code||'')+'" selected')}${SETTINGS.map(([k,label,hint])=>`<label class="switch"><input type="checkbox" name="${k}" ${ui[k]?'checked':''}><span><b>${esc(label)}</b><small>${esc(hint)}</small></span></label>`).join('')}<button class="btn">Lưu cài đặt</button><p class="hint">Cài đặt chặn phạm vi áp dụng tại API duyệt kết quả. Các công tắc chức năng khác điều khiển hiển thị; quyền trên máy chủ giữ nguyên.</p></form>`,'Chức năng phụ')+clinic+signatures}
function passwordPage(){return `<div class="r2-password"><section class="management-heading"><b>${esc(auth.user.name)}</b><h1>Đổi mật khẩu</h1><p>Mật khẩu riêng, ít nhất 12 ký tự. Không dùng chung với tài khoản khác.</p></section>`+card(`<form data-form="password" class="fields" novalidate><h2 class="wide">1 · Mật khẩu hiện tại</h2>${field('Mật khẩu hiện tại','current_password','password','',true)}<h2 class="wide">2 · Mật khẩu mới</h2>${field('Mật khẩu mới (ít nhất 12 ký tự)','new_password','password','',true)}${field('Nhập lại mật khẩu mới','confirm_password','password','',true)}<div class="wide r2-checks" aria-live="polite"><span data-r2-check="length">Đủ 12 ký tự</span><span data-r2-check="different">Khác mật khẩu cũ</span><span data-r2-check="match">Hai ô khớp</span></div><div class="wide"><button class="btn">Đổi mật khẩu và đăng xuất các phiên</button></div></form>`,'Đổi mật khẩu cá nhân')+'</div>'}


// ---------- Biểu mẫu, sinh hiệu ----------
function setVitals(text){const vt=parseVitals(text);for(const [k] of VITALS){const el=$('v_'+k);if(el)el.value=vt[k]||''}if($('v_note'))$('v_note').value=vt.note||'';vitalsFlags()}
function setClinicalForm(data){for(const name of ['chief_complaint','history','diagnosis','treatment']){const el=document.querySelector(`[data-form="clinical"] [name="${name}"]`);if(el)el.value=data[name]||'';}
 const fu=document.querySelector('[data-form="clinical"] [name="follow_up"]');if(fu)fu.value=data.follow_up?showDay(data.follow_up):'';setVitals(data.vitals)}
const actionKeys=new Map();
function actionFingerprint(kind,body) {
 return kind+JSON.stringify(body);
}
async function keyed(kind,path,body,keyName='request_key'){
 const fingerprint=actionFingerprint(kind,body), storageKey='md_stock_key_'+kind;
 const persist=kind==='stock-receipt'||kind==='stock-issue';
 if(persist){
  try{const saved=JSON.parse(sessionStorage.getItem(storageKey)||'null');if(saved&&saved.fingerprint===fingerprint)actionKeys.set(fingerprint,saved.key)}catch(e){/* Bộ nhớ phiên có thể bị chặn. */}
 }
 if(!actionKeys.has(fingerprint))actionKeys.set(fingerprint,requestId());
 if(persist){try{sessionStorage.setItem(storageKey,JSON.stringify({fingerprint,key:actionKeys.get(fingerprint)}))}catch(e){/* Giữ mã trong bộ nhớ trang. */}}
 const result=await api(path,{method:'POST',body:{...body,[keyName]:actionKeys.get(fingerprint)}});
 if(path==='/payments'&&!Number.isSafeInteger(result?.id)){
  throw Object.assign(new Error('Máy chủ không trả được số phiếu thu'),{status:502});
 }
 actionKeys.delete(fingerprint);
 if(persist){try{const saved=JSON.parse(sessionStorage.getItem(storageKey)||'null');if(saved&&saved.fingerprint===fingerprint)sessionStorage.removeItem(storageKey)}catch(e){/* Không ảnh hưởng kết quả lưu. */}}
 return result;
}

async function recordCashierPayment(form,body,trigger) {
 if(cashierReadOnly.matches)return false;
 const {visit_id:vid,amount,method}=body;
 const kind=form.dataset.form;
 const fingerprint=actionFingerprint(kind,body);
 const pending=cashierUncertain.get(vid);
 if(pending&&pending.fingerprint!==fingerprint){
  throw new Error('Chưa rõ đã thu chưa — kiểm tra lại. Hãy dùng số tiền và hình thức của lần gửi trước, hoặc tải lại lượt để kiểm tra phiếu mới.');
 }
 const record=form.closest('[data-queue-detail]');
 let result,needsReload=false;
 const accepted=await openSharedDialog({
  title:body.prepayment?'Xác nhận nhận ứng trước':'Xác nhận thu tiền',
  message:`Người bệnh ${record.dataset.patient} · Lượt #${vid} · ${money(amount)} · ${vi(method)}`,
  confirmLabel:'Xác nhận đã thu '+money(amount),trigger,returnOnReload:true,
  async run(){
   if(cashierReadOnly.matches)throw new Error('Mở trên máy tính để thu tiền');
   try{
    result=await keyed(kind,'/payments',body,'idempotency_key');
   }catch(error){
    if((error.network&&!error.unsent)||error.status>=500){
     cashierUncertain.set(vid,{fingerprint,key:actionKeys.get(fingerprint),body});
     needsReload=true;
     throw Object.assign(new Error('Chưa rõ đã thu chưa — kiểm tra lại'),{reload:true});
    }
    if(/vượt trần/.test(error.message)){
     form.dataset.forceCap='1';
     capCheck(form);
    }else if(error.status===409){
     needsReload=true;
     throw Object.assign(new Error('Lượt này vừa được cập nhật ở máy khác. '+error.message),{reload:true});
    }else if(error.status===403){
     error.message='Tài khoản của bạn không có quyền làm việc này.';
    }
    throw error;
   }
  }
 });
 if(accepted){
  cashierUncertain.delete(vid);
  cashierNotice={vid,id:result.id};
 }else if(!needsReload){
  return false;
 }
 cleanDraft(form);
 await render();
 const feedback=$('workspace').querySelector('.cashier-feedback');
 feedback?.focus();
 if(accepted){
  const receiptKind=feedback?.dataset.kind||result.kind;
  const prefix=body.prepayment?'Đã nhận tiền ứng trước':receiptKind==='provisional'?'Đã thu tạm':'Đã thu tiền';
  notify(prefix+' · '+(feedback?.textContent.replace('Đã ghi nhận · ','')||'Phiếu thu #'+result.id),false,6000);
 }
 return accepted;
}

// Mỗi thao tác trả về câu thông báo; màn hình được tải lại xong mới hiện thông báo.
async function handleForm(form,trigger){const kind=form.dataset.form;const f=new FormData(form);const value=k=>String(f.get(k)||'').trim();const num=k=>Number(value(k));let msg='';
 if(kind==='login'){
  const res=await api('/login',{method:'POST',body:{username:value('username'),password:value('password')}});auth={token:res.access_token,user:res.user};selectedRole=null;uiLoaded=false;if(res.access_token)sessionStorage.setItem('md_token',res.access_token);active=null;await render();notify('Đăng nhập thành công');return;}
 if(kind==='clinic-profile'){
  const body={};for(const key of ['name','governing_body','address','phone','email'])body[key]=value('clinic_'+key);
  await api('/clinic-profile',{method:'PUT',body});await render();notify('Đã lưu thông tin phòng khám');return;
 }
 if(kind==='cashier-lookup'){
  const vid=num('cash_ksk_visit');
  if(!Number.isSafeInteger(vid)||vid<1)throw new Error('Nhập mã lượt KSK hợp lệ');
  const state=await cashierSettlement(vid);
  if(!state.cashier.ksk_package)throw new Error('Lượt này không phải lượt KSK');
  sel.cashVisit=sel.cashLookup=vid;
  queueSelection={page:active,id:vid,selector:'#cash_ksk_visit'};
  await render();
  return;
 }
 if(kind==='user-signature'){
  const image=f.get('signature_file');if(!image?.size)throw new Error('Chọn ảnh chữ ký PNG/JPG');
  if(image.size>300*1024)throw new Error('Ảnh chữ ký không được vượt quá 300 KB');
  const body=new FormData();body.append('file',image);
  await api('/users/'+num('signature_user_id')+'/signature',{method:'PUT',body,isFile:true});
  await render();notify('Đã lưu chữ ký trên máy chủ');return;
 }
 if(kind==='password'){if(!r2ValidatePassword(form)){form.querySelector('[aria-invalid=true]')?.focus();return false;}await api('/password',{method:'POST',body:{current_password:value('current_password'),new_password:value('new_password')}});sessionStorage.removeItem('md_token');selectedRole=null;renderLogin();notify('Đã đổi mật khẩu. Hãy đăng nhập lại');return;}
 if(kind==='mgr-visit-search'){const from=parseDay(value('vs_from'),'Từ ngày'),to=parseDay(value('vs_to'),'Đến ngày');if(from&&to&&from>to)throw new Error('Từ ngày phải trước hoặc bằng Đến ngày');
  mgrSearch={date_from:from||'',date_to:to||'',q:value('vs_q'),status:value('vs_status'),money:value('vs_money'),page:1};sel.mgrVisit=null;await render();return;}
 if(kind==='manual-report'){manualReportDay=value('report_day');parseDay(manualReportDay);await render();return;}
 if(kind==='doctor-filter'){sel.doctorDay=parseDay(value('doctor_day'));sel.doctorQuery=value('doctor_query');await render();return;}
 if(kind==='allergies'){
  const state=value('allergy_state'),text=value('allergy_text');
  if(state==='known'&&!text)throw new Error('Cần ghi tên thuốc / phản ứng đã biết');
  const body={allergies:state==='none'?'Không dị ứng':state==='unknown'?null:text};
  if(form.elements.visit_id)body.visit_id=num('visit_id');
  await api('/patients/'+num('patient_id')+'/allergies',{method:'PUT',body});
  selectedReceptionAllergy=null;
  $('m0-dialog')?.close();
  await render();
  notify('Đã lưu dị ứng thuốc');
  return;
 }
 if(kind==='close-abandoned'){try{await api('/visits/'+num('visit_id')+'/close-abandoned',{method:'POST',body:{reason:value('close_reason'),note:value('close_note')}});}catch(error){if(error.message.includes('hủy/hoàn')){showM0Dialog('<h2>Lượt đã phát sinh phí; hãy gửi yêu cầu hủy lượt cho Quản lý</h2><p>Vai trò hiện tại không có quyền tạo yêu cầu hủy lượt. Liên hệ Quản lý xử lý theo quy trình hiện có.</p>');return;}throw error;}$('m0-dialog')?.close();sel.visit=null;await render();notify('Đã đóng lượt bỏ dở');return;}
 if(kind==='patient-search'){sel.patientQuery=value('q');await render();return;}
 if(kind==='price-preview'){
  pricePreview=null;priceResult=null;const picked=f.get('price_file');priceFile=picked?.name?picked:priceFile;
  if(!priceFile||!priceFile.name.toLowerCase().endsWith('.xlsx'))throw new Error('Chỉ nhận tệp .xlsx');
  if(priceFile.size>2*1024*1024)throw new Error('Tệp vượt giới hạn 2 MB');
  const selected=priceFile,preview=await uploadPriceFile();if(priceFile!==selected)return;
  pricePreview=preview;await render();notify('Đã kiểm tra tệp; hãy xem từng dòng',false,6000);return;
 }
 if(kind==='manual-price'||kind==='manual-price-change'){await keyed(kind,'/charges/'+num('charge_id')+(kind==='manual-price'?'/manual-price':'/manual-price-requests'),{amount:num('amount'),description:value('description'),...(kind==='manual-price-change'?{reason:value('reason')}:{})});await render();notify(kind==='manual-price'?'Đã nhập giá khoản phải thu':'Đã gửi đề nghị sửa giá, chờ quản lý duyệt');return;}
 if((kind==='service'||kind==='service-update')&&value('price_at_collection')!=='1'&&!value('price'))throw new Error('Giá cố định không được để trống; nhập 0 nếu giá bằng 0 hoặc chọn Giá nhập khi thu');
 if(kind==='service'){await api('/catalog/services',{method:'POST',body:{name:value('name'),price:value('price_at_collection')==='1'?null:num('price'),price_at_collection:value('price_at_collection')==='1',category:value('category')}});msg='Đã thêm dịch vụ';}
 else if(kind==='medicine-price'){await api('/medicines/'+num('medicine_id')+'/price',{method:'PUT',body:{unit_price:num('unit_price')}});msg='Đã đặt giá thuốc';}
 else if(kind==='medicine'){await api('/catalog/medicines',{method:'POST',body:{name:value('name'),base_unit:value('base_unit'),...(f.has('min_stock')?{min_stock:value('min_stock')===''?null:num('min_stock')}: {})}});msg='Đã thêm thuốc/vật tư';}
 else if(kind==='account'){const picked=f.getAll('roles').map(String);if(!picked.length)throw new Error('Chọn ít nhất một vai trò cho tài khoản mới');
  if(adminChange(form)&&!f.get('confirm_admin'))throw new Error('Đánh dấu ô xác nhận cấp quyền Quản trị trước khi tạo');
  await api('/accounts',{method:'POST',body:{username:value('username'),full_name:value('full_name'),password:value('password'),roles:picked}});msg='Đã tạo tài khoản riêng';}
 else if(kind==='account-edit'){const u=accountList.find(x=>x.id===num('uid'));if(!u)throw new Error('Không tìm thấy nhân viên');
  let picked=f.getAll('roles').map(String);if(!ui.controlled_drugs)picked=[...picked,...u.roles.filter(r=>r.startsWith('controlled_'))];
  if(!picked.length)throw new Error('Chọn ít nhất một vai trò');
  const body={};if(value('full_name')!==u.full_name)body.full_name=value('full_name');
  if([...picked].sort().join()!==[...u.roles].sort().join())body.roles=picked;
  if(!Object.keys(body).length)throw new Error('Chưa có thay đổi nào');
  if(adminChange(form)&&!f.get('confirm_admin'))throw new Error('Đánh dấu ô xác nhận '+(picked.includes('admin')?'cấp':'bỏ')+' quyền Quản trị trước khi lưu');
  await api('/accounts/'+u.id,{method:'PUT',body});msg=body.roles?'Đã cập nhật quyền và thu hồi các phiên cũ':'Đã cập nhật họ tên';}
 else if(kind==='account-lock'){const active=value('active')==='1';await api('/accounts/'+num('uid'),{method:'PUT',body:{active}});msg=active?'Đã mở khóa tài khoản, giữ nguyên quyền':'Đã khóa tài khoản, giữ nguyên quyền';}
 else if(kind==='account-reset'){await api('/accounts/'+num('uid')+'/password',{method:'POST',body:{password:value('password')}});msg='Đã đặt mật khẩu và thu hồi phiên';}
 else if(kind==='ui-settings'){const body={default_province_code:value('default_province_code')||null};for(const [k] of SETTINGS)body[k]=!!form.querySelector(`[name="${k}"]`).checked;ui=await api('/ui-settings',{method:'PUT',body});msg='Đã lưu cài đặt';}
 else if(kind==='patient-administrative'){const r=await api('/patients/'+num('patient_id')+'/administrative',{method:'PATCH',body:administrativeBody(value)});msg='Đã lưu hồ sơ hành chính. '+(r.warnings||[]).join(' ');if(r.warnings?.length)showM0Dialog('<h2>Cảnh báo trùng giấy tờ</h2><p>'+r.warnings.map(esc).join('<br>')+'</p>');}
 else if(kind==='child-details'){await api('/visits/'+num('visit_id')+'/child-details',{method:'PUT',body:{version:num('version'),weight_kg:value('weight_kg')?num('weight_kg'):null,escort_name:value('escort_name')||null,escort_relationship:value('escort_relationship')||null,escort_phone:value('escort_phone')||null}});msg='Đã lưu cân nặng và người đưa trẻ';}
 else if(kind==='practitioner'){const body={practice_scopes:f.getAll('practice_scopes')};for(const k of ['printed_name','printed_title','practice_license','certificate_provider','certificate_serial','certificate_expiry'])body[k]=value(k)||null;const r=await api('/practitioners/'+num('uid'),{method:'PUT',body});msg='Đã lưu hồ sơ người hành nghề';if(r.certificate_warning)showM0Dialog('<h2>Chứng thư số</h2><p>'+esc(r.certificate_warning)+'</p>');}
 else if(kind==='patient-catalog'){const fd=new FormData();if(f.get('file')?.size)fd.append('file',f.get('file'));fd.append('kind',value('catalog_kind'));if(f.get('file')?.size&&value('catalog_kind')==='all')throw new Error('Chọn Tỉnh/xã hoặc Dân tộc cho tệp cập nhật');const r=await api('/patient-catalog/import',{method:'POST',body:fd,isFile:true});msg='Đã nạp '+[r.provinces?r.provinces+' tỉnh':'',r.communes?r.communes.toLocaleString('vi-VN')+' xã':'',r.ethnicities?r.ethnicities+' dân tộc (kèm 2 lựa chọn ngoài danh mục)':''].filter(Boolean).join(', ')+'. Ngừng dùng: '+r.inactive+' mục.';}
 else if(kind==='patient'){const res=await api('/patients',{method:'POST',body:{full_name:value('full_name'),date_of_birth:parseDay(value('date_of_birth'),'Ngày sinh'),sex:value('sex'),phone:value('phone'),...administrativeBody(value),address:value('address')||null}});sel.patient=res.id;sel.receptionDraft=true;sel.patientQuery='';msg='Đã lưu bệnh nhân '+res.code+'. '+(res.warnings||[]).join(' ');if(res.warnings?.length)showM0Dialog('<h2>Cảnh báo trùng giấy tờ</h2><p>'+res.warnings.map(esc).join('<br>')+'</p>');}
 else if(kind==='visit'){if(!num('service_id')||!num('doctor_id'))throw new Error('Vui lòng chọn dịch vụ và bác sĩ hợp lệ');const res=await api('/visits',{method:'POST',body:{patient_id:num('patient_id'),doctor_id:num('doctor_id'),service_id:num('service_id')}});sel.patient=null;msg='Đã tiếp nhận lượt khám #'+res.id;}
 else if(kind==='appointment'){const day=parseDay(value('appt_day'),'Ngày hẹn');const tm=value('appt_time').match(/^(\d{1,2})[:hH.](\d{2})$/);if(!tm||+tm[1]>23||+tm[2]>59)throw new Error('Giờ hẹn nhập theo dạng giờ:phút, ví dụ 08:30');
  await api('/appointments',{method:'POST',body:{patient_id:num('patient_id'),doctor_id:num('doctor_id'),scheduled_at:`${day}T${tm[1].padStart(2,'0')}:${tm[2]}`,reason:value('reason')}});msg='Đã đặt lịch';}
 else if(kind==='clinical'){const payload={version:num('version')};for(const k of ['chief_complaint','history','diagnosis','treatment'])payload[k]=value(k);
  payload.vitals=composeVitals(value);payload.follow_up=parseDay(value('follow_up'),'Ngày hẹn tái khám');
  await api('/visits/'+num('visit_id')+'/clinical',{method:'PUT',body:payload});msg='Đã lưu phiếu khám';}
 else if(kind==='order'){const cls=await api('/cls-services');const service=cls.find(x=>x.id===num('service_id'));if(!service)throw Error('Dịch vụ chưa có trong bảng giá');const key=`${num('visit_id')}:${service.id}`;if(!pendingOrderKeys.has(key))pendingOrderKeys.set(key,requestId());await api('/orders',{method:'POST',body:{visit_id:num('visit_id'),category:service.category,service_id:service.id,request_key:pendingOrderKeys.get(key),defer_approval:value('defer_approval')==='1'}});pendingOrderKeys.delete(key);msg=value('defer_approval')==='1'?'Đã lưu nháp chỉ định, chưa phát sinh tiền':service.price_at_collection?'Đã lập chỉ định; khoản phải thu CHƯA CÓ GIÁ':'Đã lập chỉ định và ghi phí theo bảng giá';}
 else if(kind==='result'){await api('/orders/'+num('order_id')+'/result',{method:'PUT',body:{result_text:value('result_text'),version:num('result_version')}});sel.order=null;msg='Đã chuyển kết quả cho bác sĩ duyệt';}
 else if(kind==='attach'){const data=new FormData();data.set('file',f.get('attachment'));await api('/orders/'+num('attach_order')+'/attachment',{method:'POST',body:data,isFile:true});msg='Đã tải tệp kết quả';}
 else if(kind==='rx'){if(form.querySelector('[name="unit_id"]:disabled'))throw Error('Đang tải đơn vị thuốc, vui lòng chờ trước khi lưu');const items=[...form.querySelectorAll('.rx-line')].map(row=>({medicine_id:Number(row.querySelector('[name="medicine_id"]').value),quantity:Number(row.querySelector('[name="quantity"]').value),unit_id:Number(row.querySelector('[name="unit_id"]')?.value)||null,directions:row.querySelector('[name="directions"]').value.trim()}));await api('/prescriptions',{method:'POST',body:{visit_id:num('visit_id'),items,instructions:value('instructions'),follow_up:parseDay(value('rx_follow_up'),'Ngày hẹn tái khám')}});msg='Đã lưu đơn thuốc';}
 else if(kind==='nurse-vitals'){await api('/visits/'+num('visit_id')+'/vitals',{method:'PUT',body:{version:num('version'),vitals:composeVitals(value)}});msg='Đã lưu sinh hiệu';}
 else if(kind==='assign-nurse'){await api('/visits/'+num('visit_id')+'/nurses',{method:'POST',body:{nurse_id:num('nurse_id')}});msg='Đã phân công điều dưỡng';}
 else if(kind==='nursing-task'){await keyed(kind,'/visits/'+num('visit_id')+'/nursing-tasks',{nurse_id:num('nurse_id'),content:value('content')});msg='Đã giao y lệnh';}
 else if(kind==='care-note'){await keyed(kind,'/visits/'+num('visit_id')+'/care-notes',{content:value('content')});msg='Đã lưu ghi nhận chăm sóc';}
 else if(kind==='addendum'){await api('/visits/'+num('visit_id')+'/addenda',{method:'POST',body:{reason:value('reason'),content:value('content')}});msg='Đã gửi phụ lục chờ quản lý duyệt';}
 else if(kind==='stock-receipt'){
  const body={medicine_id:num('medicine_id'),lot_number:value('lot_number'),expiry_date:parseDay(value('expiry_date'),'Hạn sử dụng'),quantity:num('quantity'),supplier:value('supplier'),invoice_no:value('invoice_no'),invoice_date:parseDay(value('invoice_date'))};
  if(stockMoneyAllowed()){body.unit_cost=value('unit_cost')===''?null:num('unit_cost');body.vat_rate=value('vat_rate')===''?null:num('vat_rate');}
  const result=await keyed(kind,'/stock/receipts',body);stockState.receipt=result.id;sel.rxSection='r5-receipt';msg='Đã lưu phiếu nhập '+result.document_no;
 }
 else if(kind==='stock-issue'){
  const result=await keyed(kind,'/stock/issues',{medicine_id:num('medicine_id'),quantity:num('quantity'),purpose:value('purpose'),reason:value('reason'),recipient:value('recipient'),lot_id:value('lot_id')?num('lot_id'):null});
  stockState.issue=result.id;sel.rxSection='r5-issue';msg='Đã lưu phiếu xuất '+result.document_no;
 }
 else if(kind==='s2b-legacy-cost'){
  await api('/stock/lots/'+num('lot_id')+'/cost',{method:'PUT',body:{unit_cost:num('unit_cost'),reason:value('reason')}});msg='Đã bổ sung giá lô cũ và ghi nhật ký';
 }
 else if(kind==='s2b-minimum'){
  await api('/medicines/'+num('medicine_id')+'/min-stock',{method:'PUT',body:{min_stock:value('min_stock')===''?null:num('min_stock')}});msg='Đã đặt tồn tối thiểu';
 }
 else if(kind==='s2b-period'){
  const query=new URLSearchParams();
  if(value('period')==='range'){query.set('date_from',parseDay(value('date_from'))||'');query.set('date_to',parseDay(value('date_to'))||'');}
  else if(value('period')==='quarter'){query.set('quarter',value('quarter'));query.set('year',value('year')||String(new Date().getFullYear()));}
  else if(value('month'))query.set('month',value('month'));
  stockState.query='?'+query.toString();sel.rxSection='r5-report';await render();return;
 }
 else if(kind==='payment'){
  if(r5PaymentChange(form))throw new Error('Khách đưa chưa đủ');
  if(capCheck(form)&&!f.get('confirm_over_limit'))throw new Error('Thu tạm vượt trần: đánh dấu ô xác nhận trong trang rồi thu lại');
  return recordCashierPayment(form,{visit_id:num('visit_id'),amount:num('amount'),method:value('method'),external_ref:value('external_ref')||null,
   confirm_over_limit:!!f.get('confirm_over_limit')},trigger);
 }
 else if(kind==='advance'){
  return recordCashierPayment(form,{visit_id:num('visit_id'),amount:num('amount'),method:value('method'),prepayment:true},trigger);
 }
 else if(kind==='adjustment'){const body={visit_id:num('visit_id'),kind:value('kind'),amount:num('amount'),payment_id:value('payment_id')?num('payment_id'):null,reason:value('reason')};
  const box=form.querySelector('[data-adjust-confirm]'),summary=`${vi(body.kind)} ${money(body.amount)} cho ${form.dataset.patient}, lượt #${body.visit_id}`;
  if(form.dataset.confirmed!==summary+body.reason){if(!(body.amount>0))throw new Error('Nhập số tiền');
   box.innerHTML=`<b>Kiểm tra trước khi gửi:</b> ${esc(summary)}. Lý do: ${esc(body.reason)}. Đúng thì bấm <b>Xác nhận gửi đề nghị</b>.`;box.classList.remove('hidden');
   form.dataset.confirmed=summary+body.reason;form.querySelector('button.btn').textContent='Xác nhận gửi đề nghị';return false;}
  await api('/adjustments',{method:'POST',body});msg='Đã gửi đề nghị '+summary+' cho quản lý duyệt';}
 else if(kind==='reprice'){
  const id=num('charge_id'),amount=num('amount');
  const previous=JSON.parse(form.dataset.prices)[id];
  if(!await openSharedDialog({
   title:'Điều chỉnh khoản phải thu #'+id+'?',
   message:`Người bệnh ${form.dataset.patient} · Giá cũ ${money(previous)} · Giá mới ${money(amount)}. Thay đổi được ghi vào nhật ký.`,
   confirmLabel:'Điều chỉnh giá',run:()=>keyed(kind,'/charges/'+id+'/reprice',{amount,reason:value('reason')})
  }))return false;
  msg='Đã điều chỉnh giá, có nhật ký';
 }
 else if(kind==='unit'){await api('/medicines/'+num('medicine_id')+'/units',{method:'POST',body:{name:value('name'),base_factor:num('base_factor')}});msg='Đã thêm đơn vị quy đổi';}
 else if(kind==='service-update'){await api('/catalog/services/'+num('service_id'),{method:'PUT',body:{code:value('code'),name:value('name'),price:value('price_at_collection')==='1'?null:num('price'),price_at_collection:value('price_at_collection')==='1',active:value('active')==='1',category:value('category')}});msg='Đã cập nhật dịch vụ';}
 else if(kind==='return'){await keyed(kind,'/dispensations/'+num('dispensation_id')+'/returns',{items:[{dispensation_item_id:num('item_id'),quantity:num('quantity')}],reason:value('reason')});msg='Đã gửi phiếu trả thuốc chờ quản lý duyệt';}
 else if(kind==='cancel-visit'){if(!await openSharedDialog({title:'Hủy lượt khám #'+num('visit_id')+'?',message:'Người bệnh '+form.dataset.patient+' · Tổng phải thu '+form.dataset.total+'. Lượt khám sẽ rời hàng chờ.',confirmLabel:'Hủy lượt khám',reasonLength:8,reasonMax:500,reasonLabel:'Lý do hủy lượt',run:reason=>api('/visits/'+num('visit_id')+'/cancel',{method:'POST',body:{reason}})}))return false;msg='Đã hủy lượt khám';}
 else if(kind==='controlled-medicine'){await api('/catalog/medicines',{method:'POST',body:{code:value('code'),name:value('name'),base_unit:value('base_unit'),controlled:true}});msg='Đã thêm thuốc kiểm soát';}
 else if(kind==='controlled-price'){await api('/medicines/'+num('medicine_id')+'/price',{method:'PUT',body:{unit_price:num('unit_price'),reason:value('reason')}});msg='Đã duyệt giá thuốc kiểm soát';}
 else if(kind==='controlled-approve'){await api('/prescriptions/'+num('prescription_id')+'/controlled-approval',{method:'POST',body:{reason:value('reason'),register_ref:value('register_ref')}});msg='Đã duyệt đơn thuốc kiểm soát';}
 else if(kind==='controlled-receipt'){await keyed(kind,'/controlled-receipts',{medicine_id:num('medicine_id'),lot_number:value('lot_number'),expiry_date:parseDay(value('expiry_date')),quantity:num('quantity'),reason:value('reason'),register_ref:value('register_ref')});msg='Đã gửi đề nghị nhập thuốc kiểm soát';}
 await render();notify(msg,false,6000);}
async function downloadPdfReceipt(id){const r=await fetch(`/api/print/receipt/${id}`,{headers:authHeader()});if(!r.ok){const m=await r.json().catch(()=>({detail:'Lỗi xuất chứng từ'}));throw new Error(m.detail)}const blob=await r.blob();if(blob.type!=='application/pdf')throw new Error('Không nhận được PDF');const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=`MinhDuc_PhieuThu_${id}.pdf`;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);notify('Đã tạo phiếu thu PDF');}
const PICK={'reception-visit':'receptionVisit',visit:'visit','nurse-visit':'nurseVisit',order:'order',dispense:'dispense',cash:'cashVisit','cash-settlement':'cashVisit','financial-visit':'financialVisit',patient:'patient','mgr-visit':'mgrVisit','pharmacy-rx':'pharmacyRx'};
async function loadDoctorHistory(vid) {
 const panel=$('patient-history');
 const rows=await api('/visits/'+vid+'/patient-history');
 if(!panel?.isConnected)return;
 panel.innerHTML=card(t(rows.map(v=>`<tr><td>${showDay(v.created_at)}</td><td>${esc(v.diagnosis||'Chưa có')}${v.adjusted_after_close?'<p class="notice">'+M5.afterCloseLabel+'</p>':''}</td><td>${v.prescriptions.map(r=>esc(r.drug_lines)).join('<br>')}</td><td>${v.results.map(r=>esc(r.name)+': '+esc(r.result_text)).join('<br>')}</td></tr>`),['Ngày khám','Chẩn đoán','Đơn thuốc','Kết luận CLS']),'Lịch sử khám trong phạm vi phân quyền');
 labelTables(panel);
}

async function navigateDoctorTab(target) {
 const section=$('doctor-'+target);
 if(!section)return;
 sel.doctorTab=target;
 sel.doctorTabVisit=sel.visit;
 document.querySelector('.r3-layout').dataset.r3Tab=target;
 document.querySelectorAll('.doctor-section').forEach(panel=>{panel.hidden=panel!==section;});
 document.querySelectorAll('.doctor-tabs button').forEach(button=>button.setAttribute('aria-current',String(button.dataset.target===target)));
 section.style.scrollMarginTop=stickyOffset()+'px';
 section.scrollIntoView({block:'start'});
 if(target==='history')await loadDoctorHistory(sel.visit);
}
async function reviewDecision(element,approve) {
 const {action,id,visit,patient,reviewKind,amount,order,oldPrice,newPrice,dispensation,lot,quantity,deduction}=element.dataset;
 const commands={
  'review-manual-price':['sửa giá nhập tay','/manual-price-requests/', 'Đã xử lý đề nghị sửa giá nhập tay',true],
  'review-adjustment':[reviewKind==='refund'?'hoàn tiền':'giảm phí','/adjustments/','Đã xử lý đề nghị',true],
  'review-cancel':['hủy chỉ định','/orders/cancellation-requests/','Đã xử lý yêu cầu hủy'],
  'review-addendum':['phụ lục hồ sơ','/visits/addenda/','Đã xử lý phụ lục hồ sơ'],
  'review-return':['phiếu trả thuốc','/medication-returns/','Đã xử lý phiếu trả thuốc',true],
  'review-controlled-receipt':['phiếu nhập kiểm soát','/controlled-receipts/','Đã xử lý phiếu nhập kiểm soát']
 };
 const [task,path,success,financial]=commands[action];
 const body=financial?financialReviewBody(element,approve):{approve};
 const label=(approve?'Duyệt ':'Từ chối ')+task;
 const details=[`Đề nghị #${id}.`];
 if(visit){
  const person=patient||(await api('/manager/visits/'+visit)).visit.patient_name;
  details.push(`Người bệnh ${person} · Lượt #${visit}.`);
 }
 if(action==='review-adjustment')details.push('Số tiền '+money(Number(amount))+'.');
 if(action==='review-manual-price')details.push('Giá cũ '+money(Number(oldPrice))+' · Giá mới '+money(Number(newPrice))+'.');
 if(action==='review-cancel'){
  const charges=await api('/charges/'+visit);
  const charge=charges.find(line=>line.source_type==='order'&&line.source_id===Number(order)&&!line.void_reason);
  const price=charge?(charge.amount==null?'chưa có giá':money(charge.amount)):'chưa ghi phí';
  details.push(`Chỉ định #${order} · Khoản phí ${price}.`);
 }
 if(action==='review-return'){
  details.push(`Phiếu cấp #${dispensation}.`,deduction===''?'Chưa tính được số tiền':`Số tiền giảm trừ: ${money(deduction)}.`);
 }
 if(action==='review-controlled-receipt')details.push(`Lô ${lot} · Số lượng ${quantity}.`);
 if(body.reason)details.push('Lý do tự duyệt: '+body.reason);
 const accepted=await openSharedDialog({
  title:label+'?',message:details.join(' '),confirmLabel:label,trigger:element,
  run:()=>api(path+id+'/review',{method:'POST',body})
 });
 return accepted?success:'';
}

async function handleClick(element){const action=element.dataset.action,id=Number(element.dataset.id),approve=element.dataset.value==='approve';let msg='';
 if(action==='r4-reload'){await render();return;}
 if(action==='close-m0-dialog'){const panel=$('m0-dialog');if(panel&&await canLeave(panel)&&panel.open)panel.close();return;}
 if(action==='catalog-pick'){chooseCatalog(element);return;}
 if(action==='patient-details'){const p=await api('/patients/'+id);showM0Dialog('<h2>Hồ sơ hành chính · '+esc(p.full_name)+'</h2>'+stats([['Giấy tờ',esc(p.document_number||p.citizen_id||'Không có')],...ADMIN_FIELDS.map(([k,l])=>[l,esc(p[k]||'Chưa khai')]),['Địa chỉ cũ',esc(p.address||'Chưa khai')]]));return;}
 if(action==='edit-allergies'){const vid=sel.visit,patient=await api('/patients/'+id);if(active!=='doctor'||sel.visit!==vid)return;showM0Dialog('<h2>Dị ứng thuốc · '+esc(patient.full_name)+' ('+esc(patient.code)+')</h2>'+allergyEditor(patient,element.dataset.visitId),element);setAllergyState(patient);drafts.delete($('m0-dialog').querySelector('form'));rememberDrafts($('m0-dialog'));return;}
 if(action==='close-abandoned'){showM0Dialog(`<h2>Đóng lượt bỏ dở #${id}</h2><p>Lượt có tiền thu, khoản phí hoặc thuốc đã cấp phải qua quy trình hủy/hoàn hiện có.</p><form class="fields" data-form="close-abandoned">${hidden('visit_id',id)}${selectField('Lý do bắt buộc','close_reason',[['Người bệnh bỏ về','Người bệnh bỏ về'],['Tạo nhầm','Tạo nhầm'],['Khác','Khác (phải ghi chú)']])}${textarea('Ghi chú','close_note')}<div class="wide"><button class="btn-danger">Xác nhận đóng lượt</button></div></form>`);return;}
 if(action==='doctor-tab'||action==='doctor-jump'){await navigateDoctorTab(element.dataset.target);return}
 if(action==='price-template'){
  const r=await fetch('/api/catalog/services/import/template',{headers:authHeader()});if(!r.ok)throw new Error('Không tải được tệp mẫu');
  const url=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=url;a.download='BANG_GIA.xlsx';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);return;
 }
 if(action==='price-confirm'){
  if(!pricePreview?.can_confirm||!priceFile)throw new Error('Cần xem trước tệp trước khi xác nhận');
  element.disabled=true;$('price-file').disabled=true;
  try{priceResult=await uploadPriceFile(true);pricePreview=null;priceFile=null;await render();notify('Đã nhập bảng giá');}
  finally{if($('price-file'))$('price-file').disabled=false}return;
 }
 if(action==='navigate'){queueSelection=null;active=element.dataset.page;uiLoaded=false;await render();return}
 if(action==='queue-back'){await returnToQueue();return;}
 if(action==='pick'){
  const kind=element.dataset.kind;
  if(kind==='lab-report')await M5.open(element);
  else sel[PICK[kind]]=id;
  if(kind==='reception-visit')sel.patient=Number(element.dataset.patientId);
  if(kind==='patient')sel.receptionVisit=null;
  if(kind==='patient'||kind==='reception-visit')sel.receptionDraft=false;
  if(QUEUE_PAGES.has(active)&&(element.matches('.queue-person')||kind==='patient')){
   const detailId=kind==='lab-report'?M5.selected:kind==='reception-visit'?sel.patient:id;
   const row=kind==='lab-report'?`[data-order="${Number(element.dataset.order)}"]`:`[data-id="${id}"]`;
   queueSelection={page:active,id:detailId,selector:`[data-action="pick"][data-kind="${kind}"]${row}`};
  }
  await render();
  const back=$('workspace').querySelector('[data-queue-detail] .queue-back');
  if(back?.getClientRects().length){window.scrollTo(0,0);back.focus();}
  else if(kind==='patient'||kind==='reception-visit')$('visit-step')?.scrollIntoView({block:'start'});
  else if(kind==='mgr-visit')$('mgr-visit-detail')?.scrollIntoView({block:'start'});
  else if(queueSelection?.selector&&queueSelection.page===active)document.querySelector(queueSelection.selector)?.focus({preventScroll:true});
  return;
 }
 if(action==='mgr-page'){mgrSearch.page=id;sel.mgrVisit=null;await render();return}
 if(action==='mgr-close'){closeMgrVisit();return}
 if(action==='tab'){sel[element.dataset.kind==='mgr'?'mgrTab':'adminTab']=element.dataset.tab;await render();return}
 if(action==='clear-search'){sel.patientQuery='';await render();return}
 if(action==='audit-prev'||action==='audit-next'){auditOffset=Math.max(0,auditOffset+(action==='audit-next'?100:-100));await render();return}
 if(action==='rx-page'){sel.rxOffset=id;await render();return}
 if(action==='cash-page'){sel.cashPage=id;await render();return}
 if(action==='s2b-filter'){
  stockState.filter=element.dataset.value;sel.rxSection='r5-stock';await render();return;
 }
 if(action==='s2b-export-stock'){
  await stockDownload('/stock/export.xlsx?stock_filter='+stockState.filter,'Ton_kho.xlsx');return;
 }
 if(action==='s2b-print-document'){
  const kind=element.dataset.kind,select=document.querySelector('[data-s2b-document="'+kind+'"]');
  await stockDownload('/stock/documents/'+kind+'/'+select.value+'/print',kind==='receipts'?'Phieu_nhap_01VT.pdf':'Phieu_xuat_02VT.pdf');return;
 }
 if(action==='s2b-report-export'){
  const fmt=element.dataset.format;
  await stockDownload('/reports/stock/export'+(stockState.query||'?')+(stockState.query?'&':'')+'fmt='+fmt,'Xuat_nhap_ton.'+fmt);return;
 }
 if(action==='export-receipt'){await downloadPdfReceipt(id);return}
 if(action==='export-form'){await exportMedicalForm(element.dataset.kind,element.dataset.id,element.dataset.format||'pdf');return}
 if(action==='file'){const r=await fetch('/api/orders/'+id+'/attachment',{headers:authHeader()});if(!r.ok)throw new Error('Không tải được tệp');const url=URL.createObjectURL(await r.blob());let a=document.createElement('a');a.href=url;a.download='ket_qua_mo_phong';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);return}
 if(action==='add-rx-row'){const med=prescribable(await api('/dispensable-medicines'));$('rx-items').insertAdjacentHTML('beforeend',rxItemRow(med));return}
 if(action==='remove-rx-row'){if(document.querySelectorAll('.rx-line').length>1)element.closest('.rx-line').remove();return}
 if(action.startsWith('review-')){
  msg=await reviewDecision(element,approve);
  if(!msg)return;
 }
 else if(action==='authorize-order'){await api('/orders/'+id+'/authorize',{method:'POST'});msg='Đã duyệt chỉ định và ghi phí';}
 else if(action==='approve'){const r=await api('/orders/'+id+'/approve',{method:'POST'});msg='Đã duyệt kết quả';if(r.warnings?.length)scopeWarnings.set(id,r.warnings.join(' '));}
 else if(action==='cancel-rx'){if(!await openSharedDialog({title:'Hủy đơn thuốc #'+id+'?',message:'Đơn chưa cấp sẽ không còn trong hàng chờ cấp thuốc.',confirmLabel:'Hủy đơn',reasonLength:8,run:reason=>api('/prescriptions/'+id+'/cancel',{method:'POST',body:{reason}})}))return;msg='Đã hủy đơn chưa cấp';}
 else if(action==='view-user-signature'){
  const account=document.querySelector('[name=signature_user_id]'),preview=$('signature-preview');
  const userId=account.value;
  const response=await fetch('/api/users/'+userId+'/signature',{headers:authHeader()});
  if(!response.ok){const error=await response.json();throw new Error(error.detail||'Không tải được chữ ký');}
  const blob=await response.blob(),image=document.createElement('img');
  const data=await new Promise((resolve,reject)=>{
   const reader=new FileReader();
   reader.onload=()=>{
    resolve(reader.result);
   };
   reader.onerror=()=>{
    reject(new Error('Không đọc được ảnh chữ ký'));
   };
   reader.readAsDataURL(blob);
  });
  image.alt='Chữ ký tài khoản đã chọn';image.className='signature-image';image.src=data;
  if(preview.isConnected&&account.value===userId)preview.replaceChildren(image);return;
 }
 else if(action==='dispense'){if(element.closest('#r5-rx-detail')?.hidden)return;if(!await openSharedDialog({title:'Cấp thuốc cho '+element.dataset.patient+' · đơn #'+id+'?',message:'Hệ thống sẽ xuất kho và ghi tiền thuốc.'+(element.dataset.allergies?'\nNgười bệnh dị ứng: '+element.dataset.allergies:''),confirmLabel:'Cấp thuốc',run:()=>api('/prescriptions/'+id+'/dispense',{method:'POST'})}))return;msg='Đã cấp thuốc và ghi tiền thuốc. Bấm "Tải PDF" để in đơn.';}
 else if(action==='complete-visit'){if(!await canLeave($('workspace')))return;if(!await openSharedDialog({title:'Hoàn tất và khóa phiếu khám #'+id+'?',message:'Phiếu khám sẽ được khóa. Muốn bổ sung sau khi khóa, hãy gửi phụ lục.',confirmLabel:'Khóa phiếu khám',run:()=>api('/visits/'+id+'/complete',{method:'POST',body:{version:Number(element.dataset.version)}})}))return;if(active==='doctor'){const v=await api('/visits/'+id);sel.doctorDay=parseDay(showDay(v.created_at).split(' ')[0]);}msg='Đã hoàn tất, khóa phiếu khám';}
 else if(action==='cancel-order'){if(!await openSharedDialog({title:'Đề nghị hủy chỉ định #'+id+'?',message:'Quản lý sẽ nhận đề nghị để xem xét hủy chỉ định.',confirmLabel:'Gửi đề nghị hủy',reasonLength:8,run:reason=>api('/orders/'+id+'/request-cancel',{method:'POST',body:{reason}})}))return;msg='Đã gửi quản lý duyệt hủy chỉ định';}
 else if(action==='execute-task'){
  if(!await openSharedDialog({
   title:'Ghi nhận thực hiện y lệnh #'+id+'?',message:'Nhập nội dung và kết quả thực hiện y lệnh.',
   confirmLabel:'Ghi nhận thực hiện',reasonLength:1,reasonLabel:'Nội dung, kết quả thực hiện',trigger:element,
   run:content=>api('/nursing-tasks/'+id+'/execute',{method:'POST',body:{content}})
  }))return;
  msg='Đã ghi nhận thực hiện y lệnh';
 }
 else if(action==='cancel-task'){if(!await openSharedDialog({title:'Hủy y lệnh #'+id+'?',message:'Điều dưỡng sẽ không tiếp tục thực hiện y lệnh này.',confirmLabel:'Hủy y lệnh',reasonLength:8,run:reason=>api('/nursing-tasks/'+id+'/cancel',{method:'POST',body:{reason}})}))return;msg='Đã hủy y lệnh';}
 else if(action==='reverse-discount'){if(!await openSharedDialog({title:'Hoàn tác giảm phí #'+id+'?',message:'Người bệnh '+element.dataset.patient+' · Khoản giảm '+money(Number(element.dataset.amount))+'. Số còn phải thu sẽ được cập nhật.',confirmLabel:'Hoàn tác giảm phí',reasonLength:1,run:reason=>api('/adjustments/'+id+'/reverse',{method:'POST',body:{reason}})}))return;msg='Đã hoàn tác giảm phí';}
 else return;
 await render();notify(msg,false,6000);}
async function saveForm(form,button) {
 if(saves.has(form))return false;
 return runSaving(form,button,async()=>{
  const result=await handleForm(form,button);
  if(result!==false)cleanDraft(form);
  return result;
 },()=>form.requestSubmit(button||undefined));
}

document.addEventListener('submit',async event=>{
 const form=event.target.closest('[data-form]');
 if(!form)return;
 event.preventDefault();
 const button=event.submitter||form.querySelector('button[type=submit],button:not([type])');
 if(saves.has(form))return;
 if(form.dataset.form==='price-preview'){
  if(!await canLeave($('workspace'))||!form.isConnected)return;
  await runSaving(form,button,()=>handleForm(form),()=>form.requestSubmit(button||undefined),'Đang xem trước…');
  return;
 }
 if(readForms.has(form.dataset.form)&&form.dataset.form!=='login'){
  if(saves.has(form)||!await canLeave($('workspace')))return;
  try{await handleForm(form)}catch(error){notify(error.message,true)}
  return;
 }
 await saveForm(form,button);
 if(form.dataset.form==='payment'&&form.isConnected&&!saves.has(form))r5PaymentChange(form);
});

const dialogActions=new Set(['cancel-rx','dispense','complete-visit','cancel-order','execute-task','cancel-task','reverse-discount']);
// Prescription handlers use their own response format and transport.
document.addEventListener('DOMContentLoaded',()=>{
 const request=M6.request.bind(M6);
 M6.request=(path,options={})=>trackWrite(options.method,()=>request(path,options));
},{once:true});

const leavesWorkspace=new Set(['navigate','queue-back','pick','mgr-page','mgr-close','tab','clear-search','audit-prev','audit-next','rx-page','cash-page','s2b-filter','r4-reload']);
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-action]');
 if(!button||button.disabled||button.dataset.busy)return;
 button.dataset.busy='1';
 try{
  const action=button.dataset.action;
  if(leavesWorkspace.has(action)&&!await canLeave($('workspace')))return;
  if(writeActions.has(action)){
   const pair=button.closest('[data-review-pair]');
   if(pair){
    const other=[...pair.querySelectorAll('button')].find(candidate=>candidate!==button);
    const release=savingButton(other);
    try{await runSaving(pair,button,()=>handleClick(button),()=>button.click(),'Đang xử lý…');}
    finally{release();}
   }
   else if(dialogActions.has(action))await handleClick(button);
   else await runSaving(button,button,()=>handleClick(button),()=>button.click());
  }else{
   await handleClick(button);
   if(action==='remove-rx-row'||action==='add-rx-row'||action==='catalog-pick')updateDraft(button.closest('form'));
  }
 }catch(error){notify(error.message,true)}
 finally{delete button.dataset.busy}
});
document.addEventListener('change',async ev=>{const el=ev.target;
 if(el.name==='signature_user_id'){
  $('signature-preview')?.replaceChildren();return;
 }
 if(el.id==='signature_file'){
  $('signature-file-name').textContent=el.files[0]?.name||'Chưa chọn ảnh';return;
 }
 if(el.closest('[data-form="mgr-visit-search"]')){if(!dirtyForms($('mgr-visit-detail')).length)closeMgrVisit();return;}
 if(el.id==='price-file'){pricePreview=null;priceFile=null;priceResult=null;$('price-review')?.remove();$('price-file-name').textContent=el.files[0]?.name||'Chưa chọn tệp';return;}
 if(el.closest('.rx-line')&&el.name==='medicine_id'){const unit=el.closest('.rx-line').querySelector('[name="unit_id"]');if(unit)unit.disabled=true;try{const med=(await api('/dispensable-medicines')).find(m=>m.id===Number(el.value));if(unit)unit.innerHTML='<option value="">Đơn vị cơ sở</option>'+(med?.units||[]).map(u=>`<option value="${u.id}">${esc(u.name)} = ${u.base_factor}</option>`).join('');}catch(e){notify(e.message,true)}finally{if(unit)unit.disabled=false;}return;}
 try{
  if(el.id==='role_switch'){const next=el.value;el.value=role();if(!await canLeave($('workspace')))return;selectedRole=next;active=null;await render();}
  else if(el.id==='visit_choose'&&el.value){const next=Number(el.value);el.value=sel.visit||'';if(!await canLeave($('workspace')))return;sel.visit=next;queueSelection={page:active,id:next};const v=await api('/visits/'+sel.visit);sel.doctorDay=parseDay(showDay(v.created_at).split(' ')[0]);sel.doctorQuery='';await render();}
  else if(el.id==='cash_choose'&&el.value){const next=Number(el.value);el.value=sel.cashVisit||'';if(!await canLeave($('workspace')))return;sel.cashVisit=next;queueSelection={page:active,id:next};await render();}
  else if(el.dataset.catalog==='province'){const form=el.form;form.querySelector('[name=province]').value=el.selectedOptions[0]?.dataset.name||'';const box=form.querySelector('[data-catalog-combo=commune]');if(box){for(const name of ['commune','commune_code','commune_search'])box.querySelector(`[name="${name}"]`).value='';const input=box.querySelector('[data-catalog-search]');input.disabled=!el.value;catalogRequests.set(input,(catalogRequests.get(input)||0)+1);box.querySelector('[role=listbox]').classList.add('hidden');input.setAttribute('aria-expanded','false');}}

  else if(el.id==='account_choose'){const next=el.value?Number(el.value):null;el.value=sel.account||'';if(!await canLeave($('workspace')))return;sel.account=next;await render();}
  else if(el.name==='roles'&&el.closest('form'))adminChange(el.closest('form'));
 }catch(e){notify(e.message,true)}});
// Tự chèn dấu / khi gõ ngày; cập nhật cảnh báo sinh hiệu khi gõ.
document.addEventListener('input',ev=>{const el=ev.target;
 if(el.closest('[data-form="mgr-visit-search"]')&&!dirtyForms($('mgr-visit-detail')).length)closeMgrVisit();
 if(el.name==='amount'&&el.closest('[data-form="payment"]'))capCheck(el.closest('form'));
 {const af=el.closest&&el.closest('[data-form="adjustment"]');if(af&&af.dataset.confirmed){delete af.dataset.confirmed;af.querySelector('[data-adjust-confirm]').classList.add('hidden');af.querySelector('button.btn').textContent='Xem lại đề nghị'}}
 if(el.id==='price-filter'){r2FilterPrices();return}
 if(el.classList?.contains('date-vn')&&ev.inputType!=='deleteContentBackward'){const d=el.value.replace(/[^\d]/g,'').slice(0,8);if(/^\d+$/.test(el.value.replace(/\//g,''))){el.value=d.length>4?`${d.slice(0,2)}/${d.slice(2,4)}/${d.slice(4)}`:d.length>2?`${d.slice(0,2)}/${d.slice(2)}`:d}}
 if(el.id?.startsWith('v_'))vitalsFlags();});
$('logout').addEventListener('click',async()=>{
 if(!await canLeave($('workspace')))return;
 document.querySelector('.account-menu').open=false;
 await runSaving($('logout'),$('logout'),async()=>{
  try{await api('/logout',{method:'POST'})}catch{}
  sessionStorage.removeItem('md_token');auth=null;selectedRole=null;renderLogin();
 });
});
$('change-password').addEventListener('click',async()=>{
 if(!await canLeave($('workspace')))return;
 document.querySelector('.account-menu').open=false;
 active='password';
 await render();
});
async function boot(){
 const busyMessage='Hệ thống đang bận, vui lòng thử lại';
 const sessionError='Không kiểm tra được phiên đăng nhập';
 function showRetry(message){
  const workspace=$('workspace');
  workspace.innerHTML=`<section class="r4-state r4-state-error" role="alert"><h3>${esc(message)}</h3><button type="button">Thử lại</button></section>`;
  const retry=workspace.querySelector('button');
  retry.addEventListener('click',async()=>{
   retry.disabled=true;
   try{await boot();}finally{retry.disabled=false;}
  });
 }
 try{const health=await api('/health');serverMode=health.mode||'demo';}catch(e){notify(e.message,true);return;}
 const token=serverMode==='lan'?null:sessionStorage.getItem('md_token');
 if(serverMode!=='lan'&&!token){renderLogin();return;}
 const headers=authHeader();
 if(token)headers.Authorization='Bearer '+token;
 else delete headers.Authorization;
 let response,body;
 try{
  response=await fetch('/api/me',{headers});
  // Chromium 109 can leave an unread response pending, including a 401.
  body=await response.text();
 }catch{showRetry(busyMessage);return;}
 if(response.status===401){
  sessionStorage.removeItem('md_token');
  renderLogin();
  return;
 }
 if(!response.ok){showRetry(response.status===503?busyMessage:sessionError);return;}
 let user;
 try{user=JSON.parse(body);}catch{showRetry(sessionError);return;}
 if(serverMode==='lan')sessionStorage.removeItem('md_token');
 auth={token,user};
 await render();
}

document.addEventListener('keydown',event=>{
 if(event.defaultPrevented||event.isComposing)return;
 if(event.key==='Escape'&&document.querySelector('.account-menu[open]')&&!document.querySelector('dialog[open]')){
  const menu=document.querySelector('.account-menu');
  menu.open=false;
  menu.querySelector('summary').focus();
  return;
 }
 if(event.key==='Enter'){
  const form=event.target.closest('form');
  if(event.target.matches('textarea')||event.target.matches('a,summary'))return;
  if(event.target.closest('[data-ui6-accept],[data-ui6-discard],[data-s2e-settlement]')||
     (form&&(financialForms.has(form.dataset.form)||form.matches('[data-ksk-billing-form]')))||
     event.target.closest('[data-m6="cancel"],[data-m6="lock"],[data-m5="adjust"],[data-ksk-action="remove-member"]')||
     writeActions.has(event.target.closest('button')?.dataset.action)){
   event.preventDefault();
  }
  return;
 }
 if(event.repeat||event.ctrlKey||event.altKey||event.metaKey||event.shiftKey)return;
 if($('workspace').getAttribute('aria-busy')==='true'||document.querySelector('dialog[open]'))return;
 if(event.key==='F2'||(event.key==='F4'&&active==='doctor')){
  const input=document.querySelector(PATIENT_SEARCH);
  if(input){
   event.preventDefault();
   if(input.getClientRects().length)input.focus();
   else if(document.body.hasAttribute('data-queue-open')){
    canLeave($('workspace')).then(allowed=>{
     if(allowed)return returnToQueue(true);
    }).catch(error=>notify(error.message,true));
   }
  }
 }
 if(event.key==='F8'&&active==='doctor'&&!event.target.matches('input,select,textarea,[contenteditable]')){
  const finish=document.querySelector('[data-action="complete-visit"]:not(:disabled)');
  if(finish){event.preventDefault();finish.click()}
 }
});
// Bounded asynchronous comboboxes: province is mandatory before searching communes.
document.addEventListener('input',event=>{const input=event.target;if(!input.matches('[data-catalog-search]'))return;const box=input.closest('[data-catalog-combo]'),kind=box.dataset.catalogCombo;box.querySelector(`[name="${kind}"]`).value='';box.querySelector(`[name="${kind}_code"]`).value='';catalogRequests.set(input,(catalogRequests.get(input)||0)+1);clearTimeout(catalogTimers.get(input));catalogTimers.set(input,setTimeout(()=>lookupCatalog(input).catch(e=>notify(e.message,true)),180));});
document.addEventListener('focusin',event=>{document.querySelectorAll('[data-catalog-combo]').forEach(box=>{if(!box.contains(event.target)){box.querySelector('[role=listbox]').classList.add('hidden');box.querySelector('[data-catalog-search]').setAttribute('aria-expanded','false')}})});
document.addEventListener('keydown',event=>{const input=event.target;if(!input.matches('[data-catalog-search]'))return;const list=input.closest('[data-catalog-combo]').querySelector('[role=listbox]');if(event.key==='Escape'){list.classList.add('hidden');input.setAttribute('aria-expanded','false');return}if(event.key==='ArrowDown'&&list.classList.contains('hidden')){event.preventDefault();lookupCatalog(input).catch(e=>notify(e.message,true));return}if(list.classList.contains('hidden'))return;const options=[...list.querySelectorAll('[role=option]')];if(!options.length)return;let index=Number(input.dataset.optionIndex||'-1');if(event.key==='ArrowDown'||event.key==='ArrowUp'){event.preventDefault();index=(index+(event.key==='ArrowDown'?1:-1)+options.length)%options.length;input.dataset.optionIndex=String(index);options.forEach((x,i)=>x.classList.toggle('catalog-active',i===index));input.setAttribute('aria-activedescendant',options[index].id);options[index].scrollIntoView({block:'nearest'});}else if(event.key==='Enter'){event.preventDefault();chooseCatalog(options[index<0?0:index]);}});

// D0 catalog UI shares this asset to keep the existing connection budget.
/* D0: bounded catalog search and proof-bound source imports. Chrome 109. */
Object.assign(LABEL,{standard_catalog_previewed:'Xem trước danh mục chuẩn',standard_catalog_imported:'Nạp danh mục chuẩn',icd10_requirement_changed:'Đổi quy tắc mã bệnh chính',diagnosis_codes_updated:'Sửa mã chẩn đoán',service_standard_linked:'Gắn mã kỹ thuật dịch vụ',lab_standard_linked:'Gắn mã dùng chung xét nghiệm',official_address_linked:'Ghép mã ĐVHC chính thức'});
const D0={names:{icd10:'ICD-10',tech_catalog:'Kỹ thuật PL01 (đến 30/06/2026)',tech_catalog_pl02:'Kỹ thuật PL02 (từ 01/07/2026)',shared_lab_codes:'Mã chỉ số CLS',official_addresses:'ĐVHC chính thức',occupation_catalog:'Nghề nghiệp'},proofs:new WeakMap(),timer:null,
 async admin(){const cfg=await api('/standards/config');this.columns=cfg.columns;const imports=await api('/standards/imports');const services=(await api('/standards/links/services')).items;const tests=(await api('/standards/links/lab-tests')).items;const unmatched=await api('/standards/geography/unmatched');const review=await api('/standards/pl02/review');return card(`<form data-d0="settings"><label><input type="checkbox" name="required" ${cfg.require_primary_icd10?'checked':''}> Bắt buộc mã bệnh chính khi hoàn tất / khóa đơn</label><button>Lưu quy tắc ICD-10</button></form><form data-d0="import" class="fields"><label>Danh mục<select name="kind">${Object.entries({icd10:'ICD-10',tech_catalog:'Kỹ thuật PL01 (đến 30/06/2026)',tech_catalog_pl02:'Kỹ thuật PL02 (từ 01/07/2026)',shared_lab_codes:'Mã chỉ số CLS',official_addresses:'ĐVHC chính thức',occupation_catalog:'Nghề nghiệp'}).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select></label>${this.input('Số văn bản','document_number')}${this.input('Ngày văn bản (dd/mm/yyyy; trống nếu cần đối chiếu)','document_date').replace(' required','')}${this.input('Nguồn file gốc','source')}${this.input('Phiên bản','version')}${this.input('Dòng tiêu đề','header_row','1')}<label>Ánh xạ cột/giá trị/sheet (JSON, để {} dùng tên mẫu)<textarea name="mapping">{}</textarea></label><label>Tệp CSV UTF-8 / Excel<input name="file" type="file" accept=".xlsx,.csv" required></label><button name="action" value="preview">Xem trước</button><div class="wide d0-preview"></div><div class="wide d0-confirm hidden"><label><input type="checkbox" name="confirm"> Đã đối chiếu file gốc và xem trước</label><button name="action" value="commit">Nạp danh mục</button></div></form><p>Chỉ nạp file gốc đã đối chiếu nguồn. Không tự sinh mã; mục bỏ khỏi bản nạp mới được ngừng dùng.</p>`+t(imports.map(x=>`<tr><td>${esc(this.names[x.kind]||x.kind)} ${esc(x.version)}</td><td>${esc(x.document_number)} · ${x.document_date?showDay(x.document_date):'Chưa đối chiếu ngày'}</td><td>${esc(x.source)}</td><td>${x.row_count} dòng<br><small class="d0-hash">${esc(x.fingerprint)}</small></td></tr>`),['Danh mục/phiên bản','Văn bản/ngày','Nguồn','Số dòng / SHA-256']),'Danh mục chuẩn D0')+card(this.linkForm('services',services,'Mã kỹ thuật (nhiều mã cách nhau bằng dấu phẩy)')+this.linkForm('lab-tests',tests,'Mã chỉ số dùng chung'),'Quản lý toàn bộ liên kết mã')+card(`<p>${review.total} mảnh mã PL02 cần rà soát tay; giữ nguyên, không tự sửa.</p>`+t(review.items.map(x=>`<tr><td>STT ${esc(x.pl02_stt)}</td><td>${esc(x.raw_token)}</td><td>Cần rà soát tay</td></tr>`),['Dòng PL02','Mảnh nguyên văn','Trạng thái']),'Đối chiếu PL02 → PL01')+card(`<p>${unmatched.length} mục chưa ghép duy nhất theo tên tỉnh + tên xã</p>`+t(unmatched.slice(0,30).map(x=>`<tr><td>${esc(x.province)} / ${esc(x.name)}</td><td>${esc(x.tms_code)}</td></tr>`),['Tên chưa ghép','Mã TMS'])+`<form data-d0="geo" class="fields">${this.input('Mã xã TMS','tms_code')}${this.input('Mã xã chính thức từ file đã nạp','official_code')}<label><input type="checkbox" name="exception_confirmed"> Xác nhận ngoại lệ khác tỉnh</label><label>Lý do ngoại lệ<input name="reason" minlength="8"></label><button>Ghép thủ công</button></form>`,'Đối chiếu ĐVHC')},
 input(label,name,value=''){return `<label>${label}<input name="${name}" value="${esc(value)}" required></label>`},
 linkForm(kind,rows,label){const service=kind==='services';return `<form data-d0="link" data-kind="${kind}" class="fields"><label>${service?'Dịch vụ':'Chỉ số xét nghiệm'}<select data-d0-link-filter><option value="all">Tất cả</option><option value="unlinked">Chưa gắn</option><option value="inactive">Mã ngừng dùng / không tồn tại</option></select><select name="id">${rows.map(x=>`<option value="${x.id}" data-links="${esc(JSON.stringify(x.links))}" data-link-state="${!x.links.length?'unlinked':x.links.some(l=>l.status!=='active')?'inactive':'active'}">${esc(x.name+' · '+x.links.map(l=>l.catalog+' '+l.code+' ('+({active:'Còn dùng',inactive:'Ngừng dùng',missing:'Không tồn tại'}[l.status])+')').join('; '))}</option>`).join('')}</select></label>${service?'<label>Chế độ sửa<select name="mode"><option value="replace">Thay toàn bộ phần đang sửa</option><option value="add">Thêm mã</option><option value="remove">Bỏ từng mã đã chọn</option></select></label>':'<input type="hidden" name="mode" value="replace">'}<div class="d0-existing wide"></div><div class="d0-operations wide"></div><input type="hidden" name="codes"><p class="d0-before wide"></p><p class="d0-chosen wide">Chưa chọn mã</p><label>Gợi ý theo tên — bấm chọn, không tự gắn<input data-d0-link-search="${service?'tech_catalog':'shared_lab_codes'}" autocomplete="off"><span class="d0-link-results"></span></label>${service?'<input type="hidden" name="pl02_ids"><label>Gợi ý dòng PL02 theo tên (STT gốc, không phải mã kỹ thuật mới)<input data-d0-link-search="tech_catalog_pl02" autocomplete="off"><span class="d0-link-results"></span></label><label><input type="checkbox" name="package"> Dịch vụ gói (cho phép nhiều mã kỹ thuật)</label>':''}<label>Lý do sửa/bỏ liên kết<input name="reason" minlength="8"></label><label><input type="checkbox" name="confirmed"> Xác nhận sửa/bỏ liên kết</label><label><input type="checkbox" name="exception_confirmed"> Xác nhận rà soát ngoại lệ PL02</label><button>Gắn các mục đã chọn</button><button type="button" data-d0-clear>Chọn bỏ toàn bộ liên kết</button></form>`},
 async clinical(v){const items=JSON.parse(v.diagnosis_codes||'[]');if(['completed','cancelled'].includes(v.status))return `<p>${items.length?items.map(x=>esc(x.code+' – '+x.name)).join('; '):'Chưa mã hóa'}</p>`;return `<form data-d0="diagnosis" data-id="${v.id}" data-version="${v.version}" class="fields"><p class="wide">${v.primary_icd10?'Đã mã hóa':'Chưa mã hóa'} · ${items.map(x=>esc(x.code+' – '+x.name)).join('; ')}</p><label class="wide">Tìm ICD-10 theo mã hoặc tên không dấu<input data-d0-search="icd10" autocomplete="off"><span class="d0-results"></span></label>${this.input('Mã bệnh chính','primary',v.primary_icd10||'')}<label>Mã bệnh kèm (phân cách dấu phẩy)<input name="secondary" value="${esc(items.filter(x=>!x.primary).map(x=>x.code).join(','))}"></label><button>Lưu mã chẩn đoán</button><p class="wide">Chọn kết quả tìm kiếm để điền bệnh chính; dùng nút “Bệnh kèm” cho bệnh đi kèm. Mô tả chữ của bác sĩ giữ ở phiếu khám.</p></form>`},
 occupation(p){return `<label>Nghề nghiệp<input name="occupation" data-d0-search="occupation_catalog" value="${esc(p.occupation||'')}" autocomplete="off"><input type="hidden" name="occupation_code" value="${esc(p.occupation_code||'')}"><span class="d0-results"></span><small>${p.occupation_code?'Đã chuẩn hóa':'Chưa chuẩn hóa — cho phép chữ tự do khi chưa có danh mục'}</small></label>`}
};
document.addEventListener('input',e=>{const form=e.target.closest('[data-d0="import"]');if(form){D0.proofs.delete(form);form.querySelector('.d0-confirm').classList.add('hidden');form.querySelector('[name=confirm]').checked=false}const el=e.target.closest('[data-d0-search]');if(!el)return;if(el.name==='occupation')el.parentElement.querySelector('[name=occupation_code]').value='';clearTimeout(D0.timer);D0.timer=setTimeout(async()=>{try{const value=el.value;const q=await api('/standards/'+el.dataset.d0Search+'?q='+encodeURIComponent(value)+'&limit=20');if(el.value!==value||!el.isConnected)return;el.parentElement.querySelector('.d0-results').innerHTML=q.items.map(x=>`<button type="button" data-d0-code="${esc(x.code)}" data-name="${esc(x.name_vi||x.name)}">${esc(x.code+' – '+(x.name_vi||x.name))}</button>`+(el.dataset.d0Search==='icd10'?`<button type="button" data-d0-secondary="${esc(x.code)}">Bệnh kèm</button>`:'')).join('')}catch(err){notify(err.message,true)}},200)});
document.addEventListener('click',e=>{const b=e.target.closest('[data-d0-code],[data-d0-secondary]');if(!b)return;const f=b.closest('form');if(b.dataset.d0Secondary){const x=f.querySelector('[name=secondary]');x.value=[...new Set(x.value.split(',').map(x=>x.trim()).filter(Boolean).concat(b.dataset.d0Secondary))].join(',');return}if(f.querySelector('[name=primary]'))f.querySelector('[name=primary]').value=b.dataset.d0Code;else {const label=b.closest('label');label.querySelector('[name=occupation]').value=b.dataset.name;label.querySelector('[name=occupation_code]').value=b.dataset.d0Code}b.parentElement.innerHTML='';updateDraft(f)});
document.addEventListener('submit',async e=>{const f=e.target.closest('[data-d0]');if(!f)return;e.preventDefault();e.stopImmediatePropagation();if(f.dataset.d0==='link'){const id=f.querySelector('[name=id]').value;if(!id){notify('Không có mục phù hợp',true);return}if(f.dataset.hydratedFor!==id){D0.hydrateLinks(f);notify('Mục đang chọn đã thay đổi. Vui lòng xem lại mã trước khi lưu.',true);return}}if(saves.has(f))return;const d=new FormData(f),v=k=>String(d.get(k)||'');await runSaving(f,e.submitter,async()=>{switch(f.dataset.d0){case 'settings':await api('/standards/settings',{method:'PUT',body:{require_primary_icd10:d.has('required')}});break;case 'diagnosis':{const r=await api('/visits/'+f.dataset.id+'/diagnosis-codes',{method:'PUT',body:{version:+f.dataset.version,primary:v('primary')||null,secondary:v('secondary').split(',').map(x=>x.trim()).filter(Boolean)}});if(r.warnings.length)notify(r.warnings.join('; '),true);break}case 'link':{const old=JSON.parse(f.querySelector('[name=id]').selectedOptions[0].dataset.links||'[]');const codes=v('codes').split(',').filter(Boolean),ids=v('pl02_ids').split(',').filter(Boolean);const removing=x=>v('mode')==='remove'?(x.catalog==='PL02'?ids.includes(String(x.id)):codes.includes(x.code)):v('mode')==='replace'?(x.catalog==='PL02'?!ids.includes(String(x.id)):!codes.includes(x.code)):false;const gone=old.filter(removing);f.dataset.removedCodes=JSON.stringify(gone.filter(x=>x.catalog!=='PL02').map(x=>x.code));f.dataset.removedPl02=JSON.stringify(gone.filter(x=>x.catalog==='PL02').map(x=>String(x.id)));const save=()=>api('/standards/'+f.dataset.kind+'/'+v('id'),{method:'PUT',body:f.dataset.kind==='services'?{mode:v('mode'),removed_codes:JSON.parse(f.dataset.removedCodes),removed_pl02_ids:JSON.parse(f.dataset.removedPl02),codes:v('codes').split(',').map(x=>x.trim()).filter(Boolean),confirmed:d.has('confirmed'),exception_confirmed:d.has('exception_confirmed'),reason:v('reason'),package:d.has('package'),pl02_ids:v('pl02_ids').split(',').filter(Boolean)}:{code:v('codes')||null,confirmed:d.has('confirmed'),reason:v('reason')}});if(gone.length){if(!await openSharedDialog({title:'Bỏ liên kết danh mục?',message:'Các mã sau sẽ bị gỡ: '+gone.map(x=>x.catalog+' '+x.code).join(', '),confirmLabel:'Bỏ liên kết',run:save}))return false;}else await save();break;}case 'geo':await api('/standards/geography/link',{method:'PUT',body:{tms_code:v('tms_code'),official_code:v('official_code'),exception_confirmed:d.has('exception_confirmed'),reason:v('reason')}});break;case 'import':{const preview=e.submitter.value==='preview';if(!preview&&(!D0.proofs.has(f)||!d.has('confirm')))throw Error('Cần xem trước và xác nhận đúng tệp');d.set('metadata',JSON.stringify({document_number:v('document_number'),document_date:parseDay(v('document_date'),'Ngày văn bản'),source:v('source'),version:v('version')}));d.set('preview',String(preview));d.set('proof',D0.proofs.get(f)||'');const r=await api('/standards/'+v('kind')+'/import',{method:'POST',body:d,isFile:true});if(preview){D0.proofs.set(f,r.fingerprint);f.querySelector('.d0-preview').innerHTML='<p>'+r.total+' dòng; hiển thị tối đa 30 dòng xem trước.</p>'+t(r.rows.map(row=>'<tr>'+Object.keys(r.columns||D0.columns[v('kind')]).map(k=>'<td>'+esc(row[k])+'</td>').join('')+'</tr>'),Object.values(r.columns||D0.columns[v('kind')]));f.querySelector('.d0-confirm').classList.remove('hidden');return}notify('Đã nạp '+r.imported+' dòng; chưa ghép: '+(r.unmatched||[]).length);break}}await render()},()=>f.requestSubmit(e.submitter||undefined))},true);

// Separate bounded suggestions for catalog links: choosing a row is always explicit.
document.addEventListener('input',event=>{const el=event.target.closest('[data-d0-link-search]');if(!el)return;clearTimeout(D0.linkTimer);D0.linkTimer=setTimeout(async()=>{try{const value=el.value;const kind=el.dataset.d0LinkSearch;const q=await api('/standards/'+kind+'?q='+encodeURIComponent(value)+'&limit=20');if(el.disabled||el.value!==value||!el.isConnected)return;el.parentElement.querySelector('.d0-link-results').innerHTML=q.items.map(x=>`<button type="button" data-d0-link-pick="${esc(kind==='tech_catalog_pl02'?x.id:x.code)}" data-kind="${kind}" data-source-code="${esc(x.code)}" data-name="${esc(x.name||'(Tên rỗng trong file gốc)')}">${kind==='tech_catalog_pl02'?'STT PL02 ':''}${esc(x.code+' – '+(x.name||'(Tên rỗng trong file gốc)'))}${x.loinc?' · LOINC '+esc(x.loinc):''}</button>`).join('')}catch(e){notify(e.message,true)}},200)});

D0.linkCurrent=f=>JSON.parse(f.querySelector('[name=id]').selectedOptions[0]?.dataset.links||'[]');
D0.linkKey=x=>x.catalog+':'+String(x.catalog==='PL02'?x.id:x.code);
D0.linkLabel=x=>(x.catalog==='PL02'?'STT ':'')+x.code+(x.name?' – '+x.name:'');
D0.drawLinkOperations=function(f){
 const current=D0.linkCurrent(f),mode=f.querySelector('[name=mode]').value,ops=f.d0Operations||[];
 f.querySelector('[name=codes]').value=ops.filter(x=>x.catalog!=='PL02').map(x=>x.code).join(',');
 const ids=f.querySelector('[name=pl02_ids]');if(ids)ids.value=ops.filter(x=>x.catalog==='PL02').map(x=>x.id).join(',');
 const keys=new Set(ops.map(D0.linkKey));let final=ops;
 if(mode==='add')final=current.concat(ops.filter(x=>!current.some(y=>D0.linkKey(y)===D0.linkKey(x))));
 if(mode==='remove')final=current.filter(x=>!keys.has(D0.linkKey(x)));
 f.querySelector('.d0-operations').innerHTML='<p>Mã thao tác</p>'+ops.map((x,i)=>'<span>'+esc(D0.linkLabel(x))+(mode==='replace'?'<button type="button" data-d0-operation-remove="'+i+'">Bỏ khỏi danh sách thay thế</button>':'')+'</span>').join('');
 f.querySelector('.d0-chosen').textContent='Sau: '+(final.map(D0.linkLabel).join('; ')||'Không gắn mã');
};
D0.resetLinkMode=function(f){
 clearTimeout(D0.linkTimer);
 const current=D0.linkCurrent(f),mode=f.querySelector('[name=mode]').value;
 f.d0Operations=mode==='replace'?current.map(x=>({...x})):[];
 f.querySelector('.d0-existing').innerHTML='<p>Mã đang có</p>'+(current.length?current.map((x,i)=>'<label><input type="checkbox" data-d0-existing="'+i+'" '+(mode==='remove'?'':'disabled')+'>'+esc(x.catalog+' '+D0.linkLabel(x))+'</label>').join(''):'<p>Chưa gắn mã</p>');
 for(const el of f.querySelectorAll('[data-d0-link-search]')){el.value='';el.disabled=mode==='remove';el.parentElement.querySelector('.d0-link-results').innerHTML=''}
 D0.drawLinkOperations(f);
};
D0.hydrateLinks=function(f){
 const id=f.querySelector('[name=id]').value;f.dataset.hydratedFor=id;
 const save=f.querySelector('button:not([type]),button[type=submit]');save.disabled=!id;
 for(const el of f.querySelectorAll('[name=confirmed],[name=exception_confirmed]'))el.checked=false;
 f.querySelector('[name=reason]').value='';
 const current=D0.linkCurrent(f),pack=f.querySelector('[name=package]');if(pack)pack.checked=Math.max(current.filter(x=>x.catalog==='PL01').length,current.filter(x=>x.catalog==='PL02').length)>1;
 f.querySelector('.d0-before').textContent=id?'Trước: '+(current.map(D0.linkLabel).join('; ')||'Chưa gắn mã'):'Không có mục phù hợp';
 D0.resetLinkMode(f);
 cleanDraft(f);
};
document.addEventListener('click',event=>{
 const b=event.target.closest('[data-d0-link-pick]');if(b){const f=b.closest('form');if(f.querySelector('[name=mode]').value==='remove')return;
 const x={catalog:b.dataset.kind==='tech_catalog_pl02'?'PL02':f.dataset.kind==='services'?'PL01':'CLS',code:b.dataset.sourceCode,name:b.dataset.name,id:b.dataset.d0LinkPick};
 if(f.dataset.kind==='lab-tests')f.d0Operations=[x];else if(!f.d0Operations.some(y=>D0.linkKey(y)===D0.linkKey(x)))f.d0Operations.push(x);
 b.parentElement.innerHTML='';D0.drawLinkOperations(f);return}
 const remove=event.target.closest('[data-d0-operation-remove]');if(remove){const f=remove.closest('form');f.d0Operations.splice(+remove.dataset.d0OperationRemove,1);D0.drawLinkOperations(f);return}
 if(event.target.matches('[data-d0-clear]')){const f=event.target.closest('form');f.querySelector('[name=mode]').value='replace';D0.resetLinkMode(f);f.d0Operations=[];D0.drawLinkOperations(f)}
});
document.addEventListener('change',e=>{
 const f=e.target.closest('[data-d0="link"]');if(!f)return;
 if(e.target.matches('[data-d0-link-filter]')){for(const o of f.querySelector('[name=id]').options)o.hidden=e.target.value!=='all'&&o.dataset.linkState!==e.target.value;const first=Array.from(f.querySelector('[name=id]').options).find(o=>!o.hidden);f.querySelector('[name=id]').value=first?first.value:'';D0.hydrateLinks(f)}
 else if(e.target.matches('[name=id]'))D0.hydrateLinks(f);
 else if(e.target.matches('[name=mode]'))D0.resetLinkMode(f);
 else if(e.target.matches('[data-d0-existing]')){const current=D0.linkCurrent(f);f.d0Operations=Array.from(f.querySelectorAll('[data-d0-existing]:checked')).map(x=>current[+x.dataset.d0Existing]);D0.drawLinkOperations(f)}
});
new MutationObserver(()=>{for(const f of document.querySelectorAll('[data-d0="link"]'))if(!f.dataset.hydrated){f.dataset.hydrated='1';D0.hydrateLinks(f)}}).observe(document.getElementById('workspace'),{childList:true,subtree:true});

function s1ResultTime(x){return x.legacy_time_unknown?'Kết quả nhập trước nâng cấp – không rõ thời điểm gửi':showDay(x.created_at);}
document.addEventListener('click',async event=>{const button=event.target.closest('[data-s1-result-history]');if(!button)return;event.preventDefault();event.stopImmediatePropagation();try{const result=await api('/orders/'+button.dataset.s1ResultHistory+'/result/versions');const dialog=document.createElement('dialog');dialog.innerHTML='<h2>Các phiên bản kết quả</h2>'+t(result.items.map(x=>`<tr><td>${x.version}</td><td>${esc(x.result_text)}</td><td>${esc(x.created_by_name||'—')}</td><td>${s1ResultTime(x)}</td><td>${x.snapshot?'Đã duyệt':'Chưa duyệt'}</td></tr>`),['Phiên bản','Nội dung','Người gửi','Thời điểm','Trạng thái'])+'<button type="button">Đóng</button>';dialog.querySelector('button').addEventListener('click',()=>dialog.remove());document.body.append(dialog);dialog.showModal()}catch(error){notify(error.message,true)}},true);

// Presentation only: keep startup connections available to the workflow scripts.
window.addEventListener('load',async()=>{
 try{
  for(const face of document.fonts){
   if(face.family.replace(/["']/g,'')==='Be Vietnam Pro'){
    try{await face.load()}catch(error){console.warn('Không tải được font nội bộ:',error.message)}
   }
  }
 }finally{document.documentElement.classList.remove('fonts-pending')}
},{once:true});

document.addEventListener('input',e=>{const f=e.target.closest('[data-form=password]');if(!f)return;const current=f.elements.current_password.value,next=f.elements.new_password.value,again=f.elements.confirm_password.value;const checks={length:next.length>=12,different:!!next&&current!==next,match:!!next&&next===again};for(const [key,ok] of Object.entries(checks)){const el=f.querySelector(`[data-r2-check="${key}"]`);el.classList.toggle('passed',ok);el.dataset.passed=String(ok)}});

function r2ValidatePassword(form){form.querySelectorAll('[aria-invalid]').forEach(e=>e.removeAttribute('aria-invalid'));form.querySelectorAll('.r2-field-error').forEach(e=>e.remove());const v=k=>form.elements[k].value;const errors={};for(const k of ['current_password','new_password','confirm_password'])if(!v(k))errors[k]='Vui lòng nhập đầy đủ trường này';if(v('new_password')&&v('new_password').length<12)errors.new_password='Mật khẩu mới cần ít nhất 12 ký tự';if(v('new_password')&&v('new_password')===v('current_password'))errors.new_password='Mật khẩu mới phải khác mật khẩu cũ';if(v('confirm_password')&&v('confirm_password')!==v('new_password'))errors.confirm_password='Hai ô mật khẩu mới không khớp';for(const [k,message] of Object.entries(errors)){const input=form.elements[k];input.setAttribute('aria-invalid','true');input.insertAdjacentHTML('afterend',`<span class="r2-field-error" role="alert">${message}</span>`)}return !Object.keys(errors).length}
document.addEventListener('click',e=>{const b=e.target.closest('[data-r2-more]');if(!b)return;const list=b.previousElementSibling,start=list.querySelectorAll('[data-r2-patient-card]').length;const holder=document.createElement('div');holder.innerHTML=patientTable(patientList.slice(start,start+30));list.append(...holder.querySelector('.r2-patients').children);b.classList.toggle('hidden',start+30>=patientList.length)});
document.addEventListener('input',e=>{const f=e.target.closest('[data-form=password]');if(!f)return;e.target.removeAttribute('aria-invalid');e.target.closest('.field')?.querySelector('.r2-field-error')?.remove()});

const narrowClinicalNote='Màn hẹp chỉ để xem. Mở trên máy tính để nhập và lưu phiếu khám.';
const narrowClinical=matchMedia('screen and (max-width:480px)');
const narrowDisabled=new WeakSet();
const clinicalWrites=[
 '[data-action="edit-allergies"]','[data-action="complete-visit"]','[data-action="close-abandoned"]',
 '[data-action="authorize-order"]','[data-action="approve"]','[data-action="cancel-order"]',
 '[data-action="cancel-task"]','[data-action="cancel-rx"]','[data-action="add-rx-row"]',
 '[data-d0-code]','[data-d0-secondary]','[data-s2c-sign]',
 '[data-m5="review"]','[data-m5="approve"]','[data-m5="adjust"]','[data-m5="submit"]',
 '[data-m6="add"]','[data-m6="remove"]','[data-m6="replace"]','[data-m6="cancel"]',
 '[data-mau03="unlock-open"]','[data-mau03="sign-open"]',
 'form button[type="submit"]','form button:not([type]):not([data-m6]):not([data-m6-download])'
].join(',');

function applyNarrowClinicalView(root) {
 for(const region of root.querySelectorAll('[data-clinical-view],.r3-profile,.r3-locked')){
  for(const control of region.querySelectorAll('input:not([type=hidden]),textarea,select,button')){
   const text=control.matches('input:not([type=checkbox]):not([type=radio]):not([type=file]),textarea');
   const key=text?'readOnly':'disabled';
   const mutation=!control.matches('button')||control.matches(clinicalWrites);
   if(region.matches('.r3-locked')&&!control.matches('[data-s2c-sign]'))continue;
   if(narrowClinical.matches&&mutation&&!control[key]){
    narrowDisabled.add(control);
    control[key]=true;
   }else if(!narrowClinical.matches&&narrowDisabled.delete(control)){
    control[key]=false;
   }
  }
  region.querySelectorAll('button:disabled').forEach(button=>{
   button.toggleAttribute('data-narrow-write',button.matches(clinicalWrites));
  });
 }
}

narrowClinical.addEventListener('change',()=>applyNarrowClinicalView(document));
document.addEventListener('submit',event=>{
 if(narrowClinical.matches&&event.target.closest('[data-clinical-view]')){
  event.preventDefault();
  event.stopImmediatePropagation();
 }
},true);

const doctorCompact=matchMedia('(max-width:900px)');
function placeDoctorProfile() {
 const patient=document.querySelector('.r3-layout .r3-profile');
 if(patient)document.querySelector(doctorCompact.matches?'.r3-mobile-profile':'.r3-desktop-profile').append(patient);
}
function placeDoctorExports() {
 const group=document.querySelector('.r3-exam-export-buttons');
 if(!group)return;
 const block=document.querySelector('.r3-exam-documents');
 const dock=document.querySelector('.r3-exam-dock');
 block.hidden=!doctorCompact.matches;
 (doctorCompact.matches?block:dock).append(group);
}
doctorCompact.addEventListener('change',()=>{
 placeDoctorProfile();
 placeDoctorExports();
});

// S2c: the server selects both the responsible signer and the stored image.
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-s2c-sign]');
 if(!button)return;
 event.preventDefault();
 event.stopImmediatePropagation();
 try{
  const dirty=document.querySelector('[data-m6-form="rx"][data-dirty="1"]');
  if(dirty)throw Error('Lưu nháp các thay đổi trước khi ký');
  const path='/document-signatures/'+button.dataset.s2cSign+'/'+button.dataset.id;
  const state=await api(path);
  const dialog=document.createElement('dialog');
  dialog.className='s2c-sign-dialog';
  dialog.innerHTML=`<h2>Ký phiếu bằng ảnh chữ ký</h2><p>Phiếu #${Number(button.dataset.id)} · ${esc(auth.user.name)}</p><p>Chỉnh sửa nội dung sau khi ký sẽ làm bản ký mất hiệu lực.</p><form data-s2c-sign-form><label class="field">Nhập lại mật khẩu<input type="password" name="signature_password" autocomplete="current-password" required maxlength="250"></label><p role="alert" data-s2c-sign-error></p><div class="multi-actions"><button type="submit" class="btn">Ký phiếu</button><button type="button" data-s2c-close>Đóng</button></div></form>`;
  dialog.querySelector('[data-s2c-close]').addEventListener('click',()=>{
   dialog.remove();
  });
  dialog.addEventListener('cancel',()=>{
   dialog.remove();
  });
  dialog.querySelector('form').addEventListener('submit',async submit=>{
   submit.preventDefault();
   submit.stopImmediatePropagation();
   const input=dialog.querySelector('input');
   const confirmButton=dialog.querySelector('[type=submit]');
   confirmButton.disabled=true;
   try{
    await api(path,{method:'POST',body:{password:input.value,content_hash:state.content_hash}});
    dialog.remove();
    await render();
    notify('Đã ký phiếu bằng ảnh chữ ký của tài khoản');
   }catch(error){
    dialog.querySelector('[data-s2c-sign-error]').textContent=error.message;
   }finally{
    input.value='';
    confirmButton.disabled=false;
   }
  });
  document.body.append(dialog);
  dialog.showModal();
  dialog.querySelector('input').focus();
 }catch(error){
  notify(error.message,true);
 }
},true);
Object.assign(LABEL,{document_signed:'Ký phiếu bằng ảnh chữ ký',document_sign_failed:'Xác nhận mật khẩu ký không thành công',clinical_rx:'Đơn thuốc',lab_report:'Phiếu xét nghiệm'});


/* Structured imaging results extend the existing order editor. */
(() => {
  const message = error => notify(error.message, true);
  function dialog(title) {
    const box = document.createElement('dialog');
    box.className = 's2d-dialog';
    box.innerHTML = `<div class="multi-actions"><h2>${esc(title)}</h2><button type="button" data-s2d-close>Đóng</button></div><div data-s2d-body></div><p role="alert" data-s2d-error></p>`;
    box.querySelector('[data-s2d-close]').onclick = () => box.close();
    box.addEventListener('close', () => {
      for (const image of box.querySelectorAll('img[data-blob]')) URL.revokeObjectURL(image.src);
      box.remove();
    });
    document.body.append(box);
    box.showModal();
    return box;
  }
  async function fileRequest(path, file) {
    const body = new FormData();
    body.append('file', file);
    const headers = authHeader();
    delete headers['Content-Type'];
    const response = await fetch('/api'+path, {method:'POST', headers, body});
    if (!response.ok) throw new Error((await response.json()).detail || 'Không tải được ảnh');
    return response.json();
  }
  async function openOrder(oid,fromClinicalView=false) {
    const box = dialog('Kết quả siêu âm / X-quang');
    box.addEventListener('close',()=>{if(!dirtyForms($('workspace')).length)render().catch(message);});
    const body = box.querySelector('[data-s2d-body]');
    const error = e => { box.querySelector('[data-s2d-error]').textContent = e.message; };
    async function reports() {
      const state = await api(`/orders/${oid}/imaging-reports`);
      box.querySelector('h2').textContent='Kết quả hình ảnh · '+state.patient_name+' · '+state.patient_code;
      if (!state.items.length) {
        if(fromClinicalView&&narrowClinical.matches){
          body.innerHTML=empty('Chưa có phiếu hình ảnh để xem.');
          return;
        }
        const templates = await api('/imaging/templates?category='+state.category);
        const sex = state.sex === 'Nữ' ? '(nữ)' : state.sex === 'Nam' ? '(nam)' : '';
        templates.sort((a,b) => Number(Boolean(sex && b.name.toLowerCase().includes(sex)))-Number(Boolean(sex && a.name.toLowerCase().includes(sex))));
        body.innerHTML = `<label class="field">Mẫu kết quả<select data-s2d-template>${templates.map(t=>`<option value="${esc(t.code)}">${esc(t.name)}</option>`).join('')}</select></label><p>Gợi ý mẫu theo giới; có thể chọn mẫu khác theo chỉ định.</p><button type="button" data-s2d-create ${templates.length?'':'disabled'}>Lập phiếu</button>`;
        body.querySelector('[data-s2d-create]').onclick = async () => {
          try {
            const created = await api(`/orders/${oid}/imaging-reports`, {method:'POST',body:{template_code:body.querySelector('select').value}});
            await edit(created.id);
          } catch(e) { error(e); }
        };
      } else {
        body.innerHTML = state.items.map(r=>`<button type="button" data-s2d-read="${r.id}">Phiếu MD-HA-${String(r.id).padStart(6,'0')} · ${r.snapshot?'Đã ký':'Nháp'}${r.replaces_id?' · Đính chính':''}</button>`).join('');
        body.querySelectorAll('[data-s2d-read]').forEach(button => {button.onclick = () => edit(Number(button.dataset.s2dRead)).catch(error);});
      }
    }
    async function edit(rid) {
      for (const image of box.querySelectorAll('img[data-blob]')) URL.revokeObjectURL(image.src);
      const r = await api(`/imaging/reports/${rid}`);
      const locked = Boolean(r.snapshot);
      const viewOnly=fromClinicalView&&narrowClinical.matches;
      const readOnly=locked||viewOnly;
      const t = r.template.content;
      body.innerHTML = `<button type="button" data-s2d-back>Danh sách phiếu</button><form data-s2d-editor ${readOnly?'data-no-draft':''}><h3>${esc(t.n)} · MD-HA-${String(rid).padStart(6,'0')}</h3>${r.replaces_id?`<p>Đính chính phiếu #${r.replaces_id} · ${esc(r.reason)}</p>`:''}<label class="field">Yêu cầu kiểm tra<textarea data-s2d-request maxlength="2000" ${readOnly?'readonly':''}>${esc(r.request)}</textarea></label><div data-s2d-sections>${t.rows.map(([label,normal],i)=>`<section><label class="field">${esc(label)}<textarea data-s2d-row="${i}" maxlength="5000" ${readOnly?'readonly':''}>${esc(r.descriptions[i])}</textarea></label>${readOnly?'':`<div class="multi-actions"><button type="button" data-s2d-normal="${i}">Chèn câu bình thường</button><button type="button" data-s2d-unclear="${i}">Không khảo sát rõ</button></div>`}</section>`).join('')}</div><label class="field">Kết luận<textarea data-s2d-conclusion maxlength="3000" ${readOnly?'readonly':''}>${esc(r.conclusion)}</textarea></label>${t.xq?`<label class="field">Lời dặn<textarea data-s2d-advice maxlength="2000" ${readOnly?'readonly':''}>${esc(r.advice)}</textarea></label>`:''}<div data-s2d-drop tabindex="0" aria-label="Vùng nhận ảnh">${locked?'Ảnh của phiếu đã ký':viewOnly?'Ảnh của phiếu':'Tối đa 2 ảnh JPG/PNG. Kéo thả hoặc nhấn Ctrl+V để dán ảnh vừa chụp màn hình.'}<div data-s2d-images></div>${readOnly?'':'<label class="field">Tải ảnh<input type="file" data-s2d-upload data-draft-ignore accept="image/jpeg,image/png"></label>'}</div><div class="multi-actions">${readOnly?(locked&&!viewOnly?'<button type="button" data-s2d-correct>Lập phiếu đính chính</button>':''):'<button type="submit" class="btn" data-s2d-save>Lưu nháp</button>'}<button type="button" data-s2d-print="pdf">In / xem PDF</button><button type="button" data-s2d-print="docx">Tải Word</button>${!readOnly&&cap('doctor')?'<button type="button" data-s2d-sign>Ký phiếu</button>':''}</div></form>`;
      const editor=body.querySelector('[data-s2d-editor]');
      const saveButton=editor.querySelector('[data-s2d-save]');
      rememberDrafts(body);
      body.querySelector('[data-s2d-back]').onclick = async () => {
        if(await canLeave(box,{refresh:false}))await reports().catch(error);
      };
      async function save() {
        if (readOnly) return;
        const submitted=JSON.stringify(formDraft(editor));
        const result = await api(`/imaging/reports/${rid}`, {method:'PUT',body:{version:r.version,
          request:body.querySelector('[data-s2d-request]').value,
          descriptions:[...body.querySelectorAll('[data-s2d-row]')].map(x=>x.value),
          conclusion:body.querySelector('[data-s2d-conclusion]').value,
          advice:body.querySelector('[data-s2d-advice]')?.value || ''}});
        r.version = result.version;
        cleanDraft(editor,submitted);
        box.querySelector('[data-s2d-error]').textContent = '';
      }
      for (const button of body.querySelectorAll('[data-s2d-normal]')) {
        button.onclick = () => {
          const i = Number(button.dataset.s2dNormal);
          const input = body.querySelector(`[data-s2d-row="${i}"]`);
          input.value = [input.value,...t.rows[i][1]].filter(Boolean).join('\n');
          updateDraft(editor);
        };
      }
      for (const button of body.querySelectorAll('[data-s2d-unclear]')) {
        button.onclick = () => {
          body.querySelector(`[data-s2d-row="${button.dataset.s2dUnclear}"]`).value = 'Không khảo sát rõ.';
          updateDraft(editor);
        };
      }
      if(!readOnly){
        registerDraftSave(editor,save);
        editor.onsubmit=async event=>{
          event.preventDefault();
          if(await runSaving(editor,saveButton,save)!==false)notify('Đã lưu nháp');
        };
      }
      async function upload(file) {
        await save();
        await fileRequest(`/imaging/reports/${rid}/images`, file);
        await edit(rid);
      }
      const drop = body.querySelector('[data-s2d-drop]');
      if (!readOnly) {
        body.querySelector('[data-s2d-upload]').onchange = event => {
          const file = event.target.files[0];
          if (file) upload(file).catch(error);
        };
        drop.ondragover = event => {event.preventDefault();};
        drop.ondrop = async event => {
          event.preventDefault();
          try {for (const file of event.dataTransfer.files) await upload(file);} catch(e) {error(e);}
        };
        box.onpaste = async event => {
          const item = [...event.clipboardData.items].find(x=>x.type.startsWith('image/'));
          if (!item) return;
          event.preventDefault();
          try {
            const file = item.getAsFile();
            if (file.size>5*1024*1024) throw new Error('Ảnh vượt dung lượng cho phép');
            const bitmap = await createImageBitmap(file);
            if (bitmap.width*bitmap.height>20000000) {bitmap.close();throw new Error('Ảnh quá lớn');}
            const canvas = document.createElement('canvas');
            canvas.width=bitmap.width;canvas.height=bitmap.height;
            const ctx=canvas.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(bitmap,0,0);bitmap.close();
            const jpg=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',0.9));
            if (!jpg) throw new Error('Không chuyển được ảnh dán');
            await upload(new File([jpg],'anh-dan.jpg',{type:'image/jpeg'}));
          } catch(e) {error(e);}
        };
      } else box.onpaste = null;
      for (const item of r.images) {
        const response = await fetch(`/api/imaging/reports/${rid}/images/${item.id}`,{headers:authHeader()});
        if (!response.ok) throw new Error('Không đọc được ảnh');
        const url = URL.createObjectURL(await response.blob());
        const container = document.createElement('div');
        container.innerHTML = `<img data-blob src="${url}" alt="Ảnh kết quả ${item.id}">${readOnly?'':'<button type="button">Xóa ảnh</button>'}`;
        if (!readOnly) container.querySelector('button').onclick = async () => {
          try {await save();await api(`/imaging/reports/${rid}/images/${item.id}`,{method:'DELETE'});await edit(rid);} catch(e) {error(e);}
        };
        body.querySelector('[data-s2d-images]').append(container);
      }
      body.querySelectorAll('[data-s2d-print]').forEach(button => {button.onclick = async () => {
        try {
          await save();
          const response = await fetch(`/api/imaging/reports/${rid}/form?fmt=${button.dataset.s2dPrint}`,{headers:authHeader()});
          if (!response.ok) throw new Error((await response.json()).detail);
          const url=URL.createObjectURL(await response.blob());
          const a=document.createElement('a');a.href=url;a.download=`MD-HA-${rid}.${button.dataset.s2dPrint}`;a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);
        } catch(e) {error(e);}
      };});
      const sign = body.querySelector('[data-s2d-sign]');
      if (sign) sign.onclick = async () => {
        try {
          await save();
          const state = await api(`/document-signatures/${r.template.category}/${rid}`);
          const confirm = dialog('Ký phiếu bằng chữ ký của bạn');
          confirm.querySelector('[data-s2d-body]').innerHTML = '<form data-no-draft><label class="field">Nhập lại mật khẩu<input type="password" autocomplete="current-password" required></label><button>Ký phiếu</button></form>';
          confirm.querySelector('form').onsubmit = async event => {
            event.preventDefault();
            try {await api(`/document-signatures/${r.template.category}/${rid}`,{method:'POST',body:{content_hash:state.content_hash,password:confirm.querySelector('input').value}});confirm.close();await edit(rid);} catch(e) {confirm.querySelector('[data-s2d-error]').textContent=e.message;}
          };
        } catch(e) {error(e);}
      };
      const correct = body.querySelector('[data-s2d-correct]');
      if (correct) correct.onclick = () => {
        const confirm=dialog('Lập phiếu đính chính');
        confirm.querySelector('[data-s2d-body]').innerHTML='<form><label class="field">Lý do đính chính<textarea minlength="8" maxlength="1000" required></textarea></label><button>Lập phiếu</button></form>';
        confirm.querySelector('form').onsubmit=async event=>{
          event.preventDefault();
          try {const next=await api(`/imaging/reports/${rid}/corrections`,{method:'POST',body:{reason:confirm.querySelector('textarea').value}});confirm.close();await edit(next.id);} catch(e) {confirm.querySelector('[data-s2d-error]').textContent=e.message;}
        };
      };
    }
    await reports();
  }
  document.addEventListener('click', async event => {
    const button=event.target.closest('[data-s2d-order],[data-s2d-catalog]');
    if (!button) return;
    event.preventDefault();
    try {
      if (button.dataset.s2dOrder) await openOrder(Number(button.dataset.s2dOrder),Boolean(button.closest('[data-clinical-view]')));
      else {
        const box=dialog('Danh mục mẫu siêu âm / X-quang');
        const rows=await api('/imaging/templates');
        box.querySelector('[data-s2d-body]').innerHTML=rows.map(t=>`<section><b>${esc(t.name)}</b><p>${esc(t.content.yc)}</p><button type="button" data-template="${esc(t.code)}" data-active="${t.active}">${t.active?'Tắt mẫu':'Bật mẫu'}</button><details><summary>Xem nội dung gốc</summary>${t.content.rows.map(([label,lines])=>`<p><b>${esc(label)}</b><br>${lines.map(esc).join('<br>')}</p>`).join('')}<p>Kết luận: ${esc(t.content.kl||'')}</p><p>Lời dặn: ${esc(t.content.dan||'')}</p></details></section>`).join('');
        box.querySelectorAll('[data-template]').forEach(b=>{b.onclick=async()=>{
          try {const active=b.dataset.active!=='1';await api('/imaging/templates/'+b.dataset.template,{method:'PUT',body:{active}});b.dataset.active=active?'1':'0';b.textContent=active?'Tắt mẫu':'Bật mẫu';} catch(e) {message(e);}
        };});
      }
    } catch(e) {message(e);}
  });
})();
