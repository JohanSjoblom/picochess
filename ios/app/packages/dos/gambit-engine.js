'use strict';
// Experimental local DOS opponent. The original guest is never reconstructed or uploaded;
// the only source is an explicit user import matching the required original executable.
const GAMBIT_EXE_SHA='919bb6a7ac46155c9a0ba0ee708ae2f0825c91b733afb1edce15d9a726b9c7ba';
const GAMBIT_DATA_KEY='private-dos-gambit-1.1-v1:'+GAMBIT_EXE_SHA;
let gambitLocalData=null;
const gambitSleep=ms=>new Promise(r=>setTimeout(r,ms));
async function verifiedGambitFiles(bytes){
 if(!(bytes instanceof ArrayBuffer)||bytes.byteLength<20||bytes.byteLength>48*1024*1024)throw Error('Choose a local ZIP archive of the KGAMBIT directory (up to 48 MB).');
 let size=0,count=0;
 const zip=fflate.unzipSync(new Uint8Array(bytes),{filter:file=>{
    if(++count>500)throw Error('Too many files in local DOS ZIP.');
    size+=file.originalSize;if(file.originalSize>32*1024*1024||size>64*1024*1024)throw Error('Expanded local DOS ZIP too large.');
    return true;
 }});
 let prefix=null;for(const name of Object.keys(zip)){
   if(!/^[A-Za-z0-9._~ /-]+$/.test(name)||name.startsWith('/')||name.split('/').includes('..'))throw Error('Invalid DOS ZIP filename.');
   if(name.toUpperCase().endsWith('/GAMBIT.EXE')||name.toUpperCase()==='GAMBIT.EXE'){
      if(prefix!==null)throw Error('ZIP contains multiple Gambit releases.');
      prefix=name.slice(0,name.length-'GAMBIT.EXE'.length);
   }
 }
 if(prefix===null)throw Error('ZIP must contain the original GAMBIT.EXE.');
 const files=[];
 for(const [name,data] of Object.entries(zip)){
    if(name.endsWith('/')||!name.startsWith(prefix))continue;
    const relative=name.slice(prefix.length);
    if(!relative||relative.includes('..'))continue;
    files.push({path:'KGAMBIT/'+relative.toUpperCase(),contents:data.slice()});
 }
 const exe=files.find(x=>x.path==='KGAMBIT/GAMBIT.EXE');const bat=files.find(x=>x.path==='KGAMBIT/C.BAT');
 if(!exe||!bat)throw Error('ZIP is missing the original executable or C.BAT.');
 const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',exe.contents)),b=>b.toString(16).padStart(2,'0')).join('');
 if(digest!==GAMBIT_EXE_SHA)throw Error('This is not the supported original Gambit 1.1 (KGAMBIT) release.');
 const profile=files.find(x=>x.path==='KGAMBIT/CURRENT.CFG');if(!profile||profile.contents.length!==449||profile.contents[0]!==67||profile.contents[1]!==70||profile.contents[2]!==71)throw Error('Incorrect original Gambit profile');profile.contents[14]&=~0x40;return files;
}
async function importGambitLocal(file){
 const bytes=await file.arrayBuffer();gambitLocalData=await verifiedGambitFiles(bytes);
 await storedAsset(GAMBIT_DATA_KEY,bytes);
 return gambitLocalData;
}
async function loadGambitLocal(){
 if(gambitLocalData)return gambitLocalData;
 const bytes=await storedAsset(GAMBIT_DATA_KEY);
 if(!bytes)throw Error('Import your own original Gambit 1.1 KGAMBIT ZIP first. No game files are bundled.');
 gambitLocalData=await verifiedGambitFiles(bytes);return gambitLocalData;
}
class GambitDosEngine {
 constructor(onLine,onStatus,onError){
   this.onLine=onLine;this.onStatus=onStatus;this.onError=onError;this.started=false;this.disposed=false;this.artworkEnabled=true;this.metrics={viewReady:false,viewCycle:false};this.commands=[];this.frame=null;this.count=0;this.generation=0;this.fen=null;this.lastCore=null;this.syncing=false;this.syncSeq=0;this.syncFailed=false;this.realViewReady=false;
   const canvas=document.createElement('canvas');canvas.id='originalDosCanvas';canvas.setAttribute('aria-label','Actual original DOS Gambit display');canvas.style.cssText='display:block;width:100%;height:100%;object-fit:contain;image-rendering:pixelated';canvas.width=640;canvas.height=400;
   document.getElementById('artHost').append(canvas);this.canvas=canvas;this.ctx=canvas.getContext('2d',{alpha:false});
 }
 async start(){
   this.files=await loadGambitLocal();
   if(this.disposed)return;
   await this.bootDos();
   if(this.disposed)return;
   this.worker=new Worker('./packages/dos/runtime/gambit-worker.js');
   this.worker.onmessage=({data:d})=>{
     if(this.disposed)return;
     if(d.type==='dos-rpc')this.rpc(d);
     else if(d.type==='line')this.onLine(d.line);
     else if(d.type==='board-ready'){this.fen=d.fen;this.realViewReady=true;this.syncFailed=false;this.refreshMetrics();this.onStatus('');}
     else if(d.type==='dos-state'){this.fen=d.fen;this.realViewReady=true;this.syncFailed=false;this.refreshMetrics();}
     else if(d.type==='sync-done'&&d.id===this.syncSeq){this.fen=d.fen;this.realViewReady=true;this.syncing=false;this.syncFailed=false;this.refreshMetrics();}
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
   const cfg={dosboxConf:'[sdl]\noutput=surface\n[dosbox]\nmachine=svga_s3\nmemsize=16\n[render]\naspect=false\nscaler=none\n[cpu]\ncore=normal\ncycles=fixed 12000\n[mixer]\nnosound=false\n[sblaster]\nsbtype=sb16\n[midi]\nmpu401=none\n[speaker]\npcspeaker=true\n[dos]\nxms=true\nems=true\n[autoexec]\n@echo off\nmount c .\nc:\ncd KGAMBIT\nset CONFIG=DOS\ncall C.BAT\n',jsdosConf:{version:'8'}};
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
     // A 640x400 title frame is NOT proof of board readiness. Await the adapter's board-ready message.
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
      let t=performance.now();while(!this.frame&&performance.now()-t<5000)await gambitSleep(20);
      if(!this.frame)throw Error('No DOS frame');
      const [w,h]=this.dims,head=new TextEncoder().encode('P6\n'+w+' '+h+'\n255\n'),ppm=new Uint8Array(head.length+this.frame.length);
      ppm.set(head);ppm.set(this.frame,head.length);
      // Transfer binary rather than base64 for efficiency; Python adapter's legacy
      // base64 transport is supported here by a local conversion in the worker.
      return {id:d.id,ppm};
   }
   if(d.cmd==='key'){
     const ci=this.ci;if(d.alt)ci.sendKeyEvent(342,true);
     ci.sendKeyEvent(d.code,true);await gambitSleep(d.hold||50);ci.sendKeyEvent(d.code,false);
     if(d.alt)ci.sendKeyEvent(342,false);return {id:d.id,ok:true};
   }
   if(d.cmd==='click'||d.cmd==='move'){const [w,h]=this.dims;this.ci.sendMouseMotion(d.x/w,d.y/h);this.ci.sendMouseSync();await gambitSleep(115);if(d.cmd==='click'){this.ci.sendMouseButton(0,true);await gambitSleep(180);this.ci.sendMouseButton(0,false);await gambitSleep(110)}return {id:d.id,ok:true}}
   if(d.cmd==='mouse_sync'){this.ci.sendMouseSync();return {id:d.id,ok:true}}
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
