const CACHE='flex-shell-v59';
self.addEventListener('install',event=>event.waitUntil(caches.open(CACHE).then(cache=>cache.addAll(['./static/app.css','./static/business.css','./static/app.js','./static/mobile.css','./static/mobile.js','./static/desktop.css','./static/desktop.js','./static/quick.css','./static/quick.js','./static/pay.css']))));
self.addEventListener('activate',event=>event.waitUntil(Promise.all([caches.keys().then(keys=>Promise.all(keys.filter(key=>key!==CACHE).map(key=>caches.delete(key)))),self.clients.claim()])));
self.addEventListener('fetch',event=>{if(event.request.method==='GET'&&new URL(event.request.url).origin===location.origin){event.respondWith(fetch(event.request).catch(()=>caches.match(event.request)))}});
self.addEventListener('notificationclick',event=>{
  event.notification.close();
  const target=new URL((event.notification.data&&event.notification.data.url)||'./deliveries',self.registration.scope).href;
  event.waitUntil(clients.matchAll({type:'window',includeUncontrolled:true}).then(list=>{
    for(const client of list){if(client.url.startsWith(self.registration.scope)&&'focus' in client){client.navigate(target);return client.focus();}}
    return clients.openWindow(target);
  }));
});
