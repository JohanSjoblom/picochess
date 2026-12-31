/* Trusted, static provider adapter registry. Catalogues only select a registered
 * versioned contract; never import a script/URL supplied by engine metadata. */
const PicoViewerRegistry=(()=>{
 const factories=new Map(),workers=new Map(),hostServices=new Map();let sealed=false;
 function register(protocol,descriptor){
  if(sealed||!/^pico-[a-z0-9-]+-v[1-9][0-9]*$/.test(protocol)||factories.has(protocol)||!descriptor||typeof descriptor.create!=='function')throw Error('Invalid viewer registration');
  factories.set(protocol,Object.freeze({...descriptor}));
 }
 function registerWorker(protocol,factory){if(sealed||!/^pico-[a-z0-9-]+-v[1-9][0-9]*$/.test(protocol)||workers.has(protocol)||typeof factory!=="function")throw Error("Invalid engine worker registration");workers.set(protocol,factory);}
 function registerHostService(protocol,factory){if(sealed||!/^pico-[a-z0-9-]+-v[1-9][0-9]*$/.test(protocol)||hostServices.has(protocol)||typeof factory!=="function")throw Error("Invalid host service registration");hostServices.set(protocol,factory);}
 function createHostServices(context){return Array.from(hostServices.values(),f=>f(context));}
 function resolveWorker(entry){const protocol=entry?.workerProtocol;return typeof protocol==="string"?workers.get(protocol)||null:null;}
 function resolve(entry){const protocol=entry?.viewerProtocol;return typeof protocol==='string'?factories.get(protocol)||null:null;}
 function routeLine(adapter,view,entry,line,forward,guard){
  if(!adapter?.line||!view)return false;
  const uci=line.trim(),best=/^bestmove(?: |$)/.test(uci);
  const budget=Number(guard?.deadlineMs),canDefer=best&&view.artworkEnabled===true&&adapter.presentationOrder===true&&Array.isArray(entry?.viewerCapabilities)&&entry.viewerCapabilities.length===1&&entry.viewerCapabilities[0]==="presentation-order-v1"&&typeof guard?.isCurrent==="function"&&typeof guard?.verify==="function"&&Number.isFinite(budget)&&budget>0;
  let sent=false,requested=false,verified=false,releaseTimer=null;
  const cancel=()=>{try{adapter.cancelHold?.(view);}catch{}};
  const emit=()=>{if(sent)return;sent=true;clearTimeout(releaseTimer);if(guard?.isCurrent())forward(line);};
  const once=text=>{if(!canDefer||text!==line||sent)return;requested=true;if(verified)emit();};
  let consumed=false;
  try{consumed=adapter.line(view,line,once)===true;}catch{if(best)cancel();return false;}
  if(best){
   if(!canDefer||!consumed){if(consumed)cancel();return false;}
   // Host owns a separate hard deadline, not the renderer's timer. A valid
   // but unresponsive or throwing renderer cannot stall the UCI engine.
   releaseTimer=setTimeout(()=>{cancel();emit();},Math.max(1,Math.min(35000,budget)));
   let timeout;const bound=new Promise(ok=>{timeout=setTimeout(()=>ok(false),Math.min(350,budget))});
   Promise.race([Promise.resolve().then(()=>guard.verify()).catch(()=>false),bound]).then(valid=>{
    clearTimeout(timeout);
    if(sent)return;
    if(!guard.isCurrent()){cancel();emit();return;}
    if(!valid){cancel();emit();return;}
    verified=true;if(requested)emit();
   }).catch(()=>{cancel();emit();});
   return true;
  }
  return consumed&&Array.isArray(adapter.telemetryPrefixes)&&adapter.telemetryPrefixes.some(p=>uci.startsWith(p));
 }
 return Object.freeze({register,resolve,registerWorker,resolveWorker,registerHostService,createHostServices,routeLine,seal:()=>{sealed=true;}});
})();
