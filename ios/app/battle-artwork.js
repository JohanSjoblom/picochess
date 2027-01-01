'use strict';
// The original 3D viewer consumes the canonical Python MainLoop state.
// No independent chess game, random mover, network engine or duplicate UCI process.
class PicoBattleArtwork {
 constructor(channel, log, canMove) {
  this.canMove=canMove;
  this.channel=channel; this.log=log; this.disposed=false;
  this.artworkEnabled=false; this.metrics={viewReady:true,viewCycle:false};
  this.ready=false; this.shown=false; this.last=null; this.movePending=false;
 }
 show(value) {
  if(this.disposed)return;
  this.shown=!!value;
  if(value)window.picoBrowserPrimeBattleNative?.();
  document.getElementById('artworkPanel').hidden=!value;
  if(value&&!this.frame){
   const f=document.createElement('iframe');f.title='Original Pico Battle Chess 3D artwork';
   f.id='battleChessArtwork';f.style.cssText='display:block;width:100%;height:100%;border:0';
   f.src='./battlechess/index.html?pico=1&quality=Low';
   document.getElementById('artHost').append(f);this.frame=f;
  }
  if(this.ready){this.syncSound();if(value)this.tick();}
 }
 viewerReady(win) {
  if(this.disposed||this.frame?.contentWindow!==win)return;
  this.ready=true;this.last=null;this.syncSound();
  this.tick();
  if(!this.timer)this.timer=setInterval(()=>this.tick(),300);
 }
 syncSound() {this.frame?.contentWindow?.picoBattleSyncSound?.();}
 async tick() {
  if(!this.ready||this.disposed||this.inflight||!this.shown)return;
  this.inflight=true;
  try {
   const s=await window.picoBrowserSnapshot();
   if(this.disposed||!this.shown)return;
   const viewer=this.frame?.contentWindow;
   if(!viewer?.battlechess)return;
   const root=s.root_fen;
   if(!root||!Array.isArray(s.moves))return;
   const prior=this.last;
   const displayFen=s.display_fen??s.fen,displayMoves=s.display_moves??s.moves;
   // An identical canonical position is not repeated. The renderer's own
   // queue handles normal moves/captures, rewinds and start position.
   if(!prior||prior.fen!==displayFen||prior.game_generation!==s.game_generation) {
    const prefix=prior&&prior.root_fen===root&&prior.moves.length<=displayMoves.length&&prior.moves.every((m,i)=>m===displayMoves[i]);
    viewer.battlechess.handle({type:'position',fen:root,moves:displayMoves,sync:!prefix||!prior||prior.game_generation!==s.game_generation});
   }
   if(this.movePending&&this.moveFen!==s.fen)this.movePending=false;
   this.last={...s,fen:displayFen,moves:displayMoves};
   const allowed=this.canMove()&&s.artwork_move_allowed===true&&!this.movePending;
   viewer.picoBattleSetLegal?.(allowed?s.legal_moves:[],allowed);
  }catch(e){this.log('Battle artwork: '+e.message)}finally{this.inflight=false;}
 }
 async move(uci) {
  if(this.movePending)return;
  const s=this.last;
  if(!this.shown||this.disposed||!this.canMove()||!s||s.artwork_move_allowed!==true||!s.legal_moves?.includes(uci)){
   this.log('Battle artwork move rejected: not a legal current player move');return;
  }
  this.movePending=true;this.moveFen=s.fen;
  try{await window.picoBrowserRequest('artwork_intent',s.artwork_revision,'move',uci)}catch(e){this.movePending=false;throw e;}
  // If the core declined/stalled, the user can try again after a short timeout.
  setTimeout(()=>{if(this.movePending&&this.moveFen===s.fen){this.movePending=false;this.tick();}},3000);
  this.tick();
 }
 dispose() {
  this.shown=false;this.syncSound();this.disposed=true;clearInterval(this.timer);this.frame?.remove();
 }
}
window.picoBattleArtworkReport=()=>null;
