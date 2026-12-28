'use strict';
const client=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
const registry={
 'kaissa-dos-original':{key:KAISSA_DATA_KEY,name:'Kaissa 1.10',create:(...a)=>new LocalDosEngine(...a),load:loadKaissaLocal,save:importKaissaLocal,reset:()=>kaissaLocalData=null},
 'fritz1-dos-original':{key:FRITZ_DATA_KEY,name:'Fritz 1.00',create:(...a)=>new FritzDosEngine(...a),load:loadFritzLocal,save:importFritzLocal,reset:()=>fritzLocalData=null},
 'gambit-dos-original':{key:GAMBIT_DATA_KEY,name:"Kasparov’s Gambit 1.1",create:(...a)=>new GambitDosEngine(...a),load:loadGambitLocal,save:importGambitLocal,reset:()=>gambitLocalData=null},
 'battle88-dos-original':{key:BATTLE88_DATA_KEY,name:'Battle Chess 1988',create:(...a)=>new Battle88DosEngine(...a),load:loadBattle88Local,save:importBattle88Local,reset:()=>battle88LocalData=null},
 'battle4000-dos-original':{key:BATTLE4000_DATA_KEY,name:'Battle Chess 4000',create:(...a)=>new Battle4000DosEngine(...a),load:loadBattle4000Local,save:importBattle4000Local,reset:()=>battle4000LocalData=null},
 'chessmaster3000-dos-original':{key:CHESSMASTER_DATA_KEY,name:'Chessmaster 3000',create:(...a)=>new ChessmasterDosEngine(...a),load:loadChessmasterLocal,save:importChessmasterLocal,reset:()=>chessmasterLocalData=null}
};
let readyIds=[],ready=false,visible=false,generation=0,after=0,output=0,session=null,posting=Promise.resolve(),failing=false;
let paused=false,audioContext=null,audioGain=null,attachedCI=null,playingAudio=false,nextAudioTime=0;
let lastAudioReport="",resuming=false,lastResume=0;
const audioSources=new Set();let audioFrames=0,audioNonSilent=0;
function stopQueuedAudio(){
  for(const src of audioSources){try{src.stop()}catch{}}
  audioSources.clear();nextAudioTime=0;
}
function audioAllowed(){return !!(session&&session.ci&&!paused&&!document.hidden&&audioContext?.state==='running');}
function closeAudio(){
  stopQueuedAudio();playingAudio=false;resuming=false;
  try{attachedCI?.mute()}catch{};attachedCI=null;
  const old=audioContext;audioContext=null;audioGain=null;
  if(old){try{old.close().catch(()=>{})}catch{}}
}
function ensureAudio(){
  if(!session||paused||document.hidden)return;
  try{
    if(!audioContext||audioContext.state==='closed'){
      const Context=window.AudioContext||window.webkitAudioContext;if(!Context)return;
      audioContext=new Context({latencyHint:'interactive'});audioGain=audioContext.createGain();
      audioGain.gain.value=0;audioGain.connect(audioContext.destination);
    }
    if(audioContext.state!=='running'&&!resuming&&Date.now()-lastResume>700){
      lastResume=Date.now();resuming=true;const current=audioContext;
      current.resume().catch(()=>{}).finally(()=>{if(current===audioContext){resuming=false;syncAudio()}});
    }
  }catch{}
}
function syncAudio(){
  if(!session){if(audioContext)closeAudio();return}
  ensureAudio();
  const ci=session?.ci||null,allow=audioAllowed();
  if(attachedCI!==ci){
    try{attachedCI?.mute()}catch{};attachedCI=ci;playingAudio=false;stopQueuedAudio();
  }
  if(allow!==playingAudio){
    playingAudio=allow;
    if(audioGain&&audioContext){audioGain.gain.setValueAtTime(allow?1:0,audioContext.currentTime);}
    if(allow){try{ci.unmute()}catch{playingAudio=false;stopQueuedAudio();}}
    else{try{ci?.mute()}catch{};stopQueuedAudio();}
  }
  const summary=[playingAudio,audioFrames,audioNonSilent].join(":");
  if(summary!==lastAudioReport){lastAudioReport=summary;signal();}
}
document.addEventListener('visibilitychange',syncAudio);
document.addEventListener('pointerdown',()=>{lastResume=0;resuming=false;syncAudio()},{capture:true});
function originalAudioFrame(samples,rate){
  // Only the active original DOS guest may deliver audio; no MAME RetroSound dependency.
  if(!audioAllowed()||!playingAudio||!(samples instanceof Float32Array)||samples.length<1||samples.length>16384||!Number.isFinite(rate)||rate<8000||rate>96000)return;
  const now=audioContext.currentTime;
  if(nextAudioTime>now+.18)return; // Bound queued delay; avoid stale sound after hidden artwork.
  const buffer=audioContext.createBuffer(1,samples.length,rate);buffer.copyToChannel(samples,0);
  const source=audioContext.createBufferSource();source.buffer=buffer;source.connect(audioGain);
  const start=Math.max(now+.015,nextAudioTime);nextAudioTime=start+buffer.duration;
  audioSources.add(source);source.onended=()=>{audioSources.delete(source);source.disconnect()};
  source.start(start);audioFrames++;if(samples.some(x=>Math.abs(x)>1e-5))audioNonSilent++;
}

const status=document.getElementById('status');
const artStatus=document.getElementById('artStatus');
const report=()=>({ready,readyIds,visible,generation,active:!!session,available:!!session?.metrics?.viewReady,fen:session?.fen||null,dims:session?.dims||null,frames:session?.count||0,syncing:session?.syncing||false,audio:{playing:playingAudio,frames:audioFrames,nonSilent:audioNonSilent}});
window.picoAndroidDosReport=report;
function signal(){if(parent!==window)parent.postMessage({type:'PicoAndroidDosState',...report()},location.origin);}
function info(text){status.textContent=text;artStatus.textContent=text;}
async function api(action,payload){
 const r=await fetch('../api/'+action,{method:'POST',headers:{'Content-Type':'application/json'},cache:'no-store',body:JSON.stringify({client,...payload})});
 if(!r.ok)throw Error('Local DOS bridge '+action+': '+r.status);return r.json();
}
async function storedAsset(key,value){
 const id=Object.keys(registry).find(id=>registry[id].key===key);if(!id)throw Error('Unsupported private DOS asset');
 const url='../import/'+id;
 if(value!==undefined){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/zip'},body:value,cache:'no-store'});if(!r.ok)throw Error('Private DOS import rejected ('+r.status+')');return value;}
 const r=await fetch(url,{cache:'no-store'});if(r.status===404)return null;if(!r.ok)throw Error('Private DOS import unavailable');return r.arrayBuffer();
}
window.picoBrowserSnapshot=async()=>{const r=await fetch('../api/state',{cache:'no-store'});return r.ok?r.json():{};};
function close(){if(parent!==window)parent.postMessage({type:'PicoAndroidDosClose'},location.origin);}
document.getElementById('returnButton').onclick=close;document.getElementById('artBack').onclick=close;
window.addEventListener('message',e=>{if(e.origin!==location.origin||e.source!==parent)return;if(e.data?.type==='PicoAndroidDosRefresh'){for(const data of Object.values(registry))data.reset();scanLocal().then(hello).then(()=>info(summary())).catch(err=>info(String(err)));return;}if(e.data?.type==='PicoAndroidDosAudioGesture'){lastResume=0;resuming=false;syncAudio();return;}if(e.data?.type==='PicoAndroidDosPaused'){paused=!!e.data.paused;syncAudio();return;}if(e.data?.type!=='PicoAndroidDosVisible')return;visible=!!e.data.visible;session?.show(visible);syncAudio();signal();});
function summary(){return readyIds.length?'Private originals available: '+readyIds.map(id=>registry[id].name).join(', ')+'. Choose in Special.':'Import your original DOS ZIP.';}
async function scanLocal(){readyIds=[];for(const [id,title] of Object.entries(registry)){try{await title.load();readyIds.push(id);}catch{}}ready=readyIds.length>0;}
async function hello(){await api('hello',{ready:readyIds});signal();}
async function fail(g,error){
 if(g!==generation||failing)return;failing=true;
 try{await api('fail',{generation:g,error:String(error).slice(-180)});}catch(_e){}
 session?.dispose();session=null;syncAudio();info('Original DOS opponent stopped: '+String(error));signal();
}
function start(g,id){
 if(!registry[id])throw Error("Unknown private DOS opponent");
 session?.dispose();closeAudio();generation=g;after=0;output=0;posting=Promise.resolve();failing=false;
 const own=registry[id].create(line=>{
   if(g!==generation||failing)return;const number=++output;
   posting=posting.then(()=>generation===g&&!failing?api('line',{generation:g,number,line}):null).catch(e=>fail(g,e));
 },info,error=>fail(g,error));
 session=own;own.onAudioFrame=originalAudioFrame;syncAudio();own.onMetrics=()=>{signal();if(own.metrics.viewReady)artStatus.textContent='';};
 own.show(visible);signal();info('Starting the original DOS opponent…');
 own.start().then(()=>{if(g===generation){own.show(visible);info(id==='gambit-dos-original'&&!own.metrics.viewReady?'Preparing the original Gambit board…':'');signal();}}).catch(e=>fail(g,e));
}
async function loop(){
 try{
   const p=await api('poll',{generation,after});
   syncAudio();
   if(p.active){
     if(!session||generation!==p.generation){start(p.generation,p.id);}
     if(!failing)for(const item of p.commands){const [seq,line]=item;if(seq<=after)continue;session.send(line);after=seq;}
   }else if(session){session.dispose();session=null;syncAudio();generation=p.generation;after=0;failing=false;info(summary());signal();}
 }catch(e){if(session)await fail(generation,e);else info(String(e));}
 setTimeout(loop,180);
}
document.getElementById('dosGame').addEventListener('change',async e=>{
 const file=e.target.files?.[0];if(!file)return;
 try{const response=await fetch('../import',{method:'POST',headers:{'Content-Type':'application/zip'},body:file,cache:'no-store'});if(!response.ok)throw Error('ZIP rejected: choose a matching original edition');const {id}=await response.json();registry[id].reset();await scanLocal();await hello();info(summary());}
 catch(err){try{await scanLocal();await hello();}catch{}info(String(err.message||err));}
});
(async()=>{
 await scanLocal();
 try{await hello();info(summary());}
 catch(err){info(String(err));}
 loop();
})();
window.addEventListener('pagehide',()=>{
 paused=true;syncAudio();closeAudio();
 if(session){fetch('../api/fail',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({client,generation,error:'DOS WebView navigated away'}),keepalive:true}).catch(()=>{});session.dispose();}
});
