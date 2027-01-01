/* Exact pinned, local, self-contained software decoder. All inputs are caller
 * supplied original voice bytes. No external URL, network model or voice bank. */
'use strict';
importScripts(new URL('vendor/ogg-vorbis-decoder-0.1.20.min.js',self.location.href).href);
const signature=new Uint8Array([1,118,111,114,98,105,115]);
function vorbisStream(original){
 const bytes=new Uint8Array(original),view=new DataView(original),pages=[],vorbis=[];let pos=0;
 while(pos<bytes.length){
  if(pos+27>bytes.length||bytes[pos]!==79||bytes[pos+1]!==103||bytes[pos+2]!==103||bytes[pos+3]!==83||bytes[pos+4]!==0)throw Error('Original Ogg voice has an incomplete or invalid page');
  const flags=bytes[pos+5],serial=view.getUint32(pos+14,true),granule=view.getBigUint64(pos+6,true),n=bytes[pos+26],start=pos+27+n;if(start>bytes.length)throw Error('Original Ogg page table is truncated');
  let size=0;for(let i=0;i<n;i++)size+=bytes[pos+27+i];const end=start+size;if(end>bytes.length)throw Error('Original Ogg page data is truncated');
  if((flags&2)&&size>=signature.length&&signature.every((v,i)=>bytes[start+i]===v)&&!vorbis.includes(serial))vorbis.push(serial);
  pages.push({pos,end,flags,serial,granule});pos=end;
 }
 if(!vorbis.length)throw Error('No Vorbis audio stream in original Ogg voice');
 if(vorbis.length>1)throw Error('Multiple Vorbis logical audio streams require an explicit track selection');
 // The first Vorbis logical stream is the primary audio track; this mirrors
 // normal primary-audio selection of historical Ogg video/voice containers.
 // Do not mix multiple audio tracks, or manufacture missing frames.
 const primary=vorbis[0],selected=pages.filter(p=>p.serial===primary),last=selected[selected.length-1];
 if(!last||!selected.some(p=>p.granule>0n&&p.granule!==0xffffffffffffffffn))throw Error('Original Ogg Vorbis voice contains no audio samples');
 const multiplexed=selected.length!==pages.length;
 let input=bytes;if(multiplexed){input=new Uint8Array(selected.reduce((n,p)=>n+p.end-p.pos,0));let at=0;for(const p of selected){input.set(bytes.subarray(p.pos,p.end),at);at+=p.end-p.pos;}}
 return {input,multiplexed,sourceIncomplete:!(last.flags&4)};
}
self.onmessage=async e=>{
 const {id,bytes}=e.data||{};let decoder;
 try{
  if(!(bytes instanceof ArrayBuffer)||bytes.byteLength<27)throw Error('Invalid encoded voice');
  const Decoder=self['ogg-vorbis-decoder']?.OggVorbisDecoder;
  if(typeof Decoder!=='function')throw Error('Local Vorbis decoder unavailable');
  decoder=new Decoder();await decoder.ready;
  const stream=vorbisStream(bytes);const result=await decoder.decodeFile(stream.input);
  const {channelData,samplesDecoded,sampleRate,errors}=result;
  if(errors?.length)throw Error('Vorbis decode error: '+String(errors[0]?.message||'invalid stream'));
  if(!Number.isSafeInteger(samplesDecoded)||samplesDecoded<=0||!Number.isSafeInteger(sampleRate)||sampleRate<=0||
     !Array.isArray(channelData)||channelData.length<1||channelData.length>8||channelData.some(c=>!(c instanceof Float32Array)||c.length!==samplesDecoded))throw Error('Invalid decoded Vorbis voice frames');
  // Copy exact decoded channels, so transfers never detach shared decoder
  // runtime memory or another channel view.
  const channels=channelData.map(c=>new Float32Array(c));
  if(channels.some(c=>c.some(v=>!Number.isFinite(v))))throw Error('Non-finite decoded Vorbis samples');
  self.postMessage({id,ok:true,channels,samplesDecoded,sampleRate,sourceIncomplete:stream.sourceIncomplete,multiplexed:stream.multiplexed},channels.map(c=>c.buffer));
 }catch(error){self.postMessage({id,ok:false,error:String(error.message||error)})}
 finally{if(decoder)try{decoder.free()}catch{}}
};
