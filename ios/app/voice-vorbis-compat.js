/* Optional local Vorbis fallback, version 1. Native decoder always goes first.
 * No audio cache migration: exact original encoded voice and metadata retained.
 * The local worker/vendor assets are fixed shell resources (verified offline).
 */
(()=>{'use strict';
 const signature=new Uint8Array([1,118,111,114,98,105,115]);
 // Backend runs in a same-origin iframe: instanceof ArrayBuffer alone
 // fails across realms. Copy into this window's buffer before transfer.
 function view(input){if(ArrayBuffer.isView(input))return new Uint8Array(input.buffer,input.byteOffset,input.byteLength);if(Object.prototype.toString.call(input)==='[object ArrayBuffer]')return new Uint8Array(input);throw TypeError('Encoded voice bytes required');}
 function copy(input){const source=view(input),bytes=new Uint8Array(source.length);bytes.set(source);return bytes.buffer;}
 function isVorbis(input){
  const b=view(input);
  // All logical-stream BOS pages precede the stream data. Some original
  // historical voice files are Ogg Theora + Vorbis multiplexes; the first
  // BOS may be video. Match an actual BOS packet, never an arbitrary byte
  // signature repeated inside encoded audio or video.
  for(let pos=0;pos+27<=b.length;){
   if(b[pos]!==79||b[pos+1]!==103||b[pos+2]!==103||b[pos+3]!==83||b[pos+4]!==0||!(b[pos+5]&2))return false;
   const n=b[pos+26],start=pos+27+n;if(start>b.length)return false;let size=0;for(let i=0;i<n;i++)size+=b[pos+27+i];
   const end=start+size;if(end>b.length)return false;
   if(size>=signature.length&&signature.every((v,i)=>b[start+i]===v))return true;
   pos=end;
  }
  return false;
 }
 let worker=null,request=null,seq=0,epoch=0,tail=Promise.resolve();
 const stats={native:0,fallback:0,errors:0,cancelled:0,incompleteSources:0,workerStarts:0,workerStops:0};
 function stop(reason){const old=worker;worker=null;if(old){stats.workerStops++;old.terminate();}const p=request;request=null;if(p){p.clear();p.reject(reason||Error('Local Vorbis decoder stopped'));}}
 function getWorker(){
  if(worker)return worker;
  const w=new Worker(new URL('voice-vorbis-worker.js',document.baseURI));worker=w;stats.workerStarts++;
  w.onmessage=e=>{if(worker!==w)return;const p=request;if(!p||e.data?.id!==p.id)return;request=null;p.clear();if(e.data.ok)p.resolve(e.data);else p.reject(Error(e.data.error||'Vorbis decoding failed'));};
  w.onerror=e=>{if(worker===w)stop(Error(e.message||'Local Vorbis decoder worker failed'));};
  w.onmessageerror=()=>{if(worker===w)stop(Error('Invalid Vorbis decoder worker response'));};return w;
 }
 function softwareDecode(input,signal,timeoutMs){
  // LocalBackendClip already serializes speech; this independent queue also
  // handles callers from multiple same-origin UI frames. Abort/timeouts stop
  // the worker out of band and never leave the next clip blocked.
  const generation=epoch;
  const job=tail.catch(()=>{}).then(()=>new Promise((resolve,reject)=>{
   if(generation!==epoch){reject(new DOMException('Voice decoder disposed','AbortError'));return;}
   if(signal?.aborted){reject(signal.reason||new DOMException('Aborted','AbortError'));return;}
   let w;try{w=getWorker()}catch(e){reject(e);return;}
   const id=++seq,timer=setTimeout(()=>stop(Error('Local Vorbis decoder timed out')),timeoutMs);
   const abort=()=>stop(signal?.reason||new DOMException('Aborted','AbortError'));
   const clear=()=>{clearTimeout(timer);signal?.removeEventListener('abort',abort);};
   request={id,resolve,reject,clear};signal?.addEventListener('abort',abort,{once:true});
   const bytes=copy(input);try{w.postMessage({id,bytes},[bytes])}catch(e){stop(e)}
  }));tail=job.catch(()=>{});return job;
 }
 async function decodeAudioBuffer(context,input,{signal,timeoutMs=15000}={}){
  signal?.throwIfAborted();
  try{const buffer=await context.decodeAudioData(copy(input));signal?.throwIfAborted();stats.native++;return {buffer,software:false};}
  catch(error){
   if(signal?.aborted||!isVorbis(input)||!['EncodingError','NotSupportedError'].includes(error?.name))throw error;
   // Only a native Vorbis decode failure enters this branch. Other codecs,
   // native-capable browsers, captions and original replay gain are unchanged.
   try{const r=await softwareDecode(input,signal,timeoutMs);signal?.throwIfAborted();
    const originalSha=[...new Uint8Array(await crypto.subtle.digest('SHA-256',copy(input)))].map(x=>x.toString(16).padStart(2,'0')).join('');signal?.throwIfAborted();
    const buffer=context.createBuffer(r.channels.length,r.samplesDecoded,r.sampleRate);r.channels.forEach((c,i)=>buffer.copyToChannel(c,i));stats.fallback++;if(r.sourceIncomplete)stats.incompleteSources++;return {buffer,software:true,originalSha,sourceIncomplete:!!r.sourceIncomplete,multiplexed:!!r.multiplexed};
   }catch(e){if(signal?.aborted||e?.name==='AbortError')stats.cancelled++;else stats.errors++;throw e;}
  }
 }
 function dispose(){epoch++;stop(new DOMException('Voice decoder disposed','AbortError'));}
 window.PicoVoiceVorbis=Object.freeze({decodeAudioBuffer,isVorbis,diagnostics:()=>({...stats}),dispose});
 window.addEventListener('pagehide',dispose);
})();
