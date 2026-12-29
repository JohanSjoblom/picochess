/* Embedded mobile Battle Chess: original user-owned PCM effects, played by a
 * dedicated top-level gesture-primed native HTMLAudio pool. No voice/PGN
 * channel sharing, no external samples, no autoplay permission bypass.
 */
(function(scope){'use strict';
function pcmInfo(bytes){
 if(!(bytes instanceof ArrayBuffer)||bytes.byteLength<44||bytes.byteLength>1024*1024)return null;
 const d=new DataView(bytes),tag=i=>String.fromCharCode(...new Uint8Array(bytes,i,4));
 if(tag(0)!=='RIFF'||tag(8)!=='WAVE')return null;
 let fmt=null,data=null,i=12;
 while(i+8<=bytes.byteLength){
  const n=d.getUint32(i+4,true),end=i+8+n;if(end>bytes.byteLength)return null;
  if(tag(i)==='fmt '&&n>=16)fmt={format:d.getUint16(i+8,true),channels:d.getUint16(i+10,true),rate:d.getUint32(i+12,true),align:d.getUint16(i+20,true),bits:d.getUint16(i+22,true)};
  else if(tag(i)==='data')data={offset:i+8,size:n};
  i=end+(n&1);
 }
 if(!fmt||!data||fmt.format!==1||fmt.bits!==16||fmt.channels!==1||fmt.align!==2||fmt.rate<8000||fmt.rate>96000||data.size%2)return null;
 return {...data,duration:data.size/(fmt.rate*fmt.align)};
}
function scalePCM(bytes,info,gain){
 const copy=bytes.slice(0),d=new DataView(copy);
 for(let i=info.offset;i<info.offset+info.size;i+=2)d.setInt16(i,Math.max(-32768,Math.min(32767,Math.round(d.getInt16(i,true)*gain))),true);
 return copy;
}
class PicoNativeBattleAudio{
 constructor({makeAudio=()=>new Audio(),document=scope.document,limit=6,isAllowed=()=>true,createURL=b=>URL.createObjectURL(b),revokeURL=u=>URL.revokeObjectURL(u)}={}){
  this.makeAudio=makeAudio;this.document=document;this.limit=limit;this.isAllowed=isAllowed;this.createURL=createURL;this.revokeURL=revokeURL;
  this.pool=[];this.samples=new Map();this.timers=new Set();this.epoch=0;this.serial=0;
  this.stats={scheduled:0,started:0,completed:0,progressed:0,errors:0,primed:0,primeResolved:0,primeErrors:0,cancelled:0,last:null};
 }
 save(name,bytes){if(!/^[A-Za-z0-9_-]+\.wav$/.test(name))return;const info=pcmInfo(bytes);if(info)this.samples.set(name,{bytes,info});}
 prime(silent){
  // Call only inside an existing real Start / audio button / touch gesture.
  while(this.pool.length<this.limit){
   const audio=this.makeAudio(),slot={audio,ready:false,priming:false,primeId:0,busy:false,id:0,url:null,progress:false,watch:null};
   audio.playsInline=true;audio.preload='auto';audio.hidden=true;this.document?.body?.appendChild(audio);this.pool.push(slot);
  }
  for(const s of this.pool){
   if(s.ready||s.priming||s.busy)continue;s.priming=true;const id=++s.primeId;
   s.audio.src=silent;s.audio.muted=false;s.audio.volume=1;
   // Same strategy as the working iOS Christiana native clip: issue play in
   // the real gesture and reuse the element. WebKit's silent warm-up promise
   // can remain pending indefinitely; it is not an output/activation proof.
   try{const warm=s.audio.play();s.ready=true;this.stats.primed++;
    Promise.resolve(warm).then(()=>{if(s.primeId===id)this.stats.primeResolved++;}).catch(e=>{if(s.primeId===id&&e?.name!=='AbortError'){this.stats.primeErrors++;if(e?.name==='NotAllowedError')s.ready=false;}}).finally(()=>{if(s.primeId===id)s.priming=false;});
   }catch{this.stats.primeErrors++;s.priming=false;}
  }
 }
 clearSlot(s,stop=true){
  clearTimeout(s.watch);s.watch=null;s.primeId++;s.priming=false;s.busy=false;s.id++;s.audio.onplaying=s.audio.ontimeupdate=s.audio.onended=s.audio.onerror=null;
  if(stop)try{s.audio.pause();}catch{}
  if(s.url){this.revokeURL(s.url);s.url=null;}
 }
 stop(){
  this.epoch++;
  for(const t of this.timers)clearTimeout(t);this.stats.cancelled+=this.timers.size;this.timers.clear();
  for(const s of this.pool)if(s.busy){this.stats.cancelled++;this.clearSlot(s);}
 }
 play(name,opts,gain,fallback){
  const entry=this.samples.get(name+'.wav');if(!entry||!this.isAllowed()||!this.pool.some(s=>s.ready))return 0;
  const rate=Number.isFinite(opts?.rate)?Math.max(.25,Math.min(4,opts.rate)):1;
  const delay=Number.isFinite(opts?.t)?Math.max(0,Math.min(3,opts.t)):0;
  const vol=Number.isFinite(opts?.vol)?Math.max(0,Math.min(2,opts.vol)):1;
  gain=Math.max(0,Math.min(1,gain*vol));if(!gain)return entry.info.duration/rate;
  const generation=this.epoch,run=()=>{
   if(generation!==this.epoch||!this.isAllowed())return;
   const s=this.pool.find(v=>v.ready&&!v.busy);if(!s){fallback?.();return;}
   this.clearSlot(s);s.busy=true;s.id=++this.serial;s.progress=false;const id=s.id;
   const a=s.audio;let started=false,failed=false;
   const current=()=>s.busy&&s.id===id&&generation===this.epoch;
   const fail=()=>{if(!current()||failed)return;failed=true;this.stats.errors++;this.clearSlot(s);if(!started&&this.isAllowed())fallback?.();};
   a.onplaying=()=>{if(current()&&!started){started=true;clearTimeout(s.watch);s.watch=null;this.stats.started++;this.stats.last=name;}};
   a.ontimeupdate=()=>{if(current()&&a.currentTime>0&&!s.progress){s.progress=true;this.stats.progressed++;}};
   a.onended=()=>{if(current()){this.stats.completed++;this.clearSlot(s,false);}};
   a.onerror=fail;
   try{
    // iOS may ignore HTMLMediaElement.volume; scale original signed PCM by
    // the same mixer gain as the desktop WebAudio path and keep volume=1.
    const adjusted=scalePCM(entry.bytes,entry.info,gain);
    s.url=this.createURL(new Blob([adjusted],{type:'audio/wav'}));
    a.src=s.url;a.playbackRate=rate;a.preservesPitch=false;a.webkitPreservesPitch=false;a.volume=1;a.muted=false;
    s.watch=setTimeout(()=>{if(!started)fail();},2200);Promise.resolve(a.play()).catch(fail);
   }catch{fail();}
  };
  this.stats.scheduled++;
  if(delay){const timer=setTimeout(()=>{this.timers.delete(timer);run();},delay*1000);this.timers.add(timer);}else run();
  return entry.info.duration/rate;
 }
 report(){return {...this.stats,samples:this.samples.size,pool:this.pool.length,active:this.pool.filter(s=>s.busy).length,ready:this.pool.filter(s=>s.ready).length};}
}
const exported={PicoNativeBattleAudio,pcmInfo,scalePCM};
if(typeof module!=='undefined'&&module.exports)module.exports=exported;else Object.assign(scope,exported);
})(globalThis);
