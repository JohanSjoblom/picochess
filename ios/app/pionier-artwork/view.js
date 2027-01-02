"use strict";
const $=id=>document.getElementById(id);
const files="abcdefgh";let current=null,selected=null,manualFlip=false,boardKey="",promotionMoves=[],lastGeneration=null,lastFen=null;
const panelOptions=["Historical Model","Promotion Review","Tactical Extension","Linked Tactical Goals","Adaptive Candidates","Positional Goals","Safety Net","SearchWidth","Skill Level","Safety Depth","Safety Reserve","Trace"];
function put(id,v){$(id).textContent=v??"–";}
function pieces(fen){const out={};fen.split(" ")[0].split("/").forEach((row,i)=>{let j=0;for(const c of row){if(/[1-8]/.test(c))j+=Number(c);else out[files[j++]+(8-i)]=c;}});return out;}
// Keeps the 64 squares (no flicker): only changed squares are touched, a piece that moved keeps its image and slides.
function keepBoard(board,nodes){
  const old=[...board.children];
  if(old.length!==nodes.length){board.replaceChildren(...nodes);return}
  const PIECE=':scope>img,:scope>.piece,:scope>.px,:scope>.gl,:scope>[data-piece]',IS='img,.piece,.px,.gl,[data-piece]';
  const key=p=>p?(p.getAttribute('src')||(p.classList.contains('w')?'w':'')+p.textContent+p.innerHTML+(p.getAttribute('style')||'')):'';
  const sync=(to,from)=>{for(const a of [...to.attributes])if(!from.hasAttribute(a.name))to.removeAttribute(a.name);for(const a of [...from.attributes])if(to.getAttribute(a.name)!==a.value)to.setAttribute(a.name,a.value)};
  const have=old.map(c=>c.querySelector(PIECE)),want=nodes.map(c=>c.querySelector(PIECE)),changed=i=>key(have[i])!==key(want[i]);
  const turned=JSON.stringify(old[0].dataset)!==JSON.stringify(nodes[0].dataset),lost=old.map((_,i)=>i).filter(i=>have[i]&&changed(i)),moved=[];
  const use=want.map((w,i)=>{if(!w)return null;if(!changed(i))return have[i];const j=lost.findIndex(f=>key(have[f])===key(w));if(j<0)return w;const from=lost.splice(j,1)[0];moved.push([have[from],from,i]);return have[from]});
  old.forEach((cell,i)=>{const node=nodes[i],piece=use[i];sync(cell,node);if(node.onclick)cell.onclick=node.onclick;
    if(piece&&piece!==want[i])sync(piece,want[i]);
    const prev=[...cell.childNodes],list=[...node.childNodes].map(k=>k===want[i]?piece:prev.find(p=>!p.matches?.(IS)&&p.isEqualNode(k))||k);
    if(list.length!==prev.length||list.some((k,x)=>k!==cell.childNodes[x]))cell.replaceChildren(...list);
  });
  if(!turned)for(const [el,a,b] of moved){const dx=old[a].offsetLeft-old[b].offsetLeft,dy=old[a].offsetTop-old[b].offsetTop;
    if(getComputedStyle(el).position==='static')el.style.position='relative';el.style.zIndex='5';
    el.animate?.([{translate:dx+'px '+dy+'px'},{translate:'0px 0px'}],{duration:180,easing:'ease-out'})}
}
function drawBoard(){if(!current?.fen)return;const flip=!!current.userBlack!==manualFlip,p=pieces(current.fen),last=current.moves.at(-1),legal=current.yourMove?current.legalMoves.filter(x=>x.startsWith(selected??"~~")):[];const key=[current.fen,flip,last,selected,legal.join(",")].join("|");if(key===boardKey)return;boardKey=key;const squares=Array.from({length:64},(_,i)=>files[i%8]+(8-Math.floor(i/8)));if(flip)squares.reverse();let frag=document.createDocumentFragment();squares.forEach((sq,i)=>{const a=document.createElement("button");a.type="button";a.className="square "+((files.indexOf(sq[0])+Number(sq[1]))%2===0?"dark":"light");a.dataset.c=sq;a.setAttribute("aria-label",sq+(p[sq]?" "+p[sq]:""));if(i%8===0){a.classList.add("coord-r");a.dataset.r=sq[1];}if(i>=56){a.classList.add("coord-f");a.dataset.f=sq[0];}if(last&&(last.startsWith(sq)||last.slice(2,4)===sq))a.classList.add("last");if(sq===selected)a.classList.add("selected");if(legal.some(x=>x.slice(2,4)===sq))a.classList.add("legal");if(p[sq]){const img=document.createElement("img");img.alt="";img.src="../static/css/chessground/images/pieces/merida/"+(p[sq]===p[sq].toUpperCase()?"w":"b")+p[sq].toUpperCase()+".svg";a.append(img);}a.onclick=()=>choose(sq);frag.append(a);});keepBoard($("board"),[...frag.children]);}
function choose(sq){if(!current?.yourMove){put("message","Wait for the engine");return;}const legal=current.legalMoves;if(selected===sq){selected=null;drawBoard();return;}if(selected){const possible=legal.filter(x=>x.startsWith(selected+sq));if(possible.length===1){const move=possible[0];selected=null;drawBoard();submit(move);return;}if(possible.length>1){promotionMoves=possible;const holder=$("promotions");holder.replaceChildren();for(const m of possible){const b=document.createElement("button");b.textContent=({q:"QUEEN",r:"ROOK",b:"BISHOP",n:"KNIGHT"})[m[4]];b.onclick=()=>{$("promotion").close();selected=null;drawBoard();submit(m)};holder.append(b)};$("promotion").showModal();return;}}selected=legal.some(x=>x.startsWith(sq))?sq:null;drawBoard();}
function submit(move){Promise.resolve(parent.picoPionierMove(move)).catch(e=>put("message",e.message));}
function fmt(v){return v==null?"–":Number(v).toLocaleString("en-US");}
let zoneChoice=0,trajectoryKey="",previousTrace=null,routePreferred=false;
function showRoutes(scroll=true){routePreferred=true;document.querySelector(".instruments").classList.add("trace-first");if(scroll&&matchMedia("(orientation: portrait)").matches)$("trajectoryPanel").scrollIntoView({block:"start"});}
function showSearch(){routePreferred=false;document.querySelector(".instruments").classList.remove("trace-first");if(matchMedia("(orientation: portrait)").matches)$("searchPanel").scrollIntoView({block:"start"});}
$("showRoutes").onclick=()=>showRoutes();$("showSearch").onclick=showSearch;$("showBoard").onclick=()=>document.querySelector(".boardunit").scrollIntoView({block:"start"});
function renderTrajectory(s){
 const tracing=s.options?.Trace==="true";if(tracing!==previousTrace){previousTrace=tracing;if(tracing)showRoutes(false);else{routePreferred=false;document.querySelector(".instruments").classList.remove("trace-first");}}
 const t=s.telemetry?.trajectory??{}, zones=t.zones??[], key=JSON.stringify([s.telemetry?.rootPosition,t,s.options?.Trace]);
 if(key===trajectoryKey)return;trajectoryKey=key;
 put("trajectoryStatus",zones.length?zones.length+" ROOT ZONES":s.options?.Trace==="true"?"AWAITING TRACE":"TRACE OFF");
 put("rootPosition",zones.length?"Search root: "+(s.telemetry.rootPosition??"position not reported"):"Enable the Selective Trace engine level for research diagnostics.");
 const select=$("zoneSelect");select.disabled=!zones.length;zoneChoice=Math.min(zoneChoice,Math.max(0,zones.length-1));
 select.replaceChildren(...(zones.length?zones.map((z,i)=>new Option((i+1)+". "+z.side+" "+z.kind+" "+z.alpha.join("–"),i)): [new Option("No trajectory reported","0")]));select.value=zoneChoice;
 renderZone(zones[zoneChoice]);put("initialPlan",t.initial??"–");
 const add=(parent,label,lines)=>{if(!lines?.length)return;const d=document.createElement("details"),sum=document.createElement("summary");sum.textContent=label+" ("+lines.length+")";d.append(sum);for(const line of lines){const v=document.createElement("div");v.textContent=line;d.append(v);}parent.append(d);};
 $("motifs").replaceChildren();add($("motifs"),"Linked tactical motifs",t.forks);add($("motifs"),"Root candidate reviews",t.reviews);add($("motifs"),"Other reported plans",t.notes);
 $("candidateTrace").replaceChildren();add($("candidateTrace"),"Searched root candidates (bounded sample)",t.candidates);if(t.summary)add($("candidateTrace"),"Search summary",[t.summary]);
}
function renderZone(z){
 const grid=$("trajectoryGrid");grid.replaceChildren();grid.hidden=!z;if(!z){put("zoneSummary","");$("zoneLinks").replaceChildren();return;}
 for(let i=0;i<64;i++){const sq=files[i%8]+(8-Math.floor(i/8)),d=document.createElement("div");d.className="route-square "+((files.indexOf(sq[0])+Number(sq[1]))%2===0?"dark":"light");const a=z.alpha.indexOf(sq);if(a>=0)d.classList.add("alpha");if(z.beta.includes(sq))d.classList.add("beta");if(z.blocked.includes(sq))d.classList.add("blocked");if(z.contested.includes(sq))d.classList.add("contested");d.textContent=(a>=0?String(a+1):z.beta.includes(sq)?"•":"")+(z.blocked.includes(sq)?"×":"")+(z.contested.includes(sq)?"!":"");d.title=sq;d.dataset.square=sq;d.setAttribute("aria-label",sq+" "+d.textContent);grid.append(d);}
 put("zoneSummary",z.side+" "+z.kind+" · standing "+z.standing+" · prospect "+z.prospect+" · "+z.routes+" routes · "+z.linkCount+" links");
 $("zoneLinks").replaceChildren(...z.links.map(l=>{const el=document.createElement("div");el.textContent=l.side+" "+l.kind+" "+l.route+" → "+l.field+" · deadline "+l.deadline;return el;}));
}
$("zoneSelect").onchange=()=>{zoneChoice=Number($("zoneSelect").value);renderZone(current.telemetry?.trajectory?.zones?.[zoneChoice]);};
function update(s){current=s;if(lastGeneration!==s.generation||lastFen!==s.fen){selected=null;if($("promotion").open)$("promotion").close();}lastGeneration=s.generation;lastFen=s.fen;drawBoard();$("readyLed").classList.toggle("on",true);$("searchLed").classList.toggle("on",!!s.searching&&!s.pendingMove&&!s.gameOver);put("turn",s.gameOver?"GAME OVER":s.pendingMove?"PLAY ENGINE MOVE":s.yourMove?"YOUR MOVE":"ENGINE SEARCH");put("lastMove",s.moves.at(-1)??"----");put("plyCount",s.moves.length+" PLY");$("takeBack").disabled=s.moves.length===0;const m=s.moves.map((x,i)=>(i%2===0?((i/2+1)+". "):"") +x+(i%2===0?"   ":"\n")).join("");if($("moves").dataset.value!==m){$("moves").dataset.value=m;put("moves",m||"Start a game on the board.");$("moves").scrollTop=$("moves").scrollHeight;}const t=s.telemetry??{};put("searchType",t.mode??"WAITING");put("depth",t.depth);put("seldepth",t.seldepth);put("nodes",fmt(t.nodes));put("nps",fmt(t.nps));put("time",t.time==null?"–":(t.time/1000).toFixed(2)+"s");put("score",t.score??"–");put("pv",t.pv??"Awaiting engine output");put("traceText",t.trace??"No diagnostic messages reported.");renderTrajectory(s);const opts=s.options??{};if(JSON.stringify(opts)!==$("options").dataset.value){$("options").dataset.value=JSON.stringify(opts);$("options").replaceChildren(...panelOptions.map(k=>{const el=document.createElement("div");el.className="opt";const led=document.createElement("i");led.className="led"+(opts[k]==="true"?" on":"");const l=document.createElement("span");l.textContent=k;const v=document.createElement("strong");v.textContent=opts[k]==="true"?"ON":opts[k]==="false"?"OFF":opts[k]??"–";if(opts[k]==="true"||opts[k]==="false")el.append(led);el.append(l,v);return el;}));}}
$("newGame").onclick=()=>parent.picoPionierAction("new");$("takeBack").onclick=()=>parent.picoPionierAction("take-back");$("flip").onclick=()=>{manualFlip=!manualFlip;selected=null;drawBoard()};$("cancelPromotion").onclick=()=>$("promotion").close();
window.PicoPionierView={update,report:()=>({fen:current?.fen,moves:current?.moves,options:current?.options,telemetry:current?.telemetry,whiteSeconds:current?.whiteSeconds,blackSeconds:current?.blackSeconds,squares:$("board").children.length,trajectorySquares:$("trajectoryGrid").children.length,renderedZoneCount:$("zoneSelect").disabled?0:$("zoneSelect").options.length,visible:document.visibilityState,orientation:!!current?.userBlack!==manualFlip}),setVisible:()=>{}};
parent.picoPionierViewerReady?.(window);
