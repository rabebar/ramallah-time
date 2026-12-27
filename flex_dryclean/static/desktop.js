// FLEX on laptops: the clear style's extra pieces (home windows, numbered steps, deleting from the price list).
// Runs only when <html> has the class "d" (see base.html); phones use mobile.js.
// Added elements carry the "hidden" attribute and are revealed by desktop.css (screen only), so they never print.
if(document.documentElement.classList.contains('d'))(()=>{
  const {page,newCustomer,subscription}=document.currentScript.dataset;
  const $=(selector,root=document)=>root.querySelector(selector);
  const $$=(selector,root=document)=>[...root.querySelectorAll(selector)];
  const make=(tag,className,html='')=>{const node=document.createElement(tag);node.className=`d-ui ${className}`;node.hidden=true;node.innerHTML=html;if(tag==='button')node.type='button';return node};
  const ICONS={
    plus:'<path d="M12 5v14M5 12h14"/>',
    truck:'<path d="M3 7h11v9H3zM14 10h4l3 3v3h-7z"/><circle cx="7.5" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/>',
    user:'<circle cx="12" cy="8" r="3.6"/><path d="M5 20c.6-4 3.4-6 7-6s6.4 2 7 6"/>',
    adduser:'<circle cx="10" cy="8" r="3.6"/><path d="M3.500 20c.5-4 3-6 6.500-6 1.700 0 3.200.5 4.300 1.400M18 14v6M15 17h6"/>',
    cash:'<rect x="3" y="6" width="18" height="12" rx="2"/><circle cx="12" cy="12" r="2.6"/><path d="M6.500 9.500v.01M17.500 14.500v.01"/>',
    tag:'<path d="M4 4h8l8 8-8 8-8-8z"/><circle cx="8.5" cy="8.5" r="1.2"/>',
    debt:'<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6"/>',
    card:'<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="M3 10h18M7 15h4"/>',
    shop:'<path d="M4 10v10h16V10M3 10l2-6h14l2 6zM10 20v-5h4v5"/>',
  };
  const icon=name=>`<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
  const menu=text=>$$('#flex-main-nav a').find(link=>link.textContent.includes(text))?.getAttribute('href');

  // ---- home: one window per job, above the page that was always there
  if(page==='dashboard'&&$('.shell > .hero-row')){
    const waiting=$('#flex-main-nav .nav-badge')?.textContent||'';
    const tile=(href,name,label,badge='')=>!href?'':`<a class="d-tile d-k-${name}" href="${href}">${icon(name)}<b>${label}</b>${badge?`<i>${badge}</i>`:''}</a>`;
    const home=make('section','d-home',
      tile(menu('استلام'),'plus','طلب جديد')+
      tile(menu('تسليمات اليوم'),'truck','تسليمات اليوم',waiting)+
      tile(newCustomer,'adduser','زبون جديد')+
      tile(menu('الزبائن'),'user','الزبائن')+
      tile(menu('الديون'),'debt','الديون')+
      tile(menu('الصندوق'),'cash','الصندوق')+
      tile(menu('الأسعار'),'tag','الأسعار')+
      tile(menu('بيانات المغسلة'),'shop','بيانات المغسلة')+
      tile(subscription,'card','اشتراكي'));
    $('.shell > .hero-row').after(home);
  }

  // ---- "new order" starts by choosing the customer
  if(page==='customers'){
    const cards=$$('[data-customer-card]').map(card=>[card,card.getAttribute('href')]);
    const title=$('.hero-row h1'),words=title.textContent;
    const sync=()=>{const pick=location.hash==='#pick';title.textContent=pick?'لمن الطلب؟ اختر الزبون':words;
      cards.forEach(([card,href])=>{const id=href.match(/(\d+)$/)[1];card.setAttribute('href',pick?`${menu('العمل اليومي')}?customer=${id}&new_order=1`:href)})};
    sync();window.addEventListener('hashchange',sync);
  }

  // ---- short lists as buttons; the original list stays the source of truth and still works
  const choices=select=>{
    const box=make('div','d-choices');
    const paint=()=>{box.innerHTML='';[...select.options].forEach(option=>{
      const button=document.createElement('button');button.type='button';button.textContent=option.textContent;button.className=option.selected?'on':'';button.disabled=option.disabled;button.setAttribute('aria-pressed',String(option.selected));
      button.addEventListener('click',()=>{select.value=option.value;select.dispatchEvent(new Event('input',{bubbles:true}));select.dispatchEvent(new Event('change',{bubbles:true}))});
      box.append(button)})};
    paint();select.addEventListener('change',paint);
    select.classList.add('d-replaced');select.tabIndex=-1;select.after(box);
    select.closest('label')?.addEventListener('click',event=>{if(!event.target.closest('button'))event.preventDefault()});
  };
  $$('select[name="payment_method"],.side-stack select[name="status"]').forEach(choices);

  // ---- a new order reads as three numbered steps
  const picker=$('#service-picker');
  if(picker){
    const form=$('#new-order form');
    const step=(number,text,before)=>before.before(make('div','d-steptitle',`<i>${number}</i><b>${text}</b>`));
    // how it was paid belongs next to how much was paid
    $('.totals',form).append($('[name="payment_method"]',form).closest('label'));
    step(1,'متى التسليم؟',[...$('.form-grid',form).children].find(node=>node.querySelector('.date-parts')||node.matches('.date-parts')));
    step(2,'ما القطع؟',picker);
    step(3,'الحساب',$('.totals',form));
  }

  // ---- price list: deleting
  if(page==='service_settings'){
    const rows=$$('[data-service-row]');
    const search=$('#service-table-search');
    const send=(path,ids=[])=>{const form=document.createElement('form');form.method='post';form.action=`${location.pathname}/${path}`;ids.forEach(id=>{const field=document.createElement('input');field.type='hidden';field.name='service_id';field.value=id;form.append(field)});document.body.append(form);form.submit()};
    const labelOf=row=>`${$('[name="name"]',row).defaultValue} — ${$('[name="treatment"]',row).value}`;
    const tools=make('div','d-price-tools');
    const many=make('button','d-danger','حذف أكثر من خدمة');
    const restore=make('button','d-plain','إرجاع القائمة الجاهزة');
    const go=make('button','d-danger d-solid','');
    const all=make('button','d-plain','تحديد الكل');
    const stop=make('button','d-plain','إلغاء');
    const idle=make('div','d-idle'),busy=make('div','d-busy');
    idle.append(many,restore);busy.append(go,all,stop);tools.append(idle,busy);
    $('.table-wrap').before(tools);
    const head=make('th','d-pick-cell','اختر');$('thead tr').prepend(head);
    const picks=rows.map(row=>{
      const id=$('form',row).getAttribute('action').match(/(\d+)$/)[1];
      const remove=make('button','d-remove','حذف');
      remove.addEventListener('click',()=>{if(confirm(`حذف «${labelOf(row)}» من قائمة الأسعار؟\nالطلبات القديمة لن تتأثر.`))send('delete',[id])});
      row.cells[row.cells.length-1].append(remove);
      const cell=make('td','d-pick-cell','<input type="checkbox">');
      const tick=$('input',cell);tick.setAttribute('aria-label',labelOf(row));tick.addEventListener('change',()=>tally());
      row.cells[0].before(cell);
      return {row,tick,id};
    });
    const shown=()=>picks.filter(({row})=>!row.hidden);
    const tally=()=>{const total=picks.filter(({tick})=>tick.checked).length;go.textContent=total?`حذف المحدد (${total})`:'حدّد ما تريد حذفه';go.disabled=!total;const seen=shown();all.textContent=seen.length&&seen.every(({tick})=>tick.checked)?'إلغاء التحديد':'تحديد الكل';picks.forEach(({row,tick})=>row.classList.toggle('d-marked',tick.checked))};
    const mode=on=>{document.body.classList.toggle('d-picking',on);picks.forEach(({tick})=>{tick.checked=false});tally()};
    many.addEventListener('click',()=>mode(true));
    stop.addEventListener('click',()=>mode(false));
    all.addEventListener('click',()=>{const seen=shown();const tick=!seen.every(pick=>pick.tick.checked);seen.forEach(pick=>{pick.tick.checked=tick});tally()});
    go.addEventListener('click',()=>{const chosen=picks.filter(({tick})=>tick.checked);if(chosen.length&&confirm(`حذف ${chosen.length} من قائمة الأسعار؟\nالطلبات القديمة لن تتأثر.`))send('delete',chosen.map(({id})=>id))});
    restore.addEventListener('click',()=>{if(confirm('إرجاع الخدمات الجاهزة التي حذفتها؟\nخدماتك وأسعارك الحالية ستبقى كما هي.'))send('restore')});
    search.addEventListener('input',tally);
    tally();
  }
})();
