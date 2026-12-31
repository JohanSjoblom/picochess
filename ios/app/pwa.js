(() => {
 if(!window.isSecureContext||!('serviceWorker' in navigator)){
  const s=document.querySelector('#offlineStatus');if(s)s.textContent='Offline installation not available in this browser.';return;
 }
 const protocol=window.PICO_CONFIG?.serviceWorkerMessagePrefix||'PICO_PWA';
 const sw=navigator.serviceWorker;let hadController=!!sw.controller;
 const BUILD=document.querySelector('meta[name="pico-ios-build"]')?.content||'unknown';
 sw.addEventListener('message',e=>{if(e.data?.type===protocol+'_CLIENT_VERSION_REQUEST'&&e.ports?.[0])e.ports[0].postMessage({version:BUILD,busy:!!window.picoBrowserUpdateBusy?.()});});
 async function requestSafePrune(){if(!window.picoBrowserUpdateBusy?.()&&(await activeVersion())===BUILD)try{sw.controller?.postMessage({type:protocol+'_PRUNE_OLD_CACHE'})}catch{}}
 let last=0,running=false,serverVersion=null,ready=false,notice=null,dismissed=false;
 function show(){if(dismissed&&!ready)return;
  if(!notice){
   notice=document.createElement('div');notice.id='pwaUpdate';notice.style.cssText='position:fixed;bottom:max(14px,env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);z-index:200;display:flex;flex-wrap:wrap;gap:8px;align-items:center;width:max-content;max-width:calc(100vw - 24px);background:#142633;color:white;padding:12px;border-radius:12px;box-shadow:0 6px 24px #0005;font:15px system-ui;';
   const text=document.createElement('span');text.id='pwaUpdateText';text.setAttribute('role','status');
   const now=document.createElement('button');now.id='pwaReload';now.textContent='Reload';now.onclick=()=>{if(!ready||window.picoBrowserUpdateBusy?.())return;if(document.body.classList.contains('started')&&!confirm('Reload now? Save your current game to a slot first if you want to keep it.'))return;location.replace('./?updated='+encodeURIComponent(serverVersion||BUILD)+'&t='+Date.now())};
   const later=document.createElement('button');later.textContent='Later';later.onclick=()=>{dismissed=true;notice.remove();notice=null;};
   const repair=document.createElement('a');repair.href='./latest.html';repair.textContent='Update help';repair.style.cssText='color:#b4d7ff;text-decoration:underline';
   for(const b of [now,later])b.style.cssText='min-height:44px;padding:8px 12px;border:1px solid #899baa;border-radius:8px;font:inherit;';
   notice.append(text,now,later,repair);document.body.append(notice);
  }
  notice.querySelector('#pwaUpdateText').textContent=ready?'A new PicoChess version'+(serverVersion?' ('+serverVersion+')':'')+' is ready.':'PicoChess '+(serverVersion||'update')+' is being prepared. Please wait…';
  const busy=window.picoBrowserUpdateBusy?.();notice.querySelector('#pwaReload').disabled=!ready||!!busy;if(busy)notice.querySelector('#pwaUpdateText').textContent='Finish importing engine packs before reloading.';
 }
 sw.addEventListener('controllerchange',()=>{if(hadController){ready=true;dismissed=false;show()}hadController=!!sw.controller;});
 async function activeVersion(){
  const controller=sw.controller;if(!controller)return null;return new Promise(resolve=>{const channel=new MessageChannel(),timer=setTimeout(()=>{channel.port1.close();resolve(null)},700);channel.port1.onmessage=e=>{clearTimeout(timer);channel.port1.close();resolve(e.data?.version||null)};try{controller.postMessage({type:protocol+'_VERSION_REQUEST'},[channel.port2])}catch{clearTimeout(timer);channel.port1.close();resolve(null)}})
 }
 async function check(){
  if(document.hidden||running||Date.now()-last<5000)return;
  last=Date.now();running=true;try{
   // Read the live no-store marker before starting potentially lengthy asset installation.
   const response=await fetch('./version.json',{cache:'no-store'});if(response.ok){const v=await response.json();if(v.version!==BUILD){serverVersion=v.version;show()}else if(notice&&!ready){notice.remove();notice=null;serverVersion=null;}}
   const registration=await sw.register('./sw.js',{updateViaCache:'none'});await registration.update();
   if(serverVersion&&serverVersion!==BUILD&&(await activeVersion())===serverVersion){ready=true;dismissed=false;show()}
   else requestSafePrune();
  }catch{}finally{running=false}
 }
 sw.register('./sw.js',{updateViaCache:'none'}).then(()=>sw.ready).then(()=>{const s=document.querySelector('#offlineStatus');if(s)s.textContent='Application assets cached on this device. Private ROMs, books and historical engines are imported separately.';requestSafePrune()}).catch(e=>{const s=document.querySelector('#offlineStatus');if(s)s.textContent='Application cache unavailable: '+e.message});
 for(const event of ['pageshow','focus','online'])addEventListener(event,check);
 document.addEventListener('visibilitychange',check);setInterval(check,60000);setInterval(()=>{if(notice)show()},1000);check();
})();
