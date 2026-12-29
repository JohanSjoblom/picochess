/* Private reference transport for a direct browser -> Chessnut Socket connection.
 * No relay, no network on import, no fallback to another host or protocol.
 * Physical Evo/TLS capability not verified. Explicit UI must select ws or wss.
 */
(function(scope){
'use strict';
const protocol='chessnut-evo-wifi', START='rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR';
function socketURL(ip,scheme){
 if(typeof ip==='string'&&ip.endsWith(':8889'))ip=ip.slice(0,-5);
 if(typeof ip!=='string'||!/^\d{1,3}(?:\.\d{1,3}){3}$/.test(ip)||scheme!=='wss')throw Error('Use the explicit Chessnut Socket IPv4 address and protocol.');
 const a=ip.split('.').map(Number);
 if(a.some(n=>n<0||n>255)||a.join('.')!==ip||!(a[0]===10||(a[0]===172&&a[1]>=16&&a[1]<=31)||(a[0]===192&&a[1]===168)))throw Error('Use a numeric private IPv4 address.');
 return 'wss://'+ip+':8889/';
}
function parsePlacement(fen){
 if(typeof fen!=='string'||fen.length>95||! /^[prnbqkPRNBQK1-8/]+$/.test(fen))throw Error('Invalid board placement');
 const rows=fen.split('/');if(rows.length!==8)throw Error('Invalid FEN ranks');
 const board=rows.flatMap(row=>{let cells=[];for(const c of row){if(/[1-8]/.test(c))cells.push(...Array(Number(c)).fill(null));else cells.push(c)}if(cells.length!==8)throw Error('Invalid FEN rank');return cells});
 const norm=Array.from({length:8},(_,r)=>{let out='',n=0;for(const p of board.slice(r*8,r*8+8)){if(!p)n++;else{if(n){out+=n;n=0}out+=p}}if(n)out+=n;return out}).join('/');
 return {fen:norm,board};
}
function ledCommands(squares,fen=START){
 if(!Array.isArray(squares)||squares.length>64||squares.some(x=>typeof x!=='string'||!/^[a-h][1-8]$/.test(x)))throw Error('Invalid LED squares');
 const board=parsePlacement(fen).board;let cmd=['led off'];
 for(const x of new Set(squares)){
  const i=(8-Number(x[1]))*8+x.charCodeAt(0)-97,p=board[i];const rgb=!p?'51 51 51':p===p.toUpperCase()?'51 0 0':'0 0 51';
  cmd.push('led '+i+' true '+rgb);
 }
 return cmd;
}
class DirectPicoEvoBridge{
 constructor(host,deliver,status,leds=false,scheme='wss',options={}){
  this.url=socketURL(host,scheme);this.protocol=protocol;this.host=host;this.leds=!!leds;this.deliver=deliver;this.status=status;this.scheme=scheme;
  this.factory=options.socketFactory||((url)=>new WebSocket(url));this.now=options.now||(()=>performance.now());
  this.socket=null;this.closed=false;this.running=false;this.online=false;this.everOpened=false;this.candidate=null;this.last=null;this.changed=0;this.queue=[];this.delivery=Promise.resolve();this.output=Promise.resolve();this.retry=null;this.watch=null;this.lastValid=0;this.delay=500;
 }
 async connect(){
  if(this.closed||this.socket)throw Error('Finish prior connection first');
  const self=this;
  return new Promise((resolve,reject)=>{
    let settled=false,socket;try{socket=this.factory(this.url)}catch(e){reject(Error('Browser refused direct '+this.scheme.toUpperCase()+' WebSocket connection.'));return;}
    this.socket=socket;
    const finish=(error)=>{if(settled)return;settled=true;clearTimeout(timeout);if(error)reject(error);else resolve()};
    const timeout=setTimeout(()=>{if(!settled){this.socket=null;try{socket.close()}catch{}finish(Error('Direct Chessnut Socket timed out. Check address and protocol.'));}},6000);
    socket.onopen=()=>{if(this.socket!==socket||this.closed)return;this.everOpened=true;this.lastValid=this.now();this.candidate=null;this.last=null;this.changed=0;this.status('Waiting for direct Evo position');finish();clearInterval(this.watch);this.watch=setInterval(()=>{if(this.socket===socket&&this.now()-this.lastValid>10000){try{socket.close()}catch{}}},1000)};
    socket.onmessage=e=>{if(this.socket!==socket||this.closed)return;this.receive(e.data)};
    socket.onerror=()=>{if(!settled){this.socket=null;try{socket.close()}catch{}finish(Error('Direct '+this.scheme.toUpperCase()+' refused/unavailable. HTTPS Safari may require WSS.'));}};
    socket.onclose=()=>{if(this.socket!==socket)return;this.socket=null;clearInterval(this.watch);this.watch=null;this.candidate=null;this.last=null;this.offline();if(!settled){finish(Error('Direct WebSocket closed before connected.'));return;}if(!this.closed&&this.everOpened&&this.running)this.scheduleRetry()};
  });
 }
 receive(raw){
  let x;try{x=parsePlacement(raw)}catch{return;}const now=this.now();this.lastValid=now;
  if(x.fen!==this.candidate){this.candidate=x.fen;this.changed=now;return;}
  if(now-this.changed<150)return;
  if(!this.online){this.online=true;this.delay=500;this.emit({type:'state',state:'online'});this.status('Chessnut Evo directly connected'+(this.leds?'':' (read-only)'));if(this.leds)this.write([]);}
  if(this.last!==x.fen){this.last=x.fen;this.emit({type:'fen',fen:x.fen});}
 }
 emit(event){
  if(this.closed&&event.type!=='state')return;
  if(!this.running){if(this.queue.length>=16)this.queue.shift();this.queue.push(event);return;}
  this.delivery=this.delivery.then(()=>this.deliver(event)).catch(()=>this.status('Board data delivery failed; reconnect if necessary'));
 }
 offline(){if(this.online){this.online=false;this.emit({type:'state',state:'offline'});this.status('Chessnut Evo disconnected');}}
 run(){if(this.running||this.closed)return;this.running=true;for(const e of this.queue)this.emit(e);this.queue=[];if(!this.socket&&this.everOpened)this.scheduleRetry();}
 scheduleRetry(){
  if(this.closed||this.retry)return;this.retry=setTimeout(async()=>{this.retry=null;if(this.closed)return;try{await this.connect()}catch{if(this.closed)return;this.delay=Math.min(8000,this.delay*2);this.scheduleRetry();}},this.delay);
 }
 write(squares){
  const sock=this.socket;if(!sock||sock.readyState!==1||!this.leds||!this.online)return;
  let cmd;try{cmd=ledCommands(squares,this.last||START)}catch{return;}
  this.output=this.output.then(()=>{if(this.socket!==sock||!this.online||sock.readyState!==1)return;for(const c of cmd)sock.send(c);}).catch(()=>{});
 }
 send(message){if(!this.closed&&message?.type==='led')this.write(message.squares);}
 async close(){
  if(this.closed)return;clearTimeout(this.retry);clearInterval(this.watch);this.retry=null;this.watch=null;
  if(this.leds&&this.online){this.write([]);await this.output;}
  this.closed=true;const sock=this.socket;this.socket=null;try{sock?.close()}catch{}this.offline();await this.delivery;this.status('Chessnut Evo disconnected');
 }
}
const api={DirectPicoEvoBridge,socketURL,parsePlacement,ledCommands};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else Object.assign(scope,api);
})(globalThis);
