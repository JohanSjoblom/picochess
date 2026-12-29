/* Private PGN/commentary and Battle effect bytes, explicitly prepared in IndexedDB.
 * These routes never enter public CacheStorage. No automatic persistent import. */
(function(scope){'use strict';
 const MANIFEST='media:manifest:v1', MAX_FILE=128*1024*1024, MAX_TOTAL=512*1024*1024;
 const ROUTES={pgn_games:'/private-pgn/games/',pgn_audio:'/private-pgn/audio/',pgn_indexes:'/private-pgn/indexes/',battle:'/private-battle/samples/'};
 const MIMES={pgn_games:'application/x-chess-pgn',pgn_audio:'audio/mpeg',pgn_indexes:'application/json',battle:'audio/wav'};
 let memoryManifest=null,requestManifest=null;
 function db(){return new Promise((ok,no)=>{const r=indexedDB.open('picochess-original-private-assets',1);r.onupgradeneeded=()=>r.result.createObjectStore('files');r.onsuccess=()=>ok(r.result);r.onerror=()=>no(r.error);});}
 async function store(name,value){const d=await db();try{return await new Promise((ok,no)=>{const t=d.transaction('files',value===undefined?'readonly':'readwrite'),s=t.objectStore('files'),r=value===undefined?s.get(name):s.put(value,name);let result;r.onsuccess=()=>result=r.result;t.oncomplete=()=>ok(result);t.onerror=()=>no(t.error);t.onabort=()=>no(t.error||Error('Local storage transaction aborted'));});}finally{d.close();}}
 function validName(group,name){return Object.hasOwn(ROUTES,group)&&typeof name==='string'&&/^[A-Za-z0-9_.-]{1,140}$/.test(name)&&!name.startsWith('.')&&((group==='pgn_games'&&name.endsWith('.pgn'))||(group==='pgn_audio'&&name.endsWith('.ogg'))||(group==='pgn_indexes'&&name.endsWith('.json'))||(group==='battle'&&(name==='index.json'||name.endsWith('.wav'))));}
 function validate(value){
  if(!value||value.version!==1||![4,5].includes(Object.keys(value).length)||Object.keys(value).some(k=>k!=='version'&&!Object.hasOwn(ROUTES,k)))throw Error('Unsupported private media manifest');
  let total=0;for(const group of Object.keys(ROUTES)){const entries=value[group];if(group==='pgn_indexes'&&entries===undefined)continue;if(!entries||Array.isArray(entries)||typeof entries!=='object'||Object.keys(entries).length>128)throw Error('Invalid private media group');for(const [name,e] of Object.entries(entries)){if(!validName(group,name)||!Number.isSafeInteger(e?.size)||e.size<=0||e.size>MAX_FILE||!/^[a-f0-9]{64}$/.test(e.sha256||''))throw Error('Invalid private media entry');if(e.source_sha256!==undefined&&(group!=='pgn_audio'||!/^[a-f0-9]{64}$/.test(e.source_sha256)))throw Error('Invalid original audio source identity');total+=e.size;}}
  if(total>MAX_TOTAL)throw Error('Private media manifest exceeds local size limit');return value;
 }
 async function manifest(key,{signal,refresh=false,persist=false}={}){
  if(!refresh&&memoryManifest)return memoryManifest;
  if(!refresh){try{const saved=await store(MANIFEST);if(saved){memoryManifest=validate(saved);return memoryManifest}}catch{}}
  if(!key)throw Error('Open your private Home Server or prepare the media pack while connected.');
  const task=async()=>{const r=await fetch('/private-media/manifest.json?schema=3',{headers:{Authorization:'Bearer '+key},cache:'no-store',signal});if(!r.ok)throw Error('Private media manifest unavailable ('+r.status+')');const text=await r.text();if(text.length>100000)throw Error('Media manifest too large');const v=validate(JSON.parse(text));memoryManifest=v;if(persist)await store(MANIFEST,v);return v;};
  if(refresh)return task();if(requestManifest)return requestManifest;requestManifest=task();try{return await requestManifest}finally{requestManifest=null;}
 }
 const digest=async data=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
 const cacheKey=e=>'media:sha256:'+e.sha256;
 async function cached(e){try{const data=await store(cacheKey(e));if(data instanceof ArrayBuffer&&data.byteLength===e.size&&await digest(data)===e.sha256)return data;}catch{}return null;}
 async function bytes(group,name,key,{signal,persist=false,entries=null}={}){
  if(!validName(group,name))throw Error('Unknown private media name');const own=await scope.PicoOwn.get(ROUTES[group]+name);if(own instanceof ArrayBuffer)return own;let m=entries||await manifest(key,{signal});if(!entries&&key&&(!m[group]||!Object.hasOwn(m[group],name)))m=await manifest(key,{signal,refresh:true});if(!m[group]||!Object.hasOwn(m[group],name))throw Error('Private media not in manifest');const e=m[group][name];const old=await cached(e);if(old)return old;
  if(!key)throw Error('This private media is not downloaded; prepare it while connected.');const r=await fetch(ROUTES[group]+encodeURIComponent(name),{headers:{Authorization:'Bearer '+key},cache:'no-store',signal});
  if(!r.ok)throw Error('Private media unavailable ('+r.status+')');const length=r.headers.get('Content-Length');if(length!==null&&Number(length)!==e.size)throw Error('Private media size changed');
  const reader=r.body?.getReader();let data;if(reader){const out=new Uint8Array(e.size);let used=0;try{for(;;){const {done,value}=await reader.read();if(done)break;if(used+value.byteLength>out.length){await reader.cancel();throw Error('Media response exceeded pinned size');}out.set(value,used);used+=value.byteLength;}if(used!==out.length)throw Error('Incomplete private media');data=out.buffer;}finally{reader.releaseLock();}}else data=await r.arrayBuffer();
  if(data.byteLength!==e.size||await digest(data)!==e.sha256)throw Error('Private media checksum mismatch');if(persist)await store(cacheKey(e),data);return data;
 }
 async function prepare(groups,key,{signal,progress=()=>{}}={}){
  // Called only by the explicit Offline Prepare control. Store small manifest
  // first so cancelled downloads can be resumed and already saved bytes used.
  const m=await manifest(key,{signal,refresh:true,persist:true});const selected=[];for(const group of [...new Set(groups)]){if(!Object.hasOwn(ROUTES,group))throw Error('Unknown private media group');for(const [name,e] of Object.entries(m[group]||{}))selected.push({group,name,e});}
  const pending=[];let remaining=0;for(const item of selected){if(signal?.aborted)throw new DOMException('Cancelled','AbortError');if(!await cached(item.e)){pending.push(item);remaining+=item.e.size;}}
  const estimate=await scope.navigator?.storage?.estimate?.().catch(()=>null);if(remaining&&Number.isFinite(estimate?.quota)&&Number.isFinite(estimate?.usage)){const free=estimate.quota-estimate.usage;if(free<remaining+Math.max(8*1024*1024,Math.ceil(remaining*.1)))throw Error('Not enough browser storage for selected private media (need about '+Math.ceil(remaining/1024/1024)+' MiB plus reserve).');}
  let done=selected.length-pending.length;for(const {group,name} of pending){if(signal?.aborted)throw new DOMException('Cancelled','AbortError');progress(done,selected.length,group,name);await bytes(group,name,key,{signal,persist:true,entries:m});done++;}progress(done,selected.length,'','');return {files:done,bytes:selected.reduce((n,x)=>n+x.e.size,0)};
 }
 function mime(group,name,data){
  if(group==='pgn_audio'&&data){const h=String.fromCharCode(...new Uint8Array(data,0,Math.min(12,data.byteLength)));if(h.startsWith('OggS'))return 'audio/ogg';if(h.startsWith('RIFF'))return 'audio/wav';if(h.slice(4,8)==='ftyp')return 'audio/mp4';}
  return group==='battle'&&name==='index.json'?'application/json':MIMES[group];}
 async function audioBinding(audio,key){
  if(!validName('pgn_audio',audio))throw Error('Unknown audio name');
  const own=await scope.PicoOwn.get(ROUTES.pgn_audio+audio);if(own instanceof ArrayBuffer){const sha=await digest(own);return {source_sha256:sha,sha256:sha};}
  let m=await manifest(key);if(!m.pgn_audio[audio]?.source_sha256&&key)m=await manifest(key,{refresh:true});
  const e=m.pgn_audio[audio];if(!e||!e.source_sha256)throw Error('Private original audio identity not available; prepare updated media while connected');
  return {source_sha256:e.source_sha256,sha256:e.sha256};
 }
 async function audioSyncIndex(audio,name,key){
  if(!validName('pgn_indexes',name))throw Error('Unknown PGN timestamp index');
  const binding=await audioBinding(audio,key);
  const own=await scope.PicoOwn.get(ROUTES.pgn_indexes+name);if(own instanceof ArrayBuffer)return {binding,bytes:own};
  if(await scope.PicoOwn.get(ROUTES.pgn_audio+audio))return {binding,bytes:await bytes('pgn_indexes',name,key)};
  let m=await manifest(key);
  if(!m.pgn_indexes?.[name]&&key)m=await manifest(key,{refresh:true});
  if(m.pgn_audio[audio]?.source_sha256!==binding.source_sha256||m.pgn_audio[audio]?.sha256!==binding.sha256)throw Error('Private audio identity changed');
  return {binding,bytes:await bytes('pgn_indexes',name,key,{entries:m})};
 }
 scope.PrivateMedia=Object.freeze({route:(group,name)=>ROUTES[group]+name,bytes,prepare,mime,audioBinding,audioSyncIndex});
})(globalThis);
