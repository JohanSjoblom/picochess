'use strict';
const $=id=>document.getElementById(id);
window.picoBrowserBuildVersion=()=>document.querySelector('meta[name="pico-ios-build"]')?.content||'';
let core,seq=0,pending=new Map(),engines=new Map(),retro,battle,heritage,visible=false,catalog=[];
const retroAssets=new Map();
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

function request(action,...args){if(!core)return Promise.reject(Error('Not started'));const id=++seq;return new Promise((resolve,reject)=>{pending.set(id,{resolve,reject});core.postMessage({type:'request',id,action,args});});}
window.picoBrowserRequest=request;
window.picoBrowserSubscribe=fn=>{listeners.add(fn);return ()=>listeners.delete(fn)};
window.picoBrowserSnapshot=()=>request('snapshot');
window.picoVirtualBoardSend=msg=>{if(!$('virtualBoard').checked)throw Error('Virtual board mode not selected');return request('board_receive',JSON.stringify(msg));};
const PREF_KEY='picochess.browser.original.preferences.v1';
function migrateStandardPrefs(raw){try{const prefs=JSON.parse(raw),alias={'stockfish19-full':'a-stockf','c-patricia':'patricia-wasm','rodent-wasm':'d-rodent4'};let changed=false;const old=prefs.engine?.value?.split('/').pop();if(alias[old]){prefs.engine.value=prefs.engine.value.slice(0,-old.length)+alias[old];changed=true;const lv=prefs['engine-level'];if(lv?.value&&old==='rodent-wasm'){const m=/^Elo@(\d+)$/.exec(lv.value);if(m){const elo=Number(m[1]);lv.value=String((elo-800)/100+1).padStart(2,'0')+' Elo '+String(elo).padStart(4,'0')}else if(lv.value==='Full strength')lv.value='21 Elo 2800';else lv.value=lv.value.replace(/ \(1400\)$/,'')}}const pLevel=prefs['engine-level'];if(pLevel?.value&&['patricia-wasm','c-patricia'].includes(old)&&/^Level \d+$/.test(pLevel.value)){pLevel.value='Skill@'+Number(pLevel.value.slice(6));changed=true}const fav=prefs['engine-favorites'];if(fav?.value){const list=JSON.parse(fav.value);const next=[...new Set(list.map(x=>alias[x]||x))];if(JSON.stringify(next)!==JSON.stringify(list)){fav.value=JSON.stringify(next);changed=true}}if(changed){raw=JSON.stringify(prefs);localStorage.setItem(PREF_KEY,raw)}return raw}catch{return raw}}
function loadPreferences(){try{const raw=migrateStandardPrefs(localStorage.getItem(PREF_KEY)||'{}');const marker='picochess.browser.engine-menu-file-order.v1';if(localStorage.getItem(marker)==='1')return raw;const prefs=JSON.parse(raw);const sort=prefs['engine-menu-sort'];if(sort?.value==='manufacturer'){prefs['engine-menu-sort']={...sort,value:'file',enabled:true};localStorage.setItem(PREF_KEY,JSON.stringify(prefs));}localStorage.setItem(marker,'1');return JSON.stringify(prefs);}catch{return '{}'}}
window.picoBrowserVoiceVolume=()=>{try{const p=JSON.parse(loadPreferences())['volume-voice'];return p?.enabled?Math.max(0,Math.min(1,Number(p.value)/20)):0.7}catch{return 0.7}};
// The actual Start button gesture unlocks one top-level AudioContext before
// any asynchronous loading. The original interface reuses that audio device.
const AUDIO_MUTE_KEY='picochess.browser.audio.muted';
let sharedAudioContext=null,sharedAudioGain=null,initialAudio=[],audioStreamReady=false;
let boardBridge=null,coreBoardMode=null,boardBusy=false;
let nativeVoice=null,audioEvents=0,audioFailures=[],audioWarm=false,startAt=0;
const nativeBattleAudio=new PicoNativeBattleAudio({isAllowed:()=>!!battle?.shown&&!localAudioMuted()});
// Keep the current preference in memory as well, even in a browser which
// denies storage writes. Read the stored preference until the first user tap.
let localAudioMuteOverride=null;
function localAudioMuted(){if(localAudioMuteOverride!==null)return localAudioMuteOverride;try{return localStorage.getItem(AUDIO_MUTE_KEY)==='true'}catch{return false}}
window.picoBrowserAudioMuted=localAudioMuted;
window.picoBrowserSetAudioMuted=muted=>{localAudioMuteOverride=!!muted;try{localStorage.setItem(AUDIO_MUTE_KEY,String(localAudioMuteOverride))}catch{}if(pgnVoice)pgnVoice.muted=localAudioMuteOverride;if(localAudioMuteOverride)nativeBattleAudio.stop();battle?.syncSound();retro?.syncSound?.();};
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
  if(window.picoBrowserPreferNative?.()&&(battle instanceof PicoBattleArtwork&&battle.artworkEnabled))primeBattleAudio();
  if(!nativeVoice){nativeVoice=new Audio(silentWave());nativeVoice.preload='auto';nativeVoice.playsInline=true;nativeVoice.hidden=true;document.body.appendChild(nativeVoice);nativeVoice.play().catch(e=>log('Native audio activation: '+e.message));}
  if(C&&!sharedAudioContext){sharedAudioContext=new C();sharedAudioGain=sharedAudioContext.createGain();sharedAudioGain.gain.value=window.picoBrowserVoiceVolume();sharedAudioGain.connect(sharedAudioContext.destination);sharedAudioContext.addEventListener('statechange',()=>{log('Audio context: '+sharedAudioContext.state);if(isDosEngine(retro))retro.syncSound?.();});}
  if(sharedAudioContext){try{const n=sharedAudioContext.createBufferSource();n.buffer=sharedAudioContext.createBuffer(1,1,sharedAudioContext.sampleRate);n.connect(sharedAudioGain);n.start();audioWarm=true;}catch(e){log('Audio warm-up: '+e.message);}}
 }
 if(!sharedAudioContext)return Promise.reject(Error('Audio needs a real tap'));
 return (sharedAudioContext.state==='running'?Promise.resolve():timeout(sharedAudioContext.resume(),1800)).then(()=>{if(isDosEngine(retro))retro.syncSound?.();});
};
window.picoBrowserAudioDevice=()=>({context:sharedAudioContext,gain:sharedAudioGain});
window.picoBrowserNativeClip=()=>nativeVoice;
function primeBattleAudio(){
 // 120 ms of silent signed PCM, separate from Christiana's original one-sample
 // warm-up. Real gesture only; no physical volume change or audible sample.
 const count=2646,b=new ArrayBuffer(44+count*2),d=new DataView(b);
 for(const [i,t] of [[0,'RIFF'],[8,'WAVE'],[12,'fmt '],[36,'data']])for(let j=0;j<t.length;j++)d.setUint8(i+j,t.charCodeAt(j));
 d.setUint32(4,b.byteLength-8,true);d.setUint32(16,16,true);d.setUint16(20,1,true);d.setUint16(22,1,true);d.setUint32(24,22050,true);d.setUint32(28,44100,true);d.setUint16(32,2,true);d.setUint16(34,16,true);d.setUint32(40,count*2,true);
 nativeBattleAudio.prime('data:audio/wav;base64,'+btoa(String.fromCharCode(...new Uint8Array(b))));
}
window.picoBrowserPrimeBattleNative=()=>{if(window.picoBrowserPreferNative?.()&&navigator.userActivation?.isActive===true)primeBattleAudio();};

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
for(const type of ['touchend','click'])document.addEventListener(type,e=>{if(e.isTrusted&&isDosEngine(retro)&&!localAudioMuted()&&sharedAudioContext?.state!=='running')window.picoBrowserUnlockAudio(true).then(()=>retro?.syncSound?.()).catch(()=>{})},{capture:true,passive:true});
// Registered engine artwork and historical information are separate views.
let historyPage=false;window.picoHeritageLanguage='en';
function explicitArtwork(record){
 const o=record.artworkOptions||{};
 const selected=o["show artwork"]??o.graphics??o.artwork??false;
 return o.overlay===true&&selected===true;
}
const ARTWORK_CHECKS={"show artwork":"Show Artwork","overlay":"Overlay","graphics":"Graphics","artwork":"Artwork"};
function artworkUciLine(record,line){
 if(!record?.entry.artwork)return [line];
 const m=line.trim().match(/^option name (.+?) type (\S+)/i);
 if(m){
   const key=m[1].toLowerCase();
   record.nativeOptions.add(key);
   if(Object.hasOwn(ARTWORK_CHECKS,key)&&m[2].toLowerCase()==='check')return ['option name '+ARTWORK_CHECKS[key]+' type check default false'];
 }
 if(line.trim()==='uciok')return [...Object.entries(ARTWORK_CHECKS).filter(([k])=>!record.nativeOptions.has(k)).map(([,name])=>'option name '+name+' type check default false'),line];
 return [line];
}
function setArtworkOption(record,line){
 if(!record?.entry.artwork)return false;
 const m=line.trim().match(/^setoption name (Show Artwork|Overlay|Graphics|Artwork) value (true|false)$/i);
 if(!m)return false;
 const name=m[1].toLowerCase();record.artworkOptions[name]=m[2].toLowerCase()==='true';
 if(name==='overlay')record.gestureOverlay=record.artworkOptions.overlay;
 return !record.nativeOptions.has(name); // shadow-only flag: never send to native worker
}
function refreshInteractive(record,channel){
 const art=battle;if(!art||art.channel!==channel||!record.entry.artwork)return;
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
  else if(wasVisible&&heritage?.channel===channel)artwork(true);
 }
 const current=currentArtwork();$('artToggle').disabled=!(current?.artworkEnabled&&current?.metrics?.viewReady);
}
function activeBattle(){return battle?.artworkEnabled===true?battle:null;}
function hasHistoryPage(){const active=activeBattle();return !!active&&!!heritage&&active.channel===heritage.channel;}
function currentArtwork(){return historyPage&&hasHistoryPage()?heritage:activeBattle()||retro||heritage;}
function artworkPager(){const b=$('overlayPage');if(!b)return;b.hidden=!(visible&&hasHistoryPage());const dock=hasHistoryPage()||currentArtwork()?.dockBack===true;$('artworkControls').dataset.dockBack=dock?'1':'0';$('artHost').style.height=dock?'calc(100% - 46px - env(safe-area-inset-bottom,0px))':'100%';if(hasHistoryPage()&&battle.frame)battle.frame.style.display=historyPage?'none':'block';const de=window.picoHeritageLanguage==='de';b.textContent=historyPage?(de?'‹ Engine-Grafik':'‹ Engine Artwork'):(de?'Geschichte ›':'History ›');}
async function artworkLanguage(){try{const s=await window.picoBrowserSnapshot();if(s?.language)window.picoHeritageLanguage=s.language;}catch{}artworkPager();}
async function turnArtworkPage(){if(!visible||!hasHistoryPage())return;currentArtwork().show(false);historyPage=!historyPage;artwork(true);}
// Like the MAME artwork: a historical engine brings its artwork to the front once per load.
async function autoOpenArtwork(channel){const art=currentArtwork();if(!art||art===retro||art.channel!==channel||art.autoOpened||!(art===heritage||art===activeBattle()||hasHistoryPage())||!document.body.classList.contains('started'))return;art.autoOpened=true;await artworkLanguage();if(currentArtwork()===art&&!visible)artwork(true);}
function closeHeritage(channel){if(heritage?.channel!==channel)return;if(currentArtwork()===heritage)artwork(false);heritage.dispose();heritage=null;if(!currentArtwork()){$("artToggle").disabled=true;$("artNext").disabled=true;$("overlayNext").hidden=false;}}
function artwork(show){
 const art=currentArtwork();if(!art)return;if(show&&(!art.artworkEnabled||!art.metrics?.viewReady))return;
 visible=show;$('artworkPanel').style.top='0';document.documentElement.style.setProperty('--art-top','0px');$('artworkControls').hidden=!show;
 art.show(show);request('artwork_visible',show).catch(e=>log(e.message));$('artToggle').textContent=show?'Hide artwork':'Show artwork';
 if(show)artworkLanguage();else historyPage=false;artworkPager();
 const canCycle=show&&!!art.metrics?.viewCycle;$('artNext').disabled=!canCycle;$('overlayNext').disabled=!canCycle;$('overlayNext').hidden=!canCycle&&(!!battle||!!heritage||isDosEngine(art));
}
window.picoBattleSoundEnabled=()=>!!battle?.shown&&!localAudioMuted();
window.picoBattleNativePlay=(name,opts,gain,fallback)=>window.picoBrowserPreferNative?.()?nativeBattleAudio.play(name,opts,gain,fallback):0;
window.picoBattleNativeStop=()=>nativeBattleAudio.stop();
window.picoBattleNativeReport=()=>nativeBattleAudio.report();
window.picoBattleFetchSample=async name=>{
 const bytes=await PrivateMedia.bytes('battle',name,privateKey());
 if(window.picoBrowserPreferNative?.())nativeBattleAudio.save(name,bytes);
 return new Response(bytes,{headers:{'Content-Type':PrivateMedia.mime('battle',name)}});
};
window.picoBattleViewerReady=win=>battle?.viewerReady(win);
window.picoBattleMove=uci=>battle?.move(uci).catch(e=>notifyError(e.message));
window.picoBattleReport=(where,message)=>log('Battle artwork '+where+': '+message);
window.picoBattleArtworkReport=()=>battle&&({shown:battle.shown,ready:battle.ready,last:battle.last,scene:battle.frame?.contentWindow?.battlechess?.state(),render:battle.frame?.contentWindow?.battlechess?.info(),audio:battle.frame?.contentWindow?.picoBattleAudioReport?.()});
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
const LOCAL_MARKER='local-home-server-mode-marker-not-a-credential-v1';
let localLibraryMode=false;
// The packs may come from another server than the app. The service worker sends all /private-… requests there.
const LIBRARY_URL_KEY='pico-library-url';
function libraryUrl(){let own=null;try{own=localStorage.getItem(LIBRARY_URL_KEY)}catch{}return own||PICO_CONFIG.libraryUrl||'';}
async function storeLibrary(){try{await storedAsset('config:library',{url:libraryUrl(),key:pairedKey()})}catch(e){log('Home Server address could not be stored: '+e.message)}}
try{localLibraryMode=localStorage.getItem('pico-local-library-mode')==='1'}catch{}
async function checkLocalLibrary(){
 await null;await storeLibrary();
 try{const r=await fetch('/private-library/status',{cache:'no-store',credentials:'same-origin'});if(r.ok){localLibraryMode=(await r.json()).local===true;try{localStorage.setItem('pico-local-library-mode',localLibraryMode?'1':'0')}catch{}}else if(r.status===404||r.status===403)localLibraryMode=false;}catch{}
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
async function obtainAsset(name,endpoint,expected){
 const valid=async data=>!expected||Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('')===expected;
 const own=await PicoOwn.get(endpoint);if(own instanceof ArrayBuffer)return own;
 try{const bytes=await storedAsset(name);if(bytes instanceof ArrayBuffer&&await valid(bytes))return bytes}catch(e){log('Local asset storage unavailable: '+e.message)}
 const key=privateKey();if(!key)return null;
 try{const response=await fetch(endpoint,{headers:{Authorization:'Bearer '+key},cache:'no-store'});if(!response.ok)throw Error('Private asset unavailable ('+response.status+')');const bytes=await response.arrayBuffer();if(!await valid(bytes))throw Error('Private asset checksum mismatch');try{await storedAsset(name,bytes)}catch(e){log('Local asset storage unavailable: '+e.message)}return bytes}catch(e){log(e.message);return null}
}
window.picoDOSArtworkReport=()=>isDosEngine(retro)?{id:retro.privateDosId,ready:retro.metrics?.viewReady,shown:!!retro.visible,fen:retro.fen,frames:retro.count,dims:retro.dims,started:retro.started,syncing:retro.syncing,syncFailed:retro.syncFailed,audio:retro.audioReport?.()}:null;
function rememberPairing(){
 const keyInput=$('privateKey');if(keyInput?.value){const key=keyInput.value.trim();if(/^[A-Za-z0-9_-]{40,64}$/.test(key)){installPrivateKey(key);keyInput.value='';}}
}
let previewPaired=false,previewOfflineReady=false,gaiaOfflineReady=false,retroResearchOfflineReady=false,matildaOfflineReady=false,gyalOfflineReady=false,rodent3OfflineReady=false,maia2OfflineReady=false,pfleger100OfflineReady=false,personalitiesPureOfflineReady=false,personalitiesHybridOfflineReady=false,championsPureOfflineReady=false,championsHybridOfflineReady=false;
let randyPythonOfflineReady=false;
const extraModernReady=new Set();
const extraModernFamily=entry=>/^private-preview\/engine\/(demolito|fatfritz2|berserk|sugar|laser|robocide|vajolet|dragontooth|igel|rubichess|saruman|shashchess|crystal|igel-nn|honey13-siblings|mcbrain)\//.exec(entry?.worker||'')?.[1]||null;
// Dedicated private C/UCI reactor adapter. Commands are queued until its genuine
// WASM worker is loaded. The engine's bestmove comes only from native C search;
// stop is cooperative via per-search SharedArrayBuffer, never a fake held PV.
function retroResearchWorker(entry){
 let channel=null,closed=false,pending=[];
 const proxy={onmessage:null,onerror:null,postMessage(input){if(closed)return;if(channel)channel.send(input);else pending.push(input);},terminate(){closed=true;pending=[];channel?.close();}};
 const fail=e=>{if(closed)return;closed=true;pending=[];channel?.close();proxy.onerror?.({message:String(e.message||e)});};
 import('/private-preview/engine/retroresearch/channel.mjs').then(({RetroChannel})=>{
  if(closed)return;
  channel=new RetroChannel(entry.retroResearch,line=>{if(!closed)proxy.onmessage?.({data:line});},fail);
  for(const input of pending.splice(0))channel.send(input);
 }).catch(fail);return proxy;
}

async function previewManifest(){
 const r=await fetch('./private-preview-index.json');if(!r.ok)throw Error('Private preview index unavailable');return await r.json();
}
async function validateLocalPreview(prefix=null){
 if(!navigator.serviceWorker?.controller)return false;
 try{
  const selected=Object.entries(await previewManifest()).filter(([path])=>prefix?path.startsWith(prefix):!path.startsWith('engine/gaia452/')&&!path.startsWith('engine/retroresearch/')&&!path.startsWith('engine/matilda/')&&!path.startsWith('engine/lc0-gyal/')&&!path.startsWith('engine/rodent3/')&&!path.startsWith('engine/randy-python/')&& !/^(?:engine\/(?:demolito|fatfritz2|berserk|sugar|laser|robocide|vajolet|dragontooth|igel|rubichess|saruman|shashchess|crystal|igel-nn|honey13-siblings|mcbrain)\/)/.test(path)&&!path.startsWith('engine/maia2/')&&!path.startsWith('engine/maia-pfleger100/')&&!path.startsWith('engine/personalities-pure/')&&!path.startsWith('engine/personalities-hybrid/')&&!path.startsWith('engine/personalities-champions/')&&!path.startsWith('heritage-private/')&&!path.startsWith('retro-robotadv-sound/')&&!path.startsWith('narrator/'));
  if(!selected.length)return false;
  const own=new Set(await PicoOwn.paths());
  for(const [path,entry] of selected){
   if(own.has('/private-preview/'+path))continue;
   const bytes=await storedAsset('preview:'+entry.sha256);
   if(!(bytes instanceof ArrayBuffer)||bytes.byteLength!==entry.size)return false;
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
   if(digest!==entry.sha256)return false;
  }
  return true;
 }catch{return false;}
}

let localFamilies=new Set();
const previewFamily=path=>path.replace(/^private-preview\//,'').split('/').slice(0,2).join('/');
async function findLocalFamilies(){
 const keys=await packStoredKeys(),missing=new Set(),all=new Set();
 for(const [path,e] of Object.entries(await previewManifest())){const f=previewFamily(path);all.add(f);if(!keys.has('preview:'+e.sha256)&&!keys.has('own:/private-preview/'+path))missing.add(f);}
 localFamilies=new Set([...all].filter(f=>!missing.has(f)));
}
// Templates and styles of the web client ask for /static/…, which is inside the app folder here.
function inAppFolder(html,base){return html.replace(/(["'(=])\/static\//g,(_,c)=>c+base+'static/');}
async function pairPrivatePreview(){
 await localLibraryReady;
 previewPaired=false;
 if(localLibraryMode){try{const r=await fetch('/private-library/status',{cache:'no-store',credentials:'same-origin'});previewPaired=r.ok&&(await r.json()).local===true;}catch{}renderPrivateLibraryStatus();return previewPaired;}
 if(!privateKey()||!catalog.some(e=>e.privatePreview)){renderPrivateLibraryStatus();return false;}
 try {
  const r=await fetch('/private-preview/pair',{method:'POST',headers:{Authorization:'Bearer '+privateKey()},cache:'no-store',credentials:'same-origin'});
  previewPaired=r.status===204;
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
  installPrivateKey(key);input.value='';await catalogReady;if(!await pairPrivatePreview())throw Error('Pairing saved, but Home Server verification failed.');
  status.textContent='Device paired. Your private library is now available.';$('privateLibraryDialog').close();
 }catch(err){status.textContent=String(err.message||err)}finally{button.disabled=false;}
});

async function assetsFor(entry,manual=false,artworkEnabled=false){
 const cacheId=entry.id+':'+(artworkEnabled?'artwork':'headless');
 if(!manual&&retroAssets.has(cacheId))return retroAssets.get(cacheId);
 const task=(async()=>{
  const roms={};
  for(const name of entry.romArchives){
   const legacy=entry.driver==='mm5'&&name==='mm5.zip'?'mm5-rom':null;
   const storedName=entry.romDigests?.[name]?'rom:sha256:'+entry.romDigests[name]:(legacy||'rom:'+name);
   const bytes=await obtainAsset(storedName,'/private-mame/roms/'+name,entry.romDigests?.[name]);
   if(!(bytes instanceof ArrayBuffer))throw Error(entry.name+' needs the ROM set '+name+'. Load it from a file on the start page, or connect to your Home Server.');
   roms[name]=bytes;
  }
  const art=artworkEnabled&&entry.artworkArchive?await obtainAsset(entry.artworkDigest?'art:sha256:'+entry.artworkDigest:'art:'+entry.artworkArchive,'/private-mame/artwork/'+entry.artworkArchive,entry.artworkDigest):null;
  if($('assetStatus'))$('assetStatus').textContent=entry.name+(art?' ROM and artwork ready':' ROM ready (no external artwork)');
  return {roms,art};
 })();
 // Keep only one staged Retro bundle in memory; all verified assets remain in IndexedDB.
 retroAssets.clear();retroAssets.set(cacheId,task);
 try{return await task}catch(e){retroAssets.delete(cacheId);throw e;}
}
let offlineAbort=null,packRemovalBusy=false;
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
function packGroupFor(e){return (PICO_CONFIG.packs.find(p=>p.manufacturers?.includes(e.manufacturer))||PICO_CONFIG.packs.find(p=>p.category&&p.category===e.category||p.kind&&p.kind===e.kind))?.id||PACK_REST;}
function readRemovedPacks(){try{const a=JSON.parse(localStorage.getItem(PACK_REMOVED_KEY)||'[]');return new Set(Array.isArray(a)?a.filter(id=>PACK_GROUPS[id]?.engine&&!PACK_GROUPS[id].required):[]);}catch{return new Set();}}
let removedPacks=readRemovedPacks();
function writeRemovedPacks(next){localStorage.setItem(PACK_REMOVED_KEY,JSON.stringify([...next].sort()));removedPacks=next;}
function enabledPackEngine(e){return e.id==='stockfish'||!removedPacks.has(packGroupFor(e));}
function renderEngineChoices(){
 const prior=$('engine').value,groups=new Map(),entries=catalog.filter(enabledPackEngine);
 for(const e of entries){const name=e.heritageCard||e.artwork==='pionier'||e.artwork==='crayblitz'?'Historical / '+(e.manufacturer||'Other'):e.category==='retro'?'Retro / MAME':e.category==='modern'?(e.manufacturer||'Other Modern Engines'):e.manufacturer||'Special Engines';const label=e.manufacturer==='Pico Personalities'?'Pico Personalities':name;if(!groups.has(label)){const g=document.createElement('optgroup');g.label=label;groups.set(label,g)}groups.get(label).append(new Option(e.name,e.id))}
 $('engine').replaceChildren(...groups.values());try{const saved=JSON.parse(loadPreferences()).engine;if(saved?.enabled){const match=entries.find(e=>String(saved.value).endsWith('/'+e.file));if(match){$('engine').value=match.id;return}}}catch{}if(entries.some(e=>e.id===prior))$('engine').value=prior;else $('engine').value='stockfish';
}
window.picoBrowserUpdateBusy=()=>!!(offlineAbort||dosBatchPromise||packRemovalBusy);
function eligibleEnginePacks(){return [...($('enginePackSelections')?.querySelectorAll('input[type="checkbox"]')||[])].filter(e=>!e.matches(':disabled')&&!e.closest('[hidden],[aria-hidden="true"],[aria-disabled="true"]')&&e.getClientRects().length>0&&getComputedStyle(e).visibility==='visible');}
function selectedPackIds(){return new Set(eligibleEnginePacks().filter(e=>e.checked).map(e=>e.id));}
function refreshPackSelection(){const choices=eligibleEnginePacks(),count=choices.filter(e=>e.checked).length,busy=!!offlineAbort||!!dosBatchPromise||packRemovalBusy||!!core;if($('packSelectionCount'))$('packSelectionCount').textContent=`${count} of ${choices.length} selected`;if($('selectAllPacks'))$('selectAllPacks').disabled=busy||choices.length===0||count===choices.length;if($('clearPackSelection'))$('clearPackSelection').disabled=busy||count===0;if($('removeSelectedPacks'))$('removeSelectedPacks').disabled=busy||count===0;if($('prepareOffline'))$('prepareOffline').disabled=busy||count===0;}
function chooseEnginePacks(checked){if(offlineAbort||packRemovalBusy||core)return;for(const e of eligibleEnginePacks())e.checked=checked;refreshPackSelection();}
$('selectAllPacks')?.addEventListener('click',()=>chooseEnginePacks(true));$('clearPackSelection')?.addEventListener('click',()=>chooseEnginePacks(false));$('enginePackSelections')?.addEventListener('change',refreshPackSelection);$('offlineLibrary')?.addEventListener('toggle',refreshPackSelection);
const packStatusIds=Object.keys(PACK_GROUPS);let packStatusGeneration=0;
function packBadge(id,text,state='checking'){
 const input=$(id);if(!input)return;let badge=$('packStatus-'+id);if(!badge){badge=document.createElement('span');badge.className='packStatus';badge.id='packStatus-'+id;input.parentElement.append(badge);input.setAttribute('aria-describedby',badge.id);}
 badge.textContent=(removedPacks.has(id)?'Removed from menu · ':'')+text;badge.dataset.state=state;
}
async function packStoredKeys(){const db=await localAssets();try{return await new Promise((ok,no)=>{const tx=db.transaction('files','readonly'),rq=tx.objectStore('files').getAllKeys();rq.onsuccess=()=>ok(new Set(rq.result));rq.onerror=()=>no(rq.error);});}finally{db.close();}}
const FULL_ASSETS=[{key:'cache:/engine/full/stockfish-19-single.js',sha256:'e0e7d840d43fdd3070ff90390573dc75f89ff36798ac94b9daf1e5a83343fd08',size:28260},{key:'cache:/engine/full/stockfish-19-single.wasm',sha256:'991bede2f253ebb08ff01fcc48270f4b9c8e66b12d5bd5f8d6f52eb3e3b3a740',size:99169054}];
async function packStatusExpected(keys){
 const groups=new Map(packStatusIds.map(id=>[id,new Map()])),owners=new Map(),familyOwners=new Map();
 const add=(id,e)=>{id=packId(id);if(!PACK_GROUPS[id]||!e.sha256||!/^[a-f0-9]{64}$/.test(e.sha256))throw Error('Invalid pack asset mapping');if(!groups.get(id))throw Error('Missing pack mapping');groups.get(id).set(e.key,e);if(!owners.has(e.key))owners.set(e.key,new Set());owners.get(e.key).add(id)};
 const fetchJson=async url=>{const r=await fetch(url);if(!r.ok)throw Error('Pack metadata unavailable');return r.json();};
 for(const e of catalog){if(e.own)continue;const id=packGroupFor(e);if(e.privatePreview){const family=e.worker.replace(/^private-preview\//,'').split('/').slice(0,2).join('/');if(!familyOwners.has(family))familyOwners.set(family,new Set());familyOwners.get(family).add(id);}if(e.kind==='python'&&e.id!=='pgn_engine'&&!e.privatePreview)add(id,{key:'historic:'+e.id+':'+e.sourceDigest,sha256:e.sourceDigest,url:'/private-historic/'+e.pythonSource,label:e.name});if(e.kind==='retro'){for(const name of e.romArchives){const sha=e.romDigests?.[name];add(id,{key:'rom:sha256:'+sha,sha256:sha,url:'/private-mame/roms/'+name,label:e.name+' ROM'});}if(e.artworkArchive){const sha=e.artworkDigest;add(id,{key:'art:sha256:'+sha,sha256:sha,url:'/private-mame/artwork/'+e.artworkArchive,label:e.name+' artwork'});}}}
 for(const [path,e] of Object.entries(await previewManifest())){if(path.startsWith('narrator/'))continue;const family=path.split('/').slice(0,2).join('/');if(family==='engine/maia-pfleger100'&&!familyOwners.has(family))continue;const mapped=familyOwners.get(family)||(path.startsWith('crayblitz-artwork/')?new Set(['keepMainframe']):path.startsWith('retro-robotadv-sound/')?new Set(['keepRetro']):path.startsWith('heritage-private/')?new Set(e.packGroups?.length?e.packGroups:['keepPaper','keepMainframe','keepMilestones']):null);if(!mapped?.size)throw Error('Unassigned engine asset: '+path);for(const id of mapped)add(id,{key:'preview:'+e.sha256,sha256:e.sha256,size:e.size,url:'/private-preview/'+path,label:path});}
 const dos=await dosManifest();for(const [id,a] of Object.entries(dosPackAdapters)){const e=dos[id];if(e)add('keepDos',{key:a.key,sha256:e.sha256,size:e.size,dos:true,label:dosRegistry[id].name});}
 for(const [id,e] of Object.entries(await fetchJson('./private-books.json')))add('keepBooks',{key:'book:'+e.name+':'+e.sha256,sha256:e.sha256,size:e.size,url:'/private-books/'+e.name,label:e.name,bookName:e.name});
 for(const [id,e] of Object.entries(await fetchJson('./private-voices.json')))add('keepVoices',{key:'voice:'+id+':'+e.sha256,sha256:e.sha256,size:e.size,url:'/private-voices/'+e.name,label:id,voiceId:id});
 for(const e of FULL_ASSETS){add('keepStandard',{...e,label:'Stockfish 19 Full',cache:true});if(catalog.some(e=>e.worker?.includes('/personalities-hybrid/')))add('keepPersonalities',{...e,label:'Shared Stockfish 19 Full',cache:true});}
 let media=null;try{media=await storedAsset('media:manifest:v1');}catch{}if(privateKey())try{const r=await fetch('/private-media/manifest.json?schema=3',{headers:{Authorization:'Bearer '+privateKey()},cache:'no-store'});if(r.ok)media=await r.json();}catch{};
 let mediaKnown=false;if(media?.version===1&&media.pgn_games&&media.pgn_audio&&media.battle){mediaKnown=true;for(const group of ['pgn_games','pgn_audio','pgn_indexes','battle'])for(const [name,e] of Object.entries(media[group]||{}))add('keepOther',{key:'media:sha256:'+e.sha256,sha256:e.sha256,size:e.size,media:true,url:PrivateMedia.route(group,name),label:name});}
 return {groups,owners,mediaKnown};
}
const packSize=n=>n>=1e9?(n/1e9).toFixed(2)+' GB':n>=1e6?(n/1e6).toFixed(1)+' MB':(n/1e3).toFixed(1)+' kB';
async function validPackBytes(e,keys){if(e.url&&keys.has('own:'+e.url))return {valid:true,length:0};if(!e.cache&&!keys.has(e.key))return {valid:false,length:0};try{let data;if(e.cache){for(const name of await caches.keys()){const r=await (await caches.open(name)).match(e.key.slice(6));if(r?.ok){data=await r.arrayBuffer();if(data instanceof ArrayBuffer&&(!Number.isFinite(e.size)||data.byteLength===e.size)&&await dosDigest(data)===e.sha256)return {valid:true,length:data.byteLength};}}}else{data=await storedAsset(e.key);if(data instanceof ArrayBuffer&&(!Number.isFinite(e.size)||data.byteLength===e.size)&&await dosDigest(data)===e.sha256)return {valid:true,length:data.byteLength};}}catch{}return {valid:false,length:0};}
async function refreshOfflinePackStatus(){
 if(offlineAbort||dosBatchPromise||packRemovalBusy||core||document.hidden)return;
 const generation=++packStatusGeneration,active=()=>generation===packStatusGeneration&&!offlineAbort&&!dosBatchPromise&&!packRemovalBusy&&!core&&!document.hidden;
 for(const id of packStatusIds)packBadge(id,id==='keepStandard'?'Built in · required':'Checking…',id==='keepStandard'?'downloaded':'checking');
 try{
  const keys=await packStoredKeys(),{groups,mediaKnown}=await packStatusExpected(keys);if(!active())return;const results=new Map();
  for(const [id,items] of groups){
   if(!active())return;if(id==='keepStandard')continue;if(id===PACK_MEDIA&&!mediaKnown&&privateKey()){packBadge(id,'Connect to check all media','unknown');continue;}
   if(!items.size){const own=catalog.filter(e=>e.own&&packGroupFor(e)===id).length;packBadge(id,own?own+(own===1?' own engine':' own engines'):'Nothing offered by this server',own?'downloaded':'not');continue;}let saved=0,bytes=0;
   for(const e of items.values()){if(!active())return;if(!results.has(e.key)){results.set(e.key,await validPackBytes(e,keys));if(keys.has(e.key))await new Promise(r=>setTimeout(r,0));}const r=results.get(e.key);if(r.valid){saved++;bytes+=r.length;}}
   if(!active())return;if(saved===items.size)packBadge(id,'Downloaded · '+packSize(bytes),'downloaded');else if(saved>0)packBadge(id,`Partial · ${saved}/${items.size} files · ${packSize(bytes)}`,'partial');else packBadge(id,'Not downloaded','not');
  }
 }catch(e){if(active())for(const id of packStatusIds)if($('packStatus-'+id)?.dataset.state==='checking')packBadge(id,'Unable to check','unknown');}
}
window.picoOfflinePackStatusRefresh=refreshOfflinePackStatus;
async function saveOfflineAsset(job,signal){
 let bytes=null;try{bytes=await storedAsset(job.key)}catch{}if(bytes instanceof ArrayBuffer&&(!Number.isFinite(job.size)||bytes.byteLength===job.size)&&await dosDigest(bytes)===job.sha256)return;
 const key=privateKey();if(!key)throw Error('Open your private Home Server first.');const r=await fetch(job.url,{headers:{Authorization:'Bearer '+key},cache:'no-store',signal});if(!r.ok)throw Error(job.label+' unavailable ('+r.status+')');bytes=await r.arrayBuffer();if((Number.isFinite(job.size)&&bytes.byteLength!==job.size)||await dosDigest(bytes)!==job.sha256)throw Error(job.label+' checksum mismatch');await storedAsset(job.key,bytes);
}
async function removeExactCachePath(key){const path=key.slice(6);if(!FULL_ASSETS.some(e=>e.key===key))throw Error('Refusing to remove core application cache');for(const n of await caches.keys())await (await caches.open(n)).delete(path);}
async function saveFullAsset(e,signal){if((await validPackBytes(e,new Set())).valid)return;await removeExactCachePath(e.key);await navigator.serviceWorker.ready;if(!navigator.serviceWorker.controller)throw Error('Application cache is not ready yet; please try again.');const r=await fetch(e.key.slice(6),{cache:'no-store',signal});if(!r.ok)throw Error('Stockfish download failed.');try{await r.body?.cancel()}catch{}if(!(await validPackBytes(e,new Set())).valid)throw Error('Stockfish checksum/cache mismatch');}
$('prepareOffline')?.addEventListener('click',async()=>{
 if(offlineAbort||packRemovalBusy||dosBatchPromise||core)return;await catalogReady;if(offlineAbort||packRemovalBusy||dosBatchPromise||core)return;rememberPairing();const selected=selectedPackIds();if(!selected.size)return;
 const controller=new AbortController();offlineAbort=controller;++packStatusGeneration;for(const id of selected)packBadge(id,'Downloading…','checking');$('cancelOffline').disabled=false;refreshPackSelection();
 const progress=$('offlineProgress');try{
  const keys=await packStoredKeys(),{groups}=await packStatusExpected(keys),jobs=new Map();let dos=false,media=false;
  for(const id of selected){for(const e of groups.get(id).values()){if(e.dos)dos=true;else if(e.media)media=true;else jobs.set(e.key,e);}if(id===PACK_MEDIA&&privateKey()&&catalog.some(e=>e.id==='pgn_engine'))media=true;}
  if(navigator.storage?.persist)try{await navigator.storage.persist()}catch{}
  let i=0;for(const job of jobs.values()){if(controller.signal.aborted)throw new DOMException('Cancelled','AbortError');progress.textContent=`${++i} / ${jobs.size} — ${job.label}`;if(job.cache)await saveFullAsset(job,controller.signal);else await saveOfflineAsset(job,controller.signal);}
  if(dos)await installDosPack(null,controller.signal,msg=>progress.textContent=msg);
  if(media)await PrivateMedia.prepare(['pgn_games','pgn_audio','pgn_indexes','battle'],privateKey(),{signal:controller.signal,progress:(done,total,group,name)=>{progress.textContent=done+' / '+total+' — Local media '+(name||'saved')}});
  if(controller.signal.aborted)throw new DOMException('Cancelled','AbortError');const next=new Set([...removedPacks].filter(id=>!selected.has(id)));writeRemovedPacks(next);renderEngineChoices();progress.textContent='Selected packs are saved and enabled on this device. Offline use is ready.';
 }catch(e){progress.textContent=e.name==='AbortError'||e.message==='Cancelled'?'Cancelled. Already saved items are retained.':String(e.message||e);log(progress.textContent)}
 finally{offlineAbort=null;$('cancelOffline').disabled=true;refreshPackSelection();refreshOfflinePackStatus()}
});
$('cancelOffline')?.addEventListener('click',()=>offlineAbort?.abort());
function protectedResourceKeys(groups){const preserve=new Set();let prefs={};try{prefs=JSON.parse(loadPreferences())}catch{};const book=prefs.book?.value?.split('/').pop();for(const e of groups.get('keepBooks').values())if(e.bookName==='a-nobook.bin'||e.bookName===book)preserve.add(e.key);const voices=new Set(['en:christina',prefs['computer-voice']?.value,prefs['user-voice']?.value]);for(const e of groups.get('keepVoices').values())if(voices.has(e.voiceId))preserve.add(e.key);return preserve;}
async function deletePackIdb(keys){if(!keys.length)return;const db=await localAssets();try{await new Promise((ok,no)=>{const tx=db.transaction('files','readwrite');tx.oncomplete=ok;tx.onerror=()=>no(tx.error);tx.onabort=()=>no(tx.error||Error('Removal cancelled'));for(const key of keys)tx.objectStore('files').delete(key);});}finally{db.close();}}
async function removeSelectedPacks(){
 const progress=$('offlineProgress');if(core||offlineAbort||dosBatchPromise||packRemovalBusy){progress.textContent='Finish the import or stop PicoChess before removing packs.';return false;}await catalogReady;if(core||offlineAbort||dosBatchPromise||packRemovalBusy)return false;const selected=selectedPackIds();if(!selected.size)return false;
 const titles=[...selected].map(id=>PACK_GROUPS[id].name);let savedEngine='';try{savedEngine=JSON.parse(loadPreferences()).engine?.value||''}catch{}const saved=catalog.find(e=>savedEngine.endsWith('/'+e.file));const fallback=saved&&selected.has(packGroupFor(saved))?' The saved engine is in a selected pack; next Start will use built-in Stockfish.':'';
 if(!confirm('Remove these packs from this device?\n\n'+titles.join('\n')+'\n\nShared files, built-in Stockfish, active book/voices, personal games and settings will be kept.'+fallback))return false;
 packRemovalBusy=true;++packStatusGeneration;refreshPackSelection();progress.textContent='Checking pack ownership…';let previous=new Set(removedPacks),stateWritten=false;
 try{
  const keys=await packStoredKeys(),{groups,owners,mediaKnown}=await packStatusExpected(keys);if(selected.has(PACK_MEDIA)&&!mediaKnown&&[...keys].some(k=>typeof k==='string'&&k.startsWith('media:sha256:')))throw Error('Connect to Home Server to verify ownership of PGN/Battle media before removing this pack.');
  const next=new Set(previous);for(const id of selected)if(PACK_GROUPS[id].engine&&!PACK_GROUPS[id].required)next.add(id);
  const protectedKeys=protectedResourceKeys(groups),idb=[],cache=[];let retained=0;const candidates=new Map();for(const id of selected)for(const e of groups.get(id).values())candidates.set(e.key,e);
  for(const [key,e] of candidates){if(protectedKeys.has(key)||[...owners.get(key)].some(id=>!selected.has(id)&&!next.has(id))){if(keys.has(key))retained++;continue;}if(e.cache)cache.push(key);else if(keys.has(key))idb.push(key);if(e.url&&keys.has('own:'+e.url))idb.push('own:'+e.url);}
  // Persist the disabled catalogue first. If deletion fails, restore it. A
  // crash between operations can only retain extra bytes, never expose a
  // partly removed engine. IDB deletion is a single atomic transaction.
  writeRemovedPacks(next);stateWritten=true;try{await deletePackIdb(idb);}catch(e){writeRemovedPacks(previous);stateWritten=false;throw e;}
  let cacheFailures=0;for(const key of cache)try{await removeExactCachePath(key)}catch{cacheFailures++;}
  if(selected.has(PACK_DOS))for(const a of Object.values(dosPackAdapters))a.remember(null);
  renderEngineChoices();progress.textContent=`${[...selected].some(id=>PACK_GROUPS[id].engine)?'Selected engine packs removed from the menu.':'Selected download resources removed.'} ${idb.length} saved files removed; shared/active files retained (${retained}).`+(cacheFailures?' Some optional cached files could not be removed.':'');return true;
 }catch(e){if(stateWritten)renderEngineChoices();progress.textContent='Removal not completed: '+String(e.message||e);return false;}
 finally{packRemovalBusy=false;refreshPackSelection();refreshOfflinePackStatus()}
}
$('removeSelectedPacks')?.addEventListener('click',removeSelectedPacks);
refreshPackSelection();
async function refreshOwnSummary(){
 const paths=await PicoOwn.paths(),count=p=>paths.filter(x=>x.startsWith(p)).length,engines=(await PicoOwn.catalog()).length;
 const parts=[[engines,'engines'],[count('/private-mame/roms/'),'ROM sets'],[count('/private-mame/artwork/'),'artworks'],[count('/private-books/'),'books'],[count('/private-voices/'),'voices'],[count('/private-preview/narrator/'),'Narrator voices'],[count('/private-historic/'),'historical engines'],[count('/private-pgn/'),'PGN files'],[count('/private-battle/'),'Battle Chess sounds']].filter(([n])=>n).map(([n,t])=>n+' '+t);
 $('ownSummary').textContent=paths.length||engines?'Own versions on this device: '+(parts.join(', ')||paths.length+' files')+'.':'';$('ownRemove').hidden=!paths.length&&!engines;
}
const ownDos=()=>window.fflate?Object.fromEntries(Object.entries(dosRegistry).map(([id,h])=>[id,h.importFile])):{};
async function importOwnFiles(files){
 if(!files.length||offlineAbort||packRemovalBusy||dosBatchPromise||core)return null;
 const controller=new AbortController(),status=$('ownStatus');offlineAbort=controller;++packStatusGeneration;$('ownCancel').disabled=false;$('ownFiles').disabled=true;$('start').disabled=true;refreshPackSelection();
 try{
  if(navigator.storage?.persist)try{await navigator.storage.persist()}catch{}
  await catalogReady;const json=async n=>{const r=await fetch(n);if(!r.ok)throw Error('Missing '+n);return r.json();};
  const {groups}=await packStatusExpected(new Set()),known=new Map();for(const items of groups.values())for(const e of items.values())if(e.url)known.set(e.url,e);
  // One file can serve several engines: the pack list has it once, the pack file under every path.
  for(const [path,e] of Object.entries(await previewManifest()))known.set('/private-preview/'+path,{key:'preview:'+e.sha256,sha256:e.sha256});
  const {done,skipped}=await PicoImport.importFiles([...files],{catalog,expected:p=>known.get(p),voices:await json('./private-voices.json'),narrator:await json('./narrator-packs.json'),dos:ownDos(),save:storedAsset},m=>status.textContent=m,controller.signal);
  const names={roms:'ROM sets',artwork:'artworks',engines:'engines',assets:'engine files',books:'books',voices:'voices',narrator:'Narrator voices',historic:'historical engines',pgn:'PGN files',sounds:'sounds',dos:'DOS programs'};
  const text=Object.entries(names).filter(([k])=>done[k]).map(([k,n])=>done[k]+' '+n).join(', ');
  status.textContent=(text?'Loaded: '+text+'.':'Nothing was loaded.')+(skipped.length?' Not loaded: '+skipped.slice(0,6).map(s=>s.name+' ('+s.why+')').join('; ')+(skipped.length>6?' and '+(skipped.length-6)+' more.':'.'):'');
  // A pack that was removed from the menu before comes back with its files.
  const entries=await fetch('./engine-catalog.json').then(r=>r.json());catalog=[...entries,...await PicoOwn.catalog()];
  if(done.dos||done.engines||done.assets||done.roms||done.historic||done.pgn)writeRemovedPacks(new Set([...removedPacks].filter(id=>!(done.dos&&id===PACK_DOS||done.roms&&id===packId('keepRetro')||done.pgn&&id===PACK_MEDIA||(done.engines||done.assets||done.historic)))));
  retroAssets.clear();renderEngineChoices();return {done,skipped};
 }catch(e){status.textContent=e.name==='AbortError'?'Cancelled. Files loaded so far are kept.':e.name==='QuotaExceededError'?'Not enough storage on this device. Files loaded so far are kept.':String(e.message||e);return null;}
 finally{offlineAbort=null;$('ownCancel').disabled=true;$('ownFiles').disabled=false;$('ownFiles').value='';$('start').disabled=false;refreshPackSelection();refreshOwnSummary();refreshOfflinePackStatus();}
}
$('ownFiles').addEventListener('change',e=>importOwnFiles(e.target.files));
$('ownCancel').addEventListener('click',()=>offlineAbort?.abort());
$('ownRemove').addEventListener('click',async()=>{if(core||offlineAbort||packRemovalBusy||!confirm('Remove all own files from this device? Packs downloaded from the Home Server, games and settings are kept.'))return;await PicoOwn.clear();catalog=catalog.filter(e=>!e.own);retroAssets.clear();renderEngineChoices();$('ownStatus').textContent='Own files removed.';refreshOwnSummary();refreshOfflinePackStatus();});
refreshOwnSummary();
$('libraryUrl').value=libraryUrl();
$('libraryUrlSave').addEventListener('click',async()=>{
 const raw=$('libraryUrl').value.trim().replace(/\/+$/,''),status=$('libraryUrlStatus');
 try{if(raw){const u=new URL(raw);if(u.protocol!=='https:'||u.pathname!=='/'||u.search||u.username)throw Error();}}catch{status.textContent='Enter an address like https://my-server.local:8453';return;}
 try{raw&&raw!==location.origin?localStorage.setItem(LIBRARY_URL_KEY,raw):localStorage.removeItem(LIBRARY_URL_KEY)}catch{}
 await storeLibrary();location.reload();
});
if(PICO_CONFIG.movedTo&&new URL(PICO_CONFIG.movedTo).origin!==location.origin){
 const box=document.createElement('p');box.id='movedNotice';box.setAttribute('role','status');box.append('PicoChess has moved. Updates now come from ',Object.assign(document.createElement('a'),{href:PICO_CONFIG.movedTo,textContent:PICO_CONFIG.movedTo}),'. Open this address and add it to the Home Screen. Files stay with the old address, so load your packs again there.');$('setup').prepend(box);
}
const catalogReady=localLibraryReady.then(()=>fetch('./engine-catalog.json')).then(r=>{if(!r.ok)throw Error('Engine catalogue unavailable');return r.json()}).then(async entries=>{catalog=[...entries,...await PicoOwn.catalog()];renderEngineChoices();$('start').disabled=false;if($('status').textContent.includes('catalogue'))$('status').textContent='Ready';renderPrivateLibraryStatus();if(privateKey())pairPrivatePreview();refreshPackSelection();});
$('start').disabled=true;
catalogReady.catch(e=>{$('status').textContent=e.message;});
catalogReady.then(()=>refreshOfflinePackStatus()).catch(()=>{});
window.addEventListener('pageshow',()=>{if(!core)catalogReady.then(()=>refreshOfflinePackStatus()).catch(()=>{})});
document.addEventListener('visibilitychange',()=>{if(document.hidden)++packStatusGeneration;else if(!core)catalogReady.then(()=>refreshOfflinePackStatus()).catch(()=>{})});
$('start').onclick=async()=>{
 await catalogReady;
 if(core)return;
 ++packStatusGeneration;
 startAt=performance.now();$('start').disabled=true;$('status').textContent='Preparing local assets…';
 rememberPairing();
 await pairPrivatePreview();
 if(!previewPaired){try{await findLocalFamilies()}catch{}previewOfflineReady=await validateLocalPreview();gaiaOfflineReady=await validateLocalPreview('engine/gaia452/');retroResearchOfflineReady=await validateLocalPreview('engine/retroresearch/');matildaOfflineReady=await validateLocalPreview('engine/matilda/');gyalOfflineReady=await validateLocalPreview('engine/lc0-gyal/');rodent3OfflineReady=await validateLocalPreview('engine/rodent3/');randyPythonOfflineReady=await validateLocalPreview('engine/randy-python/');extraModernReady.clear();for(const name of ['demolito','fatfritz2','berserk','sugar','laser','robocide','vajolet','dragontooth','igel','rubichess','saruman','shashchess','crystal','igel-nn','honey13-siblings','mcbrain'])if(await validateLocalPreview('engine/'+name+'/'))extraModernReady.add(name);maia2OfflineReady=await validateLocalPreview('engine/maia2/');pfleger100OfflineReady=await validateLocalPreview('engine/maia-pfleger100/');personalitiesPureOfflineReady=await validateLocalPreview('engine/personalities-pure/');personalitiesHybridOfflineReady=personalitiesPureOfflineReady&&await validateLocalPreview('engine/personalities-hybrid/')&&(await Promise.all(FULL_ASSETS.map(e=>validPackBytes({...e,cache:true},new Set())))).every(e=>e.valid);championsPureOfflineReady=personalitiesPureOfflineReady&&await validateLocalPreview('engine/personalities-champions/pure/');championsHybridOfflineReady=await validateLocalPreview('engine/personalities-hybrid/')&&await validateLocalPreview('engine/personalities-champions/hybrid/')&&(await Promise.all(FULL_ASSETS.map(e=>validPackBytes({...e,cache:true},new Set())))).every(e=>e.valid);}
 const chosen=catalog.find(e=>e.id===$('engine').value);
 try{if(chosen?.kind==='dos')await ensureDosLocal(chosen.id);if(chosen?.kind==='retro'){const p=JSON.parse(loadPreferences()).rdisplay;const enabled=!!p?.enabled&&/^(true|on|1|yes)$/i.test(String(p.value));await assetsFor(chosen,true,enabled)}}catch(e){$('status').textContent=e.message;notifyError(e.message);$('start').disabled=false;return;}

 $('status').textContent='Starting original PicoChess…';
 const wantsEvo=selectedBoard()==='evo-wifi'&&!$('bridgeTest').checked&&!$('virtualBoard').checked;
 if(wantsEvo){
  const host=savedBoardIP;
  try{await connectEvo(host,true,false);}
  catch(e){boardBridge=null;showEvoStatus('Chessnut Evo disconnected — '+e.message);notifyError('Chessnut Evo disconnected. Reconnect or select No E-Board in the bottom-left E-Board menu.');}
 }else if($('bridgeTest')?.checked){
  try{boardBridge=new PicoBoardBridge(privateKey(),m=>request('board_receive',JSON.stringify(m)),e=>notifyError(e.message),$('bridgeProtocol').value);await boardBridge.connect();}
  catch(e){notifyError(e.message);$('status').textContent='Board bridge unavailable';$('start').disabled=false;return;}
 }
 coreBoardMode=wantsEvo?'evo-wifi':(boardBridge||$('virtualBoard').checked?'development':'screen');
 core=new Worker('./worker.js');core.onerror=e=>{$('status').textContent='Worker failed: '+e.message};
 core.onmessage=async({data:d})=>{
  if(d.type==='preferences'){try{localStorage.setItem(PREF_KEY,d.data);if(pgnVoice)pgnVoice.volume=window.picoBrowserVoiceVolume()}catch(e){log('Preference persistence unavailable: '+e.message)}return;}
  if(d.type==='stage'){$('status').textContent=d.message;log(d.message+' ('+((performance.now()-startAt)/1000).toFixed(1)+' s)');return;}
  if(d.type==='log'){log(d.line);return;}
  if(d.type==='notice'){notifyError(d.message);return;}
  if(d.type==='archive-status'){archiveFiles=d.files;return;}
  if(d.type==='voice-status'){voicePacks=d.loaded;return;}
  if(d.type==='engine-open'){
   const entry=catalog.find(e=>d.exe.endsWith('/'+e.file)||(e.kind==='retro'&&d.exe.endsWith('/'+e.file+'_art')));
   const artworkEnabled=entry?.kind==='retro'&&d.exe.endsWith('/'+entry.file+'_art');
   const fail=message=>{log(message);core.postMessage({type:'uci-exit',channel:d.channel,code:1})};
   const line=line=>{const record=engines.get(d.channel),overlay=line.trim().match(/^option name Overlay type check default (true|false)$/i);
     if(record&&overlay&&!record.entry.artwork)record.gestureOverlay=overlay[1].toLowerCase()==='true';
     for(const output of artworkUciLine(record,line))core.postMessage({type:'uci-line',channel:d.channel,line:output});
     if(record?.entry.artwork&&line.trim()==='readyok'){refreshInteractive(record,d.channel);autoOpenArtwork(d.channel);}
     // The history card is safe to open at uciok, independent of moving-art opt-in.
     // Some level selections do not issue another readyok after configuration.
     else if(line.trim()==='uciok')autoOpenArtwork(d.channel);
   };
   if(!entry||!enabledPackEngine(entry)){fail('Unavailable engine '+d.exe);return;}
   if(entry.kind==='dos'){
    if(retro){fail('An existing emulator session is still active');return;}
    const factory=dosRegistry[entry.id];if(!factory){fail('Unknown original DOS engine');return;}
    const session=factory.create(line,log,message=>{
       if(retro===session){session.dispose();retro=null;$('artworkPanel').hidden=true;$('artworkControls').hidden=true;$('artToggle').disabled=true;$('artNext').disabled=true;visible=false;}
       notifyError(message);fail(message);
    });
    retro=session;session.channel=d.channel;session.privateDosId=entry.id;bindDosAudio(session);
    session.onMetrics=metrics=>{if(retro===session){if(session.syncFailed&&visible)artwork(false);$('artToggle').disabled=!metrics.viewReady;$('artNext').disabled=true;$('overlayNext').disabled=true;$('overlayNext').hidden=true;}};
    try{await ensureDosLocal(entry.id);if(retro!==session||session.disposed)return;await session.start()}catch(e){if(retro===session){session.dispose();retro=null;}notifyError(e.message);fail(e.message);}
    return;
   }
   if(entry.kind==='retro'){
    if(retro){fail('An existing retro session is still active');return;}
    const session=new LocalRetroEngine(line,log,message=>{
      if(retro===session){session.dispose();retro=null;$('artworkPanel').hidden=true;$('artworkControls').hidden=true;$('artToggle').disabled=true;$('artNext').disabled=true;visible=false;}
      notifyError(message);fail(message);
    });
    retro=session;session.channel=d.channel;session.artworkEnabled=artworkEnabled;session.defaultView=entry.artworkDefaultView||null;session.boardBridge=entry.artworkBoardBridge===true;session.isActive=()=>retro===session&&currentArtwork()===session;session.canBoardMove=()=>coreBoardMode==='screen'&&!boardBridge&&!$('virtualBoard').checked;session.onMetrics=metrics=>{if(retro===session){$('artToggle').disabled=!(artworkEnabled&&metrics.viewReady);$('artNext').disabled=!(artworkEnabled&&visible&&metrics.viewCycle);$('overlayNext').disabled=!(artworkEnabled&&visible&&metrics.viewCycle);}};
    try{
     const assets=await assetsFor(entry,false,artworkEnabled);
     if(session.disposed||retro!==session)return;
     // Keep the locally cached source bytes intact even though postMessage
     // transfers this particular session's buffers.
     const roms=Object.fromEntries(Object.entries(assets.roms).map(([name,value])=>[name,value.slice(0)]));
     await session.start(entry.driver,roms,assets.art?.slice(0)||null,artworkEnabled,entry.launchArgs||[],d.retroSound===true,entry.requiresRenderClock===true);retroAssets.clear();
     $('artToggle').disabled=true;
    }catch(e){if(retro===session){session.dispose();retro=null;}notifyError(e.message);fail(e.message);}
    return;
   }
   if(entry.privatePreview&&!previewPaired){const available=localFamilies.has(previewFamily(entry.worker))||(entry.retroResearch?retroResearchOfflineReady:entry.id==='gaia-452-wasm'?gaiaOfflineReady:entry.id==='matilda-030'?matildaOfflineReady:entry.id==='lc0-gyal-zerofish'?gyalOfflineReady:entry.worker?.includes('/rodent3/')?rodent3OfflineReady:entry.worker?.includes('/randy-python/')?randyPythonOfflineReady:extraModernFamily(entry)?extraModernReady.has(extraModernFamily(entry)):entry.id==='maia2-original'?maia2OfflineReady:entry.worker?.includes('/personalities-champions/hybrid/')?championsHybridOfflineReady:entry.worker?.includes('/personalities-champions/pure/')?championsPureOfflineReady:entry.worker?.includes('/personalities-hybrid/')?personalitiesHybridOfflineReady:entry.worker?.includes('/personalities-pure/')?personalitiesPureOfflineReady:entry.id==='maia-pfleger100'?pfleger100OfflineReady:previewOfflineReady);if(!available){const message=entry.id==='gaia-452-wasm'?'Gaia requires its optional offline model pack or the private Home Server connection.':(['matilda-030','lc0-gyal-zerofish','maia2-original','maia-pfleger100'].includes(entry.id)||entry.worker?.includes('/rodent3/')||entry.worker?.includes('/randy-python/')||extraModernFamily(entry)||entry.manufacturer==='Pico Personalities')?entry.name+' needs its optional offline model pack or the private Home Server connection.':'This experimental engine requires the paired private Home Server connection.';notifyError(message);fail(message);return;}}
   const w=entry.retroResearch?retroResearchWorker(entry):new Worker('./'+entry.worker);engines.set(d.channel,{w,entry,nativeOptions:new Set(),artworkOptions:{},gestureOverlay:entry.artwork?false:undefined});
   if(entry.artwork==='pionier'){
     if(battle&&battle.channel!==d.channel)closeBattle(battle.channel);
     battle=new PicoPionierArtwork(d.channel,log);$('artToggle').disabled=true;
   }
   if(entry.artwork==='crayblitz'){
     if(battle&&battle.channel!==d.channel)closeBattle(battle.channel);
     battle=new PicoCrayArtwork(d.channel,log);$('artToggle').disabled=true;
   }
   if(entry.artwork==='battle'){
     if(battle&&battle.channel!==d.channel)closeBattle(battle.channel);
     battle=new PicoBattleArtwork(d.channel,log);$('artToggle').disabled=true;
   }
   if(entry.heritageCard){if(heritage)closeHeritage(heritage.channel);heritage=new PicoHeritageArtwork(d.channel,entry,()=>coreBoardMode==='screen'&&!boardBridge&&!$('virtualBoard').checked,()=>currentArtwork()===heritage&&heritage?.channel===d.channel,()=>{if(currentArtwork()===heritage&&heritage?.channel===d.channel){log('Heritage artwork unavailable; original game unchanged');artwork(false);}});if(!activeBattle()&&!retro)$('artToggle').disabled=false;}
   w.onmessage=e=>{if(entry.kind==='python'){if(e.data.type==='line'&&e.data.channel===entry.id){if(entry.artwork==='pionier'&&battle?.channel===d.channel)battle.line(e.data.line);if(entry.id==='pgn_engine'&&!e.data.sync&&e.data.line.startsWith('bestmove '))pgnAudioQueue.then(()=>{if(engines.get(d.channel)?.w===w)line(e.data.line)});else line(e.data.line);}else if(e.data.type==='pgn-audio')pgnAudio(d.channel,e.data.action,e.data.file,e.data,w);else if(e.data.type==='error')fail(e.data.message);}else String(e.data).split('\n').filter(Boolean).forEach(text=>{if(entry.artwork==='battle'&&text.startsWith('id name '))text='id name Pico Battle Chess (Patricia 5.1)';line(text);});};
   w.onerror=e=>fail(e.message);return;
  }
  if(d.type==='engine-command'){if(retro?.channel===d.channel){
     if(d.line.trim()==='quit'){artwork(false);retro.dispose();retro=null;$('artToggle').disabled=true;$('artNext').disabled=true;core.postMessage({type:'uci-exit',channel:d.channel,code:0});}
     else retro.send(d.line);
   }else {const record=engines.get(d.channel);if(record){if(d.line.trim()==='quit'){clearPgnAudio(d.channel);closeBattle(d.channel);closeHeritage(d.channel);record.w.terminate();engines.delete(d.channel);core.postMessage({type:'uci-exit',channel:d.channel,code:0});}else {const overlay=d.line.trim().match(/^setoption name Overlay value (true|false)$/i);if(overlay)record.gestureOverlay=overlay[1].toLowerCase()==='true';const shadow=setArtworkOption(record,d.line);
      if(record.entry.artwork){
       const explicitCanonical=record.artworkOptions?.["show artwork"]===true&&record.artworkOptions.overlay===true;
       const search=/^go(?: |$)/.test(d.line);
       // Explicit canonical opt-in is complete once both flags arrive.
       // Do not open on legacy aliases until readyok/go, allowing a later
       // explicit canonical false to take precedence over a legacy true.
       if(!explicitArtwork(record)||search||explicitCanonical)refreshInteractive(record,d.channel);
       if(search||explicitCanonical)autoOpenArtwork(d.channel);
      }
      if(record.entry.artwork==='pionier'&&battle?.channel===d.channel)battle.command(d.line);
      if(!shadow)record.w.postMessage(record.entry.kind==='python'?{channel:record.entry.id,line:d.line,key:privateKey(),files:d.files}:d.line);}}}return;}
  if(d.type==='engine-close'){if(retro?.channel===d.channel){artwork(false);retro.dispose();retro=null;$('artToggle').disabled=true;$('artNext').disabled=true;}else{clearPgnAudio(d.channel);closeBattle(d.channel);closeHeritage(d.channel);engines.get(d.channel)?.w.terminate();engines.delete(d.channel);}core.postMessage({type:'uci-exit',channel:d.channel,code:0});return;}
  if(d.type==='web-event'){heritage?.onEvent(d.event);if(d.event.event==='BrowserBoardOutput'&&boardBridge){const msg=d.event.message;if(msg.type==='virtual-transport-ready')boardBridge.run();else boardBridge.send(msg);}if(d.event.event==='WebAudio')audioEvents++;if(d.event.event==='WebAudio'&&!audioStreamReady){if(initialAudio.length<32)initialAudio.push(d.event);return;}if(d.event.event==='BrowserShowArtwork'){artwork(true);return;}if(d.event.event==='BrowserToggleArtwork'){const art=currentArtwork(),record=engines.get(art?.channel);if(coreBoardMode!=='screen'&&art?.artworkEnabled!==false&&art?.metrics?.viewReady&&record?.gestureOverlay!==false)artwork(!visible);return;}for(const listener of listeners)listener(d.event);return;}
  if(d.type==='ready'){try{await mountOriginal();$('status').textContent='Original kernel + original web interface';document.body.classList.add('started');{const art=currentArtwork();if(art&&art!==retro)autoOpenArtwork(art.channel);}log('Startup completed in '+((performance.now()-startAt)/1000).toFixed(1)+' s');}catch(e){$('status').textContent=e.message;log(e.stack)}return;}
  if(d.type==='response'){const p=pending.get(d.id);if(!p)return;pending.delete(d.id);d.error?p.reject(Error(d.error)):p.resolve(d.result);return;}
  if(d.type==='error'){$('status').textContent='Start failed';notifyError(d.error);$('retry')?.removeAttribute('hidden');}
 };
 core.postMessage({type:'start',engine:$('engine').value,enabledEngineIds:catalog.filter(enabledPackEngine).map(e=>e.id),virtualBoard:(coreBoardMode==='evo-wifi'?'evo-wifi':(boardBridge?.protocol==='chesslink'?'chesslink':($('virtualBoard').checked||!!boardBridge))),savedPreferences:loadPreferences(),privateKey:privateKey()});
};
$('artToggle').onclick=()=>artwork(!visible);function nextArtwork(){if(!retro?.artworkEnabled||!retro?.metrics?.viewCycle)return Promise.resolve();return request('http','POST','/channel','action=rview').catch(e=>notifyError(e.message))}
$('artNext').onclick=nextArtwork;
$('overlayNext')?.addEventListener('click',nextArtwork);
$('overlayBack')?.addEventListener('click',()=>artwork(false));
$('overlayPage')?.addEventListener('click',turnArtworkPage);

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
