'use strict';
/* Same-origin, loopback-only DOS page owned by the original Android WebView.
 * It remains mounted while artwork is hidden; the opponent never runs twice. */
(()=>{
 if(window.picoAndroidDOS)return;
 const frame=document.createElement('iframe');frame.id='picoAndroidDosFrame';frame.title='Private original DOS';
 frame.src='/android/dos/ui/index.html';frame.style.cssText='position:fixed;inset:0;width:100%;height:100%;border:0;background:#111;z-index:9999;transform:translateX(-120vw);pointer-events:none;';
 document.body.append(frame);
 let shown=false,paused=false,state={available:false,ready:false,active:false};
 function show(v=true){shown=!!v;frame.style.transform=shown?'none':'translateX(-120vw)';frame.style.pointerEvents=shown?'auto':'none';frame.contentWindow?.postMessage({type:'PicoAndroidDosVisible',visible:shown},location.origin);}
 frame.onload=()=>{show(shown);frame.contentWindow?.postMessage({type:'PicoAndroidDosPaused',paused},location.origin)};
 // Private game import belongs inside the existing Engine > Add/manage list;
 // never add an extra status badge or a new main-screen control.
 const list=document.getElementById('ovl-engine-list');
 function syncImport(){
  const query=document.getElementById('pico-oex-query');if(!query||!list?.contains(query))return;
  let b=document.getElementById('picoAndroidDosImport');
  if(!b){b=document.createElement('button');b.type='button';b.id='picoAndroidDosImport';b.className='pico-picker-item';
   b.textContent=(document.documentElement.lang||'').toLowerCase().startsWith('de')?'Originale DOS-Spiele importieren':'Import original DOS games';
   b.onclick=()=>{if(!state.active)show(true)};query.after(b)}
  b.disabled=!!state.active;
 }
 if(list)new MutationObserver(syncImport).observe(list,{childList:true});
 syncImport();
 window.picoAndroidDOS={show,setPaused:v=>{paused=!!v;frame.contentWindow?.postMessage({type:'PicoAndroidDosPaused',paused},location.origin)},hide:()=>show(false),available:()=>!!state.available,active:()=>!!state.active,ready:()=>!!state.ready,report:()=>({...state,shown}),refreshImport:()=>frame.contentWindow?.postMessage({type:'PicoAndroidDosRefresh'},location.origin)};
 window.addEventListener('message',e=>{
  if(e.origin!==location.origin||e.source!==frame.contentWindow)return;
  if(e.data?.type==='PicoAndroidDosClose'){show(false);return;}
  if(e.data?.type!=='PicoAndroidDosState')return;
  state=e.data;syncImport();
  if(state.available){window.picoAndroidArtworkAvailable=true;window.picoSetArtworkAvailable?.(true);}
 });
})();
