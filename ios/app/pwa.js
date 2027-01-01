(() => {
 if(!window.isSecureContext||!('serviceWorker' in navigator)){
  const s=document.querySelector('#offlineStatus');if(s)s.textContent='Offline installation not available in this browser.';return;
 }
 const protocol=window.PICO_CONFIG?.serviceWorkerMessagePrefix||'PICO_PWA';
 const sw=navigator.serviceWorker;
 const BUILD=document.querySelector('meta[name="pico-ios-build"]')?.content||'unknown';
 let hadController=!!sw.controller,activationReady=false,activationIntent=false;
 let last=0,running=false,serverVersion=null,ready=false,notice=null,dismissed=false,registration=null,registerTask=null,updateTask=null,preparationFailed=false;
 const status=()=>document.querySelector('#offlineStatus');
 const localStatus=()=>{const s=status();if(s)s.textContent=sw.controller?'Application assets cached on this device. Private ROMs, books and historical engines are imported separately.':preparationFailed?'Offline application cache preparation failed. Reconnect to the Home Server; preparation will retry.':'Preparing the offline application cache…';};
 const markFailure=()=>{if(!ready){preparationFailed=true;if(sw.controller)show();else localStatus();}};
 function send(worker,type,extra={},ms=1600){
  if(!worker)return Promise.resolve(null);
  return new Promise(resolve=>{const channel=new MessageChannel(),timer=setTimeout(()=>{channel.port1.close();resolve(null)},ms);channel.port1.onmessage=e=>{clearTimeout(timer);channel.port1.close();resolve(e.data||null);};try{worker.postMessage({type:protocol+type,...extra},[channel.port2]);}catch{clearTimeout(timer);channel.port1.close();resolve(null);}});
 }
 sw.addEventListener('message',e=>{if(e.data?.type===protocol+'_CLIENT_VERSION_REQUEST'&&e.ports?.[0])e.ports[0].postMessage({version:BUILD,busy:!!window.picoBrowserUpdateBusy?.(),activationReady:activationReady&&!document.body.classList.contains('started')});});
 async function activeVersion(){return (await send(sw.controller,'_VERSION_REQUEST',{},1000))?.version||null;}
 async function requestSafePrune(){if(!window.picoBrowserUpdateBusy?.()&&(await activeVersion())===BUILD)try{sw.controller?.postMessage({type:protocol+'_PRUNE_OLD_CACHE'})}catch{}}
 function launch(){location.replace('./?updated='+encodeURIComponent(serverVersion||BUILD)+'&t='+Date.now());}
 async function activate(){
  if(!ready||window.picoBrowserUpdateBusy?.()||activationIntent)return;
  // Never claim a running game or import. The old worker continues to serve
  // its exact assets while this version is waiting. The user can save and
  // close/reopen, or activate directly from an idle start screen.
  if(registration?.waiting){
   if(document.body.classList.contains('started')){notice.querySelector('#pwaUpdateText').textContent='Update prepared. Save your current game, then close all PicoChess windows and reopen.';return;}
   activationIntent=true;activationReady=true;window.picoBrowserSetUpdateLock?.(true);
   let accepted=false;
   try{
    const active=await send(sw.controller,'_VERSION_REQUEST',{},1000);
    const reply=await send(registration.waiting,'_ACTIVATE_IDLE',{from:BUILD,fromCache:active?.cache},4000);
    if(reply?.ok){accepted=true;setTimeout(async()=>{if(!activationIntent)return;const current=await activeVersion();if(current&&current!==BUILD){launch();return;}activationIntent=false;activationReady=false;window.picoBrowserSetUpdateLock?.(false);if(notice)notice.querySelector('#pwaUpdateText').textContent='Update prepared. Close PicoChess and reopen.';},6000);return;}
    notice.querySelector('#pwaUpdateText').textContent=reply?.reason||'Update prepared. Close PicoChess and reopen.';
   }finally{if(!accepted){activationIntent=false;activationReady=false;window.picoBrowserSetUpdateLock?.(false);}}
   return;
  }
  if((await activeVersion())!==BUILD){
   if(document.body.classList.contains('started')&&!confirm('Reload now? Save your current game first.'))return;
   launch();
  }else if(notice){notice.querySelector('#pwaUpdateText').textContent='Update prepared. Close PicoChess and reopen.';}
 }
 function show(){
  if(dismissed||!serverVersion||serverVersion===BUILD&&!ready)return;
  if(!notice){
   notice=document.createElement('div');notice.id='pwaUpdate';notice.style.cssText='position:fixed;bottom:max(14px,env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);z-index:200;display:flex;flex-wrap:wrap;gap:8px;align-items:center;width:max-content;max-width:calc(100vw - 24px);background:#142633;color:white;padding:12px;border-radius:12px;box-shadow:0 6px 24px #0005;font:15px system-ui;';
   const text=document.createElement('span');text.id='pwaUpdateText';text.setAttribute('role','status');
   const now=document.createElement('button');now.id='pwaReload';now.textContent='Reload';now.onclick=()=>activate().catch(()=>{notice.querySelector('#pwaUpdateText').textContent='Update prepared. Close PicoChess and reopen.'});
   const later=document.createElement('button');later.textContent='Later';later.onclick=()=>{dismissed=true;notice.remove();notice=null;};
   const repair=document.createElement('a');repair.href='./latest.html';repair.textContent='Update help';repair.style.cssText='color:#b4d7ff;text-decoration:underline';
   for(const b of [now,later])b.style.cssText='min-height:44px;padding:8px 12px;border:1px solid #899baa;border-radius:8px;font:inherit;';
   notice.append(text,now,later,repair);document.body.append(notice);
  }
  const busy=window.picoBrowserUpdateBusy?.(),game=document.body.classList.contains('started');
  notice.querySelector('#pwaReload').disabled=!ready||!!busy||activationIntent;
  notice.querySelector('#pwaReload').textContent=game&&registration?.waiting?'Update help':'Reload';
  notice.querySelector('#pwaUpdateText').textContent=preparationFailed&&!ready?'Update preparation failed. Current application and downloaded engines remain available. Reconnect to the Home Server; the update will retry.':busy?'Finish importing or starting PicoChess before reloading.':ready?(game&&registration?.waiting?'PicoChess '+serverVersion+' is prepared. Save your current game and close/reopen to update.':'PicoChess '+serverVersion+' is ready.'):'PicoChess '+serverVersion+' is being prepared. Please wait…';
 }
 sw.addEventListener('controllerchange',async()=>{
  if(activationIntent){launch();return;}
  if(hadController&&(await activeVersion())!==BUILD){ready=true;dismissed=false;if(!serverVersion)serverVersion=await activeVersion();show();}
  hadController=!!sw.controller;if(hadController)preparationFailed=false;localStatus();
 });
 async function liveVersion(){
  const controller=new AbortController();let timer;
  try{return await Promise.race([fetch('./version.json',{cache:'no-store',signal:controller.signal}).then(async r=>r.ok?(await r.json()).version:null),new Promise(resolve=>{timer=setTimeout(()=>{controller.abort();resolve(null)},2500)})]);}
  catch{return null}finally{clearTimeout(timer)}
 }
 function observe(r){registration=r;const received=()=>{if(r.waiting){preparationFailed=false;ready=true;dismissed=false;show();}};const watch=w=>{if(!w)return;preparationFailed=false;if(!sw.controller)localStatus();const changed=()=>{if(w.state==='installed')received();else if(w.state==='redundant')markFailure();};w.addEventListener('statechange',changed);changed();};if(!r.__picoWatched){r.__picoWatched=true;r.addEventListener('updatefound',()=>watch(r.installing));watch(r.installing);}if(!sw.controller&&!r.installing&&!r.waiting&&!r.active)markFailure();received();return r;}
 function register(){if(!registerTask)registerTask=sw.register('./sw.js',{updateViaCache:'none'}).then(observe).finally(()=>{registerTask=null;});return registerTask;}
 function requestUpdate(r){if(!updateTask)updateTask=r.update().catch(()=>{if(!sw.controller||(serverVersion&&serverVersion!==BUILD&&!ready))markFailure();}).finally(()=>{updateTask=null;});return updateTask;}
 async function check(){
  if(document.hidden||running||Date.now()-last<5000)return;
  last=Date.now();running=true;try{
   const v=await liveVersion();if(!v){if(sw.controller){localStatus();const s=status();if(s)s.textContent+=' Home Server is currently unreachable; cached application remains available.';}return;}
   if(v!==BUILD){if(v!==serverVersion){serverVersion=v;dismissed=false;ready=false;preparationFailed=false;}show();}
   if(registration&&!sw.controller&&!registration.installing&&!registration.waiting&&!registration.active)registration=null;
   const r=registration||await Promise.race([register(),new Promise(resolve=>setTimeout(()=>resolve(null),5000))]);if(!r)return;
   if(sw.controller||!r.installing)requestUpdate(r);
   if(r.waiting){ready=true;show();}
   else if(v!==BUILD&&(await activeVersion())===v){ready=true;show();}
   else requestSafePrune();
  }catch{if(sw.controller)localStatus();else markFailure();}finally{running=false}
 }
 localStatus();
 register().then(()=>sw.ready).then(()=>{localStatus();requestSafePrune()}).catch(e=>{if(sw.controller)localStatus();else markFailure();});
 for(const event of ['pageshow','focus','online'])addEventListener(event,check);
 document.addEventListener('visibilitychange',check);setInterval(check,60000);setInterval(()=>{if(notice&&!activationIntent)show()},1000);check();
})();
