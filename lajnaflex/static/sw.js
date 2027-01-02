// الواجهة تفتح بسرعة حتى مع اتصال ضعيف. بيانات العمارة لا تُحفظ هنا أبداً.
const CACHE='lajnaflex-v7';
self.addEventListener('install',e=>{self.skipWaiting()});
self.addEventListener('activate',e=>e.waitUntil(Promise.all([caches.keys().then(k=>Promise.all(k.filter(x=>x.startsWith('lajnaflex-')&&x!==CACHE).map(x=>caches.delete(x)))),self.clients.claim()])));
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url),root=new URL('./',self.registration.scope).pathname;
  if(e.request.method!=='GET'||u.origin!==location.origin||!u.pathname.startsWith(root+'static/'))return;
  e.respondWith(caches.open(CACHE).then(async c=>{const hit=await c.match(e.request);if(hit)return hit;const r=await fetch(e.request);if(r.ok)c.put(e.request,r.clone());return r}));
});
