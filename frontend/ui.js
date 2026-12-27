// ---- OMT's shared page parts: window.UI (loaded before app.js) ---------------------------------------------------------------
// Icons, the gold ring, the five tabs, sheets, the toast, the picture picker, and rows of pictures that fill the width.
// Nothing here knows about models. The picker reads app.js's `state` when it opens.
(()=>{
 const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
 const esc=t=>String(t??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
 const calm=matchMedia("(prefers-reduced-motion: reduce)"),wide=matchMedia("(min-width: 1000px)");
 const plural=(n,w)=>`${n} ${w}${n===1?"":"s"}`;
 const clock=s=>{s=Math.max(0,Math.round(s));return`${Math.floor(s/60)}:${String(s%60).padStart(2,"0")}`;};
 const about=s=>s<90?`about ${plural(Math.max(1,Math.round(s)),"second")}`:`about ${Math.round(s/60)} minutes`;
 const day=ts=>{const d=new Date(ts),n=new Date(),k=Math.round((new Date(n.getFullYear(),n.getMonth(),n.getDate())-new Date(d.getFullYear(),d.getMonth(),d.getDate()))/864e5);
  return k<=0?"Today":k===1?"Yesterday":k<7?d.toLocaleDateString(undefined,{weekday:"long"}):d.toLocaleDateString(undefined,{day:"numeric",month:"long",...(d.getFullYear()!==n.getFullYear()?{year:"numeric"}:{})});};

 // an error as a sentence: Python's class names say nothing to the person reading it (the log keeps them)
 const plain=t=>{t=String(t??"").replace(/(?:[\w.]+\.)?\w*(?:Error|Exception): /g,"").replace(/^director: /,"").trim();return t?t[0].toUpperCase()+t.slice(1):"";};

 const IC={
  make:'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/>',library:'<path d="M3 4h9v7H3zM15 4h6v7h-6zM3 14h5v6H3zM11 14h10v6H11z"/>',
  film:'<path d="M4 4h16v16H4zM8 4v16M16 4v16M4 9.3h4M4 14.6h4M16 9.3h4M16 14.6h4"/>',activity:'<path d="M3 12h4l3-7 4 14 3-7h4"/>',
  more:'<path d="M5 12h.01M12 12h.01M19 12h.01" stroke-width="3.4"/>',plus:'<path d="M12 5v14M5 12h14"/>',
  tune:'<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.6"/><circle cx="8" cy="17" r="2.6"/>',search:'<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/>',
  flag:'<path d="M6 21V4h12l-2.8 4.3L18 12.6H6"/>',ok:'<path d="M5 12.5l4.5 4.5L19 7.5"/>',x:'<path d="M6 6l12 12M18 6L6 18"/>',play:'<path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/>',
  pause:'<path d="M8.500 5.500v13M15.500 5.500v13" stroke-width="3"/>',mute:'<path d="M4 9.500v5h3.500L12 18.500v-13L7.500 9.500zM16 9.500l5 5M21 9.500l-5 5"/>',lock:'<path d="M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 017 0v3"/>',
  grip:'<path d="M9 6h.01M9 12h.01M9 18h.01M15 6h.01M15 12h.01M15 18h.01" stroke-width="3"/>',rise:'<path d="M12 19V5.500M6.500 11L12 5.500l5.500 5.500"/>',fall:'<path d="M12 5v13.500M6.500 13l5.500 5.500 5.500-5.500"/>',
  undo:'<path d="M8.5 13.5L4 9l4.5-4.5M4 9h10a5.5 5.5 0 010 11h-3"/>',star:'<path d="M12 4l1.8 5.2L19 11l-5.2 1.8L12 18l-1.8-5.2L5 11l5.2-1.8zM19 16v4M17 18h4"/>',
  clip:'<path d="M3 6h12v12H3zM15 11l6-3.5v9L15 13"/>',edit:'<path d="M4 20l1-4.500L16.500 4 20 7.500 8.500 19z"/>',extend:'<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>',
  angles:'<path d="M20 12a8 8 0 11-2.4-5.7M20 3.5V8h-4.5"/>',stack:'<path d="M12 3.500l9 4.800-9 4.800-9-4.800zM3 13.500l9 4.800 9-4.800"/>',trash:'<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13"/>',
  save:'<path d="M12 4v11M7.500 11l4.500 4.500 4.500-4.500M5 20h14"/>',go:'<path d="M9 5l7 7-7 7"/>',back:'<path d="M15 5l-7 7 7 7"/>',up:'<path d="M12 20V9M7.500 13L12 8.500l4.500 4.500M5 4h14"/>',
  sound:'<path d="M4 9.500v5h3.500L12 18.500v-13L7.500 9.500zM15.500 9a4.200 4.200 0 010 6M18 6.500a8 8 0 010 11"/>',picture:'<path d="M3 5h18v14H3zM3 16l5-5 4 4 3-3 6 6"/><circle cx="16" cy="9" r="1.300"/>',info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5.500M12 7.700h.01"/>',
 };
 const ic=n=>`<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${IC[n]||""}</svg>`;

 // The gold ring: one segment for each step the model takes.
 function ring(n,done,w=7){n=Math.max(1,Math.round(n)||1);const gap=n>1?Math.min(9,360/n*.28):0,r=50-w/2,rad=a=>(a-90)*Math.PI/180;
  const at=a=>`${(50+r*Math.cos(rad(a))).toFixed(2)} ${(50+r*Math.sin(rad(a))).toFixed(2)}`;let s="";
  if(n===1)s=`<circle cx="50" cy="50" r="${r}"${done?' class="lit"':""}/>`;
  else for(let i=0;i<n;i++){const a=i*360/n+gap/2,b=(i+1)*360/n-gap/2;s+=`<path d="M${at(a)}A${r} ${r} 0 ${b-a>180?1:0} 1 ${at(b)}"${i<done?' class="lit"':""}/>`;}
  return`<svg class="ring" viewBox="0 0 100 100" style="stroke-width:${w}" aria-hidden="true">${s}</svg>`;}
 // the same ring in a small place: at most 12 segments
 const small=(total,step,w)=>{const n=Math.min(12,Math.max(1,total||8));return ring(n,total?Math.floor(step/total*n+.001):0,w);};

 // ---- the five places ----
 const TABS=[["make","Make","#/"],["library","Library","#/library"],["film","Film","#/film"],["activity","Activity","#/activity"],["more","More","#/more"]];
 const T={on:"make",job:null,waiting:0,look:0};
 function tabs(p){Object.assign(T,p||{});const n=$("#tabs");if(!n)return;
  if(!n.firstElementChild)n.innerHTML=TABS.map(([k,t,h])=>`<a href="${h}" data-r="${k}"><i class="ti">${ic(k)}</i><span>${t}</span><b class="dot" hidden></b></a>`).join("");
  TABS.forEach(([k],i)=>{const a=n.children[i];if(k===T.on)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");});
  const put=(i,html)=>{const e=$(".ti",n.children[i]);if(e._h!==html){e._h=html;e.innerHTML=html;}};
  put(3,T.job?small(T.job.total,T.job.step||0,12):ic("activity"));
  const dot=(i,v,what,cls)=>{const b=$(".dot",n.children[i]);b.hidden=!v;b.className="dot"+(cls?" "+cls:"");const h=v?`${v}<span class="sr"> ${what}</span>`:"";if(b._h!==h){b._h=h;b.innerHTML=h;}};
  dot(1,T.look,"clips need a look");dot(3,T.waiting,"waiting","q");}

 // ---- sheets: native dialogs. A sheet can hold the page's own fields and stay where it is in the page (UI.sheetHTML + UI.open),
 // or be made for one question and thrown away (UI.sheet). ----
 const OPEN=[],up=()=>OPEN.filter(d=>d.open),last=()=>up().pop()||document.body;let box=null;   // OPEN: in the order they were opened
 const inside=(title,body,done="Done")=>`<div class="sh"><header><h2>${esc(title)}</h2><button type="button" class="txt" data-close>${esc(done)}</button></header><div class="bd">${body}</div></div>`;
 const sheetHTML=(id,title,body,cls="",done)=>`<dialog class="sheet ${cls}" id="${id}" aria-label="${esc(title)}">${inside(title,body,done)}</dialog>`;
 function open(d){if(typeof d==="string")d=document.getElementById(d);if(!d||d.open&&OPEN.includes(d))return d;
  const drop=()=>{const i=OPEN.indexOf(d);if(i>=0)OPEN.splice(i,1);};drop();d.showModal();OPEN.push(d);
  d.addEventListener("close",()=>{if(d.open)return;drop();if(box&&d.contains(box))last().append(box);},{once:true});
  d.dispatchEvent(new CustomEvent("sheet:open",{bubbles:true}));return d;}
 function sheet({title="",body="",cls="",done,after}={}){const d=document.createElement("dialog");d.className="sheet "+cls;d.setAttribute("aria-label",title);d.innerHTML=inside(title,body,done);
  document.body.append(d);d.addEventListener("close",()=>{if(box&&d.contains(box))last().append(box);d.remove();if(after)after();});return open(d);}
 // a yes or no in the page's own look: resolves true only for yes
 const ask=({title,text="",yes="Yes",no="Cancel"})=>new Promise(ok=>{let v=false;const d=sheet({title,done:no,after:()=>ok(v),body:`<p>${esc(text)}</p><div class="btns"><button type="button" class="chip" data-yes>${esc(yes)}</button></div>`});
  $("[data-yes]",d).onclick=()=>{v=true;d.close();};});
 // a few words from you: resolves to the text, or null
 const askText=({title,label,value="",yes="Save",no="Cancel",max=60})=>new Promise(ok=>{let v=null;const d=sheet({title,done:no,after:()=>ok(v),body:`<label for="ask_t">${esc(label)}</label><input id="ask_t" maxlength="${max}" value="${esc(value)}" autocomplete="off"><div class="btns"><button type="button" class="chip" data-yes>${esc(yes)}</button></div>`});
  const i=$("#ask_t",d),go=()=>{const t=i.value.trim();if(!t)return i.focus();v=t;d.close();};$("[data-yes]",d).onclick=go;i.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();go();}};i.focus();i.select();});
 let down=null;document.addEventListener("pointerdown",e=>{down=e.target;},true);
 document.addEventListener("click",e=>{const t=e.target;if(!t||!t.closest)return;
  const o=t.closest("[data-sheet]");if(o&&!o.disabled){open(o.dataset.sheet);return;}
  const c=t.closest("[data-close]");if(c){const d=c.closest("dialog");if(d)d.close();return;}
  if(t===down&&t.matches("dialog.sheet")&&t.open&&OPEN.includes(t))t.close();});   // a tap beside the sheet

 let tt=null;
 function toast(text,{action,run,ms=4500}={}){if(!box){box=document.createElement("div");box.id="toast";box.setAttribute("role","status");}
  if(box.parentElement!==last())last().append(box);
  box.innerHTML=`<span>${esc(text)}</span>${action?`<button type="button">${esc(action)}</button>`:""}`;const b=$("button",box);
  if(b)b.onclick=()=>{box.classList.remove("on");run&&run();};
  void box.offsetWidth;box.classList.add("on");clearTimeout(tt);tt=setTimeout(()=>box.classList.remove("on"),ms);}

 // ---- choices drawn from a <select>, which stays the only copy of the value ----
 const optRow=(o,on)=>`<button type="button" class="opt" ${o.attr||""} aria-pressed="${!!on}"${o.off?" disabled":""}><span><b>${esc(o.name)}</b>${o.note?`<small>${esc(o.note)}</small>`:""}</span>${o.right?`<i>${esc(o.right)}</i>`:""}${on?ic("ok"):""}</button>`;
 function choose(sel,i){if(sel.selectedIndex!==i)sel.selectedIndex=i;sel.dispatchEvent(new Event("input",{bubbles:true}));sel.dispatchEvent(new Event("change",{bubbles:true}));}
 function choices(sel,map){return[...sel.options].map(o=>optRow({attr:`data-i="${o.index}"`,name:o.textContent,...(map?map(o):{})},o.index===sel.selectedIndex)).join("");}

 // ---- rows of pictures: every row fills the width, heights stay close to H ----
 const ar=it=>it&&it.w>0&&it.h>0?Math.min(4,Math.max(.3,it.w/it.h)):1;
 function rows(list,W,H,one){const g=3,out=[];let row=[],sum=0;const high=(n,s)=>(W-g*(n-1))/s;
  const put=end=>{const f=high(row.length,sum),h=end?Math.min(H*1.1,f):f;out.push(`<div class="jr${end&&h<f?" end":""}" style="height:${h.toFixed(1)}px;--h:${h.toFixed(1)}px">${row.map(one).join("")}</div>`);row=[];sum=0;};
  for(const x of list){const a=ar(x),h=high(row.length+1,sum+a);if(row.length&&h<H&&H/h>high(row.length,sum)/H)put();row.push(x);sum+=a;if(high(row.length,sum)<=H)put();}
  if(row.length)put(true);return out.join("");}
 const rowH=()=>innerWidth<700?128:innerWidth<1000?170:190;

 // one picture, large, on top of whatever is open
 function peek(src,alt=""){return sheet({title:"Picture",cls:"peek",done:"Close",body:`<img src="${esc(src)}" alt="${esc(alt)}">`});}

 // ---- pick pictures from the library: pick({title, max, chosen, note}) -> the ids, or null when nothing changed ----
 // max 1: a tap picks and closes. More: tap to add or drop, in the order they will be used; closing keeps them.
 function pick({title="Choose a picture",max=1,chosen=[],note=""}={}){return new Promise(ok=>{
  const key=String,sel=chosen.slice();let out=max>1?sel:null,f="",shown=120,busy=false;
  const d=sheet({title,cls:"tall",done:max>1?"Done":"Close",after:()=>{off();ok(out);},body:`${note?`<p class="sub">${esc(note)}</p>`:""}<div class="chips" role="group" aria-label="Show"></div><div class="pk-w"></div><input type="file" accept="image/*" multiple hidden>`});
  const wall=$(".pk-w",d),chips=$(".chips",d),file=$("input[type=file]",d),bd=$(".bd",d);
  const stacks=()=>(state.stacks||[]).filter(s=>!s.locked_out&&(s.items||[]).some(x=>!String(x).startsWith("note:")&&!/\.(mp4|webm|mov)$/i.test(x)));
  const list=()=>{if(!f)return state.library.filter(i=>i.kind==="image");const s=(state.stacks||[]).find(x=>x.id===f);
   return(s?s.items:[]).filter(x=>!String(x).startsWith("note:")&&!/\.(mp4|webm|mov)$/i.test(x)).map(x=>libItem("s:"+x)||libGuess(x));},find=id=>list().find(i=>key(i.id)===key(id));
  const draw=()=>{const l=list(),W=wall.clientWidth||d.clientWidth;
   chips.innerHTML=`<button type="button" data-f="" aria-pressed="${!f}">Newest</button>${stacks().map(s=>`<button type="button" data-f="${esc(s.id)}" aria-pressed="${f===s.id}">${esc(s.name||"Stack")}</button>`).join("")}<button type="button" data-up>${ic("up")}Upload</button>${max===1&&chosen.length?`<button type="button" data-none>Use none</button>`:""}`;
   wall.innerHTML=l.length?rows(l.slice(0,shown),W,Math.min(150,rowH()),x=>{const i=sel.findIndex(s=>key(s)===key(x.id));
     return`<button type="button" class="tile${i>=0?" sel":""}" style="--ar:${ar(x).toFixed(3)}" data-id="${esc(x.id)}" aria-pressed="${i>=0}" aria-label="Picture${i>=0&&max>1?`, picked ${i+1}`:""}"><img src="${esc(x.thumb||x.b64)}" alt="" loading="lazy">${max>1?`<i class="tickbox">${i>=0?i+1:""}</i>`:i>=0?`<i class="tickbox">${ic("ok")}</i>`:""}</button>`;})
    +(shown<l.length||(!f&&state.libCapped)?`<p class="sub more">Loading more…</p>`:""):`<p class="none">${f?"No pictures in this stack.":"No pictures yet. Upload one, or make one first."}</p>`;};
  const more=async()=>{if(busy)return;const l=list();if(shown<l.length){shown+=120;return draw();}
   if(f||!state.libCapped||!window.libMore)return;busy=true;try{await libMore();shown+=120;}catch(e){}busy=false;if(d.isConnected)draw();};
  const near=()=>{if(bd.scrollTop+bd.clientHeight>bd.scrollHeight-500)more();};bd.addEventListener("scroll",near,{passive:true});
  let lp=null,held=false;
  wall.addEventListener("pointerdown",e=>{const t=e.target.closest(".tile");held=false;clearTimeout(lp);if(!t)return;lp=setTimeout(()=>{held=true;const it=find(t.dataset.id);if(it)peek(it.b64);},500);});
  ["pointerup","pointercancel","pointerleave"].forEach(k=>wall.addEventListener(k,()=>clearTimeout(lp)));bd.addEventListener("scroll",()=>clearTimeout(lp),{passive:true});
  wall.addEventListener("contextmenu",e=>e.preventDefault());
  wall.addEventListener("click",e=>{const b=e.target.closest(".tile");if(!b||held){held=false;return;}const id=lid(b.dataset.id),i=sel.findIndex(s=>key(s)===key(id));libKeep(find(id));
   if(max===1){out=[id];return d.close();}
   if(i>=0)sel.splice(i,1);else if(sel.length<max)sel.push(id);else return toast(`Up to ${max} pictures. Tap one to drop it.`);
   const y=bd.scrollTop;draw();bd.scrollTop=y;const n=$(`.tile[data-id="${CSS.escape(String(id))}"]`,wall);if(n)n.focus({preventScroll:true});});
  chips.addEventListener("click",e=>{const b=e.target.closest("button");if(!b)return;if("up"in b.dataset)return file.click();
   if("none"in b.dataset){out=[];return d.close();}f=b.dataset.f;shown=120;bd.scrollTop=0;draw();});
  file.onchange=async()=>{const n=file.files.length;if(!n)return;toast(`Uploading ${plural(n,"picture")}…`,{ms:60000});
   const ids=await uploadFiles(file.files);file.value="";toast(ids.length?`${plural(ids.length,"picture")} uploaded.`:"Nothing was uploaded.");ids.forEach(id=>libKeep(libItem(id)));
   if(max===1&&ids.length){out=[ids[0]];return d.close();}for(const id of ids)if(sel.length<max)sel.push(id);f="";draw();};
  const re=()=>draw();addEventListener("resize",re);const off=()=>{removeEventListener("resize",re);clearTimeout(lp);};
  draw();});}

 $$("a.back").forEach(b=>b.insertAdjacentHTML("afterbegin",ic("back")));
 // boxes as tall as their words. `field-sizing` does it in the style file; a browser without it (an older iPhone) gets it from here, also when
 // a box that was out of sight is shown
 const tall=el=>{el.style.height="auto";el.style.height=el.scrollHeight+"px";},GROW=window.ResizeObserver&&!CSS.supports("field-sizing","content")?new ResizeObserver(l=>l.forEach(({target:t})=>{const w=t.clientWidth;if(w&&t.__w!==w){t.__w=w;tall(t);}})):null;
 const grow=root=>{if(GROW)$$("textarea",root).forEach(t=>{GROW.observe(t);t.addEventListener("input",()=>tall(t));});};
 window.UI={$,$$,esc,plain,grow,calm,wide,plural,clock,about,day,ic,ring,small,tabs,open,sheet,sheetHTML,ask,askText,toast,choices,choose,optRow,ar,rows,rowH,peek,pick,isOpen:()=>up().length>0,closeAll:()=>up().reverse().forEach(d=>d.close())};
})();
