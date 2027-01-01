/* Files the user loaded from this device. The key is the path the home server would use,
 * so every consumer asks for "its" file here first. Own files are not checked against the
 * checksums of a home server: another ROM set or another book is allowed on purpose. */
(function(scope){'use strict';
 const PREFIX='own:',CATALOG='own:catalog';
 const open=()=>new Promise((ok,no)=>{const r=indexedDB.open('picochess-original-private-assets',1);r.onupgradeneeded=()=>r.result.createObjectStore('files');r.onsuccess=()=>ok(r.result);r.onerror=()=>no(r.error);});
 async function run(mode,work){const db=await open();try{return await new Promise((ok,no)=>{const t=db.transaction('files',mode),q=work(t.objectStore('files'));let v;if(q)q.onsuccess=()=>v=q.result;t.oncomplete=()=>ok(v);t.onerror=()=>no(t.error);t.onabort=()=>no(t.error||Error('Storage transaction cancelled'));});}finally{db.close();}}
 async function get(path){try{return await run('readonly',s=>s.get(PREFIX+path))||null;}catch{return null;}}
 const put=(path,value)=>run('readwrite',s=>s.put(value,PREFIX+path));
 async function paths(){try{const range=IDBKeyRange.bound(PREFIX+'/',PREFIX+'/\uffff');return (await run('readonly',s=>s.getAllKeys(range))).map(k=>k.slice(PREFIX.length));}catch{return [];}}
 async function catalog(){try{return await run('readonly',s=>s.get(CATALOG))||[];}catch{return [];}}
 const saveCatalog=list=>run('readwrite',s=>s.put(list,CATALOG));
 // Read and publish the merged catalogue in one readwrite transaction. A
 // failed read must never be treated as an empty catalogue at commit time.
 async function mergeCatalog(entries){
  const db=await open();try{return await new Promise((ok,no)=>{
   const t=db.transaction('files','readwrite'),store=t.objectStore('files');let merged;
   t.oncomplete=()=>ok(merged);t.onerror=()=>no(t.error||Error('Catalogue transaction failed'));t.onabort=()=>no(t.error||Error('Catalogue transaction cancelled'));
   function fail(err){try{t.abort()}catch{}no(err);}
   try{const q=store.get(CATALOG);q.onsuccess=()=>{try{
    const old=q.result??[];if(!Array.isArray(old))throw Error('Own-engine catalogue is not a list');
    const byId=new Map(old.map(e=>[e.id,e]));for(const e of entries)byId.set(e.id,e);merged=[...byId.values()];store.put(merged,CATALOG);
   }catch(err){fail(err)}};}catch(err){fail(err)}
  });}finally{db.close();}
 }

 const clear=()=>run('readwrite',s=>{s.delete(IDBKeyRange.bound(PREFIX,PREFIX+'\uffff'));});
 const remove=list=>run('readwrite',s=>{for(const p of list)s.delete(PREFIX+p);});
 scope.PicoOwn=Object.freeze({get,put,paths,catalog,saveCatalog,mergeCatalog,clear,remove});
})(globalThis);
