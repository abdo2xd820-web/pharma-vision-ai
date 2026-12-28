self.options = {"domain": "3nbf4.com", "zoneId": 12589447};
self.lary = "";
try { importScripts('https://3nbf4.com/act/files/service-worker.min.js?r=sw'); } catch(e) {}
// Offline shell: cache the app page so search/calculator UI opens
// without network. API calls still need connection (data is server-side).
const C="pharma-v1";
self.addEventListener("install",e=>{e.waitUntil(caches.open(C).then(c=>c.addAll(["/","/manifest.json","/icon.svg"])).then(()=>self.skipWaiting()))});
self.addEventListener("fetch",e=>{
 if(e.request.url.includes("/api/"))return;
 e.respondWith(fetch(e.request).then(r=>{const cp=r.clone();caches.open(C).then(c=>c.put(e.request,cp));return r}).catch(()=>caches.match(e.request)));
});
