'use strict';
(() => {
 const $=id=>document.getElementById(id),root='/private-preview/engine-packs/',KEY='pico-private-mame-key';let busy=false,localMode=false,items=null;
 function detectPlatform(nav=navigator){
   const ua=String(nav.userAgent||''),platform=String(nav.platform||''),hint=String(nav.userAgentData?.platform||'');
   if(/iPad|iPhone|iPod/i.test(ua+' '+platform)||(/MacIntel|Macintosh/i.test(platform+' '+ua)&&Number(nav.maxTouchPoints)>1))return 'ios';
   if(/Android/i.test(ua+' '+platform+' '+hint))return 'android';
   if(/Macintosh|MacIntel|Mac OS|Windows|Win32|Win64|CrOS|Linux x86|Linux arm|Chrome OS/i.test(ua+' '+platform+' '+hint)&&!/Mobile/i.test(ua))return 'browser';
   return '';
 }
 const pageText=window.PICO_CONFIG?.enginePackPage||{};
 if(pageText.intro)$('packIntro').textContent=pageText.intro;
 if(pageText.dosTitle)$('packDosTitle').textContent=pageText.dosTitle;
 if(pageText.warning){$('packWarning').textContent=pageText.warning;$('packWarning').hidden=false;}
 const suggested=detectPlatform(),selector=$('platform');selector.value=suggested;
 function render(){
   const selected=selector.value,all=selected==='all';
   $('platformControls').hidden=!items;
   $('showAll').textContent=all?'Use this device only':'Show all platforms';
   $('platformHint').textContent=all?'Showing every private download. Choose only files appropriate for your target device.':selected==='ios'?'iPhone/iPad packages only. Android APKs and unrelated developer files are hidden.':selected==='android'?(pageText.androidHint||'Android OEX providers, separate test host apps and your own DOS import files. The browser PWA is also available.'):selected==='browser'?'Browser PWA component archives and developer notes. Choose Android or Show all to prepare another device.':'Choose your target device; nothing is downloaded automatically.';
   $('iosSection').hidden=!(items&&(all||selected==='ios'||selected==='browser'));
   $('androidSection').hidden=!(items&&(all||selected==='android'));
   const list=items||[];
   const ios=list.filter(f=>f.platform==='iOS');
   $('iosFiles').replaceChildren(...ios.map(card));$('iosArchiveHeading').hidden=!ios.length;
   const android=$('androidFiles');android.replaceChildren();
   for(const group of ['Historic','Modern','Special','Host app']){
     const groupFiles=list.filter(f=>f.platform==='Android'&&f.group===group);
     if(!groupFiles.length)continue;
     const div=elt('div',null,'files');div.append(...groupFiles.map(card));android.append(elt('h3',group),div);
   }
   const dos=list.filter(f=>f.platform==='DOS private imports');
   $('dosFilesSection').hidden=!(dos.length&&(all||selected==='android'));
   $('dosFiles').replaceChildren(...dos.map(card));
   const docs=list.filter(f=>f.platform==='Documentation');
   $('docsSection').hidden=!(docs.length&&(all||selected==='browser'));
   $('docFiles').replaceChildren(...docs.map(card));
 }
 selector.addEventListener('change',render);
 $('showAll').addEventListener('click',()=>{selector.value=selector.value==='all'?suggested:'all';render();});
 
 const fmt=n=>n>=1000000?(n/1000000).toFixed(1)+' MB':(n/1000).toFixed(1)+' kB';
 function elt(tag,text,cls){const node=document.createElement(tag);if(text!=null)node.textContent=text;if(cls)node.className=cls;return node;}
 function card(f){const item=elt('article',null,'card');item.append(elt('p',f.group,'tag'),elt('p',f.label,'name'),elt('p',f.note),elt('p',fmt(f.size)+' · '+f.name,'small'));const details=elt('details');details.append(elt('summary','SHA-256'),elt('code',f.sha256));item.append(details);const link=elt('a','Download '+(f.name.endsWith('.apk')?'APK':f.name.endsWith('.zip')?'ZIP':'guide'),'action');link.href=root+encodeURIComponent(f.id);link.setAttribute('download',f.name);item.append(link);return item;}
 async function manifest(){try{const m=await fetch('/private-library/status',{cache:'no-store',credentials:'same-origin'});localMode=m.ok&&(await m.json()).local===true;}catch{}let r=await fetch(root+'index.json',{credentials:'same-origin',cache:'no-store'});if(r.status===403){let key='';try{key=localStorage.getItem(KEY)||'';}catch{}if(/^[A-Za-z0-9_-]{40,64}$/.test(key)){let p=await fetch('/private-preview/pair',{method:'POST',headers:{Authorization:'Bearer '+key},credentials:'same-origin',cache:'no-store'});if(p.ok)r=await fetch(root+'index.json',{credentials:'same-origin',cache:'no-store'});}}if(!r.ok){const e=new Error(r.status===403?'Pair this device to unlock the private engine packs.':'Engine pack catalogue is unavailable.');e.code=r.status;throw e;}return await r.json();}
 async function run(){if(busy)return;busy=true;$('retry').disabled=true;try{const data=await manifest();if(data.scope!=='owner-private'||!Array.isArray(data.files))throw Error('Unexpected package listing');items=data.files;$('pairHelp').hidden=true;$('status').textContent=(localMode?'Private Home Server access. ':'Private access verified. ')+items.length+' downloadable packages and host builds in the library.';render();}catch(e){$('status').textContent=e.message;$('pairHelp').hidden=localMode||e.code!==403;items=null;render();}finally{busy=false;$('retry').disabled=false;}}
 $('packPairForm').addEventListener('submit',async e=>{e.preventDefault();const input=$('packPairCode'),button=$('packPairSubmit'),status=$('packPairStatus');const code=input.value.replace(/\s/g,'');if(!/^[0-9]{8}$/.test(code)){status.textContent='Enter the eight-digit code from your Home Server.';return;}button.disabled=true;status.textContent='Pairing…';try{const r=await fetch('/private-library/pair-code',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code}),credentials:'same-origin',cache:'no-store'});if(!r.ok)throw Error(r.status===403?'Invalid, expired or used code. Generate a new code on your Home Server.':'Private pairing unavailable.');const {key}=await r.json();if(!/^[A-Za-z0-9_-]{40,64}$/.test(key||''))throw Error('Invalid pairing response.');localStorage.setItem(KEY,key);input.value='';status.textContent='Device paired.';await run();}catch(err){status.textContent=String(err.message||err);}finally{button.disabled=false;}});
 $('retry').onclick=run;window.addEventListener('pageshow',run);window.addEventListener('focus',run);run();
})();
