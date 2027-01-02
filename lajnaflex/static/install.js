/* تحميل البرنامج على شاشة الهاتف أو الكمبيوتر. يعمل في صفحة الدخول وداخل البرنامج. */
window.Install=(()=>{
  let ev=null,seen=()=>{};
  const on=()=>matchMedia('(display-mode: standalone)').matches||navigator.standalone===true;
  const ios=/iPhone|iPad|iPod/.test(navigator.userAgent)||navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1;
  const how=()=>'<ol class="how">'+(ios?['افتح هذه الصفحة في متصفح سفاري.','اضغط زر المشاركة أسفل الشاشة (مربع وسهم إلى أعلى).','اختر «إضافة إلى الشاشة الرئيسية»، ثم «إضافة».']:['افتح هذه الصفحة في متصفح كروم.','اضغط قائمة المتصفح ⋮ في الأعلى.','اختر «تثبيت التطبيق» أو «إضافة إلى الشاشة الرئيسية».']).map(x=>'<li>'+x+'</li>').join('')+'</ol><p class="dim">يظهر البرنامج بأيقونته بين تطبيقاتك، ولا يأخذ مساحة تُذكر.</p>';
  addEventListener('beforeinstallprompt',e=>{e.preventDefault();ev=e;seen()});
  addEventListener('appinstalled',()=>{ev=null;seen()});
  // true: ظهرت نافذة التثبيت من المتصفح. false: نعرض الخطوات
  async function ask(){if(!ev)return false;const e=ev;ev=null;e.prompt();await e.userChoice.catch(()=>{});seen();return true}
  if('serviceWorker'in navigator)navigator.serviceWorker.register('sw.js').catch(()=>{});
  return{on,how,ask,ready:()=>!!ev||ios,watch:f=>{seen=f}}})();
{const b=document.getElementById('inst');if(b&&!Install.on()){b.hidden=false;const run=async()=>{if(!await Install.ask()){const h=document.getElementById('insthow');h.innerHTML=Install.how();h.hidden=false;h.scrollIntoView({block:'center'})}};
  b.addEventListener('click',run);if(new URLSearchParams(location.search).has('install'))b.scrollIntoView({block:'center'})}}
