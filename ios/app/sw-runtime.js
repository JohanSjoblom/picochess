// The app may live in a folder, for example https://name.github.io/picochess/. FILES and cache keys always start at the app folder.
const BASE=new URL('./',self.location.href).pathname,appPath=p=>p.startsWith(BASE)?'/'+p.slice(BASE.length):null;
// Static hosts such as GitHub Pages cannot send these headers. Some engines need them.
const isolate=r=>{if(!r.ok||r.headers.has('Cross-Origin-Embedder-Policy'))return r;const headers=new Headers(r.headers);for(const [k,v] of [['Cross-Origin-Opener-Policy','same-origin'],['Cross-Origin-Embedder-Policy','require-corp'],['Cross-Origin-Resource-Policy','same-origin']])headers.set(k,v);return new Response(r.body,{status:r.status,statusText:r.statusText,headers});};
const cacheScope='::'+encodeURIComponent(new URL('./',self.location.href).href);
const scopedCache=CACHE+cacheScope;
// Releases before the scoped cache names delete every other 'pico-original-preview-'
// cache when their page runs its regular check, also one that is still being
// prepared. New caches therefore use a prefix those releases do not touch.
const managedCache=name=>name.startsWith('pico-ios-release-')||name.startsWith('pico-original-preview-');
const ownedCache=name=>managedCache(name)&&name.endsWith(cacheScope);
const previousCaches=async()=> (await caches.keys()).filter(k=>managedCache(k)&&k!==scopedCache&&(ownedCache(k)||!k.includes('::')));
const ownedPrevious=async()=> (await previousCaches()).filter(ownedCache);
self.addEventListener('message',e=>{if(e.data?.type===PWA_PROTOCOL+'_VERSION_REQUEST'&&e.ports?.[0])e.ports[0].postMessage({version:VERSION,cache:scopedCache});if(e.data?.type===PWA_PROTOCOL+'_PRUNE_OLD_CACHE'&&e.source?.id)e.waitUntil(pruneOldCaches());});
async function validCachedStatic(response,path){if(!response||!response.ok||response.redirected)return false;try{const bytes=await response.clone().arrayBuffer(),hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');return hash===(EXACT_STATIC_HASH[path]||LAZY_HASH[path])}catch{return false}}
async function migrateLazy(path,fresh,previous){let cached=await fresh.match(path);if(await validCachedStatic(cached,path))return cached;for(const name of previous||await previousCaches()){const candidate=await (await caches.open(name)).match(path);if(await validCachedStatic(candidate,path)){try{await fresh.put(path,candidate.clone())}catch{}return candidate;}}return null;}
let pruneRunning=false;
async function clientVersion(c){return new Promise(resolve=>{const channel=new MessageChannel(),timer=setTimeout(()=>{channel.port1.close();resolve(null)},900);channel.port1.onmessage=e=>{clearTimeout(timer);channel.port1.close();resolve(e.data)};try{c.postMessage({type:PWA_PROTOCOL+'_CLIENT_VERSION_REQUEST'},[channel.port2])}catch{clearTimeout(timer);channel.port1.close();resolve(null)}});}
async function pruneOldCaches(){if(pruneRunning)return;pruneRunning=true;try{const old=await ownedPrevious();if(!old.length)return;const windows=(await clients.matchAll({type:'window',includeUncontrolled:true})).filter(c=>c.url.startsWith(new URL('./',self.location.href).href));if(!windows.length)return;const replies=await Promise.all(windows.map(clientVersion));if(replies.some(v=>!v||v.version!==VERSION||v.busy))return;const fresh=await caches.open(scopedCache);for(const path of LAZY){const available=await migrateLazy(path,fresh,old);if(available&&!await validCachedStatic(await fresh.match(path),path))return;}for(const name of old)await caches.delete(name);await pruneHandoffMarkers();}catch{}finally{pruneRunning=false;}}
// Installation is non-destructive and leaves the old worker active until
// its clients close, or a single idle client explicitly coordinates activation.
let cachePreparation=null;
async function preparePinnedCache(){
 if(cachePreparation)return cachePreparation;
 cachePreparation=(async()=>{
  const fresh=await caches.open(scopedCache),previous=await previousCaches();
  for(const path of FILES){if(LAZY.includes(path))continue;let r=await fresh.match(path);
   if(await validCachedStatic(r,path))continue;
   for(const name of previous){const candidate=await (await caches.open(name)).match(path);if(await validCachedStatic(candidate,path)){r=candidate;break;}}
   if(!await validCachedStatic(r,path)){const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),180000);try{const fetched=await fetch(BASE+path.slice(1),{cache:'reload',signal:controller.signal});if(!fetched.ok||fetched.redirected)throw Error('Application asset request failed: '+path);const bytes=await fetched.arrayBuffer();r=new Response(bytes,{headers:fetched.headers,status:fetched.status,statusText:fetched.statusText});if(!await validCachedStatic(r,path))throw Error('Application asset integrity failed: '+path);}finally{clearTimeout(timer);}}
   await fresh.put(path,r);
  }
  for(const path of LAZY)await migrateLazy(path,fresh,previous);
 })().finally(()=>{cachePreparation=null;});
 return cachePreparation;
}
// Preserve already downloaded versioned private resources across updates. A
// new worker is not installable until every formerly complete changed asset
// has its exact successor available. Old content-addressed keys are never
// overwritten or evicted, so a failed update leaves its predecessor playable.
async function workerVersion(worker){return new Promise(resolve=>{const channel=new MessageChannel(),timer=setTimeout(()=>{channel.port1.close();resolve(null)},1500);channel.port1.onmessage=e=>{clearTimeout(timer);channel.port1.close();resolve(e.data)};try{worker.postMessage({type:PWA_PROTOCOL+'_VERSION_REQUEST'},[channel.port2])}catch{clearTimeout(timer);channel.port1.close();resolve(null)}});}
async function activeReleaseCache(previous){
 const active=self.registration.active;if(!active||!previous.length)return null;
 let version=null;for(let i=0;i<4&&!version?.version;i++)version=await workerVersion(active);
 if(version?.cache&&previous.includes(version.cache))return version.cache;
 // A legacy active worker may not report its cache. Never infer from an
 // arbitrary newest staging cache: if the predecessor is identifiable from
 // its version response, select precisely that cached version document.
 if(version?.version){for(const name of previous){try{const r=await (await caches.open(name)).match('/version.json');if(r?.ok&&(await r.json()).version===version.version)return name}catch{}}
  // Legacy caches hold no version document, but their start page names the build.
  for(const name of previous){try{const r=await (await caches.open(name)).match('/index.html');if(r?.ok&&(await r.text()).includes('name="pico-ios-build" content="'+version.version+'"'))return name}catch{}}}
 // Refuse ambiguous migration if there is more than one previously managed
 // generation available. The disconnected predecessor itself is not harmed.
 if(previous.length===1)return previous[0];
 throw Error('Cannot identify the currently installed PicoChess release; keep this release and reopen when the Home Server is available.');
}
async function validPrivate(data,entry){if(!(data instanceof ArrayBuffer)||data.byteLength!==entry.size)return false;const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');return hash===entry.sha256;}
async function savePrivateRevision(name,bytes){const db=await new Promise((ok,no)=>{const q=indexedDB.open('picochess-original-private-assets',1);q.onupgradeneeded=()=>q.result.createObjectStore('files');q.onsuccess=()=>ok(q.result);q.onerror=()=>no(q.error)});try{await new Promise((ok,no)=>{const t=db.transaction('files','readwrite');t.oncomplete=ok;t.onerror=()=>no(t.error||Error('Cannot store updated engine asset'));t.onabort=()=>no(t.error||Error('Cannot store updated engine asset'));t.objectStore('files').put(bytes,name);});}finally{db.close();}}
async function migratePinnedRevision(oldKey,newKey,old,next,path){
 if(!await validPrivate(await privatePreviewBytes(oldKey),old))return;
 if(await validPrivate(await privatePreviewBytes(newKey),next))return;
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),30000);
 try{const url=new URL(path,location.origin);if(path.startsWith('/private-preview/'))url.searchParams.set('sha256',next.sha256);const req=new Request(url,{cache:'no-store',credentials:'same-origin',signal:controller.signal});const response=await libraryFetch(req);if(!response.ok||response.redirected)throw Error('Updated downloaded asset unavailable: '+path);const bytes=await response.arrayBuffer();if(!await validPrivate(bytes,next))throw Error('Updated asset failed integrity check: '+path);await savePrivateRevision(newKey,bytes);}
 finally{clearTimeout(timer);}
}
async function hasStoredRevisionPrefix(prefix){
 let db;try{db=await new Promise((ok,no)=>{let settled=false;const q=indexedDB.open('picochess-original-private-assets',1),timer=setTimeout(()=>fail(Error('Previous downloads storage did not open')),15000);function fail(e){if(settled)return;settled=true;clearTimeout(timer);no(e);}
  q.onblocked=()=>fail(Error('Previous downloads storage is blocked'));q.onerror=()=>fail(q.error||Error('Previous downloads storage unavailable'));q.onupgradeneeded=()=>{if(settled){try{q.transaction.abort()}catch{}return;}q.result.createObjectStore('files');};q.onsuccess=()=>{if(settled){q.result.close();return;}settled=true;clearTimeout(timer);ok(q.result);};});
 return await new Promise((ok,no)=>{let present=false;const tx=db.transaction('files','readonly'),timer=setTimeout(()=>fail(Error('Previous download lookup timed out')),30000);function fail(e){clearTimeout(timer);try{tx.abort()}catch{}no(e);}tx.oncomplete=()=>{clearTimeout(timer);ok(present);};tx.onerror=()=>fail(tx.error||Error('Previous download lookup failed'));tx.onabort=()=>fail(tx.error||Error('Previous download lookup aborted'));try{const q=tx.objectStore('files').count(IDBKeyRange.bound(prefix,prefix+'\uffff'));q.onsuccess=()=>{present=q.result>0;};}catch(e){fail(e);}});
 }finally{db?.close();}
}
async function migrateDownloadedPrivate(){
 if(self.registration.active&&typeof ARTWORK_REVISIONS!=='undefined')for(const revision of ARTWORK_REVISIONS){
  await migratePinnedRevision('art:sha256:'+revision.old.sha256,'art:sha256:'+revision.next.sha256,revision.old,revision.next,revision.path);
 }

 const currentVoiceResponse=await (await caches.open(scopedCache)).match('/private-voices.json');
 if(FILES.includes('/private-voices.json')&&!currentVoiceResponse?.ok)throw Error('Current pinned voice manifest unavailable; update postponed.');
 const currentVoices=currentVoiceResponse?.ok?await currentVoiceResponse.json():{};
 if(!currentVoices||typeof currentVoices!=='object'||Array.isArray(currentVoices))throw Error('Invalid current voice download manifest; update postponed.');
 const hasPreview=Object.keys(PRIVATE_PREVIEW).length>0,hasVoices=Object.keys(currentVoices).length>0;
 if(!hasPreview&&!hasVoices||!self.registration.active)return;
 // A legacy predecessor missing its optional index is relevant only when
 // data from that index was actually downloaded. A clean/neutral-to-private
 // upgrade must not be blocked by a nonexistent old optional manifest.
 const previousPreview=hasPreview&&await hasStoredRevisionPrefix('preview:'),previousVoices=hasVoices&&await hasStoredRevisionPrefix('voice:');
 if(!previousPreview&&!previousVoices)return;
 const predecessor=await activeReleaseCache(await previousCaches());if(!predecessor)throw Error('Previous downloaded asset manifest unavailable; update postponed.');
 const cache=await caches.open(predecessor);
 if(previousPreview){const response=await cache.match('/private-preview-index.json');
  if(!response?.ok)throw Error('Previous engine download manifest unavailable; update postponed.');
  const index=await response.json();if(!index||typeof index!=='object'||Array.isArray(index))throw Error('Invalid previous engine download manifest; update postponed.');
  for(const [rel,old] of Object.entries(index)){const path='/private-preview/'+rel,next=PRIVATE_PREVIEW[path];if(!next||!old?.sha256||next.sha256===old.sha256)continue;await migratePinnedRevision('preview:'+old.sha256,'preview:'+next.sha256,old,next,path);}}
 if(previousVoices){const response=await cache.match('/private-voices.json');if(!response?.ok)throw Error('Previous voice download manifest unavailable; update postponed.');const previous=await response.json();if(!previous||typeof previous!=='object'||Array.isArray(previous))throw Error('Invalid previous voice download manifest; update postponed.');
  for(const [id,old] of Object.entries(previous)){const next=currentVoices[id];if(!next||!old?.sha256||next.sha256===old.sha256)continue;await migratePinnedRevision('voice:'+id+':'+old.sha256,'voice:'+id+':'+next.sha256,old,next,'/private-voices/'+encodeURIComponent(next.name));}}
}
// Pages of older releases do not know the waiting state: they only offer Reload
// once the new worker controls them. Their workers answer without a cache name.
// For them activate at once, as those releases always did. Reload stays manual.
// A sleeping or busy worker may answer late, so ask again before giving up.
async function takeOverFromLegacy(){
 if(!self.registration.active)return;let reply=null;
 for(let i=0;i<8&&!reply?.version;i++)reply=await workerVersion(self.registration.active);
 const names=await previousCaches(),legacy=reply?.version?!reply.cache:names.some(k=>!ownedCache(k))&&!names.some(ownedCache);
 if(legacy)await self.skipWaiting();
}
self.addEventListener('install',e=>e.waitUntil(preparePinnedCache().then(migrateDownloadedPrivate).then(takeOverFromLegacy)));

// For a manual update, only an idle single window may hand off. Remember its
// previous cache for residual subrequests until the navigation is complete.
const handoffCaches=new Map(),handoffLookups=new Map();
const handoffMarkerPrefix=new URL('./.pico-handoff/',self.location.href).href;
const handoffMarker=id=>handoffMarkerPrefix+encodeURIComponent(id);
async function fingerprint(bytes){return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');}
async function rememberHandoff(id,prior){
 const priorCache=await caches.open(prior),index=await priorCache.match('/private-preview-index.json');
 const info={cache:prior,indexHash:index?.ok?await fingerprint(await index.arrayBuffer()):null};
 // The waiting worker can be terminated/restarted between skipWaiting and
 // the old document's reload. Persist the exact predecessor marker before
 // claiming it, not just a volatile JavaScript map.
 await (await caches.open(scopedCache)).put(handoffMarker(id),new Response(JSON.stringify(info),{headers:{'Content-Type':'application/json'}}));handoffCaches.set(id,info);
}
async function previousForClient(id){
 if(!id)return null;if(handoffCaches.has(id))return handoffCaches.get(id);if(handoffLookups.has(id))return handoffLookups.get(id);
 const task=(async()=>{const r=await (await caches.open(scopedCache)).match(handoffMarker(id));if(!r){handoffCaches.set(id,null);return null;}const info=await r.json();if(!info||!ownedCache(info.cache)||info.cache===scopedCache||!((typeof info.indexHash==='string'&&/^[a-f0-9]{64}$/.test(info.indexHash))||info.indexHash===null))throw Error('Invalid previous release marker');handoffCaches.set(id,info);return info;})().finally(()=>handoffLookups.delete(id));handoffLookups.set(id,task);return task;
}
async function clearHandoff(id){if(!id)return;handoffCaches.set(id,null);await (await caches.open(scopedCache)).delete(handoffMarker(id));}
async function pruneHandoffMarkers(){const cache=await caches.open(scopedCache);for(const request of await cache.keys())if(request.url.startsWith(handoffMarkerPrefix))await cache.delete(request);handoffCaches.clear();}
async function previousPrivateEntry(info,path){if(!info.indexHash)throw Error('Previous private asset manifest unavailable');const r=await (await caches.open(info.cache)).match('/private-preview-index.json');if(!r?.ok)throw Error('Previous private asset manifest unavailable');const bytes=await r.arrayBuffer();if(await fingerprint(bytes)!==info.indexHash)throw Error('Previous private asset manifest integrity failed');const index=JSON.parse(new TextDecoder().decode(bytes));return index[path.slice('/private-preview/'.length)]||null;}
const reloadRequired=()=>new Response('Reload PicoChess to finish updating; the previous asset version is unavailable.',{status:503,headers:{'Content-Type':'text/plain','Cache-Control':'no-store'}});

self.addEventListener('message',e=>{
 const m=e.data||{},reply=result=>e.ports?.[0]?.postMessage(result);
 if(m.type===PWA_PROTOCOL+'_ACTIVATE_IDLE'&&e.source?.id){
  e.waitUntil((async()=>{
   try{
    const windows=(await clients.matchAll({type:'window',includeUncontrolled:true})).filter(c=>c.url.startsWith(new URL('./',self.location.href).href));
    const source=windows.find(c=>c.id===e.source.id);
    if(windows.length!==1||!source){reply({ok:false,reason:'Close other PicoChess windows and reopen.'});return;}
    const report=await clientVersion(source);
    if(!report||report.busy||!report.activationReady||report.version!==m.from){reply({ok:false,reason:'Finish the current operation before updating.'});return;}
    // A previous scoped cache must be identifiable. Old releases activate
    // naturally after closing all clients; they don't send this protocol.
    const prior=(await ownedPrevious()).find(k=>k===m.fromCache);
    if(!prior){reply({ok:false,reason:'Close PicoChess and reopen to complete the update.'});return;}
    await rememberHandoff(source.id,prior);
    reply({ok:true});await self.skipWaiting();
   }catch{reply({ok:false,reason:'Update activation unavailable; close and reopen PicoChess.'});}
  })());
 }
 if(m.type===PWA_PROTOCOL+'_REPAIR_PINNED'&&e.source?.id){
  e.waitUntil(preparePinnedCache().then(()=>reply({ok:true,version:VERSION}),err=>reply({ok:false,reason:String(err?.message||err)})));
 }
});
self.addEventListener('activate',e=>e.waitUntil(clients.claim()));
// Explicitly selected, checksum-pinned private preview assets never enter CacheStorage.

function privatePreviewBytes(name) {
 return new Promise((resolve,reject)=>{
  const rq=indexedDB.open('picochess-original-private-assets',1);
  rq.onupgradeneeded=()=>rq.result.createObjectStore('files');
  rq.onerror=()=>reject(rq.error);
  rq.onsuccess=()=>{const db=rq.result;const tx=db.transaction('files','readonly');const read=tx.objectStore('files').get(name);let data;
    read.onsuccess=()=>data=read.result;tx.oncomplete=()=>{db.close();resolve(data)};tx.onerror=()=>{db.close();reject(tx.error)};tx.onabort=()=>{db.close();reject(tx.error)};};
 });
}
// Files loaded on this device win over the ones from the home server.
const OWN_TYPES={js:'text/javascript',mjs:'text/javascript',wasm:'application/wasm',json:'application/json',html:'text/html',css:'text/css',svg:'image/svg+xml',png:'image/png',jpg:'image/jpeg',webp:'image/webp',txt:'text/plain'};
const isolated=type=>({'Content-Type':type,'X-Content-Type-Options':'nosniff','Cross-Origin-Resource-Policy':'same-origin','Cross-Origin-Opener-Policy':'same-origin','Cross-Origin-Embedder-Policy':'require-corp','Cache-Control':'private, no-store'});
// Packs may come from another home server than the app itself (start page or config.js).
async function libraryFetch(request){
 let c=null;try{c=await privatePreviewBytes('config:library')}catch{}
 const controller=new AbortController(),abort=()=>controller.abort(),timer=setTimeout(abort,8000);
 if(request.signal?.aborted)abort();else request.signal?.addEventListener('abort',abort,{once:true});
 try{
  if(!c?.url||c.url===location.origin)return await fetch(new Request(request,{signal:controller.signal}));
  const u=new URL(request.url),headers=new Headers();for(const k of ['Authorization','Content-Type'])if(request.headers.has(k))headers.set(k,request.headers.get(k));
  if(!headers.has('Authorization')&&c.key)headers.set('Authorization','Bearer '+c.key);
  const r=await fetch(c.url+(LIBRARY.test(u.pathname)?u.pathname:appPath(u.pathname))+u.search,{method:request.method,headers,mode:'cors',credentials:'omit',cache:'no-store',signal:controller.signal,...(request.method==='POST'?{body:await request.arrayBuffer()}:{})});
  const out=new Headers(isolated(r.headers.get('Content-Type')||'application/octet-stream'));if(r.headers.has('Content-Length')&&!r.headers.has('Content-Encoding'))out.set('Content-Length',r.headers.get('Content-Length'));
  return new Response(r.status===204?null:r.body,{status:r.status,headers:out});
 }finally{clearTimeout(timer);}
}
function privateRevisionResponse(bytes,entry){return new Response(bytes,{headers:isolated(entry.mime||'application/octet-stream')});}
async function pinnedPrivateNetwork(request,path,entry){
 // The old controlled client and the newly activated client may request the
 // same relative path concurrently. Address network content by the exact
 // hash pinned to this service worker, never by the mutable current URL alone.
 const url=new URL(request.url);url.searchParams.set('sha256',entry.sha256);
 const controller=new AbortController(),abort=()=>controller.abort(),timer=setTimeout(abort,120000);
 if(request.signal?.aborted)abort();else request.signal?.addEventListener('abort',abort,{once:true});
 try{const req=new Request(url,{method:'GET',headers:request.headers,credentials:'same-origin',cache:'no-store',signal:controller.signal}),response=await libraryFetch(req);
  if(!response.ok||response.redirected)return new Response('Requested private asset revision unavailable ('+response.status+').',{status:response.status>=400?response.status:502,headers:isolated('text/plain')});
  const bytes=await response.arrayBuffer();if(!await validPrivate(bytes,entry))return new Response('Requested private asset does not match the hash pinned to this installed release.',{status:502,headers:isolated('text/plain')});
  return privateRevisionResponse(bytes,entry);
 }catch(e){return new Response('Requested private asset revision unavailable: '+String(e?.message||e),{status:503,headers:isolated('text/plain')});}
 finally{clearTimeout(timer);request.signal?.removeEventListener('abort',abort);}
}
async function privatePreviewResponse(request,path,previous=null) {
 try{const own=await privatePreviewBytes('own:'+path);if(own instanceof ArrayBuffer)return new Response(own,{headers:isolated(OWN_TYPES[path.split('.').pop().toLowerCase()]||'application/octet-stream')});}catch{}
 let entry;try{entry=previous?await previousPrivateEntry(previous,path):PRIVATE_PREVIEW[path];}catch{return reloadRequired();}
 if(!entry)return previous?reloadRequired():libraryFetch(request);
 try{const data=await privatePreviewBytes('preview:'+entry.sha256);if(await validPrivate(data,entry))return privateRevisionResponse(data,entry);}catch{}
 return pinnedPrivateNetwork(request,path,entry);
}
const LIBRARY=/^\/private-(?:preview|dos|mame|historic|books|voices|media|pgn|battle|library)\//;
self.addEventListener('fetch',e=>{const u=new URL(e.request.url);if(u.origin!==location.origin)return;
// Scripts ask for /private-…, files loaded relative to the page for <folder>/private-…
const own=LIBRARY.test(u.pathname)||u.pathname.startsWith('/static/')?u.pathname:appPath(u.pathname);if(!own||own==='/version.json')return;
if(LIBRARY.test(own)){if(e.request.method==='GET'&&own.startsWith('/private-preview/'))e.respondWith((async()=>{try{return await privatePreviewResponse(e.request,own,await previousForClient(e.clientId));}catch{return reloadRequired();}})());else if(e.request.method==='GET'||e.request.method==='POST')e.respondWith(libraryFetch(e.request));return;}
if(e.request.method!=='GET')return;
// The destructive cleanup check needs actual current-server proof, not an app-cache snapshot. Ordinary catalog loading remains offline-capable.
if(u.search==='?pico-cleanup-proof=1'&&['/private-preview-index.json','/engine-catalog.json'].includes(own))return;
const path=own==='/'?'/index.html':own;
e.respondWith((async()=>{
 let previous=null;try{if(e.request.mode==='navigate')await clearHandoff(e.resultingClientId||e.clientId);else previous=await previousForClient(e.clientId);}catch{return reloadRequired();}
 if(previous){const old=await (await caches.open(previous.cache)).match(path);return old?isolate(old):reloadRequired();}
 if(!FILES.includes(path))return fetch(e.request);
 const c=await caches.open(scopedCache),cached=await c.match(path);if(cached)return isolate(cached);
if(LAZY.includes(path)){const migrated=await migrateLazy(path,c);if(migrated)return isolate(migrated);}
const response=await fetch(BASE+path.slice(1));
if(!await validCachedStatic(response,path))throw Error('Application asset integrity failed: '+path);
await c.put(path,response.clone()).catch(()=>{});
return isolate(response)})())});
