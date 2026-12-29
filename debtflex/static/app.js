{
const $=i=>document.getElementById(i),app=$('app');
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
/* كل مبلغ بعملته، ولا تحويل بين العملات. المبالغ أعداد صحيحة بأصغر جزء: أغورة أو فلس */
const unit=c=>10**S.currencies[c].d;
const cash=(a,c)=>{const u=unit(c),r=a%u;return(a/u).toLocaleString('en-US',{minimumFractionDigits:r?2:0,maximumFractionDigits:S.currencies[c].d})+' '+S.currencies[c].s};
const small=(v,c)=>Math.round(num(v)*unit(c)),plain=(a,c)=>(a/unit(c)).toFixed(S.currencies[c].d);
const has=o=>Object.keys(o).length>0,list=o=>Object.entries(o).sort((a,b)=>(b[0]===S.cur)-(a[0]===S.cur)).map(([c,a])=>cash(a,c));
const big=o=>{const l=list(o);return l.length?l[0]+l.slice(1).map(x=>`<small>${x}</small>`).join(''):cash(0,S.cur)};
const sum=()=>{const t={};for(const x of S.customers)for(const c in x.owe)t[c]=(t[c]||0)+x.owe[c];return t};
const curIn=(id,v,l)=>`<select id="${id}" aria-label="${l||'العملة'}">${Object.entries(S.currencies).map(([k,c])=>`<option value="${k}" ${k===v?'selected':''}>${c.n}</option>`).join('')}</select>`;
const norm=s=>String(s||'').trim().replace(/[\u064b-\u0652\u0640]/g,'').toLowerCase().replace(/[أإآٱ]/g,'ا').replace(/ة/g,'ه').replace(/ى/g,'ي').replace(/\s+/g,' ');
const num=s=>parseFloat(String(s).replace(/[٠-٩]/g,d=>'٠١٢٣٤٥٦٧٨٩'.indexOf(d)).replace(/[٫,]/g,'.'))||0;
const newToken=()=>self.crypto?.randomUUID?.()||Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
const day=t=>`${+t.slice(8,10)}/${+t.slice(5,7)}`;
const ago=t=>{const d=Math.round((Date.parse(S.today)-Date.parse(t.slice(0,10)))/864e5);return d<1?'اليوم':d===1?'أمس':d===2?'قبل يومين':d<11?`قبل ${d} أيام`:`قبل ${d} يوماً`};
const bills=n=>n===1?'فاتورة واحدة':n===2?'فاتورتان':n<11?n+' فواتير':n+' فاتورة';
const days=n=>n<=0?'اليوم':n===1?'غداً':n===2?'بعد يومين':n<11?`بعد ${n} أيام`:`بعد ${n} يوماً`;
const CAM='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M3 7h4l2-3h6l2 3h4v13H3z"/><circle cx="12" cy="13" r="4"/></svg>';
const FOOT=$('foot').innerHTML;
let S=null,C=null,Q=[],find='',sort='big',forId=0,undo=null,tm,installEvent=null,sending=false,settledOpen=false;

/* ---------- الاتصال ---------- */
async function api(path,body){
  let r;
  const o={headers:{'X-DebtFlex':'1'},credentials:'same-origin'};
  if(body){o.method='POST';if(body instanceof FormData)o.body=body;else{o.body=JSON.stringify(body);o.headers['Content-Type']='application/json'}}
  try{r=await fetch('api/'+path,o)}catch(e){throw Error('لا يوجد اتصال بالإنترنت. لم يُحفظ شيء، حاول مرة أخرى.')}
  let d=null;try{d=await r.json()}catch(e){}
  if(d?.login){location.href='login';throw Error('')}
  if(!r.ok||!d?.ok)throw Object.assign(Error(d?.error||'تعذر الاتصال بالبرنامج. حاول بعد قليل.'),{status:r.status});
  return d;
}
async function load(){S=await api('state')}
function toast(t,back){const e=$('toast');if(!t)return;undo=back||null;e.firstElementChild.textContent=t;e.lastElementChild.hidden=!back;e.hidden=false;clearTimeout(tm);tm=setTimeout(()=>e.hidden=true,back?9000:5000)}
const fail=e=>toast(e.message);

/* الفواتير التي لم تُحفظ بعد تبقى على الهاتف، فلا تضيع إذا أُغلقت الصفحة */
const box=f=>new Promise((ok,no)=>{const o=indexedDB.open('debtflex',1);o.onupgradeneeded=()=>o.result.createObjectStore('kv');o.onerror=()=>no(o.error);o.onsuccess=()=>{const t=o.result.transaction('kv','readwrite'),q=f(t.objectStore('kv'));t.oncomplete=()=>{o.result.close();ok(q?.result)};t.onerror=()=>{o.result.close();no(t.error)}}});
const keep=()=>box(s=>s.put({me:S?.me,q:Q.map(({url,...x})=>x)},'queue')).catch(()=>{});
async function recall(){try{const d=await box(s=>s.get('queue'));if(d&&S&&d.me===S.me)Q=d.q||[];else if(d&&S)box(s=>s.clear())}catch(e){}}

/* ---------- الشاشات ---------- */
const person=id=>S.customers.find(x=>x.id===id);
function draw(html,bar){app.className='page'+(bar?' has-bar':'');app.innerHTML=html+`<footer>${FOOT}</footer>`+(bar?`<div class="bar"><div>${bar}</div></div>`:'')}
const go=h=>{if(location.hash===h||(!location.hash&&h==='#'))show();else location.hash=h};
async function show(){
  $('sheet').open&&$('sheet').close();stopCam();
  const h=location.hash.slice(1);
  if(!S)return;
  if(h==='check'&&Q.length)check();
  else if(h==='add')add();
  else if(/^c\d+$/.test(h)){const id=+h.slice(1);if(C?.id!==id){draw(head('…',''));try{C=(await api('customers/'+id)).customer}catch(e){fail(e);return go('#')}if(location.hash!=='#'+h)return}cust()}
  else home();
  scrollTo(0,0);
}
const head=(t,sum,sub)=>`<header class="top"><div class="row"><h1>${esc(t)}</h1><button class="back" data-a="back">رجوع</button></div>${sum?`<p class="big-sum">${sum}</p><p>${sub||''}</p>`:''}</header>`;

function strip(){
  const b=S.sub,n=S.customers.filter(x=>has(x.owe)).length;
  if(b.waiting&&S.owner)return `<a class="strip" href="subscription"><span>دفعتك بانتظار التأكيد.</span><b>التفاصيل</b></a>`;
  if(!b.open)return `<${S.owner?'a href="subscription"':'div'} class="strip stop"><span>${b.suspended?'الحساب متوقف.':b.trial?'انتهت التجربة المجانية.':'انتهى الاشتراك.'} ديونك محفوظة، وتستطيع عرضها وتسجيل الدفعات. الإضافة تعود بعد ${S.owner?'الاشتراك':'أن يجدد صاحب المحل الاشتراك'}.</span>${S.owner?'<b>اشترك</b></a>':'</div>'}`;
  if(S.owner&&(b.trial||b.days<=5))return `<a class="strip" href="subscription"><span>${b.trial?'التجربة المجانية تنتهي':'اشتراكك ينتهي'} ${days(b.days)}.${b.trial&&n?` سجّلت حتى الآن ديون ${n===1?'زبون واحد':n+' من الزبائن'} بمجموع ${list(sum()).join(' و ')}.`:''}</span><b>اشترك</b></a>`;
  return '';
}
function rows(){
  const f=norm(find),L=S.customers.filter(x=>(has(x.owe)||f)&&norm(x.n).includes(f)).sort((a,b)=>sort==='big'?(b.owe[S.cur]||0)-(a.owe[S.cur]||0)||has(b.owe)-has(a.owe):(a.oldest||'9').localeCompare(b.oldest||'9'));
  return L.map(x=>`<button class="per${has(x.owe)?'':' zero'}" data-a="person" data-id="${x.id}"><b>${esc(x.n)}</b><strong>${has(x.owe)?big(x.owe):'لا دين'}</strong><span class="dim">${has(x.owe)?`${bills(x.count)}، أقدمها ${ago(x.oldest)}`:'سدد كل ما عليه'}</span></button>`).join('')||`<p class="pad dim">${f?'لا يوجد اسم مطابق.':'لا توجد ديون مفتوحة.'}</p>`;
}
const standalone=()=>matchMedia('(display-mode: standalone)').matches||navigator.standalone;
let tipOff=false;try{tipOff=localStorage.getItem('debtflex-tip')==='1'}catch(e){}
function installTip(){
  if(standalone()||tipOff)return '';
  const ios=/iPhone|iPad/.test(navigator.userAgent);
  if(!ios&&!installEvent)return '';
  return `<div class="pad"><div class="card"><b>ضع DebtFlex على شاشة هاتفك</b>${ios?'<p>في متصفح سفاري اضغط زر المشاركة، ثم «إضافة إلى الشاشة الرئيسية».</p><button class="btn" data-a="tipoff">فهمت</button>':'<div class="two"><button class="btn main" data-a="install">تثبيت</button><button class="btn" data-a="tipoff">لاحقاً</button></div>'}</div></div>`;
}
function home(){
  const n=S.customers.filter(x=>has(x.owe)).length;
  draw(`<header class="top"><div class="row"><div class="brand"><img src="static/icons/icon-192.png" alt=""><div><h1 dir="ltr">Debt<em>Flex</em></h1><span>${esc(S.shop)}</span></div></div>${S.owner?'<a class="back" href="settings">الإعدادات</a>':''}</div><p class="big-sum">${big(sum())}</p><p>${n?`مجموع الديون على ${n===1?'زبون واحد':n===2?'زبونين':n<11?n+' زبائن':n+' زبوناً'}`:'لا توجد ديون مسجّلة'}</p></header>${strip()}
  ${Q.length?`<button class="strip" style="width:calc(100% - 32px)" data-a="resume"><span>${Q.length===1?'فاتورة مصوّرة لم تُحفظ بعد.':`${Q.length} فواتير مصوّرة لم تُحفظ بعد.`}</span><b>أكمل الحفظ</b></button>`:''}
  ${S.customers.length?`<div class="pad stack"><input type="search" id="find" placeholder="ابحث عن اسم" aria-label="ابحث عن اسم" value="${esc(find)}"><div class="seg"><button data-a="sort" data-id="big" aria-pressed="${sort==='big'}">الأكبر ديناً</button><button data-a="sort" data-id="old" aria-pressed="${sort==='old'}">الأقدم ديناً</button></div></div><div id="rows">${rows()}</div>`
  :`<div class="pad stack"><div class="card"><h2>ابدأ من علبة الفواتير</h2><p>صوّر فواتير الدين الموجودة عندك واحدة وراء الأخرى، ثم اختر اسم الزبون لكل فاتورة. يظهر لك فوراً مجموع ما على كل زبون.</p></div></div>`}
  ${installTip()}
  <div class="pad stack">${S.owner&&n?'<a class="btn" href="export.xlsx">تنزيل الديون ملف Excel</a>':''}${S.owner?'':'<form method="post" action="logout" data-logout><button class="btn">تسجيل الخروج</button></form>'}</div>`,
  S.sub.open?`<button class="btn main" data-a="add">${CAM}أضف فاتورة دين</button>`:'');
}
function add(){
  const p=forId&&person(forId);
  if(!S.sub.open){toast('انتهى الاشتراك. الإضافة تعود بعد التجديد.');return go('#')}
  draw(head(p?'فاتورة على '+p.n:'فاتورة دين جديدة')+`<div class="pad stack"><button class="btn main big" data-a="cam1">${CAM}صوّر فاتورة</button>
  <button class="btn" data-a="camN">${CAM}صوّر عدة فواتير وراء بعض</button><button class="btn" data-a="gal">اختر صوراً من الهاتف</button><button class="btn" data-a="manual">بدون صورة: اكتب المبلغ والاسم</button>
  <p class="note">ضع المجموع داخل الإطار عند التصوير، فيقرأه البرنامج وحده. ويمكنك دائماً تصحيح المبلغ قبل الحفظ.</p></div>`);
  OCR.start().catch(()=>{});
}
function names(){
  const q=Q[0],f=norm(q.name),L=S.customers,M=L.filter(p=>norm(p.n).includes(f)).slice(0,8),same=L.some(p=>norm(p.n)===f);
  return M.map(p=>`<button data-a="who" data-id="${p.id}" aria-pressed="${q.p===p.id}">${esc(p.n)}</button>`).join('')
  +(f&&!same?`<button class="new" data-a="who" data-id="0" aria-pressed="${q.p===0}">زبون جديد: ${esc(q.name.trim())}</button>`:'')
  +(f&&same&&!q.p?'<p class="dim">هذا الاسم موجود، اختره من فوق. وإن كان شخصاً آخر فأضف كلمة تميّزه، مثل «الدهان».</p>':'');
}
const ready=()=>{const q=Q[0];return !sending&&num(q.amt)>0&&(q.p>0||q.p===0&&q.name.trim())};
const ccBox=c=>`<div class="seg" role="group" aria-label="مفتاح الرقم">${[['970','فلسطين'],['972','الداخل']].map(([k,n])=>`<button type="button" data-a="cc" data-id="${k}" aria-pressed="${(c||'970')===k}"><span style="border:0;min-height:0;display:inline">${n} <bdi dir="ltr">+${k}</bdi></span></button>`).join('')}</div>`;
const telIn=(id,v,l)=>`<input type="tel" id="${id}" dir="ltr" style="text-align:right" autocomplete="off" placeholder="0599000111" aria-label="${l}" value="${esc(v)}">`;
const picUrl=q=>q.photo?(q.url||(q.url=URL.createObjectURL(q.photo))):'';
function check(){
  const q=Q[0],u=picUrl(q);q.cur=S.currencies[q.cur]?q.cur:S.cur;OCR.places=S.currencies[q.cur].d;
  draw(`<header class="top"><div class="row"><h1>${Q.length>1?`تأكيد الفاتورة، الباقي ${Q.length}`:'تأكيد الفاتورة'}</h1><button class="back" data-a="drop">${Q.length>1?'تخطَّ وتجاهل':'إلغاء'}</button></div></header>
  ${u?`<div class="shot"><div id="pic"><img src="${u}" alt="صورة الفاتورة"><div id="box" hidden></div></div></div>`:''}
  <div class="pad stack"><h2>المبلغ</h2>${u?`<div class="note" role="status"><span id="say">${q.amt?`قُرئ ${esc(q.amt)}. تأكد أنه مطابق للصورة، أو اضغط على الرقم الصحيح.`:'اضغط بإصبعك على المجموع في الصورة، أو ارسم مربعاً حوله.'}</span><img id="cut" alt="الجزء المقروء" ${q.raw?`src="${q.raw}"`:'hidden'}></div>`:''}
  <label class="amt"><input type="text" inputmode="decimal" id="amt" aria-label="المبلغ" placeholder="0" autocomplete="off" value="${esc(q.amt)}">${curIn('cur',q.cur)}</label>
  <h2>اسم الزبون</h2><input type="text" id="who" autocomplete="off" placeholder="اكتب حرفين أو اختر من الأسماء" aria-label="اسم الزبون" maxlength="80" value="${esc(q.name)}"><div class="names" id="names">${names()}</div>
  <div id="telbox" class="stack" ${q.p===0?'':'hidden'}><h2>رقم الجوال (اختياري)</h2>${telIn('tel',q.tel,'رقم جوال الزبون الجديد')}${ccBox(q.cc)}<p class="dim">لإرسال كشف الحساب عبر واتساب. يمكنك إضافته لاحقاً.</p></div></div>`,
  `<button class="btn main" id="save" data-a="save" ${ready()?'':'disabled'}>${Q.length>1?'احفظ وانتقل للتالية':'احفظ الدين'}</button>`);
  if(q.box)put(q.box);
}
const msg=c=>`مرحبا ${c.n}،\nهاد كشف حسابك عند ${S.shop}:\n${c.open.map(x=>`${day(x.at)}: ${cash(x.amount-x.paid,x.cur)}${x.paid?' (باقي)':''}`).join('\n')}\nالمجموع: ${list(c.owe).join(' و ')}\nوأهلاً وسهلاً فيك بأي وقت.`;
const shown=n=>/^97[02]5/.test(n)?'0'+n.slice(3):n?'+'+n:'';
function cust(){
  const c=C,line=(x,done)=>`<button class="inv" data-a="inv" data-id="${x.id}">${x.photo?`<span class="th"><img src="photo/${x.id}?small" alt="" loading="lazy"></span>`:'<span class="th no">بدون صورة</span>'}<span><strong>${cash(done?x.amount:x.amount-x.paid,x.cur)}</strong><br><span class="dim">${ago(x.at)}، ${day(x.at)}${done?`<br>سُددت في ${day(x.settled)}`:x.paid?`<br>الباقي من ${cash(x.amount,x.cur)}`:''}</span></span></button>`;
  draw(head(c.n,big(c.owe),c.open.length?bills(c.open.length)+' غير مسددة':'لا دين عليه')+`
  <div class="pad stack">${c.tel?`<div class="two"><b dir="ltr" style="font-size:20px;text-align:right">${esc(shown(c.tel))}</b><button class="btn" data-a="edit">تعديل البيانات</button></div>`:'<button class="btn" data-a="edit">أضف رقم الجوال أو عدّل الاسم</button>'}</div>
  ${has(c.owe)&&S.can_pay?`<div class="pad stack"><h2>تسجيل دفعة</h2><label class="amt"><input type="text" inputmode="decimal" id="pay" aria-label="مبلغ الدفعة" autocomplete="off" placeholder="0">${curIn('paycur',c.owe[S.cur]?S.cur:Object.keys(c.owe)[0],'عملة الدفعة')}</label><div id="cross" class="stack" hidden></div><div class="two"><button class="btn main" data-a="pay">سجّل الدفعة</button><button class="btn" data-a="payall">دفع كل الدين</button></div><p class="dim">تُخصم الدفعة من أقدم فاتورة بنفس العملة.</p></div>`:''}
  ${c.open.length?`<h2 class="pad" style="padding-bottom:4px">الفواتير</h2>${c.open.map(x=>line(x)).join('')}
  <div class="pad stack"><h2>كشف الحساب عبر واتساب</h2><pre>${esc(msg(c))}</pre>${c.tel?`<a class="btn wa" target="_blank" rel="noopener" href="https://wa.me/${c.tel}?text=${encodeURIComponent(msg(c))}">أرسل الكشف إلى ${esc(c.n)}</a>${/^97[02]5/.test(c.tel)?`<p class="dim">إذا قال واتساب إن الرقم غير موجود، بدّل المفتاح:</p>${ccBox(c.tel.slice(0,3))}`:''}`:'<button class="btn wa" data-a="edit">أضف رقم الجوال لإرسال الكشف</button>'}<button class="btn" data-a="copy">انسخ الكشف</button></div>`:''}
  ${c.payments.length?`<div class="pad pays"><h2>الدفعات</h2>${c.payments.map(x=>`<div><span>${day(x.at)}: دفع <b>${x.got?cash(x.got,x.got_cur):cash(x.amount,x.cur)}</b>${x.got?`<br><span class="dim">خُصم من الدين ${cash(x.amount,x.cur)}</span>`:''}</span>${S.can_pay?`<button class="mini" data-a="unpay" data-id="${x.id}">إلغاء الدفعة</button>`:''}</div>`).join('')}</div>`:''}
  ${c.settled.length?`<div class="pad"><button class="btn" data-a="settled">${settledOpen?'إخفاء':'عرض'} الفواتير المسددة (${c.settled.length})</button></div>${settledOpen?c.settled.map(x=>line(x,1)).join('')+'<p class="pad dim">تُحذف صورة الفاتورة بعد 30 يوماً من السداد، ويبقى السجل.</p>':''}`:''}
  ${!has(c.owe)&&S.can_pay?'<div class="pad"><button class="btn bad" data-a="delc">حذف الزبون وسجله</button></div>':''}`,
  S.sub.open?`<button class="btn main" data-a="addfor">${CAM}أضف فاتورة لهذا الزبون</button>`:'');
  if($('paycur'))cross();
}
function took(c){ // الزبون كما هو الآن على الخادم
  C=c;const p=person(c.id),row={id:c.id,n:c.n,tel:c.tel,owe:c.owe,count:c.open.length,oldest:c.open[0]?.at||null,uses:c.open.length+c.settled.length};
  if(p)Object.assign(p,row);else S.customers.push(row);
}
const sheet=h=>{$('sheet').innerHTML=h;$('sheet').showModal()};
async function act(b,f){if(b?.disabled)return;if(b)b.disabled=true;try{await f()}catch(e){fail(e)}finally{if(b?.isConnected)b.disabled=false}}

/* ---------- الصور ---------- */
const load1=u=>new Promise((ok,no)=>{const i=new Image();i.onload=()=>ok(i);i.onerror=()=>no(Error('img'));i.src=u});
const toBlob=(im,w,h)=>new Promise(ok=>{const k=Math.min(1,1800/Math.max(w,h)),c=document.createElement('canvas');c.width=w*k;c.height=h*k;c.getContext('2d').drawImage(im,0,0,c.width,c.height);c.toBlob(b=>ok({b,c}),'image/jpeg',.8)});
const item=x=>{const p=forId&&person(forId);return{token:newToken(),photo:null,amt:'',name:p?p.n:'',p:p?p.id:null,tel:'',cc:'970',cur:S.cur,...x}};
async function files(list){
  let bad=0;
  for(const f of list){const u=URL.createObjectURL(f);try{const i=await load1(u);Q.push(item({photo:(await toBlob(i,i.naturalWidth,i.naturalHeight)).b}))}catch(e){bad++}URL.revokeObjectURL(u)}
  await keep();if(bad)toast(bad===1?'تعذر فتح صورة واحدة':`تعذر فتح ${bad} صور`);
  if(Q.length)go('#check');
}
for(const id of['one','many'])$(id).addEventListener('change',e=>{const F=[...e.target.files];e.target.value='';files(F)});

let stream=null,live=null,batch=false,shots=0,loop=0,taking=false;
function stopCam(){loop++;stream?.getTracks().forEach(t=>t.stop());stream=null;$('cam')?.remove()}
async function openCam(many){
  batch=many;shots=0;OCR.places=S.currencies[S.cur].d;
  if(!navigator.mediaDevices?.getUserMedia)return $(many?'many':'one').click();
  let st;
  try{st=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:2560},height:{ideal:1440}}})}
  catch(e){toast('لم تُفتح الكاميرا داخل البرنامج. اسمح لها من إعدادات المتصفح، أو صوّر من هنا.');return $(many?'many':'one').click()}
  if(location.hash!=='#add')return st.getTracks().forEach(t=>t.stop());
  stream=st;
  document.body.insertAdjacentHTML('beforeend',`<div id="cam" role="dialog" aria-label="تصوير الفاتورة"><div class="head row"><span>${many?'صوّر الفواتير وراء بعض':'صوّر الفاتورة'}</span><button class="back" data-a="camx">إغلاق</button></div>
  <div class="view"><video playsinline muted autoplay></video><div id="hint">ضع المجموع داخل الإطار</div><div id="frame"></div><div id="live" dir="ltr"></div></div>
  <div class="foot"><button class="mini" data-a="gal">من الصور</button><button class="snap" data-a="snap" aria-label="التقط الصورة"></button>${many?'<button class="mini" data-a="camok" id="count">تم</button>':'<span></span>'}</div></div>`);
  const v=$('cam').querySelector('video');v.srcObject=st;live=null;
  try{await v.play()}catch(e){}
  const me=++loop;OCR.start().catch(()=>{});
  while(me===loop){ // قراءة حيّة: الرقم يظهر تحت الإطار قبل التقاط الصورة
    await new Promise(r=>setTimeout(r,450));
    if(me!==loop||taking||!v.videoWidth||document.hidden)continue;
    try{const r=await OCR.read(v,frameOf(v),false);if(me!==loop)break;live=r.v>0&&r.c>75?r:null;$('live').textContent=live?live.v+' '+S.currencies[S.cur].s:''}catch(e){break}
  }
}
function frameOf(v){ // مكان الإطار على الشاشة، محسوباً على الصورة الكاملة
  const r=v.getBoundingClientRect(),f=$('frame').getBoundingClientRect(),k=Math.max(r.width/v.videoWidth,r.height/v.videoHeight),w=v.videoWidth*k,h=v.videoHeight*k;
  return{x:(f.left-r.left+(w-r.width)/2)/w,y:(f.top-r.top+(h-r.height)/2)/h,w:f.width/w,h:f.height/h};
}
async function snap(){
  const v=$('cam')?.querySelector('video');if(!v?.videoWidth||taking)return;
  taking=true;
  try{
    const f=frameOf(v),{b,c}=await toBlob(v,v.videoWidth,v.videoHeight);v.classList.remove('flash');void v.offsetWidth;v.classList.add('flash');
    const q=item({photo:b});Q.push(q);shots++;if($('count'))$('count').textContent=`تم (${shots})`;
    const job=OCR.read(c,f,false).then(r=>{if(r.v>0&&r.c>60&&!q.amt){q.amt=String(r.v);q.raw=r.raw;q.box=r.box;keep();if(location.hash==='#check'&&Q[0]===q&&$('amt')&&!$('amt').value){$('amt').value=q.amt;$('say').textContent=`قُرئ ${q.amt}. تأكد أنه مطابق للصورة، أو اضغط على الرقم الصحيح.`;$('cut').src=q.raw;$('cut').hidden=false;put(q.box);$('save').disabled=!ready()}}}).catch(()=>{});
    await keep();
    if(!batch){$('live').textContent='جارٍ القراءة…';await Promise.race([job,new Promise(r=>setTimeout(r,4000))]);go('#check')}
  }finally{taking=false}
}
/* تحديد المبلغ على الصورة بالإصبع */
let dg=null,run=0;
const put=b=>{const e=$('box');if(!e)return;e.hidden=false;for(const [k,v] of [['left',b.x],['top',b.y],['width',b.w],['height',b.h]])e.style[k]=v*100+'%'};
const at=e=>{const r=$('pic').getBoundingClientRect(),c=v=>Math.max(0,Math.min(1,v));return{x:c((e.clientX-r.left)/r.width),y:c((e.clientY-r.top)/r.height),r}};
const rect=(a,b)=>({x:Math.min(a.x,b.x),y:Math.min(a.y,b.y),w:Math.abs(a.x-b.x),h:Math.abs(a.y-b.y)});
async function read(b,tap){
  const q=Q[0],me=++run,say=t=>{if(me===run&&Q[0]===q&&$('say'))$('say').textContent=t};
  say(OCR.ready?'جارٍ القراءة…':'جارٍ تجهيز القراءة. أول مرة تأخذ وقتاً أطول…');
  try{
    const r=await OCR.read(await load1(picUrl(q)),b,tap);
    if(me!==run||Q[0]!==q||!$('say'))return;
    $('cut').src=r.raw;$('cut').hidden=false;if(tap)put(r.box);
    if(!(r.v>0))return say('لم يتضح الرقم. ارسم مربعاً حوله بدقة، أو اكتب المبلغ.');
    q.amt=String(r.v);q.raw=r.raw;q.box=r.box;$('amt').value=q.amt;$('save').disabled=!ready();keep();
    say(r.c<70?`ربما ${q.amt}، والقراءة غير واضحة. طابقه مع الصورة.`:!r.t.includes('.')&&r.t.length>3?`قُرئ ${q.amt}. الرقم كبير، تأكد من مكان الفاصلة.`:`قُرئ ${q.amt}. تأكد أنه مطابق للصورة.`);
  }catch(e){say('تعذرت القراءة على هذا الهاتف. اكتب المبلغ بيدك.')}
}
document.addEventListener('pointerdown',e=>{if(e.target.closest?.('#pic')){dg=at(e);try{$('pic').setPointerCapture(e.pointerId)}catch(x){}}});
document.addEventListener('pointermove',e=>{if(dg&&$('pic')){const b=rect(dg,at(e));if(b.w*dg.r.width>12)put(b)}});
document.addEventListener('pointercancel',()=>dg=null);
document.addEventListener('pointerup',e=>{if(!dg||!$('pic'))return;const p=at(e);let b=rect(dg,p);const tap=b.w*p.r.width<14||b.h*p.r.height<8;dg=null;
  if(tap){const w=Math.min(.5,120/p.r.width),h=Math.min(.3,30/p.r.height);b={x:Math.max(0,Math.min(1-w,p.x-w/2)),y:Math.max(0,Math.min(1-h,p.y-h/2)),w,h}}
  put(b);read(b,tap)});

/* ---------- الأزرار ---------- */
/* عملة الدفعة ليست عملة الدين: صاحب المحل يكتب كم يُخصم، والبرنامج لا يحوّل */
function cross(){
  const g=$('paycur').value,D=Object.keys(C.owe),e=$('cross');
  const same=D.includes(g);e.hidden=same&&D.length<2;
  if(e.hidden){e.innerHTML='';return}
  const t=e.dataset.t&&D.includes(e.dataset.t)?e.dataset.t:same?g:D[0];e.dataset.t=t;
  e.innerHTML=(D.length>1?`<h2>من أي دين تُخصم؟</h2><div class="seg">${D.map(c=>`<button type="button" data-a="debtcur" data-id="${c}" aria-pressed="${c===t}">${S.currencies[c].n}</button>`).join('')}</div>`:'')
  +(t===g?'':`<label class="field">كم تخصم من الدين (${S.currencies[t].n})؟<span class="amt"><input type="text" inputmode="decimal" id="off" autocomplete="off" placeholder="0"><b>${S.currencies[t].s}</b></span></label><p class="dim">اكتب المبلغ الذي اتفقت عليه مع الزبون. البرنامج لا يحوّل بين العملات.</p>`);
}
function payNow(b,agorot,cur,got){
  if(!(agorot>0))return toast(got?'اكتب كم تخصم من الدين':'اكتب مبلغ الدفعة أولاً');
  if(agorot>C.owe[cur])return toast(`المبلغ أكبر من الدين (${cash(C.owe[cur],cur)})`);
  const token=b.dataset.token||(b.dataset.token=newToken());
  act(b,async()=>{const id=C.id,d=await api(`customers/${id}/pay`,{amount:plain(agorot,cur),currency:cur,token,...got});took(d.customer);show();
    toast(`سُجّلت دفعة ${got?cash(small(got.got_amount,got.got_currency),got.got_currency):cash(agorot,cur)}`,async()=>{took((await api(`payments/${d.payment_id}/undo`,{})).customer);show()})});
}
const dropPic=q=>q.url&&URL.revokeObjectURL(q.url);
const A={
  back(){const h=location.hash;if(h==='#add'&&forId)go('#c'+forId);else{find='';go('#')}},
  person(id){settledOpen=false;C=null;go('#c'+id)},sort(_,b){sort=b.dataset.id;home()},resume(){go('#check')},
  add(){forId=0;go(Q.length?'#check':'#add')},addfor(){forId=C.id;go('#add')},
  cam1(){openCam(false)},camN(){openCam(true)},camx(){stopCam();if(Q.length)go('#check')},camok(){stopCam();if(Q.length)go('#check')},snap,gal(){stopCam();$('many').click()},
  manual(){Q.unshift(item({}));keep();go('#check')},
  who(id){const q=Q[0];q.p=id;if(id)q.name=person(id).n;$('who').value=q.name;$('names').innerHTML=names();$('telbox').hidden=q.p!==0;$('save').disabled=!ready();keep()},
  cc(_,b){const k=b.dataset.id;
    if(location.hash==='#check'){Q[0].cc=k;keep()}
    else if(!$('sheet').open)return act(b,async()=>{took((await api('customers/'+C.id,{tel:'+'+k+C.tel.slice(3)})).customer);cust();toast('تغيّر مفتاح الرقم')});
    for(const x of b.parentNode.children)x.setAttribute('aria-pressed',x===b)},
  async save(_,b){
    if(!ready())return;
    const q=Q[0],f=new FormData();f.append('token',q.token);f.append('currency',q.cur);f.append('amount',plain(small(q.amt,q.cur),q.cur));
    if(q.p)f.append('customer_id',q.p);else{f.append('name',q.name.trim());f.append('tel',q.tel);f.append('cc',q.cc)}
    if(q.photo)f.append('photo',q.photo,'invoice.jpg');
    sending=true;b.disabled=true;const label=b.textContent;b.textContent='جارٍ الحفظ…';
    try{
      const d=await api('invoices',f);sending=false;took(d.customer);dropPic(q);Q.shift();await keep();
      const amount=small(q.amt,q.cur),cur=q.cur;
      go(Q.length?'#check':'#c'+d.customer.id);
      toast(d.note||`حُفظ ${cash(amount,cur)} على ${d.customer.n}`,d.note?null:async()=>{took((await api(`invoices/${d.invoice_id}/delete`,{})).customer);show();toast('أُلغي الحفظ')});
    }catch(e){sending=false;if(b.isConnected){b.textContent=label;b.disabled=!ready()}toast(e.message.startsWith('لا يوجد اتصال')?'لا يوجد اتصال. الفاتورة محفوظة على هاتفك، اضغط الحفظ عند عودة الإنترنت.':e.message);if(e.status===409)await load().then(()=>{$('names')&&($('names').innerHTML=names())}).catch(()=>{})}
  },
  drop(){dropPic(Q.shift());keep();go(Q.length?'#check':'#')},
  pay(_,b){const g=$('paycur').value,t=$('cross').hidden?g:$('cross').dataset.t;
    if(t===g)return payNow(b,small($('pay').value,g),g);
    if(!(num($('pay').value)>0))return toast('اكتب مبلغ الدفعة أولاً');
    payNow(b,small($('off').value,t),t,{got_amount:plain(small($('pay').value,g),g),got_currency:g})},
  debtcur(_,b){$('cross').dataset.t=b.dataset.id;cross()},
  payall(_,b){const c=$('cross').hidden?($('paycur').value in C.owe?$('paycur').value:Object.keys(C.owe)[0]):$('cross').dataset.t;
    if($('off')){$('off').value=plain(C.owe[c],c).replace(/\.0+$/,'');if(!(num($('pay').value)>0)){$('pay').focus();return toast('اكتب المبلغ الذي استلمته')}return $('off').focus()}
   sheet(`<div class="stack"><h2>${Object.keys(C.owe).length>1?`دفع كل الدين (${S.currencies[c].n})؟`:'دفع كل الدين؟'}</h2><p>${esc(C.n)} دفع <b>${cash(C.owe[c],c)}</b>.</p><div class="two"><button class="btn main" data-a="payyes" data-id="${c}">نعم</button><button class="btn" data-a="close">لا</button></div></div>`)},
  payyes(_,b){const c=b.dataset.id;payNow(b,C.owe[c],c)},
  unpay(id,b){const p=C.payments.find(x=>x.id===id);sheet(`<div class="stack"><h2>إلغاء الدفعة؟</h2><p>يعود مبلغ <b>${cash(p.amount,p.cur)}</b> ديناً على ${esc(C.n)}.</p><div class="two"><button class="btn bad" data-a="unpayyes" data-id="${id}">إلغاء الدفعة</button><button class="btn" data-a="close">رجوع</button></div></div>`)},
  unpayyes(id,b){act(b,async()=>{took((await api(`payments/${id}/undo`,{})).customer);show();toast('أُلغيت الدفعة')})},
  settled(){settledOpen=!settledOpen;cust()},close(){$('sheet').close()},
  edit(){const local=/^97[02]5/.test(C.tel);sheet(`<div class="stack"><h2>بيانات الزبون</h2><label class="field">الاسم<input type="text" id="ename" maxlength="80" value="${esc(C.n)}"></label><label class="field">رقم الجوال${telIn('etel',shown(C.tel),'رقم الجوال')}</label>${ccBox(local?C.tel.slice(0,3):'970')}<button class="btn main" data-a="editok">حفظ</button><button class="btn" data-a="close">إلغاء</button></div>`)},
  editok(_,b){const cc=$('sheet').querySelector('[aria-pressed=true]').dataset.id;act(b,async()=>{took((await api('customers/'+C.id,{name:$('ename').value,tel:$('etel').value,cc})).customer);$('sheet').close();cust();toast('حُفظت البيانات')})},
  inv(id){const x=[...C.open,...C.settled].find(y=>y.id===id),done=!!x.settled;sheet(`<div class="stack"><div class="row"><h2>${cash(x.amount,x.cur)}، ${day(x.at)}</h2><button class="mini" data-a="close">إغلاق</button></div>${x.photo?`<img src="photo/${x.id}" alt="صورة الفاتورة">`:'<p class="dim">لا توجد صورة لهذه الفاتورة.</p>'}${done?'':`<label class="field">تصحيح المبلغ<span class="amt"><input type="text" inputmode="decimal" id="eamt" value="${x.amount/unit(x.cur)}">${curIn('ecur',x.cur)}</span></label><div class="two"><button class="btn main" data-a="amtok" data-id="${id}">حفظ المبلغ</button><button class="btn bad" data-a="delinv" data-id="${id}">حذف الفاتورة</button></div>`}</div>`)},
  amtok(id,b){act(b,async()=>{took((await api('invoices/'+id,{amount:plain(small($('eamt').value,$('ecur').value),$('ecur').value),currency:$('ecur').value})).customer);$('sheet').close();cust();toast('حُفظ المبلغ')})},
  delinv(id,b){act(b,async()=>{took((await api(`invoices/${id}/delete`,{})).customer);$('sheet').close();cust();toast('حُذفت الفاتورة',async()=>{took((await api(`invoices/${id}/restore`,{})).customer);show()})})},
  delc(){sheet(`<div class="stack"><h2>حذف ${esc(C.n)}؟</h2><p>يُحذف اسمه ورقمه وسجل فواتيره ودفعاته نهائياً.</p><div class="two"><button class="btn bad" data-a="delcok">حذف نهائي</button><button class="btn" data-a="close">رجوع</button></div></div>`)},
  delcok(_,b){act(b,async()=>{const id=C.id;await api(`customers/${id}/delete`,{});S.customers=S.customers.filter(x=>x.id!==id);C=null;go('#');toast('حُذف الزبون')})},
  copy(){navigator.clipboard.writeText(msg(C)).then(()=>toast('نُسخ الكشف'),()=>toast('تعذر النسخ. حدد النص بيدك.'))},
  undo(){const f=undo;undo=null;$('toast').hidden=true;if(f)Promise.resolve(f()).catch(fail)},
  retry(){boot()},
  tipoff(){tipOff=true;try{localStorage.setItem('debtflex-tip','1')}catch(e){}home()},
  async install(){const e=installEvent;installEvent=null;await e?.prompt();home()}
};
document.addEventListener('click',e=>{const b=e.target.closest('[data-a]');if(b&&!b.disabled)A[b.dataset.a]?.(+b.dataset.id||0,b)});
document.addEventListener('input',e=>{const t=e.target,q=Q[0];
  if(t.id==='find'){find=t.value;$('rows').innerHTML=rows()}
  if(!q||location.hash!=='#check')return;
  if(t.id==='amt'){const n=num(t.value);q.amt=n>0?String(Math.round(n*1000)/1000):'';$('save').disabled=!ready();keep()}
  if(t.id==='tel'){q.tel=t.value;keep()}
  if(t.id==='who'){q.name=t.value;q.p=null;$('telbox').hidden=true;$('names').innerHTML=names();$('save').disabled=true;keep()}
});
document.addEventListener('change',e=>{const t=e.target;if(t.id==='paycur'){delete $('cross').dataset.t;cross()}if(t.id==='cur'&&Q[0]){Q[0].cur=t.value;OCR.places=S.currencies[t.value].d;keep()}});
addEventListener('hashchange',show);
addEventListener('beforeinstallprompt',e=>{e.preventDefault();installEvent=e;if(S&&!location.hash.slice(1))home()});
// عند الرجوع للبرنامج بعد مدة: أحدث الأرقام، فقد يكون الموظف سجّل شيئاً
let hiddenAt=0;document.addEventListener('visibilitychange',async()=>{
  if(document.hidden){hiddenAt=Date.now();if(stream)A.camx();return}
  if(Date.now()-hiddenAt>60000&&S&&!sending&&location.hash!=='#check'){try{await load();if(!$('cam')&&!$('sheet').open&&!find){C=null;show()}}catch(e){}}
});
async function boot(){
  try{await load();await recall();show()}
  catch(e){if(e.message)draw(`<header class="top"><div class="brand"><img src="static/icons/icon-192.png" alt=""><h1 dir="ltr">Debt<em>Flex</em></h1></div></header><div class="pad stack"><p class="note bad">${esc(e.message)}</p><button class="btn main" data-a="retry">حاول مرة أخرى</button></div>`)}
}
boot();
if('serviceWorker'in navigator)navigator.serviceWorker.register('sw.js',{scope:'./'}).catch(()=>{});
}
