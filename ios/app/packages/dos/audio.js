'use strict';
// Raw PCM of the guest, played through the audio device of the app.
function bindAudio(session){
 let ci=null,context=null,gain=null,playing=false,next=0,frames=0,nonSilent=0,dropped=0;
 const sources=new Set();
 const allowed=()=>!session.disposed&&!!ci&&!parent.document.hidden&&!pico.isMuted()&&context?.state==='running';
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
window.addEventListener('pagehide',()=>view.dispose());
