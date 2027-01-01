'use strict';
const $=id=>document.getElementById(id);
window.picoBrowserBuildVersion=()=>document.querySelector('meta[name="pico-ios-build"]')?.content||'';
window.picoBrowserLanguage=()=>{try{const p=JSON.parse(loadPreferences()).language;if(p?.enabled&&typeof p.value==='string')return p.value.toLowerCase();}catch{}return String(navigator.language||'en').toLowerCase().split('-')[0];};
let core,seq=0,pending=new Map(),engines=new Map(),retro,battle,heritage,visible=false,catalog=[];
const retroAssets=new Map();
let retiredMameArtwork=null,mameRestoreBlocked=false;
const listeners=new Set();
const log=s=>{$('log').textContent=($('log').textContent+s+'\n').slice(-40000)};
let toastTimer;
function notifyError(message){
 log(message);const toast=$('errorToast');if(!toast)return;
 toast.textContent=String(message);toast.hidden=false;clearTimeout(toastTimer);
 toastTimer=setTimeout(()=>toast.hidden=true,12000);
}
window.picoBrowserRetroMetrics=()=>retro?.metrics||null;
let archiveFiles=[],voicePacks=[];window.picoBrowserArchiveStatus=()=>archiveFiles.slice();window.picoBrowserVoiceStatus=()=>voicePacks.slice();
window.picoBrowserImportPgn=text=>request('import_pgn',text).catch(e=>{notifyError(e.message);throw e;});

let releaseSessionLock=null,coreStartupTimer=null;
async function acquireSessionLock(){
 if(!navigator.locks?.request)return true;
 return new Promise((resolve,reject)=>{navigator.locks.request('picochess-active-session-v1',{ifAvailable:true},lock=>{if(!lock){resolve(false);return;}return new Promise(done=>{releaseSessionLock=done;resolve(true);});}).catch(reject);});
}
function freeSessionLock(){const done=releaseSessionLock;releaseSessionLock=null;done?.();}
function request(action,...args){if(!core)return Promise.reject(Error('Not started'));const instance=core,id=++seq;return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{pending.delete(id);reject(Error('PicoChess request timed out; its outcome is unknown. Check the current game before retrying.'));},action==='snapshot'?12000:60000);pending.set(id,{resolve,reject,timer});try{instance.postMessage({type:'request',id,action,args});}catch(e){clearTimeout(timer);pending.delete(id);reject(e);}});}
// Browser UCI command lifecycle. Handshake and explicit stop must be finite;
// a timed search cannot outlive its own clock budget plus recovery margin.
// Infinite analysis and depth/nodes searches remain unrestricted until Stop.
function clearUciTimer(record,kind){const timer=record?.uciTimers?.get(kind);if(timer!==undefined){clearTimeout(timer);record.uciTimers.delete(kind);}}
function clearUciTimers(record){for(const kind of record?.uciTimers?.keys()||[])clearUciTimer(record,kind);if(record)record.searchOutstanding=false;}
function armUciTimer(record,kind,ms,label){if(!record?.uciTimers||record.uciTimers.has(kind))return;const timer=setTimeout(()=>{record.uciTimers.delete(kind);record.fail?.(label);},Math.max(1,Math.min(ms,2147483647)));record.uciTimers.set(kind,timer);}
function noteUciLine(record,output){const line=String(output).trim();if(line==='uciok')clearUciTimer(record,'uci');else if(line==='readyok')clearUciTimer(record,'ready');else if(/^bestmove(?: |$)/.test(line)){clearUciTimer(record,'search');clearUciTimer(record,'stop');if(record)record.searchOutstanding=false;}}
function noteUciCommand(record,command){const line=command.trim();if(line==='uci')armUciTimer(record,'uci',180000,'Engine did not answer UCI initialization.');else if(line==='isready')armUciTimer(record,'ready',240000,'Engine did not become ready.');else if(/^go(?: |$)/.test(line)){clearUciTimer(record,'search');clearUciTimer(record,'stop');record.searchOutstanding=true;
 // A historical PGN replay may deliberately synchronize against audio;
 // its separate transport owns timing, and ordinary analysis is unbounded.
 if(record.entry.kind!=='wasm'||/\b(?:infinite|ponder)\b/.test(line))return;
 const mt=Number(line.match(/\bmovetime (\d+)/)?.[1]||0),w=Number(line.match(/\bwtime (\d+)/)?.[1]||0),b=Number(line.match(/\bbtime (\d+)/)?.[1]||0),budget=mt||(/\b(?:depth|nodes|mate) \d+\b/.test(line)?0:Math.max(w,b));if(budget>0)armUciTimer(record,'search',budget+45000,'Engine did not return a move within the timed search budget.');
 }else if(line==='stop'&&record.searchOutstanding&&record.entry.kind==='wasm')armUciTimer(record,'stop',45000,'Engine did not stop the search.');}
function stopCore(message){
 clearTimeout(coreStartupTimer);coreStartupTimer=null;const old=core;core=null;old?.terminate();
 if(pgnAudioChannel!==null)clearPgnAudio(pgnAudioChannel);for(const r of engines.values()){clearUciTimers(r);try{r.w.terminate()}catch{}}engines.clear();
 try{retro?.dispose();}catch{}try{battle?.dispose();}catch{}try{heritage?.dispose();}catch{}retro=battle=heritage=null;visible=false;retiredMameArtwork=null;mameRestoreBlocked=false;if($('mameRestoreNotice'))$('mameRestoreNotice').hidden=true;
 for(const [id,p] of pending){clearTimeout(p.timer);p.reject(Error(message));}pending.clear();
 try{boardBridge?.close();}catch{}boardBridge=null;coreBoardMode=null;startupBusy=false;freeSessionLock();
 $('artworkPanel').hidden=true;$('artworkControls').hidden=true;$('ui').hidden=true;document.body.classList.remove('started');catalogLoaded=false;
 $('status').textContent=message;notifyError(message);$('retry')?.removeAttribute('hidden');refreshPackSelection();
}
window.picoBrowserRequest=request;
window.picoBrowserSubscribe=fn=>{listeners.add(fn);return ()=>listeners.delete(fn)};
window.picoBrowserSnapshot=()=>request('snapshot');
window.picoVirtualBoardSend=msg=>{if(!$('virtualBoard').checked)throw Error('Virtual board mode not selected');return request('board_receive',JSON.stringify(msg));};
const PREF_KEY='picochess.browser.original.preferences.v1';
function migrateStandardPrefs(raw){
 try{
  const prefs=JSON.parse(raw),rules=PICO_CONFIG.preferenceAliases||{},old=prefs.engine?.value?.split('/').pop(),rule=rules[old]||{};let changed=false;
  if(rule.target){prefs.engine.value=prefs.engine.value.slice(0,-old.length)+rule.target;changed=true;}
  const lv=prefs['engine-level'];
  if(lv?.value&&rule.levelTransform==='rating-grid-v1'){
   const m=/^Elo@(\d+)$/.exec(lv.value);
   if(m){const elo=Number(m[1]);lv.value=String((elo-800)/100+1).padStart(2,'0')+' Elo '+String(elo).padStart(4,'0');}
   else if(lv.value==='Full strength')lv.value='21 Elo 2800';else lv.value=lv.value.replace(/ \(1400\)$/,'');changed=true;
  }
  if(lv?.value&&rule.levelTransform==='numbered-skill-v1'&&/^Level \d+$/.test(lv.value)){lv.value='Skill@'+Number(lv.value.slice(6));changed=true;}
  const fav=prefs['engine-favorites'];if(fav?.value){const list=JSON.parse(fav.value),next=[...new Set(list.map(x=>rules[x]?.target||x))];if(JSON.stringify(next)!==JSON.stringify(list)){fav.value=JSON.stringify(next);changed=true}}
  if(changed){raw=JSON.stringify(prefs);localStorage.setItem(PREF_KEY,raw)}return raw;
 }catch{return raw;}
}
function migrateConfiguredEnginePrefs(raw){
 try{const p=JSON.parse(raw),old=p.engine?.value?.split('/').pop(),level=p['engine-level']?.value;
  for(const entry of catalog){for(const rule of entry.preferenceMigrations||[]){
   if(rule.from!==old||!Object.hasOwn(rule.levels||{},level))continue;
   const next=entry.file.split('/').pop(),backup=PREF_KEY+'.before-unified-personalities.v1';
   if(localStorage.getItem(backup)===null)localStorage.setItem(backup,raw);
   p.engine.value=p.engine.value.slice(0,-old.length)+next;p['engine-level'].value=rule.levels[level];
   const updated=JSON.stringify(p);localStorage.setItem(PREF_KEY,updated);return updated;
  }}return raw;
 }catch{return raw;}
}
function loadPreferences(){try{const raw=migrateConfiguredEnginePrefs(migrateStandardPrefs(localStorage.getItem(PREF_KEY)||'{}'));const marker='picochess.browser.engine-menu-file-order.v1';if(localStorage.getItem(marker)==='1')return raw;const prefs=JSON.parse(raw);const sort=prefs['engine-menu-sort'];if(sort?.value==='manufacturer'){prefs['engine-menu-sort']={...sort,value:'file',enabled:true};localStorage.setItem(PREF_KEY,JSON.stringify(prefs));}localStorage.setItem(marker,'1');return JSON.stringify(prefs);}catch{return '{}'}}
window.picoBrowserVoiceVolume=()=>{try{const p=JSON.parse(loadPreferences())['volume-voice'];return p?.enabled?Math.max(0,Math.min(1,Number(p.value)/20)):0.7}catch{return 0.7}};
// The actual Start button gesture unlocks one top-level AudioContext before
// any asynchronous loading. The original interface reuses that audio device.
const AUDIO_MUTE_KEY='picochess.browser.audio.muted';
let sharedAudioContext=null,sharedAudioGain=null,initialAudio=[],audioStreamReady=false;
let boardBridge=null,coreBoardMode=null,boardBusy=false;
let nativeVoice=null,audioEvents=0,audioFailures=[],audioWarm=false,startAt=0;
// Keep the current preference in memory as well, even in a browser which
// denies storage writes. Read the stored preference until the first user tap.
let localAudioMuteOverride=null;
async function readArchiveRecovery(key=null){
 let db;try{
  db=await new Promise((ok,no)=>{let settled=false;const rq=indexedDB.open('picochess-original-game-archive',1),timer=setTimeout(()=>fail(Error('Recovery storage did not open')),15000);function fail(e){if(settled)return;settled=true;clearTimeout(timer);no(e);}
   rq.onblocked=()=>fail(Error('Recovery storage is blocked by another window'));rq.onerror=()=>fail(rq.error||Error('Recovery storage unavailable'));rq.onupgradeneeded=()=>{if(settled){try{rq.transaction.abort()}catch{}return;}rq.result.createObjectStore('pgn');};rq.onsuccess=()=>{if(settled){rq.result.close();return;}settled=true;clearTimeout(timer);ok(rq.result);};});
  return await new Promise((ok,no)=>{const tx=db.transaction('pgn','readonly'),store=tx.objectStore('pgn');let result;const timer=setTimeout(()=>fail(Error('Recovery storage read timed out')),30000);function fail(e){clearTimeout(timer);try{tx.abort()}catch{}no(e);}tx.oncomplete=()=>{clearTimeout(timer);ok(result);};tx.onerror=()=>fail(tx.error||Error('Recovery read failed'));tx.onabort=()=>fail(tx.error||Error('Recovery read aborted'));try{const rq=key?store.get(key):store.getAllKeys(IDBKeyRange.bound('@conflict:','@conflict:\uffff'));rq.onsuccess=()=>{result=rq.result};}catch(e){fail(e);}});
 }finally{db?.close();}
}
const recoveryButton=Object.assign(document.createElement('button'),{id:'archiveRecovery',type:'button',hidden:true,textContent:'Recover saved PGNs'});
$('retry').insertAdjacentElement('afterend',recoveryButton);
const volatileArchives=new Map();
const urgentRecoveryButton=Object.assign(document.createElement('button'),{id:'archiveRecoveryUrgent',type:'button',hidden:true,textContent:'Unsaved PGNs — recover now'});urgentRecoveryButton.style.cssText='position:fixed;top:max(12px,env(safe-area-inset-top));left:50%;transform:translateX(-50%);z-index:210;background:#a42323;color:white;max-width:90vw;min-height:44px;border:2px solid white;box-shadow:0 3px 12px #0006;';document.body.append(urgentRecoveryButton);
function refreshVolatileArchive(){urgentRecoveryButton.hidden=volatileArchives.size===0;}
window.addEventListener('beforeunload',event=>{if(volatileArchives.size){event.preventDefault();event.returnValue='';}});
function archiveIncludes(hashes,required){const entries=Object.entries(required||{});return entries.length>0&&entries.every(([name,hash])=>hashes?.[name]===hash);}
function addVolatileArchive(owner,row){const existing=volatileArchives.get(owner)||[];volatileArchives.set(owner,[...existing.filter(previous=>!archiveIncludes(row.hashes,previous.hashes)),row]);refreshVolatileArchive();}
function clearSavedVolatile(owner,hashes){const keep=(volatileArchives.get(owner)||[]).filter(row=>!archiveIncludes(hashes,row.hashes));if(keep.length)volatileArchives.set(owner,keep);else volatileArchives.delete(owner);refreshVolatileArchive();}
async function refreshArchiveRecovery(){refreshVolatileArchive();if(volatileArchives.size)recoveryButton.hidden=false;try{recoveryButton.hidden=(await readArchiveRecovery()).length===0&&!volatileArchives.size;}catch{recoveryButton.hidden=!volatileArchives.size;}refreshVolatileArchive();}
function appendArchiveDownloads(container,row){for(const [name,bytes] of Object.entries(row.files||{})){if(!(bytes instanceof ArrayBuffer))continue;const download=Object.assign(document.createElement('button'),{type:'button',textContent:'Download '+name});download.onclick=()=>{const url=URL.createObjectURL(new Blob([bytes],{type:'application/x-chess-pgn'}));const a=Object.assign(document.createElement('a'),{href:url,download:'recovery-'+row.savedAt+'-'+name.replace(/[^a-zA-Z0-9_.-]/g,'_')});a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);};container.append(download);}}
async function showArchiveRecovery(){
 const dialog=document.createElement('dialog'),message=document.createElement('p');message.textContent='Recover saved or unsaved PGN snapshots. Download individual PGN files; nothing is deleted.';dialog.append(message);
 // Unsaved in-memory recovery must not depend on potentially blocked IDB.
 for(const [owner,snapshots] of volatileArchives){for(const row of snapshots){const warning=document.createElement('p');warning.textContent='Unsaved snapshot '+new Date(row.savedAt).toLocaleString()+': '+row.message;dialog.append(warning);appendArchiveDownloads(dialog,row);if(owner===core){const retry=Object.assign(document.createElement('button'),{type:'button',textContent:'Retry saving archive'});retry.onclick=()=>{try{owner.postMessage({type:'archive-retry'});dialog.close();}catch(e){notifyError('Archive retry unavailable: '+String(e.message||e));}};dialog.append(retry);}const done=Object.assign(document.createElement('button'),{type:'button',textContent:'I have saved this recovery copy'});done.onclick=()=>{if(!confirm('Remove this in-memory recovery copy only if you have saved it separately? Stored games are not deleted.'))return;const keep=(volatileArchives.get(owner)||[]).filter(x=>x!==row);if(keep.length)volatileArchives.set(owner,keep);else volatileArchives.delete(owner);refreshArchiveRecovery();dialog.close();};dialog.append(done);}}
 const stored=document.createElement('section');stored.textContent='Checking saved recovery snapshots…';dialog.append(stored);
 const close=Object.assign(document.createElement('button'),{type:'button',textContent:'Close'});close.onclick=()=>dialog.close();dialog.append(close);dialog.addEventListener('close',()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();
 try{const rows=await readArchiveRecovery();if(!dialog.isConnected)return;stored.textContent='';for(const [i,key] of rows.entries()){const button=Object.assign(document.createElement('button'),{type:'button',textContent:'Open recovery snapshot '+(i+1)}),files=document.createElement('div');stored.append(button,files);button.onclick=async()=>{try{const row=await readArchiveRecovery(key);if(!row)return;files.textContent=new Date(row.savedAt).toLocaleString();appendArchiveDownloads(files,row);}catch(e){files.textContent='Recovery unavailable: '+String(e.message||e);}};}}catch(e){if(dialog.isConnected)stored.textContent='Stored recovery snapshots could not be read: '+String(e.message||e);}
}
recoveryButton.onclick=urgentRecoveryButton.onclick=()=>showArchiveRecovery().catch(e=>notifyError('Archive recovery unavailable: '+String(e.message||e)));
refreshArchiveRecovery();
function localAudioMuted(){if(localAudioMuteOverride!==null)return localAudioMuteOverride;try{return localStorage.getItem(AUDIO_MUTE_KEY)==='true'}catch{return false}}
window.picoBrowserAudioMuted=localAudioMuted;
// MAME can own a separate SDL context (e.g. Start while globally muted).
// An already-running parent context is not evidence that the SDL context
// survived an iPad interruption. Trusted GUI gestures recover that exact
// currently selected session without changing mute, volume or engine speed.
window.picoBrowserSyncRetroAudio=()=>{
 const session=retro;
 if(session?.mameArtworkEntry&&session.soundEnabled===true&&!session.disposed&&!localAudioMuted()&&!document.hidden)session.syncSound();
};
const viewerServices=PicoViewerRegistry.createHostServices({getView:()=>battle,isMuted:localAudioMuted,preferNative:()=>window.picoBrowserPreferNative?.(),key:()=>privateKey(),log,notifyError});
window.picoBrowserSetAudioMuted=muted=>{localAudioMuteOverride=!!muted;try{localStorage.setItem(AUDIO_MUTE_KEY,String(localAudioMuteOverride))}catch{}if(pgnVoice)pgnVoice.muted=localAudioMuteOverride;if(localAudioMuteOverride)for(const service of viewerServices)service.stop?.();battle?.syncSound();retro?.syncSound?.();};
window.picoBrowserNarratorAck=(id,status)=>{if(core)core.postMessage({type:'narrator-ack',id,status})};
window.picoBrowserAudioError=e=>{const message=String(e?.message||e);audioFailures.push(message);if(audioFailures.length>10)audioFailures.shift();log('Audio: '+message);notifyError('Audio: '+message+' — tap the speaker button or restart the app.');};
function timeout(p,ms){return Promise.race([p,new Promise((_,reject)=>setTimeout(()=>reject(Error('Audio activation timed out')),ms))]);}
let pgnVoice=null,pgnObjectURL='',pgnAudioGeneration=0,pgnAudioChannel=null,pgnAudioQueue=Promise.resolve(),pgnClockSession=null,pgnClockTimer=null,pgnFetchAbort=null;
window.picoPgnAudioEvents=[];
function primePgnAudio(){if(!pgnVoice){pgnVoice=new Audio(silentWave());pgnVoice.playsInline=true;pgnVoice.preload='auto';pgnVoice.volume=window.picoBrowserVoiceVolume();pgnVoice.play().catch(()=>{});}}
function sendPgnClock(session,state){
 if(!session||session!==pgnClockSession||engines.get(session.channel)?.w!==session.worker)return;
 const voice=pgnVoice;const raw=session.loaded&&voice?Number(voice.currentTime)*1000:session.offset;
 const position=Number.isFinite(raw)&&raw>=0?raw:session.offset;
 if(state)session.state=state;
 else if(session.loaded&&voice){if(voice.error)session.state='error';else if(voice.ended)session.state='ended';else if(session.state!=='blocked'&&session.state!=='error'&&session.state!=='paused'){session.state=voice.paused?'loading':(voice.readyState<2?'buffering':'playing');}}
 session.worker.postMessage({type:'pgn-audio-clock',generation:session.generation,position,state:session.state});
}
function clearPgnAudio(channel){
 if(pgnAudioChannel!==channel)return;
 pgnAudioGeneration++;pgnAudioChannel=null;pgnClockSession=null;
 if(pgnClockTimer){clearInterval(pgnClockTimer);pgnClockTimer=null;}
 if(pgnFetchAbort){pgnFetchAbort.abort();pgnFetchAbort=null;}
 if(pgnVoice){pgnVoice.pause();pgnVoice.removeAttribute('src');pgnVoice.load();}
 if(pgnObjectURL){URL.revokeObjectURL(pgnObjectURL);pgnObjectURL='';}
}
function validPgnSession(s){return pgnClockSession===s&&pgnAudioChannel===s.channel&&s.ownerGeneration===pgnAudioGeneration&&engines.get(s.channel)?.w===s.worker;}
function awaitMediaEvent(voice,event,ready,ms=12000){
 if(ready())return Promise.resolve();
 return new Promise((resolve,reject)=>{let timer;const clear=()=>{clearTimeout(timer);voice.removeEventListener(event,on);voice.removeEventListener('error',bad)};const on=()=>{clear();resolve()};const bad=()=>{clear();reject(Error('PGN audio decode failed'))};voice.addEventListener(event,on,{once:true});voice.addEventListener('error',bad,{once:true});timer=setTimeout(()=>{clear();reject(Error('PGN audio '+event+' timed out'))},ms);});
}
async function resumePgnSession(s){
 if(!validPgnSession(s)||!s.loaded||s.pauseRequested)return;
 try{await pgnVoice.play();if(!validPgnSession(s))return;sendPgnClock(s,'playing');window.picoPgnAudioEvents.push({action:'playing',file:s.file,t:performance.now()});}
 catch(e){if(!validPgnSession(s))return;if(e.name==='NotAllowedError'){sendPgnClock(s,'blocked');notifyError('PGN audio needs a tap to start. Tap the speaker or board to continue.');}else{sendPgnClock(s,'error');notifyError('PGN audio: '+e.message);}}
}
function pgnAudio(channel,action,file,event,worker){
 const sync=event?.sync===true,generation=Number(event?.generation||0),offset=Math.max(0,Number(event?.offset)||0);
 window.picoPgnAudioEvents.push({action,file,t:performance.now(),sync,generation,offset});
 if(action==='stop'){
  if(pgnAudioChannel===channel&&(!pgnClockSession||pgnClockSession.generation===generation))clearPgnAudio(channel);
  return;
 }
 if(action==='play'){
  if(pgnAudioChannel!==null)clearPgnAudio(pgnAudioChannel);
  pgnAudioChannel=channel;const ownerGeneration=++pgnAudioGeneration;
  const controller=new AbortController();pgnFetchAbort=controller;
  const s=sync?{channel,worker,generation,offset,file,ownerGeneration,loaded:false,state:'loading',pauseRequested:false}:null;
  if(s){pgnClockSession=s;sendPgnClock(s,'loading');pgnClockTimer=setInterval(()=>sendPgnClock(s),50);}
  const valid=()=>pgnAudioGeneration===ownerGeneration&&pgnAudioChannel===channel&&engines.get(channel)?.w===worker;
  pgnAudioQueue=(async()=>{
   try{
    if(!pgnVoice){pgnVoice=new Audio();pgnVoice.playsInline=true;}
    if(sync){const binding=await PrivateMedia.audioBinding(file,privateKey());if(binding.source_sha256!==event.sourceSha||binding.sha256!==event.derivedSha)throw Error('Private source/derived audio binding changed');}
    const bytes=await PrivateMedia.bytes('pgn_audio',file,privateKey(),{signal:controller.signal});if(!valid())return;
    if(pgnObjectURL)URL.revokeObjectURL(pgnObjectURL);
    pgnObjectURL=URL.createObjectURL(new Blob([bytes],{type:PrivateMedia.mime('pgn_audio',file,bytes)}));pgnVoice.src=pgnObjectURL;
    pgnVoice.volume=window.picoBrowserVoiceVolume();pgnVoice.muted=localAudioMuted();
    if(s){
     await awaitMediaEvent(pgnVoice,'loadedmetadata',()=>pgnVoice.readyState>=1);if(!valid())return;
     if(offset>0){pgnVoice.currentTime=offset/1000;await awaitMediaEvent(pgnVoice,'seeked',()=>!pgnVoice.seeking&&Math.abs(Number(pgnVoice.currentTime)-offset/1000)<.1);if(!valid())return;}
     s.loaded=true;if(s.pauseRequested){sendPgnClock(s,'paused');return;}await resumePgnSession(s);
    }else{await pgnVoice.play();if(valid())window.picoPgnAudioEvents.push({action:'playing',file,t:performance.now()});}
   }catch(e){if(!valid())return;log('PGN audio: '+e.message);window.picoPgnAudioEvents.push({action:'error',message:e.message});if(s)sendPgnClock(s,'error');}
  })();return;
 }
 if(pgnAudioChannel!==channel)return;
 const s=pgnClockSession;
 if(s&&s.generation!==generation)return;
 if(action==='pause'){
  if(s){s.pauseRequested=true;sendPgnClock(s,'paused');pgnVoice?.pause();}
  else {const g=pgnAudioGeneration;pgnAudioQueue=pgnAudioQueue.catch(()=>{}).then(()=>{if(g===pgnAudioGeneration&&pgnAudioChannel===channel)pgnVoice?.pause();});}
 }else if(action==='resume'){
  if(s){s.pauseRequested=false;pgnAudioQueue=pgnAudioQueue.catch(()=>{}).then(()=>resumePgnSession(s));}
  else {const g=pgnAudioGeneration;pgnAudioQueue=pgnAudioQueue.catch(()=>{}).then(()=>{if(g===pgnAudioGeneration&&pgnAudioChannel===channel)return pgnVoice?.play();}).catch(e=>log('PGN audio: '+e.message));}
 }
}
function silentWave(){const b=new ArrayBuffer(46),d=new DataView(b);for(const [i,t] of [[0,'RIFF'],[8,'WAVE'],[12,'fmt '],[36,'data']])for(let j=0;j<t.length;j++)d.setUint8(i+j,t.charCodeAt(j));d.setUint32(4,38,true);d.setUint32(16,16,true);d.setUint16(20,1,true);d.setUint16(22,1,true);d.setUint32(24,8000,true);d.setUint32(28,16000,true);d.setUint16(32,2,true);d.setUint16(34,16,true);d.setUint32(40,2,true);return 'data:audio/wav;base64,'+btoa(String.fromCharCode(...new Uint8Array(b)));}
// iPadOS treats WebAudio as ambient unless requested as media playback.
// This sets the session type only within our app; it does not change device volume.
function requestMediaSession(){try{if(navigator.audioSession)navigator.audioSession.type='playback';}catch(e){log('Audio session: '+e.message);}}
requestMediaSession();
window.picoBrowserUnlockAudio=(gesture=false)=>{
 const C=window.AudioContext||window.webkitAudioContext;
 if(gesture){
  requestMediaSession();
  for(const service of viewerServices)service.prime?.();
  if(!nativeVoice){nativeVoice=new Audio(silentWave());nativeVoice.preload='auto';nativeVoice.playsInline=true;nativeVoice.hidden=true;document.body.appendChild(nativeVoice);nativeVoice.play().catch(e=>log('Native audio activation: '+e.message));}
  if(C&&!sharedAudioContext){sharedAudioContext=new C();sharedAudioGain=sharedAudioContext.createGain();sharedAudioGain.gain.value=window.picoBrowserVoiceVolume();sharedAudioGain.connect(sharedAudioContext.destination);sharedAudioContext.addEventListener('statechange',()=>{log('Audio context: '+sharedAudioContext.state);if(isDosEngine(retro))retro.syncSound?.();});}
  if(sharedAudioContext){try{const n=sharedAudioContext.createBufferSource();n.buffer=sharedAudioContext.createBuffer(1,1,sharedAudioContext.sampleRate);n.connect(sharedAudioGain);n.start();audioWarm=true;}catch(e){log('Audio warm-up: '+e.message);}}
 }
 if(!sharedAudioContext)return Promise.reject(Error('Audio needs a real tap'));
 return (sharedAudioContext.state==='running'?Promise.resolve():timeout(sharedAudioContext.resume(),1800)).then(()=>{if(isDosEngine(retro))retro.syncSound?.();});
};
window.picoBrowserAudioDevice=()=>({context:sharedAudioContext,gain:sharedAudioGain});
window.picoBrowserNativeClip=()=>nativeVoice;
window.picoBrowserPreferNative=()=>/iPad|iPhone|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1);
window.picoBrowserAudioReport=()=>({context:sharedAudioContext?.state||'not started',warm:audioWarm,events:audioEvents,muted:localAudioMuted(),volume:sharedAudioGain?.gain.value,errors:audioFailures.slice(),sessionType:navigator.audioSession?.type||'unsupported',startupSeconds:startAt?((performance.now()-startAt)/1000).toFixed(1):null});
window.picoBrowserTakeStartupAudio=()=>{audioStreamReady=true;const queued=initialAudio;initialAudio=[];return localAudioMuted()?[]:queued};
function gestureAudio(e){if(e.isTrusted){primePgnAudio();if(pgnClockSession?.state==='blocked')resumePgnSession(pgnClockSession);}if(e.isTrusted&&!localAudioMuted())window.picoBrowserUnlockAudio(true).catch(e=>log(e.message));}
for(const type of ['touchend','click'])$('start').addEventListener(type,gestureAudio,{capture:true,passive:true});
$('testNativeAudio')?.addEventListener('click',e=>{requestMediaSession();const n=$('nativeAudioTest');const status=$('audioTestStatus');n.currentTime=0;n.onended=()=>status.textContent='Native audio completed. Did you hear Christina?';n.onerror=()=>status.textContent='Native audio failed: '+(n.error?.message||n.error?.code);n.play().then(()=>{status.textContent='Playing native audio (session: '+(navigator.audioSession?.type||'unsupported')+')…'}).catch(e=>status.textContent='Native audio: '+e.message);});
$('testAudio')?.addEventListener('click',async e=>{const status=$('audioTestStatus');try{const resume=window.picoBrowserUnlockAudio(true);const data=Uint8Array.from(atob($('nativeAudioTest').src.split(',')[1]),c=>c.charCodeAt(0)).buffer;await resume;const buffer=await sharedAudioContext.decodeAudioData(data);const n=sharedAudioContext.createBufferSource();n.buffer=buffer;n.connect(sharedAudioGain);n.onended=()=>status.textContent='Audio test completed ('+sharedAudioContext.state+'). Did you hear Christina?';n.start();status.textContent='Playing original Christina…';}catch(e){status.textContent='Audio test: '+e.message;window.picoBrowserAudioError(e);}});
window.picoBrowserOpenSettings=async()=>{
 const existing=$('settingsFrame');if(existing){existing.hidden=false;return;}
 const r=await request('http','GET','/settings','');if(r.status!==200){log('Settings unavailable: '+r.status);return;}
 const frame=document.createElement('iframe');frame.id='settingsFrame';frame.title='Original PicoChess INI settings';frame.style.cssText='position:fixed;inset:0;width:100%;height:100%;background:#fff;z-index:100;border:0';
 document.body.appendChild(frame);
 const base=new URL('./',location.href).href;
 frame.srcdoc=inAppFolder(r.body,base).replace(/<head>/i,'<head><base href="'+base+'"><script src="'+base+'ui-bridge.js"><\/script><style>button[data-tab="wifi"],button[data-tab="bluetooth"],#addRowBtn{display:none!important}</style>');
};
window.picoBrowserCloseSettings=()=>{$('settingsFrame')?.remove();};

function bindDosAudio(session){
 let ci=null,context=null,gain=null,playing=false,next=0,frames=0,nonSilent=0,dropped=0;
 const sources=new Set();
 const allowed=()=>retro===session&&!session.disposed&&!!ci&&!document.hidden&&!localAudioMuted()&&context?.state==='running';
 function clear(){for(const src of sources){try{src.stop();src.disconnect()}catch{}}sources.clear();next=0;}
 function sync(){
  const device=window.picoBrowserAudioDevice?.();
  if(device?.context!==context){
   clear();if(gain)try{gain.disconnect()}catch{};context=device?.context||null;gain=context?.createGain()||null;
   if(gain){gain.gain.value=0;gain.connect(context.destination);}
  }
  const enabled=allowed()&&!!gain;
  if(enabled!==playing){playing=enabled;if(gain)gain.gain.setValueAtTime(enabled?1:0,context.currentTime);
   if(enabled){try{ci.unmute()}catch{playing=false;clear();}}
   else{try{ci?.mute()}catch{};clear();}
  }
 }
 session.syncSound=sync;
 session.onAudioReady=fresh=>{
  clear();try{ci?.mute()}catch{};playing=false;ci=fresh;
  if(gain&&context)gain.gain.setValueAtTime(0,context.currentTime);
  if(!ci){if(gain)try{gain.disconnect()}catch{};gain=null;context=null;}
  else sync();
 };
 session.onAudioFrame=(samples,rate)=>{
  if(!playing||!allowed()||!(samples instanceof Float32Array)||samples.length<1||samples.length>16384||!Number.isFinite(rate)||rate<8000||rate>96000)return;
  const now=context.currentTime;
  if(next>now+.18){dropped++;return;}
  const buffer=context.createBuffer(1,samples.length,rate);buffer.copyToChannel(samples,0);
  const source=context.createBufferSource();source.buffer=buffer;source.connect(gain);const start=Math.max(now+.015,next);next=start+buffer.duration;
  sources.add(source);source.onended=()=>{sources.delete(source);source.disconnect()};source.start(start);frames++;if(samples.some(x=>Math.abs(x)>1e-5))nonSilent++;
 };
 session.audioReport=()=>({playing,frames,nonSilent,dropped,queued:sources.size,context:context?.state||'not started'});
}
document.addEventListener('visibilitychange',()=>{if(isDosEngine(retro))retro.syncSound?.()});
window.addEventListener('pagehide',()=>{if(isDosEngine(retro))retro.onAudioReady?.(null)});
for(const type of ['touchend','click'])document.addEventListener(type,e=>{
 if(!e.isTrusted)return;
 if(isDosEngine(retro)&&!localAudioMuted()&&sharedAudioContext?.state!=='running')window.picoBrowserUnlockAudio(true).then(()=>retro?.syncSound?.()).catch(()=>{});
 else window.picoBrowserSyncRetroAudio();
},{capture:true,passive:true});
// Own engine artwork is always page 1; the historical information is page 2.
let historyPage=false;window.picoHeritageLanguage='en';
function explicitArtwork(record){
 const o=record.artworkOptions||{};
 const selected=o["show artwork"]??o.graphics??o.artwork??false;
 return o.overlay===true&&selected===true;
}
const ARTWORK_CHECKS={"show artwork":"Show Artwork","overlay":"Overlay","graphics":"Graphics","artwork":"Artwork"};
function historyRequiresOptIn(entry){
 return !!entry?.heritageCard;
}
function historyArtworkAllowed(record){const o=record?.artworkOptions||{};return (o["show artwork"]??o.graphics??o.artwork??false)===true;}
function artworkUciLine(record,line){
 if(!record)return [line];
 const m=line.trim().match(/^option name (.+?) type (\S+)/i);
 if(m){
   const key=m[1].toLowerCase();record.nativeOptions.add(key);
   (record.nativeOptionTypes??=new Map()).set(key,m[2].toLowerCase());
   return [line]; // The provider owns its actual UCI type/default.
 }
 if(line.trim()==='uciok'&&(record.viewer||historyRequiresOptIn(record.entry))){
   const keys=record.viewer?Object.keys(ARTWORK_CHECKS):["show artwork","overlay"];
   const missing=keys.filter(k=>!record.nativeOptions.has(k));record.shadowOptions=new Set(missing);return [...missing.map(k=>'option name '+ARTWORK_CHECKS[k]+' type check default false'),line];
 }
 return [line];
}
function setArtworkOption(record,line){
 if(!record)return false;
 const m=line.trim().match(/^setoption name (Show Artwork|Overlay|Graphics|Artwork) value (true|false)$/i);
 if(!m)return false;
 const name=m[1].toLowerCase(),advertised=record.nativeOptions.has(name);
 // Preserve actual native string/combo/spin values (including literal true/false).
 if(advertised&&record.nativeOptionTypes?.get(name)!=="check")return false;
 if(!advertised&&!record.shadowOptions?.has(name))return false;
 if(!record.viewer&&!historyRequiresOptIn(record.entry)){
   if(advertised&&name==='overlay')record.gestureOverlay=m[2].toLowerCase()==='true';
   return false;
 }
 record.artworkOptions[name]=m[2].toLowerCase()==='true';
 if(name==='overlay')record.gestureOverlay=record.artworkOptions.overlay;
 return !advertised;
}
function gestureArtworkAllowed(record,art){
 if(art===retro&&retro)return true; // Existing native MAME/DOS route owns its gesture contract.
 if(!record)return false;
 const offered=record.nativeOptionTypes?.get("overlay");
 if(offered&&offered!=="check")return false;
 if(record.gestureOverlay===true)return true;
 return false; // Historical profiles explicitly declare their Overlay preference.
}
function refreshInteractive(record,channel){
 const art=battle;if(!art||art.channel!==channel||!record.viewer)return;
 const enabled=explicitArtwork(record);
 if(art.artworkEnabled!==enabled){
  const wasCurrent=currentArtwork()===art, wasVisible=visible;
  if(wasCurrent&&wasVisible)artwork(false);
  if(!enabled){
   art.show(false);art.frame?.remove();art.frame=null;art.ready=false;
   clearInterval(art.timer);art.timer=null;
  }
  art.artworkEnabled=enabled;historyPage=false;
  if(enabled){art.autoOpened=false;if(wasVisible){heritage?.show(false);artwork(true);}}
  else if(wasVisible&&heritage?.channel===channel&&historyArtworkAllowed(record))artwork(true);
 }
 const current=currentArtwork();$('artToggle').disabled=!(current?.artworkEnabled&&current?.metrics?.viewReady);
}
function activeBattle(){return battle?.artworkEnabled===true?battle:null;}
function hasHistoryPage(){const active=activeBattle();return !!active&&!!heritage&&active.channel===heritage.channel;}
function currentArtwork(){return historyPage&&hasHistoryPage()?heritage:activeBattle()||retro||heritage;}
function artworkPager(){const b=$('overlayPage');if(!b)return;b.hidden=!(visible&&hasHistoryPage());const dock=hasHistoryPage()||currentArtwork()?.dockBack===true;$('artworkControls').dataset.dockBack=dock?'1':'0';$('artHost').style.height=dock?'calc(100% - 46px - env(safe-area-inset-bottom,0px))':'100%';if(hasHistoryPage()&&battle.frame)battle.frame.style.display=historyPage?'none':'block';const de=window.picoHeritageLanguage==='de';b.textContent=historyPage?(de?'‹ Engine-Grafik':'‹ Engine Artwork'):(de?'Geschichte ›':'History ›');}
async function artworkLanguage(){try{const s=await window.picoBrowserSnapshot();if(s?.language)window.picoHeritageLanguage=s.language;}catch{}artworkPager();}
async function turnArtworkPage(){if(!visible||!hasHistoryPage())return;currentArtwork().show(false);historyPage=!historyPage;artwork(true);}
// MAME art is a separate readiness path: the selected original core must
// have finished its engine transition AND the renderer must have a view.
// A manual Close is never undone by later frame metrics or another move.
function rememberRetiredMame(session){
 if(session?.mameArtworkEntry&&session.coreArtworkReady)retiredMameArtwork={entry:session.mameArtworkEntry,artwork:session.artworkEnabled,closed:session.autoOpened===true&&!session.visible};
}
function readyMameArtwork(session,reason){
 if(!session?.mameArtworkEntry||session!==retro||session.disposed)return;
 session.coreArtworkReady=true;
 if(reason==='restart'||reason==='restore'){
  if(retiredMameArtwork?.entry===session.mameArtworkEntry&&retiredMameArtwork.artwork&&retiredMameArtwork.closed)session.autoOpened=true;
 }
 retiredMameArtwork=null;
 maybeAutoOpenMame(session);
}
function maybeAutoOpenMame(session){
 if(mameRestoreBlocked||!session?.mameArtworkEntry||session!==retro||currentArtwork()!==session||session.disposed||!session.artworkEnabled||!session.coreArtworkReady||!session.uciArtworkReady||!session.metrics?.viewReady||!document.body.classList.contains('started'))return;
 if(session.autoOpened&&!session.manualForegroundRequested)return;
 session.manualForegroundRequested=false;session.autoOpened=true;
 if(!visible)artwork(true);
}
// Historical and other interactive viewers retain their independent per-load policy.
async function autoOpenArtwork(channel){const art=currentArtwork();if(!art||art===retro||art.channel!==channel||art.autoOpened||!(art===heritage||art===activeBattle()||hasHistoryPage())||!document.body.classList.contains('started'))return;art.autoOpened=true;await artworkLanguage();if(currentArtwork()===art&&!visible)artwork(true);}
function closeHeritage(channel){if(heritage?.channel!==channel)return;if(currentArtwork()===heritage)artwork(false);heritage.dispose();heritage=null;if(!currentArtwork()){$("artToggle").disabled=true;$("artNext").disabled=true;$("overlayNext").hidden=false;}}
function createHeritage(record,channel){const entry=record.entry;if(heritage)closeHeritage(heritage.channel);heritage=new PicoHeritageArtwork(channel,entry,()=>coreBoardMode==='screen'&&!boardBridge&&!$('virtualBoard').checked,()=>currentArtwork()===heritage&&heritage?.channel===channel,()=>{if(currentArtwork()===heritage&&heritage?.channel===channel){log('Heritage artwork unavailable; original game unchanged');artwork(false);}});if(!activeBattle()&&!retro)$('artToggle').disabled=false;}
function refreshOptInHistory(record,channel){
 if(!historyRequiresOptIn(record?.entry))return;
 if(!historyArtworkAllowed(record)){closeHeritage(channel);return;}
 if(!document.getElementById('artHost')||!document.getElementById('artworkPanel'))return;
 if(!heritage||heritage.channel!==channel)createHeritage(record,channel);
 artworkPager();
}
let artworkVisibleOwner=null,artworkVisibilitySerial=0;
function artwork(show){
 const art=currentArtwork();if(!art)return;if(show&&(!art.artworkEnabled||!art.metrics?.viewReady))return;
 if(art.mameArtworkEntry){if(show)art.autoOpened=true;else art.manualForegroundRequested=false;}
 visible=show;$('artworkPanel').style.top='0';document.documentElement.style.setProperty('--art-top','0px');$('artworkControls').hidden=!show;
 const owner=show?art:null;
 if(owner!==artworkVisibleOwner){artworkVisibleOwner=owner;artworkVisibilitySerial++;if(show&&art===retro&&art.missingPreferredArtwork)warnMissingRetroArtwork(art.missingPreferredArtwork);}
 art.show(show);request('artwork_visible',show,artworkVisibilitySerial).catch(e=>log(e.message));$('artToggle').textContent=show?'Hide artwork':'Show artwork';
 if(show)artworkLanguage();else historyPage=false;artworkPager();
 const canCycle=show&&!!art.metrics?.viewCycle;$('artNext').disabled=!canCycle;$('overlayNext').disabled=!canCycle;$('overlayNext').hidden=!canCycle&&(!!battle||!!heritage||isDosEngine(art));
}
function closeBattle(channel){
 if(battle?.channel!==channel)return;
 artwork(false);battle.dispose();battle=null;visible=false;
 $('artToggle').disabled=!(currentArtwork()?.artworkEnabled&&currentArtwork()?.metrics?.viewReady);$('artNext').disabled=true;$('overlayNext').hidden=false;
}
async function mountOriginal(){const r=await request('http','GET','/','');if(r.status!==200)throw Error('Original view failed: '+r.status);
  const base=new URL('./',location.href).href;
  const html=r.body.replace(/<head>/i,`<head><base href="${base}"><meta name="color-scheme" content="light dark"><style>@media (min-width:769px) and (max-width:1100px){.clock-control-row{grid-template-columns:minmax(0,1fr) auto!important;gap:.22rem!important}.clock-control-spacer{display:none!important}.clock-control-main{justify-content:flex-start!important;gap:.18rem!important;min-width:0!important}.clock-control-main .pico-clock-action,.clock-control-right .pico-clock-action{width:clamp(1.7rem,3vw,2.2rem)!important;height:2.2rem!important;font-size:1rem!important}.clock-control-right{gap:.15rem!important}.clock-time-row{font-size:clamp(1rem,2.35vw,1.65rem)!important;letter-spacing:0!important}.clock-time-row .fa{flex-basis:.8rem!important;font-size:.8rem!important}}</style><script src="${base}ui-bridge.js"><\/script>`)
    .replace(/(<script[^>]+src="\/static\/js\/jquery-3\.6\.1\.min\.js"[^>]*><\/script>)/,'$1<script>installPicoAjaxBridge();<\/script>');
  $('ui').srcdoc=inAppFolder(html,base);$('ui').hidden=false;
}
const PRIVATE_KEY_NAME='pico-private-mame-key';
let runtimePrivateKey='';
const LOCAL_MARKER=PICO_CONFIG.localMarker; // edition-specific local-server protocol marker, never a credential
let localLibraryMode=false;
// The packs may come from another server than the app. The service worker sends all /private-… requests there.
const LIBRARY_URL_KEY='pico-library-url';
function libraryUrl(){let own=null;try{own=localStorage.getItem(LIBRARY_URL_KEY)}catch{}return own||PICO_CONFIG.libraryUrl||'';}
async function storeLibrary(){try{await storedAsset('config:library',{url:libraryUrl(),key:pairedKey()})}catch(e){log('Home Server address could not be stored: '+e.message)}}
try{localLibraryMode=localStorage.getItem('pico-local-library-mode')==='1'}catch{}
const LIBRARY_PROBE_TIMEOUT_MS=2000;
async function libraryProbe(path,options,read){
 const controller=new AbortController();let timer;
 try{
  return await Promise.race([
   fetch(path,{...options,signal:controller.signal}).then(read),
   new Promise((_,reject)=>{timer=setTimeout(()=>{controller.abort();reject(Error('Home Server probe timed out'));},LIBRARY_PROBE_TIMEOUT_MS);})
  ]);
 }finally{clearTimeout(timer);}
}
async function checkLocalLibrary(){
 await null;
 // Persist the address in the background. A local catalogue never requires
 // a round trip to the library, even when Wi-Fi itself is still connected.
 await storeLibrary();
 try{const mode=await libraryProbe('/private-library/status',{cache:'no-store',credentials:'same-origin'},async r=>r.ok?(await r.json()).local===true:(r.status===404||r.status===403?false:null));if(mode!==null){localLibraryMode=mode;try{localStorage.setItem('pico-local-library-mode',mode?'1':'0')}catch{}}}catch{}
 return localLibraryMode;
}
const localLibraryReady=checkLocalLibrary();
const fragmentKey=new URLSearchParams(location.hash.slice(1)).get('private');
if(fragmentKey&&/^[A-Za-z0-9_-]{40,64}$/.test(fragmentKey)){
 try{localStorage.setItem(PRIVATE_KEY_NAME,fragmentKey);history.replaceState(null,'',location.pathname+location.search);}catch{}
}
function pairedKey(){if(runtimePrivateKey)return runtimePrivateKey;try{return localStorage.getItem(PRIVATE_KEY_NAME)||fragmentKey||''}catch{return fragmentKey||''}}
function privateKey(){return localLibraryMode?LOCAL_MARKER:pairedKey()}
function installPrivateKey(key){runtimePrivateKey=key;try{localStorage.setItem(PRIVATE_KEY_NAME,key)}catch{}storeLibrary();if(core)core.postMessage({type:'pair-key',key});}
function localAssets(){
 return new Promise((resolve,reject)=>{const rq=indexedDB.open('picochess-original-private-assets',1);rq.onupgradeneeded=()=>rq.result.createObjectStore('files');rq.onsuccess=()=>resolve(rq.result);rq.onerror=()=>reject(rq.error)});
}
async function storedAsset(name,value){
 const db=await localAssets();
 try{return await new Promise((resolve,reject)=>{const tx=db.transaction('files',value?'readwrite':'readonly');const rq=value?tx.objectStore('files').put(value,name):tx.objectStore('files').get(name);let result;rq.onsuccess=()=>result=rq.result;tx.oncomplete=()=>resolve(result);tx.onerror=()=>reject(tx.error);tx.onabort=()=>reject(tx.error);});}finally{db.close();}
}
// Only declared legacy aliases with the exact current content hash may be
// migrated. A cached historical ROM must not be re-downloaded just because
// its storage key was renamed; old keys are retained for predecessor builds.
async function exactLegacyBytes(keys,expected,size=null){if(!expected)return null;for(const key of new Set(keys||[])){if(!key)continue;try{const bytes=await storedAsset(key);if(bytes instanceof ArrayBuffer&&(!Number.isFinite(size)||bytes.byteLength===size)&&await dosDigest(bytes)===expected)return bytes;}catch{}}return null;}
function legacyRomKeysFor(sha){const keys=new Set();if(sha)for(const e of catalog)for(const [name,key] of Object.entries(e.legacyRomKeys||{}))if(e.romDigests?.[name]===sha&&typeof key==='string')keys.add(key);return [...keys];}
async function obtainAsset(name,endpoint,expected,legacyKeys=[]){
 const valid=async data=>!expected||Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('')===expected;
 const own=await PicoOwn.get(endpoint);if(own instanceof ArrayBuffer)return own;
 try{const bytes=await storedAsset(name);if(bytes instanceof ArrayBuffer&&await valid(bytes))return bytes}catch(e){log('Local asset storage unavailable: '+e.message)}
 const legacy=await exactLegacyBytes(legacyKeys.filter(key=>key!==name),expected);if(legacy){try{await storedAsset(name,legacy)}catch(e){log('Legacy asset verified; canonical cache key could not be stored: '+e.message)}return legacy;}
 const key=privateKey();if(!key||(startupBusy&&!previewPaired))return null;
 try{const response=await fetch(endpoint,{headers:{Authorization:'Bearer '+key},cache:'no-store'});if(!response.ok)throw Error('Private asset unavailable ('+response.status+')');const bytes=await response.arrayBuffer();if(!await valid(bytes))throw Error('Private asset checksum mismatch');try{await storedAsset(name,bytes)}catch(e){log('Local asset storage unavailable: '+e.message)}return bytes}catch(e){log(e.message);return null}
}
window.picoDOSArtworkReport=()=>isDosEngine(retro)?{id:retro.privateDosId,ready:retro.metrics?.viewReady,shown:!!retro.visible,fen:retro.fen,frames:retro.count,dims:retro.dims,started:retro.started,syncing:retro.syncing,syncFailed:retro.syncFailed,audio:retro.audioReport?.()}:null;
function rememberPairing(){
 const keyInput=$('privateKey');if(keyInput?.value){const key=keyInput.value.trim();if(/^[A-Za-z0-9_-]{40,64}$/.test(key)){installPrivateKey(key);keyInput.value='';}}
}
let previewPaired=false;
const offlineReadiness=new Map();
let localFamilies=new Set();
function assetFamily(path,meta){return meta?.family||null;}
async function prepareOfflineReadiness(){
 offlineReadiness.clear();localFamilies=new Set();
 const manifest=Object.entries(await previewManifest()),own=new Set(await PicoOwn.paths()),checks=new Map();
 const verify=async([path,e])=>{
  const ownPath='/private-preview/'+path;
  if(own.has(ownPath)){const bytes=await PicoOwn.get(ownPath);return bytes instanceof ArrayBuffer&&bytes.byteLength>0;}
  if(!checks.has(e.sha256))checks.set(e.sha256,(async()=>{const bytes=await storedAsset('preview:'+e.sha256);return bytes instanceof ArrayBuffer&&bytes.byteLength===e.size&&await dosDigest(bytes)===e.sha256;})().catch(()=>false));
  return checks.get(e.sha256);
 };
 const allValid=async list=>{if(!list.length||!navigator.serviceWorker?.controller)return false;for(const e of list){if(!await verify(e))return false;}return true;};
 const groups=new Set(catalog.flatMap(e=>e.offlineProbe?.requireAll||[]));
 for(const group of groups){
  const valid=group==='full-engine-cache'?(FULL_ASSETS.length>0&&(await Promise.all(FULL_ASSETS.map(e=>validPackBytes({...e,cache:true},new Set())))).every(e=>e.valid)):await allValid(manifest.filter(([,e])=>Array.isArray(e.offlineGroups)&&e.offlineGroups.includes(group)));
  offlineReadiness.set(group,valid);
 }
 const families=new Set(catalog.filter(e=>e.offlineProbe?.allowCompleteFamily&&typeof e.offlineFamily==='string').map(e=>e.offlineFamily));
 for(const family of families)if(await allValid(manifest.filter(([path,e])=>assetFamily(path,e)===family)))localFamilies.add(family);
}
function offlineAvailable(entry){
 const p=entry.offlineProbe;
 if(!p||!Array.isArray(p.requireAll)||!p.requireAll.length)return false;
 return p.requireAll.every(g=>offlineReadiness.get(g)===true||(g==='base'&&p.allowCompleteFamily===true&&typeof entry.offlineFamily==='string'&&localFamilies.has(entry.offlineFamily)));
}
async function previewManifest(){
 const r=await fetch('./private-preview-index.json');if(!r.ok)throw Error('Private preview index unavailable');return await r.json();
}
// Templates and styles of the web client ask for /static/…, which is inside the app folder here.
function inAppFolder(html,base){return html.replace(/(["'(=])\/static\//g,(_,c)=>c+base+'static/');}
let pairingTask=null;
function pairPrivatePreview(){
 if(pairingTask)return pairingTask;
 pairingTask=probePrivatePreview().finally(()=>{pairingTask=null;});
 return pairingTask;
}
async function probePrivatePreview(){
 await localLibraryReady;
 previewPaired=false;
 if(localLibraryMode){try{previewPaired=await libraryProbe('/private-library/status',{cache:'no-store',credentials:'same-origin'},async r=>r.ok&&(await r.json()).local===true);}catch{}renderPrivateLibraryStatus();return previewPaired;}
 if(!privateKey()){renderPrivateLibraryStatus();return false;}
 try {
  previewPaired=await libraryProbe('/private-preview/pair',{method:'POST',headers:{Authorization:'Bearer '+privateKey()},cache:'no-store',credentials:'same-origin'},r=>r.status===204);
 } catch(e) {log('Private experimental engines unavailable (offline or Home Server unreachable).')}
 renderPrivateLibraryStatus();return previewPaired;
}
function renderPrivateLibraryStatus(){
 if(localLibraryMode){$('privateLibraryStatus').textContent=previewPaired?'Private Home Server — all local engines, ROMs and artwork available.':'Private Home Server — saved assets remain available offline.';$('pairLibraryOpen').hidden=true;$('pairLibraryTop').hidden=true;return;}
 $('pairLibraryOpen').hidden=false;
 const paired=previewPaired,hasKey=!!privateKey();
 $('privateLibraryStatus').textContent=paired?'Paired — private engines, ROMs and artwork available.':hasKey?'Pairing saved — private assets already downloaded remain available offline. Connect to verify.':'Not paired — pair once to access your private Retro and other engines.';
 $('pairLibraryOpen').textContent=paired?'Private library paired / re-pair':'Pair private library';
 $('pairLibraryTop').hidden=paired;
}
function openPrivateLibraryDialog(){
 if(localLibraryMode)return;
 $('pairLibraryCode').value='';$('pairLibraryDialogStatus').textContent='';$('privateLibraryDialog').showModal();
}
$('pairLibraryOpen').addEventListener('click',openPrivateLibraryDialog);
$('pairLibraryTop').addEventListener('click',openPrivateLibraryDialog);
$('pairLibraryCancel').addEventListener('click',()=>$('privateLibraryDialog').close());
$('pairLibraryForm').addEventListener('submit',async e=>{
 e.preventDefault();const input=$('pairLibraryCode'),status=$('pairLibraryDialogStatus'),button=$('pairLibrarySubmit');const code=input.value.replace(/\s/g,'');
 if(!/^[0-9]{8}$/.test(code)){status.textContent='Enter the eight-digit code from your Home Server.';return;}
 button.disabled=true;status.textContent='Pairing…';try{
  const r=await fetch('/private-library/pair-code',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code}),cache:'no-store',credentials:'same-origin'});
  if(!r.ok)throw Error(r.status===403?'Invalid, expired or already used code. Generate a new code on your Home Server.':'Private Home Server pairing unavailable.');
  const {key}=await r.json();if(!/^[A-Za-z0-9_-]{40,64}$/.test(key||''))throw Error('Invalid pairing response.');
  installPrivateKey(key);input.value='';await catalogReady;if(pairingTask)await pairingTask;if(!await pairPrivatePreview())throw Error('Pairing saved, but Home Server verification failed.');
  status.textContent='Device paired. Your private library is now available.';$('privateLibraryDialog').close();
 }catch(err){status.textContent=String(err.message||err)}finally{button.disabled=false;}
});

function warnMissingRetroArtwork(name){
 const de=window.picoBrowserLanguage()==='de';
 notifyError(name+': '+(de?'Gewünschtes Artwork nicht verfügbar. Das interne MAME-Layout bleibt spielbar; bei Verbindung zum Heimserver kann das Artwork erneut geladen werden.':'Preferred artwork unavailable. The internal MAME layout remains playable; reconnect to the Home Server to load the artwork.'));
}
async function assetsFor(entry,manual=false,artworkEnabled=false){
 const cacheId=entry.id+':'+(artworkEnabled?'artwork':'headless');
 if(!manual&&retroAssets.has(cacheId))return retroAssets.get(cacheId);
 const task=(async()=>{
  const roms={};
  for(const name of entry.romArchives){
   const legacy=entry.legacyRomKeys?.[name]||null;
   const storedName=entry.romDigests?.[name]?'rom:sha256:'+entry.romDigests[name]:(legacy||'rom:'+name);
   const ownPath=entry.own===true?entry.ownRomPaths?.[name]:null;const bytes=(ownPath?await PicoOwn.get(ownPath):null)||await obtainAsset(storedName,'/private-mame/roms/'+name,entry.romDigests?.[name],legacyRomKeysFor(entry.romDigests?.[name]));
   if(!(bytes instanceof ArrayBuffer))throw Error(entry.name+' needs the ROM set '+name+'. Load it from a file on the start page, or connect to your Home Server.');
   roms[name]=bytes;
  }
  const art=artworkEnabled&&entry.artworkArchive?((entry.own===true&&entry.ownArtworkPath?await PicoOwn.get(entry.ownArtworkPath):null)||await obtainAsset(entry.artworkDigest?'art:sha256:'+entry.artworkDigest:'art:'+entry.artworkArchive,'/private-mame/artwork/'+entry.artworkArchive,entry.artworkDigest)):null;
  // The explicitly selected Novag artwork carries only four original PCM
  // samples. Cache them by exact digest on a paired manual start; an unavailable
  // sample never disables the engine or its artwork. The audio provider reports
  // an actual playback/load failure separately when sound is enabled.
  if(manual&&artworkEnabled&&art&&entry.driver==='robotadv'&&previewPaired){
   try{
    const index=await previewManifest();
    await Promise.all(['motor','lift','grip','release'].map(async name=>{
     const path='retro-robotadv-sound/'+name+'.wav',meta=index[path];
     if(!meta?.sha256)throw Error('Missing Novag sample index: '+name);
     const bytes=await obtainAsset('preview:'+meta.sha256,'/private-preview/'+path,meta.sha256);
     if(!(bytes instanceof ArrayBuffer)||bytes.byteLength!==meta.size||await dosDigest(bytes)!==meta.sha256)throw Error('Novag sample unavailable: '+name);
    }));
   }catch(e){log('Novag offline mechanical samples: '+String(e?.message||e));}
  }
  if(artworkEnabled&&entry.artworkArchive&&!art)warnMissingRetroArtwork(entry.name);
  if($('assetStatus'))$('assetStatus').textContent=entry.name+(art?' ROM and artwork ready':' ROM ready (no external artwork)');
  return {roms,art};
 })();
 // Keep only one staged Retro bundle in memory; all verified assets remain in IndexedDB.
 retroAssets.clear();retroAssets.set(cacheId,task);
 try{return await task}catch(e){retroAssets.delete(cacheId);throw e;}
}
let offlineAbort=null,packRemovalBusy=false,startupBusy=false,updateLocked=false,catalogLoaded=false;
const mutationBusy=()=>!!(offlineAbort||dosBatchPromise||packRemovalBusy||startupBusy||updateLocked||core);
function refreshLifecycleControls(){
 if($('start'))$('start').disabled=!catalogLoaded||mutationBusy();
 if($('ownFiles'))$('ownFiles').disabled=mutationBusy();
 if($('ownRemove'))$('ownRemove').disabled=mutationBusy();
 if($('libraryUrlSave'))$('libraryUrlSave').disabled=mutationBusy();
}
window.picoBrowserSetUpdateLock=value=>{updateLocked=!!value;refreshPackSelection();};
const PACK_GROUPS=Object.freeze(Object.fromEntries(PICO_CONFIG.packs.map(p=>[p.id,p])));
const PACK_REST=PICO_CONFIG.packs.find(p=>p.rest).id;
const packId=id=>PACK_GROUPS[id]?id:PACK_REST;
const PACK_DOS=packId('keepDos'),PACK_MEDIA=packId('keepOther');
for(const p of PICO_CONFIG.packs){
 if(p.section)$('enginePackSelections').append(Object.assign(document.createElement('h3'),{textContent:p.section}));
 const row=document.createElement('label'),box=Object.assign(document.createElement('input'),{type:'checkbox',id:p.id,checked:!!p.required,disabled:!!p.required});
 row.append(box,' '+p.label);$('enginePackSelections').append(row);
}
$('libraryNote').textContent=PICO_CONFIG.libraryNote;
const PACK_REMOVED_KEY='picochess.browser.removedEnginePacks.v1';
function packGroupFor(e){return (typeof e.packGroup==='string'&&PACK_GROUPS[e.packGroup]?e.packGroup:null)||(PICO_CONFIG.packs.find(p=>p.manufacturers?.includes(e.manufacturer))||PICO_CONFIG.packs.find(p=>p.category&&p.category===e.category||p.kind&&p.kind===e.kind))?.id||PACK_REST;}
function readRemovedPacks(){try{const a=JSON.parse(localStorage.getItem(PACK_REMOVED_KEY)||'[]');return new Set(Array.isArray(a)?a.filter(id=>PACK_GROUPS[id]?.engine&&!PACK_GROUPS[id].required):[]);}catch{return new Set();}}
let removedPacks=readRemovedPacks();
function writeRemovedPacks(next){localStorage.setItem(PACK_REMOVED_KEY,JSON.stringify([...next].sort()));removedPacks=next;}
function requiredEngine(e){return e.requiredBuiltin===true||e.buildAlwaysRequired===true||['default-opponent','tutor'].includes(e.engineRole);}
function roleEngine(role){return catalog.find(e=>e.engineRole===role&&requiredEngine(e));}
function enabledPackEngine(e){return requiredEngine(e)||e.own===true||!removedPacks.has(packGroupFor(e));}
function renderEngineChoices(){
 const prior=$('engine').value,groups=new Map(),entries=catalog.filter(enabledPackEngine);
 for(const e of entries){const label=e.menuGroup||(e.heritageCard?'Historical / '+(e.manufacturer||'Other'):e.category==='retro'?'Retro / MAME':e.category==='modern'?(e.manufacturer||'Other Modern Engines'):e.manufacturer||'Special Engines');if(!groups.has(label)){const g=document.createElement('optgroup');g.label=label;groups.set(label,g)}groups.get(label).append(new Option(e.name,e.id))}
 $('engine').replaceChildren(...groups.values());try{const saved=JSON.parse(loadPreferences()).engine;if(saved?.enabled){const match=entries.find(e=>String(saved.value).endsWith('/'+e.file));if(match){$('engine').value=match.id;return}}}catch{}if(entries.some(e=>e.id===prior))$('engine').value=prior;else $('engine').value=roleEngine('default-opponent')?.id||entries[0]?.id||'';
}
window.picoBrowserUpdateBusy=()=>!!(offlineAbort||dosBatchPromise||packRemovalBusy||startupBusy);
function eligibleEnginePacks(){return [...($('enginePackSelections')?.querySelectorAll('input[type="checkbox"]')||[])].filter(e=>!e.matches(':disabled')&&!e.closest('[hidden],[aria-hidden="true"],[aria-disabled="true"]')&&e.getClientRects().length>0&&getComputedStyle(e).visibility==='visible');}
function selectedPackIds(){return new Set(eligibleEnginePacks().filter(e=>e.checked).map(e=>e.id));}
function refreshPackSelection(){const choices=eligibleEnginePacks(),count=choices.filter(e=>e.checked).length,busy=mutationBusy();if($('packSelectionCount'))$('packSelectionCount').textContent=`${count} of ${choices.length} selected`;if($('selectAllPacks'))$('selectAllPacks').disabled=busy||choices.length===0||count===choices.length;if($('clearPackSelection'))$('clearPackSelection').disabled=busy||count===0;if($('removeSelectedPacks'))$('removeSelectedPacks').disabled=busy||count===0;if($('prepareOffline'))$('prepareOffline').disabled=busy||count===0;refreshLifecycleControls();}
function chooseEnginePacks(checked){if(mutationBusy())return;for(const e of eligibleEnginePacks())e.checked=checked;refreshPackSelection();}
$('selectAllPacks')?.addEventListener('click',()=>chooseEnginePacks(true));$('clearPackSelection')?.addEventListener('click',()=>chooseEnginePacks(false));$('enginePackSelections')?.addEventListener('change',refreshPackSelection);$('offlineLibrary')?.addEventListener('toggle',refreshPackSelection);
const packStatusIds=Object.keys(PACK_GROUPS);let packStatusGeneration=0;
function packBadge(id,text,state='checking'){
 const input=$(id);if(!input)return;let badge=$('packStatus-'+id);if(!badge){badge=document.createElement('span');badge.className='packStatus';badge.id='packStatus-'+id;input.parentElement.append(badge);input.setAttribute('aria-describedby',badge.id);}
 badge.textContent=(removedPacks.has(id)?'Removed from menu · ':'')+text;badge.dataset.state=state;
}
async function packStoredKeys(){const db=await localAssets();try{return await new Promise((ok,no)=>{const tx=db.transaction('files','readonly'),rq=tx.objectStore('files').getAllKeys();rq.onsuccess=()=>ok(new Set(rq.result));rq.onerror=()=>no(rq.error);});}finally{db.close();}}
const FULL_ASSETS=PICO_CONFIG.cachedEngineAssets||[];
async function packStatusExpected(keys,{background=false}={}){
 const groups=new Map(packStatusIds.map(id=>[id,new Map()])),owners=new Map(),familyOwners=new Map();
 const add=(id,e)=>{id=packId(id);if(!PACK_GROUPS[id]||!e.sha256||!/^[a-f0-9]{64}$/.test(e.sha256))throw Error('Invalid pack asset mapping');if(!groups.get(id))throw Error('Missing pack mapping');groups.get(id).set(e.key,e);if(!owners.has(e.key))owners.set(e.key,new Set());owners.get(e.key).add(id)};
 const fetchJson=async url=>{const r=await fetch(url);if(!r.ok)throw Error('Pack metadata unavailable');return r.json();};
 for(const e of catalog){if(e.own)continue;const id=packGroupFor(e);if(e.kind==='python'&&!e.pgnAudioSync&&!e.privatePreview)add(id,{key:'historic:'+e.id+':'+e.sourceDigest,sha256:e.sourceDigest,url:'/private-historic/'+e.pythonSource,label:e.name});if(e.kind==='retro'){for(const name of e.romArchives){const sha=e.romDigests?.[name];add(id,{key:'rom:sha256:'+sha,sha256:sha,url:'/private-mame/roms/'+name,legacyKeys:legacyRomKeysFor(sha),label:e.name+' ROM'});}if(e.artworkArchive){const sha=e.artworkDigest;add(id,{key:'art:sha256:'+sha,sha256:sha,url:'/private-mame/artwork/'+e.artworkArchive,label:e.name+' artwork'});}}}
 for(const [path,e] of Object.entries(await previewManifest())){if(e.packageOmitted===true)continue;const mapped=e.packageOwners;if(!Array.isArray(mapped)||!mapped.length)throw Error('Unassigned engine asset: '+path);for(const id of new Set(mapped))add(id,{key:'preview:'+e.sha256,sha256:e.sha256,size:e.size,url:'/private-preview/'+path,label:path});}
 const dos=await dosManifest();for(const [id,a] of Object.entries(dosPackAdapters)){const e=dos[id];if(e)add('keepDos',{key:a.key,sha256:e.sha256,size:e.size,dos:true,label:dosRegistry[id].name});}
 for(const [id,e] of Object.entries(await fetchJson('./private-books.json')))add('keepBooks',{key:'book:'+e.name+':'+e.sha256,sha256:e.sha256,size:e.size,url:'/private-books/'+e.name,label:e.name,bookName:e.name});
 for(const [id,e] of Object.entries(await fetchJson('./private-voices.json')))add('keepVoices',{key:'voice:'+id+':'+e.sha256,sha256:e.sha256,size:e.size,url:'/private-voices/'+e.name,legacyUrls:(e.legacyNames||[]).map(n=>'/private-voices/'+n),legacyVersions:(e.legacyVersions||[]).map(v=>({key:'voice:'+id+':'+v.sha256,sha256:v.sha256,size:v.size})),label:id,voiceId:id});
 for(const e of FULL_ASSETS){for(const owner of e.owners||[])add(owner.group,{...e,label:owner.label,cache:true});}
 let media=null;try{media=await storedAsset('media:manifest:v1');}catch{}if(privateKey())try{const path='/private-media/manifest.json?schema=3',options={headers:{Authorization:'Bearer '+privateKey()},cache:'no-store'},read=r=>r.ok?r.json():null;const latest=await libraryProbe(path,options,read);if(latest)media=latest;}catch{};
 let mediaKnown=false;if(media?.version===1&&media.pgn_games&&media.pgn_audio&&media.battle){mediaKnown=true;for(const group of ['pgn_games','pgn_audio','pgn_indexes','battle'])for(const [name,e] of Object.entries(media[group]||{}))add('keepOther',{key:'media:sha256:'+e.sha256,sha256:e.sha256,size:e.size,media:true,url:PrivateMedia.route(group,name),label:name});}
 return {groups,owners,mediaKnown};
}
const packSize=n=>n>=1e9?(n/1e9).toFixed(2)+' GB':n>=1e6?(n/1e6).toFixed(1)+' MB':(n/1e3).toFixed(1)+' kB';
async function validPackBytes(e,keys){
 const own=!!(e.url&&keys.has('own:'+e.url)||e.legacyUrls?.some(url=>keys.has('own:'+url)));
 // Existing explicitly loaded own files remain playable. For voices also
 // verify the managed package separately so custom/older versions never
 // masquerade as a complete current official download.
 if(own&&!e.voiceId)return {valid:true,length:0,own:true,official:false};
 const verify=async(data,entry)=>data instanceof ArrayBuffer&&(!Number.isFinite(entry.size)||data.byteLength===entry.size)&&await dosDigest(data)===entry.sha256;
 try{let data;if(e.cache){for(const name of await caches.keys()){const r=await (await caches.open(name)).match(e.key.slice(6));if(r?.ok){data=await r.arrayBuffer();if(await verify(data,e))return {valid:true,length:data.byteLength,official:true,own};}}}
 else if(keys.has(e.key)){data=await storedAsset(e.key);if(await verify(data,e))return {valid:true,length:data.byteLength,official:true,own};}}catch{}
 if(own)return {valid:true,length:0,own:true,official:false};
 const alias=await exactLegacyBytes((e.legacyKeys||[]).filter(key=>keys.has(key)),e.sha256,e.size);if(alias)return {valid:true,length:alias.byteLength,official:true,legacyAlias:true};
 for(const legacy of e.legacyVersions||[]){if(!keys.has(legacy.key))continue;try{if(await verify(await storedAsset(legacy.key),legacy))return {valid:false,length:0,legacy:true};}catch{}}
 return {valid:false,length:0};
}
async function refreshOfflinePackStatus(){
 if(mutationBusy()||document.hidden)return;
 const generation=++packStatusGeneration,active=()=>generation===packStatusGeneration&&!mutationBusy()&&!document.hidden;
 for(const id of packStatusIds)packBadge(id,id==='keepStandard'?'Built in · required':'Checking…',id==='keepStandard'?'downloaded':'checking');
 try{
  const keys=await packStoredKeys(),{groups,mediaKnown}=await packStatusExpected(keys,{background:true});if(!active())return;const results=new Map();
  for(const [id,items] of groups){
   if(!active())return;if(id==='keepStandard')continue;if(id===PACK_MEDIA&&!mediaKnown&&privateKey()){packBadge(id,'Connect to check all media','unknown');continue;}
   if(!items.size){const own=catalog.filter(e=>e.own&&packGroupFor(e)===id).length;packBadge(id,own?own+(own===1?' own engine':' own engines'):'Nothing offered by this server',own?'downloaded':'not');continue;}let saved=0,bytes=0,own=0,official=0,legacy=0;
   for(const e of items.values()){if(!active())return;if(!results.has(e.key)){results.set(e.key,await validPackBytes(e,keys));if(keys.has(e.key))await new Promise(r=>setTimeout(r,0));}const r=results.get(e.key);if(r.valid){saved++;bytes+=r.length;if(r.own)own++;if(r.official)official++;}if(r.legacy)legacy++;}
   if(!active())return;
   const suffix=(own?' · '+own+' own version(s)':'')+(legacy?' · '+legacy+' earlier pack(s)':'');
   if(saved===items.size)packBadge(id,((official===items.size?'Downloaded':'Ready · current downloads incomplete')+' · '+packSize(bytes)+suffix),'downloaded');else if(saved>0||legacy>0)packBadge(id,`Partial · ${saved}/${items.size} files · ${packSize(bytes)}`+suffix,'partial');else packBadge(id,'Not downloaded','not');
  }
 }catch(e){if(active())for(const id of packStatusIds)if($('packStatus-'+id)?.dataset.state==='checking')packBadge(id,'Unable to check','unknown');}
}
window.picoOfflinePackStatusRefresh=refreshOfflinePackStatus;
async function saveOfflineAsset(job,signal){
 let bytes=null;try{bytes=await storedAsset(job.key)}catch{}if(bytes instanceof ArrayBuffer&&(!Number.isFinite(job.size)||bytes.byteLength===job.size)&&await dosDigest(bytes)===job.sha256)return;
 const legacy=await exactLegacyBytes((job.legacyKeys||[]).filter(key=>key!==job.key),job.sha256,job.size);if(legacy){try{await storedAsset(job.key,legacy)}catch(e){log('Legacy asset verified; canonical cache key could not be stored: '+e.message)}return;}
 const key=privateKey();if(!key)throw Error('Open your private Home Server first.');const r=await fetch(job.url,{headers:{Authorization:'Bearer '+key},cache:'no-store',signal});if(!r.ok)throw Error(job.label+' unavailable ('+r.status+')');bytes=await r.arrayBuffer();if((Number.isFinite(job.size)&&bytes.byteLength!==job.size)||await dosDigest(bytes)!==job.sha256)throw Error(job.label+' checksum mismatch');await storedAsset(job.key,bytes);
}
async function removeExactCachePath(key){const path=key.slice(6);if(!FULL_ASSETS.some(e=>e.key===key))throw Error('Refusing to remove core application cache');for(const n of await caches.keys())if((n.startsWith('pico-ios-release-')||n.startsWith('pico-original-preview-'))&&n.endsWith('::'+encodeURIComponent(new URL('./',location.href).href)))await (await caches.open(n)).delete(path);}
async function saveFullAsset(e,signal){if((await validPackBytes(e,new Set())).valid)return;await removeExactCachePath(e.key);await navigator.serviceWorker.ready;if(!navigator.serviceWorker.controller)throw Error('Application cache is not ready yet; please try again.');const r=await fetch(e.key.slice(6),{cache:'no-store',signal});if(!r.ok)throw Error('Stockfish download failed.');try{await r.body?.cancel()}catch{}if(!(await validPackBytes(e,new Set())).valid)throw Error('Stockfish checksum/cache mismatch');}
$('prepareOffline')?.addEventListener('click',async()=>{
 if(mutationBusy())return;await catalogReady;if(mutationBusy())return;rememberPairing();const selected=selectedPackIds();if(!selected.size)return;
 const controller=new AbortController();offlineAbort=controller;++packStatusGeneration;for(const id of selected)packBadge(id,'Downloading…','checking');$('cancelOffline').disabled=false;refreshPackSelection();
 const progress=$('offlineProgress');try{
  if(!await acquireSessionLock())throw Error('PicoChess is running or changing packages in another window. Close it before downloading packs.');
  const keys=await packStoredKeys(),{groups}=await packStatusExpected(keys),jobs=new Map();let dos=false,media=false;
  for(const id of selected){for(const e of groups.get(id).values()){if(e.dos)dos=true;else if(e.media)media=true;else jobs.set(e.key,e);}if(id===PACK_MEDIA&&privateKey()&&catalog.some(e=>e.pgnAudioSync===true))media=true;}
  if(navigator.storage?.persist)try{await navigator.storage.persist()}catch{}
  let i=0;for(const job of jobs.values()){if(controller.signal.aborted)throw new DOMException('Cancelled','AbortError');progress.textContent=`${++i} / ${jobs.size} — ${job.label}`;if(job.cache)await saveFullAsset(job,controller.signal);else await saveOfflineAsset(job,controller.signal);}
  if(dos)await installDosPack(null,controller.signal,msg=>progress.textContent=msg);
  if(media)await PrivateMedia.prepare(['pgn_games','pgn_audio','pgn_indexes','battle'],privateKey(),{signal:controller.signal,progress:(done,total,group,name)=>{progress.textContent=done+' / '+total+' — Local media '+(name||'saved')}});
  if(controller.signal.aborted)throw new DOMException('Cancelled','AbortError');const next=new Set([...removedPacks].filter(id=>!selected.has(id)));writeRemovedPacks(next);renderEngineChoices();progress.textContent='Selected packs are saved and enabled on this device. Offline use is ready.';
 }catch(e){progress.textContent=e.name==='AbortError'||e.message==='Cancelled'?'Cancelled. Already saved items are retained.':String(e.message||e);log(progress.textContent)}
 finally{freeSessionLock();offlineAbort=null;$('cancelOffline').disabled=true;refreshPackSelection();refreshOfflinePackStatus()}
});
$('cancelOffline')?.addEventListener('click',()=>offlineAbort?.abort());
async function protectedResourceKeys(groups){const preserve=new Set();let prefs={};try{prefs=JSON.parse(loadPreferences())}catch{};const book=prefs.book?.value?.split('/').pop();for(const e of groups.get('keepBooks').values())if(e.bookName==='a-nobook.bin'||e.bookName===book)preserve.add(e.key);const voices=new Set(['en:christina',prefs['computer-voice']?.value,prefs['user-voice']?.value]);const selected=prefs['narrator-voice']?.value,narrators=new Set(selected==='duo_yasser_john'?['yasser','zugaddict']:selected==='duo_danny_nicole'?['danny','nicole']:[selected]);const r=await fetch('./narrator-packs.json');if(!r.ok)throw Error('Cannot verify current Narrator bank ownership');const n=await r.json();for(const id of narrators)if(n[id]?.sha256)preserve.add('preview:'+n[id].sha256);for(const e of groups.get('keepVoices').values())if(voices.has(e.voiceId))preserve.add(e.key);return preserve;}
async function deletePackIdb(keys){if(!keys.length)return;const db=await localAssets();try{await new Promise((ok,no)=>{const tx=db.transaction('files','readwrite');tx.oncomplete=ok;tx.onerror=()=>no(tx.error);tx.onabort=()=>no(tx.error||Error('Removal cancelled'));for(const key of keys)tx.objectStore('files').delete(key);});}finally{db.close();}}
async function removeSelectedPacks(){
 const progress=$('offlineProgress');if(mutationBusy()){progress.textContent='Finish the import or stop PicoChess before removing packs.';return false;}await catalogReady;if(mutationBusy())return false;const selected=selectedPackIds();if(!selected.size)return false;
 const titles=[...selected].map(id=>PACK_GROUPS[id].name);let savedEngine='';try{savedEngine=JSON.parse(loadPreferences()).engine?.value||''}catch{}const saved=catalog.find(e=>savedEngine.endsWith('/'+e.file));const fallback=saved&&selected.has(packGroupFor(saved))?' The saved engine is in a selected pack; next Start will use the built-in default opponent unless it is required.':'';
 if(!confirm('Remove these packs from this device?\n\n'+titles.join('\n')+'\n\nShared files, built-in engines, active book/voices, personal games and settings will be kept.'+fallback))return false;
 packRemovalBusy=true;++packStatusGeneration;refreshPackSelection();progress.textContent='Checking pack ownership…';let previous=new Set(removedPacks),stateWritten=false;
 try{
  if(!await acquireSessionLock())throw Error('PicoChess is running or changing packages in another window. Close it before removing packs.');
  const keys=await packStoredKeys(),{groups,owners,mediaKnown}=await packStatusExpected(keys);if(selected.has(PACK_MEDIA)&&!mediaKnown&&[...keys].some(k=>typeof k==='string'&&k.startsWith('media:sha256:')))throw Error('Connect to Home Server to verify ownership of PGN/Battle media before removing this pack.');
  const next=new Set(previous);for(const id of selected)if(PACK_GROUPS[id].engine&&!PACK_GROUPS[id].required)next.add(id);
  const protectedKeys=await protectedResourceKeys(groups),idb=[],cache=[];let retained=0;const candidates=new Map();for(const id of selected)for(const e of groups.get(id).values())candidates.set(e.key,e);
  for(const [key,e] of candidates){if(protectedKeys.has(key)||[...owners.get(key)].some(id=>!selected.has(id)&&!next.has(id))){if(keys.has(key))retained++;continue;}if(e.cache)cache.push(key);else if(keys.has(key))idb.push(key);if(e.url&&keys.has('own:'+e.url)||e.legacyUrls?.some(url=>keys.has('own:'+url))||e.legacyKeys?.some(key=>keys.has(key)))retained++;}
  // Persist the disabled catalogue first. If deletion fails, restore it. A
  // crash between operations can only retain extra bytes, never expose a
  // partly removed engine. IDB deletion is a single atomic transaction.
  writeRemovedPacks(next);stateWritten=true;try{await deletePackIdb(idb);}catch(e){writeRemovedPacks(previous);stateWritten=false;throw e;}
  let cacheFailures=0;for(const key of cache)try{await removeExactCachePath(key)}catch{cacheFailures++;}
  if(selected.has(PACK_DOS))for(const a of Object.values(dosPackAdapters))a.remember(null);
  renderEngineChoices();progress.textContent=`${[...selected].some(id=>PACK_GROUPS[id].engine)?'Selected engine packs removed from the menu.':'Selected download resources removed.'} ${idb.length} saved files removed; shared/active files retained (${retained}).`+(cacheFailures?' Some optional cached files could not be removed.':'');return true;
 }catch(e){if(stateWritten)renderEngineChoices();progress.textContent='Removal not completed: '+String(e.message||e);return false;}
 finally{freeSessionLock();packRemovalBusy=false;refreshPackSelection();refreshOfflinePackStatus()}
}
$('removeSelectedPacks')?.addEventListener('click',removeSelectedPacks);
if(PICO_CONFIG.engineCleanupEvidence){
// Owner-private, explicitly invoked, content-addressed obsolete-engine sweep.
// This does not alter catalog visibility, preferences, downloads, own files,
// ROMs, art, voices, books, games, CacheStorage, or any unnamed key.
const engineCleanupEvidence=PICO_CONFIG.engineCleanupEvidence;

let engineCleanupReview=null;
const engineCleanupGerman=String(navigator.language||'en').toLowerCase().startsWith('de');
const ecText=(de,en)=>engineCleanupGerman?de:en;
const ecBox=document.createElement('section');ecBox.style.cssText='margin-top:14px;padding-top:12px;border-top:1px solid #c7c7c7';
const ecCheck=Object.assign(document.createElement('button'),{id:'engineCleanupCheck',type:'button',textContent:ecText('Engine-Paket-Altlasten prüfen','Check old engine package files')});
const ecApply=Object.assign(document.createElement('button'),{id:'engineCleanupConfirm',type:'button',disabled:true,textContent:ecText('Bestätigen: alte verwaltete Engine-Dateien entfernen','Confirm: remove obsolete managed engine files')});ecApply.style.cssText='margin-top:8px;color:#8b372d;border-color:#a45448';
const ecInfo=Object.assign(document.createElement('p'),{id:'engineCleanupStatus',textContent:ecText('Nur freiwillige, einmalige Prüfung eindeutig veralteter verwalteter Engine-Dateien. Eigene Dateien, ROMs, Artworks, Bücher, Stimmen und Partien bleiben erhalten.','Optional one-time check of proven obsolete managed engine files only. Own files, ROMs, artwork, books, voices and games are kept.')});ecInfo.setAttribute('role','status');ecBox.append(ecCheck,document.createElement('br'),ecApply,ecInfo);$('offlineProgress').insertAdjacentElement('afterend',ecBox);
const ecBusy=mutationBusy;
const ecBlocked=()=>{ecInfo.textContent=ecText('Bitte zuerst die laufende Partie bzw. den Download/Import abschließen.','Finish the running game or download/import first.');};
async function ecCurrentKeep(){
 const fetchBytes=async(path)=>{
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),8000);
  try{
   let response;try{response=await fetch(path+'?pico-cleanup-proof=1',{cache:'no-store',signal:controller.signal});}catch{const e=Error('Home Server unavailable');e.cleanupTransport=true;throw e;}
   if(!response.ok){const e=Error('Home Server check unavailable');e.cleanupTransport=true;e.httpStatus=response.status;throw e;}
   try{return await response.arrayBuffer();}catch{const e=Error('Home Server unavailable');e.cleanupTransport=true;throw e;}
  }finally{clearTimeout(timer);}
 };
 const [version,index,cat]=await Promise.all([fetchBytes('./version.json'),fetchBytes('./private-preview-index.json'),fetchBytes('./engine-catalog.json')]);
 const decode=b=>JSON.parse(new TextDecoder().decode(b));let checkedVersion,checkedIndex,checkedCatalog;
 try{checkedVersion=decode(version);checkedIndex=decode(index);checkedCatalog=decode(cat);}catch{throw Error(ecText('Die Serverdaten für die Altlastenprüfung sind ungültig. Kein Löschen.','The Home Server cleanup data is invalid. Nothing removed.'));}
 if(checkedVersion?.version!==engineCleanupEvidence.version||await dosDigest(index)!==engineCleanupEvidence.index_sha256||await dosDigest(cat)!==engineCleanupEvidence.catalog_sha256)throw Error(ecText('Server- oder Katalogversion passt nicht zur geprüften Altlastenliste. Kein Löschen.','Server or catalog version differs from the checked obsolete-file list. Nothing removed.'));
 const keep=new Set([...Object.values(checkedIndex).map(e=>'preview:'+e.sha256),...engineCleanupEvidence.extra_current_preview_sha256.map(h=>'preview:'+h)]);
 for(const e of checkedCatalog)if(e.kind==='python'&&!e.pgnAudioSync&&!e.privatePreview&&e.sourceDigest)keep.add('historic:'+e.id+':'+e.sourceDigest);
 return keep;
}
async function ecLocalRead(work){
 try{return await work();}catch{throw Error(ecText('Der lokale Engine-Speicher konnte nicht geprüft werden. Bitte erneut prüfen. Nichts gelöscht.','The local engine storage could not be checked. Please retry. Nothing removed.'));}
}
async function ecInventory(){
 let keep;try{keep=await ecCurrentKeep();}catch(error){
  if(!error?.cleanupTransport)throw error;
  // Offline only: inspect local keys, not their payloads. The known candidate
  // map is NOT a current-server proof. Never confirm or delete in this state.
  const keys=await ecLocalRead(packStoredKeys),potential=[...keys].filter(k=>typeof k==='string'&&Object.prototype.hasOwnProperty.call(engineCleanupEvidence.candidates,k)).length;
  return {victims:[],invalid:0,unknown:0,bytes:0,proofUnavailable:true,httpStatus:error.httpStatus||0,potential};
 }
 const keys=await ecLocalRead(packStoredKeys),victims=[];let invalid=0,unknown=0;
 for(const key of keys){
  if(typeof key!=='string'||(!key.startsWith('preview:')&&!key.startsWith('historic:'))||keep.has(key))continue;
  if(!Object.prototype.hasOwnProperty.call(engineCleanupEvidence.candidates,key)){unknown++;continue;}
  const e=engineCleanupEvidence.candidates[key],data=await ecLocalRead(()=>storedAsset(key));
  if(!(data instanceof ArrayBuffer)||data.byteLength>150*1024*1024||(Number.isInteger(e.size)&&data.byteLength!==e.size)||await dosDigest(data)!==e.sha256){invalid++;continue;}
  victims.push({key,size:data.byteLength,sha256:e.sha256,label:e.label});
 }
 victims.sort((a,b)=>a.key.localeCompare(b.key));
 return {victims,invalid,unknown,bytes:victims.reduce((n,x)=>n+x.size,0)};
}
function ecDescribe(plan){
 if(plan.proofUnavailable){
  const local=plan.potential?ecText(`${plan.potential} ${plan.potential===1?'mögliche Altlast':'mögliche Altlasten'} im lokalen Speicher gefunden.`,`${plan.potential} potential obsolete-file ${plan.potential===1?'entry':'entries'} found in local storage.`):ecText('Keine bekannten Altlasten-Einträge im lokalen Speicher gefunden.','No known obsolete-file entries found in local storage.');
  const reason=plan.httpStatus?ecText(`Heimserver-Abgleich derzeit nicht möglich (HTTP ${plan.httpStatus}).`,`Home Server verification is currently unavailable (HTTP ${plan.httpStatus}).`):ecText('Heimserver derzeit nicht erreichbar.','Home Server is currently unreachable.');
  ecInfo.textContent=local+' '+reason+' '+ecText('Für die vollständige Prüfung den Heimserver starten und erneut prüfen. Nichts gelöscht.','Start the Home Server and check again to complete verification. Nothing removed.');ecApply.disabled=true;return;
 }
 const n=plan.victims.length,extra=plan.unknown+plan.invalid;
 if(n===0){ecInfo.textContent=ecText(`Keine exakt belegten Altlasten gefunden (0 Dateien). ${extra} weitere nicht als veraltet belegte verwaltete Schlüssel bleiben unverändert.`,`No confirmed obsolete engine files found (0 files). ${extra} other unproven managed keys are unchanged.`);ecApply.disabled=true;return;}
 ecInfo.textContent=ecText(`${n} exakt belegte, veraltete Engine-Dateien: ${plan.bytes.toLocaleString('de-DE')} Bytes (${(plan.bytes/1e6).toFixed(2)} MB). ${extra} weitere nicht als veraltet belegte verwaltete Schlüssel bleiben unverändert. Aktuelle und eigene Dateien bleiben erhalten.`,` ${n} confirmed obsolete engine files: ${plan.bytes.toLocaleString('en-US')} bytes (${(plan.bytes/1e6).toFixed(2)} MB). ${extra} other unproven managed keys are unchanged. Current and own files are preserved.`);
 ecApply.disabled=n===0;
}
function ecSame(a,b){return !a.proofUnavailable&&!b.proofUnavailable&&JSON.stringify(a.victims.map(x=>[x.key,x.size,x.sha256]))===JSON.stringify(b.victims.map(x=>[x.key,x.size,x.sha256]));}
async function ecLock(work){
 if(ecBusy()){ecBlocked();return;}
 await catalogReady;
 if(ecBusy()){ecBlocked();return;}
 const wasStart=$('start').disabled,wasOwn=$('ownFiles').disabled;
 packRemovalBusy=true;++packStatusGeneration;$('start').disabled=true;$('ownFiles').disabled=true;ecCheck.disabled=true;ecApply.disabled=true;refreshPackSelection();
 try{if(!await acquireSessionLock())throw Error(ecText('PicoChess ist in einem anderen Fenster geöffnet. Bitte zuerst schließen.','PicoChess is open in another window. Close it before changing packages.'));await work();}catch(e){engineCleanupReview=null;ecInfo.textContent=ecText('Keine Altlasten entfernt: ','No obsolete files removed: ')+String(e?.message||e||ecText('Unbekannter Fehler.','Unknown error.'));}
 finally{freeSessionLock();packRemovalBusy=false;$('start').disabled=wasStart;$('ownFiles').disabled=wasOwn;ecCheck.disabled=false;ecApply.disabled=!(engineCleanupReview?.victims.length);refreshPackSelection();}
}
// One readwrite transaction locks the object store for the entire batch. Each
// candidate is hashed again from the bytes read *inside* that lock. An async
// WebCrypto hash needs a pending IDB request, rather than awaiting across
// transaction lifetime (Safari can auto-commit). Keep one lightweight request
// outstanding, then decide in its active callback. One payload in memory;
// bounded wait and every mismatch aborts the entire batch.
async function ecDeleteAtomic(victims){
 const db=await localAssets();try{await new Promise((ok,no)=>{
  const tx=db.transaction('files','readwrite'),store=tx.objectStore('files');let index=0,reason=null;
  tx.oncomplete=ok;tx.onabort=()=>no(reason||tx.error||Error('Removal cancelled'));tx.onerror=()=>no(tx.error);
  const abort=message=>{reason=Error(message);try{tx.abort();}catch{}};
  const next=()=>{if(index>=victims.length)return;const e=victims[index++],req=store.get(e.key);req.onsuccess=()=>{
   const x=req.result;if(!(x instanceof ArrayBuffer)||x.byteLength!==e.size||!/^([a-f0-9]{64})$/.test(e.sha256)){abort('Storage changed during confirmation; check again');return;}
   let digest=null,failed=false;const deadline=Date.now()+15000;
   Promise.resolve().then(()=>dosDigest(x)).then(value=>{digest=value;},()=>{failed=true;});
   const keepAlive=()=>{const pending=store.getKey(e.key);pending.onsuccess=()=>{
    if(failed||Date.now()>deadline){abort('Storage verification did not finish; check again');return;}
    if(digest===null){keepAlive();return;}
    if(digest!==e.sha256){abort('Storage changed during confirmation; check again');return;}
    const remove=store.delete(e.key);remove.onsuccess=next;
   };};keepAlive();
  };};next();
 });}finally{db.close();}
}
ecCheck.addEventListener('click',()=>ecLock(async()=>{engineCleanupReview=null;ecInfo.textContent=ecText('Prüfe historische Engine-Prüfsummen…','Checking historical engine checksums…');engineCleanupReview=await ecInventory();ecDescribe(engineCleanupReview);}));
ecApply.addEventListener('click',()=>ecLock(async()=>{
 const prior=engineCleanupReview;if(!prior?.victims.length){ecInfo.textContent=ecText('Bitte zuerst prüfen.','Check first.');return;}
 const fresh=await ecInventory();if(!ecSame(prior,fresh)){engineCleanupReview=fresh;ecDescribe(fresh);return;}
 if(!confirm(ecText(`${fresh.victims.length} eindeutig veraltete verwaltete Engine-Dateien (${fresh.bytes.toLocaleString('de-DE')} Bytes) entfernen? Aktuelle Dateien und alle anderen persönlichen Daten bleiben erhalten.`,`Remove ${fresh.victims.length} confirmed obsolete managed engine files (${fresh.bytes.toLocaleString('en-US')} bytes)? Current files and all other personal data are preserved.`))){engineCleanupReview=fresh;ecDescribe(fresh);return;}
 // The current manifest and known old payloads must still match after confirmation.
 const confirmed=await ecInventory();if(!ecSame(fresh,confirmed)){engineCleanupReview=confirmed;ecDescribe(confirmed);return;}
 await ecDeleteAtomic(confirmed.victims);engineCleanupReview=null;ecInfo.textContent=ecText(`${confirmed.victims.length} alte verwaltete Engine-Dateien entfernt (${confirmed.bytes.toLocaleString('de-DE')} Bytes). Aktuelle Pakete und persönliche Ressourcen sind unverändert.`,`Removed ${confirmed.victims.length} obsolete managed engine files (${confirmed.bytes.toLocaleString('en-US')} bytes). Current packs and personal resources are unchanged.`);
}));


}
refreshPackSelection();
async function refreshOwnSummary(){
 const paths=await PicoOwn.paths(),count=p=>paths.filter(x=>x.startsWith(p)).length,engines=(await PicoOwn.catalog()).length;
 const parts=[[engines,'engines'],[count('/private-mame/roms/'),'ROM sets'],[count('/private-mame/artwork/'),'artworks'],[count('/private-books/'),'books'],[count('/private-voices/'),'voices'],[count('/private-preview/narrator/'),'Narrator voices'],[count('/private-historic/'),'historical engines'],[count('/private-pgn/'),'PGN files'],[count('/private-battle/'),'Battle Chess sounds']].filter(([n])=>n).map(([n,t])=>n+' '+t);
 $('ownSummary').textContent=paths.length||engines?'Own versions on this device: '+(parts.join(', ')||paths.length+' files')+'.':'';$('ownRemove').hidden=!paths.length&&!engines;
}
const ownDos=()=>window.fflate?Object.fromEntries(Object.entries(dosRegistry).map(([id,h])=>[id,h.importFile])):{};
async function importOwnFiles(files){
 if(!files.length||mutationBusy())return null;
 const controller=new AbortController(),status=$('ownStatus');offlineAbort=controller;++packStatusGeneration;$('ownCancel').disabled=false;$('ownFiles').disabled=true;$('start').disabled=true;refreshPackSelection();
 try{
  if(!await acquireSessionLock())throw Error('PicoChess is running or changing packages in another window. Close it before importing files.');
  if(navigator.storage?.persist)try{await navigator.storage.persist()}catch{}
  await catalogReady;const json=async n=>{const r=await fetch(n);if(!r.ok)throw Error('Missing '+n);return r.json();};
  const {groups,owners}=await packStatusExpected(new Set()),known=new Map();for(const items of groups.values())for(const e of items.values())if(e.url)known.set(e.url,e);
  // One file can serve several engines: the pack list has it once, the pack file under every path.
  for(const [path,e] of Object.entries(await previewManifest()))known.set('/private-preview/'+path,{key:'preview:'+e.sha256,sha256:e.sha256});
  const {done,skipped,affectedPaths}=await PicoImport.importFiles([...files],{catalog,expected:p=>known.get(p),voices:await json('./private-voices.json'),narrator:await json('./narrator-packs.json'),dos:ownDos(),save:storedAsset},m=>status.textContent=m,controller.signal);
  const names={roms:'ROM sets',artwork:'artworks',engines:'engines',assets:'engine files',books:'books',voices:'voices',narrator:'Narrator voices',historic:'historical engines',pgn:'PGN files',sounds:'sounds',dos:'DOS programs'};
  const text=Object.entries(names).filter(([k])=>done[k]).map(([k,n])=>done[k]+' '+n).join(', ');
  status.textContent=(text?'Loaded: '+text+'.':'Nothing was loaded.')+(skipped.length?' Not loaded: '+skipped.slice(0,6).map(s=>s.name+' ('+s.why+')').join('; ')+(skipped.length>6?' and '+(skipped.length-6)+' more.':'.'):'');
  // A pack that was removed from the menu before comes back with its files.
  const entries=await fetch('./engine-catalog.json').then(r=>r.json());catalog=[...entries,...await PicoOwn.catalog()];
  const affected=new Set();for(const path of affectedPaths||[]){const e=known.get(path);for(const id of owners.get(e?.key)||[])affected.add(id);}
  if(done.dos)affected.add(PACK_DOS);if(done.pgn)affected.add(PACK_MEDIA);
  if(affected.size)writeRemovedPacks(new Set([...removedPacks].filter(id=>!affected.has(id))));

  retroAssets.clear();renderEngineChoices();return {done,skipped};
 }catch(e){status.textContent=e.name==='AbortError'?'Cancelled. Files loaded so far are kept.':e.name==='QuotaExceededError'?'Not enough storage on this device. Files loaded so far are kept.':String(e.message||e);return null;}
 finally{freeSessionLock();offlineAbort=null;$('ownCancel').disabled=true;$('ownFiles').disabled=false;$('ownFiles').value='';$('start').disabled=false;refreshPackSelection();refreshOwnSummary();refreshOfflinePackStatus();}
}
$('ownFiles').addEventListener('change',e=>importOwnFiles(e.target.files));
$('ownCancel').addEventListener('click',()=>offlineAbort?.abort());
$('ownRemove').addEventListener('click',async()=>{
 if(mutationBusy()||!confirm('Remove all own files from this device? Packs downloaded from the Home Server, games and settings are kept.'))return;
 packRemovalBusy=true;++packStatusGeneration;refreshPackSelection();
 try{if(!await acquireSessionLock())throw Error('PicoChess is running or changing packages in another window. Close it before removing files.');await PicoOwn.clear();catalog=catalog.filter(e=>!e.own);retroAssets.clear();renderEngineChoices();$('ownStatus').textContent='Own files removed.';}
 catch(e){$('ownStatus').textContent='Own-file removal failed: '+String(e.message||e);}
 finally{freeSessionLock();packRemovalBusy=false;refreshPackSelection();refreshOwnSummary();refreshOfflinePackStatus();}
});
refreshOwnSummary();
$('libraryUrl').value=libraryUrl();
$('libraryUrlSave').addEventListener('click',async()=>{if(mutationBusy())return;
 const raw=$('libraryUrl').value.trim().replace(/\/+$/,''),status=$('libraryUrlStatus');
 try{if(raw){const u=new URL(raw);if(u.protocol!=='https:'||u.pathname!=='/'||u.search||u.hash||u.username||u.password)throw Error();}}catch{status.textContent='Enter an address like https://my-server.local:8453';return;}
 try{raw&&raw!==location.origin?localStorage.setItem(LIBRARY_URL_KEY,raw):localStorage.removeItem(LIBRARY_URL_KEY)}catch{}
 await storeLibrary();location.reload();
});
if(PICO_CONFIG.movedTo&&new URL(PICO_CONFIG.movedTo).origin!==location.origin){
 const box=document.createElement('p');box.id='movedNotice';box.setAttribute('role','status');box.append('PicoChess has moved. Updates now come from ',Object.assign(document.createElement('a'),{href:PICO_CONFIG.movedTo,textContent:PICO_CONFIG.movedTo}),'. Open this address and add it to the Home Screen. Files stay with the old address, so load your packs again there.');$('setup').prepend(box);
}
const catalogReady=fetch('./engine-catalog.json').then(r=>{if(!r.ok)throw Error('Engine catalogue unavailable');return r.json()}).then(async entries=>{catalog=[...entries,...await PicoOwn.catalog()];renderEngineChoices();catalogLoaded=true;refreshLifecycleControls();if($('status').textContent.includes('catalogue'))$('status').textContent='Ready';renderPrivateLibraryStatus();void localLibraryReady.then(()=>{renderPrivateLibraryStatus();if(privateKey())return pairPrivatePreview()});refreshPackSelection();});
$('start').disabled=true;
catalogReady.catch(e=>{$('status').textContent=e.message;$('retry')?.removeAttribute('hidden');});
catalogReady.then(()=>refreshOfflinePackStatus()).catch(()=>{});
window.addEventListener('pageshow',()=>{if(!core)catalogReady.then(()=>refreshOfflinePackStatus()).catch(()=>{})});
document.addEventListener('visibilitychange',()=>{if(document.hidden)++packStatusGeneration;else if(!core)catalogReady.then(()=>refreshOfflinePackStatus()).catch(()=>{})});
$('start').onclick=async()=>{
 if(mutationBusy())return;
 startupBusy=true;refreshPackSelection();
 try{await catalogReady;}catch(e){startupBusy=false;refreshPackSelection();return;}
 ++packStatusGeneration;
 startAt=performance.now();$('start').disabled=true;$('status').textContent='Preparing local assets…';
 try{
 if(!await acquireSessionLock())throw Error('PicoChess is already running in another window. Close it before starting a second game.');
 rememberPairing();
 await pairPrivatePreview();
 if(!previewPaired){$('status').textContent='Checking downloaded engine packages…';await prepareOfflineReadiness();}
 const chosen=catalog.find(e=>e.id===$('engine').value);
 try{if(chosen?.kind==='dos'){const d=dosAdapterFor(chosen);if(!d)throw Error('Unsupported registered DOS provider');await ensureDosLocal(d.assetId,undefined,previewPaired);}if(chosen?.kind==='retro'){const p=JSON.parse(loadPreferences()).rdisplay;const enabled=!!p?.enabled&&/^(true|on|1|yes)$/i.test(String(p.value));await assetsFor(chosen,true,enabled)}}catch(e){$('status').textContent=e.message;notifyError(e.message);$('start').disabled=false;startupBusy=false;freeSessionLock();refreshPackSelection();return;}

 $('status').textContent='Starting original PicoChess…';
 const wantsEvo=selectedBoard()==='evo-wifi'&&!$('bridgeTest').checked&&!$('virtualBoard').checked;
 if(wantsEvo){
  const host=savedBoardIP;
  try{await connectEvo(host,true,false);}
  catch(e){boardBridge=null;showEvoStatus('Chessnut Evo disconnected — '+e.message);notifyError('Chessnut Evo disconnected. Reconnect or select No E-Board in the bottom-left E-Board menu.');}
 }else if($('bridgeTest')?.checked){
  try{boardBridge=new PicoBoardBridge(privateKey(),m=>request('board_receive',JSON.stringify(m)),e=>notifyError(e.message),$('bridgeProtocol').value);await boardBridge.connect();}
  catch(e){notifyError(e.message);$('status').textContent='Board bridge unavailable';$('start').disabled=false;startupBusy=false;freeSessionLock();refreshPackSelection();return;}
 }
 coreBoardMode=wantsEvo?'evo-wifi':(boardBridge||$('virtualBoard').checked?'development':'screen');
 const instance=new Worker('./worker.js');core=instance;core.onerror=e=>{if(core===instance)stopCore('PicoChess worker failed: '+String(e.message||'unknown error'));};
 core.onmessageerror=()=>{if(core===instance)stopCore('PicoChess worker sent an unreadable message. Restart to recover.');};
 coreStartupTimer=setTimeout(()=>{if(core===instance&&startupBusy)stopCore('PicoChess did not finish starting. Check the downloaded engine assets and retry.');},300000);
 core.onmessage=async({data:d})=>{if(core!==instance)return;
  if(d.type==='preferences'){try{localStorage.setItem(PREF_KEY,d.data);if(pgnVoice)pgnVoice.volume=window.picoBrowserVoiceVolume()}catch(e){log('Preference persistence unavailable: '+e.message)}return;}
  if(d.type==='stage'){$('status').textContent=d.message;log(d.message+' ('+((performance.now()-startAt)/1000).toFixed(1)+' s)');return;}
  if(d.type==='log'){log(d.line);return;}
  if(d.type==='notice'){notifyError(d.message);return;}
  if(d.type==='archive-status'){archiveFiles=d.files;return;}if(d.type==='archive-conflict'){notifyError(d.message);refreshArchiveRecovery();return;}if(d.type==='archive-recovery-needed'){addVolatileArchive(instance,{files:d.files||{},hashes:d.hashes||{},message:d.message,savedAt:Date.now()});notifyError(d.message);refreshArchiveRecovery();return;}if(d.type==='archive-recovery-cleared'){clearSavedVolatile(instance,d.hashes||{});refreshArchiveRecovery();return;}
  if(d.type==='voice-status'){voicePacks=d.loaded;return;}
  if(d.type==='engine-open'){
   const entry=catalog.find(e=>d.exe.endsWith('/'+e.file)||(e.kind==='retro'&&d.exe.endsWith('/'+e.file+'_art')));
   const artworkEnabled=entry?.kind==='retro'&&d.exe.endsWith('/'+entry.file+'_art');
   let failed=false,openedRecord=null;const fail=message=>{if(failed||core!==instance||(openedRecord&&engines.get(d.channel)!==openedRecord))return;failed=true;log(message);if(startupBusy&&entry?.kind==='retro'&&entry.id===$('engine').value&&!document.body.classList.contains('started')){stopCore(message);return;}notifyError(message);const current=engines.get(d.channel);if(current){clearUciTimers(current);try{current.w.terminate()}catch{}engines.delete(d.channel);closeBattle(d.channel);closeHeritage(d.channel);}instance.postMessage({type:'uci-exit',channel:d.channel,code:1});};
   const line=line=>{if(core!==instance||failed)return;const record=engines.get(d.channel);noteUciLine(record,line);const overlay=line.trim().match(/^option name Overlay type check default (true|false)$/i);
     if(record&&overlay&&!record.viewer)record.gestureOverlay=overlay[1].toLowerCase()==='true';
     for(const output of artworkUciLine(record,line))core.postMessage({type:'uci-line',channel:d.channel,line:output});
     if(line.trim()==='readyok'&&(record?.viewer||historyRequiresOptIn(record?.entry))){
       if(!historyArtworkAllowed(record))refreshOptInHistory(record,d.channel);
       if(record.viewer)refreshInteractive(record,d.channel);
       if(historyArtworkAllowed(record))refreshOptInHistory(record,d.channel);
       autoOpenArtwork(d.channel);
     }
     // The history card is safe to open at uciok, independent of moving-art opt-in.
     // Some level selections do not issue another readyok after configuration.
     else if(line.trim()==='uciok')autoOpenArtwork(d.channel);
   };
   if(!entry||!enabledPackEngine(entry)){fail('Unavailable engine '+d.exe);return;}
   if(entry.kind==='dos'){
    if(retro){fail('An existing emulator session is still active');return;}
    const dos=dosAdapterFor(entry);if(!dos){fail('Unknown registered DOS provider');return;}const factory=dos.factory;
    const session=factory.create(line,log,message=>{
       if(retro===session){session.dispose();retro=null;$('artworkPanel').hidden=true;$('artworkControls').hidden=true;$('artToggle').disabled=true;$('artNext').disabled=true;visible=false;}
       notifyError(message);fail(message);
    });
    retro=session;session.channel=d.channel;session.privateDosId=dos.assetId;bindDosAudio(session);
    session.onMetrics=metrics=>{if(retro===session){if(session.syncFailed&&visible)artwork(false);$('artToggle').disabled=!metrics.viewReady;$('artNext').disabled=true;$('overlayNext').disabled=true;$('overlayNext').hidden=true;}};
    try{await ensureDosLocal(dos.assetId,undefined,!startupBusy||previewPaired);if(retro!==session||session.disposed)return;await session.start()}catch(e){if(retro===session){session.dispose();retro=null;}notifyError(e.message);fail(e.message);}
    return;
   }
   if(entry.kind==='retro'){
    if(retro){fail('An existing retro session is still active');return;}
    const session=new LocalRetroEngine(output=>{line(output);if(output.trim()==='uciok'||output.trim()==='readyok'){session.uciArtworkReady=true;maybeAutoOpenMame(session);}},log,message=>{
      if(retro===session){session.dispose();retro=null;$('artworkPanel').hidden=true;$('artworkControls').hidden=true;$('artToggle').disabled=true;$('artNext').disabled=true;visible=false;}
      notifyError(message);fail(message);
    });
    retro=session;session.channel=d.channel;session.mameArtworkEntry=entry.file;session.onWarning=notifyError;session.artworkEnabled=artworkEnabled;session.defaultView=entry.artworkDefaultView||null;session.boardBridge=entry.artworkBoardBridge===true;session.isActive=()=>retro===session&&currentArtwork()===session;session.canBoardMove=()=>coreBoardMode==='screen'&&!boardBridge&&!$('virtualBoard').checked;session.onMetrics=metrics=>{if(retro===session){$('artToggle').disabled=!(artworkEnabled&&metrics.viewReady);$('artNext').disabled=!(artworkEnabled&&visible&&metrics.viewCycle);$('overlayNext').disabled=!(artworkEnabled&&visible&&metrics.viewCycle);maybeAutoOpenMame(session);}};
    try{
     const assets=await assetsFor(entry,false,artworkEnabled);
     if(session.disposed||retro!==session)return;
     if(artworkEnabled&&entry.artworkArchive&&!assets.art)session.missingPreferredArtwork=entry.name;
     // Keep the locally cached source bytes intact even though postMessage
     // transfers this particular session's buffers.
     const roms=Object.fromEntries(Object.entries(assets.roms).map(([name,value])=>[name,value.slice(0)]));
     await session.start(entry.driver,roms,assets.art?.slice(0)||null,artworkEnabled,entry.launchArgs||[],d.retroSound===true,entry.requiresRenderClock===true);retroAssets.clear();
     $('artToggle').disabled=true;
    }catch(e){if(retro===session){session.dispose();retro=null;}notifyError(e.message);fail(e.message);}
    return;
   }
   if(entry.privatePreview&&!previewPaired&&!offlineAvailable(entry)){const message=entry.name+' needs its optional offline engine package or the paired Home Server connection.';notifyError(message);fail(message);return;}
   const viewer=PicoViewerRegistry.resolve(entry);
   const workerFactory=PicoViewerRegistry.resolveWorker(entry);
   if(entry.workerProtocol&&!workerFactory){fail('Engine package worker protocol is not installed');return;}
   let w;try{w=viewer?.worker?viewer.worker(entry):workerFactory?workerFactory(entry):new Worker('./'+entry.worker);}catch(e){fail('Unable to start '+entry.name+': '+String(e?.message||e));return;}
   const record={w,entry,viewer,nativeOptions:new Set(),artworkOptions:{},gestureOverlay:entry.viewerProtocol?false:undefined,searchEpoch:0,uciTimers:new Map(),searchOutstanding:false,fail};openedRecord=record;engines.set(d.channel,record);
   if(viewer){
     if(battle&&(viewer.replaceExisting||battle.channel!==d.channel))closeBattle(battle.channel);
     const canMove=()=>coreBoardMode==='screen'&&!boardBridge&&!$('virtualBoard').checked;
     const modeChanged=()=>{const wasVisible=visible;historyPage=false;if(wasVisible){heritage?.show(false);artwork(true);}else autoOpenArtwork(d.channel);$('artToggle').disabled=!(currentArtwork()?.metrics?.viewReady);};
     battle=viewer.create({entry,channel:d.channel,worker:w,canMove,log,modeChanged});battle.nativeAudioCapability=viewer.nativeAudio===true;
     $('artToggle').disabled=viewer.initialToggleEnabled!==true;
   }
   if(entry.heritageCard&&heritage)closeHeritage(heritage.channel); // wait for explicit UCI options
   w.onmessage=e=>{if(core!==instance||failed||engines.get(d.channel)!==record)return;if(e.data?.type==='engine-error'&&e.data.fatal===true){fail(String(e.data.message||'Engine failed'));return;}if(typeof e.data==='string')for(const output of e.data.split('\n'))noteUciLine(record,output);else if(e.data?.type==='line')noteUciLine(record,e.data.line);if(entry.kind==='python'){if(e.data.type==='line'&&e.data.channel===entry.id){if(battle?.channel===d.channel){
     const epoch=record.searchEpoch,trace=battle.pendingTrace;
     const isCurrent=()=>engines.get(d.channel)===record&&record.searchEpoch===epoch;
     const verify=async()=>{const snapshot=await picoBrowserRequest('snapshot',true);const move=e.data.line.trim().split(/\s+/)[1];return isCurrent()&&trace?.fen===snapshot.fen&&trace?.result?.bestmove===move&&snapshot.legal_moves?.includes(move)===true&&!snapshot.display_pending&&!snapshot.pending_move&&!snapshot.pending_fen;};
     const go=record.searchCommand||'',used=performance.now()-(record.searchStarted||performance.now()),side=trace?.fen?.split(' ')[1];
     const mt=go.match(/\bmovetime (\d+)/),remaining=Number(go.match(side==='w'?/\bwtime (\d+)/:/\bbtime (\d+)/)?.[1]||0);
     const timed=/\b(?:wtime|btime|movetime)\b/.test(go),noClock=/\b(?:depth|nodes) \d+\b/.test(go)&&!timed,knownSide=side==='w'||side==='b';
     const independentMax=Number(entry.presentationNoClockMaxMs);
     const deadlineMs=!knownSide||/\b(?:infinite|ponder)\b/.test(go)?0:mt?Math.max(0,Number(mt[1])-used-300):timed&&remaining>0?Math.min(35000,remaining-used-5000,Math.floor(remaining*.20)):noClock&&Number.isFinite(independentMax)&&independentMax>0?Math.min(35000,independentMax):0;
     if(PicoViewerRegistry.routeLine(viewer,battle,entry,e.data.line,line,{isCurrent,verify,deadlineMs}))return;
    }if(entry.pgnAudioSync===true&&!e.data.sync&&e.data.line.startsWith('bestmove '))pgnAudioQueue.then(()=>{if(engines.get(d.channel)?.w===w)line(e.data.line)});else line(e.data.line);}else if(e.data.type==='pgn-audio')pgnAudio(d.channel,e.data.action,e.data.file,e.data,w);else if(e.data.type==='error')fail(e.data.message);}else String(e.data).split('\n').filter(Boolean).forEach(text=>{if(typeof entry.uciDisplayName==='string'&&text.startsWith('id name '))text='id name '+entry.uciDisplayName;line(text);});};
   w.onerror=e=>{if(core===instance&&engines.get(d.channel)===record)fail(e.message||'Engine worker failed');};w.onmessageerror=()=>{if(core===instance&&engines.get(d.channel)===record)fail('Engine worker sent an unreadable message.');};return;
  }
  if(d.type==='engine-command'){if(retro?.channel===d.channel){
     if(d.line.trim()==='quit'){rememberRetiredMame(retro);artwork(false);retro.dispose();retro=null;$('artToggle').disabled=true;$('artNext').disabled=true;core.postMessage({type:'uci-exit',channel:d.channel,code:0});}
     else retro.send(d.line);
   }else {const record=engines.get(d.channel);if(record){if(d.line.trim()==='quit'){clearUciTimers(record);clearPgnAudio(d.channel);closeBattle(d.channel);closeHeritage(d.channel);record.w.terminate();engines.delete(d.channel);core.postMessage({type:'uci-exit',channel:d.channel,code:0});}else {const shadow=setArtworkOption(record,d.line);
      if(/^(?:position(?: |$)|ucinewgame$|go(?: |$))/.test(d.line.trim()))record.searchEpoch++;
      if(/^go(?: |$)/.test(d.line.trim())){record.searchCommand=d.line.trim();record.searchStarted=performance.now();}
      const canonical=/^setoption name Show Artwork value true$/i.test(d.line.trim());
      const explicitCanonical=record.artworkOptions?.["show artwork"]===true&&record.artworkOptions.overlay===true;
      const search=/^go(?: |$)/.test(d.line);
      if(!historyArtworkAllowed(record))refreshOptInHistory(record,d.channel);
      if(record.viewer&&(!explicitArtwork(record)||search||explicitCanonical))refreshInteractive(record,d.channel);
      // A paired interactive+history view is only opened after both flags
      // or the UCI ready/search boundary. Static-only cards honor explicit
      // Show Artwork immediately; legacy aliases wait for ready/go.
      if(historyArtworkAllowed(record)&&(search||explicitCanonical||(!record.viewer&&canonical)))refreshOptInHistory(record,d.channel);
      if(search||explicitCanonical||(!record.viewer&&canonical))autoOpenArtwork(d.channel);
      if(battle?.channel===d.channel)record.viewer?.command?.(battle,d.line,record);
      if(!shadow){try{noteUciCommand(record,d.line);record.w.postMessage(record.entry.kind==='python'?{channel:record.entry.id,line:d.line,key:privateKey(),files:d.files}:d.line);}catch(e){record.fail('Engine command could not be sent: '+String(e?.message||e));}}}}}return;}
  if(d.type==='engine-close'){if(retro?.channel===d.channel){rememberRetiredMame(retro);artwork(false);retro.dispose();retro=null;$('artToggle').disabled=true;$('artNext').disabled=true;}else{clearPgnAudio(d.channel);closeBattle(d.channel);closeHeritage(d.channel);const r=engines.get(d.channel);clearUciTimers(r);r?.w.terminate();engines.delete(d.channel);}core.postMessage({type:'uci-exit',channel:d.channel,code:0});return;}
  if(d.type==='web-event'){heritage?.onEvent(d.event);if(d.event.event==='BrowserBoardOutput'&&boardBridge){const msg=d.event.message;if(msg.type==='virtual-transport-ready')boardBridge.run();else boardBridge.send(msg);}if(d.event.event==='WebAudio')audioEvents++;if(d.event.event==='WebAudio'&&!audioStreamReady){if(initialAudio.length<32)initialAudio.push(d.event);return;}if(d.event.event==='BrowserMameRecoveryError'){notifyError(window.picoBrowserLanguage()==='de'?'PGN-Rettungskopie konnte nicht automatisch erstellt werden. Bitte Partie vor dem Schließen über Partie speichern sichern.':'The recovery PGN could not be created automatically. Please use Save Game before closing.');return;}if(d.event.event==='BrowserMameRestoreState'){mameRestoreBlocked=d.event.blocked===true;if(mameRestoreBlocked){if(currentArtwork()===retro&&visible)artwork(false);const de=window.picoBrowserLanguage()==='de';const msg=de?'Dieses Retro-Gerät kann die bisherige Partie nach dem fehlgeschlagenen Wechsel nicht wiederherstellen. Partie und Stellung sind erhalten. Eine separate PGN-Rettungskopie wird erstellt. Bitte eine andere Engine oder Neues Spiel wählen; die Rettungskopie kann heruntergeladen werden.':'This retro machine cannot restore the previous game after the failed switch. The game and position are preserved. A separate recovery PGN is being prepared. Choose another engine or start a new game; the recovery copy can be downloaded.';let box=$('mameRestoreNotice');if(!box){box=document.createElement('div');box.id='mameRestoreNotice';box.setAttribute('role','alert');box.style.cssText='position:fixed;left:8px;right:8px;top:max(8px,env(safe-area-inset-top,0px));z-index:205;background:#fff2c4;color:#442b00;border:1px solid #aa6700;border-radius:8px;padding:8px;box-shadow:0 2px 6px #0005;font-size:14px;pointer-events:none;';document.body.appendChild(box);}box.textContent=msg;const recover=Object.assign(document.createElement('button'),{type:'button',textContent:de?'PGN retten':'Recover PGN'});recover.style.cssText='display:block;margin:6px 0 0;min-height:44px;pointer-events:auto;background:#fff;color:#442b00;border:1px solid #aa6700;border-radius:6px;padding:4px 10px';recover.onclick=()=>showArchiveRecovery().catch(e=>notifyError('Archive recovery unavailable: '+String(e.message||e)));box.append(recover);box.hidden=false;log(msg);}else if($('mameRestoreNotice'))$('mameRestoreNotice').hidden=true;return;}if(d.event.event==='BrowserMameArtworkReady'){const art=retro,file=String(d.event.file||'');if(art?.mameArtworkEntry&&(file===art.mameArtworkEntry||file.endsWith('/'+art.mameArtworkEntry)))readyMameArtwork(art,d.event.reason);return;}if(d.event.event==='BrowserShowArtwork'){const art=currentArtwork();if(art?.mameArtworkEntry&&art.artworkEnabled&&!art.metrics?.viewReady){art.manualForegroundRequested=true;maybeAutoOpenMame(art);}else artwork(true);return;}if(d.event.event==='BrowserToggleArtwork'){const art=currentArtwork(),record=engines.get(art?.channel);if(coreBoardMode!=='screen'&&art?.artworkEnabled!==false&&art?.metrics?.viewReady&&gestureArtworkAllowed(record,art))artwork(!visible);return;}for(const listener of listeners)listener(d.event);return;}
  if(d.type==='ready'){clearTimeout(coreStartupTimer);coreStartupTimer=null;try{await mountOriginal();if(core!==instance)return;$('status').textContent='Original kernel + original web interface';document.body.classList.add('started');{const art=currentArtwork();if(art?.mameArtworkEntry)readyMameArtwork(art,'startup');else if(art&&art!==retro)autoOpenArtwork(art.channel);}log('Startup completed in '+((performance.now()-startAt)/1000).toFixed(1)+' s');}catch(e){if(core===instance)stopCore('Unable to build the PicoChess interface: '+e.message);}finally{startupBusy=false;refreshPackSelection();}return;}
  if(d.type==='response'){const p=pending.get(d.id);if(!p)return;pending.delete(d.id);clearTimeout(p.timer);d.error?p.reject(Error(d.error)):p.resolve(d.result);return;}
  if(d.type==='error'||d.type==='core-fatal'){stopCore('PicoChess failed: '+String(d.error||'unknown error'));}
 };
 core.postMessage({type:'start',engine:$('engine').value,enabledEngineIds:catalog.filter(enabledPackEngine).map(e=>e.id),virtualBoard:(coreBoardMode==='evo-wifi'?'evo-wifi':(boardBridge?.protocol==='chesslink'?'chesslink':($('virtualBoard').checked||!!boardBridge))),savedPreferences:loadPreferences(),defaultPreferences:PICO_CONFIG.defaultPreferences||{},privateKey:privateKey(),libraryReachableAtStartup:previewPaired});
 }catch(e){stopCore('Start failed: '+String(e?.message||e));}
};
$('artToggle').onclick=()=>artwork(!visible);function nextArtwork(){if(!retro?.artworkEnabled||!retro?.metrics?.viewCycle)return Promise.resolve();return request('http','POST','/channel','action=rview').catch(e=>notifyError(e.message))}
$('artNext').onclick=nextArtwork;
$('overlayNext')?.addEventListener('click',nextArtwork);
$('overlayBack')?.addEventListener('click',()=>artwork(false));
$('overlayPage')?.addEventListener('click',turnArtworkPage);


if($('restart'))$('restart').hidden=PICO_CONFIG.showRestartControl!==true;
$('restart')?.addEventListener('click',()=>{if(confirm('Restart PicoChess? The current test game will be lost.'))location.reload()});
window.addEventListener('resize',()=>{if(visible)artwork(true)});
// Board selection is an ordinary local preference, independent of engine selection.
const BOARD_MODE_KEY='pico.board.mode.direct-wss'; // Do not auto-reuse former relay selection.
let savedBoardMode='screen',savedBoardIP='';
try{savedBoardMode=localStorage.getItem(BOARD_MODE_KEY)==='evo-wifi'?'evo-wifi':'screen';savedBoardIP=localStorage.getItem('pico.evo.ip')||'';}catch{}
function rememberBoard(mode,ip){savedBoardMode=mode;if(ip)savedBoardIP=ip;try{localStorage.setItem(BOARD_MODE_KEY,savedBoardMode);if(savedBoardIP)localStorage.setItem('pico.evo.ip',savedBoardIP);}catch{}}
function selectedBoard(){return savedBoardMode;}
function showEvoStatus(message){$('evoLive').textContent=message;$('boardDialogStatus').textContent=message;updateBoardDialog(false);}
async function connectEvo(host,leds=true,run=false){
 if(!host)throw Error('Enter the Evo WSS helper IPv4 address (port 8889).');
 const fresh=new DirectPicoEvoBridge(host,m=>request('board_receive',JSON.stringify(m)),showEvoStatus,leds,'wss');
 boardBridge=fresh;
 try{await fresh.connect();rememberBoard('evo-wifi',host);$('boardDialogIP').value=host;$('evoLive').hidden=false;$('evoStop').hidden=false;if(run)fresh.run();}
 catch(e){await fresh.close();boardBridge=null;throw e;}
}
function updateBoardDialog(setStatus=true){
 const mode=$('boardDialogMode').value,live=boardBridge?.protocol==='chessnut-evo-wifi'&&!boardBridge.closed;
 $('boardDialogEvo').hidden=mode!=='evo-wifi';$('boardDialogDisconnect').hidden=!(coreBoardMode==='evo-wifi'&&live);$('boardDialogDisconnect').disabled=boardBusy;
 $('boardDialogApply').disabled=boardBusy||coreBoardMode==='development';
 if(coreBoardMode==='development'){$('boardDialogApply').textContent='Restart required';$('boardDialogHint').textContent='A diagnostic board is in use. Restart PicoChess to return to a regular board.';}
 else if(core&&mode!==coreBoardMode){$('boardDialogApply').textContent='Save selection & restart';$('boardDialogHint').textContent='Changing board type requires restarting PicoChess. Save the current game before continuing.';}
 else if(mode==='evo-wifi'){ $('boardDialogApply').textContent=live?'Reconnect':'Connect';$('boardDialogHint').textContent='Connecting or reconnecting the same board type keeps the current game.';}
 else{$('boardDialogApply').textContent='Done';$('boardDialogHint').textContent='Play using the on-screen board.';}
 if(setStatus)$('boardDialogStatus').textContent=coreBoardMode==='evo-wifi'?($('evoLive').textContent||'Chessnut Evo disconnected'):'No E-Board (Screenboard)';
}
window.picoBrowserOpenBoardSettings=()=>{const dialog=$('boardDialog');$('boardDialogMode').value=coreBoardMode==='evo-wifi'?'evo-wifi':coreBoardMode==='screen'?'screen':selectedBoard();$('boardDialogIP').value=savedBoardIP;updateBoardDialog();if(!dialog.open)dialog.showModal();};
$('boardDialogMode').onchange=()=>updateBoardDialog(false);
$('boardDialogCancel').onclick=()=>$('boardDialog').close();
async function disconnectEvo(){if(boardBusy||boardBridge?.protocol!=='chessnut-evo-wifi'||boardBridge.closed)return;boardBusy=true;updateBoardDialog(false);try{await boardBridge.close();}finally{boardBusy=false;$('evoStop').hidden=true;updateBoardDialog(false);}}
$('evoStop').onclick=disconnectEvo;$('boardDialogDisconnect').onclick=disconnectEvo;
$('boardDialogApply').onclick=async()=>{
 if(boardBusy)return;const mode=$('boardDialogMode').value,ip=$('boardDialogIP').value.trim();
 if(mode==='evo-wifi'){try{socketURL(ip,'wss')}catch(e){$('boardDialogStatus').textContent=e.message;return;}}
 if(core&&mode!==coreBoardMode){if(!confirm('Restart PicoChess with the selected board? Save the current game first.'))return;rememberBoard(mode,ip);if(boardBridge?.protocol==='chessnut-evo-wifi')await boardBridge.close();location.reload();return;}
 if(!core){rememberBoard(mode,ip);$('boardDialog').close();return;}
 if(mode==='screen'){$('boardDialog').close();return;}
 boardBusy=true;updateBoardDialog(false);try{if(boardBridge?.protocol==='chessnut-evo-wifi'&&!boardBridge.closed)await boardBridge.close();await connectEvo(ip,true,true);$('boardDialogStatus').textContent='Connecting to Chessnut Evo…';}catch(e){$('boardDialogStatus').textContent=e.message;notifyError(e.message);}finally{boardBusy=false;updateBoardDialog(false);}
};
window.addEventListener('pagehide',()=>{if(boardBridge?.protocol==='chessnut-evo-wifi')boardBridge.close();});
