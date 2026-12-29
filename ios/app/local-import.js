/* Loads packs and single files chosen on this device. See "Packs from files" in ios/README.md.
 * ZIP files are read piece by piece, so a large pack does not have to fit into memory. */
(function(scope){'use strict';
const digest=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),v=>v.toString(16).padStart(2,'0')).join('');
const base=p=>p.slice(p.lastIndexOf('/')+1), ext=p=>(/\.([a-z0-9]+)$/i.exec(p)?.[1]||'').toLowerCase();
const safe=n=>/^[A-Za-z0-9_.+-]{1,140}$/.test(n)&&!n.startsWith('.');
const MAX_FILE=512*1024*1024, MAX_ENTRIES=20000;
const TYPES={js:'text/javascript',mjs:'text/javascript',wasm:'application/wasm',json:'application/json',html:'text/html',css:'text/css',svg:'image/svg+xml',png:'image/png',jpg:'image/jpeg',webp:'image/webp'};

async function listZip(file){
 const tail=new DataView(await file.slice(Math.max(0,file.size-65557)).arrayBuffer());let end=-1;
 for(let i=tail.byteLength-22;i>=0;i--)if(tail.getUint32(i,true)===0x06054b50){end=i;break;}
 if(end<0)throw Error('not a complete ZIP file');
 const count=tail.getUint16(end+10,true),size=tail.getUint32(end+12,true),start=tail.getUint32(end+16,true);
 if(count===0xffff||size===0xffffffff||start===0xffffffff)throw Error('ZIP is too large, please split it into packs below 4 GB');
 if(count>MAX_ENTRIES)throw Error('ZIP contains too many files');
 const dir=new DataView(await file.slice(start,start+size).arrayBuffer()),text=new TextDecoder(),out=[];
 for(let i=0,n=0;n<count;n++){
  if(i+46>dir.byteLength||dir.getUint32(i,true)!==0x02014b50)throw Error('damaged ZIP directory');
  const nameLength=dir.getUint16(i+28,true),name=text.decode(new Uint8Array(dir.buffer,i+46,nameLength)).replace(/\\/g,'/');
  const entry={name,flags:dir.getUint16(i+8,true),method:dir.getUint16(i+10,true),packed:dir.getUint32(i+20,true),size:dir.getUint32(i+24,true),offset:dir.getUint32(i+42,true)};
  i+=46+nameLength+dir.getUint16(i+30,true)+dir.getUint16(i+32,true);
  if(name.endsWith('/')||/(^|\/)(__MACOSX|\.[^/]*)(\/|$)/.test(name)||/(^|\/)Thumbs\.db$/i.test(name))continue;
  if(name.startsWith('/')||name.split('/').includes('..'))throw Error('unsafe path in ZIP: '+name);
  out.push(entry);
 }
 return out;
}
async function readEntry(file,e){
 if(e.flags&1)throw Error(e.name+' is password protected');
 if(e.size>MAX_FILE)throw Error(e.name+' is larger than 512 MB');
 const head=new DataView(await file.slice(e.offset,e.offset+30).arrayBuffer());
 if(head.byteLength<30||head.getUint32(0,true)!==0x04034b50)throw Error('damaged ZIP entry '+e.name);
 const from=e.offset+30+head.getUint16(26,true)+head.getUint16(28,true),raw=file.slice(from,from+e.packed);let bytes;
 if(e.method===0)bytes=await raw.arrayBuffer();
 else if(e.method===8)bytes=await new Response(raw.stream().pipeThrough(new DecompressionStream('deflate-raw'))).arrayBuffer();
 else throw Error(e.name+' uses an unsupported ZIP method');
 if(bytes.byteLength!==e.size)throw Error('incomplete ZIP entry '+e.name);
 return bytes;
}

/* what: {catalog, expected(path)->{key,sha256}|undefined, voices, narrator, books, dos:{id:importFile}, save(key,bytes)} */
async function importFiles(files,what,report=()=>{},signal=null){
 const done={roms:0,artwork:0,engines:0,assets:0,books:0,voices:0,narrator:0,historic:0,pgn:0,sounds:0,dos:0,files:0},skipped=[],engines=[];
 const retro=what.catalog.filter(e=>e.kind==='retro');
 const skip=(name,why)=>skipped.push({name,why});
 const stop=()=>{if(signal?.aborted)throw new DOMException('Cancelled','AbortError');};
 // Identical to the file of the home server: keep it as the normal download. Otherwise it is an own version.
 async function put(kind,path,bytes){
  const known=what.expected(path);
  if(known&&bytes instanceof ArrayBuffer&&await digest(bytes)===known.sha256){await what.save(known.key,bytes);await scope.PicoOwn.remove([path]);}
  else await scope.PicoOwn.put(path,bytes);
  done[kind]++;done.files++;
 }
 async function rom(name,bytes,force=false){
  name=base(name).toLowerCase();if(!/^[a-z0-9_+-]+\.zip$/.test(name))return skip(name,'a ROM set needs its MAME name, for example mm5.zip');
  if(!force&&!retro.some(e=>e.romArchives.includes(name)))return skip(name,'no Retro engine uses a ROM set with this name');
  await put('roms','/private-mame/roms/'+name,bytes);
 }
 async function art(name,bytes,force=false){
  const id=base(name).replace(/\.zip$/i,'').toLowerCase(),plain=a=>a.replace(/\.zip$/,'').replace(/-uci\d+$/,'');
  let hits=retro.filter(e=>e.artworkArchive&&e.artworkArchive.toLowerCase()===id+'.zip');
  if(!hits.length)hits=retro.filter(e=>e.artworkArchive&&(plain(e.artworkArchive)===id||base(e.file)===id));
  if(!hits.length)hits=retro.filter(e=>e.artworkArchive&&e.driver===id);
  const targets=new Set(hits.map(e=>e.artworkArchive));if(!targets.size&&force&&/^[a-z0-9_+-]+$/.test(id))targets.add(id+'.zip');
  if(!targets.size)return skip(name,'no Retro engine uses artwork with this name');
  for(const t of targets)await put('artwork','/private-mame/artwork/'+t,bytes);
 }
 const book=async(name,bytes)=>{name=base(name).replace(/[^A-Za-z0-9_.+-]+/g,'_');if(!safe(name)||ext(name)!=='bin'&&name!=='opening.data'||bytes.byteLength%16&&ext(name)==='bin')return skip(name,'not a Polyglot opening book (.bin)');await put('books','/private-books/'+name,bytes);};
 const media=async(group,name,bytes)=>{
  name=base(name).replace(/[^A-Za-z0-9_.-]+/g,'_');
  // The app addresses PGN audio by the .ogg name of the game, whatever the file really contains.
  if(group==='audio')name=name.replace(/\.(mp3|m4a|wav)$/i,'.ogg');
  if(!safe(name)||ext(name)!=={games:'pgn',audio:'ogg',indexes:'json'}[group])return skip(name,'not a PGN pack file');
  await put('pgn','/private-pgn/'+group+'/'+name,bytes);
 };
 const historic=async(name,bytes)=>{name=base(name);if(!what.catalog.some(e=>e.kind==='python'&&e.pythonSource===name))return skip(name,'no historical engine in the list uses this Python file');await put('historic','/private-historic/'+name,bytes);};
 const narrator=async(name,bytes)=>{const hit=Object.values(what.narrator).find(e=>base(e.path)===base(name));if(!hit)return skip(name,'unknown Narrator pack');await put('narrator','/private-preview/'+hit.path,bytes);};
 async function voiceZip(name,file,list){
  const known=Object.values(what.voices).find(e=>e.name===base(name));
  if(known&&file.size===known.size){const b=await file.arrayBuffer();if(await digest(b)===known.sha256)return put('voices','/private-voices/'+known.name,b);}
  const groups=new Map();
  for(const e of list){const m=/(?:^|\/)([a-z]{2})\/([A-Za-z0-9_-]+)\/([^/]+\.(?:ogg|mp3|wav))$/.exec(e.name);if(m){const id=m[1]+':'+m[2];if(!groups.has(id))groups.set(id,[]);groups.get(id).push([m[3],e]);}}
  if(!groups.size)return false;
  for(const [id,clips] of groups){const out={};for(const [clip,e] of clips){stop();out[clip]=await readEntry(file,e);}
   await scope.PicoOwn.put('/private-voices/'+(what.voices[id]?.name||'own-'+id.replace(':','-')+'.zip'),{voice:id,files:out});done.voices++;done.files+=clips.length;}
  return true;
 }
 const DOS_EXE={'KAISSA.EXE':'kaissa-dos-original','FRITZ.EXE':'fritz1-dos-original','GAMBIT.EXE':'gambit-dos-original','CHESS.EXE':'battle88-dos-original','BC4000.EXE':'battle4000-dos-original','CM.EXE':'chessmaster3000-dos-original'};
 async function dos(id,blob,name){if(!what.dos[id])return skip(name,'DOS programs are not part of this build');try{await what.dos[id](blob);done.dos++;done.files++;}catch(e){skip(name,String(e.message||e));}}

 // An engine is a folder with engine.json. Folders between Retro/Modern/Special and the engine become its group.
 async function engineFolder(file,category,folder,list,groupPath){
  const meta=JSON.parse(new TextDecoder().decode(await readEntry(file,list.find(e=>e.name===folder+'engine.json')))),label=folder||base(file.name||'engine');
  const name=String(meta.name||'').trim();if(!name)return skip(label,'engine.json has no name');
  const slug=(name+(groupPath?'-'+groupPath:'')).toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'').slice(0,60);if(!slug)return skip(label,'engine.json needs a name with letters or digits');
  const text=(v,n,max)=>String(v||n).replace(/[^\x20-\x7e]/g,'').slice(0,max)||slug.slice(0,max),plain=v=>String(v).replace(/[\r\n[\]]/g,' ').trim();
  const levels=meta.levels&&typeof meta.levels==='object'&&Object.keys(meta.levels).length?meta.levels:{Default:{}};
  const profiles=Object.fromEntries(Object.entries(levels).map(([l,o])=>[plain(l),Object.fromEntries(Object.entries(o||{}).map(([k,v])=>[plain(k),plain(v)]))]));
  for(const p of Object.values(profiles))p.Analysis??='false';
  const kind=meta.driver?'retro':'wasm';if(kind==='retro')category='retro';
  const entry={id:'own-'+slug,file:'own/'+slug,name:plain(name),large:text(meta.large,name,11),medium:text(meta.medium,name,8),small:text(meta.small,name,6),elo:/^\d+$/.test(String(meta.elo))?String(meta.elo):'0',kind,category,manufacturer:plain(meta.group||groupPath||'Own engines'),level:Object.hasOwn(profiles,meta.level)?meta.level:Object.keys(profiles)[0],profiles,own:true};
  if(kind==='retro'){
   const names=(Array.isArray(meta.roms)?meta.roms:[meta.driver+'.zip']).map(String);
   if(!/^[a-z0-9_+-]+$/.test(meta.driver)||names.some(n=>!/^[a-z0-9_+-]+\.zip$/.test(n)))return skip(label,'driver and roms need MAME names');
   Object.assign(entry,{driver:meta.driver,romArchives:names,launchArgs:Array.isArray(meta.arguments)?meta.arguments.map(String):[],...(meta.artwork?{artworkArchive:String(meta.artwork)}:{})});
   for(const n of names){const e=list.find(x=>x.name===folder+n||x.name===folder+'roms/'+n);if(e)await rom(n,await readEntry(file,e),true);}
   const a=meta.artwork&&list.find(x=>x.name===folder+'artwork/'+meta.artwork);if(a)await art(meta.artwork,await readEntry(file,a),true);
  }else{
   const worker=String(meta.worker||'worker.js');if(!list.some(e=>e.name===folder+worker))return skip(label,'the worker file '+worker+' is missing');
   entry.worker='private-preview/own/'+slug+'/'+worker;
   const mine=list.filter(e=>e.name.startsWith(folder));
   for(const e of mine){stop();report(name+': '+base(e.name));await scope.PicoOwn.put('/private-preview/own/'+slug+'/'+e.name.slice(folder.length),await readEntry(file,e));done.files++;}
  }
  engines.push(entry);done.engines++;
 }

 async function pack(file,list){
  const folders=list.filter(e=>base(e.name)==='engine.json').map(e=>e.name.slice(0,-11)).filter((f,i,a)=>!a.some(o=>o!==f&&f.startsWith(o)));
  for(const folder of folders){stop();const parts=folder.split('/').filter(Boolean),at=parts.findIndex(p=>/^(retro|modern|special)$/i.test(p));
   // ZIP named "Modern.zip" with the engine folders directly inside works, too.
   const own=at<0?/\b(retro|modern|special)\b/i.exec(file.name||'')?.[1]:parts[at];
   try{await engineFolder(file,(own||'special').toLowerCase(),folder,list,parts.slice(at+1,-1).join(' / '));}catch(e){if(e.name==='AbortError')throw e;skip(folder||file.name,String(e.message||e));}}
  let used=folders.length>0;
  for(const [i,e] of list.entries()){
   stop();if(folders.some(f=>e.name.startsWith(f)))continue;
   const parts=e.name.split('/'),low=parts.map(p=>p.toLowerCase()),n=base(e.name),has=d=>low.slice(0,-1).includes(d);
   const pgn=low.indexOf('pgn'),pre=low.findIndex(p=>['engine','crayblitz-artwork','heritage-private','retro-robotadv-sound'].includes(p));
   let job=null;
   if(has('roms')&&ext(n)==='zip')job=b=>rom(n,b);
   else if(has('artwork')&&ext(n)==='zip')job=b=>art(n,b);
   else if(has('narrator')&&ext(n)==='zip')job=b=>narrator(n,b);
   else if(has('voices')&&ext(n)==='zip')job=async b=>{const f=new Blob([b]);if(await voiceZip(n,f,await listZip(f))===false)skip(n,'no voice found');};
   else if(has('books'))job=b=>ext(n)==='ini'?undefined:book(n,b);
   else if(has('historic')&&ext(n)==='py')job=b=>historic(n,b);
   else if(pgn>=0&&['games','audio','indexes'].includes(low[pgn+1]))job=b=>media(low[pgn+1],n,b);
   else if(has('battle')&&(ext(n)==='wav'||n==='index.json')&&safe(n))job=b=>put('sounds','/private-battle/samples/'+n,b);
   else if(ext(n)==='zip'&&what.dos[n.slice(0,-4)])job=b=>dos(n.slice(0,-4),new Blob([b]),n);
   else if(pre>=0){const path='/private-preview/'+parts.slice(pre).join('/');if(what.expected(path))job=b=>put('assets',path,b);}
   if(!job)continue;
   used=true;report(`${i+1} / ${list.length}: ${n}`);
   try{await job(await readEntry(file,e));}catch(x){if(x.name==='AbortError'||x.name==='QuotaExceededError')throw x;skip(n,String(x.message||x));}
  }
  return used;
 }

 async function single(file){
  const name=file.name,type=ext(name);
  if(type==='pgn')return media('games',name,await file.arrayBuffer());
  if(['ogg','mp3','m4a'].includes(type))return media('audio',name,await file.arrayBuffer());
  if(type==='json')return media('indexes',name,await file.arrayBuffer());
  if(type==='bin'||name==='opening.data')return book(name,await file.arrayBuffer());
  if(type==='py')return historic(name,await file.arrayBuffer());
  if(type!=='zip')return skip(name,'unknown file type');
  const list=await listZip(file),names=list.map(e=>e.name);
  if(!list.length)return skip(name,'empty ZIP');
  const lay=names.some(n=>ext(n)==='lay'),known=n=>retro.some(e=>e.romArchives.includes(n.toLowerCase()));
  if(lay)return art(name,await file.arrayBuffer());
  if(Object.values(what.narrator).some(e=>base(e.path)===name))return narrator(name,await file.arrayBuffer());
  const inside=new Set(names.map(n=>base(n).toUpperCase())),exe=Object.keys(DOS_EXE).find(n=>inside.has(n));
  if(exe&&!names.some(n=>base(n)==='engine.json'||/(^|\/)(roms|artwork|dos|books|voices|narrator|historic|engine)\//i.test(n)))return dos(DOS_EXE[exe],file,name);
  if(known(name)&&!names.some(n=>ext(n)==='zip'))return rom(name,await file.arrayBuffer());
  if(await pack(file,list))return;
  if(await voiceZip(name,file,list)!==false)return;
  skip(name,'nothing in this ZIP could be recognised');
 }
 try{
  for(const file of files){stop();report(file.name);try{await single(file);}catch(e){if(e.name==='AbortError'||e.name==='QuotaExceededError')throw e;skip(file.name,String(e.message||e));}}
 }finally{
  if(engines.length){const old=await scope.PicoOwn.catalog(),ids=new Set(engines.map(e=>e.id));await scope.PicoOwn.saveCatalog([...old.filter(e=>!ids.has(e.id)),...engines]);}
 }
 return {done,skipped};
}
scope.PicoImport=Object.freeze({importFiles,listZip,readEntry});
})(globalThis);
