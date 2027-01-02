'use strict';
// Included by every engine package view. Gives package code the same small
// surface it had inside the app, forwarded to the generic host.
const pico=parent.PicoPackages?.connect(window);
if(!pico)throw Error('Open this page through PicoChess');
window.picoBrowserSnapshot=(...a)=>pico.snapshot(...a);
window.picoBrowserRequest=(...a)=>pico.request(...a);
window.picoBrowserMuted=window.picoBrowserAudioMuted=()=>pico.isMuted();
window.picoBrowserAudioDevice=()=>pico.audioDevice();
window.picoBrowserPreferNative=()=>pico.preferNative();
window.picoBrowserUnlockAudio=(...a)=>parent.picoBrowserUnlockAudio?.(...a);
const canMove=()=>pico.canMove(), log=m=>pico.log(m), privateKey=()=>pico.privateKey();
function picoRegister(adapter){window.picoAdapter=adapter;pico.ready(adapter);}
