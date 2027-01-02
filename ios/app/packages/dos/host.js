'use strict';
// Package side: one original DOS guest is engine and artwork at once.
const id=pico.entry.dosAssetId, handler=dosRegistry[id], file=pico.entry.userFile;
window.storedAsset=(name,value)=>pico.storedAsset(name,value);
async function ensureProgram(){
 try{return await handler.load()}catch(e){}
 const key=pico.privateKey();if(!key)throw Error(handler.name+' requires the private Home Server or an authorized local ZIP import.');
 const info=file.sha256?file:(await(await fetch('./packages/dos/index.json')).json())[id];
 if(!info?.sha256)throw Error(handler.name+' requires an authorized local ZIP import.');
 const response=await fetch(file.url,{headers:{Authorization:'Bearer '+key},cache:'no-store'});
 if(!response.ok)throw Error(handler.name+' private DOS package unavailable ('+response.status+')');
 const bytes=await response.arrayBuffer();
 const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
 if(bytes.byteLength!==info.size||digest!==info.sha256)throw Error('Private DOS ZIP checksum mismatch');
 return await handler.importFile(new Blob([bytes],{type:'application/zip'}));
}
let session=null,closed=false,queued=[];
const engine={onmessage:null,onerror:null,
 postMessage(line){if(session)session.send(line);else queued.push(line);},
 terminate(){closed=true;session?.dispose();session=null;}};
const view={shown:false,artworkEnabled:true,metrics:{viewReady:false,viewCycle:false},
 show(v){this.shown=!!v;session?.show(v);},
 syncSound(){session?.syncSound?.();},
 release(){this.show(false);},
 dispose(){engine.terminate();}};
picoRegister(view);
const fail=message=>{pico.error(message);engine.onerror?.({message});};
pico.engineReady(engine);
(async()=>{try{
 const created=handler.create(line=>engine.onmessage?.({data:line}),log,fail);
 bindAudio(created);
 created.onMetrics=metrics=>{if(closed)return;view.metrics={viewReady:!!metrics.viewReady,viewCycle:false};pico.metrics(view.metrics,created.syncFailed);};
 await ensureProgram();if(closed){created.dispose();return;}
 session=created;for(const line of queued.splice(0))session.send(line);
 if(view.shown)session.show(true);
 await created.start();
}catch(e){fail(e.message);}})();
window.picoDOSArtworkReport=()=>session?{id,ready:view.metrics.viewReady,shown:view.shown,fen:session.fen,frames:session.count,dims:session.dims,audio:session.audioReport?.()}:null;
