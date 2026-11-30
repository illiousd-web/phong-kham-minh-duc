'use strict';
/* global LABEL, api, esc, keyed, money, showDay, stats, stockCell, stockTable */
/* exported KskBilling */

Object.assign(LABEL,{
 ksk_billing_closed:'Chốt quyết toán KSK',
 ksk_billing_reopened:'Mở lại quyết toán KSK',
 ksk_transfer_receipt:'Phiếu chuyển khoản KSK',
 ksk_transfer_recorded:'Ghi nhận chuyển khoản KSK',
 ksk_transfer_voided:'Hủy phiếu chuyển khoản KSK'
});

const KskBilling={
 view(bill){
  const rows=bill.rows.map(item=>'<tr>'+[
   stockCell(showDay(item.exam_date),'c'),stockCell(item.location),stockCell(item.package_name),
   stockCell(money(item.unit_price),'r'),stockCell(item.admitted,'r'),stockCell(item.absent,'r'),
   stockCell(money(item.amount),'r')
  ].join('')+'</tr>');
  const breakdown=stockTable('ksk-billing-breakdown',[
   ['Ngày khám',118,'c'],['Đoàn',170],['Gói khám',156],['Đơn giá',140,'r'],
   ['Đã tiếp nhận',126,'r'],['Vắng',92,'r'],['Thành tiền',146,'r']
  ],rows);
  const receipts=bill.receipts.map(receipt=>'<tr>'+[
   stockCell('#'+receipt.id),stockCell(showDay(receipt.recorded_at),'c'),stockCell(receipt.transaction_code),
   stockCell(money(receipt.amount),'r'),stockCell(receipt.void_reason?'Đã hủy':'Đã thu','c'),
   stockCell(receipt.recorded_by),
   stockCell(receipt.void_reason?[receipt.void_reason,receipt.voided_by,showDay(receipt.voided_at)].join(' · '):'')
  ].join('')+'</tr>');
  const history=stockTable('ksk-billing-receipts',[
   ['Phiếu',94],['Ngày ghi nhận',156,'c'],['Mã giao dịch',164],['Số tiền',150,'r'],
   ['Trạng thái',112,'c'],['Người lập',168],['Thông tin hủy',235]
  ],receipts);
  return `<div class="multi-actions"><button type="button" class="ghost" data-ksk-action="billing-back">Về hợp đồng</button></div>
   <section class="card"><h2>Quyết toán hợp đồng ${esc(bill.contract_number)}</h2>
   <p>${esc(bill.company_name)} · ${bill.closed?'Đã chốt ngày '+showDay(bill.closed_at):'Chưa chốt'}</p>
   ${stats([['Phải thu',money(bill.amount)],['Đã thu',money(bill.paid)],['Còn phải thu',money(bill.due)]])}
   ${this.settlementActions(bill)}${breakdown}</section>
   <section class="card"><h2>Phiếu chuyển khoản</h2>${history}${this.receiptActions(bill)}</section>`;
 },

 settlementActions(bill){
  if(!bill.closed){
   return `<form data-ksk-billing-form="close"><button class="btn" type="submit" ${bill.can_close?'':'disabled'}>Chốt quyết toán</button>
    ${bill.can_close?'':'<p>Cần đối chiếu người chờ khám, người vắng và trả kết quả trước khi chốt.</p>'}</form>`;
  }
  const reopen=bill.paid?'':
   `<details class="ksk-editor"><summary>Mở lại quyết toán</summary>
    <form class="grid ksk-form" data-ksk-billing-form="reopen">
     <label class="field full">Lý do mở lại<textarea name="reason" maxlength="500" required></textarea></label>
     <button class="btn" type="submit">Xác nhận mở lại</button>
    </form></details>`;
  return `<div class="ksk-billing-actions"><button type="button" class="ghost" data-ksk-action="billing-export">Tải bảng kê Excel</button>${reopen}</div>`;
 },

 receiptActions(bill){
  const record=bill.closed&&bill.due>0?
   `<form class="ksk-form ksk-billing-input" data-ksk-billing-form="record">
    <label class="field">Số tiền về (đồng)<input name="amount" type="number" step="1" min="1" max="${bill.due}" required></label>
    <label class="field">Mã giao dịch<input name="transaction_code" maxlength="120" required></label>
    <div class="full"><button class="btn" type="submit">Ghi nhận tiền về</button></div>
   </form>`:'';
  const options=bill.receipts.filter(row=>!row.void_reason).map(row=>
   `<option value="${row.id}">#${row.id} · ${esc(row.transaction_code)} · ${esc(money(row.amount))}</option>`).join('');
  const cancel=options?`<details class="ksk-editor"><summary>Hủy phiếu nhập sai</summary>
   <form class="grid ksk-form" data-ksk-billing-form="void">
    <label class="field">Phiếu cần hủy<select name="receipt_id" required><option value="">— Chọn phiếu —</option>${options}</select></label>
    <label class="field">Lý do hủy<textarea name="reason" maxlength="500" required></textarea></label>
    <div class="full"><button class="btn" type="submit">Xác nhận hủy phiếu</button></div>
   </form></details>`:'';
  return record+cancel;
 },

 async submit(form,path){
  const action=form.dataset.kskBillingForm;
  const fields=new FormData(form);
  const reason=String(fields.get('reason')||'').trim();
  if(action==='record'){
   await keyed('ksk-transfer:'+path,path+'/receipts',{
    amount:Number(fields.get('amount')),transaction_code:String(fields.get('transaction_code')).trim()
   });
   return 'Đã ghi nhận phiếu chuyển khoản.';
  }
  if(action==='close'){
   if(!window.confirm('Chốt số phải thu và khóa tiếp nhận cho hợp đồng này?'))return '';
   await api(path+'/close',{method:'POST'});
   return 'Đã chốt quyết toán.';
  }
  if(action==='reopen'){
   await api(path+'/reopen',{method:'POST',body:{reason}});
   return 'Đã mở lại quyết toán.';
  }
  if(!window.confirm('Hủy phiếu đã chọn? Số tiền của phiếu sẽ được cộng lại vào khoản còn phải thu.'))return '';
  await api(path+'/receipts/'+Number(fields.get('receipt_id'))+'/void',{method:'POST',body:{reason}});
  return 'Đã hủy phiếu chuyển khoản.';
 }
};
