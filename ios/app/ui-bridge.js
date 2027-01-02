/* Browser transport only. Upstream app.js, menus, board, and styles stay untouched. */
(() => {
 'use strict';
 const nativeFetch=window.fetch.bind(window);
 const routes=new Set(['/channel','/info','/dgt','/book','/settings','/settings/data','/settings/save','/clock','/help']);
 function pathOf(x){try{const u=new URL(x,document.baseURI);const base=new URL('./',parent.location.href).pathname,p=routes.has(u.pathname)?u.pathname:'/'+u.pathname.slice(base.length);return u.origin===parent.location.origin&&(p===u.pathname||u.pathname.startsWith(base))&&routes.has(p)?p+u.search:null}catch(e){return null}}
 async function invoke(method,path,body=''){return parent.picoBrowserRequest('http',method,path,String(body));}
 window.fetch=async (input,init={})=>{
   const url=typeof input==='string'||input instanceof URL?String(input):input.url,path=pathOf(url);
   if(!path)return nativeFetch(input,init);
   const request=new Request(new URL(url,document.baseURI),init);
   const result=await invoke(request.method,path,request.method==='GET'?'':await request.text());
   return new Response(result.body||null,{status:result.status,headers:result.headers});
 };
 window.installPicoAjaxBridge=()=>jQuery.ajaxTransport('+*',function(opt){
   const path=pathOf(opt.url);if(!path)return;
   let aborted=false;
   return {send(headers,complete){
      invoke(opt.type,path,opt.data||'').then(r=>{if(!aborted)complete(r.status,r.status===200?'OK':'Unavailable',{text:r.body},Object.entries(r.headers||{}).map(([k,v])=>k+': '+v).join('\r\n'));},()=>{if(!aborted)complete(503,'Local runtime unavailable');});
   },abort(){aborted=true;}};
 });
 class LocalEventSocket extends EventTarget {
   static CONNECTING=0;static OPEN=1;static CLOSING=2;static CLOSED=3;
   constructor(url){super();this.url=url;this.readyState=0;this.bufferedAmount=0;this.onopen=null;this.onmessage=null;this.onclose=null;this.onerror=null;
      if(!String(url).endsWith('/event'))throw Error('Only the local PicoChess event stream is available');
      this.unsubscribe=parent.picoBrowserSubscribe(message=>this.receive(message));
      setTimeout(async()=>{if(this.readyState!==0)return;this.readyState=1;this.raise('open',new Event('open'));
        try{for(const m of await parent.picoBrowserRequest('websocket_snapshot'))this.receive(m);
          // Keep the upstream queue and its original events, including those
          // emitted before the worker's UI was mounted.
          if(typeof window.applyWebAudioBackendRemote==='function'&&!window.__picoAudioAdapted){
            window.__picoAudioAdapted=true;
            const original=window.applyWebAudioBackendRemote;
            window.applyWebAudioBackendRemote=function(enabled){
              if(enabled&&window.webAudioMode==='backend'){window.setSpeechMuted(parent.picoBrowserAudioMuted());return;}
              original(enabled);
              if(enabled&&window.webAudioMode==='backend')window.setSpeechMuted(parent.picoBrowserAudioMuted());
            };
          }
          if(window.webAudioMode==='backend')window.setSpeechMuted(parent.picoBrowserAudioMuted());
          for(const m of parent.picoBrowserTakeStartupAudio())this.receive(m);
        }catch(e){this.raise('error',new Event('error'));}},0);
   }
   raise(type,event){this.dispatchEvent(event);this['on'+type]?.(event)}
   receive(m){if(this.readyState===1)this.raise('message',new MessageEvent('message',{data:JSON.stringify(m)}))}
   send(){if(this.readyState!==1)throw Error('Socket is not ready');}
   close(){this.unsubscribe?.();this.readyState=3;this.raise('close',new Event('close'));}
 }
 window.WebSocket=LocalEventSocket;
 // Native page navigation becomes local in-app navigation, leaving the game frame alive.
 document.addEventListener('click',e=>{
   const button=e.target.closest?.('#ovl-sys-cat-grid button');
   const label=button?.textContent?.toLowerCase()||'';
   if(button&&label.includes('picochess.ini')){
     e.preventDefault();e.stopImmediatePropagation();parent.picoBrowserOpenSettings();return;
   }
   if(e.target.closest?.('a.back-link')){e.preventDefault();e.stopImmediatePropagation();parent.picoBrowserCloseSettings();}
 },true);

 // Only adapt the original backend audio device. PicoTalker selects and
 // sends its own audio clips; upstream app.js still owns ordering and mute.
 // A single context unlocked by the actual speaker-button gesture avoids
 // fresh HTMLAudio elements requiring separate iOS activation.
 const NativeAudio=window.Audio, AudioContext=window.AudioContext||window.webkitAudioContext;
 const audioStats={started:0,completed:0,stopped:0,errors:0,clips:[]};
 let audioContext=null, gain=null, voiceVolume=parent.picoBrowserVoiceVolume?.()??0.7;
 function unlockAudio(gesture=false){
   const resume=parent.picoBrowserUnlockAudio(gesture);
   const device=parent.picoBrowserAudioDevice();audioContext=device.context;gain=device.gain;
   if(gain)gain.gain.value=voiceVolume;return resume;
 }
 for(const evt of ['touchend','click'])document.addEventListener(evt,e=>{
   if(!e.isTrusted)return;
   parent.picoBrowserSyncRetroAudio?.();
   if(e.target.closest?.('#btn-mute')){
     unlockAudio(true).catch(()=>{});
   }else if(!parent.picoBrowserAudioMuted()&&(!audioContext||audioContext.state!=='running'))unlockAudio(true).catch(()=>{});
 },{capture:true,passive:true});
 // PWA audio state is not a CSS class. The unmodified upstream visibility
 // refresh unconditionally adds is-muted (including the late window load),
 // and its click handler otherwise toggles that stale class. Synchronise the
 // existing button with the actual audio mode/state; preserve upstream UI,
 // backend queue and media gesture handling without adding another control.
 function syncMuteIndicator(){
   const b=document.getElementById('btn-mute');
   if(!b||typeof window.isCurrentAudioMuted!=='function')return;
   const muted=!!window.isCurrentAudioMuted();
   b.classList.toggle('is-muted',muted);
   b.setAttribute('aria-pressed',String(muted));
   b.setAttribute('aria-label','Mute web audio');
   b.title=muted?'Unmute web audio':'Mute web audio';
 }
 function installMuteState(){
   if(window.__picoMuteStateAdapted||typeof window.isCurrentAudioMuted!=='function'||typeof window.setSpeechMuted!=='function')return;
   window.__picoMuteStateAdapted=true;
   const visibility=window.updateWebAudioMuteButtonVisibility;
   if(typeof visibility==='function')window.updateWebAudioMuteButtonVisibility=function(...args){const result=visibility.apply(this,args);syncMuteIndicator();return result;};
   const setMuted=window.setSpeechMuted;
   window.setSpeechMuted=function(...args){const result=setMuted.apply(this,args);syncMuteIndicator();return result;};
   // Inline upstream onclick calls the global function. Act on actual audio
   // state instead of the icon, then commit the device-local preference once.
   window.toggleMute=function(){
     if(window.webAudioMode==='off')return;
     const muted=!window.isCurrentAudioMuted();
     window.setSpeechMuted(muted);parent.picoBrowserSetAudioMuted(muted);syncMuteIndicator();
   };
   syncMuteIndicator();
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',installMuteState,{once:true});else installMuteState();
 window.addEventListener('load',installMuteState,{once:true});
 window.picoBrowserAudioDiagnostics=()=>({context:audioContext?.state||parent.picoBrowserAudioDevice().context?.state||'not started',volume:voiceVolume,...audioStats,clips:audioStats.clips.slice(-30),vorbis:parent.PicoVoiceVorbis?.diagnostics(),host:parent.picoBrowserAudioReport()});
 let narratorCaption=null, captionTimer=null,captionId=null;
 function clearNarratorCaption(id=null){if(id&&id!==captionId)return;if(captionTimer!==null){clearTimeout(captionTimer);captionTimer=null;}if(narratorCaption){narratorCaption.hidden=true;narratorCaption.textContent='';}captionId=null;}
 function showNarratorCaption(message){
   if(typeof message.text!=='string'||!message.text.trim()||message.text.length>600)return;
   clearNarratorCaption();
   if(!narratorCaption){const e=document.createElement('div');e.id='picoNarratorCaption';e.setAttribute('role','status');e.setAttribute('aria-live','polite');e.style.cssText='position:fixed;left:50%;transform:translateX(-50%);bottom:calc(12px + env(safe-area-inset-bottom,0px));max-width:min(91vw,40rem);width:max-content;padding:.65rem .9rem;border-radius:.65rem;background:rgba(20,20,20,.96);color:white;box-shadow:0 2px 10px rgba(0,0,0,.4);font-size:clamp(17px,2.4vw,25px);line-height:1.35;white-space:normal;overflow-wrap:anywhere;z-index:10000;pointer-events:none;text-align:center;';document.body.appendChild(e);narratorCaption=e;}
   captionId=String(message.id||'');narratorCaption.textContent=message.text;narratorCaption.hidden=false;
   const duration=Math.max(3000,Math.min(12000,Number(message.duration_ms)||5000));captionTimer=setTimeout(()=>clearNarratorCaption(captionId),duration);
 }
 const unsubscribeCaption=parent.picoBrowserSubscribe(message=>{
   if(message.event==='BrowserNarratorText')showNarratorCaption(message);
   else if(message.event==='BrowserNarratorClear')clearNarratorCaption(message.id);
   else if(message.event==='Game'||message.event==='GameEnd'||(message.event==='Fen'&&['review','reload'].includes(message.play)))clearNarratorCaption();
 });
 window.addEventListener('pagehide',()=>{unsubscribeCaption();clearNarratorCaption();},{once:true});
 const unsubscribeVolume=parent.picoBrowserSubscribe(message=>{
   if(message.event==='BrowserVolume'){
     voiceVolume=Math.max(0,Math.min(1,Number(message.factor)/20));
     if(gain)gain.gain.value=voiceVolume;
   }
 });
 window.addEventListener('pagehide',()=>{unsubscribeVolume();},{once:true});
 // Match native PicoTalker REPLAYGAIN_TRACK_GAIN_RE + per-decoded-buffer
 // peak clamp. Native reads the encoded bytes, not a resynthesis of speech.
 function clipReplayGain(data){
   const text=new TextDecoder('latin1').decode(data);
   const match=/REPLAYGAIN_TRACK_GAIN=([+-]?\d+(?:\.\d+)?)\s*dB/i.exec(text);
   if(!match)return null;const v=Number(match[1]);return Number.isFinite(v)?v:null;
 }
 function clipGain(buffer,db,explicit=null){
   if(explicit===null&&(db===null||db===0))return {db,peak:null,linear:1};
   let peak=0;for(let c=0;c<buffer.numberOfChannels;c++){const a=buffer.getChannelData(c);for(let i=0;i<a.length;i++){const p=Math.abs(a[i]);if(p>peak)peak=p;}}
   let linear=explicit===null?Math.pow(10,db/20):explicit;if(peak>0)linear=Math.min(linear,1/peak);
   if(!Number.isFinite(linear)||linear<0)linear=1;
   return {db,peak,linear,explicit:explicit!==null};
 }
 function gainedWav(buffer,linear){
   // The HTMLAudio fallback cannot amplify above volume=1 or honor decoded
   // peak clipping explicitly. Render only a temporary PCM WAV for tagged
   // clips; strip tags, leave native HTMLAudio.volume at the user setting.
   const channels=buffer.numberOfChannels, len=buffer.length, sr=buffer.sampleRate;
   const ab=new ArrayBuffer(44+len*channels*2), dv=new DataView(ab);
   const text=(i,s)=>{for(let k=0;k<s.length;k++)dv.setUint8(i+k,s.charCodeAt(k));};
   text(0,'RIFF');dv.setUint32(4,ab.byteLength-8,true);text(8,'WAVE');text(12,'fmt ');dv.setUint32(16,16,true);dv.setUint16(20,1,true);dv.setUint16(22,channels,true);dv.setUint32(24,sr,true);dv.setUint32(28,sr*channels*2,true);dv.setUint16(32,channels*2,true);dv.setUint16(34,16,true);text(36,'data');dv.setUint32(40,len*channels*2,true);
   const ch=Array.from({length:channels},(_,i)=>buffer.getChannelData(i));
   for(let i=0,j=44;i<len;i++)for(let c=0;c<channels;c++,j+=2){const v=Math.max(-1,Math.min(1,ch[c][i]*linear));dv.setInt16(j,Math.round(v<0?v*32768:v*32767),true);}
   return new Blob([ab],{type:'audio/wav'});
 }
 class LocalBackendClip {
   constructor(src){this._src=src;this.playbackRate=1;this.onended=null;this.onerror=null;this.node=null;this.generation=0;this.clipGainNode=null;this.nativeClipURL=null;this.decodeAbort=null;this.nativeToken=null;}
   disposeGain(){if(this.clipGainNode){try{this.clipGainNode.disconnect()}catch{}this.clipGainNode=null;}if(this.nativeClipURL){URL.revokeObjectURL(this.nativeClipURL);this.nativeClipURL=null;}}
   set src(v){this.pause();this._src=v;}
   get src(){return this._src;}
   async decodeVoice(context,data,signal){
     // Exact original OGG is still the upstream input, including gain tags.
     // Only actual native Vorbis decode failure invokes the local worker.
     if(parent.PicoVoiceVorbis)return parent.PicoVoiceVorbis.decodeAudioBuffer(context,data,{signal});
     return {buffer:await context.decodeAudioData(data.buffer.slice(data.byteOffset,data.byteOffset+data.byteLength)),software:false};
   }
   async playNative(generation,data,nativeVorbisUnsupported,signal){
     const native=parent.picoBrowserNativeClip();if(!native)throw Error('Native audio needs a real tap');
     const explicit=Number.isFinite(this.picoNarratorGain)&&this.picoNarratorGain>=0.25&&this.picoNarratorGain<=4?this.picoNarratorGain:null, db=explicit===null?clipReplayGain(data):20*Math.log10(explicit);
     let adjusted=this._src, rg={db,peak:null,linear:1}, fallbackVolume=voiceVolume,decoded=null;
     if(nativeVorbisUnsupported||explicit!==null||(db!==null&&db!==0)){
       try{
         if(nativeVorbisUnsupported){
           // Native media was primed by a tap but WebAudio resume may fail.
           // A suspended/offline context can still hold decoded PCM for a
           // temporary native-playable WAV, without changing original bytes.
           const O=parent.OfflineAudioContext||parent.webkitOfflineAudioContext;
           const context=parent.picoBrowserAudioDevice().context||(O?new O(1,1,44100):null);
           if(!context)throw Error('Local Vorbis playback context unavailable');
           decoded=await this.decodeVoice(context,data,signal);
         }else{await unlockAudio();decoded=await this.decodeVoice(audioContext,data,signal);}
         if(generation!==this.generation)return;rg=clipGain(decoded.buffer,db,explicit);
         if(nativeVorbisUnsupported||decoded.software||rg.linear!==1){this.nativeClipURL=URL.createObjectURL(gainedWav(decoded.buffer,rg.linear));adjusted=this.nativeClipURL;}
       }catch(e){
         if(generation!==this.generation)return;
         if(nativeVorbisUnsupported||signal.aborted)throw e;
         // Preserve the existing native-only decoder gain degradation for
         // formats that can play natively but cannot decode in WebAudio.
         rg={db,peak:null,linear:Math.min(1,explicit===null?Math.pow(10,db/20):explicit),degraded:true};fallbackVolume=voiceVolume*rg.linear;
       }
     }
     if(generation!==this.generation)return;
     const owner={clip:this,generation};this.native=native;this.nativeToken=owner;native.__picoLocalClipOwner=owner;
     const owns=()=>generation===this.generation&&native.__picoLocalClipOwner===owner;
     const clearOwned=()=>{if(native.__picoLocalClipOwner===owner){native.onended=null;native.onerror=null;delete native.__picoLocalClipOwner;}this.native=null;this.nativeToken=null;this.disposeGain();};
     native.pause();native.src=adjusted;native.playbackRate=this.playbackRate;native.volume=fallbackVolume;
     native.onended=()=>{if(!owns())return;clearOwned();audioStats.completed++;this.onended?.();};
     native.onerror=()=>{if(!owns())return;clearOwned();audioStats.errors++;parent.picoBrowserAudioError(Error('Native speech decoding failed'));this.onerror?.(Error('Native speech decoding failed'));};
     try{await Promise.race([native.play(),new Promise((_,reject)=>setTimeout(()=>reject(Error('Native audio activation timed out')),3000))]);}
     catch(e){if(owns()){native.pause();clearOwned();}throw e;}
     if(!owns())return;
     audioStats.started++;audioStats.clips.push({bytes:data.byteLength,duration:native.duration||null,rate:this.playbackRate,device:'native',replayGain:rg,softwareVorbis:decoded?.software===true,originalSha:decoded?.originalSha||null,sourceIncomplete:decoded?.sourceIncomplete===true,multiplexed:decoded?.multiplexed===true});if(audioStats.clips.length>30)audioStats.clips.shift();
   }
   async playWeb(generation,data,nativeVorbisUnsupported,signal){
     await unlockAudio();if(generation!==this.generation)return;
     const byteLength=data.byteLength,explicit=Number.isFinite(this.picoNarratorGain)&&this.picoNarratorGain>=0.25&&this.picoNarratorGain<=4?this.picoNarratorGain:null,db=explicit===null?clipReplayGain(data):20*Math.log10(explicit),decoded=await this.decodeVoice(audioContext,data,signal),buffer=decoded.buffer;if(generation!==this.generation)return;const rg=clipGain(buffer,db,explicit);
     const n=audioContext.createBufferSource();this.node=n;n.buffer=buffer;n.playbackRate.value=this.playbackRate;
     if(rg.linear===1)n.connect(gain);else{const level=audioContext.createGain();level.gain.value=rg.linear;this.clipGainNode=level;n.connect(level);level.connect(gain);}
     audioStats.started++;audioStats.clips.push({bytes:byteLength,duration:buffer.duration,rate:this.playbackRate,device:'web',replayGain:rg,softwareVorbis:decoded.software===true,originalSha:decoded.originalSha||null,sourceIncomplete:decoded.sourceIncomplete===true,multiplexed:decoded.multiplexed===true});if(audioStats.clips.length>30)audioStats.clips.shift();
     n.onended=()=>{if(generation!==this.generation)return;this.node=null;this.disposeGain();audioStats.completed++;this.onended?.();};n.start();
   }
   async play(){
     if(this.native||this.node||this.decodeAbort)this.pause();
     const generation=++this.generation;this.decodeAbort=new AbortController();const signal=this.decodeAbort.signal;
     let data;try{data=Uint8Array.from(atob(this._src.split(',')[1]),c=>c.charCodeAt(0));}catch(e){if(generation===this.generation){audioStats.errors++;parent.picoBrowserAudioError(e);this.onerror?.(e);}return;}
     const preferNative=parent.picoBrowserPreferNative?.(),native=parent.picoBrowserNativeClip(),nativeVorbisUnsupported=!!(parent.PicoVoiceVorbis?.isVorbis(data)&&native&&native.canPlayType('audio/ogg; codecs="vorbis"')==='');
     // On older iOS prefer decoded WebAudio float PCM for this unsupported
     // format only; if the media-session context cannot resume, fall back to
     // the primed native device via transient WAV. New Safari/MP3 unchanged.
     const choices=preferNative&&!nativeVorbisUnsupported?[this.playNative,this.playWeb]:[this.playWeb,this.playNative];let last;
     for(const method of choices){try{await method.call(this,generation,data,nativeVorbisUnsupported,signal);return;}catch(e){if(generation!==this.generation||signal.aborted)return;last=e;}}
     if(generation===this.generation){audioStats.errors++;parent.picoBrowserAudioError(last);this.onerror?.(last);}
   }

   pause(){this.generation++;this.decodeAbort?.abort();this.decodeAbort=null;if(this.native){const n=this.native;if(n.__picoLocalClipOwner===this.nativeToken){n.onended=null;n.onerror=null;n.pause();delete n.__picoLocalClipOwner;audioStats.stopped++;}this.native=null;this.nativeToken=null;}if(this.node){const n=this.node;this.node=null;n.onended=null;try{n.stop()}catch(e){}audioStats.stopped++;}this.disposeGain();}

 }
 if(AudioContext){
   window.Audio=function(src){return /^data:audio\/[^;,]+;base64,/.test(String(src||''))?new LocalBackendClip(src):new NativeAudio(src);};
   window.Audio.prototype=NativeAudio.prototype;
 }

})();

/*
 * Optional browser-only adaptation of the Android quick toolbar.
 * Append to ui-bridge.js; upstream template, app.js, Python core remain unchanged.
 * Requires same-origin host #artToggle; no native Android route or board action.
 */
(() => {
  'use strict';
  function install() {
    const footer = document.getElementById('pico-footer');
    if (!footer || footer.dataset.pwaQuickToolbar) return;
    footer.dataset.pwaQuickToolbar = '1';
    try{parent.document.body.classList.add('pwa-footer-ready')}catch{}
    const style = document.createElement('style');
    style.textContent = `
      #pico-footer[data-pwa-quick-toolbar] { gap:8px; align-items:center; position:relative; }
      #pico-footer .footer-board-status { min-width:0; flex:0 1 auto; }
      #pico-footer .footer-version { white-space:nowrap; flex:0 0 auto; }
      @media (max-width:480px) { #pico-footer .footer-version { font-size:11px; }}
      #pico-footer .pwa-footer-actions { display:flex; gap:5px; align-items:center; flex:0 0 auto; margin-left:auto; }
      #pico-footer .pwa-footer-actions button { box-sizing:border-box; color:inherit; border:1px solid rgba(128,128,128,.25); border-radius:50%; background:transparent; min-width:34px; min-height:34px; width:34px; height:34px; margin:0; padding:6px; justify-content:center; align-items:center; cursor:pointer; box-shadow:none; }
      #pico-footer .pwa-footer-actions button:not([hidden]):not(#btn-mute) { display:inline-flex; }
      #pico-footer .pwa-footer-actions button:focus-visible { outline:2px solid currentColor; outline-offset:2px; }
      #pico-footer .pwa-footer-actions button:disabled { opacity:.45; cursor:default; }
      #pico-footer .pwa-footer-actions svg { width:20px; height:20px; display:block; stroke:currentColor; fill:none; stroke-width:1.75; stroke-linecap:round; stroke-linejoin:round; pointer-events:none; }

      #pico-footer #pwaEngineLevelShortcut { position:absolute; top:50%; left:50%; transform:translate(-50%,-50%); display:inline-flex; align-items:center; justify-content:center; gap:6px; height:34px; min-width:34px; box-sizing:border-box; white-space:nowrap; padding:5px 7px; color:var(--bs-body-color,#181818); background:transparent; border:1px solid rgba(128,128,128,.25); border-radius:17px; margin:0; font-size:12px; font-weight:600; cursor:pointer; }
      #pico-footer #pwaEngineLevelShortcut:focus-visible { outline:2px solid currentColor; outline-offset:2px; }
      #pico-footer #pwaEngineLevelShortcut svg { width:24px; height:24px; flex:none; display:block; pointer-events:none; }
      #pico-footer #pwaEngineLevelShortcut .pwa-engine-name[hidden] { display:none!important; }
      @media(max-width:380px){ #pico-footer #pwaEngineLevelShortcut { height:32px; min-width:32px; padding:3px; } }
      #pico-footer .footer-board-status { overflow:hidden; }
      #pico-footer .footer-status { min-width:0; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
      #pico-footer .footer-battery { flex-shrink:0; }
      @media (max-width:390px) {
        #pico-footer[data-pwa-quick-toolbar] { padding-left:6px; padding-right:6px; gap:3px; }
        #pico-footer .footer-board-status { gap:3px; }
        #pico-footer .footer-version { font-size:10px; }
        #pico-footer .pwa-footer-actions { gap:3px; }
      }
      #pico-footer .pwa-footer-actions #btn-mute .pwa-mute-slash { display:none; }
      #pico-footer .pwa-footer-actions #btn-mute.is-muted .pwa-mute-slash { display:block; }
      #pico-footer .pwa-footer-actions #btn-mute.is-muted::after { display:none; }
      #pico-footer .pwa-footer-actions #btn-mute { background:transparent; color:inherit; box-shadow:none; }
      @media (max-width:380px) { #pico-footer[data-pwa-quick-toolbar] { gap:3px; } #pico-footer .pwa-footer-actions { gap:3px; } #pico-footer .pwa-footer-actions button { width:32px; min-width:32px; height:32px; min-height:32px; padding:5px; } }
    `;
    document.head.append(style);
    const group = document.createElement('span');
    group.className = 'pwa-footer-actions';
    group.setAttribute('role','group');
    group.setAttribute('aria-label','Quick controls');
    const version = footer.querySelector('.footer-version');
    footer.insertBefore(group,version || null);
    if(version){const build=parent.picoBrowserBuildVersion?.();if(build){const ios=document.createElement('span');ios.className='pwa-ios-version';ios.textContent=' · iOS '+build;version.append(ios);version.title=version.textContent;}}
    const svg = markup => '<svg viewBox="0 0 24 24" aria-hidden="true">'+markup+'</svg>';
    function button(id,label,markup,callback) {
      const btn=document.createElement('button'); btn.id=id; btn.type='button';
      btn.title=label; btn.setAttribute('aria-label',label);
      btn.innerHTML=svg(markup); btn.addEventListener('click',callback); group.append(btn);
      return btn;
    }
    const originalMute=document.getElementById('btn-mute');
    if (originalMute) {
      // Keep native handler, visibility updates and audio gesture handling intact.
      originalMute.innerHTML=svg('<path d="M3 9h4l5-4v14l-5-4H3z M16 9a4 4 0 0 1 0 6 M19 6a8 8 0 0 1 0 12"/><path class="pwa-mute-slash" d="M3 3l18 18"/>');
      group.append(originalMute);
    }
    const originalPalette=document.getElementById('colorBtn');
    if (originalPalette) button('pwaPaletteShortcut','Change board colours',
      '<path d="M12 3a9 9 0 1 0 0 18h1.2a1.8 1.8 0 0 0 1.5-2.8c-.8-1.1-.1-2.5 1.3-2.5h2.2a3.8 3.8 0 0 0 3.8-3.8A9 9 0 0 0 12 3Z"/><circle cx="7.5" cy="11.5" r=".7"/><circle cx="10" cy="7.5" r=".7"/><circle cx="15" cy="7.5" r=".7"/>',
      () => originalPalette.click());
    // In the PWA host, this is the real independent MAME artwork overlay.
    // Leave original showArtworkBtn untouched; do not pretend to be local/native Android.
    try {
      const hostToggle=parent !== window && parent.document.getElementById('artToggle');
      if (hostToggle) {
        const artwork=button('pwaArtworkShortcut','Show engine artwork',
          '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8" cy="9" r="1.5"/><path d="m3 17 6-5 4 3 3-4 5 5"/>',
          () => { if (!hostToggle.disabled) hostToggle.click(); });
        group.prepend(artwork); // used often: always the first quick control from the left
        const sync=()=>{artwork.hidden=hostToggle.disabled; artwork.disabled=hostToggle.disabled;};
        new MutationObserver(sync).observe(hostToggle,{attributes:true,attributeFilter:['disabled']});
        sync();
      }
    } catch (e) { /* Standalone/other-origin frontend has no PWA artwork adapter. */ }

    // Directly open the native menu controller's current-engine level picker.
    // If an older/incompatible core does not offer the hook, expose no button.
    if (typeof window.picoOpenCurrentEngineLevel === 'function') {
      const shortcut=document.createElement('button');shortcut.id='pwaEngineLevelShortcut';shortcut.type='button';shortcut.innerHTML=`<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="currentColor"><g transform="rotate(0 12 12)"><rect x="6" y="0" width="2" height="4" rx="0.65" fill="currentColor"/><rect x="11" y="0" width="2" height="4" rx="0.65" fill="currentColor"/><rect x="16" y="0" width="2" height="4" rx="0.65" fill="currentColor"/></g><g transform="rotate(90 12 12)"><rect x="6" y="0" width="2" height="4" rx="0.65" fill="currentColor"/><rect x="11" y="0" width="2" height="4" rx="0.65" fill="currentColor"/><rect x="16" y="0" width="2" height="4" rx="0.65" fill="currentColor"/></g><g transform="rotate(180 12 12)"><rect x="6" y="0" width="2" height="4" rx="0.65" fill="currentColor"/><rect x="11" y="0" width="2" height="4" rx="0.65" fill="currentColor"/><rect x="16" y="0" width="2" height="4" rx="0.65" fill="currentColor"/></g><g transform="rotate(270 12 12)"><rect x="6" y="0" width="2" height="4" rx="0.65" fill="currentColor"/><rect x="11" y="0" width="2" height="4" rx="0.65" fill="currentColor"/><rect x="16" y="0" width="2" height="4" rx="0.65" fill="currentColor"/></g><rect x="4" y="4" width="16" height="16" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="12" cy="9.1" r="2.85"/><path d="M10.5 11H13.5Q13.4 14 16.5 15.5V17H7.5V15.5Q10.6 14 10.5 11"/></svg><span class="pwa-engine-name" hidden></span>`;shortcut.addEventListener('click',()=>window.picoOpenCurrentEngineLevel());footer.append(shortcut);
      const nameNode=shortcut.querySelector('.pwa-engine-name'),leftGroup=footer.querySelector('.footer-board-status');
      const labels={en:'Engine Settings',de:'Engine-Einstellungen',nl:'Engine-instellingen',fr:'Réglages du moteur',es:'Ajustes del motor',it:'Impostazioni del motore'};
      let name='',language='en',layoutPending=false,refreshPending=false,catalog=null;
      function layout(){layoutPending=false;const f=footer.getBoundingClientRect(),r=group.getBoundingClientRect(),cs=getComputedStyle(footer);const innerLeft=f.left+parseFloat(cs.paddingLeft)+footer.clientLeft;const icon=parseFloat(getComputedStyle(shortcut).minWidth)||34;const maxLeft=Math.max(0,r.left-innerLeft-icon-8);const limit=Math.floor(maxLeft)+'px';if(leftGroup.style.maxWidth!==limit)leftGroup.style.maxWidth=limit;
        const l=leftGroup.getBoundingClientRect(),a=l.right,b=r.left,gap=b-a;const x=(a+b)/2-f.left-footer.clientLeft;shortcut.style.left=x+'px';nameNode.hidden=!name;const whole=shortcut.getBoundingClientRect().width;nameNode.hidden=!name||whole>gap-8;
      }
      function schedule(){if(!layoutPending){layoutPending=true;requestAnimationFrame(layout);}}
      async function refresh(){if(refreshPending)return;refreshPending=true;try{const rs=await fetch('/info?action=get_current_settings');if(!rs.ok)return;const t=await rs.json();if(!catalog){const rc=await fetch('/info?action=get_engines');if(!rc.ok)return;catalog=await rc.json()}const c=catalog;const entries=(c.engines||[]).filter(e=>e.file===t.engine_file);const entry=entries.find(e=>e.category===t.engine_category&&e.manufacturer===t.engine_manufacturer)||entries.find(e=>e.category===t.engine_category)||entries[0];name=String(entry?.name||t.engine_name||'');language=String(t.language||'en').split('-')[0];nameNode.textContent=name;const title=(labels[language]||labels.en)+(name?' — '+name:'');shortcut.title=title;shortcut.setAttribute('aria-label',title);schedule();}catch{}finally{refreshPending=false}}
      const ro=new ResizeObserver(schedule);for(const node of [footer,leftGroup,group,version])if(node)ro.observe(node);new MutationObserver(schedule).observe(group,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden','disabled','style']});new MutationObserver(schedule).observe(leftGroup,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['hidden']});
      if(parent!==window&&typeof parent.picoBrowserSubscribe==='function')parent.picoBrowserSubscribe(msg=>{if(['SystemInfo','Header','EngineReady','Engine'].includes(msg.event)){refresh();setTimeout(refresh,450);setTimeout(refresh,1100);}});
      const refreshTimer=setInterval(()=>{if(!document.hidden)refresh()},2000);window.addEventListener('pagehide',()=>clearInterval(refreshTimer),{once:true});refresh();schedule();
    }
    // Preserve original status and battery; open the original System > EBoard menu.
    const status=footer.querySelector('.footer-board-status');
    const byId=id=>document.getElementById(id);
    const openEboardMenu=()=>{
      const menu=byId('picoMenuBtn'),system=byId('ovl-system');if(!menu||!system)return;
      menu.click();system.click();
      // The category list is paged: follow "Next" until the original EBoard tile shows.
      for(let page=0;page<6;page++){
        const tiles=[...byId('ovl-sys-cat-grid').querySelectorAll('button')];
        const tile=tiles.find(b=>b.textContent.includes('🎲'));
        if(tile){tile.click();return;}
        const next=tiles.find(b=>/[►▶]/.test(b.textContent));
        if(!next)return;
        next.click();
      }
    };
    if(status){
      status.title='Electronic board settings';status.setAttribute('role','button');status.tabIndex=0;status.style.cursor='pointer';
      status.addEventListener('click',openEboardMenu);
      status.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();openEboardMenu();}});
    }
    // Browser/native: preserve the original System > EBoard navigation and styling.
    // Replace only this submenu's tiles with real supported transports. No INI action.
    const list=byId('ovl-sys-sub-content');
    if(list&&parent!==window&&typeof parent.picoBrowserNativeBoardInfo==='function'){
      const renderNativeBoardTiles=(force=false)=>{
        const grid=list.querySelector('.pico-sub-tile-grid');
        if(!grid||grid.dataset.nativeBoardGrid&&!force)return;
        // Exact original EBoard category has DGT and Certabo labels; unrelated grids are untouched.
        const labels=[...grid.children].map(b=>b.textContent.trim());
        if(!grid.dataset.nativeBoardGrid&&(!labels.includes('DGT')||!labels.includes('Certabo')))return;
        const info=parent.picoBrowserNativeBoardInfo();
        grid.dataset.nativeBoardGrid='1';
        const tiles=info.options.map(item=>{
          const tile=document.createElement('button');tile.type='button';
          tile.className='pico-sub-tile'+(info.current===item.mode?' selected':'');
          tile.dataset.nativeBoardMode=item.mode;
          tile.setAttribute('aria-pressed',String(info.current===item.mode));
          const label=document.createElement('span');label.className='pico-sub-tile-label';label.textContent=item.label;tile.appendChild(label);
          if(item.sub){const sub=document.createElement('span');sub.className='pico-sub-tile-sub';sub.textContent=item.sub;tile.appendChild(sub)}
          if(item.disabled){tile.disabled=true;tile.style.opacity='0.45';}
          else tile.addEventListener('click',async()=>{await parent.picoBrowserNativeBoardSelect(item.mode);if(grid.isConnected)renderNativeBoardTiles(true);});
          return tile;
        });
        while(tiles.length<9){const tile=document.createElement('button');tile.className='pico-sub-tile pico-empty-tile';tile.setAttribute('aria-hidden','true');tile.tabIndex=-1;tiles.push(tile);}
        grid.replaceChildren(...tiles);
      };
      new MutationObserver(()=>renderNativeBoardTiles()).observe(list,{childList:true,subtree:true});
      renderNativeBoardTiles();
    }
  }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded',()=>setTimeout(install,0),{once:true});
  else setTimeout(install,0);
})();

// The operating system's native upload page is not available in a PWA.
// Reuse the actual original game menu action as a local file-picker gesture.
document.addEventListener('click',event=>{
 const button=event.target.closest?.('#ovl-game-tile-grid button[data-pico-menu-value="upload-pgn"]');if(!button||button.disabled)return;
 event.preventDefault();event.stopImmediatePropagation();
 const picker=document.createElement('input');picker.type='file';picker.accept='.pgn,application/x-chess-pgn,text/plain';picker.hidden=true;document.body.appendChild(picker);
 picker.addEventListener('cancel',()=>picker.remove(),{once:true});
 picker.addEventListener('change',async()=>{try{const file=picker.files[0];if(!file)return;if(file.size>2*1024*1024)throw Error('PGN exceeds the preview limit');await parent.picoBrowserImportPgn(await file.text());}catch(e){alert(String(e?.message||e))}finally{picker.remove()}},{once:true});
 picker.click();
},true);
