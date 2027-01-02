importScripts('./pyodide/pyodide.js','./own-files.js');
let pending=[],handler,analysis=false,held=null,starting=false;
function dispatch(data){
 const line=String(data.line).trim();
 if(line==='stop'||line==='ponderhit'){
  analysis=false;if(held){postMessage(held);held=null;}
 }
 if(line.startsWith('go ')){
  analysis=/\b(infinite|ponder)\b/.test(line);held=null;
 }
 if(line==='quit'||line==='ucinewgame'||line.startsWith('position ')){analysis=false;held=null;}
 handler(data.channel,line);
}
function sendLine(channel,line){
 const message={type:'line',channel,line};
 if(analysis&&line.startsWith('bestmove ')){held=message;return;}
 postMessage(message);
}
self.onmessage=({data})=>{
 if(handler)dispatch(data);
 else {pending.push(data);if(!starting){starting=true;boot(data.channel,data.key)}}
};
async function privateStore(name,value){
 const db=await new Promise((resolve,reject)=>{const rq=indexedDB.open('picochess-original-private-assets',1);rq.onupgradeneeded=()=>rq.result.createObjectStore('files');rq.onsuccess=()=>resolve(rq.result);rq.onerror=()=>reject(rq.error)});
 try{return await new Promise((resolve,reject)=>{const tx=db.transaction('files',value?'readwrite':'readonly');const rq=value?tx.objectStore('files').put(value,name):tx.objectStore('files').get(name);let result;rq.onsuccess=()=>result=rq.result;tx.oncomplete=()=>resolve(result);tx.onerror=()=>reject(tx.error);tx.onabort=()=>reject(tx.error);});}finally{db.close();}
}
const supportModuleDigest=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
async function verifiedSource(entry,key){
 const own=await PicoOwn.get('/private-historic/'+entry.pythonSource);if(own instanceof ArrayBuffer)return own;
 if(!entry.privateSource){const r=await fetch('./historic/'+entry.pythonSource);if(!r.ok)throw Error(entry.pythonSource);return await r.arrayBuffer()}
 const storageKey='historic:'+entry.id+':'+entry.sourceDigest;
 const digest=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
 try{const saved=await privateStore(storageKey);if(saved instanceof ArrayBuffer&&await digest(saved)===entry.sourceDigest)return saved}catch{}
 if(!key)throw Error('Private historic engine: open your paired Home Server link first.');
 const r=await fetch('/private-historic/'+entry.pythonSource,{headers:{Authorization:'Bearer '+key},cache:'no-store'});
 if(!r.ok)throw Error('Private engine unavailable ('+r.status+')');
 const bytes=await r.arrayBuffer();if(await digest(bytes)!==entry.sourceDigest)throw Error('Private engine checksum mismatch');
 try{await privateStore(storageKey,bytes)}catch{}return bytes;
}
async function boot(channel,key){try{
 const catalog=await(await fetch('./engine-catalog.json')).json();
 const entry=catalog.find(e=>e.id===channel&&e.kind==='python');
 if(!entry||!entry.pythonSource||!/^[_a-zA-Z0-9]+\.py$/.test(entry.pythonSource))throw Error('Unknown bundled Python engine '+channel);
 const py=await loadPyodide({indexURL:'./pyodide/'});
 if(entry.packages?.length)await py.loadPackage(entry.packages);
 py.unpackArchive(new Uint8Array(await(await fetch('./python-chess.zip')).arrayBuffer()),'zip');
 py.FS.writeFile('/home/pyodide/'+entry.pythonSource,new Uint8Array(await verifiedSource(entry,key)));
 const adapter=await fetch('./historic/adapter.py');if(!adapter.ok)throw Error('Missing engine transport');
 py.FS.writeFile('/home/pyodide/adapter.py',await adapter.text());
 if(!/^[_a-zA-Z0-9]+$/.test(entry.adapter||''))throw Error('Invalid engine adapter');
 for(const name of ['adapter_base','host_'+entry.adapter]){
  const r=await fetch('./packages/python/'+name+'.py');if(!r.ok)throw Error('Missing engine family package');
  py.FS.writeFile('/home/pyodide/'+name+'.py',await r.text());
 }
 const verifiedModules=new Set();
 for(const module of entry.supportModules||[]){
  if(!module||!/^[_a-zA-Z0-9]+\.py$/.test(module.name)||!/^([a-f0-9]{64})$/.test(module.sha256)||module.name==='adapter.py'||module.name===entry.pythonSource)throw Error('Invalid registered engine support module');
  const r=await fetch('./packages/python/'+module.name);if(!r.ok)throw Error('Missing registered engine support module');
  const bytes=await r.arrayBuffer();if(await supportModuleDigest(bytes)!==module.sha256)throw Error('Engine support module checksum mismatch');
  py.FS.writeFile('/home/pyodide/'+module.name,new Uint8Array(bytes));verifiedModules.add(module.name);
 }
 py.registerJsModule('historic_host',{send:sendLine});
 await py.runPythonAsync("import sys; sys.path.insert(0,'/home/pyodide'); from adapter import handle_command,initialize");
 const hooks=entry.adapterHooks||{};if(!hooks||typeof hooks!=='object'||Array.isArray(hooks)||Object.keys(hooks).some(k=>!['paper','console','nativePaperSearch'].includes(k)))throw Error('Invalid adapter hooks');
 const approved={nativePaperSearch:hooks.nativePaperSearch===true};for(const k of ['paper','console'])if(hooks[k]!==undefined){if(typeof hooks[k]!=='string'||!verifiedModules.has(hooks[k]))throw Error('Unverified adapter hook');approved[k]=hooks[k];}
 const init=py.globals.get('initialize');init(channel,entry.pythonSource,entry.adapter,JSON.stringify(approved));init.destroy();
 handler=py.globals.get('handle_command');for(const m of pending)dispatch(m);pending=[];
 postMessage({type:'ready'});
}catch(e){postMessage({type:'error',message:String(e).slice(-1800)})}}
