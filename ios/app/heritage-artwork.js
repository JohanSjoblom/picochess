'use strict';
// A display-only, event-driven projection of the original PicoChess core.
// Never launches workers, analysis, engines, polling timers or independent game state.
class PicoHeritageArtwork{
 constructor(channel,entry,canInput,isCurrent,onUnavailable=()=>{}){
  this.channel=channel;this.entry=entry;this.canInput=canInput;this.isCurrent=isCurrent;this.onUnavailable=onUnavailable;
  this.shown=false;this.artworkEnabled=true;this.metrics={viewReady:true,viewCycle:false};
  this.ready=false;this.busy=false;this.dirty=false;this.inflight=false;this.disposed=false;
 }
 show(value){
  this.shown=!!value;const panel=document.getElementById('artworkPanel');panel.hidden=!this.shown;
  if(this.shown&&!this.frame){
   const f=document.createElement('iframe');f.title=this.entry.name+' — historical information';f.id='heritageArtwork';
   f.sandbox='allow-scripts allow-same-origin';f.style.cssText='display:block;width:100%;height:100%;border:0';
   this.session=crypto.randomUUID?.()||String(this.channel)+'-'+Date.now()+'-'+Math.random();this.ready=false;
   this.frame=f;
   f.addEventListener('load',()=>{
    if(!this.active(f))return;
    clearTimeout(this.loadWatchdog);this.loadWatchdog=0;let api;try{api=f.contentWindow?.PicoHeritageGallery;}catch{}if(!api?.update){this.unavailable(f);return;}
    api.bindTrustedMoveHandler?.(req=>this.submitMove(f,req));
    this.ready=true;this.requestRefresh();
   });
   f.addEventListener('error',()=>this.unavailable(f));
   this.loadWatchdog=setTimeout(()=>{if(!this.ready)this.unavailable(f);},10000);
   f.src='./heritage-artwork/index.html?card='+encodeURIComponent(this.entry.heritageCard)+'&lang='+encodeURIComponent(window.picoHeritageLanguage||'en')+(this.entry.personalityMethod?'&method='+(this.entry.personalityMethod.startsWith('Hybrid')?'hybrid':'maia4all'):'');
   document.getElementById('artHost').append(f);
  }else if(!this.shown&&this.frame){
   this.ready=false;clearTimeout(this.loadWatchdog);this.loadWatchdog=0;this.frame.remove();this.frame=null;
   if(this.scheduled)cancelAnimationFrame(this.scheduled);this.scheduled=0;
  }
  if(this.shown)this.requestRefresh();
 }
 active(f=this.frame){return !!f&&this.shown&&!this.disposed&&this.frame===f&&this.isCurrent();}
 unavailable(f){if(!this.active(f))return;clearTimeout(this.loadWatchdog);this.loadWatchdog=0;this.onUnavailable();}
 noBoard(s){return this.canInput()&&s.online==null&&s.virtual_board?.configured===false;}
 allowMove(s){return this.noBoard(s)&&s.artwork_move_allowed===true&&!s.pending_move&&!s.pending_fen&&Array.isArray(s.legal_moves)&&s.legal_moves.length>0;}
 onEvent(e){
  if(e&&['Fen','Game','Clock','SystemInfo','Clear','Header','Status','Light'].includes(e.event))this.requestRefresh();
 }
 requestRefresh(){
  if(!this.active()||!this.ready)return;
  this.dirty=true;if(this.inflight||this.scheduled)return;
  this.scheduled=requestAnimationFrame(()=>{this.scheduled=0;this.refresh();});
 }
 clockText(s){
  if(!s.clock)return '';
  const time=v=>{const n=Math.max(0,Math.floor(Number(v)||0));return Math.floor(n/60)+':'+String(n%60).padStart(2,'0');};
  const de=s.language==='de';return (de?'Weiß ':'White ')+time(s.clock.whiteSeconds)+' / '+(de?'Schwarz ':'Black ')+time(s.clock.blackSeconds);
 }
 async refresh(){
  if(!this.active()||!this.ready||this.inflight)return;
  this.inflight=true;this.dirty=false;const f=this.frame,session=this.session;
  try{
   const s=await window.picoBrowserSnapshot();
   if(!this.active(f)||session!==this.session||typeof s.fen!=='string')return;
   if(s.accepts_move===true)this.orientation=s.fen.split(' ')[1]==='b'?'black':'white';
   if(this.lastSubmitted&&(this.lastSubmitted.fen!==s.fen||this.lastSubmitted.generation!==s.game_generation))this.lastSubmitted=null;
   const noBoard=this.noBoard(s),allowed=this.allowMove(s)&&!this.busy&&!this.lastSubmitted;
   const status=s.pending_move?'Engine move: '+s.pending_move:!s.legal_moves?.length?'Game over':allowed?'Your move':s.accepts_move?'Your move — use the electronic board':'Waiting for engine move';
   f.contentWindow?.PicoHeritageGallery?.setLanguage?.(s.language);
   f.contentWindow?.PicoHeritageGallery?.update({fen:s.display_fen??s.fen,lastMove:(s.display_moves??s.moves)?.at(-1)||'',orientation:this.orientation||'white',
    status,clockText:this.clockText(s),inputMode:noBoard?'no-eboard':'eboard',yourMove:allowed,
    pendingMove:s.pending_move||null,generation:s.game_generation,session,legalMoves:allowed?s.legal_moves:[]});
  }catch(e){/* This optional view never interrupts the original game. */}
  finally{this.inflight=false;if(this.dirty)this.requestRefresh();}
 }
 async submitMove(f,req){
  if(!this.active(f)||!this.ready||!this.canInput()||this.busy||!req||req.session!==this.session||
      typeof req.move!=='string'||!/^[a-h][1-8][a-h][1-8][qrbn]?$/.test(req.move))return false;
  this.busy=true;const session=this.session;
  try{
   const s=await window.picoBrowserSnapshot();
   if(!this.active(f)||session!==this.session||!this.allowMove(s)||req.fen!==s.fen||
      req.generation!==s.game_generation||!s.legal_moves.includes(req.move))return false;
   if(this.lastSubmitted&&this.lastSubmitted.fen===s.fen&&this.lastSubmitted.generation===s.game_generation)return false;
   // Block duplicate or another move submitted against the same authoritative position,
   // even if KEYBOARD_MOVE returned before its resulting FEN reached the UI.
   this.lastSubmitted={fen:s.fen,generation:s.game_generation};
   try{await window.picoBrowserRequest('artwork_intent',s.artwork_revision,'move',req.move);return true;}
   catch(e){this.lastSubmitted=null;return false;}
  }catch(e){return false;}
  finally{this.busy=false;this.requestRefresh();}
 }
 dispose(){
  this.disposed=true;this.shown=false;this.ready=false;clearTimeout(this.loadWatchdog);this.loadWatchdog=0;
  if(this.scheduled)cancelAnimationFrame(this.scheduled);this.scheduled=0;
  this.frame?.remove();this.frame=null;
 }
}
