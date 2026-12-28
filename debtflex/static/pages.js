/* مشترك بين كل الصفحات: إظهار كلمة المرور، النسخ، الخروج */
document.addEventListener('click',async e=>{
  const eye=e.target.closest('[data-eye]'),copy=e.target.closest('[data-copy]');
  if(eye){const i=document.getElementById(eye.dataset.eye),on=i.type==='password';i.type=on?'text':'password';eye.textContent=on?'إخفاء':'إظهار'}
  if(copy){let ok=true;try{await navigator.clipboard.writeText(copy.dataset.copy)}catch(x){ok=false}copy.textContent=ok?'تم النسخ':'انسخه يدوياً';setTimeout(()=>copy.textContent='نسخ',2000)}
});
document.addEventListener('submit',e=>{
  const f=e.target;
  if(f.dataset.confirm&&!confirm(f.dataset.confirm))return e.preventDefault();
  if(f.dataset.sent)return e.preventDefault();
  f.dataset.sent='1';
  if('logout'in f.dataset)try{indexedDB.deleteDatabase('debtflex')}catch(x){}
  if(f.dataset.whatsapp)open(f.dataset.whatsapp,'_blank','noopener'); // ضغطة واحدة: الرسالة الجاهزة، وتسجيل البلاغ هنا
});
addEventListener('pageshow',()=>document.querySelectorAll('form[data-sent]').forEach(f=>delete f.dataset.sent));
