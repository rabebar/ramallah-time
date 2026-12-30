document.querySelectorAll('[data-open]').forEach(button=>button.addEventListener('click',()=>document.getElementById(button.dataset.open)?.showModal()));
document.querySelectorAll('[data-close]').forEach(button=>button.addEventListener('click',()=>button.closest('dialog')?.close()));
document.querySelectorAll('dialog').forEach(dialog=>dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close()}));
document.querySelectorAll('tr[data-href]').forEach(row=>row.addEventListener('click',event=>{if(!event.target.closest('.msg-cell'))location.href=row.dataset.href}));
// "your order is ready": remember when it was opened in WhatsApp, and ask before a second time
document.querySelectorAll('[data-ready-msg]').forEach(link=>link.addEventListener('click',event=>{
  const box=link.closest('.ready-msg'),note=box.querySelector('small');
  if(box.classList.contains('is-sent')&&!confirm(`${note.textContent.trim()}\nهل تريد إرسال الرسالة للزبون مرة ثانية؟`)){event.preventDefault();return}
  fetch(link.dataset.readyMsg,{method:'POST',keepalive:true}).then(r=>r.ok?r.json():Promise.reject()).then(data=>{box.classList.add('is-sent');note.textContent=`تم الإرسال ✓ ${data.sent}`}).catch(()=>{note.textContent='لم يتم حفظ الإرسال. تحقق من الإنترنت.'});
}));
document.querySelector('dialog[data-auto-open="1"]')?.showModal();
document.querySelectorAll('[data-stand]').forEach(button=>button.addEventListener('click',()=>{button.closest('form').elements.location.value=button.dataset.stand}));
if(location.hash==='#deliver')document.getElementById('deliver-items')?.showModal();

const flexNavToggle=document.querySelector('[data-flex-nav-toggle]');
const flexMainNav=document.getElementById('flex-main-nav');
if(flexNavToggle&&flexMainNav){
  flexNavToggle.addEventListener('click',()=>{
    const open=flexMainNav.classList.toggle('is-open');
    flexNavToggle.setAttribute('aria-expanded',String(open));
  });
  document.addEventListener('click',event=>{
    if(!flexMainNav.classList.contains('is-open')||flexMainNav.contains(event.target)||flexNavToggle.contains(event.target))return;
    flexMainNav.classList.remove('is-open');
    flexNavToggle.setAttribute('aria-expanded','false');
  });
}

let flexInstallPrompt=null;
const flexInstallButtons=[...document.querySelectorAll('[data-flex-install]')];
const flexStandalone=window.matchMedia('(display-mode: standalone)').matches||window.navigator.standalone===true;
const updateFlexInstallButtons=()=>flexInstallButtons.forEach(button=>button.hidden=flexStandalone);
window.addEventListener('beforeinstallprompt',event=>{
  event.preventDefault();
  flexInstallPrompt=event;
  updateFlexInstallButtons();
});
window.addEventListener('appinstalled',()=>flexInstallButtons.forEach(button=>button.hidden=true));
flexInstallButtons.forEach(button=>button.addEventListener('click',async()=>{
  if(flexInstallPrompt){
    await flexInstallPrompt.prompt();
    await flexInstallPrompt.userChoice;
    flexInstallPrompt=null;
  }else{
    button.textContent='من قائمة المتصفح اختر «تثبيت FLEX»';
    setTimeout(()=>button.textContent='تثبيت FLEX على الكمبيوتر',5000);
  }
}));
updateFlexInstallButtons();

const cart=document.getElementById('cart');
const cartItems=[];
const escapeHtml=value=>String(value??'').replace(/[&<>'"]/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
const appScript=document.querySelector('script[src*="/static/app.js"]');
const appBase=appScript?new URL('../',appScript.src).pathname:'./';
const quantityRules=unit=>unit==='قطعة'?{min:1,step:1}:{min:0.1,step:0.1};
const applyQuantityRules=(input,unit)=>{const rules=quantityRules(unit);input.min=String(rules.min);input.step=String(rules.step);if(Number(input.value)<rules.min)input.value=String(rules.min)};
const CURRENCY=(()=>{const d=document.body?.dataset||{};const decimals=Number.parseInt(d.currencyDecimals,10);return{symbol:d.currencySymbol||'₪',decimals:Number.isFinite(decimals)?decimals:2,step:d.currencyStep||'0.01'}})();
const amount=value=>(Number(value)||0).toFixed(CURRENCY.decimals);
const money=value=>`${amount(Math.max(Number(value)||0,0))} ${CURRENCY.symbol}`;
// Like money(), but a shortage keeps its minus sign.
const signedMoney=value=>{const text=amount(value);return `${Number(text)===0?amount(0):text} ${CURRENCY.symbol}`};
function updateOrderTotal(){
  const subtotal=cartItems.reduce((sum,item)=>sum+(Number(item.price)||0)*(Number(item.quantity)||0),0);
  const discount=Math.max(Number(document.querySelector('#new-order [name="discount"]')?.value)||0,0);
  const paid=Math.max(Number(document.querySelector('#new-order [name="paid"]')?.value)||0,0);
  const total=Math.max(subtotal-discount,0);
  const balance=Math.max(total-paid,0);
  const subtotalView=document.getElementById('live-subtotal'); if(subtotalView)subtotalView.textContent=money(subtotal);
  const totalView=document.getElementById('live-total'); if(totalView)totalView.textContent=money(total);
  const balanceView=document.getElementById('live-balance'); if(balanceView)balanceView.textContent=money(balance);
}
function renderCart(){
  if(!cart)return;
  if(!cartItems.length){cart.innerHTML='<p class="empty">لم تتم إضافة قطع بعد.</p>';updateOrderTotal();return;}
  cart.innerHTML=cartItems.map((item,index)=>{const rules=quantityRules(item.unit);return `<div class="cart-line"><span><b>${escapeHtml(item.name)}${item.treatment&&item.treatment!=='حسب الوصف'?` — ${escapeHtml(item.treatment)}`:''}</b><small>${money(item.price)} / ${escapeHtml(item.unit)}</small>${item.note?`<small class="item-note">ملاحظة: ${escapeHtml(item.note)}</small>`:''}</span><input type="hidden" name="item_type[]" value="${item.manual?'manual':'catalog'}"><input type="hidden" name="service_id[]" value="${item.manual?'':item.id}"><input type="hidden" name="manual_name[]" value="${escapeHtml(item.manual?item.name:'')}"><input type="hidden" name="item_treatment[]" value="${escapeHtml(item.treatment||'حسب الوصف')}"><input type="hidden" name="item_unit[]" value="${escapeHtml(item.unit)}"><input type="hidden" name="item_price[]" value="${Number(item.price)}"><input type="hidden" name="item_note[]" value="${escapeHtml(item.note||'')}"><input type="hidden" name="save_manual[]" value="${item.save?'1':'0'}"><input aria-label="الكمية" name="quantity[]" type="number" min="${rules.min}" step="${rules.step}" value="${item.quantity}"><b>${money(item.price*item.quantity)}</b><button type="button" data-remove="${index}">×</button></div>`}).join('');
  cart.querySelectorAll('input[name="quantity[]"]').forEach((input,index)=>input.addEventListener('input',()=>{cartItems[index].quantity=Number(input.value||1);renderCart()}));
  cart.querySelectorAll('[data-remove]').forEach(button=>button.addEventListener('click',()=>{cartItems.splice(Number(button.dataset.remove),1);renderCart()}));
  updateOrderTotal();
}
const servicePicker=document.getElementById('service-picker');
if(servicePicker){
  const services=JSON.parse(servicePicker.dataset.services||'[]');
  const categorySelect=document.getElementById('service-category');
  const serviceSelect=document.getElementById('service-choice');
  const serviceQuantity=document.getElementById('service-quantity');
  const serviceNote=document.getElementById('service-note');
  const addSelected=document.getElementById('add-selected-service');
  const manualForm=document.getElementById('manual-service-form');
  categorySelect.addEventListener('change',()=>{
    const options=services.filter(service=>service.category===categorySelect.value);
    serviceSelect.innerHTML='<option value="">اختر الخدمة</option>'+options.map(service=>`<option value="${service.id}">${escapeHtml(service.name)}${service.treatment&&service.treatment!=='حسب الوصف'?` — ${escapeHtml(service.treatment)}`:''} — ${money(service.price)} / ${escapeHtml(service.unit)}</option>`).join('');
    serviceSelect.disabled=!options.length; addSelected.disabled=true;
  });
  serviceSelect.addEventListener('change',()=>{const service=services.find(item=>String(item.id)===serviceSelect.value);addSelected.disabled=!service;if(service)applyQuantityRules(serviceQuantity,service.unit)});
  addSelected.addEventListener('click',()=>{
    const service=services.find(item=>String(item.id)===serviceSelect.value); if(!service)return;
    const quantity=Math.max(Number(serviceQuantity.value||1),0.01);
    const note=serviceNote.value.trim();
    const found=cartItems.find(item=>!item.manual&&item.id===service.id&&item.note===note);
    if(found)found.quantity+=quantity;else cartItems.push({...service,quantity,note,manual:false,save:false});
    renderCart(); serviceQuantity.value='1'; serviceNote.value='';
  });
  document.getElementById('show-manual-service').addEventListener('click',()=>{manualForm.hidden=!manualForm.hidden; if(!manualForm.hidden)document.getElementById('manual-service-name').focus()});
  const manualUnit=document.getElementById('manual-service-unit');
  const manualQuantity=document.getElementById('manual-service-quantity');
  manualUnit.addEventListener('change',()=>applyQuantityRules(manualQuantity,manualUnit.value));
  document.getElementById('add-manual-service').addEventListener('click',()=>{
    const name=document.getElementById('manual-service-name').value.trim();
    const treatment=document.getElementById('manual-service-treatment').value;
    const unit=document.getElementById('manual-service-unit').value;
    const price=Math.max(Number(document.getElementById('manual-service-price').value||0),0);
    const quantity=Math.max(Number(manualQuantity.value||1),quantityRules(unit).min);
    const note=document.getElementById('manual-service-note').value.trim();
    if(!name){document.getElementById('manual-service-name').focus();return;}
    cartItems.push({id:`manual-${Date.now()}`,name,treatment,unit,price,quantity,note,manual:true,save:document.getElementById('manual-service-save').checked});
    renderCart(); document.getElementById('manual-service-name').value=''; document.getElementById('manual-service-price').value='0'; document.getElementById('manual-service-quantity').value='1'; document.getElementById('manual-service-note').value='';
  });
}
document.querySelectorAll('#new-order [name="discount"],#new-order [name="paid"]').forEach(input=>input.addEventListener('input',updateOrderTotal));
updateOrderTotal();

const cashClosingForm=document.getElementById('cash-closing-form');
if(cashClosingForm){
  const openingInput=document.getElementById('opening-cash');
  const actualInput=document.getElementById('actual-cash');
  const expectedView=document.getElementById('expected-cash');
  const differenceView=document.getElementById('cash-difference');
  const differenceBox=differenceView?.closest('.cash-difference');
  const cashReceived=Number(cashClosingForm.dataset.cashReceived)||0;
  const expenses=Number(cashClosingForm.dataset.expenses)||0;
  const updateCashClosing=()=>{
    const opening=Math.max(Number(openingInput?.value)||0,0);
    const expected=opening+cashReceived-expenses;
    if(expectedView)expectedView.textContent=signedMoney(expected);
    if(!actualInput?.value){
      if(differenceView)differenceView.textContent='—';
      differenceBox?.classList.remove('is-balanced','has-difference');
      return;
    }
    const difference=(Number(actualInput.value)||0)-expected;
    if(differenceView)differenceView.textContent=signedMoney(difference);
    differenceBox?.classList.toggle('is-balanced',Math.abs(difference)<0.01);
    differenceBox?.classList.toggle('has-difference',Math.abs(difference)>=0.01);
  };
  openingInput?.addEventListener('input',updateCashClosing);
  actualInput?.addEventListener('input',updateCashClosing);
  updateCashClosing();
}

const customerLookupInput=document.getElementById('customer-lookup-input');
const customerLookupResults=document.getElementById('customer-lookup-results');
const orderCustomerName=document.getElementById('order-customer-name');
const orderCustomerPhone=document.getElementById('order-customer-phone');
const orderCustomerSuggestions=document.getElementById('order-customer-suggestions');
const selectedCustomerId=document.getElementById('selected-customer-id');
let customerTimer;
const fetchCustomers=async query=>{
  if(query.trim().length<2)return [];
  const response=await fetch(`${appBase}api/customers?q=${encodeURIComponent(query.trim())}`);
  return response.ok?(await response.json()).customers:[];
};
const statusLabel=status=>({'مستلم':'مستلم من الزبون','تم التسليم':'تم التسليم للزبون'})[status]||status;
const formatDateTime=value=>{const match=String(value||'').match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}))?/);return match?`${match[3]}/${match[2]}/${match[1]}${match[4]?` · ${match[4]}`:''}`:String(value||'')};
const customerMarkup=customers=>customers.length?customers.map(customer=>`<article class="customer-result"><div><b>${escapeHtml(customer.name)}</b><span><bdi class="phone-ltr">${escapeHtml(customer.phone)}</bdi> · ${escapeHtml(customer.address||'')} · ${customer.open_count} طلب مفتوح</span></div><div class="customer-open-orders">${customer.orders.length?customer.orders.map(order=>`<a href="${appBase}orders/${order.id}">${escapeHtml(order.order_no)} · ${escapeHtml(statusLabel(order.status))}${order.ready&&order.status!=='جاهز'?' · الباقي جاهز':''}${order.location?` · المكان: ${escapeHtml(order.location)}`:''}${order.due_date?` · ${escapeHtml(formatDateTime(order.due_date))}`:''}</a>`).join(''):'<span>لا توجد طلبات مفتوحة</span>'}</div><a class="soft" href="${appBase}customers/${customer.id}">فتح ملف الزبون</a></article>`).join(''):'<p class="empty">لم يُعثر على زبون مطابق. أضفه أولاً من زر «زبون جديد».</p>';
const runCustomerSearch=(input,results,compact=false)=>{
  clearTimeout(customerTimer);
  const query=input.value;
  if(query.trim().length<2){results.hidden=true;results.innerHTML='';return;}
  customerTimer=setTimeout(async()=>{const customers=await fetchCustomers(query);results.innerHTML=customerMarkup(customers);results.hidden=false;},220);
};
if(customerLookupInput)customerLookupInput.addEventListener('input',()=>runCustomerSearch(customerLookupInput,customerLookupResults));
[orderCustomerName,orderCustomerPhone].filter(Boolean).forEach(input=>input.addEventListener('input',()=>{selectedCustomerId.value='';runCustomerSearch(input,orderCustomerSuggestions,true)}));

if('serviceWorker' in navigator){
  if(appScript){
    const workerUrl=new URL('../sw.js',appScript.src);
    const workerScope=new URL('../',appScript.src).pathname;
    navigator.serviceWorker.register(workerUrl.pathname,{scope:workerScope}).catch(()=>{});
  }
}
// Delivery alerts: a morning summary, 30 minutes before each delivery, and when one is late.
// Shown through the service worker so they work in the browser and the installed app alike.
// Every alert is also kept in the bell at the top, so the dot on the app icon always has something to open.
const alertsKey=document.body.dataset.alerts;
const alertPath=url=>{try{return new URL(url,location.href).pathname}catch(error){return ''}};
let alerts=[];
const loadAlerts=()=>{try{alerts=JSON.parse(localStorage.getItem(alertsKey)||'[]')}catch(error){alerts=[]}if(!Array.isArray(alerts))alerts=[]};
const saveAlerts=()=>{alerts=alerts.filter(alert=>Date.now()-alert.at<7*864e5).sort((a,b)=>b.at-a.at).slice(0,20);try{localStorage.setItem(alertsKey,JSON.stringify(alerts))}catch(error){}};
const keepAlert=(title,body,url,at=Date.now())=>{loadAlerts();alerts=alerts.filter(alert=>alert.url!==url);alerts.push({title,body,url,at,read:false});saveAlerts()};
const trayAlerts=async()=>{try{const registration=await navigator.serviceWorker?.getRegistration(appBase);return registration?.getNotifications?await registration.getNotifications():[]}catch(error){return []}};
const paintBell=()=>{
  const bell=document.getElementById('flex-bell');if(!bell)return;
  const unread=alerts.filter(alert=>!alert.read).length,mark=bell.querySelector('i');
  mark.textContent=unread;mark.hidden=!unread;
  bell.setAttribute('aria-label',unread?`الإشعارات، ${unread} جديد`:'الإشعارات');
  try{(unread?navigator.setAppBadge?.(unread):navigator.clearAppBadge?.())?.catch(()=>{})}catch(error){}
};
// Alerts still waiting on the phone come into the bell; the ones already read leave the phone.
const syncAlerts=async()=>{
  if(!alertsKey)return;
  const waiting=await trayAlerts();
  loadAlerts();
  waiting.forEach(notice=>{
    const url=notice.data?.url;
    if(!url||notice.data?.test||notice.title==='FLEX'){notice.close();return;}
    const known=alerts.find(alert=>alert.url===url);
    if(!known)alerts.push({title:notice.title,body:notice.body,url,at:notice.timestamp||Date.now(),read:alertPath(url)===location.pathname});
    if((known||alerts[alerts.length-1]).read)notice.close();
  });
  saveAlerts();paintBell();
};
const readAlerts=async test=>{loadAlerts();alerts.forEach(alert=>{if(test(alert))alert.read=true});saveAlerts();await syncAlerts()};
const flexNotify=async(title,body,url)=>{
  if(url&&alertsKey){keepAlert(title,body,url);paintBell();}
  if(!('Notification' in window)||Notification.permission!=='granted')return;
  const options={body,icon:`${appBase}static/flex-app-icon-192.png`,badge:`${appBase}static/flex-app-icon-192.png`,data:{url:url||`${appBase}deliveries`,test:!url},tag:url||title,lang:'ar',dir:'rtl'};
  try{
    const registration=await navigator.serviceWorker?.getRegistration(appBase);
    if(registration){await registration.showNotification(title,options);if(!url)setTimeout(syncAlerts,6000);return;}
  }catch(error){}
  try{const notice=new Notification(title,options);notice.onclick=()=>{window.focus();location.href=options.data.url;};}catch(error){}
};
const remember=(key)=>{try{if(localStorage.getItem(key))return false;localStorage.setItem(key,'1');return true;}catch(error){return true;}};
const checkDeliveries=async()=>{
  if(!alertsKey)return;
  let data;
  try{const response=await fetch(`${appBase}api/deliveries`,{headers:{'Accept':'application/json'}});if(!response.ok)return;data=await response.json();}catch(error){return;}
  // an order already handed over, or a summary from another day, no longer needs attention
  const open=new Set(data.orders.map(order=>alertPath(order.url)));
  const finished=alert=>/\/orders\/\d+$/.test(alertPath(alert.url))?!open.has(alertPath(alert.url)):!data.count||new Date(alert.at).toDateString()!==new Date().toDateString();
  await syncAlerts();
  await readAlerts(finished);
  alerts=alerts.filter(alert=>!finished(alert));saveAlerts();paintBell();
  if(data.count&&remember(`${alertsKey}-day-${data.today}`)){
    // orders due today and orders left from earlier days are two different things: say which is which
    const orders=number=>number===1?'طلب واحد':number===2?'طلبان':number<=10?`${number} طلبات`:`${number} طلبًا`;
    const due=data.orders.filter(order=>String(order.due).slice(0,10)===data.today),old=data.orders.length-due.length;
    const first=due.find(order=>order.minutes_left>=0)||due[0];
    const late=old?`${orders(old)} من أيام سابقة لم يتم ${old===1?'تسليمه':old===2?'تسليمهما':'تسليمها'} بعد`:'';
    await flexNotify(due.length?'FLEX — تسليمات اليوم':'FLEX — طلبات متأخرة',
      due.length?`لديك ${orders(due.length)} للتسليم اليوم${due.length>1?'، أولها':''} الساعة ${String(first.due).slice(11,16)} (${first.customer}).${late?` ولديك أيضًا ${late}.`:''}`:`لا توجد تسليمات اليوم، ولديك ${late}.`,`${appBase}deliveries`);
  }
  for(const order of data.orders){
    if(order.minutes_left>=0&&order.minutes_left<=30&&remember(`flex-soon-${order.id}-${order.due}`))
      await flexNotify(`موعد تسليم بعد ${order.minutes_left} دقيقة`,`${order.order_no} · ${order.customer} · ${statusLabel(order.status)}`,order.url);
    if(order.minutes_left<0&&order.minutes_left>-24*60&&remember(`flex-late-${order.id}-${order.due}`))
      await flexNotify('طلب تأخّر عن موعده',`${order.order_no} · ${order.customer} · كان موعده ${String(order.due).slice(11,16)}`,order.url);
  }
};
const flexBell=document.getElementById('flex-bell'),alertsWindow=document.getElementById('flex-alerts');
if(flexBell&&alertsWindow&&alertsKey){
  loadAlerts();paintBell();
  flexBell.addEventListener('click',async()=>{
    await syncAlerts();
    const list=alertsWindow.querySelector('.alerts-list');list.replaceChildren();
    alerts.forEach(alert=>{
      const link=document.createElement('a'),title=document.createElement('b'),body=document.createElement('span'),time=document.createElement('small');
      link.href=alertPath(alert.url);link.className=alert.read?'':'is-new';title.textContent=alert.title;body.textContent=alert.body;
      const at=new Date(alert.at),pad=value=>String(value).padStart(2,'0');
      time.textContent=`${pad(at.getDate())}/${pad(at.getMonth()+1)} · ${pad(at.getHours())}:${pad(at.getMinutes())}`;
      link.append(title,body,time);list.append(link);
    });
    if(!alerts.length){const empty=document.createElement('p');empty.className='empty';empty.textContent='لا توجد إشعارات.';list.append(empty)}
    alertsWindow.showModal();
    readAlerts(()=>true);
  });
  alertsWindow.querySelector('.icon-close').addEventListener('click',()=>alertsWindow.close());
  readAlerts(alert=>alertPath(alert.url)===location.pathname);
}
checkDeliveries();
setInterval(checkDeliveries,10*60*1000);
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')checkDeliveries();});
const enableNotifications=document.getElementById('enable-notifications');
if(enableNotifications){
  if(!('Notification' in window)){enableNotifications.textContent='غير مدعوم على هذا الجهاز';enableNotifications.disabled=true}
  else if(Notification.permission==='granted')enableNotifications.textContent='التنبيهات مفعّلة';
  enableNotifications.addEventListener('click',async()=>{const result=await Notification.requestPermission();enableNotifications.textContent=result==='granted'?'التنبيهات مفعّلة':'لم يتم السماح بالتنبيهات';if(result==='granted'){flexNotify('FLEX','التنبيهات مفعّلة. سيتم تذكيرك بمواعيد التسليم.');checkDeliveries();}});
}

const scanForm=document.getElementById('scan-form');
const scanInput=document.getElementById('scan-input');
if(scanForm)scanForm.addEventListener('submit',async event=>{
  const code=scanInput.value.trim();
  if(!/^FLEX-?\d+$/i.test(code))return;
  event.preventDefault();
  const response=await fetch('api/scan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code})});
  const data=await response.json();
  if(data.ok)location.href=data.url;else alert(data.message);
});

const newCategorySelect=document.getElementById('new-service-category-select');
if(newCategorySelect){
  const categoryField=document.getElementById('new-category-field');
  const categoryInput=document.getElementById('new-category-input');
  const categoryValue=document.getElementById('new-service-category');
  const syncCategory=()=>{
    const isNew=newCategorySelect.value==='__new__';
    categoryField.hidden=!isNew; categoryInput.required=isNew;
    categoryValue.value=isNew?categoryInput.value.trim():newCategorySelect.value;
    if(isNew)categoryInput.focus();
  };
  newCategorySelect.addEventListener('change',syncCategory);
  categoryInput.addEventListener('input',syncCategory);
}
const serviceTableSearch=document.getElementById('service-table-search');
if(serviceTableSearch)serviceTableSearch.addEventListener('input',()=>{const query=serviceTableSearch.value.trim().toLowerCase();document.querySelectorAll('[data-service-row]').forEach(row=>{const values=[row.textContent,...[...row.querySelectorAll('input,select')].map(field=>field.value)].join(' ').toLowerCase();row.hidden=Boolean(query&&!values.includes(query))})});
const customerDirectorySearch=document.getElementById('customer-directory-search');
if(customerDirectorySearch){
  const normalizeArabic=value=>String(value||'').toLowerCase().normalize('NFKD').replace(/[\u064b-\u065f\u0670]/g,'').replace(/[إأآٱ]/g,'ا').replace(/ى/g,'ي').replace(/ة/g,'ه');
  const phoneDigits=value=>String(value||'').replace(/\D/g,'').replace(/^0+/,'').replace(/^(970|972|962|965|963)/,'');
  const emptyResult=document.getElementById('customer-search-empty');
  customerDirectorySearch.addEventListener('input',()=>{
    const query=customerDirectorySearch.value.trim();
    const normalizedQuery=normalizeArabic(query);
    const queryPhone=phoneDigits(query);
    let visible=0;
    document.querySelectorAll('[data-customer-card]').forEach(card=>{
      const textMatch=!query||normalizeArabic(card.textContent).includes(normalizedQuery);
      const phoneMatch=Boolean(queryPhone.length>=3&&phoneDigits(card.textContent).includes(queryPhone));
      card.hidden=!(textMatch||phoneMatch);
      if(!card.hidden)visible+=1;
    });
    if(emptyResult)emptyResult.hidden=!query||visible>0;
  });
}

const invoiceEditList=document.getElementById('invoice-edit-list');
const updateInvoiceEditTotal=()=>{
  if(!invoiceEditList)return;
  let subtotal=0;
  invoiceEditList.querySelectorAll('.invoice-edit-row').forEach(row=>{
    const quantity=Math.max(Number(row.querySelector('[name="quantity[]"]').value)||0,0);
    const price=Math.max(Number(row.querySelector('[name="unit_price[]"]').value)||0,0);
    const lineTotal=quantity*price; subtotal+=lineTotal;
    row.querySelector('.invoice-edit-line-total').textContent=money(lineTotal);
  });
  const discount=Math.max(Number(document.querySelector('#edit-invoice [name="discount"]')?.value)||0,0);
  document.getElementById('edit-invoice-subtotal').textContent=money(subtotal);
  document.getElementById('edit-invoice-total').textContent=money(Math.max(subtotal-discount,0));
};
if(invoiceEditList){
  invoiceEditList.addEventListener('input',updateInvoiceEditTotal);
  invoiceEditList.addEventListener('change',event=>{if(event.target.matches('[name="unit[]"]'))applyQuantityRules(event.target.closest('.invoice-edit-row').querySelector('[name="quantity[]"]'),event.target.value);updateInvoiceEditTotal()});
  invoiceEditList.addEventListener('click',event=>{const remove=event.target.closest('.remove-invoice-row');if(remove){remove.closest('.invoice-edit-row').remove();updateInvoiceEditTotal()}});
  document.querySelector('#edit-invoice [name="discount"]')?.addEventListener('input',updateInvoiceEditTotal);
  document.getElementById('add-invoice-row')?.addEventListener('click',()=>{invoiceEditList.insertAdjacentHTML('beforeend','<div class="invoice-edit-row"><input type="hidden" name="item_id[]" value=""><input name="item_name[]" aria-label="الخدمة" placeholder="اسم الخدمة" required><input name="quantity[]" type="number" min="1" step="1" value="1" aria-label="الكمية" required><select name="unit[]" aria-label="الوحدة"><option>قطعة</option><option>كيلو</option><option>متر</option><option>متر مربع</option></select><input name="unit_price[]" type="number" min="0" step="'+CURRENCY.step+'" value="0" aria-label="السعر" required><input name="item_note[]" aria-label="الملاحظة" placeholder="ملاحظة"><b class="invoice-edit-line-total">'+money(0)+'</b><button type="button" class="icon-close remove-invoice-row" aria-label="حذف البند">×</button></div>');updateInvoiceEditTotal()});
  updateInvoiceEditTotal();
}

document.querySelectorAll('[data-password-toggle]').forEach(button=>{
  const input=button.parentElement.querySelector('input');
  if(!input)return;
  button.addEventListener('click',()=>{
    const show=input.type==='password';
    input.type=show?'text':'password';
    button.setAttribute('aria-pressed',String(show));
    button.setAttribute('aria-label',show?'إخفاء كلمة المرور':'إظهار كلمة المرور');
    input.focus();
  });
});
document.querySelectorAll('[data-match]').forEach(confirmInput=>{
  const original=document.getElementById(confirmInput.dataset.match);
  const hint=document.getElementById('password-match-hint');
  if(!original)return;
  const check=()=>{
    const filled=confirmInput.value.length>0;
    const same=confirmInput.value===original.value;
    confirmInput.setCustomValidity(filled&&!same?'كلمتا المرور غير متطابقتين':'');
    if(hint){hint.textContent=!filled?'':same?'كلمتا المرور متطابقتان':'كلمتا المرور غير متطابقتين';hint.className='password-hint '+(!filled?'':same?'ok':'bad');}
  };
  confirmInput.addEventListener('input',check);
  original.addEventListener('input',check);
});
const registerCurrency=document.getElementById('register-currency');
if(registerCurrency){
  let prefixes={};try{prefixes=JSON.parse(registerCurrency.dataset.currencyPrefixes||'{}')}catch(error){prefixes={}}
  const prefixSelect=registerCurrency.form?.querySelector('[name=phone_prefix]');
  let prefixTouched=false;
  prefixSelect?.addEventListener('change',()=>{prefixTouched=true});
  registerCurrency.addEventListener('change',()=>{const code=prefixes[registerCurrency.value];if(prefixSelect&&code&&!prefixTouched)prefixSelect.value='00'+code});
}
// Barcode scanners type like a keyboard and end with Enter. A FLEX order code
// scanned on any page (outside a text field) opens that order. Physical key
// codes are used so it works even when the keyboard is set to Arabic.
(()=>{
  let buffer='', last=0;
  const keyChar=event=>{
    const code=event.code||'';
    if(/^Key[A-Z]$/.test(code))return code.slice(3);
    if(/^(Digit|Numpad)[0-9]$/.test(code))return code.slice(-1);
    if(code==='Minus'||code==='NumpadSubtract')return '-';
    return event.key&&event.key.length===1?event.key:'';
  };
  const openOrder=async code=>{
    try{
      const response=await fetch(`${appBase}api/scan`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code})});
      const data=await response.json();
      if(data.ok)location.href=data.url;else alert(data.message);
    }catch(error){}
  };
  document.addEventListener('keydown',event=>{
    const target=event.target;
    const typing=target&&(target.isContentEditable||['INPUT','TEXTAREA','SELECT'].includes(target.tagName));
    const now=Date.now();
    if(now-last>120)buffer='';
    last=now;
    if(event.key==='Enter'){
      const code=buffer.toUpperCase(); buffer='';
      if(/^FLEX-?\d{3,9}$/.test(code)&&(!typing||target.id==='scan-input')){event.preventDefault();openOrder(code);}
      return;
    }
    const ch=keyChar(event);
    if(ch)buffer+=ch;
  },true);
})();

document.querySelectorAll('[data-tick-all]').forEach(button=>button.addEventListener('click',()=>{
  const boxes=[...button.closest('[data-deliver-row]').querySelectorAll('input[type="checkbox"]:not(:disabled)')];
  const tick=boxes.some(box=>!box.checked);
  boxes.forEach(box=>{box.checked=tick});
}));

// "Back" from an order returns to the list it was opened from (today's deliveries, a customer's file, the orders).
(()=>{
  const back=document.querySelector('.back-link');
  const store=value=>{try{if(value===undefined)return sessionStorage.getItem('flex-back')||'';sessionStorage.setItem('flex-back',value)}catch{return ''}};
  const here=location.pathname+location.search+location.hash;
  if(back?.dataset.page==='order_detail'){const from=store();if(from.startsWith('/')&&!from.startsWith('//'))back.setAttribute('href',from)}
  else if(document.body.dataset.signedIn){store(new URLSearchParams(location.search).has('new_order')||document.getElementById('quick')?location.pathname:here);window.addEventListener('hashchange',()=>store(location.pathname+location.search+location.hash))}
})();

// Invoice as a PDF: opens the device's own share menu (WhatsApp and the rest). A browser without one downloads the file
// and offers the customer's chat to attach it to.
// The file is prepared from the first touch, because iPhone opens the menu only right after a tap.
const flexPdfs=new Map();
const flexPdf=link=>{
  if(!flexPdfs.has(link.href))flexPdfs.set(link.href,fetch(link.href).then(r=>{if(!r.ok||r.redirected)throw 0;return r.blob()}).then(b=>new File([b],link.dataset.sharePdf,{type:'application/pdf'})).catch(()=>{flexPdfs.delete(link.href);return null}));
  return flexPdfs.get(link.href);
};
const savePdf=(file,link)=>{
  const save=document.createElement('a');save.href=URL.createObjectURL(file);save.download=file.name;document.body.append(save);save.click();save.remove();
  setTimeout(()=>URL.revokeObjectURL(save.href),60000);
  const box=document.createElement('dialog');box.className='pdf-saved';
  const add=(tag,text,cls)=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;box.append(e);return e};
  add('h2','تم تنزيل الفاتورة');
  add('p',link.dataset.chat?`افتح محادثة الزبون، ثم أرفق الملف ${file.name} من التنزيلات.`:`تجد الملف ${file.name} في التنزيلات، ويمكنك إرفاقه في أي محادثة.`);
  if(link.dataset.chat){const chat=add('a','فتح محادثة الزبون في واتساب','whatsapp-button');chat.href=link.dataset.chat;chat.target='_blank';chat.rel='noopener'}
  add('button','إغلاق','outline').onclick=()=>box.close();
  box.addEventListener('close',()=>box.remove());document.body.append(box);box.showModal();
};
document.addEventListener('pointerdown',event=>{const link=event.target.closest?.('[data-share-pdf]');if(link)flexPdf(link)},{passive:true});
document.addEventListener('click',async event=>{
  const link=event.target.closest?.('[data-share-pdf]');
  if(!link)return;
  event.preventDefault();
  if(link.dataset.busy)return;
  link.dataset.busy='1';
  const label=link.dataset.label||(link.dataset.label=link.textContent);
  const say=(text,back)=>{link.textContent=text;if(back)setTimeout(()=>{link.textContent=label},back)};
  const slow=setTimeout(()=>say('لحظة…'),350);
  const file=await flexPdf(link);
  clearTimeout(slow);
  try{
    if(!file)say('تعذّر تجهيز الفاتورة. تحقق من الإنترنت',4000);
    else if(navigator.canShare&&navigator.canShare({files:[file]})){
      say(label);
      try{await navigator.share({files:[file]})}catch(e){if(e.name==='NotAllowedError')say('الفاتورة جاهزة، اضغط للمشاركة');else{say(label);if(e.name!=='AbortError')savePdf(file,link)}}
    }else{
      say(label);savePdf(file,link);
    }
  }finally{delete link.dataset.busy}
});
// an edited invoice must never be shared from the copy prepared before the edit
window.addEventListener('pageshow',()=>flexPdfs.clear());
