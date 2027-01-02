/* لجنة فليكس: الخادم يحفظ الأرقام، والحساب (من عليه وكم) هنا. المبالغ بالأغورة. */
{
const $=(q,r=document)=>r.querySelector(q),dlg=$('#dlg'),root=$('#app');
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const p2=n=>String(n).padStart(2,'0');
const addM=(m,k)=>{const[y,a]=m.split('-').map(Number),d=new Date(y,a-1+k,1);return d.getFullYear()+'-'+p2(d.getMonth()+1)};
const MN=['كانون الثاني','شباط','آذار','نيسان','أيار','حزيران','تموز','آب','أيلول','تشرين الأول','تشرين الثاني','كانون الأول'];
const mName=m=>MN[+m.slice(5)-1]+' '+m.slice(0,4),mS=m=>+m.slice(5)+'/'+m.slice(0,4),dS=d=>d.slice(0,10).split('-').reverse().map(Number).join('/');
const num=n=>(n/100).toLocaleString('en-US',{minimumFractionDigits:n%100?2:0}),sh=n=>num(n)+'\u00a0₪',say=n=>num(n)+' شيقل',sum=a=>a.reduce((x,y)=>x+y.amt,0);
const digits=s=>String(s??'').replace(/[٠-٩]/g,c=>c.charCodeAt(0)-1632),int=(s,a,b)=>{const n=Math.round(+digits(s));return n>=a?Math.min(b,n):a};
let S,M,tab='home',names=false,cat='',undo=null,tt,busy=false;
const NOW=()=>S.today.slice(0,7);

/* ---------- الخادم ---------- */
async function call(path,data){
  const form=data instanceof FormData,o={headers:{'X-LajnaFlex':'1'}};
  if(data){o.method='POST';o.body=form?data:JSON.stringify(data);if(!form)o.headers['Content-Type']='application/json'}
  let r,j;try{r=await fetch('api/'+path,o);j=await r.json()}catch(e){throw Error('لا يوجد اتصال. لم يُحفظ شيء، حاول مرة أخرى.')}
  if(j.login){location.href='login';throw Error(j.error)}
  if(!j.ok)throw Error(j.error||'تعذر الحفظ.');
  if(j.state){S=j.state;if(!M||M>NOW())M=NOW();draw()}
  return j}
async function save(path,data,msg,back){
  if(busy)return null;busy=true;document.querySelectorAll('button.btn').forEach(b=>b.disabled=true);
  try{const j=await call(path,data||{});if(msg)toast(j.note||msg,back);return j}catch(e){toast(e.message);return null}
  finally{busy=false;document.querySelectorAll('button.btn').forEach(b=>b.disabled=false)}}
function toast(text,back){const t=$('#toast');$('span',t).textContent=text;undo=back||null;$('button',t).hidden=!back;t.hidden=false;(dlg.open?dlg:document.body).append(t);clearTimeout(tt);tt=setTimeout(()=>t.hidden=true,back?8000:5000)}

/* ---------- الحساب ---------- */
const feeAt=m=>S.fees.reduce((a,f)=>f.since<=m?f.amt:a,S.fees[0]?.amt||0);
/* شقة أُضيفت لاحقاً تُحاسب من شهر إضافتها */
const first=a=>a.since>S.b.start?a.since:S.b.start,there=m=>S.flats.filter(a=>first(a)<=m||m<S.b.start);
/* بدل الخدمات: رسوم شهرية على شقة معيّنة، مثل إيجار مخزن، من شهر وحتى شهر */
const SUBS='اشتراك',svcs=(a,m)=>a.svc.filter(x=>x.from<=m&&(!x.to||m<=x.to)),bill=(a,m)=>feeAt(m)+sum(svcs(a,m));
/* ما على الشقة بالترتيب، الأقدم أولاً، وفي كل شهر الاشتراك ثم الخدمات: [الشهر أو فراغ لمبلغ سابق، المبلغ، عن ماذا] */
const segs=(a,to)=>{const r=a.old?[['',a.old,'مبلغ سابق']]:[],add=(m,f)=>{if(f)r.push([m,f,SUBS]);for(const x of svcs(a,m))r.push([m,x.amt,x.name])};
  for(const m of Object.keys(a.pre).sort())add(m,a.pre[m]);for(let m=first(a);m<=to;m=addM(m,1))add(m,feeAt(m));return r};
const dues=(a,to)=>segs(a,to).reduce((t,x)=>t+x[1],0);
const paysOf=a=>S.pays.filter(p=>p.flat===a.id),paidOf=a=>sum(paysOf(a)),owes=a=>dues(a,NOW())-paidOf(a);
const left=(a,m)=>m<first(a)?0:Math.max(0,Math.min(bill(a,m),dues(a,m)-paidOf(a)));
/* الدفعات تغطي الأقدم أولاً: [الشهر، المبلغ، الباقي منه، عن ماذا] */
const rest=a=>{let p=paidOf(a);return segs(a,NOW()).map(([m,v,n])=>{const k=Math.min(p,v);p-=k;return[m,v,v-k,n]})};
const restM=a=>{const o=new Map();for(const[m,v,l]of rest(a)){const x=o.get(m)||[m,0,0];x[1]+=v;x[2]+=l;o.set(m,x)}return[...o.values()]};
const byName=l=>{const o=new Map();for(const[n,v]of l)if(v)o.set(n,(o.get(n)||0)+v);return[...o]};
const months=l=>{if(l.length>6)return`${l.length} شهراً، أقدمها ${mS(l[0])}`;const y={};for(const m of l)(y[m.slice(0,4)]??=[]).push(+m.slice(5));return'شهر '+Object.entries(y).map(([k,v])=>v.join(' و')+'/'+k).join('، ')};
/* أين ذهبت الدفعة: [الشهر، عن ماذا، ما غُطّي، قيمة البند] */
const alloc=p=>{const a=flat(p.flat),ps=paysOf(a),b=sum(ps.slice(0,ps.indexOf(p))),e=b+p.amt;let to=NOW(),l=segs(a,to),t=l.reduce((x,y)=>x+y[1],0);
  for(let i=0;t<e&&i<240;i++){const v=bill(a,addM(to,1));if(!v)break;to=addM(to,1);t+=v}l=segs(a,to);
  let c=0;const r=[];for(const[m,v,n]of l){const k=Math.min(e,c+v)-Math.max(b,c);if(k>0)r.push([m,n,k,v]);c+=v}return r};
const cover=p=>{const l=alloc(p),o=[...new Set(l.map(x=>x[0]).filter(Boolean))],old=l.some(x=>!x[0]);
  if(l.every(x=>!x[0]||x[1]===SUBS)||o.length>6)return[old?'مبلغ سابق':'',o.length>6?'من شهر '+mS(o[0])+' حتى '+mS(o[o.length-1]):o.length?months(o):''].filter(Boolean).join('، ');
  return(old?`\n• مبلغ سابق: ${num(l[0][2])}`:'')+o.map(m=>`\n• شهر ${mS(m)}: `+l.filter(x=>x[0]===m).map(x=>x[2]<x[3]?`${num(x[2])} من ${x[1]}`:`${x[1]} ${num(x[2])}`).join(' + ')).join('')};
const state=(a,m)=>{const l=left(a,m);return!l?['ok','دفع']:dues(a,addM(m,-1))-paidOf(a)>0?['late','متأخر']:l<bill(a,m)?['part','باقي '+num(l)]:['none','لم يدفع']};
const inM=(a,m)=>a.filter(x=>x.d.slice(0,7)===m),upTo=(a,m)=>a.filter(x=>x.d.slice(0,7)<=m);
const bal=m=>S.b.open+sum(upTo(S.pays,m))-sum(upTo(S.exps,m));
const flat=i=>S.flats.find(f=>f.id===+i),who=a=>a.name||'شقة '+a.n;

/* ---------- رسائل واتساب ---------- */
const wa=(tel,t)=>'https://wa.me/'+(tel||'')+'?text='+encodeURIComponent(t);
const link=p=>new URL('r/'+p.link,location.href).href;
const receipt=p=>{const a=flat(p.flat),o=owes(a);return`*وصل رقم ${p.no}*\n${S.b.name}\n\nاستلمنا من: ${who(a)} (شقة ${a.n})\nالمبلغ: ${say(p.amt)}\nعن: ${cover(p)}\nالتاريخ: ${dS(p.d)}\n\n${o>0?'الباقي عليكم: '+say(o):o<0?'لكم رصيد مقدم: '+say(-o):'حسابكم مسدّد بالكامل. شكراً لكم.'}\n\n${p.photo?'صورة الوصل':'الوصل'}: ${link(p)}`};
const prior=a=>{const r=rest(a).filter(x=>x[2]&&x[0]!==NOW()),l=r.find(x=>!x[0]),m=r.filter(x=>x[0]),n=byName(m.map(x=>[x[3],x[2]]));
  return(m.length?`دين سابق: ${say(m.reduce((t,x)=>t+x[2],0))} (${months([...new Set(m.map(x=>x[0]))])})${n.length>1||n[0][0]!==SUBS?'، منه '+n.map(x=>x[0]+' '+num(x[1])).join(' و'):''}\n`:'')+(l?`مبلغ سابق: ${say(l[2])}\n`:'')};
const remind=a=>{const o=owes(a),c=Math.min(o,left(a,NOW())),old=o-c;return`مرحباً ${a.name||'جارنا العزيز'}،\nتذكير من لجنة ${S.b.name}:\n\n${c?rest(a).filter(x=>x[0]===NOW()&&x[2]).map(x=>`${x[3]} شهر ${mS(NOW())}: ${say(x[2])}\n`).join(''):''}${old?prior(a,old):''}${(c&&old)||svcs(a,NOW()).length?`*المجموع: ${say(o)}*\n`:''}\nشكراً لتعاونكم.`};
const inc=ps=>{const l=byName(ps.flatMap(p=>alloc(p).map(x=>[x[1]===SUBS?'اشتراكات':x[1],x[2]])));return l.some(x=>x[0]!=='اشتراكات'&&x[0]!=='مبلغ سابق')?l:[]};
const report=()=>{const ps=inM(S.pays,M),ex=inM(S.exps,M),la=S.flats.filter(a=>left(a,M)>0);
  return`*كشف شهر ${mS(M)}*\n${S.b.name}\n\nالرصيد من قبل: ${say(bal(addM(M,-1)))}\n${inc(ps).length?'الدخل: '+say(sum(ps))+'\n'+inc(ps).map(x=>`• ${x[0]}: ${say(x[1])}`).join('\n'):'دخل من الاشتراكات: '+say(sum(ps))}\n\n*المصاريف: ${say(sum(ex))}*\n${ex.map(e=>`• ${e.cat}${e.t?' ('+e.t+')':''}: ${say(e.amt)}`).join('\n')||'لا توجد مصاريف'}\n\n*الرصيد ${M===NOW()?'الآن':'في آخر الشهر'}: ${say(bal(M))}*\n\nدفع الشهر: ${there(M).length-la.length} من ${there(M).length}${names&&la.length?'\nلم يدفع بعد: '+la.map(a=>who(a)+(a.name?' (شقة '+a.n+')':'')).join('، '):''}`};

/* ---------- الشاشات ---------- */
const IC={ok:'<path d="m6.5 12.5 3.6 3.6 7.4-8"/>',late:'<path d="M12 6v7.5M12 17.5v.1"/>',none:'<path d="M7 12h10"/>',part:'<path d="M12 6.5V12l3.5 2.5"/>'};
const ORD=['','الأول','الثاني','الثالث','الرابع','الخامس','السادس','السابع','الثامن','التاسع','العاشر','الحادي عشر','الثاني عشر'];
const TABS=[['home','العمارة','M5 21V3h14v18zM9 7h2M13 7h2M9 11h2M13 11h2M10 21v-5h4v5'],['exp','المصاريف','M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6'],['rep','الكشف','M4 20V10M10 20V4M16 20v-7M21 20H3'],['com','اللجنة','M4 10v4h4l8 5V5l-8 5zM20 9v6']];
const ad=h=>S.me.admin?h:'';
const sub=()=>{const s=S.sub;return s.suspended?'الحساب متوقف':s.open?(s.trial?'تجربة مجانية':'الاشتراك فعّال')+' حتى '+dS(s.ends):'انتهت '+(s.trial?'التجربة المجانية':'مدة الاشتراك')};
const subNote=()=>{const s=S.sub;if(s.open&&!s.trial&&s.days>7)return'';return`<div class="note ${s.open?'':'bad'} row"><span>${sub()}${s.open?'':'. البيانات محفوظة، والتسجيل متوقف'}${s.waiting?' · بانتظار تأكيد الدفع':''}</span>${ad(`<a class="btn sm" href="subscription">${s.trial?'اشترك':'تجديد'}</a>`)}</div>`};
let later=false;try{later=!!localStorage.getItem('lj-later')}catch(e){}
const instCard=()=>Install.on()||later||!Install.ready()?'':'<div class="card"><h2>حمّل البرنامج على هاتفك</h2><p>يفتح من أيقونته مباشرة، من دون كتابة الرابط.</p><div class="two"><button class="btn" data-a="install">تحميل</button><button class="btn s" data-a="later">لاحقاً</button></div></div>';
Install.watch(()=>{if(S&&!dlg.open&&!busy)draw()});
const queue=()=>S.flats.filter(a=>owes(a)>0);
function draw(){
  document.body.className='app';
  if(!S.flats.length)return drawSetup();
  const ex=inM(S.exps,M),paid=there(M).filter(a=>!left(a,M)).length,cur=M===NOW();
  const bell=alerts().length,nav=`<div class="mon"><button data-a="m" data-v="-1" ${M<=S.b.start?'disabled':''} aria-label="الشهر السابق">›</button><b>${mName(M)}</b><button data-a="m" data-v="1" ${cur?'disabled':''} aria-label="الشهر التالي">‹</button></div>`;
  const bar=`<div class="w hbar"><button data-a="bell" aria-label="التنبيهات: ${bell}"><svg viewBox="0 0 24 24"><path d="M12 2a6.5 6.5 0 0 0-6.5 6.5V14L3.5 17v1h17v-1l-2-3V8.5A6.5 6.5 0 0 0 12 2zM9.5 19.5a2.5 2.5 0 0 0 5 0z"/></svg>${bell?`<i>${bell}</i>`:''}</button><div><h1>${esc(S.b.name)}</h1><p>لجنة فليكس${S.me.admin?'':' · للقراءة فقط'}</p></div><button data-a="building" aria-label="الإعدادات"><svg viewBox="0 0 24 24"><path fill-rule="evenodd" d="m10 2-.5 2.6-1.8.8-2.2-1.5-2.8 2.8 1.5 2.2-.8 1.8L1 11v3l2.400.5.8 1.8-1.500 2.200 2.800 2.800 2.200-1.500 1.800.8L10 23h4l.5-2.400 1.800-.8 2.200 1.500 2.800-2.800-1.500-2.200.8-1.800L23 14v-3l-2.400-.5-.8-1.800 1.500-2.200-2.800-2.800-2.200 1.500-1.800-.8L14 2zm2 6.500a4 4 0 1 1 0 8 4 4 0 0 1 0-8z"/></svg></button></div>`;
  const stats=`<div class="stats">${[['M4 7c0-4 16-4 16 0s-16 4-16 0zM4 7v10c0 4 16 4 16 0V7M4 12c0 4 16 4 16 0',sh(bal(M)),cur?'الرصيد الآن':'الرصيد بآخره'],['M4 12.500l5 5L20 6.500',paid+' من '+there(M).length,'دفع الشهر'],['M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6',sh(sum(ex)),'مصاريف الشهر']].map(x=>`<div><svg viewBox="0 0 24 24"><path d="${x[0]}"/></svg><span>${x[2]}</span><b>${x[1]}</b></div>`).join('')}</div>`;
  root.innerHTML=(tab==='home'?`<header class="hero"><img src="${S.b.photo?'photo/building?'+S.b.photo:'static/building.webp'}" alt="">${bar}</header><div class="w over">${stats}${nav}</div>`:`<header class="hero flat">${bar}${tab==='exp'?`<div class="w">${nav}</div>`:''}</header>`)
  +`<main class="w page">${{home,exp:()=>expenses(ex),rep,com}[tab]()}</main>${$('#foot').innerHTML}
  <nav class="tabs"><div>${TABS.map(t=>`<button data-a="tab" data-v="${t[0]}" aria-current="${t[0]===tab}"><svg viewBox="0 0 24 24"><path d="${t[2]}"/></svg>${t[1]}</button>`).join('')}</div></nav>`}
function building(){
  const all=there(M),fl=[...new Set(all.map(a=>a.f))].sort((a,b)=>a-b);
  return`<div class="floors">${fl.map(f=>{const x=all.filter(a=>a.f===f);return`<div class="floor"><div class="fn"><svg viewBox="0 0 24 24"><path d="M3 21h18M5 21V9h4V4h6v5h4v12M9 9v12M15 9v12M12 7.500v.1M12 11.500v.1M12 15.500v.1"/></svg>${ORD[f]?'الطابق '+ORD[f]:'الطابق '+f}</div><div class="fs" style="grid-template-columns:repeat(${Math.min(x.length,3)},minmax(0,1fr))">${x.map(a=>{const[k,t]=state(a,M);return`<button class="apt ${k}" data-a="flat" data-v="${a.id}"><b>${esc(who(a))}</b>${a.name?`<small>شقة ${esc(a.n)}</small>`:''}<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="11"/>${IC[k]}</svg><i>${t}</i>${k==='late'&&paidIn(a,M)?`<small>دفع ${num(paidIn(a,M))}</small>`:''}</button>`}).join('')}</div></div>`}).join('')}</div>`}
const paidIn=(a,m)=>sum(inM(paysOf(a),m));
const alerts=()=>{const w=queue().filter(a=>!S.sent[a.id]).length,r=S.posts.filter(p=>p.kind==='repair'&&!p.done).length,o=[];
  if(w&&S.me.admin)o.push(['queue','تذكير شهر '+mS(NOW())+' جاهز',w===1?'رسالة واحدة تنتظر الإرسال':w+' رسائل تنتظر الإرسال']);
  if(r)o.push(['repairs','طلبات صيانة مفتوحة',r===1?'طلب واحد بانتظار الإصلاح':r+' بانتظار الإصلاح']);
  if(!S.sub.open||S.sub.days<=3)o.push(['building','اشتراك البرنامج',sub()]);return o};
function bellSheet(){const l=alerts();open('التنبيهات',`<div class="g">${l.map(x=>line(...x)).join('')||'<p class="note ok">لا يوجد شيء ينتظرك.</p>'}</div>`)}
const flats=n=>n===1?'شقة واحدة':n===2?'شقتان':n<11?n+' شقق':n+' شقة';
const line=(a,t,d,x='')=>`<button class="line" data-a="${a}"><span><b>${t}</b><small>${d}</small></span>${x}<i aria-hidden="true">‹</i></button>`;
function home(){
  const q=queue(),wait=q.filter(a=>!S.sent[a.id]),ow=q;
  const soon=!S.sub.open||S.sub.days<=3; // قبل النهاية بقليل يظهر فوق، وإلا فتحت
  return(soon?subNote():'')+instCard()+(S.me.admin&&wait.length?`<div class="soft">${line('queue','تذكير شهر '+mS(NOW())+' جاهز',wait.length===1?'رسالة واحدة تنتظر الإرسال':wait.length+' رسائل تنتظر الإرسال')}</div>`:'')+building()+`${ow.length?line('debts','المطلوب من السكان',flats(ow.length),`<span class="num bad">${sh(ow.reduce((t,a)=>t+owes(a),0))}</span>`):'<p class="note ok">كل الشقق مسدّدة.</p>'}`+(soon?'':subNote())}
function expenses(ex){
  const cs=S.cats.map(c=>({c,amt:sum(ex.filter(e=>e.cat===c))})).filter(x=>x.amt).sort((a,b)=>b.amt-a.amt);
  return`<div class="row"><h2>مصاريف ${mName(M)}</h2>${ad('<button class="btn sm" data-a="exp">مصروف جديد</button>')}</div><div>${cs.map(x=>`<div class="bar"><span>${x.c}</span><i style="width:${x.amt/cs[0].amt*100}%"></i><span class="num">${sh(x.amt)}</span></div>`).join('')}</div>
  <div>${ex.map(e=>`<div class="item"><div><b>${esc(e.t||e.cat)}</b><div class="dim">${e.cat} · ${dS(e.d)}</div></div>${e.photo?`<button class="th" data-a="pic" data-v="expenses/${e.id}" aria-label="صورة الفاتورة"><img loading="lazy" src="photo/expenses/${e.id}" alt=""></button>`:''}<span class="num">${sh(e.amt)}</span>${ad(`<button class="btn s sm" data-a="exp" data-v="${e.id}">تعديل</button>`)}</div>`).join('')||'<p class="note">لا توجد مصاريف في هذا الشهر.</p>'}</div>`}
function rep(){const d=sheetData(),ms=[];for(let m=NOW();m>=S.b.start;m=addM(m,-1))ms.push(m);
  const box=(t,v,c='')=>`<div class="box ${c}"><span>${t}</span><b>${v}</b></div>`,blist=(t,v,l)=>`<div class="box list"><div><span>${t}</span><b>${v}</b></div>${l.map(x=>`<div class="sub"><span>${esc(x[0])}</span><span class="num">${sh(x[1])}</span></div>`).join('')||'<div class="sub"><span>لا توجد مصاريف</span></div>'}</div>`;
  return`<div class="center"><h2>${esc(S.b.name)}</h2><p>كشف شهر ${mName(M)}</p></div><label>تغيير الشهر<select id="msel">${ms.map(m=>`<option value="${m}" ${m===M?'selected':''}>${mName(m)}${m===NOW()?' (هذا الشهر)':''}</option>`).join('')}</select></label>
  ${box('الرصيد من قبل',sh(d.before))}${d.incomes.length?blist('الدخل',sh(d.income),d.incomes):box('دخل من الاشتراكات',sh(d.income))}${blist('المصاريف',sh(d.spent),d.items)}
  ${box(d.endText,sh(d.end),'main')}${box(d.paidText,d.paid)}${names&&d.late?`<div class="box list"><div><span>لم يدفع بعد</span></div><div class="sub"><span>${esc(d.late)}</span></div></div>`:''}
  <label class="chk"><input type="checkbox" id="nm" ${names?'checked':''}>اذكر من لم يدفع بالاسم</label><button class="btn wa" data-a="image">إرسال الكشف كصورة</button><a class="btn s" target="_blank" rel="noopener" href="${esc(wa('',report()))}">إرسال نص عبر واتساب</a><button class="btn s" data-a="copy">نسخ النص</button>`}
function sheetData(){const ps=inM(S.pays,M),ex=inM(S.exps,M),la=S.flats.filter(a=>left(a,M)>0),cur=M===NOW();
  return{before:bal(addM(M,-1)),income:sum(ps),incomes:inc(ps),spent:sum(ex),items:ex.map(e=>[e.cat+(e.t?' ('+e.t+')':''),e.amt]),end:bal(M),endText:cur?'الرصيد الآن':'الرصيد في آخر الشهر',
    paidText:cur?'دفع هذا الشهر حتى الآن':'دفع عن هذا الشهر',paid:there(M).length-la.length+' من '+there(M).length,late:la.map(a=>who(a)+(a.name?' (شقة '+a.n+')':'')).join('، ')}}
/* الكشف كصورة: يُرسم على الهاتف نفسه */
async function drawImage(){const d=sheetData(),W=1080,P=56,c=document.createElement('canvas'),x=c.getContext('2d'),font=(s,w=700)=>x.font=`${w} ${s}px Tajawal,Tahoma,sans-serif`;
  try{await Promise.all([500,700,800].map(w=>document.fonts.load(w+' 40px Tajawal','كشف 1')))}catch(e){}
  const wrap=(t,w)=>{const o=[];let l='';for(const k of t.split(' ')){if(l&&x.measureText(l+' '+k).width>w){o.push(l);l=k}else l=l?l+' '+k:k}return[...o,l]};
  font(36,500);const lay=a=>{const r=[];for(const[t,v]of a)wrap(t,W-P*2-300).forEach((l,i)=>r.push([l,i||v===null?'':sh(v)]));return r},rows=lay(d.items.length?d.items:[['لا توجد مصاريف',null]]),irows=lay(d.incomes),hOf=r=>116+r.length*54+18;
  const late=names&&d.late?wrap(d.late,W-P*2-70):[],B=122,G=20,exH=hOf(rows),inH=irows.length?hOf(irows):B,lateH=late.length?100+late.length*54+18:0;
  c.width=W;c.height=270+3*(B+G)+inH+G+exH+G+(lateH?lateH+G:0)+110;
  const T=(t,X,Y,a='right',col='#0f1b3d',dir='rtl')=>{x.direction=dir;x.textAlign=a;x.fillStyle=col;x.fillText(t,X,Y)};
  const R=(Y,h,fill,edge)=>{x.beginPath();x.roundRect(P,Y,W-P*2,h,26);x.fillStyle=fill;x.fill();if(edge){x.lineWidth=4;x.strokeStyle=edge;x.stroke()}};
  x.fillStyle='#fff';x.fillRect(0,0,W,c.height);x.fillStyle='#0f1b3d';x.fillRect(0,0,W,220);x.fillStyle='#ffcf5c';x.fillRect(0,220,W,10);
  let fs=64;do font(fs,800);while(x.measureText(S.b.name).width>W-P*2&&--fs>34);T(S.b.name,W/2,104,'center','#fff');font(44,500);T('كشف شهر '+mName(M),W/2,172,'center','#ffcf5c');
  let y=270;const one=(t,v,main)=>{R(y,B,main?'#0f1b3d':'#fff','#0f1b3d');const k=main?'#fff':'#0f1b3d';font(40);T(t,W-P-36,y+75,'right',k);font(main?56:48,800);T(v,P+36,y+79,'left',main?'#ffcf5c':k);y+=B+G};
  one('الرصيد من قبل',sh(d.before));const many=(t,v,l,h)=>{R(y,h,'#fff','#0f1b3d');font(40);T(t,W-P-36,y+72);font(48,800);T(v,P+36,y+76,'left');x.fillStyle='#d3cbb9';x.fillRect(P+36,y+100,W-P*2-72,2);font(36,500);l.forEach((k,i)=>{T(k[0],W-P-36,y+150+i*54,'right','#47506a');T(k[1],P+36,y+150+i*54,'left','#47506a')});y+=h+G};
  irows.length?many('الدخل',sh(d.income),irows,inH):one('دخل من الاشتراكات',sh(d.income));many('المصاريف',sh(d.spent),rows,exH);
  one(d.endText,sh(d.end),1);one(d.paidText,d.paid);
  if(lateH){R(y,lateH,'#fde9e7','#a81e17');font(40);T('لم يدفع بعد',W-P-36,y+68,'right','#a81e17');font(36,500);late.forEach((l,i)=>T(l,W-P-36,y+130+i*54));y+=lateH+G}
  font(30,500);T('لجنة فليكس · rtstudio.store',W/2,y+50,'center','#47506a');
  return new Promise(k=>c.toBlob(k,'image/png'))}
function com(){
  const n=S.posts.filter(p=>p.kind==='notice'),r=S.posts.filter(p=>p.kind==='repair').sort((a,b)=>a.done-b.done);
  return`<div class="row"><h2>إعلانات للسكان</h2>${ad('<button class="btn sm" data-a="post" data-v="notice">إعلان جديد</button>')}</div><div>${n.map(p=>`<div class="item" style="flex-wrap:wrap"><div style="flex-basis:100%">${esc(p.t)}<div class="dim">${dS(p.d)}</div></div><div class="acts"><a class="btn s sm" target="_blank" rel="noopener" href="${esc(wa('',`*إعلان من لجنة ${S.b.name}*\n\n${p.t}`))}">إرسال</a>${ad(`<button class="btn red sm" data-a="delpost" data-v="${p.id}">حذف</button>`)}</div></div>`).join('')||'<p class="dim">لا توجد إعلانات.</p>'}</div>
  <div class="row"><h2>طلبات الصيانة</h2>${ad('<button class="btn sm" data-a="post" data-v="repair">طلب جديد</button>')}</div><div>${r.map(p=>`<div class="item" style="flex-wrap:wrap"><div style="flex-basis:100%"><b>${esc(p.t)}</b><div class="dim">${p.who?esc(p.who)+' · ':''}${dS(p.d)} · ${p.done?'<b class="ok">تم الإصلاح ✓</b>':'<b class="bad">بانتظار الإصلاح</b>'}</div></div>${ad(`<div class="acts"><button class="btn s sm" data-a="done" data-v="${p.id}">${p.done?'إعادة فتح':'تم الإصلاح'}</button><button class="btn red sm" data-a="delpost" data-v="${p.id}">حذف</button></div>`)}</div>`).join('')||'<p class="dim">لا توجد طلبات.</p>'}</div>
  <div class="g">${line('users','حسابات اللجنة',S.users.length===1?'حساب واحد':S.users.length===2?'حسابان':S.users.length+' حسابات')}${line('building','العمارة والإعدادات',sub())}</div>`}
function usersSheet(){const me=S.me.admin,v=S.users.filter(u=>u.role==='viewer');open('حسابات اللجنة',`<div>${S.users.map(u=>`<div class="item" style="flex-wrap:wrap"><div style="flex-basis:100%"><b>${esc(u.name)}${u.id===S.me.id?' (أنت)':''}</b><div class="dim"><bdi dir="ltr">0${u.phone}</bdi> · ${u.role==='admin'?'مسؤول، يسجّل ويعدّل':'للقراءة فقط'}</div></div>${me&&u.role==='viewer'?`<div class="acts"><button class="btn s sm" data-a="newpw" data-v="${u.id}">كلمة مرور جديدة</button><button class="btn red sm" data-a="deluser" data-v="${u.id}">حذف</button></div>`:''}</div>`).join('')}</div>${me&&v.length<2?'<button class="btn s" data-a="adduser">إضافة حساب للقراءة فقط</button>':''}`)}
function buildingSheet(){open('العمارة والإعدادات',`<p>${flats(S.flats.length)} · الاشتراك ${say(feeAt(NOW()))} في الشهر</p><p>${sub()}</p><div class="g">${ad('<button class="btn s" data-a="pic1">صورة العمارة</button>')}${ad('<a class="btn" href="subscription">اشتراك البرنامج</a>')}${ad('<button class="btn s" data-a="set">تعديل بيانات العمارة</button>')}${Install.on()?'':'<button class="btn s" data-a="install">تحميل البرنامج على الهاتف</button>'}<button class="btn s" data-a="log">سجل التعديلات</button><button class="btn s" data-a="pw">تغيير كلمة المرور</button><button class="btn red" data-a="logout">تسجيل الخروج</button></div>`)}
const perF=(n,o=[])=>Array.from({length:n},(_,i)=>`<label>طابق ${i+1}<input id="p${i}" name="p${i}" value="${esc(o[i]??3)}" inputmode="numeric" autocomplete="off"></label>`).join('');
function drawSetup(){
  root.innerHTML=`<header class="top"><div class="w"><h1>لجنة فليكس <bdi>LajnaFlex</bdi></h1><p>${esc(S.b.name)}</p></div></header><main class="w page">${S.me.admin?`<form data-f="setup" class="card"><h2>تجهيز العمارة</h2><p class="dim">مرة واحدة فقط. الأسماء والأرقام تضيفها بعدها من كل شقة.</p>${fld('عدد الطوابق','fl','5',I+' required')}<div><b>عدد الشقق في كل طابق</b><div class="mos" id="per" style="margin-top:8px">${perF(5)}</div></div><p class="note" id="tot">المجموع: 15 شقة</p>${fld('الاشتراك الشهري لكل شقة، بالشيقل','fee','',N+' required')}${fld('رصيد الصندوق الآن','open','0',N)}<button class="btn">ابدأ</button></form>`:'<p class="note">العمارة غير مجهّزة بعد.</p>'}<button class="btn s" data-a="logout">تسجيل الخروج</button></main>${$('#foot').innerHTML}`}

/* ---------- النوافذ ---------- */
const N='inputmode="decimal"',I='inputmode="numeric"';
const fld=(l,i,v,x='',h='')=>`<label>${l}<input id="${i}" name="${i}" value="${esc(v)}" autocomplete="off" ${x}>${h}</label>`,HINT='<small class="hint">اكتبه كما تحفظه، مثل 0599123456. الصفر لا يؤثر.</small>';
const seg=(v,l='مقدمة رقم واتساب')=>`<fieldset class="seg"><legend>${l}</legend>${[['970','فلسطين'],['972','الداخل']].map(x=>`<label><input type="radio" name="cc" value="${x[0]}" ${x[0]===v?'checked':''}><span>${x[1]} <bdi dir="ltr">+${x[0]}</bdi></span></label>`).join('')}</fieldset>`;
const file=(l)=>`<label>${l}<input type="file" id="file" accept="image/*"></label><div id="pv"></div>`;
function open(t,h){const k=$('#toast');document.body.append(k);dlg.innerHTML=`<div class="g"><div class="row" style="flex-wrap:nowrap"><h2>${t}</h2><button class="x" data-a="close" aria-label="إغلاق">×</button></div>${h}</div>`;if(!dlg.open)dlg.showModal();if(!k.hidden)dlg.append(k);dlg.scrollTop=0}
const since=a=>{const x=rest(a).find(x=>x[2]);return x?x[0]||'0':'9'};
/* «الأقدم»: من مضى أطول وقت على آخر دفعة له. فالاشتراك واحد للجميع، والترتيب حسب بداية الدين يطابق دائماً ترتيب المبلغ */
const lastPay=a=>paysOf(a).reduce((x,p)=>p.d>x?p.d:x,'');
let sort='big',inList=false;
function debtsSheet(){inList=true;const q=queue().sort((a,b)=>sort==='old'&&lastPay(a).localeCompare(lastPay(b))||owes(b)-owes(a));
  open('المطلوب من السكان',`<p class="sum bad">${sh(q.reduce((t,a)=>t+owes(a),0))}</p><div class="pick" role="group" aria-label="الترتيب">${[['big','الأكثر ديناً'],['old','الأقدم ديناً']].map(x=>`<button data-a="sort" data-v="${x[0]}" aria-pressed="${x[0]===sort}">${x[1]}</button>`).join('')}</div>
  <div>${q.map(a=>`<button class="per" data-a="flat" data-v="${a.id}"><span><b>${esc(who(a))}</b><small>${a.name?'شقة '+esc(a.n)+' · ':''}${sort==='old'?(lastPay(a)?'آخر دفعة '+dS(lastPay(a)):'لم يدفع منذ بدء البرنامج'):since(a)==='0'?'مبلغ سابق':'من شهر '+mS(since(a))}</small></span><strong class="num bad">${sh(owes(a))}</strong></button>`).join('')||'<p class="note ok">كل الشقق مسدّدة.</p>'}</div>`)}
const back=()=>inList?'<button class="btn s" data-a="debts">العودة إلى القائمة</button>':'';
function flatSheet(i){const a=flat(i),o=owes(a),ms=restM(a),l0=ms.find(x=>!x[0]),sv=svcs(a,NOW());
  open((a.name?esc(a.name)+' · ':'')+'شقة '+esc(a.n),`<p class="note ${o>0?'bad':'ok'}">${o>0?'المطلوب منه '+sh(o):o<0?'له رصيد مقدم '+sh(-o):'حسابه مسدّد'}${o>0&&paidIn(a,NOW())?' · دفع هذا الشهر '+sh(paidIn(a,NOW())):''}</p>${sv.length?`<p class="note">فاتورة الشهر: اشتراك ${num(feeAt(NOW()))} + ${sv.map(x=>esc(x.name)+' '+num(x.amt)).join(' + ')} = ${sh(bill(a,NOW()))}</p>`:''}
  ${ad(`<form class="g" data-f="pay" data-v="${a.id}"><div class="two">${fld('المبلغ المدفوع','amount',(o>0?o:bill(a,NOW()))/100,N+' required')}${fld('التاريخ','day',S.today,`type="date" max="${S.today}" required`)}</div>${file('صورة الوصل (اختياري)')}<button class="btn">تسجيل الدفعة</button></form>`)}
  ${o>0?ad(`<a class="btn s" target="_blank" rel="noopener" href="${esc(wa(a.tel,remind(a)))}">إرسال تذكير عبر واتساب</a>`):''}
  ${l0?`<p class="note">مبلغ سابق ${sh(l0[1])}: ${l0[2]?'باقي منه '+sh(l0[2]):'دُفع كله'}</p>`:''}<h3>الشهور</h3><div class="mos">${ms.filter(x=>x[0]&&x[1]).slice(-36).map(([m,v,l])=>{return`<div class="${l?m<NOW()?'late':'':'on'}">${mS(m)}<br><b>${!l?'دفع ✓':l<v?'باقي '+num(l):'لم يدفع'}</b></div>`}).join('')}</div>
  <h3>الدفعات</h3><div>${paysOf(a).reverse().map(p=>`<div class="item"><div><b class="num">${sh(p.amt)}</b><div class="dim">وصل ${p.no} · ${dS(p.d)}${p.photo?' · مع صورة':''}</div></div><button class="btn s sm" data-a="rec" data-v="${p.id}">الوصل</button></div>`).join('')||'<p class="dim">لا توجد دفعات مسجلة.</p>'}</div>
  ${ad(`<button class="btn s" data-a="edit" data-v="${a.id}">تعديل بيانات الشقة</button>`)}${back()}`)}
function recSheet(i){const p=S.pays.find(x=>x.id===+i),a=flat(p.flat),t=receipt(p);
  open('وصل رقم '+p.no,`${a.tel?'':ad('<p class="note bad">لا يوجد رقم واتساب لهذه الشقة. أضفه من «تعديل بيانات الشقة»، أو اختر الشخص من واتساب.</p>')}<a class="btn wa" target="_blank" rel="noopener" href="${esc(wa(a.tel,t))}">إرسال الوصل عبر واتساب</a>
  ${p.photo?`<img class="ph" src="photo/payments/${p.id}?${Date.now()}" alt="صورة الوصل">${navigator.canShare?`<button class="btn s" data-a="share" data-v="${p.id}">مشاركة الصورة نفسها</button>`:''}`:ad(`<form class="g" data-f="addpic" data-v="${p.id}">${file('إضافة صورة الوصل')}<button class="btn s">حفظ الصورة</button></form>`)}
  <div class="txt">${esc(t.replace(/\*/g,''))}</div><button class="btn s" data-a="flat" data-v="${a.id}">العودة إلى الشقة</button>${back()}${ad(`<button class="btn red" data-a="delpay" data-v="${p.id}">حذف الدفعة</button>`)}`)}
function expSheet(i){const e=S.exps.find(x=>x.id===+i)||{cat:'نظافة',amt:'',d:M===NOW()?S.today:M+'-01',t:''};cat=e.cat;
  open(i?'تعديل مصروف':'مصروف جديد',`<form class="g" data-f="exp" data-v="${i||''}"><div class="chips">${S.cats.map(c=>`<button type="button" data-a="cat" data-v="${c}" aria-pressed="${c===cat}">${c}</button>`).join('')}</div><div class="two">${fld('المبلغ','amount',e.amt?e.amt/100:'',N+' required')}${fld('التاريخ','day',e.d,`type="date" max="${S.today}" required`)}</div>${fld('التفاصيل','note',e.t,'maxlength="120" placeholder="ما العمل، ومن قام به"')}${file(e.photo?'تغيير صورة الفاتورة':'صورة الفاتورة (اختياري)')}<button class="btn">حفظ المصروف</button>${i?`<button type="button" class="btn red" data-a="delexp" data-v="${i}">حذف المصروف</button>`:''}</form>`)}
function queueSheet(){const q=queue(),w=q.filter(a=>!S.sent[a.id]);
  open('تذكير شهر '+mS(NOW()),`<p>اضغط «إرسال» فتفتح محادثة الساكن والرسالة جاهزة. أرسلها ثم ارجع إلى هنا للتالي. إذا قال واتساب إن الرقم غير موجود، غيّر المقدمة من بيانات الشقة.</p><p class="note">أُرسل ${q.length-w.length} من ${q.length}</p><div>${[...w,...q.filter(a=>S.sent[a.id])].map(a=>`<div class="item"><div><b>${esc(who(a))}</b><div class="dim">${a.name?'شقة '+esc(a.n)+' · ':''}${sh(owes(a))}${S.sent[a.id]?' · <b class="ok">أُرسل ✓</b>':''}</div></div>${a.tel?`<a class="btn ${S.sent[a.id]?'s':'wa'} sm" data-sent="${a.id}" target="_blank" rel="noopener" href="${esc(wa(a.tel,remind(a)))}">${S.sent[a.id]?'إعادة':'إرسال'}</a>`:`<button class="btn s sm" data-a="edit" data-v="${a.id}">أضف رقمه</button>`}</div>`).join('')}</div>${w[0]?`<h3>مثال على الرسالة</h3><div class="txt">${esc(remind(w[0]).replace(/\*/g,''))}</div>`:'<p class="note ok">انتهى إرسال التذكير لهذا الشهر.</p>'}`)}
const fresh=f=>open('حساب '+esc(f.name),`<p class="note ok">الحساب جاهز. كلمة المرور تظهر هنا مرة واحدة فقط.</p><div class="card"><div class="item"><span>رقم الجوال</span><b dir="ltr">${esc(f.phone)}</b></div><div class="item"><span>كلمة المرور</span><b dir="ltr">${esc(f.password)}</b></div></div><a class="btn wa" target="_blank" rel="noopener" href="${esc(f.link)}">إرسالها له عبر واتساب</a>`);

const A={
  tab:v=>{tab=v;draw();scrollTo(0,0)},m:v=>{M=addM(M,+v);draw()},close:()=>dlg.close(),flat:flatSheet,rec:recSheet,exp:expSheet,bell:bellSheet,repairs:()=>{dlg.close();A.tab('com')},queue:queueSheet,debts:debtsSheet,users:usersSheet,building:buildingSheet,sort:v=>{sort=v;debtsSheet()},
  install:async()=>{if(!await Install.ask())open('تحميل البرنامج',Install.how())},later:()=>{later=true;try{localStorage.setItem('lj-later','1')}catch(e){}draw()},
  undo:()=>{const u=undo;$('#toast').hidden=true;undo=null;u&&u()},logout:()=>$('#out').submit(),
  cat:(v,b)=>{cat=v;dlg.querySelectorAll('.chips button').forEach(x=>x.setAttribute('aria-pressed',x===b))},
  pic:v=>open('صورة الفاتورة',`<img class="ph" src="photo/${v}" alt="صورة الفاتورة">`),
  pic1:()=>open('صورة العمارة',`<p>تظهر في أعلى الصفحة الرئيسية. صوّرها بالعرض من الشارع.</p><form class="g" data-f="bphoto">${file('اختر صورة')}<button class="btn">حفظ الصورة</button></form>${S.b.photo?'<button class="btn s" data-a="nopic">العودة إلى الصورة الأصلية</button>':''}`),
  nopic:async()=>{if(await save('building/photo/delete',{},'عادت الصورة الأصلية'))dlg.close()},
  image:async()=>{const b=await drawImage();if(!b)return toast('تعذر رسم الصورة. أرسل النص.');shot=new File([b],'كشف '+M+'.png',{type:'image/png'});const u=URL.createObjectURL(b),can=navigator.canShare&&navigator.canShare({files:[shot]});
    open('كشف '+mName(M),`${can?'<button class="btn wa" data-a="send">إرسال الصورة</button><p class="dim">اختر واتساب، ثم مجموعة العمارة.</p>':''}<a class="btn ${can?'s':''}" href="${u}" download="كشف ${M}.png">حفظ الصورة</a><img class="ph shot" src="${u}" alt="صورة الكشف">`)},
  send:async()=>{try{await navigator.share({files:[shot]})}catch(e){if(e.name!=='AbortError')toast('تعذرت المشاركة. احفظ الصورة ثم أرسلها.')}},
  copy:()=>navigator.clipboard.writeText(report()).then(()=>toast('نُسخ الكشف'),()=>toast('تعذر النسخ')),
  share:async v=>{try{const b=await(await fetch('photo/payments/'+v)).blob(),f=new File([b],'receipt.jpg',{type:'image/jpeg'});if(!navigator.canShare({files:[f]}))return toast('هذا الجهاز لا يشارك الصور. أرسل الوصل بالزر الأخضر.');await navigator.share({files:[f]})}catch(e){if(e.name!=='AbortError')toast('تعذرت المشاركة. أرسل الوصل بالزر الأخضر.')}},
  delpay:async v=>{if(await save(`payments/${v}/delete`,{},'حُذفت الدفعة',()=>save(`payments/${v}/restore`,{},'عادت الدفعة')))dlg.close()},
  delexp:async v=>{if(await save(`expenses/${v}/delete`,{},'حُذف المصروف',()=>save(`expenses/${v}/restore`,{},'عاد المصروف')))dlg.close()},
  delpost:v=>ask('حذف هذا البند نهائياً؟',()=>save(`posts/${v}/delete`,{},'تم الحذف')),done:v=>save(`posts/${v}/toggle`,{}),
  post:v=>open(v==='notice'?'إعلان جديد':'طلب صيانة',`<form class="g" data-f="post" data-v="${v}">${v==='notice'?'<label>نص الإعلان<textarea id="text" name="text" maxlength="500" required></textarea></label>':fld('ما المشكلة؟','text','','maxlength="200" required')+fld('من أبلغ عنها؟','who','','maxlength="60" placeholder="شقة 7"')}<button class="btn">حفظ</button></form>`),
  edit:v=>{const a=flat(v);svc=a.svc.map(x=>({...x,amt:x.amt/100}));old={last:addM(first(a),-1),sel:new Set(Object.keys(a.pre)),fee:{}};for(const m in a.pre)old.fee[m.slice(0,4)]=a.pre[m]/100;old.y=+old.last.slice(0,4);open('بيانات شقة '+esc(a.n),`<form class="g" data-f="edit" data-v="${v}">${fld('اسم الساكن','name',a.name,'maxlength="40"')}${fld('رقم واتساب','tel',a.tel?(/^97[02]5/.test(a.tel)?'0'+a.tel.slice(3):'+'+a.tel):'','type="tel" dir="ltr" placeholder="0599000111"',HINT)}${seg(/^97[02]5/.test(a.tel)?a.tel.slice(0,3):S.b.cc)}<div><b>شهور لم تُدفع قبل البرنامج</b><div id="pre"></div></div>${fld('مبلغ آخر سابق (اختياري)','old',a.old?a.old/100:'',N,'<small class="hint">لدين ليس اشتراك شهر معيّن، مثل حصة تصليح.</small>')}<div><b>بدل خدمات شهري (اختياري)</b><small class="hint" style="display:block">رسوم زيادة على هذه الشقة وحدها، مثل إيجار مخزن.</small><div id="svc"></div></div>${fld('رقم الشقة','label',a.n,'maxlength="10" required')}<button class="btn">حفظ</button></form>${paysOf(a).length?'':`<button class="btn red" data-a="delflat" data-v="${v}">حذف الشقة</button>`}`);oldMonths();drawSvc()},
  delflat:v=>ask('حذف هذه الشقة من العمارة؟',()=>save(`flats/${v}/delete`,{},'حُذفت الشقة')),
addsvc:()=>{svc.push({name:'',amt:'',from:NOW(),to:''});drawSvc();$('#sn'+(svc.length-1)).focus()},delsvc:v=>{svc.splice(+v,1);drawSvc();oldMonths()},year:v=>{old.y=Math.max(2000,Math.min(+old.last.slice(0,4),old.y+ +v));oldMonths()},omon:v=>{old.sel.has(v)?old.sel.delete(v):old.sel.add(v);oldMonths()},step:(v,b)=>{const f=+b.dataset.f;plan[f]=Math.max(0,Math.min(12,plan[f]+ +v));floors()},floor:()=>{const n=Math.max(...Object.keys(plan))+1;if(n>40)return toast('الحد الأقصى 40 طابقاً.');plan[n]=1;floors()},
  set:()=>{plan={};for(const f of S.flats)plan[f.f]=(plan[f.f]||0)+1;for(let i=1,m=Math.max(...Object.keys(plan));i<m;i++)plan[i]??=0;open('بيانات العمارة',`<form class="g" data-f="set">${fld('اسم العمارة','name',S.b.name,'maxlength="80" required')}${fld('الاشتراك الشهري','fee',feeAt(NOW())/100,N+' required')}<p class="dim">الاشتراك الجديد يبدأ من ${mName(NOW())}، والشهور السابقة لا تتغير.</p>${fld('رصيد الصندوق قبل البرنامج','open',S.b.open/100,N)}<div><b>الطوابق والشقق</b><div id="floors"></div></div><button class="btn">حفظ</button></form>`);floors()},
  adduser:()=>open('حساب للقراءة فقط',`<form class="g" data-f="user"><p class="dim">يرى كل شيء، ولا يستطيع أن يسجّل أو يعدّل.</p>${fld('الاسم','name','','maxlength="60" required')}${fld('رقم جواله','phone','','type="tel" dir="ltr" placeholder="0599000111" required',HINT)}${seg(S.b.cc)}<button class="btn">إنشاء الحساب</button></form>`),
  newpw:v=>ask('إنشاء كلمة مرور جديدة؟ القديمة تتوقف فوراً.',async()=>{const j=await save(`users/${v}/password`,{});if(j)fresh(j.fresh)}),
  deluser:v=>ask('حذف هذا الحساب؟ لن يستطيع الدخول بعدها.',()=>save(`users/${v}/delete`,{},'حُذف الحساب')),
  pw:()=>open('تغيير كلمة المرور',`<form class="g" data-f="pw">${fld('كلمة المرور الحالية','current','','type="password" required')}${fld('الجديدة (8 خانات على الأقل)','new','','type="password" minlength="8" required')}${fld('الجديدة مرة أخرى','again','','type="password" required')}<button class="btn">تغيير</button></form>`),
  log:async()=>{try{const j=await call('log');open('سجل التعديلات',`<div>${j.log.map(l=>`<div class="item"><div>${esc(l.text)}<div class="dim">${esc(l.who)} · ${dS(l.at)} · ${l.at.slice(11,16)}</div></div></div>`).join('')||'<p class="dim">السجل فارغ.</p>'}</div>`)}catch(e){toast(e.message)}},
  yes:()=>{const f=yes;dlg.close();f&&f()}};
/* شهور قديمة غير مدفوعة: دين على الشقة فقط، ولا تدخل الصندوق إلا حين تُدفع */
let svc=[];
const opts=(from,to,v)=>{const r=[];for(let m=to;m>=from;m=addM(m,-1))r.push(`<option value="${m}" ${m===v?'selected':''}>${mName(m)}</option>`);return r.join('')};
function drawSvc(){const five=addM(NOW(),-60);$('#svc').innerHTML=svc.map((x,i)=>`<div class="sv"><label>اسم الخدمة<input data-s="${i}" data-k="name" id="sn${i}" value="${esc(x.name)}" maxlength="30" autocomplete="off" placeholder="إيجار مخزن"></label><label>الرسوم الشهرية<input data-s="${i}" data-k="amt" id="sa${i}" value="${esc(x.amt)}" autocomplete="off" ${N}></label>
  <div class="two"><label>من شهر<select data-s="${i}" data-k="from" id="sf${i}">${opts(x.from<five?x.from:five,addM(NOW(),1),x.from)}</select></label><label>حتى شهر<select data-s="${i}" data-k="to" id="st${i}"><option value="">مستمر</option>${opts(x.from,addM(NOW(),1),x.to)}</select></label></div><button type="button" class="btn red sm" data-a="delsvc" data-v="${i}">حذف الخدمة</button></div>`).join('')+(svc.length?'<small class="hint" style="display:block;margin-bottom:10px">إذا تغيّر المبلغ أو ترك الخدمة، اختر «حتى شهر» بدل الحذف، فتبقى حسابات الشهور السابقة صحيحة.</small>':'')+(svc.length<5?'<button type="button" class="btn s" data-a="addsvc">إضافة خدمة</button>':'')}
const cents=v=>Math.round((parseFloat(digits(v).replace('٫','.'))||0)*100),svcIn=m=>svc.reduce((t,x)=>x.from<=m&&(!x.to||m<=x.to)?t+cents(x.amt):t,0);
let old={};const yFee=y=>old.fee[y]??feeAt(NOW())/100,oldSum=()=>[...old.sel].reduce((t,m)=>t+cents(yFee(m.slice(0,4)))+svcIn(m),0);
const oldText=()=>old.sel.size?`${old.sel.size===1?'شهر واحد':old.sel.size===2?'شهران':old.sel.size<11?old.sel.size+' شهور':old.sel.size+' شهراً'} · المجموع ${sh(oldSum())}${[...old.sel].some(svcIn)?' مع بدل الخدمات':''}`:'لا توجد شهور مختارة';
function oldMonths(){const y=old.y;$('#pre').innerHTML=`<div class="yr"><button type="button" data-a="year" data-v="-1" aria-label="السنة السابقة">›</button><b>${y}</b><button type="button" data-a="year" data-v="1" aria-label="السنة التالية" ${y>=+old.last.slice(0,4)?'disabled':''}>‹</button></div><div class="ms">${Array.from({length:12},(_,i)=>{const m=y+'-'+p2(i+1);return`<button type="button" data-a="omon" data-v="${m}" aria-pressed="${old.sel.has(m)}" aria-label="شهر ${i+1} سنة ${y}" ${m>old.last?'disabled':''}>${i+1}</button>`}).join('')}</div>${[...old.sel].some(m=>m.startsWith(y))?fld('اشتراك الشهر في سنة '+y,'yfee',yFee(y),N):''}<p class="note" id="osum">${oldText()}</p>`}
/* الطوابق والشقق: نحذف أولاً الشقق الفارغة، ولا نحذف شقة عليها دفعات */
let plan={};
function floors(){const k=Object.keys(plan).map(Number).sort((a,b)=>b-a),t=k.reduce((x,f)=>x+plan[f],0);
  $('#floors').innerHTML=k.map(f=>`<div class="step"><span>طابق ${f}</span><button type="button" data-a="step" data-f="${f}" data-v="-1" aria-label="أنقص شقة من طابق ${f}" ${plan[f]?'':'disabled'}>−</button><b>${plan[f]}</b><button type="button" data-a="step" data-f="${f}" data-v="1" aria-label="أضف شقة إلى طابق ${f}">+</button></div>`).join('')+`<p class="note">المجموع: ${flats(t)}</p><button type="button" class="btn s" data-a="floor">إضافة طابق</button>`}
function planned(){const add={},remove=[];for(const f in plan){const now=S.flats.filter(a=>a.f===+f),d=plan[f]-now.length;if(d>0)add[f]=d;
    if(d<0){const free=now.filter(a=>!paysOf(a).length).reverse().sort((a,b)=>!!a.name-!!b.name);if(free.length<-d)return{bad:`في طابق ${f} شقق عليها دفعات، فلا تُحذف.`};remove.push(...free.slice(0,-d))}}return{add,remove}}
let shot,yes;const ask=(t,f)=>{yes=f;open('تأكيد',`<p>${t}</p><div class="two"><button class="btn red" data-a="yes">نعم</button><button class="btn s" data-a="close">إلغاء</button></div>`)};

/* الصورة تُصغّر على الهاتف قبل الإرسال */
async function shrink(f){const u=URL.createObjectURL(f);try{const im=new Image();im.src=u;await im.decode();const k=Math.min(1,1600/Math.max(im.width,im.height)),c=document.createElement('canvas');c.width=im.width*k;c.height=im.height*k;const x=c.getContext('2d');x.fillStyle='#fff';x.fillRect(0,0,c.width,c.height);x.drawImage(im,0,0,c.width,c.height);return await new Promise(r=>c.toBlob(r,'image/jpeg',.8))||f}catch(e){return f}finally{URL.revokeObjectURL(u)}}
async function pack(form,o){const d=new FormData(),f=$('input[type=file]',form)?.files[0];for(const k in o)d.append(k,o[k]);d.append('token',form.dataset.token||=crypto.randomUUID());if(f)d.append('photo',await shrink(f),'p.jpg');return d}
const F={
  setup:async d=>{const n=int(d.fl,1,40);if(await save('setup',{floors:Array.from({length:n},(_,i)=>digits(d['p'+i])),fee:d.fee,open:d.open||0},'العمارة جاهزة. اضغط على كل شقة وأضف الاسم والرقم'))scrollTo(0,0)},
  pay:async(d,v,f)=>{const j=await save('payments',await pack(f,{flat:v,amount:d.amount,day:d.day}),'حُفظت الدفعة');if(j)recSheet(j.id)},
  addpic:async(d,v,f)=>{if(!$('#file',f).files[0])return toast('اختر صورة أولاً.');const j=await save(`payments/${v}/photo`,await pack(f,{}),'حُفظت الصورة');if(j)recSheet(v)},
  exp:async(d,v,f)=>{const o={category:cat,amount:d.amount,day:d.day,note:d.note};if(v)o.id=v;if(await save('expenses',await pack(f,o),'حُفظ المصروف')){const m=d.day.slice(0,7);M=m<S.b.start?S.b.start:m;draw();dlg.close()}},
  bphoto:async(d,v,f)=>{if(!$('#file',f).files[0])return toast('اختر صورة أولاً.');if(await save('building/photo',await pack(f,{}),'حُفظت صورة العمارة')){dlg.close();A.tab('home')}},
  post:async(d,v)=>{if(await save('posts',{kind:v,text:d.text,who:d.who},'تم الحفظ'))dlg.close()},
  edit:async(d,v)=>{const pre={};for(const m of old.sel)pre[m]=digits(yFee(m.slice(0,4)));delete d.yfee;if(await save('flats/'+v,{...d,old:d.old||0,pre,svc:svc.map(x=>({...x,amt:digits(x.amt)}))},'حُفظت بيانات الشقة'))flatSheet(v)},
  set:async d=>{const c=planned();if(c.bad)return toast(c.bad);const go=()=>save('building',{name:d.name,fee:d.fee,open:d.open,add:c.add,remove:c.remove.map(a=>a.id)},'حُفظت بيانات العمارة');
    if(c.remove.length)return ask('ستُحذف: '+c.remove.map(a=>'شقة '+esc(a.n)+(a.name?' ('+esc(a.name)+')':'')).join('، ')+'. هل أنت متأكد؟',go);if(await go())dlg.close()},
  user:async d=>{const j=await save('users',d);if(j)fresh(j.fresh)},
  pw:async d=>{if(await save('password',d,'تغيّرت كلمة المرور'))dlg.close()}};

document.addEventListener('click',e=>{const s=e.target.closest('[data-sent]'),b=e.target.closest('[data-a]');
  if(s){const i=s.dataset.sent;setTimeout(async()=>{if(await save(`reminders/${i}/sent`,{}))queueSheet()},400)}
  if(b)A[b.dataset.a](b.dataset.v,b);else if(e.target===dlg)dlg.close()});
document.addEventListener('submit',e=>{const f=e.target;if(!f.dataset.f)return;e.preventDefault();F[f.dataset.f](Object.fromEntries([...new FormData(f)].filter(x=>typeof x[1]==='string')),f.dataset.v,f)});
document.addEventListener('input',e=>{const k=e.target.dataset;if(k.s){const x=svc[k.s];x[k.k]=e.target.value;if(k.k==='from'){if(x.to&&x.to<x.from)x.to='';drawSvc()}$('#osum').textContent=oldText()}if(e.target.id==='yfee'){old.fee[old.y]=e.target.value;$('#osum').textContent=oldText()}const g=$('#per');if(!g||!/^(fl|p\d+)$/.test(e.target.id))return;const v=()=>[...g.querySelectorAll('input')].map(x=>x.value);if(e.target.id==='fl'&&+digits(e.target.value)>=1)g.innerHTML=perF(int(e.target.value,1,40),v());$('#tot').textContent='المجموع: '+v().reduce((t,x)=>t+int(x,0,12),0)+' شقة'});
document.addEventListener('change',e=>{if(e.target.id==='msel'){M=e.target.value;draw()}if(e.target.id==='nm'){names=e.target.checked;draw()}
  if(e.target.id==='file'){const p=$('#pv'),f=e.target.files[0];p.innerHTML=f?`<img class="ph" src="${URL.createObjectURL(f)}" alt="الصورة المختارة" style="max-height:260px">`:''}});
dlg.addEventListener('close',()=>{inList=false;$('#toast').parentNode===dlg&&document.body.append($('#toast'))});
const load=()=>call('state').catch(e=>{if(!S)root.innerHTML=`<main class="w page"><p class="note bad">${esc(e.message)}</p><a class="btn" href="./">إعادة المحاولة</a></main>`});
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&S&&!dlg.open&&!busy)load()});
load();
}
