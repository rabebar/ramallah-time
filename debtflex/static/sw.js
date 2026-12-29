// الواجهة تفتح حتى مع اتصال ضعيف. بيانات الديون لا تُحفظ هنا أبداً.
const CACHE='debtflex-v2';
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil(caches.open(CACHE).then(c=>c.addAll(['./'].map(u=>new Request(u,{cache:'reload'}))).catch(()=>{})))});
self.addEventListener('activate',e=>e.waitUntil(Promise.all([caches.keys().then(k=>Promise.all(k.filter(x=>x.startsWith('debtflex-')&&x!==CACHE).map(x=>caches.delete(x)))),self.clients.claim()])));
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url),root=new URL('./',self.registration.scope).pathname;
  if(e.request.method!=='GET'||u.origin!==location.origin)return;
  const p=u.pathname.slice(root.length);
  if(p.startsWith('static/')){ // الملفات تحمل رقم الإصدار، فالنسخة المحفوظة صحيحة دائماً
    e.respondWith(caches.open(CACHE).then(async c=>{const hit=await c.match(e.request);if(hit)return hit;const r=await fetch(e.request);if(r.ok)c.put(e.request,r.clone());return r}));
  }else if(p===''){
    e.respondWith(fetch(e.request).then(r=>{if(r.ok&&!r.redirected){const copy=r.clone();caches.open(CACHE).then(c=>c.put('./',copy))}return r}).catch(async()=>(await caches.match('./'))||Response.error()));
  }
});
