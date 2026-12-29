importScripts('./pyodide/pyodide.js','./own-files.js','./private-media.js');
let pending=[],busy=false,py,handle,delay,tick,prepareRequest,setBinding,receiveClock,syncActive,key,channel,ordinaryTimer=null,stopped=false,prepared=new Set(),syncStatus=false;
const root='/opt/picochess/engines/pgn_engine/';
async function boot(d){
 channel=d.channel;key=d.key;
 py=await loadPyodide({indexURL:'./pyodide/'});
 py.unpackArchive(new Uint8Array(await(await fetch('./python-chess.zip')).arrayBuffer()),'zip');
 for(const name of ['pgn_engine.py','pgn-adapter.py','audio_sync.py'])py.FS.writeFile('/home/pyodide/'+name,new Uint8Array(await(await fetch('./historic/'+name)).arrayBuffer()));
 const assets=await(await fetch('./pgn-catalog.json')).json(),own=await PicoOwn.paths(),ownPgn=own.some(p=>p.startsWith('/private-pgn/'));
 for(const [group,list] of [['games',assets.games],['audio',assets.audio]])for(const p of own)if(p.startsWith('/private-pgn/'+group+'/')){const n=p.slice(14+group.length);if(!list.includes(n))list.push(n);}
 py.FS.mkdirTree(root+'pgn_games');
 for(const n of assets.games){try{const bytes=await PrivateMedia.bytes('pgn_games',n,key);py.FS.writeFile(root+'pgn_games/'+n,new Uint8Array(bytes));}catch(e){if(n!=='seirawan_karpov_hamburg_1982.pgn'){if(ownPgn)continue;throw e;}postMessage({type:'line',channel,line:'info string New Hamburg commentary game unavailable; prepare updated private PGN pack and reload.'});}}
 py.FS.mkdirTree(root+'pgn_audio');for(const n of assets.audio)py.FS.writeFile(root+'pgn_audio/'+n,new Uint8Array());
 py.FS.mkdirTree(root+'pgn_indexes');
 py.registerJsModule('pgn_host',{send:line=>{if(line.startsWith('info string AudioSync validated'))syncStatus=true;if(line.startsWith('info string AudioSync disabled'))syncStatus=false;postMessage({type:'line',channel,line,sync:syncStatus})},audio:(action,file,offset,generation,sync,sourceSha,derivedSha)=>postMessage({type:'pgn-audio',action,file,offset,generation,sync,sourceSha,derivedSha})});
 await py.runPythonAsync("import sys,runpy; sys.path.append('/home/pyodide'); _pgn=runpy.run_path('/home/pyodide/pgn-adapter.py'); handle=_pgn['handle']; delay=_pgn['delay']; tick=_pgn['tick']; prepare_request=_pgn['prepare_request']; set_binding=_pgn['set_binding']; receive_clock=_pgn['receive_clock']; sync_active=_pgn['sync_active']");
 handle=py.globals.get('handle');delay=py.globals.get('delay');tick=py.globals.get('tick');prepareRequest=py.globals.get('prepare_request');setBinding=py.globals.get('set_binding');receiveClock=py.globals.get('receive_clock');syncActive=py.globals.get('sync_active');
 setInterval(()=>{if(!stopped)try{tick()}catch(e){postMessage({type:'error',message:String(e).slice(-1800)})}},25);
}
async function prepareSync(){
 const raw=prepareRequest();if(!raw)return;
 const request=JSON.parse(raw),id=request.audio+'|'+request.index;if(prepared.has(id))return;
 try{
  const {binding,bytes}=await PrivateMedia.audioSyncIndex(request.audio,request.index,key);
  py.FS.writeFile(root+'pgn_indexes/'+request.index,new Uint8Array(bytes));
  setBinding(request.audio,binding.source_sha256,binding.sha256);prepared.add(id);
 }catch(e){postMessage({type:'line',channel,line:'info string AudioSync private index unavailable: '+String(e.message||e)});}
}
function clearOrdinary(force=false){if(ordinaryTimer!==null){clearTimeout(ordinaryTimer);ordinaryTimer=null;if(force)handle('go');}}
async function drain(){
 if(busy||stopped)return;busy=true;
 try{
  if(!handle)await boot(pending[0]);
  while(pending.length){
   const d=pending.shift(),line=d.line.trim();if(d.files){py.FS.mkdirTree('/upstream/games');for(const [n,b] of Object.entries(d.files))py.FS.writeFile('/upstream/games/'+n,b);}
   if(line.startsWith('go')){
    if(ordinaryTimer!==null){postMessage({type:'line',channel,line:'info string ignored overlapping go'});continue;}
    await prepareSync();const ms=Number(delay(line));
    if(ms>0){ordinaryTimer=setTimeout(()=>{ordinaryTimer=null;try{handle(line)}catch(e){postMessage({type:'error',message:String(e).slice(-1800)})}},ms);continue;}
   }
   if(line==='stop')clearOrdinary(true);else if(line==='quit'||line==='ucinewgame'||line.startsWith('position ')||line.startsWith('setoption '))clearOrdinary();
   if(line==='quit'){stopped=true;return;}if(line==='ucinewgame')syncStatus=false;handle(line);
  }
 }catch(e){postMessage({type:'error',message:String(e).slice(-1800)})}finally{busy=false;if(pending.length&&!stopped)drain();}
}
self.onmessage=({data})=>{
 if(data.type==='pgn-audio-clock'){if(receiveClock)try{receiveClock(data.generation,data.position,data.state);tick()}catch(e){postMessage({type:'error',message:String(e).slice(-1800)})}return;}
 pending.push(data);drain();
};
