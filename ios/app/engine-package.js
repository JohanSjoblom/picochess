'use strict';
// Generic host side of engine packages. It knows no engine: a catalogue entry names
// the package view ("view") and, if the engine is a page, "engineFrame".
const PicoPackages=(()=>{
 const byWindow=new Map();
 function create({entry,channel,worker,canMove,log,modeChanged}){
  if(!/^(?:[A-Za-z0-9_-]+\/)+[A-Za-z0-9_.-]+\.html$/.test(entry.view||'')||entry.view.includes('..'))throw Error('Invalid engine package view');
  const frame=document.createElement('iframe');frame.title=entry.name+' — engine artwork';frame.className='packageView';frame.style.cssText='display:none;width:100%;height:100%;border:0';
  let impl=null,wantShown=false,enabled=false,queue=[],disposed=false;
  const proxy={channel,frame,usesAppAudio:entry.viewUsesAppAudio===true,ownsGestures:entry.engineInView===true,dockBack:entry.viewDockBack===true,metrics:{viewReady:entry.engineInView!==true,viewCycle:false},
   get artworkEnabled(){return impl?!!impl.artworkEnabled:enabled;},
   set artworkEnabled(v){enabled=!!v;if(impl)impl.artworkEnabled=enabled;},
   show(v){wantShown=!!v;frame.style.display=v?'block':'none';if(v)document.getElementById('artworkPanel').hidden=false;else document.getElementById('artworkPanel').hidden=true;impl?.show(v);},
   command(line,record){const options={...record?.artworkOptions};if(impl)impl.command?.(line,{artworkOptions:options,post:m=>worker.postMessage(m),id:entry.id,key:privateKey()});else queue.push([line,options]);},
   // The package may take a line (engine telemetry meant for its view).
   line(text){
    if(!impl?.line)return false;
    try{return impl.line(text)===true;}catch(e){log(entry.name+' artwork: '+e.message);return false;}
   },
   syncSound(){impl?.syncSound?.();},
   release(){impl?.release?.();frame.style.display='none';},
   dispose(){disposed=true;try{impl?.dispose();}catch{}byWindow.delete(frame.contentWindow);if(samplesOwner===proxy){samples.stop();samplesOwner=null;}frame.remove();}
  };
  const api={entry:JSON.parse(JSON.stringify(entry)),channel,canMove,log,
   modeChanged(){modeChanged?.();},
   isActive:()=>!disposed&&wantShown&&!document.hidden&&currentArtwork()===proxy,
   isMuted:()=>localAudioMuted(),preferNative:()=>window.picoBrowserPreferNative?.(),audioDevice:()=>window.picoBrowserAudioDevice?.(),
   snapshot:(...a)=>window.picoBrowserSnapshot(...a),request:(...a)=>window.picoBrowserRequest(...a),
   privateKey:()=>privateKey(),post:m=>worker.postMessage(m),engine:worker,
   previewManifest:()=>previewManifest(),obtainAsset:(...a)=>obtainAsset(...a),media:(g,n)=>PrivateMedia.bytes(g,n,privateKey()),mediaMime:(g,n,b)=>PrivateMedia.mime(g,n,b),
   samples:packageSamples,storedAsset:(...a)=>storedAsset(...a),engineReady:impl=>worker.attach(impl),
   metrics(m,failed){proxy.metrics={viewReady:!!m.viewReady,viewCycle:false};if(failed&&wantShown)artwork(false);if(currentArtwork()===proxy)document.getElementById('artToggle').disabled=!m.viewReady;},close:()=>artwork(false),error:m=>notifyError(m),
   ready(adapter){impl=adapter;if(entry.viewToggleInitial!==true&&!entry.engineInView)impl.artworkEnabled=enabled;for(const [line,options] of queue.splice(0))impl.command?.(line,{artworkOptions:options,post:m=>worker.postMessage(m),id:entry.id,key:privateKey()});if(wantShown)impl.show(true);}
  };
  frame.addEventListener('load',()=>{if(!disposed&&!impl)log(entry.name+': engine package view did not register');});
  if(entry.viewSamples===true)samplesOwner=proxy;
  document.getElementById('artHost').append(frame);byWindow.set(frame.contentWindow,api);
  frame.src='./'+entry.view;
  return proxy;
 }

 // A package may replace the engine worker by a hidden page with the same interface.
 function viewEngine(onClose=()=>{}){
  let pending=[],closed=false;
  const engine={impl:null,onmessage:null,onerror:null,onmessageerror:null,postMessage(m){if(closed)return;if(this.impl)this.impl.postMessage(m);else pending.push(m);},terminate(){closed=true;pending=[];try{this.impl?.terminate();}catch{}onClose();},
   attach(impl){if(closed){impl.terminate();return;}impl.onmessage=m=>engine.onmessage?.(m);impl.onerror=x=>engine.onerror?.(x);engine.impl=impl;for(const m of pending.splice(0))impl.postMessage(m);}};
  return engine;
 }
 function frameEngine(entry){
  if(!/^(?:[A-Za-z0-9_-]+\/)+[A-Za-z0-9_.-]+\.html$/.test(entry.engineFrame)||entry.engineFrame.includes('..'))throw Error('Invalid engine package page');
  const frame=document.createElement('iframe');frame.setAttribute('aria-hidden','true');frame.style.cssText='position:fixed;left:-10000px;top:-10000px;width:1px;height:1px;opacity:0;pointer-events:none;border:0';
  const engine=viewEngine(()=>{engines.delete(frame.contentWindow);frame.remove();});
  document.body.append(frame);engines.set(frame.contentWindow,{entry:JSON.parse(JSON.stringify(entry)),log,privateKey:()=>privateKey(),previewManifest:()=>previewManifest(),obtainAsset:(...a)=>obtainAsset(...a),ready:impl=>engine.attach(impl)});
  frame.src='./'+entry.engineFrame;return engine;
 }
 // Generic native sample player for package sounds; it must be primed inside a real gesture.
 let samplesOwner=null;
 const samples=new PicoNativeSampleAudio({isAllowed:()=>!!samplesOwner?.artworkEnabled&&window.picoBrowserPreferNative?.()===true&&visible&&!localAudioMuted()});
 function prime(){
  if(!samplesOwner?.artworkEnabled||!window.picoBrowserPreferNative?.())return;
  const count=2646,b=new ArrayBuffer(44+count*2),d=new DataView(b);
  for(const [i,t] of [[0,'RIFF'],[8,'WAVE'],[12,'fmt '],[36,'data']])for(let j=0;j<t.length;j++)d.setUint8(i+j,t.charCodeAt(j));
  d.setUint32(4,b.byteLength-8,true);d.setUint32(16,16,true);d.setUint16(20,1,true);d.setUint16(22,1,true);d.setUint32(24,22050,true);d.setUint32(28,44100,true);d.setUint16(32,2,true);d.setUint16(34,16,true);d.setUint32(40,count*2,true);
  samples.prime('data:audio/wav;base64,'+btoa(String.fromCharCode(...new Uint8Array(b))));
 }
 const packageSamples={prime:()=>{if(navigator.userActivation?.isActive===true)prime();},play:(...a)=>samples.play(...a),stop:()=>samples.stop(),save:(...a)=>samples.save(...a),report:()=>samples.report()};
 const engines=new Map();
 return Object.freeze({create,frameEngine,viewEngine,connect:win=>byWindow.get(win)||null,connectEngine:win=>engines.get(win)||null,audioService:{prime,stop:()=>samples.stop()}});
})();
window.PicoPackages=PicoPackages;
