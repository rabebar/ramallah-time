// Quick order: type the phone number, tap the pictures, save. Works on phones and laptops.
(()=>{
  const countWord=n=>n===1?'قطعة واحدة':n===2?'قطعتان':n<=10?`${n} قطع`:`${n} قطعة`;const root=document.getElementById('quick');if(!root)return;
  const $=id=>document.getElementById(id);
  const data=JSON.parse($('q-data').textContent);
  const esc=text=>String(text).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const symbol=document.body.dataset.currencySymbol,decimals=Number(document.body.dataset.currencyDecimals)||0;
  const cash=value=>`${Number(value.toFixed(decimals))} ${symbol}`;
  const num=value=>String(Math.round(value*1000)/1000);
  const digits=text=>text.replace(/[٠-٩]/g,d=>'٠١٢٣٤٥٦٧٨٩'.indexOf(d)).replace(/\D/g,'');
  const plain=text=>text.replace(/[ً-ْـ]/g,'').replace(/[أإآ]/g,'ا').replace(/ة/g,'ه').replace(/ى/g,'ي').replace(/\s+/g,' ').trim();
  // +970599123456 -> 0599123456, the way people say it
  const local=phone=>{const code=data.prefixes.find(([prefix])=>phone.startsWith('+'+prefix));return code?'0'+phone.slice(code[0].length+1):phone};
  const people=data.customers.map(([id,name,phone,last])=>({id,name,phone:phone?local(phone):'',last}));
  const pieces=data.pieces;
  const option=new Map();pieces.forEach((piece,index)=>piece.options.forEach(o=>option.set(String(o.id),{...o,piece,index})));
  const NOTES=['بقعة','زر ناقص','تمزق','بدون عطر'];
  const phoneShort=()=>innerWidth<620;

  // ---- what is being typed now; kept while the page is open, so a slip to another page loses nothing
  const token=()=>Array.from(crypto.getRandomValues(new Uint8Array(12)),b=>b.toString(16).padStart(2,'0')).join('');
  const store=(key,value)=>{try{if(value===undefined)return JSON.parse(sessionStorage.getItem(key));sessionStorage.setItem(key,JSON.stringify(value))}catch{return null}};
  const remembered=()=>{try{return localStorage.getItem('flex-quick-due')||'2'}catch{return '2'}};
  const draftKey=`flex-quick-${document.body.dataset.alerts}`;
  const blank=()=>({q:'',name:'',prefix:data.prefix,who:null,noPhone:false,qty:{},notes:{},paid:'',method:'نقدي',note:'',due:remembered(),date:'',token:token()});
  let draft=blank();const old=store(draftKey);
  if(old&&old.qty){draft={...draft,...old};Object.keys(draft.qty).forEach(id=>{if(!option.has(id))delete draft.qty[id]});if(draft.who)draft.who=people.find(p=>p.id===draft.who.id)||null}
  // opened from a customer's page: that customer is chosen, and nothing typed for someone else follows along
  const asked=people.find(p=>p.id===Number(new URLSearchParams(location.search).get('customer')));
  if(asked){if(draft.who?draft.who.id!==asked.id:draft.q||draft.name||draft.noPhone)draft=blank();draft.who=asked}
  if(location.search)history.replaceState(history.state,'',location.pathname);
  let open=null,all=false,sending=false;
  const keep=()=>store(draftKey,draft);

  // ---- customer
  const hits=q=>{
    const number=digits(q);
    if(number.length>=3){const tail=number.replace(/^0+/,'');return people.filter(p=>p.phone&&(p.phone.endsWith(number)||p.phone.startsWith(number)||(tail.length>=3&&p.phone.slice(1).startsWith(tail))||(tail.length>=9&&tail.endsWith(p.phone.slice(1)))))}
    const text=plain(q.replace(/[0-9٠-٩]/g,''));
    return text.length>=2?people.filter(p=>{const words=plain(p.name).split(' ');return words.some((_,i)=>{const rest=words.slice(i).join(' ');return rest.startsWith(text)||rest.replace(/^ال/,'').startsWith(text)})}):[];
  };
  const shown=(person,q)=>{
    if(!person.phone)return 'بدون رقم';
    const number=digits(q),at=number.length>=3?person.phone.lastIndexOf(number):-1;
    return at<0?`<bdi>${esc(person.phone)}</bdi>`:`<bdi>${esc(person.phone.slice(0,at))}<mark>${number}</mark>${esc(person.phone.slice(at+number.length))}</bdi>`;
  };
  const day=iso=>iso?`آخر طلب ${iso.split('-').reverse().join('/')}`:'';
  const card=(person,q)=>`<button type="button" data-pick="${person.id}"><span><b>${esc(person.name)}</b><small>${shown(person,q)}</small></span><small>${day(person.last)}</small></button>`;
  const isNew=()=>!draft.who&&(draft.noPhone||(digits(draft.q).length>=9&&!hits(draft.q).length));
  const sameNames=()=>{
    const box=$('q-same');if(!box)return;
    const name=plain(draft.name),found=draft.noPhone&&name.length>=3?people.filter(p=>plain(p.name).startsWith(name)):[];
    box.innerHTML=found.length?`<p class="q-hint">يوجد زبون بهذا الاسم. هل هو نفسه؟ إن لم يكن هو، أكمل الطلب.</p>${found.slice(0,3).map(p=>card(p,'')).join('')}`:'';
  };
  const results=()=>{
    const box=$('q-results');if(!box)return;
    const found=hits(draft.q),number=digits(draft.q);
    if(isNew()){
      if(!$('q-name'))box.innerHTML=`<div class="q-new"><span class="q-tag">زبون جديد</span><label for="q-name">اسم الزبون</label><input class="q-field" id="q-name" autocomplete="off" maxlength="120" placeholder="الاسم فقط يكفي">${draft.noPhone?'':`<label for="q-prefix">مقدمة الرقم</label><select id="q-prefix" data-keep>${data.prefixes.map(([code,country])=>`<option value="${code}">+${code} ${esc(country)}</option>`).join('')}</select>`}<div class="q-hits" id="q-same"></div></div>`;
      if($('q-name').value!==draft.name)$('q-name').value=draft.name;
      if($('q-prefix'))$('q-prefix').value=draft.prefix;
      sameNames();
    }else box.innerHTML=found.length?`<div class="q-hits">${found.slice(0,5).map(p=>card(p,draft.q)).join('')}</div>`:
      `<p class="q-hint">${!draft.q?'اكتب آخر 3 أرقام من رقم الزبون، أو أول اسمه.':number.length>=3?'لا يوجد زبون بهذا الرقم. أكمل الرقم لإضافته.':'أكمل الرقم أو الاسم.'}</p>`;
  };
  const customer=()=>{
    $('q-customer').innerHTML=draft.who?`<div class="q-who"><span><b>${esc(draft.who.name)}</b>${shown(draft.who,'')}</span><button type="button" class="q-text" id="q-change">تغيير</button></div>`:
      draft.noPhone?'<div class="q-who"><h2>زبون بدون رقم</h2><button type="button" class="q-text" id="q-with">إدخال رقم</button></div><div id="q-results"></div>':
      `<h2><label for="q-number">رقم الجوال</label></h2><div class="q-phone"><input id="q-number" inputmode="tel" autocomplete="off" placeholder="آخر 3 أرقام أو الرقم كاملاً" value="${esc(draft.q)}"><button type="button" class="q-text" id="q-without">بدون رقم</button></div><div id="q-results"></div>`;
    results();
  };
  const pick=person=>{draft.who=person;customer();bar();document.activeElement?.blur()};

  // ---- pieces
  const count=piece=>piece.options.reduce((sum,o)=>sum+(draft.qty[o.id]||0),0);
  const picture=piece=>`<img src="${root.dataset.pictures}${piece.img}.webp" width="240" height="240" alt="">`;
  const lines=()=>Object.entries(draft.qty).filter(([id,value])=>value>0&&option.has(id)).map(([id,value])=>({id:Number(id),value,...option.get(id),sum:option.get(id).price*value}));
  const total=()=>lines().reduce((sum,line)=>sum+line.sum,0);
  const optionsBox=(piece,index)=>{
    const note=draft.notes[index]||{tags:[],text:''};
    return `<div class="q-options" id="q-options"><div class="q-top">${picture(piece)}<b>${esc(piece.name)}</b><button type="button" class="q-text" data-close>إغلاق</button></div><div class="q-rows">${piece.options.map(o=>{
      const value=draft.qty[o.id]||0;
      return `<div class="q-row"><button type="button" data-add="${o.id}">${esc(o.label)}<small>${cash(o.price)} لكل ${esc(o.unit)}</small></button><div class="q-step"><button type="button" class="q-add" data-add="${o.id}" aria-label="زيادة ${esc(o.label)}">+</button>${o.unit==='قطعة'?`<output id="q-n${o.id}">${value}</output>`:`<input id="q-n${o.id}" data-amount="${o.id}" inputmode="decimal" autocomplete="off" aria-label="${esc(o.label)}" value="${value||''}" placeholder="0">`}<button type="button" data-sub="${o.id}" aria-label="إنقاص ${esc(o.label)}">−</button></div></div>`}).join('')}</div>
      <div class="q-chips">${NOTES.map(tag=>`<button type="button" data-tag="${tag}" aria-pressed="${note.tags.includes(tag)}">${tag}</button>`).join('')}<input id="q-piece-note" autocomplete="off" maxlength="150" aria-label="ملاحظة على القطعة" placeholder="ملاحظة أخرى" value="${esc(note.text)}"></div></div>`;
  };
  const grid=()=>{
    const box=$('q-grid');if(!box)return;
    const first=phoneShort()?9:12,list=pieces.map((piece,index)=>[piece,index]).filter(([piece,index])=>index<first||all||index===open||count(piece));
    const columns=getComputedStyle(box).gridTemplateColumns.split(' ').length||3;
    const at=list.findIndex(([,index])=>index===open),end=at<0?-1:Math.min(list.length-1,Math.floor(at/columns)*columns+columns-1);
    box.innerHTML=list.map(([piece,index],place)=>{const value=count(piece);return `<button type="button" class="q-piece ${index===open?'on':''}" data-piece="${index}" aria-expanded="${index===open}">${picture(piece)}<span>${esc(piece.name)}</span>${value?`<i>${num(value)}</i>`:''}</button>${place===end?optionsBox(pieces[open],open):''}`}).join('');
    $('q-more').hidden=pieces.length<=first;$('q-more').textContent=all?'إخفاء القطع الأخرى':'قطع أخرى';
  };
  const badge=index=>{
    const button=root.querySelector(`[data-piece="${index}"]`),value=count(pieces[index]);let mark=button.querySelector('i');
    if(!value){mark?.remove();return}
    if(!mark){mark=document.createElement('i');button.append(mark)}mark.textContent=num(value);
  };
  const amount=(id,value,typed)=>{draft.qty[id]=Math.max(0,Math.round(value*1000)/1000);const field=$('q-n'+id);if(field.matches('output'))field.textContent=draft.qty[id];else if(!typed)field.value=draft.qty[id]||'';badge(option.get(String(id)).index);bar()};

  // ---- total, day, save
  const missing=()=>!draft.who&&!(draft.name.trim()&&isNew())?'أدخل الزبون أولاً':!lines().length?'اختر القطع':draft.due==='date'&&!draft.date?'اختر تاريخ التسليم':'';
  function bar(){
    const pieceCount=lines().filter(line=>line.unit==='قطعة').reduce((sum,line)=>sum+line.value,0),wait=missing();
    $('q-total').textContent=cash(total());$('q-count').textContent=pieceCount?`${countWord(pieceCount)}`:'';
    if(!sending)$('q-save').textContent=wait||'حفظ الطلب';
    $('q-save').classList.toggle('wait',Boolean(wait));
    $('q-due').value=draft.due;$('q-date').hidden=draft.due!=='date';$('q-date').value=draft.date;
    keep();
  }
  const extras=()=>{$('q-paid').value=draft.paid;$('q-notes').value=draft.note;root.querySelectorAll('[data-method]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.method===draft.method));$('q-extra').open=Boolean(draft.paid||draft.note)};
  const paint=()=>{customer();grid();extras();bar()};
  const problem=text=>{$('q-error').textContent=text;$('q-error').hidden=!text};
  const dueDay=()=>{if(draft.due==='date')return draft.date;const [y,m,d]=root.dataset.today.split('-').map(Number);const date=new Date(Date.UTC(y,m-1,d+Number(draft.due)));return date.toISOString().slice(0,10)};
  const noteOf=index=>{const note=draft.notes[index];return note?[...note.tags,note.text.trim()].filter(Boolean).join('، '):''};
  const amountPaid=()=>{const text=draft.paid.replace(/[٠-٩]/g,d=>'٠١٢٣٤٥٦٧٨٩'.indexOf(d)).replace(/[,٫]/g,'.').trim();return text?Number(text):0};
  const save=async()=>{
    if(sending)return;
    const wait=missing();problem('');
    if(wait){const target=wait==='اختر القطع'?$('q-grid'):wait.includes('تاريخ')?$('q-date'):$('q-name')||$('q-number');target?.scrollIntoView({block:'center'});target?.focus?.({preventScroll:true});return}
    const paid=amountPaid();
    if(!(paid>=0)){problem('المبلغ المدفوع غير صحيح.');return}
    sending=true;$('q-save').textContent='جارٍ الحفظ…';
    const chosen=lines(),due=dueDay();
    try{
      const response=await fetch(root.dataset.post,{method:'POST',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({
        token:draft.token,due,paid,method:draft.method,notes:draft.note,
        customer:draft.who?{id:draft.who.id}:{name:draft.name,phone:draft.noPhone?'':digits(draft.q),prefix:draft.prefix},
        lines:chosen.map(line=>({id:line.id,quantity:line.value,note:noteOf(line.index)}))})});
      if(response.redirected||!(response.headers.get('Content-Type')||'').includes('json'))throw new Error('انتهت الجلسة أو تعذّر الحفظ. حدّث الصفحة ثم أعد المحاولة.');
      const saved=await response.json();
      if(!response.ok)throw new Error(saved.error||'تعذّر الحفظ. أعد المحاولة.');
      const person={id:saved.customer.id,name:saved.customer.name,phone:saved.customer.phone?local(saved.customer.phone):'',last:root.dataset.today};
      const at=people.findIndex(p=>p.id===person.id);if(at>=0)people.splice(at,1);people.unshift(person);
      const n=chosen.filter(line=>line.unit==='قطعة').reduce((sum,line)=>sum+line.value,0);
      $('q-done').innerHTML=`<p>رقم الطلب، اكتبه على الكيس</p><strong>${Number(saved.order_no.replace(/\D/g,''))}</strong><p class="big">${esc(person.name)}</p><p>${n?`${countWord(n)}، `:''}${cash(saved.total)}</p><p>التسليم ${due.split('-').reverse().join('/')}</p><button type="button" id="q-next">الزبون التالي</button><a class="q-wa" href="${esc(saved.pdf)}" data-share-pdf="${esc(saved.order_no)}.pdf"${saved.invoice?` data-chat="${esc(saved.invoice.split('?')[0])}"`:''} target="_blank" rel="noopener">مشاركة الفاتورة PDF</a>${saved.invoice?`<a class="q-text" href="${esc(saved.invoice)}" target="_blank" rel="noopener">إرسال نص عبر واتساب</a>`:''}<a href="${esc(saved.url)}">فتح الطلب والطباعة</a>`;
      draft=blank();open=null;all=false;sending=false;paint();$('q-done').hidden=false;$('q-next').focus();
    }catch(error){sending=false;problem(error instanceof TypeError?'لا يوجد اتصال بالإنترنت. لم يُحفظ الطلب، أعد المحاولة.':error.message);bar()}
  };

  root.addEventListener('click',event=>{
    const button=event.target.closest('button');if(!button)return;const d=button.dataset;
    if(d.pick)pick(people.find(p=>p.id===Number(d.pick)));
    else if(d.piece){open=open===Number(d.piece)?null:Number(d.piece);grid();if(open!==null)$('q-options').scrollIntoView({block:'nearest'})}
    else if(d.add)amount(d.add,(draft.qty[d.add]||0)+1);
    else if(d.sub)amount(d.sub,(draft.qty[d.sub]||0)-1);
    else if('close' in d){open=null;grid()}
    else if(d.tag){const note=draft.notes[open]||(draft.notes[open]={tags:[],text:''}),at=note.tags.indexOf(d.tag);at<0?note.tags.push(d.tag):note.tags.splice(at,1);button.setAttribute('aria-pressed',at<0);keep()}
    else if(d.method){draft.method=d.method;extras();$('q-extra').open=true;keep()}
    else switch(button.id){
      case 'q-more':all=!all;grid();break;
      case 'q-without':draft.noPhone=true;customer();bar();$('q-name').focus();break;
      case 'q-with':draft.noPhone=false;draft.name='';customer();bar();$('q-number').focus();break;
      case 'q-change':Object.assign(draft,{who:null,q:'',name:'',noPhone:false});customer();bar();$('q-number').focus();break;
      case 'q-full':draft.paid=String(Number(total().toFixed(decimals)));$('q-paid').value=draft.paid;keep();break;
      case 'q-save':save();break;
      case 'q-next':$('q-done').hidden=true;scrollTo(0,0);$('q-number').focus();break;
    }
  });
  root.addEventListener('input',event=>{
    const field=event.target;problem('');
    if(field.id==='q-number'){draft.q=field.value;const number=digits(field.value),exact=number.length>=10&&people.find(p=>p.phone===number);if(exact)pick(exact);else{results();bar()}}
    else if(field.id==='q-name'){draft.name=field.value;sameNames();bar()}
    else if(field.id==='q-prefix'){draft.prefix=field.value;keep()}
    else if(field.id==='q-due'){draft.due=field.value;if(field.value!=='date')try{localStorage.setItem('flex-quick-due',field.value)}catch{}bar()}
    else if(field.id==='q-date'){draft.date=field.value;bar()}
    else if(field.id==='q-paid'){draft.paid=field.value;keep()}
    else if(field.id==='q-notes'){draft.note=field.value;keep()}
    else if(field.id==='q-piece-note'){(draft.notes[open]||(draft.notes[open]={tags:[],text:''})).text=field.value;keep()}
    else if(field.dataset.amount)amount(field.dataset.amount,parseFloat(field.value.replace(/[٠-٩]/g,d=>'٠١٢٣٤٥٦٧٨٩'.indexOf(d)).replace(/[,٫]/,'.'))||0,true);
  });
  root.addEventListener('keydown',event=>{if(event.key==='Enter'&&event.target.id==='q-number'){const found=hits(draft.q);if(found.length===1)pick(found[0])}});
  let width=innerWidth;addEventListener('resize',()=>{if(innerWidth!==width){width=innerWidth;grid()}});
  paint();
  if(!draft.who&&!draft.q&&document.documentElement.classList.contains('d'))$('q-number').focus();
})();
