'use strict';
// A parent-driven frame clock is independent of the iframe visibility.
// Keep the original WASM emulator and Lua plugin unchanged.
let frameSequence=0,framesRun=0,lastFrame=0;const frameRequests=new Map();
window.requestAnimationFrame=callback=>{
 const id=++frameSequence;frameRequests.set(id,callback);
 parent.postMessage({type:'retro-frame-request',id},location.origin);return id;
};
window.cancelAnimationFrame=id=>{
 if(frameRequests.delete(id))parent.postMessage({type:'retro-frame-cancel',id},location.origin);
};
// Dedicated same-origin browser process boundary. Only UCI lines cross it.
// All firmware bytes come from the parent browser's local IndexedDB.
const parentOrigin=location.origin;
let moduleInstance, running=false, starting=false, incoming=1, outgoing=1, pending=[];
let soundEnabled=false,retroGain=null;
// Optional machine add-on (own package, named by the engine catalogue).
let addon=null,addonVisible=false;
const addonAllowed=()=>artworkEnabled&&soundEnabled&&addonVisible&&!parent.document.hidden&&!document.hidden&&!parent.picoBrowserAudioMuted?.();
const syncAddon=()=>addon?.sync(),stopAddon=()=>addon?.stop();
window.picoRetroSetVisible=v=>{addonVisible=!!v;if(!addonVisible)stopAddon();else syncAddon()};
document.addEventListener('visibilitychange',()=>syncAddon());window.addEventListener('pagehide',()=>stopAddon());
async function loadAddon(spec){
 if(!spec)return null;
 if(!/^packages\/[a-z0-9-]+\/[a-z0-9-]+\.js$/.test(spec.script))throw Error('Invalid machine add-on');
 await new Promise((resolve,reject)=>{const n=document.createElement('script');n.src='../'+spec.script;n.onload=resolve;n.onerror=()=>reject(Error('Missing machine add-on'));document.head.append(n);});
 return window.PicoMachineAddon.create({context:soundEnabled&&artworkEnabled?parent.picoBrowserAudioDevice?.()?.context:null,allowed:addonAllowed,running:()=>running,module:()=>moduleInstance,warn:detail=>post('retro-warning',{code:'addon',detail,message:spec.warning||null})});
}

// Reuse the parent media playback context unlocked by the original real Start
// gesture. The emulator has its own gain; global mute must not mute local voice
// volume or the user's entire device. Never close the shared audio context.
window.picoRetroSyncSound=()=>{
 if(!soundEnabled)return;syncAddon();
 const ctx=moduleInstance?.SDL3?.audioContext||moduleInstance?.picoAudioContext;
 const muted=!!parent.picoBrowserAudioMuted?.();
 const gain=retroGain||moduleInstance?.picoAudioGain;if(gain)gain.gain.value=muted?0:1;
 if(!muted){
  // When SDL needed its own iframe context, request media playback in that
  // document too. This does not change the device volume/silent switch or
  // override the explicit app mute.
  try{if(navigator.audioSession)navigator.audioSession.type='playback';}catch{}
  if(ctx&&ctx.state!=='running')ctx.resume().catch(()=>{});
 }
};
window.picoRetroDisposeAudio=()=>{addon?.dispose();addon=null;try{moduleInstance?.SDL3?.audio_playback?.scriptProcessorNode?.disconnect();(retroGain||moduleInstance?.picoAudioGain)?.disconnect()}catch{}};
for(const name of ['pointerup','touchend','click'])document.addEventListener(name,e=>{if(e.isTrusted)window.picoRetroSyncSound()},{capture:true,passive:true});

const post=(type,fields={})=>parent.postMessage({type,...fields},parentOrigin);
let fatalPosted=false;
function retroFailure(reason,code='runtime') {
 if(fatalPosted)return;fatalPosted=true;running=false;stopAddon();
 let detail='';
 try{const native=reason?.picoFailure?.();if(native?.code==='layout-syntax'){code=native.code;detail=native.detail||'';}
 else if(typeof reason==='string')detail=reason;else if(typeof reason?.message==='string')detail=reason.message;
 else if(reason?.name==='ErrnoError'&&Number.isInteger(reason.errno))detail='MAME filesystem error '+reason.errno;
 else if(typeof reason?.name==='string')detail=reason.name;
 }catch{}
 post('retro-error',{code,detail:String(detail).replace(/[\r\n\0]/g,' ').slice(0,512)});
}
const path=(prefix,n)=>'/session/'+prefix+'-'+String(n).padStart(6,'0');
const boardDir='/session/pico-boardbridge';let boardBridge=false,boardState=null;
function writeBoardState(state){if(!boardBridge||!running)return;const fs=moduleInstance.FS;fs.writeFile(boardDir+'/state.tmp',state);fs.rename(boardDir+'/state.tmp',boardDir+'/state')}
function receiveBoardIntent(){if(!boardBridge||!running)return;const fs=moduleInstance.FS,p=boardDir+'/request';if(fs.analyzePath(p).exists){const text=fs.readFile(p,{encoding:'utf8'});fs.unlink(p);post('retro-board-intent',{request:text})}}
const files=['boot.lua','picochessbridge/init.lua','picochessbridge/plugin.json','picochessbridge/artwork_board.lua','layout/init.lua','layout/plugin.json'];
const decode64=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
async function getBytes(url){const response=await fetch(url);if(!response.ok)throw Error('Missing local asset: '+url);return new Uint8Array(await response.arrayBuffer());}
async function loadRuntime(){
 const manifest=await(await fetch('wasm-parts.json')).json();
 const chunks=await Promise.all(manifest.wasmParts.map(async part=>{const bytes=await getBytes(part.file);if(bytes.length!==part.size)throw Error('Incorrect MAME chunk size');const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');if(hash!==part.sha256)throw Error('MAME chunk checksum mismatch');return bytes}));
 const wasm=new Uint8Array(chunks.reduce((n,a)=>n+a.length,0));let offset=0;for(const c of chunks){wasm.set(c,offset);offset+=c.length;}
 return new Promise((resolve,reject)=>{
  const shared=soundEnabled?parent.picoBrowserAudioDevice?.()?.context:null;
  if(shared){retroGain=shared.createGain();retroGain.gain.value=parent.picoBrowserAudioMuted?.()?0:1;retroGain.connect(shared.destination);}
  window.Module={noInitialRun:true,canvas:document.getElementById('canvas'),picoAudioContext:shared,picoAudioGain:retroGain,picoAudioMuted:()=>!!parent.picoBrowserAudioMuted?.(),
   instantiateWasm(imports,done){WebAssembly.instantiate(wasm,imports).then(r=>done(r.instance)).catch(reject);return{};},
   print:x=>{if(!/^Searching font|^font Liberation Sans/.test(String(x)))post('retro-log',{line:String(x)});},
   printErr:x=>{if(!/^Searching font|^font Liberation Sans/.test(String(x)))post('retro-log',{line:String(x)});},
   onRuntimeInitialized(){resolve(window.Module);},
   onAbort(reason){retroFailure(reason,'wasm-abort');reject(Error('MAME WebAssembly aborted'));}
  };
  const script=document.createElement('script');script.src='mmchess.js';script.onerror=()=>reject(Error('MAME runtime missing'));document.head.appendChild(script);
 });
}
function send(line){
 if (typeof line!=='string'||!line||/[\r\n\0]/.test(line))throw Error('Invalid UCI line');
 if(!running){pending.push(line);return;}
 const fs=moduleInstance.FS, draft=path('tmp-in',incoming),final=path('in',incoming++);
 fs.writeFile(draft,line+'\n');fs.rename(draft,final);
}
function lease(){if(running){const f=moduleInstance.FS;f.writeFile('/session/tmp-lease',String(Math.floor(Date.now()/1000)));f.rename('/session/tmp-lease','/session/lease');}}
let lastLease=0;let artworkEnabled=false,renderClock=false;
function reportMetrics(){
 if(!running)return;
 const fs=moduleInstance.FS,viewReady=artworkEnabled&&fs.analyzePath('/session/ui-ready').exists,viewCycle=artworkEnabled&&fs.analyzePath('/session/ui-view-cycle').exists;
 const selectedView=artworkEnabled&&fs.analyzePath('/session/ui-selected-artwork').exists?fs.readFile('/session/ui-selected-artwork',{encoding:'utf8'}):null;
 post('retro-metrics',{metrics:{framesRun,lastFrame,incoming,outgoing,visibility:document.visibilityState,running,viewReady,viewCycle,selectedView,artworkEnabled,videoMode:artworkEnabled||renderClock?"soft":"none",renderClock,soundEnabled,audioContext:moduleInstance?.SDL3?.audioContext?.state||"none",audioNode:!!moduleInstance?.SDL3?.audio_playback?.scriptProcessorNode,sharedAudio:!!moduleInstance?.picoAudioContext}});
}
function receive(){
 if(!running)return;
 try {
  const f=moduleInstance.FS;
  while(f.analyzePath(path('out',outgoing)).exists){let file=path('out',outgoing++);const line=f.readFile(file,{encoding:'utf8'}).trimEnd();f.unlink(file);post('retro-line',{line});if(line==='uciok')reportMetrics();}
  if(f.analyzePath('/session/provider-error').exists){const detail=f.readFile('/session/provider-error',{encoding:'utf8'});retroFailure(detail,'runtime');return;}
  if(f.analyzePath('/session/closed').exists){retroFailure('','session-ended');}
 } catch(e){retroFailure(e);}
}
async function boot(driver,roms,art,artRequested,launchArgs=[],soundRequested=false,requiresRenderClock=false,visible=false,defaultView=null,bridgeRequested=false,addonSpec=null){
 addonVisible=!!visible;
 soundEnabled=soundRequested===true;
 artworkEnabled=artRequested===true;boardBridge=artworkEnabled&&bridgeRequested===true;renderClock=requiresRenderClock===true;
 if(starting||running)return;starting=true;
 if(!Array.isArray(launchArgs)||launchArgs.some(a=>typeof a!=='string'||!/^[-a-zA-Z0-9_,=+]+(?::[a-zA-Z0-9_+-]+)?$/.test(a))){retroFailure('Invalid original launch arguments','startup');return;}
 try{
  post('retro-status',{message:'Loading MAME 0.289…'});
  const [drivers,interfaces,hashes]=await Promise.all(['drivers.json','interfaces.json','hashes.json'].map(n=>fetch(n).then(r=>{if(!r.ok)throw Error('Missing '+n);return r.json()})));if(!drivers.includes(driver))throw Error('Unsupported built MAME driver');
  moduleInstance=await loadRuntime();const fs=moduleInstance.FS;
  addon=await loadAddon(addonSpec);
  for(const p of ['/session','/session/plugins','/session/plugins/picochessbridge','/session/plugins/picochessbridge/interfaces','/session/plugins/layout','/session/hash','/session/roms','/session/artwork','/session/cfg','/session/nvram','/session/artwork/chess'])fs.mkdir(p);
  if(artworkEnabled)for(const piece of ['wp','wn','wb','wr','wq','wk','bp','bn','bb','br','bq','bk'])fs.writeFile('/session/artwork/chess/'+piece+'.svg',await getBytes('artwork/chess/'+piece+'.svg'));
  for(const file of files)if(artworkEnabled||(!file.endsWith('/artwork_board.lua')&&!file.startsWith('layout/')))fs.writeFile('/session/plugins/'+file,await getBytes('plugins/'+file));
  if(boardBridge){fs.mkdir(boardDir);fs.mkdir('/session/plugins/pico_boardbridge');for(const file of ['init.lua','plugin.json'])fs.writeFile('/session/plugins/pico_boardbridge/'+file,await getBytes('plugins/pico_boardbridge/'+file));fs.writeFile('/session/plugins/picochessbridge/pico-boardbridge-enabled','1');}
  for(const p of addon?.plugins||[]){fs.mkdir('/session/plugins/'+p.name);for(const file of p.files)fs.writeFile('/session/plugins/'+p.name+'/'+file,await getBytes(p.base+file));}
  for(const [filename,code] of Object.entries(interfaces)){if(!/^[a-zA-Z0-9_+-]+\.lua$/.test(filename))throw Error('Invalid interface filename');fs.writeFile('/session/plugins/picochessbridge/interfaces/'+filename,decode64(code));}
  for(const [filename,xml] of Object.entries(hashes)){if(!/^[a-zA-Z0-9_+-]+\.xml$/.test(filename))throw Error('Invalid hash XML filename');fs.writeFile('/session/hash/'+filename,decode64(xml));}
  for(const [filename,rom] of Object.entries(roms)){if(!/^[a-z0-9_+-]+\.zip$/.test(filename)||!(rom instanceof ArrayBuffer))throw Error('Invalid private ROM archive');fs.writeFile('/session/roms/'+filename,new Uint8Array(rom));}
  if(artworkEnabled&&art){fs.writeFile('/session/artwork/'+driver+'.zip',new Uint8Array(art));fs.writeFile('/session/plugins/picochessbridge/prefer-realistic-artwork',defaultView||'1');}
  running=true;if(boardBridge&&boardState)writeBoardState(boardState);syncAddon();lease();for(const line of pending)send(line);pending=[];
  setInterval(lease,15000);setInterval(receive,50);if(boardBridge)setInterval(receiveBoardIntent,50);
  setInterval(reportMetrics,1000);
  post('retro-status',{message:'MAME '+driver+' starting…'});
  try{moduleInstance.callMain([driver,...launchArgs,'-plugins','-pluginspath','/session/plugins','-plugin',artworkEnabled?(['picochessbridge','layout',...(addon?.plugins||[]).map(p=>p.name)].join(',')+(boardBridge?',pico_boardbridge':'')):'picochessbridge','-rompath','/session/roms','-hashpath','/session/hash','-artpath','/session/artwork','-cfg_directory','/session/cfg','-nvram_directory','/session/nvram','-skip_gameinfo',...(artworkEnabled?['-window','-video','soft','-uifont','default']:renderClock?['-window','-video','soft','-uifont','default','-noreadconfig']:['-video','none','-noreadconfig']),...(soundEnabled?['-sound','sdl']:['-sound','none'])]);}catch(e){if(String(e)!=='unwind')throw e;}
 }catch(e){retroFailure(e);}
}
addEventListener('message',e=>{if(e.origin!==parentOrigin||e.source!==parent)return;const d=e.data||{};try{if(d.type==='retro-frame-tick'){const cb=frameRequests.get(d.id);if(cb){frameRequests.delete(d.id);framesRun++;lastFrame=performance.now();if(running&&Date.now()-lastLease>10000){lease();lastLease=Date.now();}cb(lastFrame);if(running)addon?.receive();if(running&&framesRun%3===0)receive();if(running&&framesRun%60===0)reportMetrics();}}else if(d.type==='retro-boot'&&d.roms)boot(d.driver,d.roms,d.art,d.artworkEnabled,d.launchArgs,d.soundEnabled,d.requiresRenderClock,d.visible,d.defaultView,d.boardBridge,d.addon||null);else if(d.type==='retro-board-state'&&typeof d.state==='string'&&d.state.length<16000){boardState=d.state;writeBoardState(boardState)}else if(d.type==='retro-command')send(d.line);}catch(err){retroFailure(err);}});
post('retro-frame-ready');
