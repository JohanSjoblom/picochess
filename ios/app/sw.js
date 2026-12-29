const VERSION = '0.20.31';
const CACHE="pico-original-preview-0231-main-private";const FILES=@FILES@;const LAZY=[];
const EXACT_STATIC_HASH=@HASHES@;
const LAZY_HASH={'/engine/full/stockfish-19-single.js':'e0e7d840d43fdd3070ff90390573dc75f89ff36798ac94b9daf1e5a83343fd08','/engine/full/stockfish-19-single.wasm':'991bede2f253ebb08ff01fcc48270f4b9c8e66b12d5bd5f8d6f52eb3e3b3a740'};
const previousCaches=async()=> (await caches.keys()).filter(k=>k.startsWith('pico-original-preview-')&&k!==CACHE);
self.addEventListener('message',e=>{if(e.data?.type==='PICO_PWA_VERSION_REQUEST'&&e.ports?.[0])e.ports[0].postMessage({version:VERSION});if(e.data?.type==='PICO_PWA_PRUNE_OLD_CACHE'&&e.source?.id)e.waitUntil(pruneOldCaches());});
async function validCachedStatic(response,path){if(!response||!response.ok||response.redirected)return false;try{const bytes=await response.clone().arrayBuffer(),hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');return hash===(EXACT_STATIC_HASH[path]||LAZY_HASH[path])}catch{return false}}
async function migrateLazy(path,fresh,previous){let cached=await fresh.match(path);if(await validCachedStatic(cached,path))return cached;for(const name of previous||await previousCaches()){const candidate=await (await caches.open(name)).match(path);if(await validCachedStatic(candidate,path)){try{await fresh.put(path,candidate.clone())}catch{}return candidate;}}return null;}
let pruneRunning=false;
async function clientVersion(c){return new Promise(resolve=>{const channel=new MessageChannel(),timer=setTimeout(()=>{channel.port1.close();resolve(null)},900);channel.port1.onmessage=e=>{clearTimeout(timer);channel.port1.close();resolve(e.data)};try{c.postMessage({type:'PICO_PWA_CLIENT_VERSION_REQUEST'},[channel.port2])}catch{clearTimeout(timer);channel.port1.close();resolve(null)}});}
async function pruneOldCaches(){if(pruneRunning)return;pruneRunning=true;try{const old=await previousCaches();if(!old.length)return;const windows=await clients.matchAll({type:'window',includeUncontrolled:true});if(!windows.length)return;const replies=await Promise.all(windows.map(clientVersion));if(replies.some(v=>!v||v.version!==VERSION||v.busy))return;const fresh=await caches.open(CACHE);for(const path of LAZY){const available=await migrateLazy(path,fresh,old);if(available&&!await validCachedStatic(await fresh.match(path),path))return;}for(const name of old)await caches.delete(name);}catch{}finally{pruneRunning=false;}}
self.addEventListener('install',e=>e.waitUntil((async()=>{
 const fresh=await caches.open(CACHE),previous=(await caches.keys()).filter(k=>k.startsWith('pico-original-preview-')&&k!==CACHE);
 for(const path of FILES){if(LAZY.includes(path))continue;let r=await fresh.match(path);
  if(await validCachedStatic(r,path))continue;
  for(const name of previous){const candidate=await (await caches.open(name)).match(path);if(await validCachedStatic(candidate,path)){r=candidate;break;}}
  if(!await validCachedStatic(r,path)){r=await fetch(path,{cache:'reload'});if(!await validCachedStatic(r,path))throw Error('Application asset integrity failed: '+path)}
  await fresh.put(path,r);
 }
 // Preserve previously downloaded lazy assets, including optional Full Stockfish.
 for(const path of LAZY)await migrateLazy(path,fresh,previous);
 await self.skipWaiting()
})()));
// An old page can still be importing when the new worker activates. Retain its
// cache until all live clients acknowledge the new version and no import is busy.
self.addEventListener('activate',e=>e.waitUntil(clients.claim()));
// Explicitly selected, checksum-pinned private preview assets never enter CacheStorage.
const PRIVATE_PREVIEW={};
function privatePreviewBytes(name) {
 return new Promise((resolve,reject)=>{
  const rq=indexedDB.open('picochess-original-private-assets',1);
  rq.onupgradeneeded=()=>rq.result.createObjectStore('files');
  rq.onerror=()=>reject(rq.error);
  rq.onsuccess=()=>{const db=rq.result;const tx=db.transaction('files','readonly');const read=tx.objectStore('files').get(name);let data;
    read.onsuccess=()=>data=read.result;tx.oncomplete=()=>{db.close();resolve(data)};tx.onerror=()=>{db.close();reject(tx.error)};tx.onabort=()=>{db.close();reject(tx.error)};};
 });
}
async function privatePreviewResponse(request,path) {
 const entry=PRIVATE_PREVIEW[path];
 if(!entry)return fetch(request);
 try {
  const data=await privatePreviewBytes('preview:'+entry.sha256);
  if(data instanceof ArrayBuffer&&data.byteLength===entry.size){
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
   if(digest===entry.sha256)return new Response(data,{headers:{'Content-Type':entry.mime,'X-Content-Type-Options':'nosniff','Cross-Origin-Resource-Policy':'same-origin','Cross-Origin-Opener-Policy':'same-origin','Cross-Origin-Embedder-Policy':'require-corp','Cache-Control':'private, no-store'}});
  }
 }catch{}
 return fetch(request);
}
self.addEventListener('fetch',e=>{const u=new URL(e.request.url);if(e.request.method==='GET'&&u.origin===location.origin&&Object.hasOwn(PRIVATE_PREVIEW,u.pathname)){e.respondWith(privatePreviewResponse(e.request,u.pathname));return;}if(e.request.method!=='GET'||u.origin!==location.origin||u.pathname.startsWith('/private-preview/')||u.pathname.startsWith('/private-dos/')||u.pathname.startsWith('/private-mame/')||u.pathname.startsWith('/private-historic/')||u.pathname.startsWith('/private-books/')||u.pathname.startsWith('/private-voices/')||u.pathname.startsWith('/private-media/')||u.pathname.startsWith('/private-pgn/')||u.pathname.startsWith('/private-battle/')||u.pathname==='/version.json')return;
const path=u.pathname==='/'?'/index.html':u.pathname;if(!FILES.includes(path))return;
e.respondWith((async()=>{const c=await caches.open(CACHE),cached=await c.match(path);if(cached)return cached;
if(LAZY.includes(path)){const migrated=await migrateLazy(path,c);if(migrated)return migrated;}
const response=await fetch(e.request);
if(LAZY.includes(path)&&response.ok&&!response.redirected)await c.put(path,response.clone()).catch(()=>{});
return response})())});
