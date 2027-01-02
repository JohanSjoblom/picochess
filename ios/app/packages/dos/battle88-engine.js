// Strict local import of four original Battle Chess edition files, no distribution.
const BATTLE88_HASHES={"ALLCANM1": "aa50ef9fb55e5271526e25ccc6e60b2908f00440c3f33380d13d27ecd4cbc564", "ALLCANM2": "114a46f323f6766396eba42bd741768e415ded55685ee0778f127a48377c084d", "CHESS.EXE": "3c6b0eea79e4f44f924c4cdd27cc3869a2684ba9febfecd3a88eadcc1e2a2eae", "C.BAT": "c2507ec0d45ae3d442a58df996c2502e3b1a5d8b5f09ac2d7d3596c1a15fdd40"};
const BATTLE88_DATA_KEY='private-battle88-v1:'+BATTLE88_HASHES['CHESS.EXE'];let battle88LocalData=null;
async function verifiedBattle88Files(bytes){
 if(!(bytes instanceof ArrayBuffer)||bytes.byteLength<20||bytes.byteLength>48*1024*1024)throw Error('Choose a local original Battle Chess V1 ZIP (up to 48 MB).');
 let size=0,count=0;const zip=fflate.unzipSync(new Uint8Array(bytes),{filter:file=>{if(++count>100)throw Error('Too many files');size+=file.originalSize;if(file.originalSize>16*1024*1024||size>32*1024*1024)throw Error('Expanded ZIP too large');return true;}});
 let prefix=null;for(const name of Object.keys(zip)){if(!/^[A-Za-z0-9._~ /-]+$/.test(name)||name.startsWith('/')||name.split('/').includes('..'))throw Error('Invalid DOS ZIP filename');if(name.toUpperCase().endsWith('/CHESS.EXE')||name.toUpperCase()==='CHESS.EXE'){if(prefix!==null)throw Error('ZIP contains multiple DOS releases');prefix=name.slice(0,name.length-9)}}
 if(prefix===null)throw Error('ZIP must contain the original CHESS.EXE');
 const files=[];for(const [name,sha] of Object.entries(BATTLE88_HASHES)){
 const names=Object.keys(zip).filter(n=>n.toUpperCase()===(prefix+name).toUpperCase());if(names.length!==1)throw Error('Required edition file missing or duplicated: '+name);
 const contents=zip[names[0]];const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',contents)),b=>b.toString(16).padStart(2,'0')).join('');if(digest!==sha)throw Error('Unsupported original edition: '+name);files.push({path:'V1/'+name,contents:contents.slice()});}
 return files;
}
async function importBattle88Local(file){const bytes=await file.arrayBuffer();battle88LocalData=await verifiedBattle88Files(bytes);await storedAsset(BATTLE88_DATA_KEY,bytes);return battle88LocalData;}
async function loadBattle88Local(){if(battle88LocalData)return battle88LocalData;const bytes=await storedAsset(BATTLE88_DATA_KEY);if(!bytes)throw Error('Import your own original Battle Chess 1988 V1 ZIP first. No game files bundled.');battle88LocalData=await verifiedBattle88Files(bytes);return battle88LocalData;}
class Battle88DosEngine extends LocalDosEngine {
 constructor(onLine,onStatus,onError){super(onLine,onStatus,onError);this.canvas.setAttribute('aria-label','Actual original DOS Battle Chess 1988');this.canvas.width=320;this.canvas.height=200;}
 async start(){
   this.files=await loadBattle88Local();
   if(this.disposed)return;
   await this.bootDos();
   if(this.disposed)return;
   this.worker=new Worker('./packages/dos/runtime/battle88-worker.js');
   this.worker.onmessage=({data:d})=>{
     if(this.disposed)return;
     if(d.type==='dos-rpc')this.rpc(d);
     else if(d.type==='line')this.onLine(d.line);
     else if(d.type==='dos-state'){this.fen=d.fen;if(this.dims?.[0]===320&&this.dims?.[1]===200)this.realViewReady=true;this.syncFailed=false;this.refreshMetrics();}
     else if(d.type==='sync-done'&&d.id===this.syncSeq){this.fen=d.fen;if(this.dims?.[0]===320&&this.dims?.[1]===200)this.realViewReady=true;this.syncing=false;this.syncFailed=false;this.refreshMetrics();}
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
   const cfg={dosboxConf:'[sdl]\noutput=surface\n[dosbox]\nmachine=svga_s3\nmemsize=16\n[render]\naspect=false\nscaler=none\n[cpu]\ncore=normal\ncycles=fixed 12000\n[mixer]\nnosound=false\n[sblaster]\nsbtype=none\n[midi]\nmpu401=none\n[speaker]\npcspeaker=true\n[dos]\nxms=true\nems=true\n[autoexec]\n@echo off\nmount c .\nc:\ncd V1\nset CONFIG=DOS\ncall C.BAT\n',jsdosConf:{version:'8'}};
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
     if(!this.realViewReady&&w===320&&h===200&&this.fen!==null){this.realViewReady=true;this.refreshMetrics();}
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
   if(d.cmd==='board'){const raw=await this.ci.fsReadFile('__pico_battle88_board');if(raw.length!==70)throw Error('Invalid Battle Chess board schema');return {id:d.id,raw:raw.slice()};}
   if(d.cmd==='move'){this.ci.sendMouseMotion(d.x/320,d.y/200);this.ci.sendMouseSync();return {id:d.id,ok:true};}
   if(d.cmd==='button'){this.ci.sendMouseButton(d.right?1:0,d.down);return {id:d.id,ok:true};}
   if(d.cmd==='click'){this.ci.sendMouseMotion(d.x/320,d.y/200);this.ci.sendMouseSync();await dosSleep(d.settle||60);this.ci.sendMouseButton(d.right?1:0,true);await dosSleep(d.hold||80);this.ci.sendMouseButton(d.right?1:0,false);await dosSleep(60);return {id:d.id,ok:true};}
   if(d.cmd==='reset'){await this.bootDos();return {id:d.id,ok:true}}
   if(d.cmd==='quit'){await this.ci?.exit();return {id:d.id,ok:true}}
   throw Error('Unsupported original DOS adapter command.');
 }
 async rpc(d){
   try{
     const r=await this.execute(d);
     if(!this.disposed)this.worker.postMessage({type:'rpc-result',...r},r.ppm?[r.ppm.buffer]:r.raw?[r.raw.buffer]:[]);
   }catch(e){if(!this.disposed)this.worker.postMessage({type:'rpc-result',id:d.id,error:String(e)})}
 }
 show(v){this.visible=!!v;document.getElementById('artworkPanel').hidden=!v;if(v)this.draw();}
 send(line){if(!this.started){this.commands.push(line);return}this.worker.postMessage({type:'command',line})}
 dispose(){this.disposed=true;this.onAudioReady?.(null);this.generation++;clearInterval(this.monitor);this.worker?.terminate();this.ci?.exit().catch(()=>{});this.canvas?.remove();this.commands=[];this.files=null;}
}
