'use strict';
// Experimental loopback test transport. The normalized messages can be used
// by a native CoreBluetooth or authenticated LAN bridge without changing the engine.
class PicoBoardBridge {
 constructor(key,deliver,onFault,protocol="chessnut-regular"){this.protocol=protocol;this.key=key;this.deliver=deliver;this.onFault=onFault;this.session=null;this.after=0;this.closed=false;this.output=Promise.resolve();this.online=false;}
 async call(action,data={}){
  const r=await fetch('/board-test/'+action,{method:'POST',headers:{Authorization:'Bearer '+this.key,'Content-Type':'application/json'},body:JSON.stringify({session:this.session,...data}),cache:'no-store',signal:AbortSignal.timeout(4000)});
  if(!r.ok)throw Error('Board bridge '+action+' failed ('+r.status+')');return r.json();
 }
 async connect(){const info=await this.call('connect',{protocol:this.protocol});if(info.mode!=='simulation'||info.protocol!==this.protocol||typeof info.session!=='string')throw Error('Unexpected board bridge');this.session=info.session;}
 async run(){
  if(this.running||this.closed)return;this.running=true;
  while(!this.closed){
   try {
    const {events}=await this.call('poll',{after:this.after});
    for(const entry of events){
     if(entry.seq!==this.after+1)throw Error('Out of order board event');
     await this.deliver(entry.data);
     if(entry.data.type==='state')this.online=entry.data.state==='online';
     this.after=entry.seq;
    }
   }catch(e){if(!this.closed){try{await this.deliver({type:'state',state:'offline'})}catch{}this.online=false;this.closed=true;this.onFault(e);}}
   await new Promise(r=>setTimeout(r,200));
  }
 }
 send(message){
  if(this.closed||!this.online)return;
  this.output=this.output.then(async()=>{if(!this.closed&&this.online)await this.call('send',{message})}).catch(e=>{if(!this.closed){this.closed=true;this.online=false;this.deliver({type:'state',state:'offline'}).catch(()=>{});this.onFault(e)}});
 }
 close(){this.closed=true;}
}

