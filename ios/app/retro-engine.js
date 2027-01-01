'use strict';
// The same engine frame survives every layout change. Parent-driven display
// ticks prevent WebKit from suspending requestAnimationFrame in an occluded
// MAME iframe. Only frame ticks and UCI messages cross the local boundary.
class LocalRetroEngine {
 constructor(onLine,onStatus,onError){
  this.onLine=onLine;this.onStatus=onStatus;this.onError=onError;this.frame=null;this.commands=[];this.started=false;this.disposed=false;this.visible=false;this.frames=new Map();this.metrics=null;
  this.listener=e=>this.message(e);window.addEventListener('message',this.listener);
 }
 async start(driver,roms,art=null,artworkEnabled=false,launchArgs=[],soundEnabled=false,requiresRenderClock=false){
  if(this.frame||this.disposed)return;
  this.driver=driver;
  // Machine-specific render view, chosen by exact reported name (never index).
  // Preserve the configured default if the user has not selected a view yet.
  this.viewStorageKey='pico.mame.view.v1.'+driver;
  if(artworkEnabled)try{const saved=localStorage.getItem(this.viewStorageKey);if(saved&&saved.length<=200&&!/[\r\n\0]/.test(saved))this.defaultView=saved}catch{}
  this.boardBusy=false;this.boardLast=null;this.boardState=null;this.launchArgs=launchArgs;this.roms=roms;this.art=art;this.artworkEnabled=!!artworkEnabled;this.soundEnabled=!!soundEnabled;this.requiresRenderClock=requiresRenderClock===true;
  const f=document.createElement('iframe');f.src='./retro-runtime/engine.html';f.title='Local '+driver+' emulation';f.setAttribute('aria-hidden','true');f.tabIndex=-1;
  this.frame=f;this.layout(this.visible);document.body.appendChild(f);if(this.boardBridge&&this.artworkEnabled)this.boardTimer=setInterval(()=>this.publishBoard(),160);
 }
 layout(visible){
  if(!this.frame)return;
  const b=document.getElementById('artHost').getBoundingClientRect();
  this.frame.setAttribute('aria-hidden',visible?'false':'true');
  if(visible)this.frame.style.cssText='position:fixed;left:'+b.x+'px;top:'+b.y+'px;width:'+b.width+'px;height:'+b.height+'px;border:0;pointer-events:auto;z-index:10;';
  else this.frame.style.cssText='position:fixed;left:0;bottom:0;width:320px;height:240px;opacity:0.01;pointer-events:none;border:0;z-index:-1;';
 }
 async publishBoard(){
  if(!this.frame||this.disposed||!this.boardBridge||!this.visible||this.boardPolling)return;this.boardPolling=true;
  try{const s=await window.picoBrowserRequest("retro_artwork_snapshot");if(!this.frame||this.disposed||!this.visible||!this.isActive?.())return;this.boardState=s;if(this.boardLast!==s.revision)this.boardLast=null;const allowed=!!this.canBoardMove?.()&&s.enabled&&!this.boardBusy&&!this.boardLast;const setup=!!this.canBoardMove?.()&&s.setup&&!this.boardBusy&&!this.boardLast;const pieces=[];const symbols="PNBRQKpnbrqk";const rows=(s.display_fen||s.fen).split(" ")[0].split("/");rows.forEach((row,r)=>{let f=0;for(const c of row){if(/[1-8]/.test(c))f+=Number(c);else{const n=symbols.indexOf(c)+1;if(n&&f<8)pieces.push(String.fromCharCode(97+f)+(8-r)+" "+n);f++}}});this.postBoard([s.revision,allowed?"1":"0",allowed?s.legal.join(" "):"",s.fen,setup?"1":"0",...pieces].join("\n")+"\n");}
  catch{this.lockBoard()}finally{this.boardPolling=false}
 }
 postBoard(state){this.frame?.contentWindow?.postMessage({type:"retro-board-state",state},location.origin)}
 lockBoard(){const s=this.boardState;if(!s)return;this.postBoard(["locked","0","",s.fen,"0"].join("\n")+"\n")}
 async boardIntent(raw){if(!this.boardBridge||!this.visible||!this.isActive?.()||!this.canBoardMove?.()||this.disposed||this.boardBusy||typeof raw!=="string"||raw.length>200)return;const [rev,kind,payload,...rest]=raw.trim().split("|");const s=this.boardState;if(!s||rest.length||rev!==s.revision||this.boardLast===rev||!(kind==="move"&&s.enabled&&s.legal.includes(payload)||kind==="setup"&&s.setup))return;this.boardBusy=true;this.boardLast=rev;try{await window.picoBrowserRequest("retro_artwork_intent",rev,kind,payload)}catch(e){this.onStatus("Artwork action rejected: "+e.message);this.boardLast=null}finally{this.boardBusy=false;this.publishBoard()}}
 show(visible){
  this.visible=!!visible&&this.artworkEnabled;visible=this.visible;
  const panel=document.getElementById('artworkPanel');panel.hidden=!visible;
  this.layout(visible);if(visible)this.publishBoard();else this.lockBoard();this.frame?.contentWindow?.picoRetroSetVisible?.(visible);if(visible)this.syncSound();
 }
 syncSound(){this.frame?.contentWindow?.picoRetroSyncSound?.();}
 scheduleFrame(id){
  if(this.frames.has(id)||this.disposed)return;
  let raf,timer;const done=stamp=>{
   if(!this.frames.has(id))return;this.frames.delete(id);cancelAnimationFrame(raf);clearTimeout(timer);
   this.frame?.contentWindow?.postMessage({type:'retro-frame-tick',id,stamp},location.origin);
  };
  raf=requestAnimationFrame(done);timer=setTimeout(()=>done(performance.now()),17);
  this.frames.set(id,{raf,timer});
 }
 cancelFrame(id){const f=this.frames.get(id);if(f){cancelAnimationFrame(f.raf);clearTimeout(f.timer);this.frames.delete(id);}}
 dispose(){
  this.disposed=true;clearInterval(this.boardTimer);for(const id of this.frames.keys())this.cancelFrame(id);
  window.removeEventListener('message',this.listener);this.frame?.contentWindow?.picoRetroDisposeAudio?.();this.frame?.remove();this.frame=null;this.commands=[];
 }
 send(line){
  if(this.disposed)return;
  if(/^setoption name View value next$/i.test(line.trim())&&this.artworkEnabled)this.viewSelectionPending=true;
  if(!this.started){this.commands.push(line);return;}
  this.frame.contentWindow.postMessage({type:'retro-command',line},location.origin);
 }
 message(e){
  if(e.origin!==location.origin||!this.frame||e.source!==this.frame.contentWindow||this.disposed)return;
  const d=e.data||{};
  if(d.type==='retro-frame-ready'){
   if(this.started)return;
   const transfer=Object.values(this.roms);if(this.art)transfer.push(this.art);
   this.frame.contentWindow.postMessage({type:'retro-boot',driver:this.driver,roms:this.roms,art:this.art,artworkEnabled:this.artworkEnabled,launchArgs:this.launchArgs,soundEnabled:this.soundEnabled,requiresRenderClock:this.requiresRenderClock,visible:this.visible,defaultView:this.defaultView,boardBridge:this.boardBridge},location.origin,transfer);
   this.roms=null;this.art=null;this.started=true;for(const line of this.commands)this.send(line);this.commands=[];
  }else if(d.type==='retro-frame-request')this.scheduleFrame(d.id);
  else if(d.type==='retro-frame-cancel')this.cancelFrame(d.id);
  else if(d.type==='retro-line')this.onLine(d.line);
  else if(d.type==='retro-status')this.onStatus(d.message);
  else if(d.type==='retro-error'){
   this.frame?.contentWindow?.picoRetroSetVisible?.(false);
   const de=(window.picoBrowserLanguage?.()||String(navigator.language||'en').toLowerCase().split('-')[0])==='de';
   const labels={
    'layout-syntax':de?'Fehler in der MAME-Artwork-Layoutdatei':'MAME artwork layout file is invalid',
    'startup':de?'MAME konnte nicht gestartet werden':'MAME could not start',
    'wasm-abort':de?'MAME-WebAssembly wurde abgebrochen':'MAME WebAssembly aborted',
    'session-ended':de?'MAME-Sitzung wurde beendet':'MAME session ended',
    'runtime':de?'MAME-Emulatorfehler':'MAME emulator error'
   };
   const detail=typeof d.detail==='string'&&d.detail?d.detail:(typeof d.message==='string'&&d.message!=='[object Object]'?d.message:'');
   this.onError('MAME '+this.driver+': '+(labels[d.code]||labels.runtime)+(detail?(' ('+detail+')'):''));
  }
  else if(d.type==='retro-warning'&&d.code==='mechanical-audio'){
   const de=(window.picoBrowserLanguage?.()||String(navigator.language||'en').toLowerCase().split('-')[0])==='de';
   const message=de?'Novag: Mechanikgeräusche vorübergehend nicht verfügbar. Das Spiel und Artwork funktionieren weiterhin.':'Novag: mechanical audio temporarily unavailable. The game and artwork remain playable.';
   (this.onWarning||this.onStatus)(message+(typeof d.detail==='string'&&d.detail?(' ('+d.detail.slice(0,200)+')'):''));
  }
  else if(d.type==='retro-board-intent')this.boardIntent(d.request);
  else if(d.type==='retro-metrics'){
   const old=this.metrics?.selectedView,name=d.metrics?.selectedView;
   if(this.artworkEnabled&&d.metrics?.viewReady&&typeof name==='string'&&name.length>0&&name.length<=200&&!/[\r\n\0]/.test(name)){
    // Only confirmed changes while visible, or an explicit Next View action.
    // Initial default setup cannot overwrite an existing preference.
    if(this.viewSelectionPending&&(old!==name||!old)){this.viewSelectionPending=false;try{localStorage.setItem(this.viewStorageKey,name)}catch{}}
    else if(this.visible&&old&&old!==name)try{localStorage.setItem(this.viewStorageKey,name)}catch{}
   }
   this.metrics=d.metrics;this.onMetrics?.(this.metrics);
  }
  else if(d.type==='retro-log')console.debug('[MAME]',d.line);
 }
}
