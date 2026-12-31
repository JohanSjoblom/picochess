'use strict';
const engineFiles=new Map();
importScripts('./pyodide/pyodide.js','./own-files.js','./private-media.js');
let py,receive,exited,api={},prefsTimer;
function savePrefsSoon(){clearTimeout(prefsTimer);prefsTimer=setTimeout(()=>{if(api.exportPrefs)emit('preferences',{data:api.exportPrefs()})},350);}
const emit=(type,fields={})=>postMessage({type,...fields});
async function fetchBytes(p){const r=await fetch(p);if(!r.ok)throw Error('Missing '+p);return new Uint8Array(await r.arrayBuffer());}
let privateKey='',bookManifest={},bookImports=new Map(),voiceManifest={},voiceImports=new Map();
const loadedVoices=new Set(['en:christina']);
const narratorLoaded=new Set(), narratorTasks=new Map(), narratorAcks=new Map();
let narratorManifest={};
const narratorDigest=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
async function ensureNarrator(voice){
 voice=String(voice);if(voice==='off'||narratorLoaded.has(voice))return true;
 if(voice==='duo_yasser_john'){const loaded=await Promise.all(['yasser','zugaddict'].map(ensureNarrator));return loaded.every(Boolean);}
 if(voice==='duo_danny_nicole'){const loaded=await Promise.all(['danny','nicole'].map(ensureNarrator));return loaded.every(Boolean);}
 const e=narratorManifest[voice];if(!e)return false;
 if(narratorTasks.has(voice))return narratorTasks.get(voice);
 const task=(async()=>{try{
  const cache='preview:'+e.sha256;let bytes;
  try{bytes=await assetReadWrite(cache)}catch{}
  const own=await PicoOwn.get('/private-preview/'+e.path);if(own instanceof ArrayBuffer)bytes=own;
  else if(!(bytes instanceof ArrayBuffer)||bytes.byteLength!==e.size||await narratorDigest(bytes)!==e.sha256){
   const headers=privateKey?{Authorization:'Bearer '+privateKey}:{};
   const r=await fetch('/private-preview/'+e.path,{headers,credentials:'same-origin',cache:'no-store'});
   if(!r.ok)throw Error('Private Narrator unavailable: '+r.status);bytes=await r.arrayBuffer();
   if(bytes.byteLength!==e.size||await narratorDigest(bytes)!==e.sha256)throw Error('Narrator checksum mismatch');
   try{await assetReadWrite(cache,bytes)}catch{}
  }
  py.unpackArchive(new Uint8Array(bytes),'zip',{extractDir:'/upstream'});narratorLoaded.add(voice);return true;
 }catch(e){emit('notice',{message:String(e.message||e)});return false}})();
 narratorTasks.set(voice,task);try{return await task}finally{narratorTasks.delete(voice)}
}

let ownPgn=false,pgnGames=null,pgnImport=null,pgnLoaded=false,pgnTargets=[];
function replayTarget(entry){
 const d=entry?.pgnReplay,file=entry?.file;
 if(!d||d.protocol!=='pgn-replay-v1'||typeof file!=='string'||!/^([a-zA-Z0-9_-]+\/)+[a-zA-Z0-9_-]+$/.test(file))return null;
 const base='/opt/picochess/engines/'+file.slice(0,file.lastIndexOf('/')+1),filename=n=>typeof n==='string'&&/^[a-zA-Z0-9_.-]+\.pgn$/.test(n)&&!n.includes('..');
 if(!Array.isArray(d.optionalGames)||!d.optionalGames.every(filename)||!Array.isArray(d.archiveFiles)||!d.archiveFiles.every(filename))return null;
 return {entry,base,optional:new Set(d.optionalGames),archive:d.archiveFiles};
}
async function ensurePgnGames(){
 if(pgnLoaded)return true;if(pgnImport)return pgnImport;
 pgnImport=(async()=>{try{for(const n of pgnGames){try{const bytes=await PrivateMedia.bytes('pgn_games',n,privateKey);for(const target of pgnTargets)py.FS.writeFile(target.base+'pgn_games/'+n,new Uint8Array(bytes));}catch(e){if(!pgnTargets.every(t=>t.optional.has(n))){if(ownPgn)continue;throw e;}emit('notice',{message:'Optional commentary game unavailable; prepare the updated private PGN pack and reload.'});}}pgnLoaded=true;return true;}catch(e){emit('notice',{message:'Private PGN library: '+String(e.message||e)});return false;}})();
 try{return await pgnImport}finally{pgnImport=null;}
}
async function assetDB(){
 return await new Promise((resolve,reject)=>{const rq=indexedDB.open('picochess-original-private-assets',1);rq.onupgradeneeded=()=>rq.result.createObjectStore('files');rq.onsuccess=()=>resolve(rq.result);rq.onerror=()=>reject(rq.error)});
}
async function assetReadWrite(name,value){
 const db=await assetDB();
 try{return await new Promise((resolve,reject)=>{let result;const tx=db.transaction('files',value===undefined?'readonly':'readwrite');const rq=value===undefined?tx.objectStore('files').get(name):tx.objectStore('files').put(value,name);rq.onsuccess=()=>result=rq.result;tx.oncomplete=()=>resolve(result);tx.onerror=()=>reject(tx.error);tx.onabort=()=>reject(tx.error);})}finally{db.close()}
}
async function ensureBook(path,notify=true){
 path=String(path);
 const entry=bookManifest[path];if(!entry)return false;
 const target='/upstream/'+path;
 try{if(py.FS.analyzePath(target).exists)return true;}catch{}
 if(bookImports.has(path))return await bookImports.get(path);
 const task=(async()=>{try{
  const own=await PicoOwn.get('/private-books/'+entry.name);
  if(own instanceof ArrayBuffer){py.FS.mkdirTree(target.slice(0,target.lastIndexOf('/')));py.FS.writeFile(target,new Uint8Array(own));return true;}
  const cacheID='book:'+entry.name+':'+entry.sha256;
  let bytes=null;
  try{bytes=await assetReadWrite(cacheID)}catch{}
  const digest=async data=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
  if(!(bytes instanceof ArrayBuffer)||bytes.byteLength!==entry.size||await digest(bytes)!==entry.sha256){
   if(!privateKey)throw Error('Pair with your private Home Server to import opening books.');
   const r=await fetch('/private-books/'+encodeURIComponent(entry.name),{headers:{Authorization:'Bearer '+privateKey},cache:'no-store'});
   if(!r.ok)throw Error('Private book unavailable ('+r.status+')');
   bytes=await r.arrayBuffer();
   if(bytes.byteLength!==entry.size||await digest(bytes)!==entry.sha256)throw Error('Opening book checksum mismatch');
   try{await assetReadWrite(cacheID,bytes)}catch(e){emit('log',{line:'Book cache unavailable: '+e.message})}
  }
  py.FS.mkdirTree(target.slice(0,target.lastIndexOf('/')));py.FS.writeFile(target,new Uint8Array(bytes));
  return true;
 }catch(e){emit('log',{line:String(e)});if(notify)emit('notice',{message:String(e.message||e)});return false}})();
 bookImports.set(path,task);try{return await task}finally{bookImports.delete(path)}
}
async function ensureVoice(id){
 id=String(id);if(id==='mute'||loadedVoices.has(id))return true;
 const entry=voiceManifest[id];if(!entry)return false;
 if(voiceImports.has(id))return await voiceImports.get(id);
 const task=(async()=>{try{
  const own=await PicoOwn.get('/private-voices/'+entry.name);
  if(own?.files){const dir='/upstream/talker/voices/'+id.replace(':','/')+'/';py.FS.mkdirTree(dir);for(const [n,b] of Object.entries(own.files))py.FS.writeFile(dir+n,new Uint8Array(b));loadedVoices.add(id);emit('voice-status',{loaded:[...loadedVoices]});return true;}
  const cacheID='voice:'+id+':'+entry.sha256;
  let bytes=null;try{bytes=await assetReadWrite(cacheID)}catch{}
  const digest=async data=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
  if(!(bytes instanceof ArrayBuffer)||bytes.byteLength!==entry.size||await digest(bytes)!==entry.sha256){
   if(!privateKey)throw Error('Pair with your private Home Server to import original voices.');
   const r=await fetch('/private-voices/'+encodeURIComponent(entry.name),{headers:{Authorization:'Bearer '+privateKey},cache:'no-store'});
   if(!r.ok)throw Error('Private voice unavailable ('+r.status+')');
   bytes=await r.arrayBuffer();
   if(bytes.byteLength!==entry.size||await digest(bytes)!==entry.sha256)throw Error('Voice checksum mismatch');
   try{await assetReadWrite(cacheID,bytes)}catch(e){emit('log',{line:'Voice cache unavailable: '+e.message})}
  }
  py.unpackArchive(new Uint8Array(bytes),'zip',{extractDir:'/upstream'});loadedVoices.add(id);
  emit('voice-status',{loaded:[...loadedVoices]});
  return true;
 }catch(e){emit('log',{line:String(e)});emit('notice',{message:String(e.message||e)});return false}})();
 voiceImports.set(id,task);try{return await task}finally{voiceImports.delete(id)}
}
const PGN_FILES=['games.pgn','last_game.pgn','last_replay.pgn','picochess_game_1.pgn','picochess_game_2.pgn','picochess_game_3.pgn','uploads/browser-import.pgn'];
async function archiveDB(){
 return await new Promise((resolve,reject)=>{const rq=indexedDB.open('picochess-original-game-archive',1);rq.onupgradeneeded=()=>rq.result.createObjectStore('pgn');rq.onsuccess=()=>resolve(rq.result);rq.onerror=()=>reject(rq.error)});
}
async function restoreArchive(){
 py.FS.mkdirTree('/upstream/games');let db;
 try{db=await archiveDB();const entries=await new Promise((resolve,reject)=>{const tx=db.transaction('pgn','readonly'),store=tx.objectStore('pgn'),out={};
  for(const name of PGN_FILES){const rq=store.get(name);rq.onsuccess=()=>{if(rq.result instanceof ArrayBuffer&&rq.result.byteLength<=32*1024*1024)out[name]=rq.result}}
  tx.oncomplete=()=>resolve(out);tx.onerror=()=>reject(tx.error);tx.onabort=()=>reject(tx.error)});
  for(const [name,bytes] of Object.entries(entries)){const path='/upstream/games/'+name;py.FS.mkdirTree(path.slice(0,path.lastIndexOf('/')));py.FS.writeFile(path,new Uint8Array(bytes));}
  emit('archive-status',{files:Object.keys(entries)});
 }catch(e){emit('notice',{message:'Game archive unavailable: '+e.message})}finally{db?.close();}
}
let archiveWrite=Promise.resolve();
async function persistArchive(){
 const task=async()=>{
  let db;try{
   const files={};
   for(const name of PGN_FILES){
    const path='/upstream/games/'+name;if(!py.FS.analyzePath(path).exists)continue;
    const bytes=py.FS.readFile(path);
    if(bytes.byteLength>32*1024*1024){emit('notice',{message:name+' exceeds the preview archive size limit; previous saved copy is retained.'});continue;}
    files[name]=bytes.slice().buffer;
   }
   db=await archiveDB();
   await new Promise((resolve,reject)=>{const tx=db.transaction('pgn','readwrite'),store=tx.objectStore('pgn');
    for(const [name,data] of Object.entries(files))store.put(data,name);
    tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error);tx.onabort=()=>reject(tx.error)});
   emit('archive-status',{files:Object.keys(files)});
  }catch(e){emit('notice',{message:'Game archive could not be saved: '+e.message})}finally{db?.close();}
 };
 archiveWrite=archiveWrite.then(task,task);await archiveWrite;
}
onmessage=async({data:d})=>{
 if(d.type==='narrator-ack'){if(/^[a-f0-9]{32}$/.test(d.id||'')&&['ended','cancelled','error','muted'].includes(d.status))narratorAcks.set(d.id,d.status);return;}
 if(d.type==='pair-key'){if(/^[A-Za-z0-9_-]{40,64}$/.test(d.key||''))privateKey=d.key;return;}
 if(d.type==='uci-line'){if(receive)receive(d.channel,d.line);return;}
 if(d.type==='uci-exit'){if(exited)exited(d.channel,d.code);return;}
 try{
  if(d.type==='start'){
   privateKey=d.privateKey||'';
   emit('stage',{message:'Loading Python runtime…'});
   const sources=[['python-chess.zip','/deps'],['dependencies.zip','/deps'],['upstream-core.zip','/upstream'],['christina-original.zip','/upstream'],['christina-compatible.zip','/upstream'],['templates.zip','/upstream']];
   const archives=Promise.all(sources.map(([name])=>fetchBytes(name)));
   py=await loadPyodide({indexURL:'./pyodide/',stdout:x=>emit('log',{line:x}),stderr:x=>emit('log',{line:x})});
   emit('stage',{message:'Loading original PicoChess and speech…'});
   const [,contents]=await Promise.all([py.loadPackage('ssl'),archives]);
   for(let i=0;i<sources.length;i++)py.unpackArchive(contents[i],'zip',{extractDir:sources[i][1]});
   for(const name of ['narrator-overlay.zip','narrator-template.zip'])py.unpackArchive(await fetchBytes(name),'zip',{extractDir:'/upstream'});
   narratorManifest=JSON.parse(new TextDecoder().decode(await fetchBytes('narrator-packs.json')));
   voiceManifest=JSON.parse(new TextDecoder().decode(await fetchBytes('private-voices.json')));
   const ownPaths=await PicoOwn.paths();let voiceIni=new TextDecoder().decode(await fetchBytes('voice-catalog.ini'));
   for(const path of ownPaths){const m=/^\/private-voices\/(own-([a-z]{2})-(.+)\.zip)$/.exec(path);if(!m||voiceManifest[m[2]+':'+m[3]])continue;
    voiceManifest[m[2]+':'+m[3]]={name:m[1]};const label=m[3].replace(/_/g,' '),row='    [['+m[3]+']]\n        small = '+label.slice(0,6)+'\n        medium = '+label.slice(0,8)+'\n        large = '+label.slice(0,11)+'\n',head=new RegExp('^\\['+m[2]+'\\][^\\n]*\\n','m');
    voiceIni=head.test(voiceIni)?voiceIni.replace(head,h=>h+row):voiceIni.trimEnd()+'\n['+m[2]+']\n'+row;}
   py.FS.writeFile('/upstream/talker/voices/voices.ini',voiceIni);
   py.FS.writeFile('/upstream/private-voices.json',JSON.stringify(voiceManifest));
   for(const name of Object.keys(voiceManifest))py.FS.mkdirTree('/upstream/talker/voices/'+name.replace(':','/'));
   emit('voice-status',{loaded:[...loadedVoices]});
   bookManifest=JSON.parse(new TextDecoder().decode(await fetchBytes('private-books.json')));
   py.FS.mkdirTree('/upstream/books');
   let bookIni=new TextDecoder().decode(await fetchBytes('books/books.ini'));
   for(const path of ownPaths.filter(p=>p.startsWith('/private-books/')&&p.endsWith('.bin'))){const n=path.slice(15);bookManifest['books/'+n]??={name:n};if(!bookIni.includes('['+n+']')){const l=n.slice(0,-4);bookIni=bookIni.trimEnd()+'\n\n['+n+']\nsmall = '+l.slice(0,6)+'\nmedium = '+l.slice(0,8)+'\nlarge = '+l.slice(0,11)+'\n';}}
   py.FS.writeFile('/upstream/books/books.ini',bookIni);
   py.FS.writeFile('/upstream/books/a-nobook.bin',new Uint8Array());
   py.FS.writeFile('/upstream/private-books.json',JSON.stringify(bookManifest));
   let catalog=JSON.parse(new TextDecoder().decode(await fetchBytes('engine-catalog.json')));catalog.push(...await PicoOwn.catalog());
   const roles={};for(const e of catalog)if(['default-opponent','tutor'].includes(e.engineRole)&&typeof e.file==='string'&&typeof e.id==='string'&&!roles[e.engineRole])roles[e.engineRole]={id:e.id,file:e.file};
   py.FS.writeFile('/upstream/engine-roles.json',JSON.stringify(roles));
   if(Array.isArray(d.enabledEngineIds)){const allowed=new Set(d.enabledEngineIds.filter(id=>typeof id==='string'));for(const e of catalog)if(e.requiredBuiltin===true)allowed.add(e.id);catalog=catalog.filter(e=>allowed.has(e.id));}
   await Promise.all(catalog.filter(e=>e.profileFile).map(async entry=>{entry.profileText=new TextDecoder().decode(await fetchBytes(entry.profileFile))}));
   const pgn=JSON.parse(new TextDecoder().decode(await fetchBytes('pgn-catalog.json')));pgnTargets=catalog.map(replayTarget).filter(Boolean);
   ownPgn=ownPaths.some(p=>p.startsWith('/private-pgn/'));
   for(const path of ownPaths.filter(p=>p.startsWith('/private-pgn/games/'))){
    const n=path.slice(19);if(pgn.games.includes(n))continue;pgn.games.push(n);
    for(const target of pgnTargets){const pgnEntry=target.entry,audio=n.replace(/\.pgn$/,'.ogg'),root=target.base;
    pgnEntry.profileText=(pgnEntry.profileText||'').trimEnd()+'\n\n['+n.slice(0,-4)+']\nAnalysis=false\npgn_game_file = '+root+'pgn_games/'+n+(ownPaths.includes('/private-pgn/audio/'+audio)?'\npgn_audio_file = '+root+'pgn_audio/'+audio:'')+'\nmax_guess = 0\nthink_time = 1\n';}
   }
   py.FS.writeFile('/upstream/engine-catalog.json',JSON.stringify(catalog));
   // The original main loop reads PGN metadata, independently of the UCI worker.
   for(const target of pgnTargets)py.FS.mkdirTree(target.base+'pgn_games');
   pgnGames=pgn.games;py.FS.writeFile('/upstream/pgn-catalog.json',JSON.stringify(pgn)); // no private PGN download during ordinary engine startup

   for(const name of ['browser_platform.py','browser_boot.py','browser_http.py','browser_ini.py','browser_board.py'])py.FS.writeFile('/upstream/'+name,await fetchBytes(name));
   py.registerJsModule('browser_host',{ensure_narrator:ensureNarrator,narrator_status:id=>narratorAcks.get(String(id))||'',narrator_clear:id=>{narratorAcks.delete(String(id))},ensure_book:ensureBook,ensure_voice:ensureVoice,ensure_pgn_games:ensurePgnGames,persist_archive:persistArchive,open_engine:(channel,exe,retroSound)=>{engineFiles.set(channel,exe);emit('engine-open',{channel,exe,retroSound:retroSound===true});},send:(channel,line)=>{let files;
    const replay=pgnTargets.find(t=>engineFiles.get(channel)?.endsWith('/'+t.entry.file));
    if(replay&&line.trim()==='isready'){
      files={};for(const n of replay.archive)try{files[n]=py.FS.readFile('/upstream/games/'+n)}catch{}
    }emit('engine-command',{channel,line,files});},close_engine:channel=>{engineFiles.delete(channel);emit('engine-close',{channel})},web_event:raw=>{const e=JSON.parse(raw);emit('web-event',{event:e});if(['SystemInfo','TutorSettings','TutorWatch','BrowserVolume'].includes(e.event))savePrefsSoon();}});
   await py.runPythonAsync("import sys,os,asyncio\nsys.path[:0]=['/upstream','/deps'];os.chdir('/upstream')\nimport browser_boot as boot\nimport browser_platform as bp\nimport browser_http as http\nimport browser_ini as prefs\nimport browser_board as board");
   api.restore=py.runPython('prefs.restore');api.exportPrefs=py.runPython('prefs.export');api.restore(d.savedPreferences||'{}',JSON.stringify(d.defaultPreferences||{}));
   const preferences=JSON.parse(api.exportPrefs());
   const narrator=preferences['narrator-voice'];if(narrator?.enabled&&narrator.value!=='off')await ensureNarrator(narrator.value);

   for(const field of ['user-voice','computer-voice']){
    const v=preferences[field];
    if(v?.enabled&&v.value!=='mute'&&!(await ensureVoice(v.value)))py.runPython("from utilities import write_picochess_ini; write_picochess_ini("+JSON.stringify(field)+",'en:christina')");
   }
   const selectedBook=JSON.parse(api.exportPrefs()).book;
   if(selectedBook?.enabled&&!(await ensureBook(selectedBook.value)))py.runPython("from utilities import write_picochess_ini; write_picochess_ini('book','books/a-nobook.bin')");

   receive=py.runPython('bp.feed_line');exited=py.runPython('bp.feed_exit');
   for(const n of ['submit_move','new_game','take_back','snapshot','artwork_visible','import_pgn','retro_artwork_snapshot','retro_artwork_intent','boot_for_browser'])api[n]=py.runPython('boot.'+n);
   api.board_receive=py.runPython('board.receive');api.http=py.runPython('http.request');api.websocket_snapshot=py.runPython('http.websocket_snapshot');
   await restoreArchive();
   emit('stage',{message:'Starting chess engines and original interface…'});
   const result=await api.boot_for_browser(d.engine||"stockfish",d.virtualBoard||false);
   api.exportPrefs=py.runPython('boot.export_live_preferences');savePrefsSoon();
   let lastPrefs='';setInterval(()=>{try{const data=api.exportPrefs();if(data!==lastPrefs){lastPrefs=data;emit('preferences',{data})}}catch(e){console.warn('Preference export:',String(e))}},2000);
   emit('ready',{state:JSON.parse(result)});
  }else if(d.type==='request'){
   if(!api[d.action]||!['submit_move','new_game','take_back','snapshot','artwork_visible','import_pgn','retro_artwork_snapshot','retro_artwork_intent','board_receive','http','websocket_snapshot'].includes(d.action))throw Error('Command unavailable');
   const result=await api[d.action](...(d.args||[]));if(d.action==='http'&&d.args[0]==='POST')savePrefsSoon();
   emit('response',{id:d.id,result:['snapshot','http','websocket_snapshot','import_pgn','retro_artwork_snapshot'].includes(d.action)?JSON.parse(result):null});
  }
 }catch(e){emit(d.type==='request'?'response':'error',{id:d.id,error:String(e)});}
};
