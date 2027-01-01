
'use strict';
// Independent genuine DOS guest transports: original archives live in private local storage.
const dosRegistry=Object.freeze({
 'kaissa-dos-original':{name:'Kaissa 1.10',create:(...a)=>new LocalDosEngine(...a),load:loadKaissaLocal,importFile:importKaissaLocal},
 'fritz1-dos-original':{name:'Fritz 1.00',create:(...a)=>new FritzDosEngine(...a),load:loadFritzLocal,importFile:importFritzLocal},
 'gambit-dos-original':{name:'Kasparov’s Gambit 1.1',create:(...a)=>new GambitDosEngine(...a),load:loadGambitLocal,importFile:importGambitLocal},
 'battle88-dos-original':{name:'Battle Chess 1988',create:(...a)=>new Battle88DosEngine(...a),load:loadBattle88Local,importFile:importBattle88Local},
 'battle4000-dos-original':{name:'Battle Chess 4000',create:(...a)=>new Battle4000DosEngine(...a),load:loadBattle4000Local,importFile:importBattle4000Local},
 'chessmaster3000-dos-original':{name:'Chessmaster 3000',create:(...a)=>new ChessmasterDosEngine(...a),load:loadChessmasterLocal,importFile:importChessmasterLocal}
});
const dosProtocols=Object.freeze({"dos-keyboard-text-v1":"kaissa-dos-original","dos-mouse-menu-v1":"fritz1-dos-original","dos-video-coach-v1":"gambit-dos-original","dos-animated-1988-v1":"battle88-dos-original","dos-animated-4000-v1":"battle4000-dos-original","dos-console-bitmap-v1":"chessmaster3000-dos-original"});
function dosAdapterFor(entry){
 if(entry?.kind!=='dos'||typeof entry.dosProtocol!=='string'||!Object.hasOwn(dosProtocols,entry.dosProtocol))return null;
 const assetId=dosProtocols[entry.dosProtocol];
 if(entry.dosAssetId!==assetId||!Object.hasOwn(dosRegistry,assetId))return null;
 return {assetId,factory:dosRegistry[assetId]};
}
function isDosEngine(session){return !!session?.privateDosId && Object.prototype.hasOwnProperty.call(dosRegistry,session.privateDosId);}
let dosIndexPromise=null;const dosInflight=new Map();
async function dosManifest(){if(!dosIndexPromise)dosIndexPromise=fetch('./private-dos-index.json').then(r=>{if(!r.ok)throw Error('Private DOS index unavailable');return r.json()}).catch(e=>{dosIndexPromise=null;throw e});return dosIndexPromise;}
async function ensureDosLocal(id,signal,allowNetwork=true){
 const handler=Object.prototype.hasOwnProperty.call(dosRegistry,id)?dosRegistry[id]:null;if(!handler)throw Error('Unsupported original DOS engine');
 if(dosBatchPromise)await dosBatchPromise;
 if(dosInflight.has(id))return dosInflight.get(id);
 const work=(async()=>{
   try{return await handler.load()}catch(e){if(signal?.aborted)throw e;}
   const key=privateKey();if(!allowNetwork||!key)throw Error(handler.name+' requires the private Home Server or an authorized local ZIP import.');
   const entry=(await dosManifest())[id];if(!entry||!Number.isSafeInteger(entry.size)||entry.size<=0||entry.size>48*1024*1024||!/^([a-f0-9]{64})$/.test(entry.sha256))throw Error('Invalid DOS asset manifest');
   const response=await fetch('/private-dos/'+encodeURIComponent(id)+'.zip',{headers:{Authorization:'Bearer '+key},cache:'no-store',signal});
   if(!response.ok)throw Error(handler.name+' private DOS package unavailable ('+response.status+')');
   const bytes=await response.arrayBuffer();
   if(bytes.byteLength!==entry.size)throw Error('Private DOS ZIP length mismatch');
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
   if(digest!==entry.sha256)throw Error('Private DOS ZIP checksum mismatch');
   // Every adapter independently verifies the exact original EXE and local ZIP safety before storage.
   return await handler.importFile(new Blob([bytes],{type:'application/zip'}));
 })();
 dosInflight.set(id,work);try{return await work}finally{dosInflight.delete(id)}
}

// One owner-private combined pack. Verify all archives before the sole write
// transaction, preserving prior engine/settings/game storage on any rejection.
const dosPackAdapters=Object.freeze({
 'kaissa-dos-original':{key:KAISSA_DATA_KEY,verify:verifiedKaissaFiles,remember:v=>kaissaLocalData=v},
 'fritz1-dos-original':{key:FRITZ_DATA_KEY,verify:verifiedFritzFiles,remember:v=>fritzLocalData=v},
 'gambit-dos-original':{key:GAMBIT_DATA_KEY,verify:verifiedGambitFiles,remember:v=>gambitLocalData=v},
 'battle88-dos-original':{key:BATTLE88_DATA_KEY,verify:verifiedBattle88Files,remember:v=>battle88LocalData=v},
 'battle4000-dos-original':{key:BATTLE4000_DATA_KEY,verify:verifiedBattle4000Files,remember:v=>battle4000LocalData=v},
 'chessmaster3000-dos-original':{key:CHESSMASTER_DATA_KEY,verify:verifiedChessmasterFiles,remember:v=>chessmasterLocalData=v}
});
let dosBatchPromise=null;
const dosDigest=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),v=>v.toString(16).padStart(2,'0')).join('');
async function dosValid(bytes,entry){return bytes instanceof ArrayBuffer&&bytes.byteLength===entry.size&&await dosDigest(bytes)===entry.sha256;}
async function saveDosBatch(changed){
 if(!changed.length)return;
 const db=await localAssets();try{await new Promise((resolve,reject)=>{const tx=db.transaction('files','readwrite');tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error);tx.onabort=()=>reject(tx.error||Error('DOS pack transaction cancelled'));for(const [key,bytes] of changed)tx.objectStore('files').put(bytes,key);});}finally{db.close();}
}
async function installDosPack(file=null,signal=null,report=()=>{}){
 if(dosBatchPromise)return dosBatchPromise;
 const active=[...dosInflight.values()];
 const work=(async()=>{
  if(active.length)await Promise.allSettled(active);
  const abort=()=>{if(signal?.aborted)throw Error('Cancelled');};abort();
  const index=await dosManifest(),legacy=file&&file.size===index._legacyBundle?.size,pack=legacy?index._legacyBundle:index._bundle,ids=Object.keys(pack?.games||{});
  if(pack?.version!==(legacy?1:2)||pack.id!==(legacy?'old-dos-chess-programs-v1':'old-dos-chess-programs-v2')||!Number.isSafeInteger(pack.size)||pack.size<=0||pack.size>48*1024*1024||!/^([a-f0-9]{64})$/.test(pack.sha256)||Object.keys(pack.games||{}).length!==ids.length)throw Error('Invalid DOS pack manifest');
  for(const id of ids){const e=pack.games[id],p=index[id];if(!e||e.file!==id+'.zip'||!p||e.size!==p.size||e.sha256!==p.sha256)throw Error('Invalid original DOS pack entry');}
  const cache={},decoded={},changed=[];let reused=0;
  for(const [i,id] of ids.entries()){
   abort();report(`Checking ${i+1} / ${ids.length}: ${dosRegistry[id].name}`);
   const b=await storedAsset(dosPackAdapters[id].key);if(await dosValid(b,pack.games[id])){cache[id]=b;reused++;}
  }
  if(file||reused!==ids.length){
   abort();let bytes;
   if(file){if(file.size!==pack.size)throw Error('Choose the single verified Old DOS Chess Programs ZIP.');report('Verifying the selected original DOS pack…');bytes=await file.arrayBuffer();}
   else{const key=privateKey();if(!key)throw Error('Open your private Home Server or import the combined DOS ZIP.');report('Downloading all six original DOS programs…');const r=await fetch('/private-preview/engine-packs/'+pack.id,{headers:{Authorization:'Bearer '+key},cache:'no-store',signal});if(!r.ok)throw Error('Private DOS pack unavailable ('+r.status+')');bytes=await r.arrayBuffer();}
   abort();if(!await dosValid(bytes,pack))throw Error('Combined DOS pack checksum mismatch. No files replaced.');
   let total=0,count=0;const permitted=new Set(['manifest.json',...ids.map(id=>pack.games[id].file)]);
   const zip=fflate.unzipSync(new Uint8Array(bytes),{filter:f=>{if(!permitted.has(f.name)||++count>ids.length+1||(total+=f.originalSize)>48*1024*1024)throw Error('Invalid combined DOS ZIP structure');return true;}});
   if(Object.keys(zip).length!==ids.length+1||!zip['manifest.json'])throw Error('Incomplete combined DOS pack');
   const m=JSON.parse(new TextDecoder().decode(zip['manifest.json']));if(m.format!=='picochess-private-original-dos-pack'||m.version!==pack.version||Object.keys(m.games||{}).length!==ids.length)throw Error('Invalid combined DOS manifest');
   for(const [i,id] of ids.entries()){
    abort();const e=pack.games[id],v=m.games[id],n=zip[e.file];
    if(!v||v.file!==e.file||v.size!==e.size||v.sha256!==e.sha256||!n)throw Error('Invalid nested original DOS entry');
    const b=n.buffer.slice(n.byteOffset,n.byteOffset+n.byteLength);if(!await dosValid(b,e))throw Error('Original DOS archive checksum mismatch: '+id);
    report(`Verifying ${i+1} / ${ids.length}: ${dosRegistry[id].name}`);
    decoded[id]=await dosPackAdapters[id].verify(cache[id]||b);
    if(!cache[id])changed.push([dosPackAdapters[id].key,b]);
   }
  }else for(const id of ids){abort();decoded[id]=await dosPackAdapters[id].verify(cache[id]);}
  abort();report('Saving verified original DOS programs…');await saveDosBatch(changed);
  // Only after commit; in-memory games and old cache remain valid on error.
  for(const id of ids)dosPackAdapters[id].remember(decoded[id]);
  return {installed:ids.length,reused,written:changed.length};
 })();dosBatchPromise=work;try{return await work}finally{dosBatchPromise=null;}
}
