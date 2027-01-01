"use strict";
// Original Pionier 0.7 artwork, a read-only projection of real opponent UCI
// messages and the canonical PicoChess board. No engine/search changes.
class PicoPionierArtwork{
 constructor(channel,log,canMove){this.channel=channel;this.log=log;this.canMove=canMove;this.shown=false;this.ready=false;this.artworkEnabled=false;this.metrics={viewReady:true,viewCycle:false};this.options={};this.current={};this.lastSearch={};this.mode="";this.analysis=false;}
 show(value){this.shown=!!value;document.getElementById("artworkPanel").hidden=!value;if(value&&!this.frame){const f=document.createElement("iframe");f.title="Pionier 0.7 research console";f.id="pionierArtwork";f.style.cssText="display:block;width:100%;height:100%;border:0";f.src="./pionier-artwork/index.html";document.getElementById("artHost").append(f);this.frame=f;}if(value)this.tick();}
 viewerReady(win){if(this.frame?.contentWindow!==win)return;this.ready=true;this.tick();if(!this.timer)this.timer=setInterval(()=>this.tick(),250);}
 command(line){line=line.trim();if(line==="ucinewgame"){this.current={};this.lastSearch={};this.mode="";this.analysis=false;}let m=line.match(/^setoption name (.+?)(?: value (.+))?$/i);if(m&&m[2]!=null)this.options[m[1]]=m[2];if(/^position /.test(line))this.position=line.slice(9);if(/^go(?: |$)/.test(line)){this.analysis=/\b(infinite|ponder)\b/.test(line);this.mode=this.analysis?"ANALYSIS":"ENGINE MOVE";this.current={mode:this.mode,rootPosition:this.position,trajectory:{zones:[],links:[],forks:[],reviews:[],candidates:[]}};}}
 line(line){let m=line.match(/^option name (.+?) type (?:check|spin|combo|string) default (.+?)(?: min | max | var |$)/i);if(m&&!Object.hasOwn(this.options,m[1]))this.options[m[1]]=m[2];if(!this.mode)return;
  if(line.startsWith("info depth ")){for(const k of ["depth","seldepth","nodes","nps","time"]){const x=line.match(new RegExp("(?:^| )"+k+" (\\d+)"));if(x)this.current[k]=Number(x[1]);}const sc=line.match(/ score (cp|mate) (-?\d+)/);if(sc)this.current.score=sc[1]==="mate"?"M"+sc[2]:(Number(sc[2])/100).toFixed(2);const pv=line.match(/ pv (.+)$/);if(pv)this.current.pv=pv[1];}
  if(line.startsWith("info string ")){this.current.trace=line.slice(12);this.readTrace(this.current.trace);}

  if(line.startsWith("bestmove ")){this.current.bestmove=line.split(" ")[1];if(!this.analysis)this.lastSearch={...this.current,mode:"LAST ENGINE MOVE"};}
 }
 readTrace(raw){
 const t=this.current.trajectory;if(!t)return;
 const add=(arr,v,n)=>{if(arr.length<n&&!arr.some(x=>JSON.stringify(x)===JSON.stringify(v)))arr.push(v);};
 let m=raw.match(/^zone (white|black) (\S+) \S+ alpha=(\S+) beta=(\S+) blocked=(\S+) contested=(\S+) standing=(-?\d+) prospect=(-?\d+) routes=(\d+) links=(\d+)$/);
 if(m){const squares=x=>x==="-"?[]:x.match(/[a-h][1-8]/g)||[];let z={side:m[1],kind:m[2],alpha:squares(m[3]),beta:squares(m[4]),blocked:squares(m[5]),contested:squares(m[6]),standing:+m[7],prospect:+m[8],routes:+m[9],linkCount:+m[10],links:[]};if(t.zones.length<64){t.zones.push(z);t.lastZone=t.zones.length-1;}else t.lastZone=-1;return;}
 if((m=raw.match(/^\s*chain (\d+) (white|black) (\S+) (\S+) field=([a-h][1-8]) deadline=(\S+)$/))){let l={order:+m[1],side:m[2],kind:m[3],route:m[4],field:m[5],deadline:m[6]};if(t.lastZone>=0&&t.zones[t.lastZone])add(t.zones[t.lastZone].links,l,10);add(t.links,l,100);return;}
 if((m=raw.match(/^initial plan (\S+)/))){t.initial=m[1];return;}
 if(raw.startsWith("evaluation ")){t.evaluation=raw.slice(11);return;}
 if(raw.startsWith("linked-fork ")){add(t.forks,raw.slice(12),20);return;}
 if(raw.startsWith("review ply=0 ")){add(t.reviews,raw.slice(13),40);return;}
 if(raw.startsWith("tree ply=0 ")){add(t.candidates,raw.slice(11),60);return;}
 if(raw.startsWith("tree summary ")){t.summary=raw.slice(13);return;}
 if(/^(blocked plan|cleared plan|promotion review|SafetyNet|plan )/.test(raw)){t.notes??=[];add(t.notes,raw,20);}
 }
 async tick(){if(!this.ready||!this.shown||this.inflight||this.disposed)return;this.inflight=true;try{const s=await window.picoBrowserSnapshot();if(!this.shown||this.disposed||!s.root_fen||!Array.isArray(s.moves))return;if(s.accepts_move)this.userBlack=s.fen.split(" ")[1]==="b";const view=this.frame.contentWindow.PicoPionierView;if(!view)return;const telemetry=this.mode==="ENGINE MOVE"&&!s.accepts_move?this.current:Object.keys(this.lastSearch).length?this.lastSearch:this.current;view.update({fen:s.display_fen??s.fen,moves:s.display_moves??s.moves,generation:s.game_generation,yourMove:this.canMove()&&s.artwork_move_allowed===true,pendingMove:s.pending_move,searching:!s.accepts_move&&!s.display_pending,userBlack:this.userBlack??false,gameOver:s.legal_moves.length===0,legalMoves:this.canMove()&&s.artwork_move_allowed===true?s.legal_moves:[],whiteSeconds:s.clock?.whiteSeconds,blackSeconds:s.clock?.blackSeconds,telemetry:{...telemetry},options:{...this.options}});this.last=s;}catch(e){this.log("Pionier artwork: "+e.message)}finally{this.inflight=false;}}
 async move(m){if(this.pending||!this.shown)return;const s=this.last;if(this.disposed||!this.canMove()||s?.artwork_move_allowed!==true||!s.legal_moves.includes(m))return;this.pending=true;try{await window.picoBrowserRequest('artwork_intent',s.artwork_revision,'move',m)}finally{this.pending=false;}this.tick();}
 async action(a){if(a==="new")await window.picoBrowserRequest("new_game");else if(a==="take-back")await window.picoBrowserRequest("take_back");this.tick();}
 syncSound(){}
 dispose(){this.disposed=true;this.shown=false;clearInterval(this.timer);this.frame?.remove();}
}
window.picoPionierViewerReady=win=>battle instanceof PicoPionierArtwork&&battle.viewerReady(win);
window.picoPionierMove=m=>battle instanceof PicoPionierArtwork&&battle.move(m);
window.picoPionierAction=a=>battle instanceof PicoPionierArtwork&&battle.action(a);
window.picoPionierArtworkReport=()=>battle instanceof PicoPionierArtwork?{ready:battle.ready,shown:battle.shown,last:battle.last,viewer:battle.frame?.contentWindow?.PicoPionierView?.report()}:null;
