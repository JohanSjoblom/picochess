PicoViewerRegistry.register("pico-terminal-view-v1",{
 create:c=>new PicoPionierArtwork(c.channel,c.log,c.canMove),
 line:(a,l)=>{a.line(l);return false;},command:(a,l)=>a.command(l)
});
PicoViewerRegistry.register("pico-mainframe-view-v1",{create:c=>new PicoCrayArtwork(c.channel,c.log,c.canMove)});
PicoViewerRegistry.register("pico-animated-scene-v1",{create:c=>new PicoBattleArtwork(c.channel,c.log,c.canMove),nativeAudio:true});

// Legacy animated-scene compatibility and mobile audio facade, installed by this trusted package only.
PicoViewerRegistry.registerHostService("pico-animated-scene-audio-v1",({getView,isMuted,preferNative,key,log,notifyError})=>{
 const allowed=()=>!!getView()?.nativeAudioCapability&&getView()?.artworkEnabled===true&&preferNative();
 const nativeBattleAudio=new PicoNativeBattleAudio({isAllowed:()=>allowed()&&!!getView()?.shown&&!isMuted()});
function primeBattleAudio(){
 // 120 ms of silent signed PCM, separate from Christiana's original one-sample
 // warm-up. Real gesture only; no physical volume change or audible sample.
 const count=2646,b=new ArrayBuffer(44+count*2),d=new DataView(b);
 for(const [i,t] of [[0,'RIFF'],[8,'WAVE'],[12,'fmt '],[36,'data']])for(let j=0;j<t.length;j++)d.setUint8(i+j,t.charCodeAt(j));
 d.setUint32(4,b.byteLength-8,true);d.setUint32(16,16,true);d.setUint16(20,1,true);d.setUint16(22,1,true);d.setUint32(24,22050,true);d.setUint32(28,44100,true);d.setUint16(32,2,true);d.setUint16(34,16,true);d.setUint32(40,count*2,true);
 nativeBattleAudio.prime('data:audio/wav;base64,'+btoa(String.fromCharCode(...new Uint8Array(b))));
}
window.picoBrowserPrimeBattleNative=()=>{if(allowed()&&navigator.userActivation?.isActive===true)primeBattleAudio();};

window.picoBattleSoundEnabled=()=>!!getView()?.shown&&!isMuted();
window.picoBattleNativePlay=(name,opts,gain,fallback)=>preferNative()?nativeBattleAudio.play(name,opts,gain,fallback):0;
window.picoBattleNativeStop=()=>nativeBattleAudio.stop();
window.picoBattleNativeReport=()=>nativeBattleAudio.report();
window.picoBattleFetchSample=async name=>{
 const bytes=await PrivateMedia.bytes('battle',name,key());
 if(preferNative())nativeBattleAudio.save(name,bytes);
 return new Response(bytes,{headers:{'Content-Type':PrivateMedia.mime('battle',name)}});
};
window.picoBattleViewerReady=win=>getView()?.viewerReady(win);
window.picoBattleMove=uci=>getView()?.move(uci).catch(e=>notifyError(e.message));
window.picoBattleReport=(where,message)=>log('Battle artwork '+where+': '+message);
window.picoBattleArtworkReport=()=>getView()&&({shown:getView().shown,ready:getView().ready,last:getView().last,scene:getView().frame?.contentWindow?.battlechess?.state(),render:getView().frame?.contentWindow?.battlechess?.info(),audio:getView().frame?.contentWindow?.picoBattleAudioReport?.()});
 return {prime:()=>{if(allowed())primeBattleAudio();},stop:()=>nativeBattleAudio.stop()};
});
