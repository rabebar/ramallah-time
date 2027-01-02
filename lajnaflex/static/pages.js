document.addEventListener('change',e=>{const ids=e.target.dataset.eye;if(ids)for(const i of ids.split(' '))document.getElementById(i).type=e.target.checked?'text':'password'});
document.addEventListener('click',async e=>{const c=e.target.closest('[data-copy]');if(!c)return;let ok=true;try{await navigator.clipboard.writeText(c.dataset.copy)}catch(x){ok=false}c.textContent=ok?'تم النسخ':'انسخه يدوياً';setTimeout(()=>c.textContent='نسخ',2000)});
document.addEventListener('submit',e=>{const f=e.target;if(f.dataset.confirm&&!confirm(f.dataset.confirm)||f.dataset.sent)return e.preventDefault();f.dataset.sent='1';
  if(f.dataset.whatsapp)open(f.dataset.whatsapp,'_blank','noopener')}); // ضغطة واحدة: الرسالة الجاهزة، وتسجيل البلاغ هنا
addEventListener('pageshow',()=>document.querySelectorAll('form[data-sent]').forEach(f=>delete f.dataset.sent));
