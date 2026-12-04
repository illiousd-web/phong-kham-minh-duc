'use strict';
/* global LABEL, api, esc, keyed, reportMoney, reportMoneyText, reportStats, showDay, stockCell, kskTable, kskChip, openSharedDialog, runSaving, cleanDraft, formDraft */
/* exported KskBilling */

Object.assign(LABEL,{
 ksk_billing_closed:'Chốt quyết toán KSK',
 ksk_billing_reopened:'Mở lại quyết toán KSK',
 ksk_transfer_receipt:'Phiếu chuyển khoản KSK',
 ksk_transfer_recorded:'Ghi nhận chuyển khoản KSK',
 ksk_transfer_voided:'Hủy phiếu chuyển khoản KSK'
});

const KskBilling={
 status(closed){
  return closed?kskChip('Đã chốt','done'):kskChip('Chưa chốt','warn');
 },

 view(bill,contract){
  const rows=bill.rows.map(item=>'<tr>'+[
   stockCell(showDay(item.exam_date),'c'),stockCell(item.location),stockCell(item.package_name),
   `<td class="r">${reportMoney(item.unit_price)}</td>`,stockCell(item.admitted,'r'),stockCell(item.absent,'r'),
   `<td class="r">${reportMoney(item.amount)}</td>`
  ].join('')+'</tr>');
  const breakdown=kskTable('ksk-billing-breakdown',[
   ['Ngày khám',118,'c'],['Đoàn',170],['Gói khám',156],['Đơn giá',140,'r'],
   ['Đã tiếp nhận',126,'r'],['Vắng',92,'r'],['Thành tiền',146,'r']
  ],rows,'Chưa có người trong bảng kê. Thêm người vào danh sách đoàn để đối chiếu.');
  const receipts=bill.receipts.map(receipt=>{
   const amount=reportMoney(receipt.amount), voided=Boolean(receipt.void_reason);
   const status=voided?kskChip('Đã hủy','neutral'):kskChip('Đã thu','done');
   const detail=voided?`<div>${esc(receipt.void_reason)}</div><div>${esc(receipt.voided_by)} · ${esc(showDay(receipt.voided_at))}</div>`:'';
   return `<tr>${stockCell('#'+receipt.id)}${stockCell(showDay(receipt.recorded_at),'c')}${stockCell(receipt.transaction_code)}
    <td class="r">${voided?`<del>${amount}</del><span class="ksk-void-note">không tính</span>`:amount}</td>
    <td class="c">${status}</td>${stockCell(receipt.recorded_by)}<td class="ksk-receipt-details">${detail}</td></tr>`;
  });
  const history=kskTable('ksk-billing-receipts',[
   ['Phiếu',94],['Ngày ghi nhận',156,'c'],['Mã giao dịch',164],['Số tiền',150,'r'],
   ['Trạng thái',112,'c'],['Người lập',168],['Thông tin hủy',235]
  ],receipts,'Chưa có phiếu chuyển khoản cho hợp đồng này.');
  const actual=bill.admitted+bill.absent+bill.waiting;
  return `<div class="multi-actions"><button type="button" class="ghost" data-ksk-action="billing-back">Về hợp đồng</button></div>
   <section class="card"><h2>Quyết toán hợp đồng ${esc(bill.contract_number)}</h2>
   <p class="ksk-context">${esc(bill.company_name)}${this.status(bill.closed)}${bill.closed_at?`<span>Ngày chốt ${esc(showDay(bill.closed_at))}</span>`:''}</p>
   <p>Theo hợp đồng <strong>${esc(contract.expected_people)}</strong> người · Danh sách thực tế <strong>${esc(actual)}</strong> người</p>
   ${reportStats([['Phải thu',reportMoney(bill.amount)],['Đã thu',reportMoney(bill.paid)],['Còn phải thu',reportMoney(bill.due)]])}
   ${this.settlementActions(bill)}${breakdown}</section>
   <section class="card"><h2>Phiếu chuyển khoản</h2>${history}${this.receiptActions(bill)}</section>`;
 },

 settlementActions(bill){
  if(!bill.closed){
   return `<form data-ksk-billing-form="close" data-total="${esc(bill.amount)}"><button class="btn" type="submit" ${bill.can_close?'':'disabled'}>Chốt quyết toán</button>
    ${bill.not_delivered?`<p class="ksk-billing-warning">Còn ${esc(bill.not_delivered)} người chưa trả kết quả.</p>`:''}
    ${bill.can_close?'':'<p>Cần đối chiếu người chờ khám, người vắng và trả kết quả trước khi chốt.</p>'}</form>`;
  }
  const reopen=bill.paid?'':`<form data-ksk-billing-form="reopen" data-total="${esc(bill.amount)}">
   <button type="submit" class="ghost">Mở lại quyết toán</button></form>`;
  return `<div class="ksk-billing-actions multi-actions"><button type="button" class="ghost" data-ksk-action="billing-export">Tải bảng kê Excel</button>${reopen}</div>`;
 },

 receiptActions(bill){
  const record=bill.closed&&bill.due>0?
   `<form class="ksk-form ksk-billing-input" data-ksk-billing-form="record">
    <label class="field">Số tiền về (đồng)<input name="amount" type="number" step="1" min="1" max="${bill.due}" required></label>
    <label class="field">Mã giao dịch<input name="transaction_code" maxlength="120" required></label>
    <div class="full"><button class="btn" type="submit">Ghi nhận tiền về</button></div>
   </form>`:'';
  const options=bill.receipts.filter(row=>!row.void_reason).map(row=>
   `<option value="${row.id}">#${row.id} · ${esc(row.transaction_code)} · ${esc(reportMoneyText(row.amount))}</option>`).join('');
  const cancel=options?`<details class="ksk-editor"><summary>Hủy phiếu nhập sai</summary>
   <form class="grid ksk-form" data-ksk-billing-form="void" data-company="${esc(bill.company_name)}" data-contract="${esc(bill.contract_number)}">
    <label class="field">Phiếu cần hủy<select name="receipt_id" required><option value="">— Chọn phiếu —</option>${options}</select></label>
    <div class="full"><button class="btn" type="submit">Xác nhận hủy phiếu</button></div>
   </form></details>`:'';
  return record+cancel;
 },

 async submit(form,path,trigger){
  const action=form.dataset.kskBillingForm;
  const fields=new FormData(form);
  if(action==='record'){
   return (await runSaving(form,trigger,async()=>{
    const submitted=JSON.stringify(formDraft(form));
    await keyed('ksk-transfer:'+path,path+'/receipts',{
     amount:Number(fields.get('amount')),transaction_code:String(fields.get('transaction_code')).trim()
    });
    cleanDraft(form,submitted);
    return 'Đã ghi nhận phiếu chuyển khoản.';
   },()=>form.requestSubmit(trigger)))||'';
  }
  const heading=form.closest('section').querySelector('h2').textContent;
  const receipt=form.elements.receipt_id?.selectedOptions[0]?.textContent;
  const total=form.dataset.total===undefined?'':reportMoneyText(form.dataset.total);
  const commands={
   close:[heading+' · Chốt?', 'Phải thu '+total+'. Tiếp nhận theo hợp đồng sẽ bị khóa.',
    'Chốt quyết toán',path+'/close','Đã chốt quyết toán.'],
   reopen:['Mở lại '+heading.toLowerCase()+'?','Phải thu '+total+'. Hợp đồng sẽ được mở lại để xử lý quyết toán.',
    'Mở lại quyết toán',path+'/reopen','Đã mở lại quyết toán.'],
   void:['Hủy phiếu '+receipt+'?',`Hợp đồng ${form.dataset.contract} · ${form.dataset.company}. Số tiền của phiếu sẽ được cộng lại vào khoản còn phải thu.`,
    'Hủy phiếu',path+'/receipts/'+Number(fields.get('receipt_id'))+'/void','Đã hủy phiếu chuyển khoản.']
  };
  const [title,message,confirmLabel,endpoint,success]=commands[action];
  const accepted=await openSharedDialog({
   title,message,confirmLabel,trigger,reasonLength:action==='close'?0:1,
   reasonLabel:action==='reopen'?'Lý do mở lại':'Lý do hủy',reasonMax:500,lockEmptyReason:action==='reopen',
   run:reason=>api(endpoint,{method:'POST',body:reason?{reason}:null})
  });
  return accepted?success:'';
 }
};
