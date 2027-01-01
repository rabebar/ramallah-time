// FLEX on phones: big tiles instead of menus. Runs only when <html> has the class "m"
// (small touch screen, see base.html). It never runs on a laptop.
// Everything it adds carries the "hidden" attribute and is revealed by mobile.css, so it never prints.
if(document.documentElement.classList.contains('m'))(()=>{
  const page=document.currentScript.dataset.page;
  const {newCustomer,subscription}=document.currentScript.dataset;
  const $=(selector,root=document)=>root.querySelector(selector);
  const $$=(selector,root=document)=>[...root.querySelectorAll(selector)];
  const make=(tag,className,html='')=>{const node=document.createElement(tag);node.className=`m-ui ${className}`;node.hidden=true;node.innerHTML=html;if(tag==='button')node.type='button';return node};
  const ICONS={
    scan:'<path d="M3 8V4h4M17 4h4v4M21 16v4h-4M7 20H3v-4M7.500 8v8M11 8v8M13.500 8v8M17 8v8"/>',
    plus:'<path d="M12 5v14M5 12h14"/>',
    truck:'<path d="M3 7h11v9H3zM14 10h4l3 3v3h-7z"/><circle cx="7.5" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/>',
    list:'<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 9h6M9 13h6M9 17h4"/>',
    user:'<circle cx="12" cy="8" r="3.6"/><path d="M5 20c.6-4 3.4-6 7-6s6.400 2 7 6"/>',
    adduser:'<circle cx="10" cy="8" r="3.600"/><path d="M3.500 20c.5-4 3-6 6.500-6 1.700 0 3.200.5 4.300 1.400M18 14v6M15 17h6"/>',
    cash:'<rect x="3" y="6" width="18" height="12" rx="2"/><circle cx="12" cy="12" r="2.600"/><path d="M6.500 9.500v.01M17.500 14.500v.01"/>',
    tag:'<path d="M4 4h8l8 8-8 8-8-8z"/><circle cx="8.500" cy="8.500" r="1.200"/>',
    debt:'<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6"/>',
    shop:'<path d="M4 10v10h16V10M3 10l2-6h14l2 6zM10 20v-5h4v5"/>',
    card:'<rect x="3" y="5" width="18" height="14" rx="2.500"/><path d="M3 10h18M7 15h4"/>',
    home:'<path d="M4 11l8-7 8 7v9H4zM10 20v-5h4v5"/>',
  };
  const icon=name=>`<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
  const menu=text=>$$('#flex-main-nav a').find(link=>link.textContent.includes(text))?.getAttribute('href');
  const links={quick:menu('استلام'),home:menu('العمل اليومي'),today:menu('تسليمات اليوم'),customers:menu('الزبائن'),debts:menu('الديون'),prices:menu('الأسعار'),cash:menu('الصندوق'),shop:menu('بيانات المغسلة')};
  const waiting=$('#flex-main-nav .nav-badge')?.textContent||'';
  const signedIn=Boolean(links.home);

  // ---- bottom bar, on every page
  if(signedIn){
    const bar=make('div','m-bar');bar.setAttribute('role','navigation');
    bar.setAttribute('aria-label','التنقل');
    const item=(href,name,label,on,badge='')=>`<a href="${href}" class="${on?'on':''}">${icon(name)}${badge?`<i>${badge}</i>`:''}<span>${label}</span></a>`;
    const paint=()=>{const orders=location.hash==='#orders',pick=location.hash==='#pick';bar.innerHTML=
      item(links.home,'home','الرئيسية',page==='dashboard'&&!orders)+
      item(links.today,'truck','التسليمات',page==='deliveries_today',waiting)+
      item(links.quick,'plus','طلب',page==='quick_order'||(page==='customers'&&pick)).replace('class="','class="m-new ')+
      item(links.home+'#orders','list','الطلبات',(page==='dashboard'&&orders)||page==='order_detail')+
      item(links.customers,'user','الزبائن',(page==='customers'&&!pick)||page==='customer_detail')};
    paint();window.addEventListener('hashchange',paint);
    document.body.append(bar);
  }

  // ---- home: tiles; the orders list is its own screen (#orders)
  if(page==='dashboard'){
    const tile=(href,name,label,hint,extra='',badge='')=>!href?'':`<a class="m-tile m-k-${name} ${extra}" href="${href}">${icon(name)}<b>${label}</b><small>${hint}</small>${badge?`<i>${badge}</i>`:''}</a>`;
    const home=make('section','m-home',
      tile(links.quick,'plus','طلب جديد','رقم الجوال، ثم صور القطع','wide')+
      tile('#scan','scan','مسح الباركود','وجّه الكاميرا إلى الفاتورة','wide low')+
      tile(links.today,'truck','تسليمات اليوم',waiting?'بانتظار التسليم':'لا يوجد انتظار','',waiting)+
      tile('#orders','list','الطلبات','بحث ومتابعة')+
      tile(newCustomer,'adduser','زبون جديد','فتح ملف')+
      tile(links.customers,'user','الزبائن','الأسماء والأرقام')+
      tile(links.debts,'debt','الديون','من عليه مبلغ')+
      tile(links.cash,'cash','الصندوق','المقبوض والمصروف')+
      tile(links.prices,'tag','الأسعار','القطع والخدمات')+
      tile(links.shop,'shop','بيانات المغسلة','الشعار وحساب الموظف')+
      tile(subscription,'card','اشتراكي','المدة والدفع','wide low'));
    const foot=make('div','m-foot');
    const install=$('[data-flex-install]');
    if(install&&!install.hidden){
      const button=make('button','m-plain','تثبيت FLEX على الهاتف');
      button.addEventListener('click',()=>{
        if(typeof flexInstallPrompt!=='undefined'&&flexInstallPrompt)install.click();
        else button.textContent=/iPhone|iPad/.test(navigator.userAgent)?'من زر المشاركة اختر «إضافة إلى الشاشة الرئيسية»':'من قائمة المتصفح اختر «إضافة إلى الشاشة الرئيسية»';
      });
      foot.append(button);
    }
    const leave=make('button','m-plain','خروج');
    leave.addEventListener('click',()=>$('.logout-form').requestSubmit());
    foot.append(leave);
    const reminders=$('.reminders');
    $('.shell .hero-row').before(home);
    if(reminders)home.after(reminders);
    (reminders||home).after(foot);
    const back=make('a','back-link m-back','<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>رجوع');back.href=links.home;
    home.before(back);
    back.addEventListener('click',event=>{if(location.hash&&!location.search){event.preventDefault();location.hash=''}});
    const show=()=>{document.body.classList.toggle('m-orders',location.hash==='#orders'||new URLSearchParams(location.search).has('q'));scrollTo(0,0)};
    show();window.addEventListener('hashchange',show);
  }

  // ---- the phone's camera reads the barcode on an invoice and opens the order
  // The reader (static/vendor, about 1 MB) is loaded on the first use only; it is one and the same on iPhone and Android.
  if(page==='dashboard'){
    const box=document.createElement('dialog');box.id='scan-camera';box.setAttribute('aria-label','مسح الباركود');
    box.innerHTML='<div class="scan-view"><video playsinline muted></video><div class="scan-frame" aria-hidden="true"></div></div><div class="scan-foot"><p role="status"></p><button type="button" class="scan-type">كتابة رقم الطلب</button><button type="button" class="scan-close">إغلاق</button></div>';
    document.body.append(box);
    const video=$('video',box),status=$('p',box),canvas=document.createElement('canvas');
    const AIM='ضع باركود الفاتورة داخل الإطار';
    const say=(text,kind='')=>{status.textContent=text;box.dataset.state=kind};
    const TURNS=[0,14,0,-14,0,28,0,-28];
    let run=0,shot=0,stream=null,reader=null;
    const load=()=>reader||=new Promise((done,fail)=>{
      const script=document.createElement('script');script.src=`${appBase}static/vendor/zxing-reader.js`;
      script.onload=()=>{ZXingWASM.prepareZXingModule({overrides:{locateFile:name=>`${appBase}static/vendor/${name}`},fireImmediately:true}).then(done,fail)};
      script.onerror=fail;document.head.append(script);
    }).catch(error=>{reader=null;throw error});
    const stop=()=>{run++;stream?.getTracks().forEach(track=>track.stop());stream=null;video.srcObject=null};
    const read=async()=>{
      const scale=Math.min(1,1280/Math.max(video.videoWidth,video.videoHeight));
      canvas.width=Math.round(video.videoWidth*scale);canvas.height=Math.round(video.videoHeight*scale);
      if(!canvas.width)return '';
      const paper=canvas.getContext('2d',{willReadFrequently:true});
      // a barcode read across its bars cannot be tilted much, so every other picture is turned a little
      const turn=TURNS[shot++%TURNS.length]*Math.PI/180,x=canvas.width/2,y=canvas.height/2;
      paper.translate(x,y);paper.rotate(turn);paper.drawImage(video,-x,-y,canvas.width,canvas.height);
      const found=await ZXingWASM.readBarcodes(paper.getImageData(0,0,canvas.width,canvas.height),{formats:['Code128'],maxNumberOfSymbols:4});
      const texts=found.map(one=>one.text.trim().toUpperCase());
      return texts.find(text=>/^FLEX-?\d{3,9}$/.test(text))||texts[0]||'';
    };
    const pause=time=>new Promise(done=>setTimeout(done,time));
    const start=async()=>{
      const mine=++run;
      say('جارٍ تشغيل الكاميرا…');box.showModal();
      try{
        if(!navigator.mediaDevices?.getUserMedia)throw new DOMException('','NotFoundError');
        const camera=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:1920},height:{ideal:1080}}});
        if(mine!==run){camera.getTracks().forEach(track=>track.stop());return}
        stream=camera;video.srcObject=camera;await video.play();
      }catch(error){
        if(mine!==run)return;
        say(error.name==='NotAllowedError'?'لم يُسمح باستخدام الكاميرا. اسمح بها من إعدادات المتصفح لهذا الموقع، أو اكتب رقم الطلب.':'تعذّر تشغيل الكاميرا. أغلق أي تطبيق آخر يستخدمها ثم حاول مجدداً، أو اكتب رقم الطلب.','bad');
        return;
      }
      try{await load()}catch{if(mine===run)say('تعذّر تحميل قارئ الباركود. تحقق من الإنترنت ثم حاول مجدداً.','bad');return}
      if(mine!==run)return;
      say(AIM);
      let refused='',since=Date.now();
      while(mine===run){
        let code='';try{code=await read()}catch{}
        if(mine!==run)return;
        if(code&&code!==refused){
          if(!/^FLEX-?\d{3,9}$/.test(code)){refused=code;say('هذا الباركود ليس لفاتورة من FLEX.','bad');since=Date.now()}
          else{
            navigator.vibrate?.(80);say(`تمت قراءة ${code}، جارٍ فتح الطلب…`,'good');
            let answer;
            try{const response=await fetch(`${appBase}api/scan`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code})});answer=await response.json()}catch{answer={message:'تعذّر فتح الطلب. تحقق من الإنترنت ثم حاول مجدداً.',again:true}}
            if(mine!==run)return;
            // replace: the phone's back button then returns to the home screen, not to an open camera
            if(answer.ok){stop();location.replace(answer.url);return}
            say(answer.message,'bad');since=Date.now();refused=answer.again?'':code;
            if(answer.again)await pause(2500);
          }
        }else if(!code&&Date.now()-since>4000&&status.textContent!==AIM){refused='';say(AIM)}
        await pause(90);
      }
    };
    box.addEventListener('close',stop);
    document.addEventListener('visibilitychange',()=>{if(document.hidden&&box.open)box.close()});
    $('.scan-close',box).addEventListener('click',()=>box.close());
    $('.scan-type',box).addEventListener('click',()=>{
      // closing takes one step back in the phone's history; the orders screen opens after it
      addEventListener('popstate',()=>setTimeout(()=>{location.hash='#orders';setTimeout(()=>$('#scan-input').focus(),60)}),{once:true});box.close()});
    $('.m-home .m-k-scan').addEventListener('click',event=>{event.preventDefault();start()});
    const beside=make('button','m-scan',`${icon('scan')}<span>مسح الباركود بالكاميرا</span>`);
    beside.addEventListener('click',start);$('#scan-form').after(beside);
  }

  // ---- "new order" starts by choosing the customer
  if(page==='customers'){
    const cards=$$('[data-customer-card]').map(card=>[card,card.getAttribute('href')]);
    const title=$('.hero-row h1'),words=title.textContent;
    const sync=()=>{
      const pick=location.hash==='#pick';
      title.textContent=pick?'لمن الطلب؟':words;
      document.body.classList.toggle('m-pick',pick);
      cards.forEach(([card,href])=>{const id=href.match(/(\d+)$/)[1];card.setAttribute('href',pick?`${links.home}?customer=${id}&new_order=1`:href)});
    };
    sync();window.addEventListener('hashchange',sync);
  }

  // ---- the phone's own back button closes an open window first, instead of leaving the page and losing what was typed
  const windows=$$('dialog');
  const watcher=new MutationObserver(changes=>changes.forEach(({target})=>{
    if(target.open&&!history.state?.flexWindow)history.pushState({flexWindow:true},'');
    else if(!target.open&&history.state?.flexWindow&&!windows.some(other=>other.open))history.back();
  }));
  windows.forEach(node=>{watcher.observe(node,{attributes:true,attributeFilter:['open']});if(node.open)history.pushState({flexWindow:true},'')});
  window.addEventListener('popstate',()=>{if(!history.state?.flexWindow)windows.forEach(node=>{if(node.open)node.close()})});

  // ---- tables become cards: every cell knows its column name
  $$('.table-wrap table,.invoice-items-table').forEach(table=>{
    const names=$$('thead th',table).map(th=>th.textContent.trim());
    $$('tbody tr',table).forEach(row=>{if(row.cells.length===names.length)[...row.cells].forEach((cell,index)=>{cell.dataset.label=names[index];if(cell.textContent.trim()==='—')cell.classList.add('m-blank')});else row.classList.add('m-note')});
    table.classList.add('m-cards');
  });
  ({dashboard:'.orders-panel table',customer_detail:'.table-wrap table'})[page]&&$$(({dashboard:'.orders-panel table',customer_detail:'.table-wrap table'})[page]).forEach(table=>table.classList.add(page==='dashboard'?'m-orders-table':'m-history-table'));

  // ---- short drop-down lists become tiles; the original list stays the source of truth
  const tiles=(select,onPick)=>{
    const box=make('div','m-choices');
    const paint=()=>{box.innerHTML='';[...select.options].forEach(option=>{
      const button=document.createElement('button');button.type='button';button.textContent=option.textContent;
      button.className=option.selected?'on':'';button.disabled=option.disabled;button.setAttribute('aria-pressed',String(option.selected));
      button.addEventListener('click',()=>{if(onPick&&onPick(option)===false)return;select.value=option.value;select.dispatchEvent(new Event('input',{bubbles:true}));select.dispatchEvent(new Event('change',{bubbles:true}));paint();if(onPick)select.form.requestSubmit()});
      box.append(button)})};
    const longest=Math.max(...[...select.options].map(option=>option.textContent.length));
    if(longest>18)box.classList.add('one');else if(select.options.length===3)box.classList.add('three');
    paint();select.addEventListener('change',paint);
    select.classList.add('m-replaced');select.after(box);
    // a <label> would pass taps on the tiles back to the list
    const label=select.closest('label');
    if(label)label.addEventListener('click',event=>{if(event.target.closest('.m-choices'))return;if(event.target===label)event.preventDefault()});
  };
  $$('select').forEach(select=>{
    if(select.dataset.keep!==undefined||select.name==='phone_prefix'||select.closest('tr')||select.closest('.invoice-edit-row')||['service-category','service-choice','new-service-category-select'].includes(select.id))return;
    if(select.options.length>8)return;
    if(select.name==='status'&&page==='order_detail'){
      tiles(select,option=>option.value!=='تم التسليم'||confirm('هل استلم الزبون جميع القطع؟'));
      select.form.classList.add('m-auto');
    }else tiles(select);
  });

  // ---- minus / plus around a quantity
  const stepper=input=>{
    if(input.closest('.m-step'))return;
    const box=document.createElement('span');box.className='m-step';input.before(box);
    const move=direction=>{const step=Number(input.step)||1;const value=Math.max((Number(input.value)||0)+direction*step,Number(input.min)||step);input.value=String(Math.round(value*1000)/1000);input.dispatchEvent(new Event('input',{bubbles:true}))};
    const button=(text,direction,label)=>{const node=make('button','m-step-button',text);node.setAttribute('aria-label',label);node.addEventListener('click',event=>{event.preventDefault();move(direction)});return node};
    box.append(button('+',1,'زيادة'),input,button('−',-1,'إنقاص'));
  };

  // ---- new order
  const picker=$('#service-picker');
  if(picker){
    const services=JSON.parse(picker.dataset.services||'[]');
    const category=$('#service-category'),choice=$('#service-choice'),add=$('#add-selected-service');
    const selectors=$('.service-selectors');
    const box=make('div','m-picker');
    selectors.before(box);
    stepper($('#service-quantity'));stepper($('#manual-service-quantity'));
    const grid=(list,className='')=>{const node=document.createElement('div');node.className=`m-grid ${className}`;list.forEach(([label,hint,action])=>{const button=document.createElement('button');button.type='button';const name=document.createElement('b');name.textContent=label;button.append(name);if(hint){const small=document.createElement('small');small.textContent=hint;button.append(small)}button.addEventListener('click',action);node.append(button)});return node};
    const head=(text,back)=>{const node=document.createElement('div');node.className='m-path';const title=document.createElement('b');title.textContent=text;node.append(title);if(back){const button=document.createElement('button');button.type='button';button.textContent='رجوع';button.addEventListener('click',back);node.append(button)}return node};
    let started=false;
    const ready=on=>{selectors.classList.toggle('m-ready',on);if(started)requestAnimationFrame(()=>box.scrollIntoView({block:'start'}))};
    const categories=()=>{ready(false);const count=name=>services.filter(service=>service.category===name).length;const names=[...new Set(services.map(service=>service.category))].sort((a,b)=>count(b)-count(a));box.replaceChildren(head('اختر القسم'),grid(names.map(name=>[name,'',()=>pieces(name)])))};
    const pieces=name=>{ready(false);category.value=name;category.dispatchEvent(new Event('change'));
      const names=[...new Set(services.filter(service=>service.category===name).map(service=>service.name))];
      box.replaceChildren(head(name,categories),grid(names.map(piece=>{const same=services.filter(service=>service.category===name&&service.name===piece);return [piece,same.length===1?money(same[0].price):'',()=>same.length===1?chosen(same[0]):treatments(name,piece,same)]}),'three'))};
    const treatments=(name,piece,same)=>{ready(false);box.replaceChildren(head(piece,()=>pieces(name)),grid(same.map(service=>[service.treatment,money(service.price),()=>chosen(service)])))};
    const chosen=service=>{choice.value=String(service.id);choice.dispatchEvent(new Event('change'));
      const label=service.treatment&&service.treatment!=='حسب الوصف'?`${service.name} — ${service.treatment}`:service.name;
      const summary=document.createElement('p');summary.className='m-chosen';summary.textContent=`${money(service.price)} لكل ${service.unit}`;
      box.replaceChildren(head(label,()=>pieces(service.category)),summary);ready(true)};
    add.addEventListener('click',()=>{const name=category.value;if(name)pieces(name)});
    categories();started=true;
    // how it was paid belongs next to how much was paid
    const form=$('#new-order form');
    $('.totals',form).append($('[name="payment_method"]',form).closest('label'));
    const cart=$('#cart');
    const dress=()=>$$('input[name="quantity[]"]',cart).forEach(stepper);
    new MutationObserver(dress).observe(cart,{childList:true});
    // delivery day: today, tomorrow, after tomorrow; the date boxes stay for any other day
    const days=make('div','m-choices m-days');
    const pad=number=>String(number).padStart(2,'0');
    [['اليوم',0],['غداً',1],['بعد غد',2]].forEach(([label,offset])=>{
      const button=document.createElement('button');button.type='button';button.textContent=label;
      button.addEventListener('click',()=>{const date=new Date();date.setDate(date.getDate()+offset);form.elements.due_day.value=date.getDate();form.elements.due_month.value=pad(date.getMonth()+1);form.elements.due_year.value=date.getFullYear();$$('button',days).forEach(other=>other.classList.toggle('on',other===button))});
      days.append(button)});
    $('.date-parts',form).before(days);
    // the form reads as three numbered steps
    const stepTitle=(number,text,before)=>{const node=make('div','m-steptitle',`<i>${number}</i><b>${text}</b>`);before.before(node)};
    const dueBlock=[...$('.form-grid',form).children].find(node=>node.contains(days));
    stepTitle(1,'متى التسليم؟',dueBlock);
    stepTitle(2,'ما القطع؟',picker);
    stepTitle(3,'الحساب',$('.totals',form));
    $('.date-parts',form).addEventListener('input',()=>$$('button',days).forEach(button=>button.classList.remove('on')));
  }

  // ---- price list: choose a section, then see only its pieces
  if(page==='service_settings'){
    const rows=$$('[data-service-row]');
    const of=row=>$('[name="category"]',row)?.value||'';
    const count=name=>rows.filter(row=>of(row)===name).length;
    const names=[...new Set(rows.map(of))].filter(Boolean).sort((a,b)=>count(b)-count(a));
    const box=make('div','m-choices m-sections');
    const search=$('#service-table-search');
    let current='';
    // come back to the same section after saving or deleting
    const keep=value=>{try{if(value===undefined)return sessionStorage.getItem('flex-section')||'';sessionStorage.setItem('flex-section',value)}catch{return ''}};
    if(names.includes(keep()))current=keep();
    const sync=()=>{const typing=Boolean(search.value.trim());rows.forEach(row=>row.classList.toggle('m-off',!typing&&of(row)!==current));$$('button',box).forEach(button=>button.classList.toggle('on',!typing&&button.dataset.name===current))};
    names.forEach(name=>{const button=document.createElement('button');button.type='button';button.dataset.name=name;button.textContent=name;button.addEventListener('click',()=>{current=name;keep(name);search.value='';search.dispatchEvent(new Event('input'));sync()});box.append(button)});
    $('.table-wrap').before(box);
    search.addEventListener('input',sync);
    sync();

    // deleting: one service from its own card, or several at once
    const idOf=row=>$('form',row)?.getAttribute('action').match(/(\d+)$/)?.[1];
    const send=(path,ids=[])=>{const form=document.createElement('form');form.method='post';form.action=`${location.pathname}/${path}`;ids.forEach(id=>{const field=document.createElement('input');field.type='hidden';field.name='service_id';field.value=id;form.append(field)});document.body.append(form);form.submit()};
    const labelOf=row=>`${$('[name="name"]',row).defaultValue} — ${$('[name="treatment"]',row).value}`;
    const tools=make('div','m-price-tools');
    const many=make('button','m-many','حذف أكثر من خدمة');
    const restore=make('button','m-restore','إرجاع القائمة الجاهزة');
    tools.append(many,restore);
    box.before(tools);
    const bar=make('div','m-delete-bar');
    const all=make('button','m-all','تحديد الكل');
    const go=make('button','m-go','');
    const stop=make('button','m-stop','إلغاء');
    bar.append(go,all,stop);
    document.body.append(bar);
    const picks=[];
    const visible=()=>picks.filter(({row})=>!row.hidden&&!row.classList.contains('m-off'));
    const tally=()=>{const total=picks.filter(({tick})=>tick.checked).length;go.textContent=total?`حذف المحدد (${total})`:'حدّد ما تريد حذفه';go.disabled=!total;const shown=visible();all.textContent=shown.length&&shown.every(({tick})=>tick.checked)?'إلغاء التحديد':'تحديد الكل';all.disabled=!shown.length};
    rows.forEach(row=>{
      const id=idOf(row);if(!id)return;
      const remove=make('button','m-remove','حذف');
      remove.addEventListener('click',()=>{if(confirm(`حذف «${labelOf(row)}» من قائمة الأسعار؟\nالطلبات القديمة لن تتأثر.`))send('delete',[id])});
      row.cells[row.cells.length-1].append(remove);
      const pick=make('label','m-pick-row','<input type="checkbox"><span></span>');
      const tick=$('input',pick);$('span',pick).textContent=labelOf(row);
      const price=document.createElement('b');price.textContent=money(Number($('[name="price"]',row).value));pick.append(price);
      tick.addEventListener('change',tally);
      const cell=document.createElement('td');cell.className='m-pick-cell m-ui';cell.hidden=true;cell.append(pick);row.append(cell);
      picks.push({row,tick,id});
    });
    const mode=on=>{document.body.classList.toggle('m-picking',on);picks.forEach(({tick})=>{tick.checked=false});tally()};
    many.addEventListener('click',()=>{if(!current&&!search.value.trim()){current=names[0]||'';keep(current);sync()}mode(true)});
    stop.addEventListener('click',()=>mode(false));
    all.addEventListener('click',()=>{const shown=visible();const tick=!shown.every(pick=>pick.tick.checked);shown.forEach(pick=>{pick.tick.checked=tick});tally()});
    go.addEventListener('click',()=>{const chosen=picks.filter(({tick})=>tick.checked);if(chosen.length&&confirm(`حذف ${chosen.length} من قائمة الأسعار؟\nالطلبات القديمة لن تتأثر.`))send('delete',chosen.map(({id})=>id))});
    restore.addEventListener('click',()=>{if(confirm('إرجاع الخدمات الجاهزة التي حذفتها؟\nخدماتك وأسعارك الحالية ستبقى كما هي.'))send('restore')});
    box.addEventListener('click',tally);search.addEventListener('input',tally);
  }
})();
