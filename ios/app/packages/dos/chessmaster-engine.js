'use strict';
// Experimental local DOS opponent. The original guest is never reconstructed or uploaded;
// the only source is an explicit user import matching the required original executable.
const CHESSMASTER_EXE_SHA='baf539e2f37ec02dddd921eeea7ae30ef1ff8706363690938ae419916a066557';
const CHESSMASTER_DATA_KEY='private-dos-chessmaster3000-v1:'+CHESSMASTER_EXE_SHA;
let chessmasterLocalData=null;
const chessmasterDosSleep=ms=>new Promise(r=>setTimeout(r,ms));
async function verifiedChessmasterFiles(bytes){
 if(!(bytes instanceof ArrayBuffer)||bytes.byteLength<20||bytes.byteLength>48*1024*1024)throw Error('Choose a local ZIP archive of the V3000 directory (up to 48 MB).');
 let size=0,count=0;
 const zip=fflate.unzipSync(new Uint8Array(bytes),{filter:file=>{
    if(++count>500)throw Error('Too many files in local DOS ZIP.');
    size+=file.originalSize;if(file.originalSize>32*1024*1024||size>64*1024*1024)throw Error('Expanded local DOS ZIP too large.');
    return true;
 }});
 let prefix=null;for(const name of Object.keys(zip)){
   if(!/^[A-Za-z0-9._~ /-]+$/.test(name)||name.startsWith('/')||name.split('/').includes('..'))throw Error('Invalid DOS ZIP filename.');
   if(name.toUpperCase().endsWith('/CM.EXE')||name.toUpperCase()==='CM.EXE'){
      if(prefix!==null)throw Error('ZIP contains multiple Chessmaster releases.');
      prefix=name.slice(0,name.length-'CM.EXE'.length);
   }
 }
 if(prefix===null)throw Error('ZIP must contain the original CM.EXE.');
 const files=[],seen=new Set();
 for(const [name,data] of Object.entries(zip)){
    if(name.endsWith('/')||!name.startsWith(prefix))continue;
    const relative=name.slice(prefix.length);
    if(!relative||relative.includes('..'))continue;
    const target='V3000/'+relative.toUpperCase();if(seen.has(target))throw Error('Duplicate original DOS file');seen.add(target);files.push({path:target,contents:data.slice()});
 }
 const exe=files.find(x=>x.path==='V3000/CM.EXE');const bat=files.find(x=>x.path==='V3000/C.BAT');
 if(!exe||!bat)throw Error('ZIP is missing the original executable or C.BAT.');
 const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',exe.contents)),b=>b.toString(16).padStart(2,'0')).join('');
 if(digest!==CHESSMASTER_EXE_SHA)throw Error('This is not the supported original Chessmaster 3000 release.');
 const exact={"CM3000.COM":"9aaf42e2ebecafce2038bb2ab8b37b9ded8d5434131c48758283ba80378d9208","C.BAT":"2dc5a3fea39f8f80269f8454458ff5b85b424254f2897f5c83a65e1c8a9b3555","CONFIG.CM":"4b2cba646ab52a7ac2ca045ad0bd6580a687e00fd9b36aacc8f7b0f244f760b2","SBLASTER.COM":"d3feebb94e34646e238adaff2ced752826cfafea766cf5dbc25210ee310136ae"};
 for(const [name,sha] of Object.entries(exact)){const data=files.find(x=>x.path==='V3000/'+name)?.contents;if(!data)throw Error('Missing original '+name);const check=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');if(check!==sha)throw Error('Original Chessmaster file mismatch: '+name);}
 const conf=files.find(x=>x.path==='V3000/CONFIG.CM');
 if(!conf)throw Error('Missing original CONFIG.CM');
 const config=new TextDecoder().decode(conf.contents);if(!config.includes('SOUND=ibmsnd.com'))throw Error('Unexpected original sound config');
 conf.contents=new TextEncoder().encode(config.replace('SOUND=ibmsnd.com','SOUND=sblaster.com'));
 const settings=Uint8Array.from(atob('fgACAAIAAQEAAQAAAQAFAAEAPAAFAAUABQABADwABQAFAAUAAQA8AAUABQABAAIAAwAAAABXAAAAAAAAAANQUk4AAFBsYXllcgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAUGxheWVyAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABQbGF5ZXIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAP////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////8CHyInJikuABcAPz8/DBowCiA/FRUVAAAAHyInLxIQAAAAAAAA'),c=>c.charCodeAt(0)); settings[2]=2; settings[48]=3;
 const old=files.findIndex(x=>x.path==='V3000/SETTINGS.DAT'); if(old>=0)files.splice(old,1);
 files.push({path:'V3000/SETTINGS.DAT',contents:settings});
 return files;
}
async function importChessmasterLocal(file){
 const bytes=await file.arrayBuffer();chessmasterLocalData=await verifiedChessmasterFiles(bytes);
 await storedAsset(CHESSMASTER_DATA_KEY,bytes);
 return chessmasterLocalData;
}
async function loadChessmasterLocal(){
 if(chessmasterLocalData)return chessmasterLocalData;
 const bytes=await storedAsset(CHESSMASTER_DATA_KEY);
 if(!bytes)throw Error('Import your own original Chessmaster 3000 V3000 ZIP first. No game files are bundled.');
 chessmasterLocalData=await verifiedChessmasterFiles(bytes);return chessmasterLocalData;
}
class ChessmasterDosEngine {
 constructor(onLine,onStatus,onError){
   this.onLine=onLine;this.onStatus=onStatus;this.onError=onError;this.started=false;this.disposed=false;this.artworkEnabled=true;this.metrics={viewReady:false,viewCycle:false};this.commands=[];this.frame=null;this.count=0;this.generation=0;this.fen=null;this.lastCore=null;this.syncing=false;this.syncSeq=0;this.syncFailed=false;this.realViewReady=false;
   const canvas=document.createElement('canvas');canvas.id='originalDosCanvas';canvas.setAttribute('aria-label','Actual original DOS Chessmaster display');canvas.style.cssText='display:block;width:100%;height:100%;object-fit:contain;image-rendering:pixelated';canvas.width=320;canvas.height=200;
   document.getElementById('artHost').append(canvas);this.canvas=canvas;this.ctx=canvas.getContext('2d',{alpha:false});
 }
 async start(){
   this.files=await loadChessmasterLocal();
   if(this.disposed)return;
   await this.bootDos();
   if(this.disposed)return;
   this.worker=new Worker('./packages/dos/runtime/chessmaster-worker.js');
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
   const cfg={dosboxConf:'[sdl]\noutput=surface\n[dosbox]\nmachine=svga_s3\nmemsize=16\n[render]\naspect=false\nscaler=none\n[cpu]\ncore=normal\ncycles=fixed 12000\n[mixer]\nnosound=false\n[sblaster]\nsbtype=sb16\nsbbase=220\nirq=7\ndma=1\nhdma=5\n[midi]\nmpu401=none\n[speaker]\npcspeaker=true\n[dos]\nxms=true\nems=true\n[autoexec]\n@echo off\nmount c .\nc:\ncd V3000\ncall C.BAT\n',jsdosConf:{version:'8'}};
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
     if(!this.realViewReady&&((w===320&&h===200)||(w===640&&h===400))){this.realViewReady=true;this.refreshMetrics();}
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
      let t=performance.now();while(!this.frame&&performance.now()-t<5000)await chessmasterDosSleep(20);
      if(!this.frame)throw Error('No DOS frame');
      const [w,h]=this.dims,head=new TextEncoder().encode('P6\n'+w+' '+h+'\n255\n'),ppm=new Uint8Array(head.length+this.frame.length);
      ppm.set(head);ppm.set(this.frame,head.length);
      // Transfer binary rather than base64 for efficiency; Python adapter's legacy
      // base64 transport is supported here by a local conversion in the worker.
      return {id:d.id,ppm};
   }
   if(d.cmd==='key'){
     const ci=this.ci;if(d.alt)ci.sendKeyEvent(342,true);if(d.ctrl)ci.sendKeyEvent(341,true);
     ci.sendKeyEvent(d.code,true);await chessmasterDosSleep(d.hold||50);ci.sendKeyEvent(d.code,false);
     if(d.ctrl)ci.sendKeyEvent(341,false);if(d.alt)ci.sendKeyEvent(342,false);return {id:d.id,ok:true};
   }
   if(d.cmd==='mouse'||d.cmd==='click'){
     const ci=this.ci,[w,h]=this.dims;
     ci.sendMouseMotion(d.x/w,d.y/h);ci.sendMouseSync();
     if(d.cmd==='click'){
       await chessmasterDosSleep(d.settle||100);ci.sendMouseButton(d.right?1:0,true);
       await chessmasterDosSleep(d.hold||120);ci.sendMouseButton(d.right?1:0,false);await chessmasterDosSleep(60);
     }
     return {id:d.id,ok:true}
   }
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
