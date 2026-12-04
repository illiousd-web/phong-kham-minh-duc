'use strict';
/* global SCREENS, menus, api, esc, money, reportStats, stockTable, card, stockDownload, notify, vietnamToday, showDay, dateField, parseDay, bindStockTables, auth */

// The smoke harness also loads this asset manually after app.js.
if(typeof SCREENS!=='undefined'&&!SCREENS['s2e-reports']){
 function reportDetails(fields) {
  return `<td class="report-details"><details><summary>Chi tiết</summary><dl>${fields.map(([label,value])=>`<div><dt>${esc(label)}</dt><dd>${value}</dd></div>`).join('')}</dl></details></td>`;
 }

 const S2E={
  reports:[['revenue','Doanh thu'],['visits','Lượt khám'],['cashier','Sổ thu tiền'],['corrections','Sửa/hủy']],
  periods:new WeakMap(),
  rowLimit:500,

  formatCell(value,format){
   const text=esc(value===null?'—':format==='money'?money(value):format==='date'?showDay(value):value);
   if(format==='money'&&value!=null){
    if(Number(value)===0)return '0';
    if(Number(value)<0)return `<span class="report-negative">${text.replace(/^-/,'−')}</span>`;
   }
   return text;
  },

  table(key,columns,rows,{extra=[],total=null}={}){
   const align={money:'r',number:'r',date:'c',center:'c'};
   const renderRow=(row,isTotal=false)=>{
    const cells=columns.map(([,field,format],index)=>{
     const value=isTotal&&index===0?'Tổng kỳ':this.formatCell(row[field],format);
     const title=format==='text'||!format?` title="${esc(row[field])}"`:'';
     return `<td class="${align[format]||''}"${title} data-report-field="${field}">${value}</td>`;
    });
    const detail=extra.length?reportDetails(extra.map(([label,field,format])=>[label,this.formatCell(row[field],format)])):'';
    return `<tr${isTotal?' class="report-total"':''}>${cells.join('')}${detail}</tr>`;
   };
   const widths=columns.map(([label,,format])=>[label,Math.max(format==='date'?172:format==='money'?136:156,label.length*8+32),align[format]]);
   if(extra.length)widths.push(['Chi tiết',225]);
   const body=rows.map(row=>renderRow(row));
   if(total)body.push(renderRow(total,true));
   const empty=rows.length?'':'<p class="hint" role="status">Không có dòng dữ liệu trong kỳ. Chọn kỳ khác rồi bấm Xem.</p>';
   return `<div data-s2e-table="${key}">${total?empty:''}${stockTable('s2e-'+key,widths,body,{
    showHint:false,stockLayout:true,emptyLabel:'Không có dữ liệu trong kỳ. Chọn kỳ khác rồi bấm Xem.'
   })}</div>`;
  },

  revenue(data){
   const columns=[
    ['Ngày','day','date'],['Thuốc','medicine','money'],['Cận lâm sàng','clinical','money'],
    ['Giảm giá','discount','money'],['Đã thu thuần (sau hoàn tiền)','paid','money'],
    ['Chênh lệch trong ngày','outstanding','money'],['Doanh thu','revenue','money']
   ];
   const extra=[
    ['Thủ thuật','procedure','money'],['Khác','other','money'],['Hoàn tiền','refund','money'],
    ['Khoản chưa có giá','unpriced_count','number']
   ];
   if(Object.prototype.hasOwnProperty.call(data.totals,'ksk')){
    extra.push(['Gói KSK doanh nghiệp','ksk','money']);
   }
   if(Object.prototype.hasOwnProperty.call(data.totals,'ksk_transfer')){
    extra.push(['KSK chuyển khoản','ksk_transfer','money']);
   }
   const unpaid=[
    ['Mã NB','patient_code'],['Họ tên','patient_name'],['Ngày khám','visit_date','date'],
    ['Phải thu','charged','money'],['Đã thu thuần (sau hoàn tiền)','paid','money'],['Còn thiếu','known_due','money'],
    ['Khoản chưa có giá','unpriced_count','number'],['Ghi chú','note']
   ];
   return reportStats([
    ['Chưa thu – lượt khám trong kỳ',money(data.totals.known_due)],
    ['Chênh lệch thu – phát sinh trong kỳ',money(data.totals.outstanding)],
    ['Miễn thu đã duyệt',money(data.totals.waived_amount)+' · '+data.totals.waived_visits+' lượt'],
    ['Số lần duyệt miễn thu (kể cả đã mở lại)',data.totals.waiver_approval_count]
   ].map(([label,value])=>[label,esc(value)]))+'<h3>Theo ngày</h3>'+this.table('revenue',columns,data.rows,{extra,total:data.totals})+
    '<h3>Lượt khám còn thiếu tiền</h3>'+this.limitedTable('unpaid',unpaid,data.unpaid_visits);
  },

  visits(data){
   const counts=[['Lượt khám','visits','number'],['Lượt hủy','cancelled','number']];
   return `<p>Tổng lượt khám: <b>${esc(data.total)}</b> · Lượt hủy: <b>${esc(data.cancelled)}</b></p>`+
    '<h3>Theo ngày</h3>'+this.table('visits-day',[['Ngày','day','date'],...counts],data.by_day)+
    '<h3>Theo bác sĩ</h3>'+this.table('visits-doctor',[['Bác sĩ','doctor_name'],...counts],data.by_doctor)+
    '<h3>Theo trạng thái</h3>'+this.table('visits-status',[
     ['Trạng thái','status_name'],['Số lượt','count','number']
    ],data.by_status);
  },

  cashier(data){
   const entries=[
    ['Thời gian thu','collected_at','date'],['Mã NB','patient_code'],['Họ tên','patient_name'],
    ['Số tiền','amount','money'],['Phương thức','method_name'],['Người thu','cashier_name']
   ];
   const totals=[['Số lần','count','number'],['Tổng tiền','amount','money']];
   const transfers=data.ksk_rows?'<h3>KSK chuyển khoản</h3><p>'+esc(money(data.ksk_transfer))+'</p>'+
    this.limitedTable('ksk-transfers',[
     ['Thời gian ghi nhận','collected_at','date'],['Số hợp đồng','contract_number'],['Doanh nghiệp','company_name'],
     ['Mã giao dịch','transaction_code'],['Số tiền','amount','money'],['Người ghi nhận','recorded_by']
    ],data.ksk_rows):'';
   return reportStats([['Tổng tiền thu',this.formatCell(data.total,'money')]])+this.limitedTable('cashier',entries,data.rows)+
    '<h3>Tổng theo người thu tại quầy</h3>'+this.table('cashier-person',[['Người thu','cashier_name'],...totals],data.by_cashier)+
    '<h3>Tổng theo phương thức tại quầy</h3>'+this.table('cashier-method',[['Phương thức','method_name'],...totals],data.by_method)+transfers;
  },

  corrections(data){
   return this.limitedTable('corrections',[
    ['Loại','type','center'],['Mã NB','patient_code'],['Nội dung','content'],['Người','actor'],
    ['Thời gian','occurred_at','date'],['Lý do','reason']
   ],data.rows)+'<h3>Tự duyệt</h3>'+this.limitedTable('self-reviews',[
    ['Loại','type'],['Số tiền','amount','money'],['Người','actor'],
    ['Thời gian (Việt Nam)','occurred_at','center'],['Lý do','reason'],['Quyết định','decision']
   ],data.self_reviews);
  },

  limitedTable(key,columns,rows){
   const hint=rows.length>this.rowLimit
    ?`<p class="hint">Hiển thị ${this.rowLimit}/${rows.length} dòng mới nhất, tải Excel để xem đủ</p>`:'';
   return hint+this.table(key,columns,rows.slice(-this.rowLimit).reverse());
  },

  filter(period){
   return `<div class="s2b-form">${card(`<form class="fields" data-s2e-form data-no-draft>
    <label class="field">Chọn kỳ<select name="period">
     <option value="month">Tháng</option>
     <option value="range" ${period.date_from?'selected':''}>Từ ngày – đến ngày</option>
    </select></label>
    <label class="field">Tháng<input type="month" name="month" value="${esc(period.month||vietnamToday().slice(0,7))}" required></label>
    ${dateField('Từ ngày','s2e_date_from',true,period.date_from)}
    ${dateField('Đến ngày','s2e_date_to',true,period.date_to)}
    <div class="wide"><button type="submit" class="btn" disabled>Xem</button></div>
   </form>`,'Kỳ báo cáo')}</div>`;
  },

  updateFields(form){
   const month=form.elements.period.value==='month';
   for(const [name,visible] of [['month',month],['s2e_date_from',!month],['s2e_date_to',!month]]){
    const input=form.elements.namedItem(name);
    input.disabled=!visible;
    input.closest('.field').classList.toggle('hidden',!visible);
   }
  },

  async report(kind,title,query){
   const download=`<div class="multi-actions"><button type="button" class="ghost" data-s2e-export="${kind}">Tải Excel</button></div>`;
   try{
    const data=await api('/reports/'+kind+'?'+query);
    const warning=data.warning?`<p class="notice error" role="alert">${esc(data.warning).replace(/\r?\n/g,'<br>')}</p>`:'';
    return card(warning+`<p class="hint">${esc(data.note)}</p>`+download+this[kind](data),title);
   }catch(error){
    const message=esc(error.message);
    const retry=error.status===403?'':'<button type="button" class="ghost" data-s2e-retry>Thử lại</button>';
    return card(`<div class="ui6-error" role="alert"><span>${message}${error.status?`<small>Mã lỗi: ${esc(error.status)}</small>`:''}</span>${retry}</div>`,title);
   }
  },

  bindControls(root,session,period){
   const form=root.querySelector('[data-s2e-form]');
   const submit=form.querySelector('button[type="submit"]');
   const tabs=[...root.querySelectorAll('[data-s2e-tab]')];
   const result=root.querySelector('[data-s2e-result]');
   let selected=tabs[0];
   let loading=false;
   const load=async ()=>{
    loading=true;
    submit.disabled=true;
    for(const tab of tabs){
     tab.disabled=true;
     tab.className='ghost';
     tab.setAttribute('aria-pressed',String(tab===selected));
    }
    result.setAttribute('aria-busy','true');
    result.replaceChildren();
    result.insertAdjacentHTML('afterbegin','<div class="r4-state r4-state-loading"><div class="r4-skeleton" aria-hidden="true"><i></i><i></i><i></i></div><p role="status"></p></div>');
    const loadingText=result.querySelector('[role=status]');
    const timer=setTimeout(()=>{loadingText.textContent='Đang tải…';},3000);
    const kind=selected.dataset.s2eTab;
    const query=new URLSearchParams(period).toString();
    const filenamePeriod=period.month||period.date_from+'_'+period.date_to;
    try{
     const html=await this.report(kind,selected.textContent,query);
     if(!root.isConnected||auth!==session)return;
     result.replaceChildren();
     result.insertAdjacentHTML('afterbegin',html);
     bindStockTables(result);
     result.querySelector('[data-s2e-retry]')?.addEventListener('click',load);
     const download=result.querySelector('[data-s2e-export]');
     download?.addEventListener('click',async ()=>{
      download.disabled=true;
      try{
       await stockDownload(`/reports/${kind}/export?${query}`,`Bao_cao_${kind}_${filenamePeriod}.xlsx`);
      }catch(error){
       notify(error.message,true);
      }finally{
       download.disabled=false;
      }
     });
    }finally{
     clearTimeout(timer);
     loading=false;
     result.setAttribute('aria-busy','false');
     submit.disabled=false;
     for(const tab of tabs)tab.disabled=false;
    }
   };

   this.updateFields(form);
   form.elements.period.addEventListener('change',()=>{
    this.updateFields(form);
   });
   form.addEventListener('submit',async event=>{
    event.preventDefault();
    if(loading)return;
    try{
     const fields=new FormData(form);
     if(fields.get('period')==='month'){
      period={month:fields.get('month')};
     }else{
      const date_from=parseDay(fields.get('s2e_date_from'),'Từ ngày');
      const date_to=parseDay(fields.get('s2e_date_to'),'Đến ngày');
      if(!date_from||!date_to)throw new Error('Nhập đủ từ ngày và đến ngày.');
      if(date_from>date_to)throw new Error('Từ ngày phải trước hoặc bằng đến ngày.');
      period={date_from,date_to};
     }
     this.periods.set(session,period);
     await load();
    }catch(error){
     notify(error.message,true);
    }
   });
   for(const tab of tabs){
    tab.addEventListener('click',async ()=>{
     if(loading||selected===tab)return;
     selected=tab;
     await load().catch(error=>notify(error.message,true));
    });
   }
   return load();
  },

  screen(){
   const session=auth;
   const period=this.periods.get(session)||{month:vietnamToday().slice(0,7)};
   const tabs=this.reports.map(([kind,title],index)=>
    `<button type="button" class="ghost" data-s2e-tab="${kind}" aria-pressed="${index===0}" disabled>${esc(title)}</button>`
   ).join('');
   return {
    html:`<div class="s2b-standalone management-reports" data-s2e-screen>
     <div class="tabs" role="group" aria-label="Loại báo cáo">${tabs}</div>
     <div class="r6-report-layout">
      ${this.filter(period)}
      <div data-s2e-result aria-busy="true"></div>
     </div>
    </div>`,
    after(){
     S2E.bindControls(document.querySelector('[data-s2e-screen]'),session,period)
      .catch(error=>notify(error.message,true));
    }
   };
  }
 };

 SCREENS['s2e-reports']=()=>S2E.screen();
 menus.manager.push(['s2e-reports','Báo cáo quản lý']);
 menus.admin.push(['s2e-reports','Báo cáo quản lý']);
}
