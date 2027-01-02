'use strict';
importScripts('../../../pyodide/pyodide.js');
let pending=new Map(),seq=0,stop=false,running=false,engine,booting,queue=Promise.resolve();
self.battle4000StopRequested=()=>stop;
self.battle4000RPC=(cmd,a,b,c,d,e)=>{
 const id=++seq,req={type:'dos-rpc',id,cmd};
 if(cmd==='key'){req.code=a;req.alt=b;req.hold=c}
 else if(cmd==='click'){req.x=a;req.y=b;req.settle=c;req.hold=d;req.right=e}
 else if(cmd==='move'){req.x=a;req.y=b}
 else if(cmd==='button'){req.down=a;req.right=b}
 return new Promise((resolve,reject)=>{pending.set(id,{resolve,reject});postMessage(req)});
};
async function boot(){
 const py=await loadPyodide({indexURL:'../../../pyodide/'});
 py.unpackArchive(new Uint8Array(await(await fetch('../../../python-chess.zip')).arrayBuffer()),'zip');
 const source=await(await fetch('./battle4000-browser-adapter.py')).text();
 await py.runPythonAsync(source);
 engine=py.globals.get('engine');
 postMessage({type:'booted'});
}
async function exec(line){
 if(!engine){if(!booting)booting=boot();await booting}
 if(line==='stop'||line==='ponderhit')return;
 if(/^go( |$)/.test(line)){running=true;stop=false}
 try{
   const result=String(await engine.command(line));
   if(result)for(const text of result.split('\n'))if(text)postMessage({type:'line',line:text});
   if(line==='ucinewgame'||/^go( |$)/.test(line))postMessage({type:'dos-state',fen:String(engine.state())});
 }finally{if(/^go( |$)/.test(line))running=false;}
}
self.onmessage=({data})=>{
 if(data.type==='rpc-result'){
    const p=pending.get(data.id);if(!p)return;pending.delete(data.id);
    if(data.error)p.reject(Error(data.error));else p.resolve(data);return;
 }
 if(data.type==='sync'){
   queue=queue.then(async()=>{
     if(!engine){if(!booting)booting=boot();await booting}
     stop=false;
     try{
       const fen=String(await engine.sync(String(data.fen),!!data.reset,String(data.root||""),JSON.stringify(data.moves||[])));
       postMessage({type:'sync-done',id:data.id,fen});
     }catch(e){postMessage({type:'sync-error',id:data.id,message:String(e).slice(-1800)});}
   });
   return;
 }
 if(data.type!=='command')return;
 const line=String(data.line).trim();
 if(line==='stop'){if(running)stop=true;return}
 if(line==='isready'&&engine&&running){postMessage({type:'line',line:'readyok'});return}
 queue=queue.then(()=>exec(line)).catch(e=>{postMessage({type:'error',message:String(e).slice(-1800)});throw e});
};
