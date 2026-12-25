// Isolated behavioral test for the UI injection (Node, no device required).
const assert = require('node:assert/strict');
const cp = require('node:child_process');
const path = require('node:path');
const vm = require('node:vm');
const patch = cp.execFileSync('python3',['-B','-c',
    'from android_engine_options_clock import VIEW; print(VIEW)'],
    {cwd:__dirname,encoding:'utf8'});
class Elem {
    constructor(tag) { this.tag=tag; this.style={}; this.dataset={}; this.items=[]; this.value=''; this.listeners={}; this.attributes={}; }
    appendChild(n) { this.items.push(n); n.parentNode=this; }
    set textContent(s) { this._text=s; this.items.forEach(n=>{n.parentNode=null;}); this.items=[]; }
    get textContent() {return this._text || ''; }
    setAttribute(k,v) { this.attributes[k]=v; }
    addEventListener(k,f) { this.listeners[k]=f; }
    reportValidity() { return true; }
}
const elements=Object.fromEntries(['ovl-engine-list','ovl-level-list','ovl-level-col'].map(k=>[k,new Elem('div')]));
const document={createElement:t=>new Elem(t), getElementById:k=>elements[k],documentElement:{lang:'en'}};
const calls=[]; let conflict=false;
const profile='oex:/<&>';
const payload={ok:true,signature:'current-signature',options:[
    {name:'Ponder',type:'check',default:false},
    {name:'Skill Level',type:'spin',default:10,min:0,max:20},
    {name:'Style <x>',type:'combo',default:'Solid',choices:['Solid','<script>']},
    {name:'Tag',type:'string',default:''},
    {name:'SyzygyPath',type:'string',default:'/private',managed:true},
    {name:'Clear Hash',type:'button'}
],levels:[{name:'My old level',options:{'Skill Level':3}},
    {name:'Stale level',stale:true,options:{'Skill Level':2,Tag:''},unavailable_options:[{name:'Old skill',value:900},{name:'Removed style',value:'Old'}]}]};
const c=vm.createContext({document,window:{_picoCurrentSettings:{language:'de'}},setOverlayPath(){},
    navigationRevision:7,setTimeout,clearTimeout,AbortController,
    fetch:async (url,cfg)=>{calls.push([url,cfg]);if(conflict && cfg.method==='POST')return {ok:false,json:async()=>({ok:false,code:'level_exists',error:'duplicate'})};return {ok:true,json:async()=>payload};}});
vm.runInContext(patch,c);
(async()=>{
    assert.equal(c._engineOptionText().title,'Engine-Optionen');
    c.window._picoCurrentSettings.language='en';
    assert.equal(c._engineOptionText().title,'Engine Options');
    await c._showAndroidEngineOptions({name:'<b>Engine</b>',profile_id:profile});
    assert.equal(calls[0][0],'/android/engine-options?profile_id='+encodeURIComponent(profile));
    const [caption,status,form]=elements['ovl-engine-list'].items;
    assert.equal(caption.textContent,'<b>Engine</b>');
    const [selector,nameLabel,unavailable,...items]=form.items;
    const [ponder,skill,style,tag,managed,button,submit]=items;
    assert.equal(ponder.items[1].type,'checkbox');
    assert.equal(skill.items[2].max,'20');
    assert.equal(style.items[1].items[1].textContent,'<script>');
    assert.equal(tag.items[1].type,'text');
    assert.equal(managed.items[1].disabled,true);
    assert.ok(button.items.every(n=>n.tag!=='input' && n.tag!=='button'));
    selector.value='1'; selector.listeners.change();
    assert.equal(nameLabel.items[0].value,'Stale level');
    assert.equal(skill.items[2].value,'2');
    assert.equal(unavailable.style.display,'block');
    assert.deepEqual(unavailable.items.slice(1,3).map(n=>n.textContent),['Old skill: 900','Removed style: Old']);
    assert.ok(status.textContent.startsWith('The saved values'));
    await form.listeners.submit({preventDefault(){}});
    assert.equal(calls.length,1,'must acknowledge incompatible old values');
    unavailable.items[3].items[0].checked=true;
    conflict=true;
    await form.listeners.submit({preventDefault(){}});
    assert.deepEqual(JSON.parse(calls[1][1].body),{profile_id:profile,name:'Stale level',
        options:{'Skill Level':2,Tag:''},replace:true,signature:'current-signature'});
    assert.ok(status.textContent.includes('already exists'));
    assert.equal(submit.disabled,false);
    conflict=false;
    selector.value='0'; selector.listeners.change();
    assert.equal(unavailable.style.display,'none');
    assert.equal(nameLabel.items[0].value,'My old level');
    assert.equal(nameLabel.items[0].readOnly,true);
    assert.equal(skill.items[2].value,'3');
    ponder.items[1].checked=true;
    await form.listeners.submit({preventDefault(){}});
    assert.deepEqual(JSON.parse(calls[2][1].body),{profile_id:profile,name:'My old level',
        options:{Ponder:true,'Skill Level':3},replace:true,signature:'current-signature'});
    assert.equal(status.textContent,'Saved. This level has not been activated.');
    console.log('Engine Options DOM, types, localization and edit POST passed');
})().catch(err=>{console.error(err);process.exitCode=1;});

