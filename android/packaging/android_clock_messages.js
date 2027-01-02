/* 5×7 dot-matrix lettering for messages in the Android clock only. */
(() => {
    'use strict';
    if (!navigator.userAgent.includes('PicoChessAndroid/')) return;
    const glyphs={
      A:[14,17,17,31,17,17,17], B:[30,17,17,30,17,17,30],
      C:[14,17,16,16,16,17,14], D:[30,17,17,17,17,17,30],
      E:[31,16,16,30,16,16,31], F:[31,16,16,30,16,16,16],
      G:[14,17,16,23,17,17,15], H:[17,17,17,31,17,17,17],
      I:[14,4,4,4,4,4,14], J:[7,2,2,2,18,18,12],
      K:[17,18,20,24,20,18,17], L:[16,16,16,16,16,16,31],
      M:[17,27,21,21,17,17,17], N:[17,25,25,21,19,19,17],
      O:[14,17,17,17,17,17,14], P:[30,17,17,30,16,16,16],
      Q:[14,17,17,17,21,18,13], R:[30,17,17,30,20,18,17],
      S:[15,16,16,14,1,1,30], T:[31,4,4,4,4,4,4],
      U:[17,17,17,17,17,17,14], V:[17,17,17,17,17,10,4],
      W:[17,17,17,21,21,27,17], X:[17,17,10,4,10,17,17],
      Y:[17,17,10,4,4,4,4], Z:[31,1,2,4,8,16,31],
      a:[0,0,14,1,15,17,15], b:[16,16,22,25,17,17,30],
      c:[0,0,14,16,16,17,14], d:[1,1,13,19,17,17,15],
      e:[0,0,14,17,31,16,14], f:[6,9,8,30,8,8,8],
      g:[0,0,15,17,15,1,14], h:[16,16,22,25,17,17,17],
      i:[4,0,12,4,4,4,14], j:[2,0,6,2,2,18,12],
      k:[16,16,18,20,24,20,18], l:[12,4,4,4,4,4,14],
      m:[0,0,26,21,21,21,21], n:[0,0,22,25,17,17,17],
      o:[0,0,14,17,17,17,14], p:[0,0,30,17,30,16,16],
      q:[0,0,15,17,15,1,1], r:[0,0,22,25,16,16,16],
      s:[0,0,15,16,14,1,30], t:[8,8,30,8,8,9,6],
      u:[0,0,17,17,17,19,13], v:[0,0,17,17,17,10,4],
      w:[0,0,17,17,21,21,10], x:[0,0,17,10,4,10,17],
      y:[0,0,17,17,15,1,14], z:[0,0,31,2,4,8,31],
      '0':[14,17,17,17,17,17,14], '1':[4,12,4,4,4,4,14],
      '2':[14,17,1,2,4,8,31], '3':[30,1,1,14,1,1,30],
      '4':[2,6,10,18,31,2,2], '5':[31,16,16,30,1,1,30],
      '6':[14,16,16,30,17,17,14], '7':[31,1,2,4,8,8,8],
      '8':[14,17,17,14,17,17,14], '9':[14,17,17,15,1,1,14],
      '.':[0,0,0,0,0,0,4], ',':[0,0,0,0,0,4,8],
      ':':[0,0,4,0,0,4,0], ';':[0,0,4,0,0,4,8],
      '!':[4,4,4,4,4,0,4], '?':[14,17,1,2,4,0,4],
      '#':[10,10,31,10,31,10,10], '+':[0,4,4,31,4,4,0],
      '_':[0,0,0,0,0,0,31], '·':[0,0,0,4,0,0,0], '@':[14,17,23,21,23,16,14],
      '~':[0,0,9,22,0,0,0], '$':[4,15,20,14,5,30,4], '^':[4,10,17,0,0,0,0],
      '{':[2,4,4,8,4,4,2], '}':[8,4,4,2,4,4,8], '`':[8,4,0,0,0,0,0],
      '-':[0,0,0,14,0,0,0], '=':[0,0,31,0,31,0,0],
      '/':[1,1,2,4,8,16,16], '\\':[16,16,8,4,2,1,1], '|':[4,4,4,4,4,4,4], '(':[2,4,8,8,8,4,2],
      ')':[8,4,2,2,2,4,8], '[':[14,8,8,8,8,8,14],
      ']':[14,2,2,2,2,2,14], "'":[4,4,8,0,0,0,0],
      '"':[10,10,0,0,0,0,0], '%':[25,26,2,4,8,11,19],
      '*':[0,21,14,31,14,21,0], '&':[12,18,20,8,21,18,13],
      '<':[2,4,8,16,8,4,2], '>':[8,4,2,1,2,4,8],
      '…':[0,0,0,0,0,0,21], '½':[16,17,2,4,10,17,7],
      'ß':[12,18,18,28,18,18,28]
    };
    const combining={'\u0308':10,'\u0301':4,'\u0300':8,'\u0302':4,'\u0303':14,'\u030a':4,'\u030c':10};
    const lowerAccents=new Set(['a','o','u','e','n','c']);
    const symbols={'–':'-','—':'-','−':'-','’':"'",'‘':"'",'“':'"','”':'"',
        '♔':'K','♕':'Q','♖':'R','♗':'B','♘':'N','♙':'P',
        '♚':'K','♛':'Q','♜':'R','♝':'B','♞':'N','♟':'P'};
    function rowsOf(char){
        char=symbols[char] || char;
        if(glyphs[char]) return [0,...glyphs[char]];
        const [base, accent, ...rest]=char.normalize('NFD');
        if(!glyphs[base] || !combining[accent] || rest.length) return null;
        return lowerAccents.has(base)
            ? [0,combining[accent],...glyphs[base].slice(1)]
            : [combining[accent],...glyphs[base]];
    }
    const ns='http://www.w3.org/2000/svg';
    function word(value) {
        const chars=[...value], glyphs=chars.map(rowsOf);
        if(glyphs.some(rows=>!rows)) {
            const mixed=document.createElement('span');
            mixed.className='pico-lcd-token';
            let supported='';
            for(let i=0;i<chars.length;i++){
                if(glyphs[i]) supported+=chars[i];
                else{
                    if(supported){mixed.append(word(supported));supported='';}
                    mixed.append(document.createTextNode(chars[i]));
                }
            }
            if(supported)mixed.append(word(supported));
            return mixed;
        }
        const svg=document.createElementNS(ns,'svg'), path=document.createElementNS(ns,'path');
        svg.classList.add('pico-lcd-matrix');
        svg.setAttribute('aria-hidden','true');
        svg.setAttribute('focusable','false');
        let cursor=0, dots='';
        glyphs.forEach(rows=>{
            const ink=rows.reduce((mask,r)=>mask|r,0);
            let low=0, high=4;
            while(low<high && !(ink & (16>>low))) low++;
            while(high>low && !(ink & (16>>high))) high--;
            rows.forEach((r,y)=>{
                for(let x=low;x<=high;x++) if(r&(16>>x)){
                    // Slightly squarer dots add ink without closing the gap between pixels.
                    dots+='M'+(cursor+x-low+0.46)+' '+(y+0.16)+
                        'h.28a.30 .30 0 0 1 .30 .30v.28a.30 .30 0 0 1 -.30 .30'+
                        'h-.28a.30 .30 0 0 1 -.30 -.30v-.28a.30 .30 0 0 1 .30 -.30z';
                }
            });
            cursor+=(high-low+1)+0.88;
        });
        const width=cursor-0.75;
        svg.setAttribute('viewBox','0 0 '+width+' 8.2');
        svg.style.width=(width/8.2*0.88)+'em';
        path.setAttribute('d',dots); svg.append(path);
        const token=document.createElement('span'), original=document.createElement('span');
        token.className='pico-lcd-token';
        original.className='pico-lcd-original';
        original.textContent=value;
        token.append(original,svg);
        return token;
    }
    function attach(){
        for(const target of document.querySelectorAll('#DGTClockText, #DGTClockStatus')){
            let lines=[];
            function fit(){
                for(const line of lines){
                    const track=line.firstElementChild;
                    const width=line.clientWidth;
                    if(!width) continue;
                    line.style.removeProperty('font-size');
                    line.classList.remove('pico-lcd-wrap');
                    line.classList.add('pico-lcd-measure');
                    const base=parseFloat(getComputedStyle(line).fontSize);
                    const natural=track.offsetWidth;
                    if(natural>width+1 && line.dataset.picoFit==='true'){
                        line.style.fontSize=Math.max(12, Math.floor(100*base*(width-1)/natural)/100)+'px';
                    }
                    const wraps=track.offsetWidth>width+1;
                    line.classList.remove('pico-lcd-measure');
                    line.classList.toggle('pico-lcd-wrap',wraps);
                    if(wraps){
                        // Prefer two whole lines. Keep very long messages readable
                        // rather than clipping them at an arbitrary character count.
                        let size=parseFloat(getComputedStyle(line).fontSize);
                        const lineHeight=()=>parseFloat(getComputedStyle(line).lineHeight);
                        while(size>12 && track.offsetHeight>lineHeight()*2+3){
                            size=Math.max(12,size-1);
                            line.style.fontSize=size+'px';
                        }
                    }
                }
            }
            const observer=new ResizeObserver(fit);
            observer.observe(target);
            function paint(){
                if(target.querySelector('.ctime-l, .ctime-r')){
                    for(const line of lines) observer.unobserve(line);
                    lines=[];
                    return;
                }
                const walker=document.createTreeWalker(target,NodeFilter.SHOW_TEXT,{
                    acceptNode(n){
                        return !n.nodeValue || !/\S/.test(n.nodeValue) ||
                            n.parentElement.closest('.pico-lcd-message, .pico-lcd-original, svg, i, button')
                            ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
                    }
                });
                const nodes=[];
                while(walker.nextNode()) nodes.push(walker.currentNode);
                for(const n of nodes){
                    const line=document.createElement('span');
                    line.className='pico-lcd-message';
                    const count=[...n.nodeValue.trim()].length;
                    const move=!!n.parentElement.closest('.pico-clock-move');
                    if(move) line.classList.add('pico-lcd-move');
                    // Fit full algebraic moves and medium messages on one line;
                    // longer explanations retain readable word wrapping.
                    const singleLineTarget = move ? 20 : 40;
                    if(count>singleLineTarget) line.classList.add('pico-lcd-long-message');
                    line.dataset.picoFit=String(count<=singleLineTarget);
                    const track=document.createElement('span');
                    track.className='pico-lcd-track';
                    for(const part of n.nodeValue.split(/(\s+)/)){
                        if(part) track.append(/\S/.test(part)?word(part):document.createTextNode(part));
                    }
                    line.append(track);
                    n.replaceWith(line);
                }
                const current=[...target.querySelectorAll('.pico-lcd-message')];
                for(const line of lines) if(!current.includes(line)) observer.unobserve(line);
                for(const line of current) if(!lines.includes(line)) observer.observe(line);
                lines=current;
                fit();
            }
            new MutationObserver(paint).observe(target,{childList:true, characterData:true, subtree:true});
            paint();
        }
    }
    if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',attach,{once:true});
    else attach();
})();
