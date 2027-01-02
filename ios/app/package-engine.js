'use strict';
// Included by every engine package engine page.
const pico=parent.PicoPackages?.connectEngine(window);
if(!pico)throw Error('Open this page through PicoChess');
const log=m=>pico.log(m), privateKey=()=>pico.privateKey();
function picoEngine(impl){pico.ready(impl);}
