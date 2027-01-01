'use strict';
// Private paired viewer, same canonical original PicoChess game.
class PicoCrayArtwork {
 constructor(channel,log,canMove){this.channel=channel;this.log=log;this.canMove=canMove;this.shown=false;this.ready=false;this.artworkEnabled=false;this.metrics={viewReady:true,viewCycle:false};}
 show(value){this.shown=!!value;document.getElementById('artworkPanel').hidden=!value;if(value&&!this.frame){const f=document.createElement('iframe');f.title='Cray Blitz original artwork';f.id='crayBlitzArtwork';f.style.cssText='display:block;width:100%;height:100%;border:0';f.src='./private-preview/crayblitz-artwork/index.html';document.getElementById('artHost').append(f);this.frame=f;}this.frame?.contentWindow?.PicoEngineView?.setVisible(value);if(value)this.tick();}
 viewerReady(win){if(this.frame?.contentWindow!==win)return;this.ready=true;this.tick();if(!this.timer)this.timer=setInterval(()=>this.tick(),300);}
 async tick(){if(!this.ready||!this.shown||this.inflight||this.disposed)return;this.inflight=true;try{const s=await window.picoBrowserSnapshot();if(!this.shown||this.disposed)return;const viewer=this.frame.contentWindow.PicoEngineView;if(!s.root_fen||!Array.isArray(s.moves))return;if(s.accepts_move)this.userBlack=s.fen.split(' ')[1]==='b';const state={fen:s.display_fen??s.fen,initialFen:s.root_fen,moves:s.display_moves??s.moves,generation:s.game_generation,yourMove:this.canMove()&&s.artwork_move_allowed===true,searching:!s.accepts_move&&!s.display_pending,userBlack:this.userBlack??false,ownBook:null,whiteSeconds:s.clock?.whiteSeconds,blackSeconds:s.clock?.blackSeconds,legalMoves:this.canMove()&&s.artwork_move_allowed===true?s.legal_moves:[]};viewer.update(state);this.last=s;}catch(e){this.log('Cray Blitz artwork: '+e.message)}finally{this.inflight=false;}}
 async move(m){if(this.pending||!this.shown)return;const s=this.last;if(this.disposed||!this.canMove()||s?.artwork_move_allowed!==true||!s.legal_moves.includes(m))return;this.pending=true;try{await window.picoBrowserRequest('artwork_intent',s.artwork_revision,'move',m)}finally{this.pending=false;}this.tick();}
 async action(a){if(a==='new')await window.picoBrowserRequest('new_game');else if(a==='take-back')await window.picoBrowserRequest('take_back');this.tick();}
 syncSound(){}
 dispose(){this.disposed=true;this.shown=false;clearInterval(this.timer);this.frame?.remove();}
}
window.picoCrayViewerReady=win=>battle instanceof PicoCrayArtwork&&battle.viewerReady(win);
window.picoCrayMove=m=>battle instanceof PicoCrayArtwork&&battle.move(m);
window.picoCrayAction=a=>battle instanceof PicoCrayArtwork&&battle.action(a);
window.picoCrayArtworkReport=()=>battle instanceof PicoCrayArtwork?{ready:battle.ready,shown:battle.shown,last:battle.last,viewer:battle.frame?.contentWindow?.PicoEngineView?.report()}:null;
