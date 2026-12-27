// ---- Make: the viewfinder, the five modes and the shutter: window.OMTMake (loaded after ui.js, before app.js) ----------------
// app.js and extend.js build the requests and hand each mode's panel over with OMTMake.panel(). This file shows what a render
// starts from, what the card is doing with it and what came out. A render is handed to the server and then followed by its job
// id (activity.js polls /api/jobs for the whole page), so a locked phone, a reload or a lost connection loses nothing.
(()=>{
 const {$,$$,esc,ic,ring,calm,wide,clock,plural,about}=UI;

 /* sums */
 const waits=j=>/^queued/i.test(j.phase||"");
 const dims=s=>{const m=/^(\d+)\s*[x×]\s*(\d+)$/.exec(s||"");return m?[+m[1],+m[2]]:null;};
 // what the viewfinder follows: a batch this device sent, else the picture or clip on the card (films have their own page)
 const follows=j=>/^(image|video|extend)$/.test(j.kind)&&!/^film-/.test(j.id);   // what develops here; Make also tells how it ended
 const group=(d,sent)=>{const run=(d.running||[]).filter(follows);if(!run.length)return null;
  const by=Object.fromEntries([...(d.recent||[]),...run].map(j=>[j.id,j])),on=run.find(j=>!waits(j)),has=(b,j)=>!!j&&b.jobs.includes(j.id);
  const b=sent.find(b=>has(b,on))||sent.find(b=>run.some(j=>has(b,j))),lead=b?run.find(j=>has(b,j)&&!waits(j)):on||run[0];
  const size=b&&b.w?[b.w,b.h]:dims(lead&&lead.size),cells=(b?b.jobs:[lead.id]).map(id=>{const j=by[id];
   const s=!j?"wait":j.status==="running"?(waits(j)?"wait":"run"):j.status==="done"?"done":"fail";return{id,state:s,file:j&&s==="done"&&j.file||null};});
  while(b&&cells.length<(b.n||0))cells.push({id:null,state:"wait",file:null});   // still being handed in
  return{id:b?b.id:lead.id,mode:b?b.mode:null,kind:lead?lead.kind:null,lead:lead?lead.id:null,ar:size?Math.round(size[0]/size[1]*1e4)/1e4:1,cells};};
 // seconds for n renders on this box, from its own timings (/api/timings); null when this model was never timed
 const secs=(t,o,n)=>{const k=t&&t.models&&t.models[o.model];if(!k||!k.per)return null;
  return k.per*(o.steps||1)*o.w*o.h*(o.frames||1)/1e6*n+(t.warm===o.model?0:k.load||0);};
 // seconds a running job still needs; null when nothing is known yet. A film's steps are seconds or minutes long: only the server knows
 const left=(t,j,now)=>{if(j.kind==="film")return j.left_s??null;const d=dims(j.size),been=Math.max(0,now-(j.began||j.started||now)),f=j.total>0?Math.min(1,(j.step||0)/j.total):0;
  const all=d&&j.steps?secs({...t,warm:j.model},{model:j.model,w:d[0],h:d[1],steps:j.steps,frames:j.frames},1):null;
  if(all!=null)return f>0?all*(1-f):Math.max(1,all+(t.warm===j.model?0:t.models[j.model].load||0)-been);
  return f>0?been*(1-f)/f:null;};
 // the seeds of a batch: the typed list, else the typed seed and the ones after it, else random
 const seeds=(one,list,n,rnd=()=>Math.floor(Math.random()*2**31))=>{const b=String(list||"").split(",").map(s=>s.trim()).filter(Boolean).map(Number);
  if(b.length)return b;const s=String(one??"").trim();return Array.from({length:Math.max(1,n||1)},(_,i)=>s===""?rnd():+s+i);};
 // what in a Seed box (one seed, or a list of them) is none: letters, a part of a number, more digits than are kept exactly; "" when all are fine
 const seedFault=t=>String(t??"").split(",").map(s=>s.trim()).find(s=>s&&!/^\d{1,15}$/.test(s))||"";
 // a clip's size: the model's own number of pixels in the wanted shape, in steps of 64
 const clipSize=(d,ar,how)=>{const W=d.width||1024,H=d.height||576,big=Math.max(W,H),low=Math.min(W,H);
  const want=how==="square"?1:how==="wide"?16/9:how==="tall"?9/16:Math.min(16/9,Math.max(9/16,ar||W/H)),near=(a,b)=>Math.abs(Math.log(a/b))<.05;
  if(big>low&&near(want,big/low))return[big,low];if(big>low&&near(want,low/big))return[low,big];   // its own size, or that turned on its side
  let best=null;for(let w=256;w<=2048;w+=64)for(let h=256;h<=2048;h+=64){const c=2*Math.abs(Math.log(w/h/want))+Math.abs(Math.log(w*h/(W*H)));if(!best||c<best[0]-1e-9)best=[c,w,h];}
  return[best[1],best[2]];};
 // n pictures of one shape inside W×H: the number of columns that makes each of them largest
 const columns=(n,ar,W,H)=>{let best=[0,1];for(let c=1;c<=n;c++){const r=Math.ceil(n/c),h=Math.min(H/r,W/c/ar);if(h>best[0]+.01)best=[h,c];}return best[1];};
 // what the server says to Stop, one answer per job: what went wrong, or "" when it was told (the page says so once the job has ended);
 // a job that ended just before the tap is no error
const stopLine=l=>{const bad=l.find(r=>!r.ok&&!/not running/.test(r.error||""));return bad?UI.plain(bad.error)||"Could not stop it.":l.length&&l.every(r=>!r.ok)?"It had just finished.":"";};
 // when a stopped batch has ended: n of its pictures were ready
 const stopped=(n,of)=>n>=of?"It had just finished.":n?`Stopped. ${n} of ${of} ${n===1?"was":"were"} ready.`:"Stopped.";
 // a batch came out, and this page's list has nothing of it. off: the list could not be read
 const unseen=(done,off)=>done.some(j=>j.hidden)?" It went into a hidden stack.":off?" It is safe in the Library.":"";
 // a batch that was being handed in when the page was closed or the line went: those of its jobs the server has (in its list, or made already),
 // or null when its list no longer goes back to that moment. now: this phone's clock, which may differ from the server's
 const arrived=(b,d,lib,now)=>{const l=d.recent||[],on=new Set([...(d.running||[]),...l].map(j=>j.id)),at=b.t/1000+d.now-now/1000;
  return l.length<40||l.some(j=>j.started<at)?b.jobs.filter(id=>on.has(id)||lib.some(i=>i.job===id)):null;};
 const cutLine=(n,of,clip,old)=>n<of?`${n} of ${old?"your earlier ":""}${of} pictures did not reach the server.`:`Your ${old?"earlier ":""}${of>1?of+" pictures":clip?"clip":"picture"} did not reach the server.${old?"":" Try again."}`;   // old: you made another since
/* end sums */

 // short names for the models this box can have: [name, what it is good for, shown first]. Anything else keeps its own label.
 const NAMES={"qwen-mzqv-v41-t8":["Qwen 2.1 Turbo","Fast, knows mzqv",1],"qwen-mzqv-v41":["Qwen 2.1","Closest likeness, finest detail",1],"zimage-turbo":["Z-Image Turbo","Fastest, no pictures to follow",1],
  "qwen-omni-8":["Qwen Omni Turbo","Fast, no character built in",1],"qwen-omni-35":["Qwen Omni","Fine detail, no character built in",1],"qwen-mzqv-v41-cam":["Qwen 2.1 Camera","Moves the camera around the person"],
  "qwen-mzqv-v4":["Qwen v4","mzqv v4, 35 steps"],"qwen-mzqv-v4-s80":["Qwen v4 at 80%","mzqv v4, lighter, 35 steps"],"qwen-mzqv":["Qwen solo","The first mzqv reference, 35 steps"],"qwen-mzqv-v3":["Qwen v3","mzqv v3, 35 steps"],
  "qwen-mzqv-v4-cam":["Qwen v4 Camera","Moves the camera, mzqv v4"],"qwen-mzqv-v3-cam":["Qwen v3 Camera","Moves the camera, mzqv v3"],zimage:["Z-Image","The base model, 50 steps"],
  fastpan2:["FastPAN2","Sharpest at this speed, with sound",1],"h3-hyperflow":["HyperFlow H3","Follows the action best, with sound",1],"h3-fast":["H3 Turbo","Fastest with sound",1],ltx25:["LTX 2.5","Longer clips, with sound",1],
  "pika-flex":["Pika Flex","Start and end picture, with sound",1],"pika-flex-ref":["Pika Cast","Up to 4 pictures of the cast, with sound"],"wan22-rapid":["Wan 2.2 Rapid","Quick, no sound",1],framepack:["FramePack F1","Holds still over long clips, no sound",1],"qwen-extend":["Qwen outpaint","Private use only"],
  h3:["MiniMax H3","8 steps, with sound"],h3eros:["10Eros Max","MiniMax H3, NSFW, with sound"],h3sulphur:["Sulphur 3","MiniMax H3, NSFW, with sound"]};
 const FIRST={picture:"qwen-mzqv-v41-t8",edit:"qwen-mzqv-v41-t8",angles:"qwen-omni-35",clip:"fastpan2"};   // until this device has picked one
 const short=id=>NAMES[id]?NAMES[id][0]:id&&(modelById(id)||{}).label||id||"";

 const MODES=[["extend","Extend"],["edit","Edit"],["picture","Picture"],["clip","Clip"],["angles","Angles"]];
 const WORK={edit:"This picture will change",clip:"The clip starts from this picture",angles:"Four views of this person"};
 const DOING={extend:["Extending the picture","Picture"],edit:["Making the edit","Edit"],picture:["Making the picture","Picture"],clip:["Making the clip","Clip"],angles:["Making the view","View"]};

 // this device's last choices, and the ids of what it sent. No words of a prompt are kept here.
 const mem=(k,d)=>{try{return JSON.parse(localStorage.getItem(k))??d;}catch(e){return d;}},keep=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v));}catch(e){}};
 const P=Object.assign({mode:"picture",model:{},w:832,h:1216,n:4,len:null,cshape:"like"},mem("omt_make",{})),saveP=()=>keep("omt_make",P);
 let SENT=mem("omt_sent",[]);if(!Array.isArray(SENT))SENT=[];const saveS=()=>keep("omt_sent",SENT=SENT.slice(-20));
 if(!MODES.some(m=>m[0]===P.mode))P.mode="picture";

 // cur: what is centred ("dev" = the render in progress); base: the last picture that was; fresh: what just came out
 const S={cur:null,base:null,told:null,fresh:null,g:null,d:null,at:0,t:null,key:"",up:false,hold:null,landing:false,stop:null,away:false,tried:0};
 const PANEL={},el=s=>$("#p-make "+s),on=()=>document.body.dataset.page==="make";
 const isPic=i=>!!i&&i.kind==="image",item=id=>!id||id==="dev"?null:libItem(id),newest=()=>state.library.find(isPic)||null;
 const base=()=>{const c=item(S.cur),b=item(S.base);return isPic(c)?c:isPic(b)?b:newest();};
 const see=()=>OMTPriv.unlocked||!OMTPriv.hiding;

 // ---- the skeleton (index.html holds the boxes) ----
 function build(){const p=$("#p-make");if(p.dataset.built)return;p.dataset.built=1;
  $(".modes",p).innerHTML=MODES.map(([k,t])=>`<button type="button" role="tab" id="mt-${k}" aria-controls="mk-${k}" data-m="${k}">${t}</button>`).join("");
  p.addEventListener("click",e=>{const t=e.target,b=t.closest("[data-do]"),m=t.closest(".modes [data-m]"),f=t.closest(".reel figure"),x=t.closest("[data-clear]");
   if(m)mode(m.dataset.m);else if(x){const w=document.getElementById(x.dataset.clear);OMTPriv.clearRef(w);w.value="";w.dispatchEvent(new Event("input",{bubbles:true}));w.focus();}else if(b&&ACT[b.dataset.do])ACT[b.dataset.do](b);else if(f)tap(f);});
  const r=$(".reel",p);let rt;r.addEventListener("scroll",()=>{clearTimeout(rt);rt=setTimeout(settle,110);},{passive:true});
  r.addEventListener("keydown",e=>{const d={ArrowRight:1,ArrowLeft:-1}[e.key];if(d){e.preventDefault();step(d);}else if(e.key==="Enter"&&e.target===r){e.preventDefault();const f=figure(S.cur);if(f)tap(f);}});
  r.addEventListener("error",e=>{const f=e.target.closest&&e.target.closest("figure");if(f&&f.dataset.id!=="dev")late(e.target);},true);
  ["load","loadeddata"].forEach(k=>r.addEventListener(k,e=>{const p=e.target;if(!p.dataset.late)return;delete p.dataset.late;
   if(k==="load")$$("video",r).forEach(v=>{v.poster=v.poster;});},true));   // the pictures of the clips were asked for in the same moment
  // the strip of modes: a tap, a swipe, or the arrow keys
  const md=$(".modes",p);let mt,touch=0;["pointerdown","touchstart"].forEach(k=>md.addEventListener(k,()=>touch=1,{passive:true}));
  md.addEventListener("scroll",()=>{clearTimeout(mt);mt=setTimeout(()=>{if(!touch||wide.matches)return;touch=0;const c=md.getBoundingClientRect(),x=c.left+c.width/2,b=$$("button",md).sort((a,z)=>off(a,x)-off(z,x))[0];if(b)mode(b.dataset.m);},140);},{passive:true});
  md.addEventListener("keydown",e=>{const d={ArrowRight:1,ArrowLeft:-1}[e.key];if(!d)return;e.preventDefault();const i=MODES.findIndex(m=>m[0]===P.mode),n=MODES[(i+d+MODES.length)%MODES.length][0];mode(n);$("#mt-"+n).focus({preventScroll:true});});
  // Extend draws its frame over the reel: a swipe there still goes to the next picture
  const cv=$(".canvas",p);let x0=null;cv.addEventListener("pointerdown",e=>{x0=e.clientX;});cv.addEventListener("pointerup",e=>{if(x0!=null&&Math.abs(e.clientX-x0)>40)step(e.clientX<x0?1:-1);x0=null;});
  const up=$("#mk_up",p);up.onchange=async()=>{const n=up.files.length;if(!n)return;UI.toast(`Uploading ${plural(n,"picture")}…`,{ms:60000});const ids=await uploadFiles([...up.files]);up.value="";UI.toast(ids.length?`${plural(ids.length,"picture")} uploaded.`:"Nothing was uploaded.");if(ids.length)use(ids[0]);};
  document.addEventListener("close",e=>{if(e.target.closest&&e.target.closest("#p-make"))soon();},true);   // a sheet closed: its words show in the bar
  document.addEventListener("keydown",e=>{if(e.key!=="Enter"||!(e.ctrlKey||e.metaKey)||!on())return;const b=shutter();if(b&&!b.disabled){e.preventDefault();UI.closeAll();b.click();}});
  addEventListener("resize",()=>{if(!on())return;S.key="";reel("auto");middle("auto");});
  wide.addEventListener("change",()=>UI.closeAll());times();}
 // a picture that did not arrive: the library is asked once whether it is still there (deleted or hidden, it leaves the reel with that answer),
 // and the picture itself again, a little later each time. A clip is only fetched when it plays, so the one in the middle is started again
 function late(p){const n=+p.dataset.late||0;if(!n&&!p.dataset.late&&!(Date.now()-late.t<2000)){late.t=Date.now();refreshLib();}
  if(n>5||p.dataset.late==="over"){p.dataset.late="over";return;}
  p.dataset.late=n+1;setTimeout(()=>{if(!p.isConnected)return;if(p.localName!=="video")p.src=p.src;
   else{p.load();if(p.parentElement.classList.contains("on"))p.play().catch(()=>{});else delete p.dataset.late;}},1500*2**n);}
 // two quick taps are one: a finger that bounces would hand the same thing in twice
 function oneTap(c){let last=-1e4;c.addEventListener("click",e=>{if(!e.target.closest("[data-shutter]"))return;if(e.timeStamp-last<700){e.stopImmediatePropagation();e.preventDefault();}else last=e.timeStamp;},true);}
 const off=(e,x)=>{const r=e.getBoundingClientRect();return Math.abs(r.left+r.width/2-x);};
 const middle=how=>{const m=el(".modes"),b=$("#mt-"+P.mode);if(m&&b&&!wide.matches)m.scrollTo({left:b.offsetLeft+b.offsetWidth/2-m.clientWidth/2,behavior:calm.matches?"auto":how||"smooth"});};
 const times=async()=>{try{S.t=await(await fetch("/api/timings",{cache:"no-store"})).json();}catch(e){}if(on())lens();};

 // ---- one mode's panel: the words, three choices, and the row with the shutter ----
 const panelHTML=(m,o)=>`<div class="card panel" id="mk-${m}" data-m="${m}" role="tabpanel" aria-labelledby="mt-${m}">
  <button type="button" class="say${o.fixed?" fixed":""}" data-sheet="${o.words}"><span></span></button>
  <div class="cells">${o.cells.map(([t,sheet])=>`<button type="button"${sheet?` data-sheet="${sheet}"`:""}><small>${t}</small><b data-cut></b></button>`).join("")}</div>
  <p class="busy" id="${o.busy}" role="status"></p>
  <div class="shoot"><span class="side">${o.left||""}</span>${o.go}<span class="side"><button type="button" class="tun" data-sheet="${o.fine}"><i class="rnd">${ic("tune")}</i><span>Fine tune</span></button></span></div>
  ${o.sheets}</div>`;
 // o: {words, text?, cells, tap?, go, steps, cost, tuned, left?, onLeft?, canvas?, onBase?}: functions read at drawing time
 function panel(m,o){PANEL[m]=o;const c=$("#mk-"+m);oneTap(c);$("[data-shutter]",c).innerHTML=`<span class="lens"></span><strong></strong><small></small>`;
  $$(".cells button",c).forEach((b,i)=>{if(o.tap&&o.tap[i])b.addEventListener("click",()=>o.tap[i](b));});
  const l=$("[data-left]",c);if(l)l.addEventListener("click",()=>o.onLeft());
  ["input","change","click"].forEach(k=>c.addEventListener(k,soon));}
 let st=null;const soon=()=>{clearTimeout(st);st=setTimeout(()=>{if(on()){deck();canvas();cap();}},0);};
 const shutter=()=>$(`#mk-${P.mode} [data-shutter]`);
 const pile=its=>`<i class="pile">${its.map(i=>`<span class="thumb sel"><img src="${esc(i.thumb||i.b64)}" alt=""></span>`).join("")}</i>`;
 const put=(e,h)=>{if(e&&e._h!==h){e._h=h;e.innerHTML=h;}};
 function deck(){const p=PANEL[P.mode],c=$("#mk-"+P.mode);if(!p||!c)return;const w=p.words&&$(p.words),t=p.text?p.text():w.value.trim()||(OMTPriv.ref(w)?w.placeholder:"");
  const say=$(".say",c);put(say.firstElementChild,esc(t||w&&w.placeholder||""));say.classList.toggle("empty",!t);
  $$("[data-clear]",c).forEach(b=>{b.hidden=!t||!w;});const v=p.cells();$$(".cells button",c).forEach((b,i)=>put(b.lastElementChild,esc(v[i])));
  const lb=$("[data-left]",c),l=p.left&&p.left();if(lb&&l){lb.hidden=!!l.off;put(lb,(l.items.length?pile(l.items):`<i class="rnd">${ic("plus")}</i>`)+`<span>${esc(l.label)}</span>`);}
  $(".tun .rnd",c).classList.toggle("set",!!p.tuned());put($("[data-shutter] strong",c),esc(p.go()));lens();}
 // seconds until the card is free; 0 when it is, null when some of it is not known
 const nowS=()=>S.d?S.d.now+(Date.now()-S.at)/1000:0;
 // what holds the card or waits for it. Not a film itself: its steps do, and what waits here goes before its next one
 const jobsOn=()=>S.d?S.d.running.filter(j=>!/^(direct|write|rewrite|evolve|order|describe|fable|meld-write|movie|film)$/.test(j.kind)):[];
 function wait(){let s=0;for(const j of jobsOn()){const b=SENT.find(b=>b.jobs.includes(j.id)),x=waits(j)?b&&b.sec:left(S.t,j,nowS());if(x==null)return null;s+=x;}return s;}
 function lens(){const p=PANEL[P.mode],b=shutter();if(!p||!b)return;const js=jobsOn(),j=js.find(x=>!waits(x)),c=p.cost(),s=js.length?wait():c&&secs(S.t,c,c.n||1);let n=p.steps()||8,lit=n;
  if(js.length){n=j&&j.total||n;lit=j&&j.total?j.step||0:0;const x=j&&!j.total&&left(S.t,j,nowS()),all=x&&x+(nowS()-(j.began||j.started));if(all)lit=Math.floor(n*(1-x/all));}
  put(b.firstElementChild,ring(Math.min(50,n),lit));b.firstElementChild.classList.toggle("busy",!!js.length);
  put(b.lastElementChild,js.length?s==null?`after ${plural(js.length,"job")}`:`starts in ${clock(s)}`:s?about(s):"");}
 // the line above the shutter: what is wrong or being sent
 function say(m,t,bad){const b=$(`#mk-${m} .busy`);if(b){b.textContent=t||"";b.classList.toggle("bad",!!bad);}}

 // ---- the reel ----
 const NEW=24;
 function list(){const ok=P.mode==="picture"||P.mode==="clip"?i=>isPic(i)||i.kind==="video":isPic,l=state.library.filter(ok).slice(0,NEW);
  for(const id of[S.base,S.cur]){const it=item(id);if(it&&ok(it)&&!l.some(x=>x.id===it.id))l.unshift(it);}return l;}   // an older one that was picked goes first
 const big=it=>it.server&&isPic(it)?it.thumb+"?big=1":it.b64;
 const shape=it=>isPic(it)&&P.mode==="clip"&&PANEL.clip?PANEL.clip.shape(it):UI.ar(it);   // a clip cuts its picture to its own shape: show that
 const fig=it=>`<figure data-id="${esc(it.id)}"${it.file&&state.smoked.has(it.file)?' class="smk"':""} style="--ar:${shape(it).toFixed(4)}">${isPic(it)?`<img src="${esc(it.thumb||it.b64)}" alt="Picture" draggable="false">`:`<video src="${esc(it.b64)}" poster="${esc(it.thumb||"")}" muted loop playsinline preload="none" aria-label="Clip"></video>`}</figure>`;
 function devFig(g){const f=el(".finder"),n=g.cells.length,c=columns(n,g.ar,f.clientWidth,f.clientHeight),r=Math.ceil(n/c);
  return`<figure class="dev" data-id="dev" style="--ar:${(g.ar*c/r).toFixed(4)};--c:${c}">${g.cells.map(()=>`<span class="cell"></span>`).join("")}<span class="gauge"></span></figure>`;}
 const figure=id=>$$("#p-make .reel figure").find(f=>f.dataset.id===String(id));
 function reel(how="auto"){const r=el(".reel");if(!r||!on())return;const l=list(),g=S.g,empty=!l.length&&!g;
  el(".finder").classList.toggle("empty",empty);const no=el(".finder>.none");no.hidden=!empty||!S.up;
  if(empty){r.innerHTML="";S.key="";put(no,state.libOff?`<p>Can't reach the server. Your pictures are safe on it.</p><button type="button" class="chip" data-do="again">Try again</button>`
   :`<p>No pictures yet. Say what you want to see and press the gold button, or start from a picture of your own.</p><button type="button" class="chip" data-do="upload">${ic("up")}Upload a picture</button>`);return now();}
  if(S.cur==="dev"&&!g||S.cur!=="dev"&&!l.some(i=>i.id===S.cur))S.cur=null;if(S.cur==null)S.cur=g?"dev":l[0].id;
  const key=JSON.stringify([g&&[g.id,g.cells.length,g.ar],l.map(i=>[i.id,shape(i).toFixed(3),i.file&&state.smoked.has(i.file)])]);
  if(key!==S.key){S.key=key;r.innerHTML=(g?devFig(g):"")+l.map(fig).join("");}
  show(S.cur,how);beat();}
 function show(id,how="smooth"){const r=el(".reel"),f=figure(id);if(!f)return;S.cur=id==="dev"?"dev":lid(id);const it=item(S.cur);if(isPic(it))setBase(it);
  r.scrollTo({left:f.offsetLeft+f.offsetWidth/2-r.clientWidth/2,behavior:calm.matches||how==="auto"?"auto":"smooth"});now();}
 function settle(){const r=el(".reel");if(!r||!on()||r.classList.contains("off"))return;const c=r.getBoundingClientRect(),f=$$("figure",r).sort((a,b)=>off(a,c.left+c.width/2)-off(b,c.left+c.width/2))[0];
  if(f&&f.dataset.id!==String(S.cur)){S.cur=f.dataset.id==="dev"?"dev":lid(f.dataset.id);const it=item(S.cur);if(isPic(it))setBase(it);now();}}
 function setBase(it){if(S.base===it.id)return;S.base=it.id;if(S.fresh!==it.id)S.fresh=null;}
 const tell=()=>{const b=base(),id=b?b.id:null;if(S.told===id)return;S.told=id;Object.values(PANEL).forEach(p=>p.onBase&&p.onBase(b));};   // the picture to work from is another one
 function now(){const all=$$("#p-make .reel figure"),i=all.findIndex(f=>f.dataset.id===String(S.cur));
  all.forEach((f,k)=>{const at=k===i,v=$("video",f);f.classList.toggle("on",at);if(v){if(at&&!calm.matches&&!f.classList.contains("smk"))v.play().catch(()=>{});else v.pause();}
   const im=$(":scope>img",f),it=Math.abs(k-i)<2&&im&&!im.dataset.big&&item(lid(f.dataset.id));if(it){im.dataset.big=1;const x=new Image();x.onload=()=>{im.src=x.src;};x.src=big(it);}});   // the full picture only where it is looked at
  tell();canvas();cap();deck();}
 const step=d=>{const f=$$("#p-make .reel figure"),i=f.findIndex(x=>x.dataset.id===String(S.cur)),n=f[Math.min(f.length-1,Math.max(0,i+d))];if(n)show(n.dataset.id);};
 function tap(f){const id=f.dataset.id;if(id!==String(S.cur))return show(id);
  if(id==="dev"){const ids=S.g.cells.map(c=>c.id).filter(Boolean);if(!(S.g.lead&&window.OMTShow&&OMTShow.reopenMini([S.g.lead,...ids])))location.hash="#/activity";return;}
  const l=list(),i=l.findIndex(x=>String(x.id)===id);if(window.openViewer)openViewer(l,Math.max(0,i),{from:f});}
 // Extend draws the picture inside its new shape, over the reel
 function canvas(){const p=PANEL[P.mode],c=el(".canvas"),b=S.cur!=="dev"&&base(),yes=!!(p&&p.canvas&&b&&b.id!==S.fresh);el(".reel").classList.toggle("off",yes);c.hidden=!yes;if(yes)p.canvas(c,b);
  // what a render starts from, when something else is in the middle
  const f=el(".from"),x=P.mode!=="picture"&&S.up&&!isPic(item(S.cur))&&base();f.hidden=!x;if(x)put(f,`<img src="${esc(x.thumb||x.b64)}" alt="">Starts from this`);}

 // ---- the line under it ----
 const OWN=/^(mzqv,\s*|<qma>\s*|Keep the exact composition, camera angle, framing and layout of the first image\.\s*|Using the second image, do this:\s*|(?:Image|Reference) \d+ is [^.]*\.\s+(?=\S))+/i;   // what OMT put in front
 const words=it=>it.source==="upload"||/^up_/.test(it.file||"")?"Your own picture":(OMTPriv.unlocked||!OMTPriv.hiding)&&it.prompt?String(it.prompt).replace(OWN,"").split(/[,.\n]/).map(s=>s.trim()).find(s=>s.length>8)||String(it.prompt).trim():short(it.model);
 function cap(){const c=el(".cap"),it=item(S.cur),g=S.g,m=P.mode;if(!c)return;const done=it&&it.id===S.fresh;let h="";
  if(S.cur==="dev"&&g){const [one,w]=DOING[g.mode]||DOING[g.kind==="video"?"clip":g.kind==="extend"?"extend":"picture"],n=g.cells.length,k=g.cells.filter(c=>c.state==="done"||c.state==="fail").length+1,s=remain(g);
   h=`<span class="t">${g.lead||k>1?n>1?`${w} ${Math.min(n,k)} of ${n}`:one:jobsOn().some(j=>!waits(j))?"Waiting for its turn":"Starting"}</span>${s==null?"":`<span class="gold">${clock(s)} left</span>`}<button type="button" class="txt" data-do="stop">Stop</button>`;}
  else if(it&&it.kind==="video")h=OMTVerdict(it,{fresh:done});
  else if(it){const work=WORK[m]||PANEL[m]&&PANEL[m].cap&&PANEL[m].cap();h=work?`<span class="t">${done?"Done. Work on this one next, or":esc(work)}</span><button type="button" class="txt" data-do="choose">${done?"choose another":"Choose another"}</button>`:`<span class="t" data-cut>${esc(words(it))}</span>`;}
  put(c,h);}
 // seconds until the batch in the frame is finished; null when that is not known
 function remain(g){const j=S.d&&S.d.running.find(x=>x.id===g.lead),b=SENT.find(b=>b.id===g.id),a=j&&left(S.t,j,nowS());if(a==null)return null;const n=g.cells.filter(c=>c.state==="wait").length;
  if(!n)return a;const d=dims(j.size),one=b&&b.sec||d&&secs({...S.t,warm:j.model},{model:j.model,w:d[0],h:d[1],steps:j.steps,frames:j.frames},1)||(j.step?(nowS()-(j.began||j.started))*j.total/j.step:null);return one==null?null:a+n*one;}
 function beat(){const f=figure("dev"),g=S.g;if(!f||!g)return;const j=S.d&&S.d.running.find(x=>x.id===g.lead),part=j&&j.total?Math.min(1,(j.step||0)/j.total):0;
  g.cells.forEach((c,i)=>{const e=f.children[i];if(!e||!e.classList.contains("cell"))return;const run=c.id&&c.id===g.lead,src=c.file&&/\.(png|jpe?g|webp)$/i.test(c.file)?`/api/thumb/${encodeURIComponent(c.file)}?big=1`:run&&j&&j.preview||"";
   if(e._s!==src){e._s=src;if(!src)e.innerHTML="";else{const im=e.firstElementChild||e.appendChild(new Image());im.alt="";im.src=src;}}
   e.classList.toggle("run",!!run&&!c.file);e.classList.toggle("fail",c.state==="fail");e.style.setProperty("--b",run&&!c.file?((1-part)*16).toFixed(1)+"px":"0px");});
  const s=j&&left(S.t,j,nowS()),n=j&&j.total||8,all=s!=null&&j&&!j.total?s+(nowS()-(j.began||j.started)):0;
  put(f.lastElementChild,ring(Math.min(50,n),j?j.total?j.step||0:all?Math.floor(n*(1-s/all)):0:0,9)+(s!=null?`<b>${clock(s)}</b>`:""));}

 // ---- what the card says (every poll of /api/jobs), and what came out ----
 addEventListener("omt:jobs",e=>{const d=S.d=e.detail;S.at=Date.now();if(S.landing)return;check();let g=group(d,SENT);
  if(S.hold){const b=SENT.find(b=>b.id===S.hold),seen=b&&b.jobs.some(id=>[...d.running,...d.recent].some(j=>j.id===id));   // just sent: this answer may be from before
   if(!b||seen||Date.now()-b.t>20000)S.hold=null;else if(!g||g.id!==b.id)return;}
  if(state.libOff&&Date.now()-S.tried>4000||S.away&&el(".reel [data-late]")){S.tried=Date.now();S.key="";refreshLib();}S.away=false;   // it could not be reached: ask again for what is missing
  const was=S.g;if(was&&(!g||g.id!==was.id))return land(was);
  S.g=g;if(!on())return;const f=figure("dev");if(!g!==!f||f&&f.querySelectorAll(".cell").length!==g.cells.length){S.key="";reel("auto");}else{beat();cap();lens();}
  if(S.jump&&g){if(g.id===S.jump){S.cur="dev";reel("smooth");}S.jump=null;}});
 addEventListener("omt:jobs-error",()=>{S.away=true;});
 addEventListener("omt:finished",()=>{if(!S.g&&!S.landing){refreshLib();times();}});
 // it is on the screen already: open in the viewer, or in the Library sheet that made it
 const theirs=g=>{const p=document.body.dataset.page;return p==="activity"||!g.mode&&/^(film|optimize)$/.test(p);};   // Activity lists it; a beat or a Prompt Lab picture says so itself
 const inSight=(it,g)=>{const v=window.vwCurrent&&vwCurrent();return theirs(g)||!!(v&&v.id===it.id)||!!document.querySelector(".mk-back")&&g.cells.some(c=>/^mk/.test(c.id||""));};
 async function land(g){S.landing=true;const rec=(S.d.recent||[]).filter(j=>g.cells.some(c=>c.id===j.id)),bad=rec.filter(j=>j.status==="error"||j.status==="interrupted"),done=rec.filter(j=>j.status==="done"),n=done.length,ids=new Set(g.cells.map(c=>c.id));
  try{await refreshLib();}catch(e){}times();S.landing=false;S.g=group(S.d,SENT);const top=state.library.find(i=>i.job&&ids.has(i.job)),m=g.mode||P.mode,clip=g.kind==="video"||g.mode==="clip";
  const text=n?clip?`${n>1?plural(n,"clip"):"Clip"} ready${top&&top.faults&&top.faults.length?", and it needs a look":""}`:`${plural(n,"picture")} ready`:"";
  const seen=S.cur==="dev",halt=S.stop===g.id;if(halt){S.stop=null;UI.toast(stopped(n,g.cells.length));}
  if(seen){S.cur=top?top.id:null;if(top){S.fresh=top.id;if(isPic(top))S.base=top.id;}}else if(n&&top&&!halt&&!inSight(top,g))UI.toast(text,{action:"Show",run:()=>use(top.id)});
  if(n&&!top)UI.toast(text+"."+unseen(done,state.libOff));
  say(m,bad.length?`${n?`${n} of ${g.cells.length} made. `:"Not made: "}${UI.plain(bad[0].error)||"Something went wrong"}`:"",1);if(bad.length&&!on()&&!theirs(g))UI.toast(clip?"The clip was not made.":"A picture was not made.",{action:"See",run:()=>{location.hash="#/activity";}});
  S.key="";reel("auto");if(clip&&top&&!top.faults)[2500,8000].forEach(ms=>setTimeout(()=>{const i=item(top.id);if(i&&!i.faults)refreshLib();},ms));}   // the quick check reads a new clip in a few seconds

 // ---- handing a batch in: batch() before the first job, add() for each, sent() when the last one is in ----
 // going: until the server has answered. A page that is closed before that finds out later what arrived (check)
 const handing=new Set();
 function batch(id,m,o){SENT.push({id,mode:m,jobs:[],t:Date.now(),going:1,...o});saveS();handing.add(id);S.hold=id;S.jump=null;
  if(S.g||jobsOn().length){S.jump=S.g?null:id;S.queued=id;}else{S.g={id,mode:m,kind:m==="clip"?"video":"image",lead:null,ar:o.w/o.h,cells:Array.from({length:o.n||1},()=>({id:null,state:"wait",file:null}))};S.cur="dev";S.key="";reel("smooth");}
  return id;}
 const add=(id,job)=>{const b=SENT.find(b=>b.id===id);if(b&&!b.jobs.includes(job)){b.jobs.push(job);saveS();}};
 const swap=(a,z)=>{const b=SENT.find(b=>b.jobs.includes(a));if(b){b.jobs[b.jobs.indexOf(a)]=z;saveS();}},drop=job=>{const b=SENT.find(b=>b.jobs.includes(job));if(b){b.jobs=b.jobs.filter(x=>x!==job);saveS();}};
 function sent(id,lost){handing.delete(id);const b=SENT.find(b=>b.id===id);if(!b||lost)return;delete b.going;b.n=b.jobs.length;if(!b.n)SENT=SENT.filter(x=>x!==b);saveS();
  if(!b.n){if(S.hold===id)S.hold=null;if(S.g&&S.g.id===id){S.g=null;S.key="";reel("auto");}return;}   // nothing was accepted
  if(S.queued===id){S.queued=null;const n=jobsOn().length;UI.toast(`Queued${n?` after ${plural(n,"job")}`:""}.`,{action:"See",run:()=>{location.hash="#/activity";}});}}
 function check(){if(!S.d||!S.up)return;for(const b of SENT.filter(b=>b.going&&!handing.has(b.id)&&S.at-b.t>8000)){const got=arrived(b,S.d,state.library,S.at),of=b.n,old=b!==SENT[SENT.length-1];if(got)b.jobs=got;sent(b.id);
  if(got&&got.length<of){const t=cutLine(of-got.length,of,b.mode==="clip",old);say(b.mode,t,1);UI.toast(t,{ms:9000});}}}

 // ---- what a tap does ----
 const ACT={
  choose:async()=>{const b=base(),r=await UI.pick({title:"Choose a picture",chosen:b?[b.id]:[]});if(r&&r.length)use(r[0]);},
  prev:()=>step(-1),next:()=>step(1),from:()=>{const b=base();if(b)show(b.id);},upload:()=>$("#mk_up").click(),again:async()=>{await refreshLib();},
  stop:async()=>{const g=S.g;if(!g)return;const ids=g.cells.filter(c=>c.id&&(c.state==="run"||c.state==="wait")).map(c=>c.id).reverse();S.stop=g.id;UI.toast("Stopping…",{ms:60000});   // the waiting ones first, so the next does not start
   const said=[];for(const id of ids){try{said.push(await post(`/api/jobs/${encodeURIComponent(id)}/cancel`,{}));}catch(e){said.push({ok:false,error:"Can\u2019t reach the server."});}}const t=stopLine(said);if(t){S.stop=null;UI.toast(t);}if(window.omtJobsKick)omtJobsKick(100);},
  mark:async b=>{const it=item(lid(b.dataset.id)),k=b.dataset.k||null;if(it&&await OMTMark([it],k)){it.mark=k;cap();}}};

 // ---- choices ----
 // a model: its short name, what it is good for, and how long one takes here
 function chooseModel(sel,cost,other){const all=[...sel.options],at=sel.selectedIndex,main=all.filter(o=>(NAMES[o.dataset.id]||[])[2]),rest=all.filter(o=>!main.includes(o));
  const row=o=>{const id=o.dataset.id,N=NAMES[id],own=o.value==="__custom__",d=(id&&modelById(id)||{}).defaults||{},s=id&&S.t&&cost?secs({...S.t,warm:id},{model:id,steps:d.steps,...cost(d,id)},1):null;
   return UI.optRow({attr:`data-i="${o.index}"`,name:N?N[0]:own?"Another model":o.textContent,note:N?N[1]:own?"Type its Hugging Face name":"",right:s==null?"":s<90?`${Math.max(1,Math.round(s))} s`:`${Math.round(s/60)} min`},o.index===at);};
  const d=UI.sheet({title:"Model",body:main.map(row).join("")+(rest.length?main.length?`<details class="fold"${rest.includes(all[at])?" open":""}><summary>More models</summary>${rest.map(row).join("")}</details>`:rest.map(row).join(""):"")});
  d.addEventListener("click",e=>{const b=e.target.closest("[data-i]");if(!b)return;const own=all[+b.dataset.i].value==="__custom__";d.close();UI.choose(sel,+b.dataset.i);if(own&&other)openTo(other);});}
 function chooseNum(sel,title,note=""){const d=UI.sheet({title,body:`${note?`<p class="sub">${esc(note)}</p>`:""}<div class="nums">${[...sel.options].map(o=>`<button type="button" data-i="${o.index}" aria-pressed="${o.selected}">${esc(o.textContent)}</button>`).join("")}</div>`});
  d.addEventListener("click",e=>{const b=e.target.closest("[data-i]");if(b){d.close();UI.choose(sel,+b.dataset.i);}});}
 const flip=sel=>UI.choose(sel,sel.selectedIndex?0:1);
 // something in a Seed box that is none (a number box hides it: badInput): said, and the box opened. true: nothing is sent
 function badSeed(m,...boxes){for(const q of boxes){const f=$(q),no=f.validity&&f.validity.badInput,x=no?"":seedFault(f.value);if(!no&&!x)continue;
  const t=`${x?`\u201c${x.length>24?x.slice(0,24)+"…":x}\u201d`:"That"} can\u2019t be a seed. Use a whole number, or leave the box empty for a random one.`;say(m,t,1);openTo(f);UI.toast(t,{ms:9000});return true;}return false;}
 // open the sheet a field is in (on a computer it is on the page already) and go to the field
 function openTo(f){f=typeof f==="string"?$(f):f;const d=f&&f.closest("dialog");if(d&&!(wide.matches&&d.classList.contains("inl")))UI.open(d);if(f)f.focus();}
 // the model this device used last, else the first choice for that mode
 function firstModel(m,sel){const o=[...sel.options],i=o.findIndex(x=>x.dataset.id&&x.dataset.id===P.model[m]),k=i>=0?i:o.findIndex(x=>x.dataset.id===FIRST[m]);if(k>=0)sel.selectedIndex=k;}
 const nameOf=sel=>{const o=sel.selectedOptions[0];return!o?"None":o.value==="__custom__"?"Another":short(o.dataset.id);};

 // ---- doors ----
 function mode(m){const p=$("#p-make");if(MODES.some(x=>x[0]===m)&&m!==P.mode){P.mode=m;S.fresh=null;saveP();}
  p.dataset.mode=P.mode;$$(".modes button",p).forEach(b=>{const yes=b.dataset.m===P.mode;b.setAttribute("aria-selected",yes);b.tabIndex=yes?0:-1;});
  if(on()){reel("auto");middle();}return P.mode;}
 // work on this one (from the Library, the viewer, an upload): it goes in the middle, however old it is
 async function use(id,m){const it=libItem(id)||(String(id).startsWith("s:")?libGuess(String(id).slice(2)):null);if(!it)return;if(isPic(it)&&!(it.w>0&&it.h>0)){const d=await imgDims(it.b64);it.w=d.w;it.h=d.h;}
  libKeep(it);S.cur=it.id;S.fresh=null;S.key="";if(isPic(it)){S.base=null;setBase(it);}if(m&&m!==P.mode){P.mode=m;saveP();}
  if(on()){mode(P.mode);}else location.hash="#/";}
 // every visit to the page: route() has shown it and the panels are built
 function visit(){build();if(el(".reel [data-late]"))S.key="";mode(P.mode);middle("auto");reel("auto");}
 document.addEventListener("omt:library",()=>{S.up=true;check();if(on()&&!S.landing)reel("auto");});
 document.addEventListener("omt:stacks",()=>{if(on()&&S.up)reel("auto");});
 addEventListener("omt:priv",()=>{if(on()){cap();deck();}});

 window.OMTMake={visit,follows,stopLine,mode,use,base:id=>id===undefined?base():(show(id),base()),running:()=>S.g,watching:()=>on()&&!!S.g,panel,panelHTML,say,batch,add,swap,drop,sent,chooseModel,chooseNum,flip,openTo,firstModel,nameOf,short,seeds,badSeed,clipSize,
  secs:(o,n=1)=>secs(S.t&&{...S.t,warm:o.model},o,n),timed:times,left:j=>S.t?left(S.t,j,nowS()):null,words,prefs:P,save:saveP,redraw:()=>{if(on()){S.key="";reel("auto");}},see};
})();
