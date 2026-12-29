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
  this.driver=driver;this.launchArgs=launchArgs;this.roms=roms;this.art=art;this.artworkEnabled=!!artworkEnabled;this.soundEnabled=!!soundEnabled;this.requiresRenderClock=requiresRenderClock===true;
  const f=document.createElement('iframe');f.src='./retro-runtime/engine.html';f.title='Local '+driver+' emulation';f.setAttribute('aria-hidden','true');f.tabIndex=-1;
  this.frame=f;this.layout(this.visible);document.body.appendChild(f);
 }
 layout(visible){
  if(!this.frame)return;
  const b=document.getElementById('artHost').getBoundingClientRect();
  this.frame.setAttribute('aria-hidden',visible?'false':'true');
  if(visible)this.frame.style.cssText='position:fixed;left:'+b.x+'px;top:'+b.y+'px;width:'+b.width+'px;height:'+b.height+'px;border:0;pointer-events:auto;z-index:10;';
  else this.frame.style.cssText='position:fixed;left:0;bottom:0;width:320px;height:240px;opacity:0.01;pointer-events:none;border:0;z-index:-1;';
 }
 show(visible){
  this.visible=!!visible&&this.artworkEnabled;visible=this.visible;
  const panel=document.getElementById('artworkPanel');panel.hidden=!visible;
  this.layout(visible);this.frame?.contentWindow?.picoRetroSetVisible?.(visible);if(visible)this.syncSound();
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
  this.disposed=true;for(const id of this.frames.keys())this.cancelFrame(id);
  window.removeEventListener('message',this.listener);this.frame?.contentWindow?.picoRetroDisposeAudio?.();this.frame?.remove();this.frame=null;this.commands=[];
 }
 send(line){
  if(this.disposed)return;
  if(!this.started){this.commands.push(line);return;}
  this.frame.contentWindow.postMessage({type:'retro-command',line},location.origin);
 }
 message(e){
  if(e.origin!==location.origin||!this.frame||e.source!==this.frame.contentWindow||this.disposed)return;
  const d=e.data||{};
  if(d.type==='retro-frame-ready'){
   if(this.started)return;
   const transfer=Object.values(this.roms);if(this.art)transfer.push(this.art);
   this.frame.contentWindow.postMessage({type:'retro-boot',driver:this.driver,roms:this.roms,art:this.art,artworkEnabled:this.artworkEnabled,launchArgs:this.launchArgs,soundEnabled:this.soundEnabled,requiresRenderClock:this.requiresRenderClock,visible:this.visible},location.origin,transfer);
   this.roms=null;this.art=null;this.started=true;for(const line of this.commands)this.send(line);this.commands=[];
  }else if(d.type==='retro-frame-request')this.scheduleFrame(d.id);
  else if(d.type==='retro-frame-cancel')this.cancelFrame(d.id);
  else if(d.type==='retro-line')this.onLine(d.line);
  else if(d.type==='retro-status')this.onStatus(d.message);
  else if(d.type==='retro-error'){this.frame?.contentWindow?.picoRetroSetVisible?.(false);this.onError(d.message);}
  else if(d.type==='retro-metrics'){this.metrics=d.metrics;this.onMetrics?.(this.metrics);}
  else if(d.type==='retro-log')console.debug('[MAME]',d.line);
 }
}
