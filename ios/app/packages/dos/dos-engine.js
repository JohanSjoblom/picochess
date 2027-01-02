'use strict';
// Experimental local DOS opponent. The original guest is never reconstructed or uploaded;
// the only source is an explicit user import matching the required original executable.
const KAISSA_EXE_SHA='61e00ab72562fc17427f5ad9ea0ed8e58502092c31bf2b517edf7344fbb1c8c3';
const KAISSA_DATA_KEY='private-dos-kaissa-1.10-v1:'+KAISSA_EXE_SHA;
const kaissaInitial='w:Ke1,Qd1,Ra1,Rh1,Bc1,Bf1,Nb1,Ng1,Pa2,b2,c2,d2,e2,f2,g2,h2.\r\nb:Ke8,Qd8,Ra8,Rh8,Bc8,Bf8,Nb8,Ng8,Pa7,b7,c7,d7,e7,f7,g7,h7.\r\n0\r\n12\r\n12\r\n-1';
let kaissaLocalData=null;
const dosSleep=ms=>new Promise(r=>setTimeout(r,ms));
// The emulator bundle is optional. Only DOS games require it, never app startup.
let localDosEmulatorPromise=null;
function localDosEmulators(){
 if(globalThis.emulators?.dosboxWorker)return Promise.resolve(globalThis.emulators);
 if(localDosEmulatorPromise)return localDosEmulatorPromise;
 localDosEmulatorPromise=new Promise((resolve,reject)=>{
  const script=document.createElement('script');let done=false;
  const complete=(error)=>{if(done)return;done=true;clearTimeout(timer);script.onload=null;script.onerror=null;if(error){script.remove();reject(error)}else resolve(globalThis.emulators);};
  const unavailable=()=>Error('DOS runtime unavailable. Install the optional DOS runtime first.');
  const timer=setTimeout(()=>complete(unavailable()),3000);
  script.onload=()=>complete(globalThis.emulators?.dosboxWorker?null:unavailable());
  script.onerror=()=>complete(unavailable());script.src='./packages/dos/runtime/emulators.js';document.head.append(script);
 }).catch(e=>{localDosEmulatorPromise=null;throw e;});
 return localDosEmulatorPromise;
}

async function verifiedKaissaFiles(bytes){
 if(!(bytes instanceof ArrayBuffer)||bytes.byteLength<20||bytes.byteLength>48*1024*1024)throw Error('Choose a local ZIP archive of the LONDON directory (up to 48 MB).');
 let size=0,count=0;
 const zip=fflate.unzipSync(new Uint8Array(bytes),{filter:file=>{
    if(++count>500)throw Error('Too many files in local DOS ZIP.');
    size+=file.originalSize;if(file.originalSize>32*1024*1024||size>64*1024*1024)throw Error('Expanded local DOS ZIP too large.');
    return true;
 }});
 let prefix=null;for(const name of Object.keys(zip)){
   if(!/^[A-Za-z0-9._~ /-]+$/.test(name)||name.startsWith('/')||name.split('/').includes('..'))throw Error('Invalid DOS ZIP filename.');
   if(name.toUpperCase().endsWith('/KAISSA.EXE')||name.toUpperCase()==='KAISSA.EXE'){
      if(prefix!==null)throw Error('ZIP contains multiple Kaissa releases.');
      prefix=name.slice(0,name.length-'KAISSA.EXE'.length);
   }
 }
 if(prefix===null)throw Error('ZIP must contain the original KAISSA.EXE.');
 const files=[];
 for(const [name,data] of Object.entries(zip)){
    if(name.endsWith('/')||!name.startsWith(prefix))continue;
    const relative=name.slice(prefix.length);
    if(!relative||relative.includes('..'))continue;
    files.push({path:'LONDON/'+relative.toUpperCase(),contents:data.slice()});
 }
 const exe=files.find(x=>x.path==='LONDON/KAISSA.EXE');const bat=files.find(x=>x.path==='LONDON/C.BAT');
 if(!exe||!bat)throw Error('ZIP is missing the original executable or C.BAT.');
 const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',exe.contents)),b=>b.toString(16).padStart(2,'0')).join('');
 if(digest!==KAISSA_EXE_SHA)throw Error('This is not the supported original Kaissa 1.10 (LONDON) release.');
 const filtered=files.filter(x=>x.path!=='LONDON/UCI');
 filtered.push({path:'LONDON/UCI',contents:new TextEncoder().encode(kaissaInitial)});
 return filtered;
}
async function importKaissaLocal(file){
 const bytes=await file.arrayBuffer();kaissaLocalData=await verifiedKaissaFiles(bytes);
 await storedAsset(KAISSA_DATA_KEY,bytes);
 return kaissaLocalData;
}
async function loadKaissaLocal(){
 if(kaissaLocalData)return kaissaLocalData;
 const bytes=await storedAsset(KAISSA_DATA_KEY);
 if(!bytes)throw Error('Import your own original Kaissa 1.10 LONDON ZIP first. No game files are bundled.');
 kaissaLocalData=await verifiedKaissaFiles(bytes);return kaissaLocalData;
}
class LocalDosEngine {
 constructor(onLine,onStatus,onError){
   this.onLine=onLine;this.onStatus=onStatus;this.onError=onError;this.started=false;this.disposed=false;this.artworkEnabled=true;this.metrics={viewReady:false,viewCycle:false};this.commands=[];this.frame=null;this.count=0;this.generation=0;this.fen=null;this.lastCore=null;this.syncing=false;this.syncSeq=0;this.syncFailed=false;this.realViewReady=false;
   const canvas=document.createElement('canvas');canvas.id='originalDosCanvas';canvas.setAttribute('aria-label','Actual original DOS Kaissa display');canvas.style.cssText='display:block;width:100%;height:100%;object-fit:contain;image-rendering:pixelated';canvas.width=640;canvas.height=400;
   document.getElementById('artHost').append(canvas);this.canvas=canvas;this.ctx=canvas.getContext('2d',{alpha:false});
 }
 async start(){
   this.files=await loadKaissaLocal();
   if(this.disposed)return;
   await this.bootDos();
   if(this.disposed)return;
   this.worker=new Worker('./packages/dos/runtime/kaissa-worker.js');
   this.worker.onmessage=({data:d})=>{
     if(this.disposed)return;
     if(d.type==='dos-rpc')this.rpc(d);
     else if(d.type==='line')this.onLine(d.line);
     else if(d.type==='dos-state'){this.fen=d.fen;this.syncFailed=false;this.refreshMetrics();}
     else if(d.type==='sync-done'&&d.id===this.syncSeq){this.fen=d.fen;this.syncing=false;this.syncFailed=false;this.refreshMetrics();}
     else if(d.type==='sync-error'&&d.id===this.syncSeq){this.syncing=false;this.syncFailed=true;this.refreshMetrics();this.onStatus('Private DOS artwork synchronization failed: '+d.message);}
     else if(d.type==='error')this.onError(d.message);
   };
   this.worker.onerror=e=>this.onError(e.message);
   this.started=true;const queued=this.commands.splice(0);for(const line of queued)this.send(line);this.monitor=setInterval(()=>this.monitorCore(),250);
 }
 async bootDos(){
   const generation=++this.generation;
   this.onAudioReady?.(null);
   if(this.ci){try{await this.ci.exit()}catch{} this.ci=null}
   this.frame=null;this.count=0;this.realViewReady=false;this.refreshMetrics();
   const cfg={dosboxConf:'[sdl]\noutput=surface\n[dosbox]\nmachine=svga_s3\nmemsize=16\n[render]\naspect=false\nscaler=none\n[cpu]\ncore=normal\ncycles=fixed 12000\n[mixer]\nnosound=false\n[sblaster]\nsbtype=none\n[midi]\nmpu401=none\n[speaker]\npcspeaker=true\n[dos]\nxms=true\nems=true\n[autoexec]\n@echo off\nmount c .\nc:\ncd LONDON\nset CONFIG=DOS\ncall C.BAT\n',jsdosConf:{version:'8'}};
   const emulators=await localDosEmulators();
   emulators.pathPrefix=new URL('./packages/dos/runtime/',document.baseURI).href;
   const ci=await emulators.dosboxWorker([...this.files.map(x=>({path:x.path,contents:x.contents.slice()})),cfg]);
   if(this.disposed||generation!==this.generation){await ci.exit();return}
   this.ci=ci;ci.mute();
   // Raw PCM from the ORIGINAL local DOS guest only. No added or bundled sound.
   ci.events().onSoundPush(samples=>{
     if(!this.disposed&&generation===this.generation)
       this.onAudioFrame?.(samples,ci.soundFrequency());
   });

   this.onAudioReady?.(ci);
   ci.events().onFrame((rgb,rgba)=>{
     if(this.disposed||generation!==this.generation)return;
     const w=ci.width(),h=ci.height();if(!w||!h||(!rgb&&!rgba))return;
     const pix=w*h;
     if(rgb)this.frame=new Uint8Array(rgb);
     else{this.frame=new Uint8Array(pix*3);for(let i=0,j=0;i<rgba.length;i+=4,j+=3){this.frame[j]=rgba[i];this.frame[j+1]=rgba[i+1];this.frame[j+2]=rgba[i+2]}}
     this.dims=[w,h];this.count++;
     if(this.canvas.width!==w||this.canvas.height!==h){this.canvas.width=w;this.canvas.height=h}
     // When hidden we retain the latest native frame without expensive canvas conversion.
     if(this.visible)this.draw();
     if(!this.realViewReady&&w===640&&h===400){this.realViewReady=true;this.refreshMetrics();}
   });
 }
 refreshMetrics(){this.metrics={viewReady:this.realViewReady&&!this.syncing&&!this.syncFailed,viewCycle:false};this.onMetrics?.(this.metrics);}
 async monitorCore(){
   if(this.disposed||!this.started||this.checking)return;
   this.checking=true;
   try{
     const s=await window.picoBrowserSnapshot();if(this.disposed||!s||!Array.isArray(s.moves)||!s.fen)return;
     const prior=this.lastCore;this.lastCore={moves:s.moves.slice(),generation:s.game_generation,fen:s.fen};
     if(!prior)return;
     // No generation-only rewind before the original guest has published its first FEN.
     const reset=s.moves.length===0&&(prior.moves.length>0||(this.fen!==null&&s.game_generation!==prior.generation));
     const rewind=!reset&&s.moves.length<prior.moves.length;
     if((reset||rewind)&&this.fen!==s.fen){
       const id=++this.syncSeq;this.syncing=true;this.syncFailed=false;this.refreshMetrics();
       this.worker.postMessage({type:'sync',id,fen:s.fen,root:s.root_fen,moves:s.moves,reset});
     }
   }catch{}finally{this.checking=false}
 }
 draw(){
   if(!this.frame||!this.dims)return;
   const [w,h]=this.dims,rgba=new Uint8ClampedArray(w*h*4);
   for(let i=0,j=0;i<this.frame.length;i+=3,j+=4){rgba[j]=this.frame[i];rgba[j+1]=this.frame[i+1];rgba[j+2]=this.frame[i+2];rgba[j+3]=255}
   this.ctx.putImageData(new ImageData(rgba,w,h),0,0);
 }
 async execute(d){
   if(d.cmd==='frame'){
      let t=performance.now();while(!this.frame&&performance.now()-t<5000)await dosSleep(20);
      if(!this.frame)throw Error('No DOS frame');
      const [w,h]=this.dims,head=new TextEncoder().encode('P6\n'+w+' '+h+'\n255\n'),ppm=new Uint8Array(head.length+this.frame.length);
      ppm.set(head);ppm.set(this.frame,head.length);
      // Transfer binary rather than base64 for efficiency; Python adapter's legacy
      // base64 transport is supported here by a local conversion in the worker.
      return {id:d.id,ppm};
   }
   if(d.cmd==='key'){
     const ci=this.ci;if(d.alt)ci.sendKeyEvent(342,true);
     ci.sendKeyEvent(d.code,true);await dosSleep(d.hold||50);ci.sendKeyEvent(d.code,false);
     if(d.alt)ci.sendKeyEvent(342,false);return {id:d.id,ok:true};
   }
   if(d.cmd==='write'){await this.ci.fsWriteFile(d.path,Uint8Array.from(atob(d.data),x=>x.charCodeAt(0)));return {id:d.id,ok:true}}
   if(d.cmd==='reset'){await this.bootDos();return {id:d.id,ok:true}}
   if(d.cmd==='quit'){await this.ci?.exit();return {id:d.id,ok:true}}
   throw Error('Unsupported original DOS adapter command.');
 }
 async rpc(d){
   try{
     const r=await this.execute(d);
     if(!this.disposed)this.worker.postMessage({type:'rpc-result',...r},r.ppm?[r.ppm.buffer]:[]);
   }catch(e){if(!this.disposed)this.worker.postMessage({type:'rpc-result',id:d.id,error:String(e)})}
 }
 show(v){this.visible=!!v;document.getElementById('artworkPanel').hidden=!v;if(v)this.draw();}
 send(line){if(!this.started){this.commands.push(line);return}this.worker.postMessage({type:'command',line})}
 dispose(){this.disposed=true;this.onAudioReady?.(null);this.generation++;clearInterval(this.monitor);this.worker?.terminate();this.ci?.exit().catch(()=>{});this.canvas?.remove();this.commands=[];this.files=null;}
}
