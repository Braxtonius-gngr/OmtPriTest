// OMT library: the full-screen viewer (window.openViewer / closeViewer) and the Library tab (render.library).
// Loaded after app.js and uses its globals: $, $$, state, render, route, post, save, lid, libAct, idbAll, uploadBtn, wireUploads.
(()=>{
const {esc,ic,plural}=UI,PRE="/api/thumb/";
const RM=matchMedia("(prefers-reduced-motion: reduce)");
const SNAP=250,EASE="cubic-bezier(.22,1,.36,1)",GAP=24;   // swipe snap: 250 ms, soft curve, no overshoot
const fileOf=src=>{const s=String(src||""),k=s.indexOf("/out/");if(k<0)return null;const f=s.slice(k+5).split(/[?#]/)[0];
 try{return decodeURIComponent(f);}catch(e){return f;}};
const curRoute=()=>location.hash.replace(/^#\/?/,"").split("/")[0]||"image";
// hidden prompts (Task 8): the names of the stacks an item is in (Library search matches file, model and stack names)
const stackNames=it=>it&&it.file?(state.stacks||[]).filter(s=>!s.locked_out&&(s.items||[]).includes(it.file)).map(s=>s.name||""):[];
// what the quick check (backend/clipcheck.py) finds in a clip, in words. OMTFault(["cut",2.08]) -> "Jumps to another scene at 2.1 s"
const FAULTS={cut:"Jumps to another scene",freeze:"The picture freezes",flash:"A flash of light",black:"Goes black for a moment",pop:"Something pops in or out",unreadable:"The file can't be played"};
window.OMTFault=([k,t]=[])=>(FAULTS[k]||"Something looks wrong")+(k==="unreadable"||t==null?"":` at ${(+t).toFixed(1)} s`);
/* marks */
// good, bad, or neither (null) for items on the server: one request for all of them. The same tap twice is sent once; another answer for a file whose
// mark is still on its way (Undo right after Bad) goes out when that one is over, so the last tap is the last word
const marking=new Map();   // file -> {mark, over}: what is on its way for it
async function setMarks(items,mark){mark=mark||null;const l=items.filter(i=>i&&i.file&&i.server&&!(marking.has(i.file)&&marking.get(i.file).mark===mark)),files=l.map(i=>i.file);if(!files.length)return{ok:false,error:""};
 const before=files.filter(f=>marking.has(f)).map(f=>marking.get(f).over);let end,r;const me={mark,over:new Promise(ok=>{end=ok;})};files.forEach(f=>marking.set(f,me));if(before.length)await Promise.all(before);
 try{r=await post("/api/marks",{files,mark});}catch(e){r={ok:false,error:"Can't reach the server. The mark was not saved."};}files.forEach(f=>{if(marking.get(f)===me)marking.delete(f);});end();
 if(r&&r.ok){const here=new Set(r.files||files);l.forEach(i=>{if(here.has(i.file)&&!marking.has(i.file))i.mark=mark;});}return r||{ok:false,error:"The mark was not saved."};}   // (r.files: those still on the server, r.gone: how many are not)
const markedLine=(n,k,gone)=>`${n} marked ${k}.`+(gone?` ${gone} ${gone===1?"is":"are"} not there any more.`:"");
// Undo after marking several: each gets back the mark it had (was: in the same order)
async function marksBack(items,was,put){let ok=true;for(const k of["good","bad",null]){const l=items.filter((_,n)=>(was[n]||null)===k);if(l.length){const r=await put(l,k);ok=ok&&(r===true||!!r.ok);}}return ok;}
/* end marks */
// every list that holds these files hears about it (the wall, the reel, the count on the Library tab)
async function mark(items,k){const r=await setMarks(items,k),f=new Set(r.files||items.map(i=>i&&i.file));
 if(r.ok){for(const i of state.library)if(f.has(i.file))i.mark=k||null;document.dispatchEvent(new CustomEvent("omt:marked",{detail:{files:[...f],mark:k||null}}));refreshLib();}
 else if(r.error)UI.toast(r.error);return r.ok&&r;}
window.OMTMark=mark;
// what the check found in a clip and the two ways to answer it, or the answer with a way back. jump: the finding is a button that goes there
window.OMTVerdict=(it,{fresh,jump}={})=>{if(!it||!it.server)return"";const id=esc(it.id),f=it.faults||[],b=(k,i,t)=>`<button type="button" class="gb ${k}" data-do="mark" data-id="${id}" data-k="${k}">${ic(i)}${t}</button>`;
 if(it.mark)return`<span class="t">Marked ${it.mark==="good"?"good":"bad"}</span><button type="button" class="txt" data-do="mark" data-id="${id}" data-k="">Undo</button>`;
 const t=f.length?ic("flag")+esc(OMTFault(f[0]))+(f.length>1?`, and ${f.length-1} more`:""):it.faults?"No cuts, freezes or flashes found":fresh?"Checking it for faults…":"Not checked for faults";
 return(jump&&f.length?`<button type="button" class="why" data-act="fault">${t}</button>`:`<span class="why">${t}</span>`)+`<span class="judges">${b("bad","x","Bad")}${b("good","ok","Good")}</span>`;};
function goTo(name){const cur=curRoute();if(cur===name||(name==="image"&&!render[cur]))route();else location.hash=name==="image"?"#/":"#/"+name;}

// one list item -> what the viewer needs. Accepts {src} or library items ({b64,thumb,prompt,seed,ts,file,kind,id}).
function norm(it){it=it||{};const src=it.src||it.b64||"",file=it.file||fileOf(src);
 const id=it.id!=null?it.id:(file?"s:"+file:null);
 const lib=id!=null&&state.library.find(x=>String(x.id)===String(id))||{};
 const kind=it.kind||lib.kind||(/\.(mp4|webm|mov)([?#]|$)/i.test(src)?"video":"image"),from=k=>it[k]??lib[k];
 const when=it.ts||(it.t?it.t*1000:0)||lib.ts||null;
 return{...it,src,kind,file,id,prompt:it.prompt||lib.prompt||"",model:it.model||lib.model||null,seed:it.seed??lib.seed??null,when,
  w:from("w"),h:from("h"),s:from("s"),mark:lib.id!=null?lib.mark||null:it.mark||null,faults:from("faults")??null,server:!!(it.server||lib.server)};}

// ================= viewer =================
const V={el:null,list:[],i:0,chrome:true,zoom:1,px:0,py:0,slides:new Map(),sound:false,line:null};
const wc=on=>{if(V.track)V.track.style.willChange=on?"transform":"";};   // will-change only while the track is moving
const curVideo=()=>curSlide()?.querySelector("video")||null;
const curSlide=()=>V.slides.get(V.i),curMedia=()=>curSlide()?.querySelector(".vw-media");
const pauseIn=root=>root&&root.querySelectorAll("video").forEach(v=>{try{v.pause();}catch(e){}});

function mkSlide(k){const it=V.list[k],s=document.createElement("div");s.className="vw-slide"+(it.kind==="video"?" vw-vid":"");if(it.w&&it.h)s.style.setProperty("--ar",(it.w/it.h).toFixed(4));
 if(it.kind==="video"){const v=document.createElement("video");v.className="vw-media";v.src=it.src;v.loop=true;
  v.muted=!V.sound;v.playsInline=true;v.preload="metadata";if(it.file)v.poster=PRE+encodeURIComponent(it.file);v.addEventListener("loadedmetadata",()=>{if(v.videoHeight)s.style.setProperty("--ar",(v.videoWidth/v.videoHeight).toFixed(4));});["play","pause"].forEach(k=>v.addEventListener(k,()=>{s.classList.toggle("paused",k==="pause");V.el&&V.line&&V.line.paint();}));s.append(v);}
 else{const im=document.createElement("img");im.className="vw-media";im.alt=(OMTPriv.unlocked||!OMTPriv.hiding)?(it.prompt||"").slice(0,140):"";im.draggable=false;s.append(im);
  im.addEventListener("load",()=>{if(im.naturalHeight)s.style.setProperty("--ar",(im.naturalWidth/im.naturalHeight).toFixed(4));});   // fills the screen, also a small picture
  if(it.thumb&&it.thumb!==it.src){im.src=it.thumb;const full=new Image();full.onload=()=>{im.src=it.src;};full.src=it.src;}   // thumbnail until the full picture arrives
  else im.src=it.src;}
 return s;}
// keep the current slide and its neighbours (preloaded) in the track; everything else is paused and dropped
function layout(){const want=new Set([V.i-1,V.i,V.i+1].filter(k=>k>=0&&k<V.list.length));
 for(const[k,s]of[...V.slides])if(!want.has(k)){pauseIn(s);s.remove();V.slides.delete(k);}
 for(const k of want){let s=V.slides.get(k);if(!s){s=mkSlide(k);V.slides.set(k,s);V.track.append(s);}
  s.style.transform=`translateX(calc(${k-V.i} * (100% + ${GAP}px)))`;s.style.translate="";
  s.classList.toggle("cur",k===V.i);s.setAttribute("aria-hidden",k===V.i?"false":"true");
  if(k!==V.i){pauseIn(s);const m=s.querySelector(".vw-media");if(m)m.style.transform="";}}
 V.zoom=1;V.px=V.py=0;V.el.classList.remove("zoomed");
 const v=curVideo();if(v){v.muted=!V.sound;v.play().catch(()=>{});}
 updateUI();}
// opened from the wall, the viewer runs on: what the wall has loaded since goes behind the last one
function grow(){const n=V.list.length,had=new Set(V.list.map(x=>x.id)),last=V.list[n-1].when||0,add=LB.view.filter(x=>!x.note&&x.ts<=last&&!had.has(x.id)).map(norm).filter(x=>x.src);
 if(!add.length)return;V.list.push(...add);if(V.i===n-1&&!V.busy)layout();else updateUI();}
function rebuild(){for(const s of V.slides.values()){pauseIn(s);s.remove();}V.slides.clear();layout();}

// the line under a clip: play or pause, where it is now, a mark where the check found something, sound
const clipLine=it=>`<div class="tl"><button type="button" data-act="play" aria-label="Pause">${ic("pause")}</button><span class="tl-r"><input type="range" min="0" max="1000" value="0" aria-label="Move through the clip">${it.s?(it.faults||[]).filter(f=>f[1]!=null).map(f=>`<i style="--at:${Math.min(1,f[1]/it.s).toFixed(4)}"></i>`).join(""):""}</span><button type="button" data-act="mute" aria-label="Sound">${ic("mute")}</button></div>`;
// keeps it right while the clip runs. get() gives the <video>; the buttons are pressed through press()
function follow(root,get){const r=root.querySelector(".tl input"),[a,b]=root.querySelectorAll(".tl>button");let raf=0,hold=false;
 const paint=()=>{const v=get();if(!v)return;const p=v.paused;if(a.dataset.on!==String(p)){a.dataset.on=p;a.innerHTML=ic(p?"play":"pause");a.setAttribute("aria-label",p?"Play":"Pause");}
  if(b.dataset.on!==String(v.muted)){b.dataset.on=v.muted;b.innerHTML=ic(v.muted?"mute":"sound");b.setAttribute("aria-pressed",String(!v.muted));}};
 const run=()=>{if(!r.isConnected)return;const v=get();if(v&&v.duration&&!hold)r.value=Math.round(v.currentTime/v.duration*1000);raf=requestAnimationFrame(run);};
 r.addEventListener("input",()=>{const v=get();hold=true;if(v&&v.duration)v.currentTime=r.value/1000*v.duration;});r.addEventListener("change",()=>{hold=false;});
 paint();run();return{paint,stop:()=>cancelAnimationFrame(raf)};}
const press=(v,a,it)=>{if(!v)return;if(a==="play")v.paused?v.play().catch(()=>{}):v.pause();if(a==="mute"){V.sound=v.muted;v.muted=!v.muted;V.line&&V.line.paint();RV.line&&RV.line.paint();}
 if(a==="fault"&&it&&it.faults&&it.faults[0]){v.currentTime=Math.max(0,(it.faults[0][1]||0)-.6);v.play().catch(()=>{});}};
const says=it=>[it.model?OMTMake.short(it.model):it.source==="upload"||/^up_/.test(it.file||"")?"Your own picture":"",it.kind==="video"&&it.s?plural(Math.round(it.s),"second"):"",it.w&&it.h?`${it.w} by ${it.h}`:"",it.when?UI.day(it.when).replace(/^(Today|Yesterday)$/,d=>d.toLowerCase()):""].filter(Boolean).join(", ");
const canUse=it=>it.kind==="image"&&it.id!=null;

function updateUI(){const it=V.list[V.i],n=V.list.length,q=s=>V.el.querySelector(s),clip=it.kind==="video";
 const all=V.wall&&!LB.done&&!LB.q&&LB.total?Math.max(n,LB.total):n;q(".vw-pos").textContent=all>1?`${V.i+1} of ${all}`:"";if(V.wall&&!LB.done&&V.i>n-9)more();
 V.el.classList.toggle("single",n<2);q(".vw-prev").disabled=V.i===0;q(".vw-next").disabled=V.i===n-1;
 const dl=q('[data-act="download"]');dl.href=it.src;
 dl.setAttribute("download",it.file||("omt-"+Date.now()+(clip?".mp4":String(it.src).startsWith("data:image/jpeg")?".jpg":".png")));
 const ways=clip?[["send-film","film","To Film"],["stack","stack","Stack",!isSrv(it)]]:[["clip","clip","Clip"],["remix","edit","Edit"],["extend","extend","Extend"],["angles","angles","Angles"]].map(x=>[...x,!canUse(it)]);
 const v=clip||it.mark?OMTVerdict(it,{jump:1}):"",key=JSON.stringify([it.id,it.src,it.mark,it.faults,OMTPriv.unlocked,OMTPriv.hiding,clip]);if(V.key===key)return;
 const at=document.activeElement,back=at&&V.el.contains(at)&&at.closest(".vw-bot")&&(at.dataset.act||at.dataset.k);V.key=key;if(V.line)V.line.stop();V.line=null;
 q(".vw-bot").innerHTML=(clip?clipLine(it):"")+(v?`<div class="cap">${v}</div>`:"")
  +((OMTPriv.unlocked||!OMTPriv.hiding)&&it.prompt&&!/^\(uploaded\)/.test(it.prompt)?`<button type="button" class="words" data-act="info" aria-label="Read all of it">${esc(it.prompt)}</button>`:"")
  +`<p class="sub">${esc(says(it))}</p><div class="acts">${ways.map(([a,i,t,off])=>`<button type="button" data-act="${a}"${off?" disabled":""}>${ic(i)}<span>${t}</span></button>`).join("")}<button type="button" data-act="tools">${ic("more")}<span>All tools</span></button></div>`;
 if(clip)V.line=follow(V.el,curVideo);
 if(back){const b=q(`.vw-bot [data-act="${back}"],.vw-bot [data-k="${back}"]`)||q(".vw-bot .txt");if(b)b.focus({preventScroll:true});}}

const stacksFor=async file=>{try{return((await(await fetch("/api/stacks",{cache:"no-store"})).json()).stacks||[]).filter(s=>!s.locked_out&&(s.items||[]).includes(file)).map(s=>s.name||"(unnamed)");}catch(e){return[];}};
// everything that is known about one item
function details(it){const row=(k,v)=>v?`<dt>${k}</dt><dd>${v}</dd>`:"",open=(OMTPriv.unlocked||!OMTPriv.hiding);
 const d=UI.sheet({title:"Details",body:`<dl class="facts">${(OMTPriv.unlocked||!OMTPriv.hiding)&&it.prompt?`<dt>Prompt</dt><dd class="ptxt">${esc(it.prompt)}</dd>`:!open&&isSrv(it)?row("Prompt","Hidden. Unlock it in Models and settings, under Troubleshooting."):""}
  ${row("Model",esc(it.model?OMTMake.short(it.model):""))}${row("Seed",esc(it.seed??""))}${row("Size",it.w&&it.h?`${it.w} by ${it.h}`:"")}${row("Length",it.s?`${it.s} seconds`:"")}${row("Made",it.when?esc(new Date(it.when).toLocaleString()):"")}
  ${row("Found",(it.faults||[]).map(f=>esc(OMTFault(f))).join("<br>"))}${row("Marked",it.mark||"")}${it.file?`<dt>Stacks</dt><dd class="vw-st">…</dd>`:""}${row("File",esc(it.file||"Saved only on this device"))}</dl>`});
 if(it.file)stacksFor(it.file).then(l=>{const e=d.querySelector(".vw-st");if(e)e.textContent=l.length?l.join(", "):"None";});}
// every other thing one item can be used for
function tools(it){const srv=isSrv(it),pic=it.kind==="image",inCast=state.castIds.includes(it.id),r=(a,name,note,off,cls)=>`<button type="button" class="opt${cls||""}" data-tool="${a}"${off?" disabled":""}><span><b>${name}</b>${note?`<small>${note}</small>`:""}</span></button>`;
 const d=UI.sheet({title:"All tools",done:"Close",body:(pic?r("recursify","Recursify","One small change per picture",!srv)+r("fester","Fester","Keep one part exactly, change all the rest",!srv):r("addsound","Add sound","Writes sound that fits the clip, as a new clip",!srv))
  +r("describe","Describe","Turn it into words for a prompt",!srv)+(pic?r("send-image","Use its words","Puts its prompt in Make",!(it.prompt||OMTPriv.hiding&&srv)):"")
  +(pic?r("send-film","Use in a film","As the picture of a new beat")+r("cast",inCast?"Take out of the cast":"Add to the cast","The cast is up to 4 pictures of the people in your film",!srv):"")
  +r("stack","Add to a stack","",!srv)+r("tag","Pick it in the Library","To join, meld or mix it with others",it.id==null)+(pic&&srv?r(it.mark==="good"?"unmark":"good",it.mark==="good"?"Take the good mark off":"Mark good","")+r(it.mark==="bad"?"unmark":"bad",it.mark==="bad"?"Take the bad mark off":"Mark bad",""):"")
  +r("info","Details","Prompt, model, seed, date, stacks and file")+r("delete","Delete",srv?"Moves it to the server's trash":"It is saved only on this device",it.id==null," danger")});
 d.addEventListener("click",e=>{const b=e.target.closest("[data-tool]");if(!b||b.disabled)return;d.close();act(b.dataset.tool);});}

// a tap on a picture gives it the whole screen, another brings the controls back
function setChrome(on){V.chrome=on;V.el.classList.toggle("clean",!on);}
const showChrome=()=>{if(!V.chrome)setChrome(true);},toast=t=>UI.toast(t);

// moving between items
function go(d){if(!V.el)return false;
 if(V.busy)V.finish();   // settle a running move first, so j counts from the real index (held arrows, double clicks)
 const j=V.i+d;
 if(j<0||j>=V.list.length){bounce(d);return false;}
 pauseIn(curSlide());   // leaving a slide stops its video (and its sound)
 const W=V.stage.clientWidth+GAP;V.busy=true;
 V.finish=()=>{if(!V.busy)return;V.busy=false;clearTimeout(V.goT);V.track.style.transition="none";V.track.style.transform="";
  void V.track.offsetWidth;wc(false);V.i=j;layout();};
 if(RM.matches){V.finish();return true;}
 clearTimeout(V.wcT);wc(true);
 V.track.style.transition=`transform ${SNAP}ms ${EASE}`;V.track.style.transform=`translateX(${-d*W}px)`;
 V.goT=setTimeout(V.finish,SNAP+30);return true;}
function snapBack(){clearTimeout(V.wcT);if(RM.matches){V.track.style.transition="none";V.track.style.transform="";wc(false);return;}
 wc(true);V.track.style.transition=`transform ${SNAP}ms ${EASE}`;V.track.style.transform="";V.wcT=setTimeout(()=>{if(!V.busy)wc(false);},SNAP+40);}
function bounce(d){if(RM.matches||V.busy)return;V.track.style.transition="transform 120ms ease-out";V.track.style.transform=`translateX(${-d*28}px)`;
 setTimeout(()=>{if(V.el&&!V.busy)snapBack();},120);}
const rubber=dx=>Math.sign(dx)*Math.min(Math.abs(dx)*0.3,96);

// zoom (double-tap or pinch, up to 4x; double-tap goes to 2x) and pan
function setZoom(z,x,y,anim){V.zoom=z;V.px=x;V.py=y;const m=curMedia();if(!m)return;
 m.style.transition=anim&&!RM.matches?"transform 200ms ease-out":"none";
 m.style.transform=z===1?"":`translate(${x}px,${y}px) scale(${z})`;V.el.classList.toggle("zoomed",z>1);}
function clampPan(z,x,y){const m=curMedia();if(!m)return[0,0];
 const mx=Math.max(0,(m.offsetWidth*z-V.stage.clientWidth)/2),my=Math.max(0,(m.offsetHeight*z-V.stage.clientHeight)/2);
 return[Math.max(-mx,Math.min(mx,x)),Math.max(-my,Math.min(my,y))];}
function dblTap(x,y){const m=curMedia();if(!m||m.tagName!=="IMG")return;
 if(V.zoom>1)return setZoom(1,0,0,true);
 const r=m.getBoundingClientRect(),cx=r.left+r.width/2,cy=r.top+r.height/2,z=2;
 const[px,py]=clampPan(z,-(x-cx)*(z-1),-(y-cy)*(z-1));setZoom(z,px,py,true);}

// pointer gestures on the stage: 1:1 swipe tracking, swipe-down to close, pinch, pan, tap / double-tap
const ptrs=new Map();let G=null;
function onDown(e){if(e.button>0)return;
 ptrs.set(e.pointerId,{x:e.clientX,y:e.clientY});try{V.stage.setPointerCapture(e.pointerId);}catch(_){}
 if(ptrs.size===2){const[a,b]=[...ptrs.values()];if(V.busy)V.finish();snapBack();
  G={mode:"pinch",d0:Math.hypot(a.x-b.x,a.y-b.y)||1,z0:V.zoom,x0:V.px,y0:V.py};return;}
 if(ptrs.size>2)return;
 G={mode:null,x0:e.clientX,y0:e.clientY,dx:0,dy:0,hist:[[e.timeStamp,e.clientX]],px0:V.px,py0:V.py,onMedia:!!e.target.closest(".vw-media")};}
function onMove(e){if(!ptrs.has(e.pointerId)||!G)return;ptrs.set(e.pointerId,{x:e.clientX,y:e.clientY});
 if(G.mode==="pinch"){if(ptrs.size<2)return;const[a,b]=[...ptrs.values()];
  const z=Math.min(4,Math.max(1,G.z0*Math.hypot(a.x-b.x,a.y-b.y)/G.d0)),[x,y]=clampPan(z,G.x0*z/G.z0,G.y0*z/G.z0);setZoom(z,x,y,false);return;}
 G.dx=e.clientX-G.x0;G.dy=e.clientY-G.y0;G.hist.push([e.timeStamp,e.clientX]);if(G.hist.length>8)G.hist.shift();
 if(!G.mode){if(Math.hypot(G.dx,G.dy)<8)return;
  G.mode=V.zoom>1?"pan":Math.abs(G.dx)>=Math.abs(G.dy)?"swipe":(G.dy>0?"down":"none");
  if(G.mode==="swipe"){if(V.busy)V.finish();clearTimeout(V.wcT);wc(true);V.track.style.transition="none";}}
 if(G.mode==="pan"){const[x,y]=clampPan(V.zoom,G.px0+G.dx,G.py0+G.dy);setZoom(V.zoom,x,y,false);}
 else if(G.mode==="swipe"){const edge=(G.dx>0&&V.i===0)||(G.dx<0&&V.i===V.list.length-1);
  V.track.style.transform=`translateX(${edge?rubber(G.dx):G.dx}px)`;}
 else if(G.mode==="down"){const dy=Math.max(0,G.dy),s=curSlide();if(s){s.style.transition="none";s.style.translate=`0 ${dy}px`;}
  V.bg.style.transition="none";V.bg.style.opacity=String(Math.max(.25,1-dy/400));}}
function velocity(g){const h=g.hist,last=h[h.length-1];let first=h[0];
 for(const p of h)if(last[0]-p[0]<=100){first=p;break;}const dt=last[0]-first[0];return dt>0?(last[1]-first[1])/dt:0;}
function onUp(e){if(!ptrs.has(e.pointerId))return;ptrs.delete(e.pointerId);if(!G)return;
 if(G.mode==="pinch"){if(!ptrs.size){if(V.zoom<1.05)setZoom(1,0,0,true);G=null;}
  else{const p=[...ptrs.values()][0];G={mode:"pan",x0:p.x,y0:p.y,dx:0,dy:0,hist:[],px0:V.px,py0:V.py};}return;}
 if(ptrs.size)return;
 const g=G;G=null;if(e.type==="pointercancel"){snapBack();return;}
 if(!g.mode)return tap(e,g);
 if(g.mode==="swipe"){const W=V.stage.clientWidth,v=velocity(g);
  const d=Math.abs(v)>=0.4?(v<0?1:-1):g.dx<=-0.2*W?1:g.dx>=0.2*W?-1:0;   // past 20% of the width or 0.4 px/ms
  if(d&&V.i+d>=0&&V.i+d<V.list.length)go(d);else snapBack();}
 else if(g.mode==="down"){if(g.dy>120)return closeViewer();
  const s=curSlide(),tr=RM.matches?"none":`translate ${SNAP}ms ${EASE}`;if(s){s.style.transition=tr;s.style.translate="";}
  V.bg.style.transition=RM.matches?"none":`opacity ${SNAP}ms ${EASE}`;V.bg.style.opacity="";}}
function tap(e,g){const lt=V.lastTap;
 if(lt&&e.timeStamp-lt.t<300&&Math.hypot(e.clientX-lt.x,e.clientY-lt.y)<40){clearTimeout(V.tapT);V.lastTap=null;dblTap(e.clientX,e.clientY);return;}
 V.lastTap={t:e.timeStamp,x:e.clientX,y:e.clientY};clearTimeout(V.tapT);
 V.tapT=setTimeout(()=>{V.lastTap=null;if(!V.el)return;
  if(!g.onMedia&&V.chrome&&V.zoom===1)closeViewer();   // a tap beside the picture
  else if(!curVideo())setChrome(!V.chrome);},260);
 if(g.onMedia&&curVideo())press(curVideo(),"play");}   // a clip: play and pause, at once

function onKey(e){if(!V.el||UI.isOpen())return;   // a sheet on top has its own keys
 const line=e.target.closest&&e.target.closest(".tl input");if(line&&/^(Arrow|Home|End|Page)/.test(e.key))return;
 if(e.key==="Escape"){e.preventDefault();e.stopPropagation();closeViewer();}
 else if(e.key==="ArrowRight"){e.preventDefault();go(1);}
 else if(e.key==="ArrowLeft"){e.preventDefault();go(-1);}
 else if(e.key===" "&&curVideo()&&!(e.target.closest&&e.target.closest("button,a"))){e.preventDefault();press(curVideo(),"play");}
 else if(e.key==="Tab"){showChrome();   // keep focus inside the viewer
  const f=[...V.el.querySelectorAll("button:not(:disabled),a[href],input")].filter(x=>x.offsetParent!==null&&!x.closest('[aria-hidden="true"]'));
  if(!f.length)return;const a=f[0],z=f[f.length-1];
  if(e.shiftKey&&(document.activeElement===a||!V.el.contains(document.activeElement))){e.preventDefault();z.focus();}
  else if(!e.shiftKey&&(document.activeElement===z||!V.el.contains(document.activeElement))){e.preventDefault();a.focus();}}}
function onWheel(e){if(e.target.closest(".vw-bot"))return;e.preventDefault();if(V.zoom>1||e.ctrlKey)return;
 const d=Math.abs(e.deltaX)>Math.abs(e.deltaY)?e.deltaX:e.deltaY;V.wacc=(V.wacc||0)+d;
 clearTimeout(V.wT);V.wT=setTimeout(()=>V.wacc=0,200);
 if(Date.now()-(V.wLast||0)<450)return;if(Math.abs(V.wacc)>=40){go(V.wacc>0?1:-1);V.wacc=0;V.wLast=Date.now();}}

async function act(a){const it=V.list[V.i];
 if(a==="close")return closeViewer();
 if(a==="prev")return go(-1);if(a==="next")return go(1);
 if(a==="info")return details(it);if(a==="tools")return tools(it);
 if(a==="play"||a==="mute"||a==="fault")return press(curVideo(),a,it);
 if(a==="good"||a==="bad"||a==="unmark"){const k=a==="unmark"?null:a;if(await mark([it],k)){it.mark=k;if(V.el)updateUI();toast(k?`Marked ${k}.`:"The mark is off.");}return;}
 if(a==="recursify"||a==="fester"||a==="describe"){if(!it.file)return toast("Only items saved on the server.");
  return openMake(a,[{...it,kind:it.kind}]);}
 if(a==="stack")return doStack([it]);
 if(a==="cast"){const r=await castToggle(it.id);paintCast();return toast(r.ok?r.on?`In the cast (${state.castIds.length} of 4).`:"Out of the cast.":r.error);}
 if(a==="addsound")return soundFor(it);
 if(a==="tag"){if(it.id==null)return toast("Only items saved in the library can be picked.");
  tagSet(it,true);viewerTags.add(it.id);TG.on=true;closeViewer();
  if(curRoute()!=="library"){goTo("library");return;}   // picking happens on the Library page
  return applyTagUI();}
 // storage writes can hit the quota (a data: URL is large): report it instead of an unhandled rejection
 const store=(k,v)=>{try{sessionStorage.setItem(k,JSON.stringify(v));return true;}catch(e){toast("Could not send: browser storage is full ("+e.name+").");return false;}};
 if(a==="remix"){if(it.kind!=="image"||it.id==null)return toast("Only pictures saved in the library can be remixed.");
  libKeep(it);if(store("omt_send",{to:"remix",id:it.id})){closeViewer();goTo("image");}return;}
 if(a==="extend"){if(it.kind!=="image"||it.id==null)return toast("Only pictures saved in the library can be extended.");
  libKeep(it);if(store("omt_send",{to:"extend",id:it.id})){closeViewer();goTo("image");}return;}
 if(a==="clip"||a==="angles"){if(!canUse(it))return toast("Only pictures saved in the library can be used.");
  libKeep(it);if(store("omt_send",{to:a,id:it.id})){closeViewer();goTo("image");}return;}
 // hidden prompts: a server item's prompt goes over as the item (the Image page asks the server for a reference), never as text
 if(a==="send-image"){const held=OMTPriv.hiding&&isSrv(it);if(!it.prompt&&!held)return toast("This item has no prompt to send.");
  if(store("omt_send",held?{to:"image",item:it.file,from:"a Library item"}:{to:"image",prompt:it.prompt})){closeViewer();goTo("image");}return;}
 if(a==="send-film"){   // same as Prompt Lab's To Film: append a beat
  // hidden prompts: the item's prompt goes as a reference; if the server can't give one, say so and add nothing
  // (an item with no stored prompt comes back without a ref: a beat from the picture alone, as before)
  let ref=null;if(OMTPriv.hiding&&isSrv(it)){try{ref=(await OMTPriv.libRefs([it.file]))[it.file]||null;}catch(e){return toast("Not sent to Film: "+(e.message||"could not get the prompt"));}}
  const beat={title:"from Library",line:"",written:true,prompt:ref?"":(it.prompt||""),...(ref?{prompt_ref:ref}:{}),motion:"",...beatFrom(it,(state.film&&state.film.clip)||5)};
  try{state.shots.push(beat);save();}
  catch(e){const k=state.shots.indexOf(beat);if(k>=0)state.shots.splice(k,1);return toast("Could not add the beat: "+(e.message||e.name));}
  closeViewer();goTo("film");return;}
 if(a==="delete"){if(it.id==null)return;let r;
  try{r=await libAct(String(it.id),"del");}catch(e){return toast("Delete failed: "+e.message);}
  if(!r||r.cancelled)return;if(r.ok===false)return toast("Not deleted: "+(r.error||"refused"));
  document.dispatchEvent(new CustomEvent("omt:deleted",{detail:{id:it.id,file:it.file}}));
  if(!V.el)return;const k=V.list.indexOf(it);if(k<0)return;
  V.list.splice(k,1);if(!V.list.length)return closeViewer();
  if(V.i>=V.list.length)V.i=V.list.length-1;rebuild();toast("Moved to the trash.");}}
// sound that fits a clip, made as a new clip. The page can be left: it is handed to the server like every other render
async function soundFor(it){let pf={prompt:it.prompt||""};
 if(OMTPriv.hiding&&isSrv(it)){try{pf={prompt:"",prompt_ref:await OMTPriv.libRef(it.file)};}catch(e){pf={prompt:""};}}   // no stored prompt: sound from the pictures alone
 toast("Writing sound for it. The new clip comes into the Library.");
 try{const r=await addSound(it.src,pf,document.createElement("span"));await refreshLib();const f=fileOf(r.video);UI.toast("Clip with sound ready",{action:"Show",run:()=>openViewer([{src:r.video,file:f,id:"s:"+f,kind:"video"}],0)});}
 catch(e){UI.toast("No sound was made: "+(e.message||e));}}

// FLIP: the picture flies between its tile and its place in the viewer (a ghost <img> on <body>; the real stage waits, hidden).
// Only transform and opacity move. Reduced motion, a video or an off-screen tile: no flight, the plain fade/scale runs instead.
const tileMedia=f=>f&&(f.matches&&f.matches("img,video")?f:f.querySelector&&f.querySelector("img,video"));
function tileRect(f){if(!f||!f.isConnected||f.closest("[hidden]")||!f.offsetParent&&getComputedStyle(f).position!=="fixed")return null;
 const r=f.getBoundingClientRect();return r.width<8||r.height<8||r.bottom<=0||r.right<=0||r.top>=innerHeight||r.left>=innerWidth?null:r;}
const fitRect=(a,sr)=>{const w=Math.min(sr.width,a*sr.height),h=w/a;return{left:sr.left+(sr.width-w)/2,top:sr.top+(sr.height-h)/2,width:w,height:h};};
function flipTf(from,to){const k=Math.min(from.width/to.width,from.height/to.height);   // maps rect `to` onto rect `from`, centred, uniform scale
 return`translate(${from.left+from.width/2-to.left-k*to.width/2}px,${from.top+from.height/2-to.top-k*to.height/2}px) scale(${k})`;}
function ghost(src,r){const g=document.createElement("img");g.className="vw-ghost";g.alt="";g.setAttribute("aria-hidden","true");g.src=src;
 Object.assign(g.style,{left:r.left+"px",top:r.top+"px",width:r.width+"px",height:r.height+"px",willChange:"transform"});document.body.append(g);return g;}
function dropGhost(){if(V.ghost){clearTimeout(V.ghost._t);V.ghost.remove();V.ghost=null;}}   // each ghost owns its safety timer (g._t), so a late open-finish cannot clear the close ghost's
function flipOpen(el){if(RM.matches||!V.from||V.list[V.i].kind==="video")return;
 const tile=tileRect(V.from),m=tile&&tileMedia(V.from);if(!m||m.tagName!=="IMG"||!(m.currentSrc||m.src))return;
 const a=m.naturalWidth&&m.naturalHeight?m.naturalWidth/m.naturalHeight:1;
 el.classList.add("flip");   // before measuring: .flip drops the stage's scale(.96), so the end rect is the real, unscaled one
 const to=fitRect(a,V.stage.getBoundingClientRect());
 const g=V.ghost=ghost(m.currentSrc||m.src,to);let done=false,tm=0;
 const fin=()=>{if(V.ghost===g)V.ghost=null;g.remove();el.classList.remove("flip");};
 const end=()=>{if(done)return;done=true;clearTimeout(tm);const r=curMedia();   // keep the ghost until the real picture has loaded (max 300 ms)
  if(V.ghost===g&&r&&r.tagName==="IMG"&&!r.complete){const t=setTimeout(fin,300);r.addEventListener("load",()=>{clearTimeout(t);fin();},{once:true});}else fin();};
 const an=g.animate([{transform:flipTf(tile,to)},{transform:"none"}],{duration:200,easing:"ease-out",fill:"both"});an.onfinish=end;g._t=tm=setTimeout(end,260);}
function flipClose(el){if(RM.matches||!V.from||V.i!==V.i0)return;   // only back to the tile it came from (not after swiping to another item)
 const tile=tileRect(V.from),m=curMedia();if(!tile||!m||m.tagName!=="IMG"||!m.naturalWidth)return;
 const r=m.getBoundingClientRect();if(r.width<8||r.height<8)return;
 const g=V.ghost=ghost(m.currentSrc||m.src,r);el.classList.add("flip");
 const an=g.animate([{transform:"none",opacity:1},{transform:"none",opacity:1,offset:.7},{transform:flipTf(tile,r),opacity:0}],{duration:150,easing:"ease-in",fill:"forwards"});
 const fin=()=>{clearTimeout(g._t);if(V.ghost===g)V.ghost=null;g.remove();};an.onfinish=fin;g._t=setTimeout(fin,220);}

window.openViewer=(list,index=0,opts={})=>{
 const L=[];let at=0;(list||[]).forEach((x,k)=>{const n=norm(x);if(n.src){if(k===index)at=L.length;L.push(n);}});
 if(!L.length)return null;
 if(V.el){pauseIn(V.el);V.el.remove();V.el=null;document.removeEventListener("keydown",onKey,true);}
 resetRun();
 Object.assign(V,{list:L,i:at,chrome:true,zoom:1,px:0,py:0,slides:new Map(),busy:false,lastTap:null,wacc:0,from:opts.from||null,i0:at,ghost:null,wall:!!opts.wall});
 if(!V.prevFocus||!V.prevFocus.isConnected)V.prevFocus=document.activeElement;
 const el=document.createElement("div");el.id="vw";el.tabIndex=-1;
 el.setAttribute("role","dialog");el.setAttribute("aria-modal","true");el.setAttribute("aria-label","Viewer");
 el.innerHTML=`<div class="vw-bg"></div><div class="vw-stage"><div class="vw-track"></div></div>
  <div class="vw-top"><button type="button" data-act="close" aria-label="Close">${ic("x")}</button><span class="vw-pos" aria-live="polite"></span><a data-act="download" href="#" download aria-label="Save to this device">${ic("save")}</a></div>
  <button type="button" class="arw l vw-prev" data-act="prev" aria-label="Previous"></button><button type="button" class="arw r vw-next" data-act="next" aria-label="Next"></button>
  <div class="vw-bot"></div>`;V.key="";V.line=null;
 V.el=el;V.stage=el.querySelector(".vw-stage");V.track=el.querySelector(".vw-track");V.bg=el.querySelector(".vw-bg");
 V.stage.addEventListener("pointerdown",onDown);V.stage.addEventListener("pointermove",onMove);
 V.stage.addEventListener("pointerup",onUp);V.stage.addEventListener("pointercancel",onUp);
 V.stage.addEventListener("dragstart",e=>e.preventDefault());
 el.addEventListener("wheel",onWheel,{passive:false});
 el.addEventListener("click",async e=>{const m=e.target.closest('[data-do="mark"]');
  if(m){const it=V.list[V.i],k=m.dataset.k||null;if(await mark([it],k)){it.mark=k;if(V.el)updateUI();}return;}
  const b=e.target.closest("[data-act]");if(!b||!el.contains(b)||b.dataset.act==="download")return;   // (a real <a download>)
  e.preventDefault();if(!b.disabled)act(b.dataset.act);});
 document.body.append(el);layout();
 document.addEventListener("keydown",onKey,true);document.documentElement.classList.add("vw-lock");
 void el.offsetWidth;flipOpen(el);el.classList.add("in");   // reflow first so the 200 ms fade/scale runs (rAF stalls in background tabs)
 try{el.focus({preventScroll:true});}catch(_){}
 return el;};

// stop timers and gestures of the viewer that is open (used by close and by a re-open)
function resetRun(){dropGhost();clearTimeout(V.wcT);wc(false);clearTimeout(V.tapT);clearTimeout(V.goT);clearTimeout(V.wT);if(V.line)V.line.stop();V.line=null;
 V.busy=false;V.finish=null;V.lastTap=null;V.wacc=0;ptrs.clear();G=null;}
window.closeViewer=()=>{if(!V.el)return;const el=V.el;V.el=null;pauseIn(el);resetRun();
 document.removeEventListener("keydown",onKey,true);document.documentElement.classList.remove("vw-lock");
 flipClose(el);el.classList.remove("in");el.classList.add("out");setTimeout(()=>el.remove(),RM.matches?0:160);
 const f=V.prevFocus;V.prevFocus=null;if(f&&f.isConnected&&f.focus)try{f.focus({preventScroll:true});}catch(_){}};
window.vwCurrent=()=>V.el?V.list[V.i]:null;   // for the later tasks' actions (Tag, Add to stack, ...)

// ================= opening from other pages =================
// results, Prompt Lab tiles, film stills/clips, Running previews: media marked [data-vw]; a list is every [data-vw] in the group
function openFrom(el){const grp=el.closest("[data-vw-group]")||el.closest(".grid")||el.parentElement;
 const els=$$("[data-vw]",grp);
 openViewer(els.map(m=>({src:m.dataset.full||m.getAttribute("src")||m.currentSrc,kind:m.tagName==="VIDEO"?"video":"image",
  prompt:m.dataset.prompt||m.closest("[data-prompt]")?.dataset.prompt||""})),Math.max(0,els.indexOf(el)),{from:el});}
document.addEventListener("click",e=>{if(e.defaultPrevented||e.target.closest("#vw"))return;
 const x=e.target.closest(".vw-x");
 if(x){const m=x.parentElement.querySelector("[data-vw]");if(m){e.preventDefault();openFrom(m);}return;}
 const im=e.target.closest("img[data-vw]");if(im)openFrom(im);});

// pickers: a tap still selects; the corner button or a 500 ms long-press opens the viewer
function wrapPick(img){const p=img.parentElement;if(!p||p.classList.contains("pk"))return;
 const w=document.createElement("span");w.className="pk";img.before(w);w.append(img);
 const b=document.createElement("button");b.type="button";b.className="pk-x";b.setAttribute("aria-label","Open in viewer");b.innerHTML=UI.ic("extend");w.append(b);}
function openPick(img){const box=img.closest(".pk")?.parentElement||img.parentElement,ims=$$("img.thumb",box);
 openViewer(ims.map(t=>{const id=t.dataset.id??t.dataset.tid??t.dataset.rid??t.dataset.cid;
  const it=id!=null&&state.library.find(x=>String(x.id)===String(id));return it?{...it}:{src:t.src,kind:"image"};}),ims.indexOf(img),{from:img});}
new MutationObserver(ms=>{for(const m of ms)for(const n of m.addedNodes){if(n.nodeType!==1)continue;
 if(n.matches("img.thumb"))wrapPick(n);else n.querySelectorAll("img.thumb").forEach(wrapPick);}})
 .observe(document.querySelector("main")||document.body,{childList:true,subtree:true});
document.addEventListener("click",e=>{const b=e.target.closest(".pk-x");if(!b)return;e.preventDefault();e.stopPropagation();
 const img=b.parentElement.querySelector("img.thumb");if(img)openPick(img);});

// long-press: pickers open the viewer; on the Library's wall it starts picking with that tile (while picking: it opens the viewer)
let LP=null;
document.addEventListener("pointerdown",e=>{const t=e.target.closest(".pk img.thumb, #view-library .lb-tile");
 if(!t||e.button>0||(t.classList.contains("lb-tile")&&e.pointerType==="mouse"))return;   // (in Tag-It a touch long-press opens the viewer instead)
 clearTimeout(LP&&LP.timer);
 LP={t,x:e.clientX,y:e.clientY,fired:false,timer:setTimeout(()=>{LP.fired=true;t.dataset.lp="1";
  if(t.classList.contains("lb-tile")){if(t.classList.contains("lb-note"))return;if(TG.on)openViewer(LB.view,+t.dataset.k,{from:t,wall:!ST.open});
   else if(!ST.pick){setTag(true);toggleTile(+t.dataset.k);if(navigator.vibrate)try{navigator.vibrate(12);}catch(_){}}}
  else openPick(t);},500)};},true);
const lpEnd=e=>{if(!LP)return;if(e.type==="pointermove"&&Math.hypot(e.clientX-LP.x,e.clientY-LP.y)<10)return;
 clearTimeout(LP.timer);const{t,fired}=LP;LP=null;if(fired)setTimeout(()=>{delete t.dataset.lp;},450);};
["pointermove","pointerup","pointercancel"].forEach(ev=>document.addEventListener(ev,lpEnd,true));
document.addEventListener("click",e=>{const t=e.target.closest("[data-lp]");if(t){delete t.dataset.lp;e.stopImmediatePropagation();e.preventDefault();}},true);
document.addEventListener("contextmenu",e=>{if(LP||e.target.closest("[data-lp]"))e.preventDefault();});

// ================= library data =================
const libMap=e=>({...libRow(e),src:"/out/"+e.file,t:e.t||0}),SEEN=new Map();   // SEEN: what the server said about a file (the items of a stack are only file names)
const WANT={image:"&kind=image",video:"&kind=video",look:"&mark=look",good:"&mark=good",bad:"&mark=bad"};
async function libPage(offset,limit,want=""){const r=await fetch(`/api/library?limit=${limit}&offset=${offset}${want}`,{cache:"no-store"});
 if(!r.ok)throw new Error("library request failed ("+r.status+")");const j=await r.json(),items=(j.items||[]).map(libMap);items.forEach(i=>SEEN.set(i.file,i));
 if(j.counts){state.counts=j.counts;UI.tabs({look:j.counts.look||0});paintLook();}return{total:j.total||0,items};}
const localItems=async()=>{try{return(await idbAll()).map(x=>({...x,src:x.b64,local:true}));}catch(e){return[];}};
// every library item: the server's, fetched 100 at a time, merged with the ones saved only on this device (IndexedDB)
window.libItems=async()=>{const out=[],seen=new Set();let off=0,total=1;
 while(off<total){const p=await libPage(off,100);total=p.total;off+=p.items.length;
  for(const it of p.items)if(!seen.has(it.id)){seen.add(it.id);out.push(it);}if(!p.items.length)break;}
 return out.concat(await localItems()).sort((a,b)=>b.ts-a.ts);};

// ================= Library tab =================
const LB={filter:"all",q:"",gen:0,items:[],ids:new Set(),local:[],off:0,total:null,done:false,loading:false,err:"",doubt:false,tiles:new Map(),view:[]};
const pageSize=()=>window.LIB_PAGE||100;   // LIB_PAGE only exists to test paging on a small library
const FILTERS=[["all","All"],["image","Pictures"],["video","Clips"],["look","Needs a look"],["good","Good"],["bad","Bad"],["stacks","Stacks"]];
const FITS={all:()=>true,image:i=>i.kind==="image",video:i=>i.kind==="video",look:i=>!!(i.faults&&i.faults.length&&!i.mark),good:i=>i.mark==="good",bad:i=>i.mark==="bad",stacks:()=>false};
const lbq=s=>$("#view-library "+s);
const near=()=>{const s=lbq(".lb-more");return !!s&&s.getBoundingClientRect().top<innerHeight+800;};
// what is known before the server's first page is here: the newest items the whole page works with
const early=()=>state.library.filter(i=>i.server&&FITS[LB.filter](i)).slice(0,60).map(i=>({...i,src:i.b64,t:i.ts/1000}));
function merged(){if(!LB.off&&LB.loading)return early();const l=LB.items,last=l.length?l[l.length-1].ts:Infinity;
 return l.concat(LB.local.filter(x=>FITS[LB.filter](x)&&(LB.done||x.ts>=last))).sort((a,b)=>b.ts-a.ts);}
const NOTHING={all:"Nothing here yet. What you make lands here, and Upload adds pictures of your own.",image:"No pictures yet.",video:"No clips yet.",look:"Nothing needs a look.",good:"What you mark good lands here.",bad:"What you mark bad lands here."};
function foot(){const c=lbq(".lb-count");if(!c)return;const st=ST.open;   // one line under the wall
 c.innerHTML=LB.filter==="stacks"?"":LB.err?`<span>Can't reach the server.</span><button type="button" class="chip" data-lb="again">Try again</button>`:LB.loading?"Loading…":LB.done&&LB.view.length>9&&!LB.q&&!st?plural(LB.view.length,LB.filter==="video"?"clip":LB.filter==="image"?"picture":"item"):"";}
function paintLook(){const b=lbq('.lb-f[data-f="look"]'),n=state.counts?state.counts.look||0:0;if(b){b.textContent="Needs a look"+(n?" "+n:"");b.classList.toggle("hot",n>0);}}
function noteTile(it){const el=document.createElement("div");el.className="tile lb-tile lb-note";el.tabIndex=0;el.setAttribute("role","button");
 el.setAttribute("aria-label","Note: "+String(it.text).slice(0,80)+". Press to edit.");
 el.innerHTML=`<span class="nt-t">${esc(it.text)}</span><span class="tickbox" aria-hidden="true"></span>`;
 return el;}
function tileFor(it){let el=LB.tiles.get(it.id);if(el)return el;
 if(it.note){el=noteTile(it);LB.tiles.set(it.id,el);return el;}
 el=document.createElement("div");el.className="tile lb-tile"+(it.file&&state.smoked.has(it.file)?" smk":"");el.tabIndex=0;el.setAttribute("role","button");
 el.innerHTML=`<img src="${esc(it.file?PRE+encodeURIComponent(it.file):it.thumb||it.src)}" loading="lazy" alt="" draggable="false">`+(it.kind==="video"?`<i class="len" data-s="">${ic("play")}Clip</i>`:it.local?`<i class="len">This device</i>`:"")
  +`<i class="flag" hidden></i><i class="lb-cast" hidden>Cast</i><span class="tickbox" aria-hidden="true"></span>`;
 LB.tiles.set(it.id,el);return el;}
// what changes on a tile while it stands there: its mark, its length, the cast, its name for a screen reader
function dress(el,it){if(it.note)return;const look=FITS.look(it),k=it.mark||(look?"look":""),f=el.querySelector(".flag"),cast=state.castIds.includes(it.id),n=it.s?Math.max(1,Math.round(it.s))+" s":"",t=el.querySelector(".len[data-s]");
 if(t&&n&&t.dataset.s!==n){t.dataset.s=n;t.innerHTML=ic("play")+n;}
 if(el.dataset.m!==k){el.dataset.m=k;f.hidden=!k;f.className="flag "+(it.mark||"");f.innerHTML=k?ic(it.mark==="good"?"ok":it.mark==="bad"?"x":"flag"):"";}
 el.querySelector(".lb-cast").hidden=!cast;
 el.setAttribute("aria-label",(it.kind==="video"?"Clip":"Picture")+(((OMTPriv.unlocked||!OMTPriv.hiding)&&it.prompt?": "+String(it.prompt).slice(0,80):"")||(it.model?", "+OMTMake.short(it.model):""))+(look?". Needs a look":it.mark?". Marked "+it.mark:"")+(cast?". In the cast":""));}
function draw(){const g=lbq(".lb-grid"),note=lbq(".lb-stacks"),empty=lbq(".lb-empty"),begin=lbq(".begin");if(!g)return;
 const cards=LB.filter==="stacks"&&!ST.open,page=!!ST.open;g.hidden=cards;note.hidden=!cards;
 const v=$("#view-library");v.classList.toggle("st-pick",ST.pick);v.classList.toggle("in-stack",page);
 const q=LB.q.trim().toLowerCase(),open=(OMTPriv.unlocked||!OMTPriv.hiding),hit=it=>!q||[it.note?it.text:"",open?it.prompt:"",it.file,it.model,it.model&&OMTMake.short(it.model),...stackNames(it)].some(t=>String(t||"").toLowerCase().includes(q));
 LB.view=cards?[]:(page?ST.items:merged()).filter(hit);
 // rows that fill the width, a heading for each day; the tiles themselves stay the same elements, so nothing loads twice
 const W=LB.w=g.clientWidth,at=new Map(LB.view.map((it,k)=>[it,k])),had=document.activeElement,hold=x=>`<i data-k="${at.get(x)}"></i>`,days=new Map();
 for(const it of LB.view){const d=page?"":UI.day(it.ts);if(!days.has(d))days.set(d,[]);days.get(d).push(it);}
 if(!cards&&W>0){g.innerHTML=[...days].map(([d,l])=>(d?`<h2>${esc(d)}</h2>`:"")+UI.rows(l,W,UI.rowH(),hold)).join("");
  g.querySelectorAll("i[data-k]").forEach(i=>{const it=LB.view[+i.dataset.k],t=tileFor(it);t.dataset.k=i.dataset.k;t.style.setProperty("--ar",UI.ar(it).toFixed(3));dress(t,it);i.replaceWith(t);});
  if(had&&had!==document.activeElement&&had.isConnected&&g.contains(had))had.focus({preventScroll:true});}
 empty.hidden=cards||LB.view.length>0||!(page||LB.done)||!!LB.err;empty.textContent=q?`Nothing matches "${LB.q.trim()}".${open?" Try one word from the prompt.":" Prompts are hidden, so only files, models and stacks are searched."}`:page?"This stack is empty. Stack actions has a way to add things from the library.":NOTHING[LB.filter]||"";
 const n=LB.filter==="look"&&!q?LB.total??LB.view.length:0;begin.hidden=!n||TG.on;if(n)begin.innerHTML=`<p>The check found a fault in ${plural(n,"clip")}. Your marks also show how often it is right.</p><button type="button" class="big" data-lb="review">Go through ${n===1?"it":"them"}</button>`;
 if(cards)drawStacks();drawPage();paintLook();foot();paintTags();paintSmoke();if(V.el&&V.wall)grow();}
// the list may change while you scroll (another device, a PIN): fewer items than before means that it moved up, so the page before is read again too,
// and that what left may still be on the wall. Its total agrees with the counts by now, so it is kept in mind for wallSync (doubt)
async function more(){if(LB.loading||LB.done||LB.filter==="stacks")return;const gen=LB.gen;LB.loading=true;if(!LB.off)draw();else foot();
 try{const page=()=>libPage(LB.off,pageSize(),WANT[LB.filter]||"");let p=await page();if(gen!==LB.gen)return;const less=LB.total==null?0:LB.total-p.total;
  if(less>0){LB.doubt=true;LB.off=Math.max(0,LB.off-less);p=await page();if(gen!==LB.gen)return;}
  LB.total=p.total;LB.off+=p.items.length;LB.err="";
  for(const it of p.items)if(!LB.ids.has(it.id)){LB.ids.add(it.id);LB.items.push(it);}
  if(!p.items.length||LB.off>=p.total)LB.done=true;}
 catch(e){if(gen===LB.gen){LB.err=e.message;LB.done=true;}}
 finally{if(gen===LB.gen)LB.loading=false;}
 if(gen!==LB.gen)return;draw();if(LB.late&&!TG.on){LB.late=false;refreshLib();}if(!LB.done&&near())setTimeout(more,0);}
const fresh0=()=>{LB.gen++;Object.assign(LB,{items:[],ids:new Set(),off:0,total:null,done:false,loading:false,err:"",doubt:false});};   // start the list again; the tiles are kept
function removeItem(id){const had=LB.items.some(x=>x.id===id)||LB.local.some(x=>x.id===id);if(!had)return;
 if(LB.items.some(x=>x.id===id))LB.off=Math.max(0,LB.off-1);   // the server list shifted up by one
 LB.items=LB.items.filter(x=>x.id!==id);LB.local=LB.local.filter(x=>x.id!==id);LB.tiles.delete(id);
 if(LB.total)LB.total--;draw();}
// a mark made anywhere (here, in the viewer, in the review, on Make)
document.addEventListener("omt:marked",e=>{const f=new Set(e.detail.files),k=e.detail.mark;for(const i of[...LB.items,...ST.items])if(f.has(i.file))i.mark=k;
 if(/^(look|good|bad)$/.test(LB.filter)){const gone=LB.items.filter(i=>!FITS[LB.filter](i));LB.items=LB.items.filter(i=>FITS[LB.filter](i));LB.off=Math.max(0,LB.off-gone.length);if(LB.total)LB.total-=gone.length;}
 if(lbq(".lb-grid"))draw();});
/* wall */
// the open wall after the library was read again (by this page itself, or because it changed on another device): marks; what was made goes on top, unless
// you are further down or picking; what was deleted or hidden leaves, once you are not picking. The list a page gets goes back to state.libFrom: what the
// wall shows of older ones is asked for by name, when the counts say that something is missing
const takeOff=f=>{const gone=LB.items.filter(f);if(!gone.length)return false;LB.items=LB.items.filter(i=>!gone.includes(i));LB.off=Math.max(0,LB.off-gone.length);if(LB.total)LB.total=Math.max(0,LB.total-gone.length);
 gone.forEach(i=>{LB.ids.delete(i.id);LB.tiles.delete(i.id);});return true;};
async function wallSync(){if(!lbq(".lb-grid")||curRoute()!=="library"||!LB.off&&LB.err)return;if(LB.loading||TG.on)LB.late=true;if(LB.loading)return;
 const by=new Map(state.library.map(i=>[i.id,i]));let redo=false;
 const same=(i,n)=>{if(n&&(n.mark!==i.mark||JSON.stringify(n.faults)!==JSON.stringify(i.faults)||n.w!==i.w)){Object.assign(i,{mark:n.mark,faults:n.faults,w:n.w,h:n.h,s:n.s});redo=true;}};
 LB.items.forEach(i=>same(i,by.get(i.id)));if(LB.filter==="stacks"){if(redo)draw();return;}
 const top=LB.items.length?LB.items[0].ts:0,add=early().filter(i=>i.ts>top&&!LB.ids.has(i.id));let apart=add.length;   // apart: made since, and not on the wall
 if(add.length&&!TG.on&&scrollY<300&&(LB.done||LB.off)){add.forEach(i=>LB.ids.add(i.id));LB.items.unshift(...add);LB.off+=add.length;if(LB.total!=null)LB.total+=add.length;apart=0;redo=true;}
 if(!state.libOff&&!TG.on){redo=takeOff(i=>i.ts>state.libFrom&&!by.has(i.id)||!FITS[LB.filter](i))||redo;
  const all=(state.counts||{})[LB.filter],old=LB.items.filter(i=>i.ts<=state.libFrom&&!by.has(i.id));
  if(old.length&&all!=null&&LB.total!=null&&(LB.doubt||LB.total+apart!==all)){const gen=LB.gen;let l=null;try{l=await libNamed(old.map(i=>i.file));}catch(e){}
   if(gen!==LB.gen)return;if(l){const has=new Map(l.map(i=>[i.id,i]));old.forEach(i=>same(i,has.get(i.id)));redo=takeOff(i=>old.includes(i)&&(!has.has(i.id)||!FITS[LB.filter](i)))||redo;LB.total=all-apart;LB.doubt=false;}}}
 if(redo)draw();}
/* end wall */
document.addEventListener("omt:library",wallSync);
addEventListener("resize",()=>{const g=lbq(".lb-grid");if(g&&!g.hidden&&g.clientWidth>0&&g.clientWidth!==LB.w)draw();});
document.addEventListener("omt:deleted",e=>{if(!lbq(".lb-grid"))return;removeItem(e.detail.id);if(ST.open){ST.items=ST.items.filter(x=>x.id!==e.detail.id);draw();}});
// ================= picking several: the Select button, or a long press on a tile =================
// tagged: the ids that are picked (tagItems keeps the items); libSelection() returns them; tagBar() draws the bar at the bottom.
const tagged=new Set(),tagItems=new Map(),viewerTags=new Set();   // viewerTags: tagged from the viewer, possibly not on screen
const TG={on:false,busy:false,bar:null,drag:null,skipClick:false,msg:""};
const isSrv=x=>!!x&&!!x.file&&!x.local&&String(x.id).startsWith("s:");
const tagSet=(it,on)=>{if(on){tagged.add(it.id);tagItems.set(it.id,it);}else{tagged.delete(it.id);tagItems.delete(it.id);viewerTags.delete(it.id);}};
window.libSelection=()=>[...tagged].map(id=>tagItems.get(id)).filter(Boolean);

function paintTags(){const l=[...tagged];for(const[id,el]of LB.tiles){const on=tagged.has(id);el.classList.toggle("sel",on);const b=el.querySelector(".tickbox"),n=on?String(l.indexOf(id)+1):"";if(b&&b.textContent!==n)b.textContent=n;
  if(TG.on)el.setAttribute("aria-pressed",String(on));else el.removeAttribute("aria-pressed");}
 tagBar();}
function paintCast(){for(const it of LB.view){const el=LB.tiles.get(it.id);if(el)dress(el,it);}}
function applyTagUI(){const v=$("#view-library"),b=lbq(".lb-tagit");
 if(v)v.classList.toggle("tagging",TG.on);
 if(b){b.hidden=LB.filter==="stacks"&&!ST.open;b.setAttribute("aria-pressed",String(TG.on));b.textContent=TG.on?"Cancel":"Select";}
 const g=lbq(".begin");if(g&&TG.on)g.hidden=true;
 paintTags();}
function setTag(on){TG.on=on;if(!on){tagged.clear();tagItems.clear();TG.msg="";}applyTagUI();if(!on&&LB.filter==="look")draw();if(!on&&LB.late){LB.late=false;refreshLib();}}
// drop tags that are not on screen. keep=true spares the ones made in the viewer (arriving from another page); any view switch drops them too.
function pruneTags(keep){const ids=new Set(LB.view.map(x=>x.id));
 for(const id of[...tagged])if(!ids.has(id)&&!(keep&&viewerTags.has(id))){tagged.delete(id);tagItems.delete(id);viewerTags.delete(id);}
 if(!keep)viewerTags.clear();paintTags();}
function toggleTile(k){const it=LB.view[k];if(!it||it.id==null)return;tagSet(it,!tagged.has(it.id));paintTags();}
const say=(t,ms=7000)=>{if(t)UI.toast(t,{ms});};
async function busy(text,fn){TG.busy=true;TG.msg=text;tagBar();if(!TG.on)UI.toast(text,{ms:60000});try{return await fn();}finally{TG.busy=false;TG.msg="";tagBar();}}   // what is under way stands in the bar

// ================= making actions: Describe, Fable, Recursify, Fester, Meld, Frankenstein, Stir =================
// One modal sheet per action (POST /api/lib/<act>). Renders run as one tracked job ("job"), each picture a sub-job "<job>.<k>";
// the sheet follows /api/progress for those and Cancel posts /api/jobs/<job>/cancel. Results open in the viewer.
const MK_PARTS=["face","hair","chest","arms","groin","legs","skin","setting"];
const MK_INFO={describe:["Describe","Turn up to 8 into words for a prompt"],fable:["Fable","Write a story, film beats or pictures from up to 8"],recursify:["Recursify","One small change per picture, from one picture"],
 fester:["Fester","Keep one part exactly, change all the rest"],meld:["Meld","Blend 2 to 4 pictures into one"],frankenstein:["Frankenstein","Build one figure from parts of 2 to 4 pictures"],stir:["Stir","Mix parts at random. It may not hold together"]};
const MK_API={frankenstein:"frank"};
const isPic=x=>isSrv(x)&&x.kind==="image",isMedia=x=>isSrv(x)&&(x.kind==="image"||x.kind==="video");
const MK_NEED={
 describe:s=>!s.length?"Pick something first":s.some(x=>x.note)?"Notes can't be described":!s.every(isMedia)?"Only items on the server can be described":s.length>8?"Describe at most 8 at a time":null,
 fable:s=>!s.length?"Pick something first":s.some(x=>x.note)?"Use pictures and clips (not notes)":!s.every(isMedia)?"Only items on the server can be used":s.length>8?"Use at most 8 items":null,
 recursify:s=>s.length!==1||!isPic(s[0])?"Pick exactly 1 picture":null,
 fester:s=>s.length!==1||!isPic(s[0])?"Pick exactly 1 picture":null,
 meld:s=>s.length<2||s.length>4||!s.every(isPic)?"Pick 2 to 4 pictures":null,
 frankenstein:s=>s.length<2||s.length>4||!s.every(isPic)?"Pick 2 to 4 pictures":null,
 stir:s=>s.length<2||!s.every(isPic)?"Pick 2 or more pictures":null};
const mkAct=act=>({act,label:MK_INFO[act][0],note:MK_INFO[act][1],need:MK_NEED[act],run:sel=>openMake(act,sel,{stack:ST.open||null})});
const MK={el:null,job:null,poll:null,busy:false};
const mkJob=a=>`mk${a.slice(0,3)}-${Date.now().toString(36)}${Math.random().toString(36).slice(2,6)}`;
const recText=c=>`mzqv, same man, same face, same body and proportions, same skin. Change only: ${c}.`;
const festText=(k,p)=>`mzqv, keep the ${k} exactly as in the picture. Everything else: ${p}.`;
const frankText=a=>"mzqv, one man built from the reference pictures: "+MK_PARTS.filter(p=>a[p]).map(p=>`${p} from picture ${a[p]}`).join("; ")+". Seamless, one consistent body and lighting.";
const clean=t=>String(t||"").replace(/\s+/g," ").trim().replace(/\.+$/,"");

function closeMake(){if(!MK.el)return;if(MK.poll)clearInterval(MK.poll);MK.poll=null;document.removeEventListener("keydown",MK.key,true);MK.el.remove();MK.el=null;}
addEventListener("hashchange",()=>{if(MK.el&&!MK.busy)closeMake();});

// open the sheet for an action. items: library items (pictures/clips); opts.stack: results also go into that stack
function openMake(act,items,opts={}){closeMake();if(V.el)closeViewer();
 const[title]=MK_INFO[act],all=items.filter(x=>x&&x.file),many=act==="meld"||act==="frankenstein"||act==="stir";
 const refs=many?all.filter(x=>x.kind==="image"):all,used=many?refs.slice(0,4):refs,cut=refs.length-used.length;
 const st=opts.stack&&state.stacks.find(s=>s.id===opts.stack);
 const back=document.createElement("div");back.className="mk-back";
 back.innerHTML=`<div class="mk" role="dialog" aria-modal="true" aria-label="${esc(title)}">
  <div class="mk-h"><h3>${esc(title)}</h3><button type="button" class="mk-x" data-mk="close" aria-label="Close">${ic("x")}</button></div>
  <div class="mk-refs">${used.map((x,k)=>`<figure><span class="mk-k">${k+1}</span><img src="${PRE+esc(encodeURIComponent(x.file))}" alt="${x.kind==="video"?"Clip":"Picture"} ${k+1}"></figure>`).join("")}</div>
  ${cut>0?`<p class="mk-note">${refs.length} pictures given: only the first 4 are used.</p>`:""}
  ${st?`<p class="mk-note">Results are also added to the stack "${esc(st.name)}".</p>`:""}
  <div class="mk-body"></div>
  <div class="mk-ins" hidden><div class="mk-l">This is what will be sent</div><pre class="mk-pre"></pre></div>
  <div class="mk-live" hidden><div class="mk-pv"></div><div class="mk-lt" aria-live="polite"></div><div class="mk-bar1"><i></i></div>
   <button type="button" class="mk-cx" data-mk="cancel" hidden>Cancel</button></div>
  <div class="mk-err" role="alert"></div><div class="mk-out"></div>
  <div class="mk-foot"><button type="button" data-mk="close">Close</button><button type="button" class="mk-go" data-mk="go">Render</button></div></div>`;
 const $m=s=>back.querySelector(s),body=$m(".mk-body"),pre=$m(".mk-pre"),err=$m(".mk-err"),out=$m(".mk-out"),go=$m(".mk-go");
 MK.el=back;MK.busy=false;
 const setIns=t=>{$m(".mk-ins").hidden=!t;pre.textContent=t||"";};
 const files=used.map(x=>x.file),base={stack:opts.stack||null};
 const num=(name,lab,v,lo,hi)=>`<label class="mk-f">${lab} <input type="number" data-in="${name}" min="${lo}" max="${hi}" value="${v}" inputmode="numeric"></label>`;
 const val=n=>{const i=$m(`[data-in="${n}"]`);return i?i.value:"";};
 const nOf=(n,lo,hi)=>Math.max(lo,Math.min(hi,parseInt(val(n),10)||lo));
 let spec;   // per action: {draw(), preview(), body(), done(r)}
 const saveNote=async text=>{   // into a chosen rend stack (or a new one)
  const rends=state.stacks.filter(s=>s.type==="rend"&&!s.locked_out);
  const pick=await new Promise(res=>{const ov=document.createElement("div");ov.className="adj-back";
   ov.innerHTML=`<div class="adj nd" role="dialog" aria-modal="true" aria-label="Save as note"><h3>Save as a note</h3>
    <p class="adj-note">Pick a rend stack, or make a new one.</p><select class="mk-sel" aria-label="Rend stack">${rends.map(s=>`<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("")}<option value="">New rend stack…</option></select>
    <input class="mk-nn" maxlength="60" placeholder="New stack name" aria-label="New stack name"${rends.length?" hidden":""}>
    <div class="adj-bar"><button type="button" data-nd="cancel">Cancel</button><button type="button" class="adj-ok" data-nd="save">Save</button></div></div>`;
   const sel=ov.querySelector("select"),nn=ov.querySelector(".mk-nn"),done=v=>{document.removeEventListener("keydown",k,true);ov.remove();res(v);};
   const k=e=>{if(e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();done(null);}};
   sel.onchange=()=>{nn.hidden=!!sel.value;};
   ov.addEventListener("click",e=>{if(e.target===ov)return done(null);const b=e.target.closest("[data-nd]");if(!b)return;
    done(b.dataset.nd==="save"?{sid:sel.value,name:nn.value.trim()}:null);});
   document.addEventListener("keydown",k,true);document.body.append(ov);sel.focus();});
  if(!pick)return null;let sid=pick.sid;
  try{if(!sid){const r=await post("/api/stacks",{name:pick.name||"Notes",type:"rend",items:[]});if(!r.ok)return"Not saved: "+(r.error||"refused");sid=r.stack.id;}
   const r=await post(`/api/stacks/${encodeURIComponent(sid)}/note`,{text:String(text).slice(0,4000)});if(!r.ok)return"Not saved: "+(r.error||"refused");
   await stacksFetch();return`Saved as a note in "${(state.stacks.find(s=>s.id===sid)||{}).name||"the stack"}".`;}
  catch(e){return"Not saved: lost connection";}};
 // hidden prompts: a text the writer made and the server keeps (a reference): no text, Send to Image sends the reference
 const heldCard=id=>`<div class="mk-card" data-ref="${esc(id)}"><p class="mk-txt mk-held">Written and kept on the server: unlock Troubleshooting to read it.</p><div class="mk-row">
   <button type="button" data-o="image">Send to Image</button></div><span class="mk-said" role="status"></span></div>`;
 const boxRef=n=>{const el=$m(`[data-in="${n}"]`),r=OMTPriv.ref(el);return r?{[n+"_ref"]:r}:{};};   // a box holding an AI rewrite
 const textCard=(t,extra="")=>`<div class="mk-card"><p class="mk-txt">${esc(t)}</p><div class="mk-row">
   <button type="button" data-o="copy">Copy</button><button type="button" data-o="image">Send to Image</button><button type="button" data-o="note">Save as note</button>${extra}</div><span class="mk-said" role="status"></span></div>`;
 out.addEventListener("click",async e=>{const b=e.target.closest("[data-o]");if(!b)return;const card=b.closest(".mk-card"),said=card&&card.querySelector(".mk-said");
  const tx=card&&card.querySelector(".mk-txt"),t=tx?tx.textContent:"";const o=b.dataset.o;
  if(o==="copy"){try{await navigator.clipboard.writeText(t);said.textContent="Copied.";}catch(_){said.textContent="Could not copy: select the text and copy it.";}return;}
  if(o==="image"){const ref=card&&card.dataset.ref;
   try{sessionStorage.setItem("omt_send",JSON.stringify(ref?{to:"image",prompt_ref:ref,from:"the Library's Describe"}:{to:"image",prompt:t}));}catch(_){return said.textContent="Browser storage is full.";}closeMake();goTo("image");return;}
  if(o==="note"){said.textContent="";const m=await saveNote(t);if(m)said.textContent=m;return;}
  if(o==="film"&&MK.beats){const dflt=(state.film&&state.film.clip)||5;b.disabled=true;
   // hidden prompts: written beats go as {title, line, prompt_ref, motion_ref} (camera + motion joined on the server)
   const shots=await Promise.all(MK.beats.map(async(x,k)=>{const base={title:"Beat "+(k+1),line:x.line||"",seconds:dflt,image:x.image||null,video:null};
    if(!x.prompt_ref)return{...base,prompt:x.prompt,motion:[x.camera,x.motion].filter(Boolean).join(". ")};
    let m={};try{m=await OMTPriv.compose([{ref:x.camera_ref},{ref:x.motion_ref}],". ");}catch(_){m={};}
    return{...base,prompt:"",prompt_ref:x.prompt_ref,motion:"",...(m.prompt_ref?{motion_ref:m.prompt_ref}:{})};}));b.disabled=false;
   try{sessionStorage.setItem("omt_send",JSON.stringify({to:"film",shots,autoMovie:false,title:"Fable"}));}catch(_){return said.textContent="Browser storage is full.";}
   closeMake();goTo("film");return;}
  if(o==="again"){const f=b.dataset.f;openMake("recursify",[libMap({file:f,kind:"image"})],opts);return;}});
 const showFiles=(fs,prompts)=>{if(!fs||!fs.length)return"";const list=fs.map((f,k)=>({src:"/out/"+f,file:f,id:"s:"+f,kind:"image",prompt:(prompts&&prompts[k])||""}));
  out.insertAdjacentHTML("beforeend",`<div class="mk-res">${fs.map((f,k)=>`<figure><button type="button" class="mk-rt" data-k="${k}" aria-label="Open result ${k+1}"><img src="/api/thumb/${esc(encodeURIComponent(f))}" alt=""></button>${act==="recursify"?`<button type="button" class="mk-ag" data-o="again" data-f="${esc(f)}">Again</button>`:""}</figure>`).join("")}</div>`);
  out.querySelectorAll(".mk-res").forEach(r=>r.onclick=e=>{const t=e.target.closest(".mk-rt");if(t)openViewer(list,+t.dataset.k,{from:t});});
  // the mini show is presenting these pictures (Keep / Open in Library there): the viewer waits to be asked
  if(!(window.OMTShow&&OMTShow.miniShowing&&OMTShow.miniShowing()))openViewer(list,0,{from:out.lastElementChild&&out.lastElementChild.querySelector(".mk-rt")});};

 const specs={
  describe:{go:"Describe",draw(){body.innerHTML=`<p class="mk-note">The writer looks at ${files.length>1?"each item":"the item"} and writes a prompt-ready description${files.length>1?", plus one combined description":""}.</p>`;},
   body:()=>({files}),writer:true,
   done(r){if(r.prompt_refs){out.innerHTML=r.prompt_refs.map((id,k)=>`<h4>${files.length>1?"Item "+(k+1):"Description"}</h4>`+heldCard(id)).join("")+(files.length>1&&r.combined_ref?`<h4>Combined</h4>`+heldCard(r.combined_ref):"");return;}
    out.innerHTML=(r.each||[]).map((t,k)=>`<h4>${files.length>1?"Item "+(k+1):"Description"}</h4>`+textCard(t)).join("")+(files.length>1?`<h4>Combined</h4>`+textCard(r.combined):"");}},
  fable:{go:"Write",draw(){body.innerHTML=`<fieldset class="mk-chips" role="radiogroup" aria-label="Output"><legend>Output</legend>
     ${[["story","Story"],["beats","Film beats"],["pictures","Pictures"],["all","All"]].map(([v,t],k)=>`<label><input type="radio" name="mk-out" value="${v}"${k?"":" checked"}><span>${t}</span></label>`).join("")}</fieldset>
    <label class="mk-f mk-col">Idea (optional)<textarea data-in="idea" data-rw-goal="story" rows="3" maxlength="1000" placeholder="Where it goes, a mood, a twist…"></textarea></label>
    <div class="mk-pn" hidden>${num("n","Pictures",4,1,6)}</div>`;
    const sync=()=>{const o=this.outv();$m(".mk-pn").hidden=!(o==="pictures"||o==="all");go.textContent=o==="story"||o==="beats"?"Write":"Write and render";
     setIns(o==="pictures"||o==="all"?"The writer writes a story from the selection, then turns it into beats. Each picture renders one beat's prompt (mzqv v4, ~1 MP, the selected pictures as references).":"");};
    body.querySelectorAll('[name="mk-out"]').forEach(i=>i.onchange=sync);sync();},
   outv:()=>($m('[name="mk-out"]:checked')||{}).value||"story",
   get writer(){return this.outv()==="story"||this.outv()==="beats";},
   body(){const o=this.outv();return{files,idea:val("idea").trim(),...boxRef("idea"),out:o,n:nOf("n",1,6)};},
   done(r){out.innerHTML="";MK.beats=null;
    if(r.story_ref&&!r.story)out.insertAdjacentHTML("beforeend",`<h4>Story</h4><div class="mk-card"><p class="mk-txt mk-held">Written and kept on the server: unlock Troubleshooting to read it.</p></div>`);
    if(r.story)out.insertAdjacentHTML("beforeend",`<h4>Story</h4><div class="mk-card"><p class="mk-txt mk-story">${esc(r.story)}</p><div class="mk-row"><button type="button" data-o="copy">Copy</button><button type="button" data-o="note">Save as note</button></div><span class="mk-said" role="status"></span></div>`);
    if(r.beats&&r.beats.length){MK.beats=r.beats.map((b,k)=>({...b,image:r.files&&r.files[k]?"/out/"+r.files[k]:null}));
     out.insertAdjacentHTML("beforeend",`<h4>Film beats</h4><div class="mk-card"><ol class="mk-beats">${r.beats.map(b=>`<li>${b.prompt&&(OMTPriv.unlocked||!OMTPriv.hiding)?esc(b.prompt):esc([b.title,b.line].filter(Boolean).join(": "))}<small>${(OMTPriv.unlocked||!OMTPriv.hiding)?esc([b.camera,b.motion].filter(Boolean).join(". ")):""}</small></li>`).join("")}</ol>
      <div class="mk-row"><button type="button" class="mk-prim" data-o="film">Send to Film</button></div><span class="mk-said" role="status"></span></div>`);}
    if(r.files&&r.files.length){out.insertAdjacentHTML("beforeend","<h4>Pictures</h4>");showFiles(r.files,(r.beats||[]).map(b=>b.prompt));}}},
  recursify:{draw(){body.innerHTML=`<label class="mk-f mk-col">Change (blank: the writer picks one small change per picture)<textarea data-in="change" data-rw-goal="nudge" rows="2" maxlength="300" placeholder="e.g. looking over his shoulder"></textarea></label>${num("n","Pictures",4,1,6)}`;
    const sync=()=>{const c=clean(val("change"));setIns(recText(c||"‹a small change the writer picks for each picture›"));};$m('[data-in="change"]').oninput=sync;sync();},
   body:()=>({file:files[0],change:clean(val("change")),...boxRef("change"),n:nOf("n",1,6)}),done(r){showFiles(r.files,(r.changes||[]).map(c=>c?recText(c):""));
    if(r.changes&&r.changes.some(Boolean))out.insertAdjacentHTML("afterbegin",`<ol class="mk-beats">${r.changes.map(c=>`<li>${esc(c)}</li>`).join("")}</ol>`);}},
  fester:{draw(){body.innerHTML=`<fieldset class="mk-chips" role="radiogroup" aria-label="Keep this part"><legend>Keep exactly</legend>${MK_PARTS.map((p,k)=>`<label><input type="radio" name="mk-keep" value="${p}"${k?"":" checked"}><span>${p}</span></label>`).join("")}</fieldset>
    <label class="mk-f mk-col">Everything else becomes<textarea data-in="prompt" data-rw-goal="edit" rows="3" maxlength="600" placeholder="e.g. standing in a rainy neon street at night"></textarea></label>${num("n","Pictures",3,2,4)}`;
    const sync=()=>setIns(festText(this.keep(),clean(val("prompt"))||"‹your prompt›"));body.addEventListener("input",sync);body.addEventListener("change",sync);sync();},
   keep:()=>($m('[name="mk-keep"]:checked')||{}).value||"face",
   check:()=>clean(val("prompt"))||boxRef("prompt").prompt_ref?null:"Say what everything else should become.",
   body(){return{file:files[0],keep:this.keep(),prompt:clean(val("prompt")),...boxRef("prompt"),n:nOf("n",2,4)};},done(r){showFiles(r.files,[r.instruction]);}},
  meld:{go:"Write the instruction",draw(){body.innerHTML=`<p class="mk-note">Step 1: the writer looks at the pictures and writes one instruction. Step 2: you read it, edit it if you like, then render.</p>
    <label class="mk-f mk-col mk-mi" hidden>Instruction (edit before rendering)<textarea data-in="ins" rows="5" maxlength="1200"></textarea></label>${num("n","Pictures",3,2,4)}`;
    $m('[data-in="ins"]').oninput=()=>setIns(this.ins());},
   ins:()=>{const t=clean(val("ins"));return t?(/^mzqv/i.test(t)?t:"mzqv, "+t)+".":"";},
   get writer(){return!this.ready;},
   // hidden prompts (ruling): the read-and-edit step only when unlocked; locked, Render sends the writer's instruction_ref
   body(){return this.ready?(this.insRef?{files,instruction_ref:this.insRef,n:nOf("n",2,4)}:{files,instruction:this.ins(),n:nOf("n",2,4)}):{files,preview:true};},
   check(){return this.ready&&!this.insRef&&!clean(val("ins"))?"The instruction is empty.":null;},
   done(r){if(!this.ready&&r.instruction_ref){this.ready=true;this.insRef=r.instruction_ref;setIns("‹the writer's instruction, kept on the server›");go.textContent="Render";
     err.textContent=(r.note?r.note+". ":"")+"The instruction is written and kept on the server (unlock Troubleshooting to read and edit it). Render when ready.";return"again";}
    if(!this.ready){this.ready=true;$m(".mk-mi").hidden=false;$m('[data-in="ins"]').value=r.instruction||"";setIns(this.ins());go.textContent="Render";
     err.textContent=r.note?r.note+".":"";try{$m('[data-in="ins"]').focus();}catch(_){}return"again";}
    showFiles(r.files,[r.instruction]);}},
  frankenstein:{draw(){body.innerHTML=`<p class="mk-note">For each part, pick the picture it comes from, or leave the part out.</p>
    <table class="mk-grid"><thead><tr><th scope="col">Part</th>${used.map((x,k)=>`<th scope="col"><img src="/api/thumb/${esc(encodeURIComponent(x.file))}" alt="Picture ${k+1}"><span>${k+1}</span></th>`).join("")}<th scope="col">None</th></tr></thead>
    <tbody>${MK_PARTS.map((p,i)=>`<tr><th scope="row">${p}</th>${used.map((x,k)=>`<td><input type="radio" name="mk-fr-${p}" value="${k+1}" aria-label="${p} from picture ${k+1}"${i%used.length===k?" checked":""}></td>`).join("")}<td><input type="radio" name="mk-fr-${p}" value="0" aria-label="leave out the ${p}"></td></tr>`).join("")}</tbody></table>
    ${num("n","Pictures",3,2,4)}`;const sync=()=>setIns(frankText(this.parts()));body.addEventListener("change",sync);sync();},
   parts(){const a={};for(const p of MK_PARTS){const v=+(($m(`[name="mk-fr-${p}"]:checked`)||{}).value||0);if(v)a[p]=v;}return a;},
   check(){return Object.keys(this.parts()).length?null:"Pick at least one part.";},
   body(){return{files,parts:this.parts(),n:nOf("n",2,4)};},done(r){showFiles(r.files,[r.instruction]);}},
  stir:{draw(){body.innerHTML=`<p class="mk-note">Each picture gets its parts from random pictures, with a random seed. It doesn't have to hold together.</p>${num("n","How many",6,1,12)}${num("seed","Seed (optional)","",0,2147483647)}`;
    setIns("For each picture: "+frankText(Object.fromEntries(MK_PARTS.map(p=>[p,"‹k›"]))).replace(/‹k›/g,"‹random 1–"+used.length+"›"));},
   body(){const s=val("seed").trim();return{files,n:nOf("n",1,12),...(s?{seed:parseInt(s,10)}:{})};},
   done(r){showFiles(r.files,(r.assignments||[]).map(frankText));
    if(r.assignments&&r.assignments.length)out.insertAdjacentHTML("afterbegin",`<ol class="mk-beats">${r.assignments.map(a=>`<li>${esc(MK_PARTS.map(p=>p+" "+a[p]).join(", "))}</li>`).join("")}</ol>`);}}};
 spec=specs[act];go.textContent=spec.go||"Render";spec.draw();
 body.querySelectorAll("[data-rw-goal]").forEach(t=>{t.dataset.rwContext=used.map(x=>x.hidden?"":(x.prompt||"")).filter(Boolean).map((p,k)=>`Picture ${k+1}: ${p}`).join("\n").slice(0,2000);});

 const inView=e=>e&&e.scrollIntoView({block:"nearest",behavior:RM.matches?"auto":"smooth"});   // the sheet is often taller than a phone
 // live progress for a running render job: follows "<job>" and "<job>.<k>" on /api/progress
 const live=(job,expect)=>{const box=$m(".mk-live"),lt=$m(".mk-lt"),bi=$m(".mk-bar1 i"),pv=$m(".mk-pv"),cx=$m(".mk-cx");
  box.hidden=false;cx.hidden=!!spec.writer;cx.disabled=false;cx.textContent="Cancel";const seen=[],t0=Date.now();lt.textContent=spec.writer?"The writer is working…":"Waiting for its turn…";inView(box);
  if(MK.poll)clearInterval(MK.poll);
  MK.poll=setInterval(async()=>{if(document.hidden)return;let p;try{p=await(await fetch("/api/progress",{cache:"no-store"})).json();}catch(_){return;}
   const el=((Date.now()-t0)/1000).toFixed(0)+"s";
   if(!p.job||(p.job!==job&&!String(p.job).startsWith(job+"."))){if(!spec.writer)lt.textContent=(seen.length?"Between pictures, ":"Writing, or waiting for its turn, ")+el;return;}
   if(!seen.includes(p.job))seen.push(p.job);
   const pct=p.total?Math.round(100*p.step/p.total):0,ph=p.phase==="denoising"?`step ${p.step}/${p.total||"?"}`:(p.phase||"");
   lt.textContent=`Picture ${seen.length}${expect?" of "+expect:""}, ${ph}, ${el}`;bi.style.transform=`scaleX(${(p.phase==="denoising"?pct:p.phase==="loading"?6:p.phase==="decoding"?97:0)/100})`;
   if(p.preview&&pv.dataset.src!==p.preview){pv.dataset.src=p.preview;pv.innerHTML=`<img src="${p.preview}" alt="Preview">`;}},500);
  return()=>{clearInterval(MK.poll);MK.poll=null;box.hidden=true;pv.innerHTML="";pv.dataset.src="";bi.style.transform="";};};

 const run=async()=>{if(MK.busy)return;const why=spec.check&&spec.check();if(why){err.textContent=why;return;}
  err.textContent="";const b=spec.body(),job=mkJob(act);MK.job=job;MK.busy=true;go.disabled=true;
  // the mini show (Task 13) for a step that makes pictures (writer-only steps: describe, a story, meld's instruction, make none);
  // its pictures are this job's sub-jobs "<job>.<k>"; Again falls back to this request when the server can't replay it
  const mini=!spec.writer&&!!window.OMTShow;
  if(mini)try{OMTShow.open({mode:'mini',jobId:job,kind:act,title,sub:true,expect:b.n||1,from:go,refEls:[...back.querySelectorAll(".mk-refs img")],
   refs:used.filter(x=>x.kind==="image").map(x=>"/api/thumb/"+encodeURIComponent(x.file)),resubmit:nid=>resubmit(nid)});}catch(e){console.warn("mini show:",e);}   // never blocks the render
  const resubmit=nid=>post("/api/lib/"+(MK_API[act]||act),{...base,...b,job:nid,...(b.seed!=null?{seed:Math.floor(Math.random()*2**31)}:{})});
  const stop=live(job,b.n||(act==="describe"||spec.writer?0:1));let r,lost=false;
  // a dropped connection (TypeError) may leave the job running (the panel keeps following it); a non-JSON 5xx ends it
  try{r=await post("/api/lib/"+(MK_API[act]||act),{...base,...b,job});}catch(e){lost=e instanceof TypeError;r={ok:false,error:lost?"lost connection. The job may still be running: see Activity":"the server answered with an error"};}
  if(mini&&!lost)safeShow(()=>OMTShow.settle(job,r));
  stop();MK.busy=false;MK.job=null;if(!MK.el)return;go.disabled=false;
  if(!r.ok&&!(r.files&&r.files.length)){err.textContent=(r.cancelled?"Cancelled.":"Failed: "+(UI.plain(r.error)||"unknown error"));inView(err);return;}
  const again=spec.done(r);if(again==="again")return;inView(out.lastElementChild);
  err.textContent=[r.cancelled?`Cancelled: ${r.files.length} finished before that.`:"",!r.ok&&!r.cancelled?`Failed: ${r.error||"unknown error"}. The ${r.files.length} that finished were kept.`:"",r.note?r.note+".":"",r.stack_note?r.stack_note+".":""].filter(Boolean).join(" ");
  if(r.files&&r.files.length){try{await refreshLib();}catch(_){}try{await stacksFetch();}catch(_){}if(lbq(".lb-grid"))reloadLib();}};
 back.addEventListener("click",async e=>{if(e.target===back&&!MK.busy)return closeMake();const b=e.target.closest("[data-mk]");if(!b)return;
  if(b.dataset.mk==="close"){if(MK.busy&&!await UI.ask({title:"Close this?",text:"The job keeps running. You can follow it in Activity.",yes:"Close it",no:"Stay"}))return;MK.busy=false;return closeMake();}
  if(b.dataset.mk==="go")return run();
  if(b.dataset.mk==="cancel"&&MK.job){b.disabled=true;b.textContent="Cancelling…";try{const r=await post(`/api/jobs/${encodeURIComponent(MK.job)}/cancel`,{});if(!r.ok){b.textContent=r.error||"Could not cancel";}}catch(_){b.textContent="Could not cancel";}}});
 MK.key=e=>{if(e.key!=="Escape"||V.el||!MK.el)return;if(document.querySelector(".adj-back"))return;e.preventDefault();e.stopImmediatePropagation();if(!MK.busy)closeMake();};
 document.addEventListener("keydown",MK.key,true);document.body.append(back);void back.offsetWidth;back.classList.add("on");
 try{(body.querySelector("textarea,input")||go).focus({preventScroll:true});}catch(_){}
 return back;}
window.openMake=openMake;
// the Troubleshooting unlock (or the switch) changed: redraw what shows prompts (the viewer's Prompt row, search)
addEventListener("omt:priv",()=>{if(V.el)updateUI();if(lbq(".lb-grid")){const i=lbq(".lb-search");if(i)i.placeholder=seekWord();draw();}});

const kindsOf=s=>new Set(s.map(x=>x.kind));
// what can be done with the picked ones. need() says why not; note: what it is for
const TGACTS=[
 {act:"stack",need:s=>!s.length?"Pick something first":!s.some(isSrv)?"Only items on the server can go in a stack":null,run:s=>doStack(s)},
 {act:"delete",need:s=>s.some(x=>x.note)?"A note is not a library file. Take it out of the stack instead.":s.length?null:"Pick something first",run:s=>doDelete(s)},
 ...["meld","frankenstein","stir","fable","recursify","fester","describe"].map(mkAct),
 {act:"join",label:"Join",note:"Clips one after another, or pictures side by side",need:s=>s.some(x=>x.note)?"Notes can't be joined":s.length<2?"Pick 2 or more":kindsOf(s).size>1?"Pick pictures or clips, not both":!s.every(isSrv)?"Items saved only on this device can't be joined":null,run:s=>doJoin(s)},
 {act:"cast",label:"Add to the cast",note:"The people in your film, up to 4 pictures",need:s=>!s.length?"Pick something first":!s.some(x=>x.kind==="image")?"Only pictures can join the cast":null,run:s=>doCast(s)}];
const actsNow=()=>ST.open?STACKACTS:TGACTS;

// the bar: the five things done most often; the rest is behind "Make with"
function tagBar(){const show=TG.on&&curRoute()==="library",v=$("#view-library");let b=TG.bar;
 if(!b){if(!show)return null;b=TG.bar=document.createElement("div");b.className="selbar";b.setAttribute("role","toolbar");b.setAttribute("aria-label","With the picked ones");b.addEventListener("click",onBar);document.body.append(b);}
 const sel=libSelection(),n=sel.length,srv=sel.some(isSrv),B=(k,i,t,off,cls="")=>`<button type="button" data-t="${k}" class="${cls}"${off||TG.busy?" disabled":""}>${ic(i)}<span>${t}</span></button>`;
 b.hidden=!show;const h=`<p class="tg-n" role="status" aria-live="polite"><b>${TG.busy&&TG.msg?esc(TG.msg):n?`${n} picked`:"Tap to pick"}</b>${TG.busy?"":`<button type="button" class="txt" data-t="${n?"clear":"all"}">${n?"Clear":"Pick all"}</button>`}</p>
  <div class="acts">${B("good","ok","Good",!srv,"good")+B("bad","x","Bad",!srv,"bad")+B("more","star","Make with",!n)+(ST.open?B("unstack","stack","Take out",!n):B("stack","stack","Stack",!srv))+B("delete","trash","Delete",!n||sel.some(x=>x.note))}</div>`;
 if(b._h!==h){const f=document.activeElement&&b.contains(document.activeElement)&&document.activeElement.dataset.t;b._h=h;b.innerHTML=h;if(f){const x=b.querySelector(`[data-t="${f}"]`)||b.querySelector(".txt");if(x)x.focus();}}
 if(v)v.style.paddingBottom=show?"150px":"";return b;}

async function onBar(e){const t=e.target.closest("[data-t]");if(!t||t.disabled||TG.busy)return;const k=t.dataset.t,sel=libSelection();
 if(k==="clear"){tagged.clear();tagItems.clear();return paintTags();}
 if(k==="all"){let n=0;for(const it of LB.view)if(it.id!=null){tagSet(it,true);n++;}paintTags();if(n&&!LB.done&&!ST.open)say(`Picked the ${n} that are loaded. More load as you scroll.`);return;}
 if(k==="good"||k==="bad"){const l=sel.filter(isSrv),was=new Map(l.map(i=>[i.file,i.mark||null])),r=await busy(`Marking ${l.length}…`,()=>mark(l,k));if(r){const here=new Set(r.files||was.keys()),yes=l.filter(i=>here.has(i.file));
  setTag(false);UI.toast(markedLine(yes.length,k,r.gone),{action:"Undo",run:()=>marksBack(yes,yes.map(i=>was.get(i.file)),mark)});}return;}
 if(k==="more")return makeWith(sel);
 return runAct(actsNow().find(x=>x.act===k),sel);}
async function runAct(a,sel){if(!a)return;const why=a.need&&a.need(sel);if(why)return say(why);
 try{await a.run(sel);}catch(err){TG.busy=false;say("That did not work: "+(err.message||err),9000);}}
function makeWith(sel){const l=actsNow().filter(a=>a.label);
 const d=UI.sheet({title:`Make with ${plural(sel.length,"item")}`,done:"Close",body:l.map(a=>{const why=a.need?a.need(sel):null;return UI.optRow({attr:`data-w="${a.act}"`,name:a.label,note:why||a.note||"",off:!!why},false);}).join("")});
 d.addEventListener("click",e=>{const b=e.target.closest("[data-w]");if(!b||b.disabled)return;d.close();runAct(l.find(a=>a.act===b.dataset.w),sel);});}

// ---- Join: clips are stitched into one clip, pictures laid side by side on one sheet (server: POST /api/lib/join) ----
async function doJoin(sel){const vids=sel[0].kind==="video",n=sel.length;
 // the mini show: a join is not a tracked job (no step progress); the panel finishes with the answer (settle)
 const jid=window.OMTShow?OMTShow.newJobId("join"):null;
 if(jid)try{OMTShow.open({mode:'mini',jobId:jid,kind:"join",title:vids?"Join clips":"Join pictures",tracked:false,again:false,
  refs:vids?[]:sel.slice(0,3).map(x=>"/api/thumb/"+encodeURIComponent(x.file)),from:document.querySelector('.tg-bar [data-act="join"]')});}catch(e){console.warn("mini show:",e);}
 const r=await busy(vids?`Joining ${n} clips… this can take a minute`:`Joining ${n} pictures…`,async()=>{
  try{return await post("/api/lib/join",{files:sel.map(x=>x.file)});}catch(e){return{ok:false,error:"lost connection ("+e.message+")"};}});
 if(jid)safeShow(()=>OMTShow.settle(jid,r||{ok:false,error:"unknown error"}));
 if(!r||!r.ok)return say("Join failed: "+((r&&r.error)||"unknown error"),12000);
 let it;try{const p=await libPage(0,1);if(p.items[0]&&p.items[0].file===r.file)it=p.items[0];}catch(_){}
 if(!it){const top=LB.items[0];it=libMap({file:r.file,kind:vids?"video":"image",prompt:"Joined: "+sel.map(x=>x.file).join(", "),t:Math.max(Date.now()/1000,top?top.t+1:0)});}
 if(!LB.ids.has(it.id)){LB.ids.add(it.id);LB.items.unshift(it);LB.off++;if(LB.total!=null)LB.total++;}
 setTag(false);draw();scrollTo({top:0,behavior:RM.matches?"auto":"smooth"});
 refreshLib();
 UI.toast(`Joined ${plural(n,vids?"clip":"picture")}.`,{ms:9000,action:"Show",run:()=>openViewer([it],0)});}

// ---- Delete: one confirm with the count; locked-stack items are refused by the server, skipped and listed ----
async function doDelete(sel){const n=sel.length,onScr=new Set(LB.view.map(x=>x.id)),off=sel.filter(x=>!onScr.has(x.id)).length;
 if(!await UI.ask({title:`Move ${plural(n,"item")} to the trash?`,yes:n>1?"Move them":"Move it",text:`${n>1?"They disappear":"It disappears"} from every device. The files stay on the box, in out/trash. Items in a locked stack are skipped.`
  +(off?` ${off} of the ${n} ${off>1?"are":"is"} not on this screen (picked in the viewer).`:"")}))return;
 const res=await busy(`Deleting ${n}…`,async()=>{const out={done:[],locked:[],fail:[]};
  for(const it of sel){
   try{if(isSrv(it)){const r=await post("/api/library/delete",{file:it.file});
     if(r.ok)out.done.push(it);
     else{const m=/locked stack '([^']*)'/.exec(r.error||"");(m?out.locked:out.fail).push({it,why:m?m[1]:(r.error||"refused")});}}
    else{await idbDel(it.id);out.done.push(it);}}   // saved only on this device: the existing local delete
   catch(e){out.fail.push({it,why:e.message||"failed"});}}
  return out;});
 const ids=new Set(res.done.map(x=>x.id));
  for(const it of res.done){tagged.delete(it.id);tagItems.delete(it.id);document.dispatchEvent(new CustomEvent("omt:deleted",{detail:{id:it.id,file:it.file}}));}
 try{await refreshLib();}catch(_){}
 if(!tagged.size)setTag(false);else paintTags();
 let t=`${plural(res.done.length,"item")} moved to the trash.`;
 if(res.locked.length)t+=` Skipped ${res.locked.length} in locked stacks: ${[...new Set(res.locked.map(x=>x.why))].join(", ")}.`;
 if(res.fail.length)t+=` ${res.fail.length} failed: ${[...new Set(res.fail.map(x=>x.why))].join("; ")}.`;
 say(t,15000);}

// ---- Add to stack: pick one, or make a new model / rend stack from the selection ----
async function doStack(sel){const srv=sel.filter(isSrv),left=sel.length-srv.length,files=srv.map(x=>x.file);let stacks=[];
 const d=UI.sheet({title:`Add ${plural(files.length,"item")} to a stack`,done:"Cancel",body:`${left?`<p class="sub">${left} saved only on this device can't go in a stack and ${left>1?"are":"is"} left out.</p>`:""}<div class="tg-list"><p class="sub">Loading…</p></div>
  <h3>A new stack</h3><input class="tg-name" maxlength="60" placeholder="Name" aria-label="Name of the new stack" autocomplete="off">
  <div class="btns"><button type="button" class="chip" data-new="model">New model stack</button><button type="button" class="chip" data-new="rend">New rend stack</button></div><p class="sub">${TYPES.model} ${TYPES.rend}</p>`});
 d.addEventListener("click",async e=>{const c=e.target.closest("[data-new],[data-sid]");if(!c||TG.busy)return;
  const nm=d.querySelector(".tg-name").value.trim(),before=c.dataset.sid?(stacks.find(s=>s.id===c.dataset.sid)||{items:[]}).items.length:0;d.close();
  const r=await busy("Adding to the stack…",async()=>{try{
    if(c.dataset.new)return await post("/api/stacks",{name:nm,type:c.dataset.new,items:files});
    return await post(`/api/stacks/${encodeURIComponent(c.dataset.sid)}/add`,{files});}catch(err){return{ok:false,error:"can't reach the server"};}});
  if(!r||!r.ok)return say("Not added: "+((r&&r.error)||"refused"),12000);
  const st=r.stack||{},got=(st.items||[]).length,sk=(r.skipped||[]).length;stacksFetch();
  let t=c.dataset.new?`Made "${st.name}" with ${plural(got,"item")}.`
   :`Added ${got-before} to "${st.name}"${got-before<files.length?` (${files.length-(got-before)} already there)`:""}.`;
  if(sk)t+=` ${sk} skipped (hidden).`;if(left)t+=` ${left} left out (only on this device).`;if(TG.on)setTag(false);
  UI.toast(t,{ms:9000,action:"Open",run:()=>{closeViewer();openStack(st.id);}});});
 try{const j=await(await fetch("/api/stacks",{cache:"no-store"})).json();stacks=(j.stacks||[]).filter(s=>!s.locked_out&&s.type!=="cast");}catch(_){}
 const L=d.querySelector(".tg-list");if(!L)return;
 L.innerHTML=stacks.length?stacks.map(s=>UI.optRow({attr:`data-sid="${esc(s.id)}"`,name:s.name||"(unnamed)",note:aboutStack(s)},false)).join(""):`<p class="sub">No stacks yet.</p>`;}

// ---- Add to cast (max 4, pictures only) ----
async function doCast(sel){const imgs=sel.filter(x=>x.kind==="image"),other=sel.length-imgs.length;let added=0,had=0,full=0,miss=0,why="";
 await busy("Adding to the cast…",async()=>{for(const it of imgs){
  if(state.castIds.includes(it.id)){had++;continue;}
  if(state.castIds.length>=4){full++;continue;}
  const r=await castToggle(it.id);if(r.ok)added++;else{miss++;why=r.error||"";}}});
 paintCast();
 if(!miss&&!full)setTag(false);let t=`Added ${added} to the cast (${state.castIds.length} of 4).`;
 if(had)t+=` ${had} already in it.`;if(full)t+=` ${full} not added: the cast holds 4.`;if(miss)t+=` ${miss} could not be added${why?" ("+why+")":""}.`;if(other)t+=` ${other} clip${other>1?"s":""} skipped.`;
 say(t,10000);}

// ---- drag-select (mouse): press on a tile and sweep across others; the range from the first tile to the one under the pointer takes the first tile's new state ----
document.addEventListener("pointerdown",e=>{
 if(!TG.on||e.pointerType!=="mouse"||e.button!==0)return;
 const t=e.target.closest&&e.target.closest("#view-library .lb-tile");if(!t)return;
 const k=+t.dataset.k,it=LB.view[k];if(!it||it.id==null)return;
 TG.drag={k0:k,on:!tagged.has(it.id),base:new Set(tagged),last:k,moved:false};},true);
document.addEventListener("pointermove",e=>{const d=TG.drag;if(!d)return;
 if(e.clientY<60)scrollBy(0,-24);else if(e.clientY>innerHeight-60)scrollBy(0,24);
 const el=document.elementFromPoint(e.clientX,e.clientY),t=el&&el.closest&&el.closest("#view-library .lb-tile");if(!t)return;
 const k=+t.dataset.k;if(k===d.last&&(d.moved||k===d.k0))return;
 d.moved=true;d.last=k;const lo=Math.min(d.k0,k),hi=Math.max(d.k0,k);
 LB.view.forEach((it,i)=>{if(it.id==null)return;const want=(i>=lo&&i<=hi)?d.on:d.base.has(it.id);if(want!==tagged.has(it.id))tagSet(it,want);});
 paintTags();});
const dragEnd=()=>{const d=TG.drag;TG.drag=null;if(d&&d.moved){TG.skipClick=true;setTimeout(()=>{TG.skipClick=false;},80);}};
document.addEventListener("pointerup",dragEnd);document.addEventListener("pointercancel",dragEnd);
document.addEventListener("keydown",e=>{if(e.key!=="Escape"||!TG.on||V.el||MK.el||UI.isOpen()||curRoute()!=="library")return;
 if(!TG.busy)setTag(false);});
document.addEventListener("omt:deleted",e=>{if(tagged.delete(e.detail.id)){tagItems.delete(e.detail.id);paintTags();}});
addEventListener("hashchange",()=>{if(curRoute()!=="library"){tagged.clear();tagItems.clear();viewerTags.clear();TG.on=false;TG.msg="";ST.pick=false;}tagBar();});

// ================= Stacks view (cards + stack page) =================
// ST: open = id of the stack page that is showing (null = the cards), items = its tiles, pick = choosing a cover.
const ST={open:null,items:[],pick:false,pending:null,msgT:0};
const curStack=()=>ST.open&&state.stacks.find(s=>s.id===ST.open)||null;
const noteItem=f=>String(f).startsWith("note:");   // prompt notes: text items in rend stacks, shown as text tiles (text in state.notes)
const countOf=st=>(st.items||[]).length;
const fileCount=st=>(st.items||[]).filter(f=>!noteItem(f)).length;
const stCallId=async(sid,path,body)=>{try{return await post(`/api/stacks/${encodeURIComponent(sid)}${path}`,body||{});}catch(e){return{ok:false,error:"lost connection ("+e.message+")"};}};
const stCall=(path,body)=>stCallId(ST.open,path,body);
const stMsg=t=>{if(t)UI.toast(t,{ms:7000});};
/* stack items */
function stackItems(st){return(st.items||[]).map(f=>{
 if(noteItem(f)){const t=state.notes[f]||"";return{id:f,kind:"note",note:true,text:t,prompt:t,file:null,src:""};}
 const lib=state.library.find(x=>x.file===f);if(lib)return{...lib,src:lib.b64,t:lib.ts/1000};
 return SEEN.get(f)||libMap({file:f,kind:/\.(mp4|webm|mov)$/i.test(f)?"video":"image"});});}
// they are only file names: what is older than the newest 400 is asked for, so that its mark, its flag and its length show. all: a stack that was just
// opened, where marks may have changed since; otherwise only what has not been asked for yet
const wanted=new Set();
async function fillStack(all){const id=ST.open;if(all)wanted.clear();const ask=ST.items.filter(i=>i.file&&!wanted.has(i.file)&&(all||!SEEN.has(i.file))&&!state.library.some(x=>x.file===i.file)).map(i=>i.file);if(!ask.length)return;
 ask.forEach(f=>wanted.add(f));let l;try{l=await libNamed(ask);}
 catch(e){ask.forEach(f=>wanted.delete(f));setTimeout(()=>ST.open===id&&lbq(".lb-grid")&&fillStack(all),4000);return;}   // no answer: once more in a moment
 l.forEach(i=>SEEN.set(i.file,{...i,src:i.b64,t:i.ts/1000}));const st=curStack();if(!st||ST.open!==id)return;ST.items=stackItems(st);draw();}
/* end stack items */
// the blank-tile colour: the stack's own, or one derived from its id
function hslHex(h,s,l){s/=100;l/=100;const k=n=>(n+h/30)%12,a=s*Math.min(l,1-l),f=n=>l-a*Math.max(-1,Math.min(k(n)-3,Math.min(9-k(n),1)));
 return"#"+[f(0),f(8),f(4)].map(x=>Math.round(x*255).toString(16).padStart(2,"0")).join("");}
const HEX6=/^#[0-9a-f]{6}$/i;
const stColor=st=>HEX6.test(st.color||"")?st.color:hslHex(parseInt(String(st.id).slice(0,4),16)%360||200,42,30);
const TYPES={model:"A model stack keeps pictures of one person or thing together.",rend:"A rend stack holds clips, pictures and notes, and can become a film.",cast:"The people in your film, up to 4 pictures."};
const aboutStack=st=>[plural(countOf(st),"item"),st.type+" stack",st.locked?"locked":"",st.hidden?"has a PIN":"",st.smoked?"smoked":""].filter(Boolean).join(", ");

window.stackCard=st=>{const el=document.createElement("button");el.type="button";el.dataset.id=st.id;
 if(st.locked_out){el.className="st-card st-out";el.setAttribute("aria-label","Hidden stack. Enter the PIN to open it.");
  el.innerHTML=`<span class="st-cov one">${ic("lock")}</span><b>Hidden</b><small>Enter the PIN to open</small>`;return el;}
 el.className="st-card"+(st.smoked?" smk":"");el.setAttribute("aria-label",`${st.name}, ${aboutStack(st)}`);
 const files=(st.items||[]).filter(f=>!noteItem(f)),four=st.cover?[st.cover]:files.length>3?files.slice(0,4):files.slice(0,1);
 el.innerHTML=`<span class="st-cov${four.length>1?"":" one"}" style="background:${esc(stColor(st))}">${four.map(f=>`<img src="${PRE+encodeURIComponent(f)}" alt="" loading="lazy">`).join("")}</span><b>${esc(st.name||"(unnamed)")}</b><small>${esc(aboutStack(st))}</small>`;
 el.querySelectorAll("img").forEach(im=>{im.onerror=()=>im.remove();});   // the cover file is gone (404): the stack's colour shows
 return el;};
function drawStacks(){const box=lbq(".lb-stacks");if(!box)return;const g=box.querySelector(".st-grid"),add=document.createElement("button");
 add.type="button";add.className="st-card st-add";add.dataset.sa="new";add.innerHTML=`<span class="st-cov one">${ic("plus")}</span><b>New stack</b><small>Keep things together</small>`;
 g.replaceChildren(...state.stacks.map(window.stackCard),add);
 box.querySelector(".st-lockall").hidden=!state.stacks.some(s=>s.hidden&&!s.locked_out);}

function drawPage(){const el=lbq(".st-page");if(!el)return;const st=curStack();el.hidden=!st;const chips=lbq(".lb-filters");if(chips)chips.hidden=!!st;
 if(!st){el.innerHTML="";el.dataset.sig="";return;}
 const sig=JSON.stringify([st.name,st.locked,st.hidden,st.smoked,st.color,st.type,countOf(st),ST.pick]);
 if(el.dataset.sig===sig)return;el.dataset.sig=sig;
 el.innerHTML=`<div class="st-h"><button type="button" class="back" data-sa="back">${ic("back")}Stacks</button><button type="button" class="chip" data-sa="menu">Stack actions</button></div>
  <h2 class="st-title">${esc(st.name)}</h2><p class="sub">${esc(aboutStack(st))}</p>
  ${ST.pick?`<div class="begin" role="status"><p>Tap a picture to make it the cover.</p><button type="button" class="chip" data-sa="nocover">No cover</button><button type="button" class="chip" data-sa="pickdone">Cancel</button></div>`:""}`;}
// everything a stack can do: [action, name, what it is for]
function stackMenu(st){const cast=st.type==="cast",row=([a,name,note,cls])=>`<button type="button" class="opt${cls?" "+cls:""}" data-sa="${a}"><span><b>${name}</b>${note?`<small>${note}</small>`:""}</span></button>`;
 const l=[...(st.type==="rend"?[["arrange","Make film","Put its clips, pictures and notes in order"],["addnote","Add a note","A scene idea or a prompt. In a film it becomes a beat"]]:[]),
  ["adjust","Add from the library",""],...["meld","frankenstein","stir","describe","fable"].map(a=>["mk-"+a,MK_INFO[a][0],MK_INFO[a][1]]),
  ...(cast?[]:[["rename","Rename",""]]),["cover","Set the cover",""],["lock",st.locked?"Unlock":"Lock",st.locked?"Its items can be deleted again":"It can't be dropped and its items can't be deleted"],
  ...(cast?[]:[["hide",st.hidden?"Remove the PIN":"Hide behind a PIN",st.hidden?"":"Out of sight on every page until the PIN is entered"]]),
  ["smoke",st.smoked?"Stop smoking":"Smoke",st.smoked?"":"Blurs its pictures until you press one"],...(st.hidden?[["lockall","Lock again","Puts every hidden stack out of sight"]]:[])];
 const d=UI.sheet({title:st.name||"Stack",done:"Close",body:l.map(row).join("")+`<label class="opt"><span><b>Colour</b><small>Shows when it has no cover</small></span><input type="color" data-sa="color" value="${esc(stColor(st))}"></label>
  <a class="opt" href="/api/stacks/${encodeURIComponent(st.id)}/rip" download data-sa="rip"><span><b>Download all</b><small>One zip file</small></span>${ic("save")}</a>${cast?"":row(["drop","Drop","Deletes the stack and moves its files to the trash","danger"])}`});
 d.addEventListener("click",e=>{const b=e.target.closest("button[data-sa]");if(!b)return;d.close();stackAct(b.dataset.sa);});
 d.addEventListener("change",async e=>{const i=e.target.closest('input[data-sa="color"]');if(!i)return;
  const r=await stCall("",{color:i.value});if(!r.ok)return stMsg("Colour not changed: "+(r.error||"refused"));applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));});}

function resetTags(){tagged.clear();tagItems.clear();viewerTags.clear();TG.on=false;TG.msg="";applyTagUI();}
function leaveStack(){if(!ST.open&&!ST.pick)return;ST.open=null;ST.pick=false;ST.items=[];resetTags();if(lbq(".lb-grid"))draw();}
function reloadLib(){if(!lbq(".lb-grid"))return;fresh0();LB.tiles.clear();
 const st=curStack();if(ST.open&&st)ST.items=stackItems(st);resetTags();draw();if(ST.open&&st)fillStack(true);more();}
function syncOpen(){if(!lbq(".lb-grid"))return;
 if(ST.open){const st=curStack();if(!st||st.locked_out){leaveStack();stMsg(st?"That stack is hidden again.":"That stack no longer exists.");return;}
  ST.items=stackItems(st);draw();fillStack();}
 else if(LB.filter==="stacks")drawStacks();}
document.addEventListener("omt:stacks",()=>{paintSmoke();paintCast();syncOpen();});

function paintSmoke(){for(const[id,el]of LB.tiles){el.classList.toggle("smk",String(id).startsWith("s:")&&state.smoked.has(String(id).slice(2)));}}
// a smoked tile clears while it is pressed or held (the viewer never smokes)
document.addEventListener("pointerdown",e=>{const t=e.target.closest&&e.target.closest(".smk");if(t)t.classList.add("held");},true);
["pointerup","pointercancel","dragend"].forEach(ev=>document.addEventListener(ev,()=>$$(".smk.held").forEach(x=>x.classList.remove("held")),true));

window.openStack=async id=>{
 if(curRoute()!=="library"){ST.pending=id;LB.filter="stacks";goTo("library");return;}
 await stacksFetch();let st=state.stacks.find(s=>s.id===id);if(!st)return stMsg("That stack no longer exists.");
 if(st.locked_out){if(!await unlockFlow(id))return;st=state.stacks.find(s=>s.id===id);if(!st||st.locked_out)return;}
 resetTags();ST.open=id;ST.pick=false;ST.items=stackItems(st);LB.filter="stacks";
 $$("#view-library .lb-f").forEach(x=>x.setAttribute("aria-pressed",String(x.dataset.f==="stacks")));
 draw();scrollTo(0,0);fillStack(true);};

// ---- PIN pad: resolves the PIN, or null when cancelled; check(pin) returns an error text to keep it open ----
function pinPad(title,sub,check){return new Promise(res=>{
 const back=document.createElement("div");back.className="pp-back";
 back.innerHTML=`<div class="pp" role="dialog" aria-modal="true" aria-label="${esc(title)}"><h3>${esc(title)}</h3><p class="pp-sub">${esc(sub||"")}</p>
  <div class="pp-dots" aria-live="polite"></div><div class="pp-err" role="alert"></div>
  <div class="pp-keys">${[1,2,3,4,5,6,7,8,9].map(n=>`<button type="button" data-k="${n}">${n}</button>`).join("")}<button type="button" data-k="back" aria-label="Delete the last digit">${ic("back")}</button><button type="button" data-k="0">0</button><button type="button" data-k="ok" class="pp-ok">OK</button></div>
  <button type="button" class="pp-cancel" data-k="cancel">Cancel</button></div>`;
 let pin="",wait=false;const dots=back.querySelector(".pp-dots"),err=back.querySelector(".pp-err");
 const paint=()=>{dots.textContent=pin?"●".repeat(pin.length):"Enter the PIN";dots.classList.toggle("has",!!pin);};
 const close=v=>{document.removeEventListener("keydown",key,true);back.remove();res(v);};
 const submit=async()=>{if(wait)return;if(pin.length<4){err.textContent="Use at least 4 digits.";return;}
  wait=true;const e=check?await check(pin):null;wait=false;if(e){err.textContent=e;pin="";paint();return;}close(pin);};
 const press=k=>{if(wait)return;err.textContent="";if(k==="ok")submit();else if(k==="cancel")close(null);
  else if(k==="back"){pin=pin.slice(0,-1);paint();}else if(pin.length<12){pin+=k;paint();}};
 const key=e=>{if(/^\d$/.test(e.key))press(e.key);else if(e.key==="Backspace")press("back");else if(e.key==="Enter")press("ok");
  else if(e.key==="Escape")press("cancel");else return;e.preventDefault();e.stopImmediatePropagation();};
 back.addEventListener("click",e=>{const b=e.target.closest("[data-k]");if(b)press(b.dataset.k);else if(e.target===back)press("cancel");});
 document.addEventListener("keydown",key,true);document.body.append(back);paint();
 try{back.querySelector('[data-k="5"]').focus({preventScroll:true});}catch(_){}});}

async function unlockFlow(id){
 const pin=await pinPad("Hidden stack","Enter the PIN to open it.",async x=>{let r;
  try{r=await post(`/api/stacks/${encodeURIComponent(id)}/unlock`,{pin:x});}catch(e){return"Lost connection. Try again.";}
  return r.ok?null:(r.error||"Wrong PIN");});
 if(!pin)return false;await stacksFetch();await refreshLib();reloadLib();return true;}
async function lockAgain(){
 try{await post("/api/stacks/lock-all",{});}catch(e){return stMsg("Could not lock: "+e.message);}
 await stacksFetch();await refreshLib();reloadLib();stMsg("Locked. Hidden stacks and their items are out of sight again.");}

// an entered PIN lasts 30 minutes. When it has run out (asked once a minute while one is open), what it showed leaves this page as well
let pins=0;
document.addEventListener("omt:stacks",()=>{const n=(state.stacks||[]).filter(s=>s.hidden&&!s.locked_out).length,less=n<pins;pins=n;if(!less)return;if(V.el)closeViewer();refreshLib();reloadLib();});
setInterval(()=>{if(pins&&!document.hidden)stacksFetch();},60000);

// ---- stack actions ----
async function setCover(file){const r=await stCall("",{cover:file});
 if(!r.ok)return stMsg("Cover not changed: "+(r.error||"refused"));
 ST.pick=false;applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));stMsg(file?"Cover set.":"Cover removed. The stack shows a blank tile.");}
async function hideStack(st){
 if(st.hidden){
  const ok=await pinPad("Unhide this stack","Enter its PIN to remove the PIN.",async x=>{const r=await stCall("/pin",{pin:null,old_pin:x});return r.ok?null:(r.error||"Wrong PIN");});
  if(!ok)return;await stacksFetch();await refreshLib();reloadLib();return stMsg("The PIN is removed. The stack is visible again.");}
 const p1=await pinPad("Choose a PIN","4 to 12 digits. Anyone with the PIN can open this stack.");if(!p1)return;
 const p2=await pinPad("Confirm the PIN","Enter it again.",async x=>x===p1?null:"The PINs don't match.");if(!p2)return;
 const others=state.stacks.some(s=>s.id!==st.id&&s.hidden&&!s.locked_out);   // other hidden stacks open in this browser get locked by lock-all too
 const r=await stCall("/pin",{pin:p1});if(!r.ok)return stMsg("Not hidden: "+(r.error||"refused"));
 // setting a PIN also unlocks it for you; lock straight away so its items leave the library now
 try{await post("/api/stacks/lock-all",{});}catch(e){}
 await stacksFetch();await refreshLib();reloadLib();
 const now=state.stacks.find(s=>s.id===st.id);   // say "Hidden" only when the server really shows it locked out
 stMsg(now&&now.locked_out?"Hidden. Tap its Hidden card and enter the PIN to open it."+(others?" Other unlocked hidden stacks were locked too.":""):"Hidden, but could not lock. Use Lock again.");}
async function dropStack(st){if(st.locked)return stMsg("Unlock it first. A locked stack can't be dropped.");const n=fileCount(st),nn=countOf(st)-n;
 if(!await UI.ask({title:`Drop "${st.name}"?`,yes:"Drop it",text:(n?`Its ${plural(n,"item")} ${n===1?"goes":"go"} to the trash on the box (out/trash) and ${n===1?"disappears":"disappear"} from every device. Items that are also in another locked or hidden stack are kept.`:"There is nothing in it.")+(nn?` Its ${plural(nn,"note")} ${nn===1?"is":"are"} deleted too.`:"")}))return;
 const r=await stCall("/drop",{});if(!r.ok)return stMsg("Not dropped: "+(r.error||"refused"));
 ST.open=null;ST.pick=false;ST.items=[];resetTags();
 await stacksFetch();await refreshLib();reloadLib();stMsg(`Dropped "${st.name}". ${(r.trashed||[]).length} item${(r.trashed||[]).length===1?"":"s"} moved to the trash.`);}

async function adjustStack(st){
 const ov=document.createElement("div");ov.className="adj-back";
 ov.innerHTML=`<div class="adj" role="dialog" aria-modal="true" aria-label="Add to ${esc(st.name)}"><h3>Add to "${esc(st.name)}"</h3>
  <p class="adj-note">Tap pictures and clips to pick them. To take items out, use Select and Take out.</p>
  <div class="adj-grid">Loading…</div><div class="adj-err" role="alert"></div>
  <div class="adj-bar"><button type="button" data-ad="cancel">Cancel</button><button type="button" class="adj-ok" data-ad="add" disabled>Add</button></div></div>`;
 document.body.append(ov);const grid=ov.querySelector(".adj-grid"),ok=ov.querySelector(".adj-ok"),err=ov.querySelector(".adj-err");
 const pick=new Set(),done=()=>{document.removeEventListener("keydown",key,true);ov.remove();};
 const key=e=>{if(e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();done();}};document.addEventListener("keydown",key,true);
 let items=[];try{const have=new Set(st.items);items=(await libItems()).filter(x=>isSrv(x)&&!have.has(x.file));}catch(e){grid.textContent="Could not load the library: "+e.message;}
 if(!items.length&&!grid.textContent.startsWith("Could"))grid.textContent="Everything in the library is already in this stack.";
 else if(items.length){grid.textContent="";grid.append(...items.map(it=>{const b=document.createElement("button");b.type="button";b.className="adj-t";b.dataset.f=it.file;
  b.setAttribute("aria-pressed","false");b.setAttribute("aria-label",(it.kind==="video"?"Clip: ":"Picture: ")+(((OMTPriv.unlocked||!OMTPriv.hiding)?String(it.prompt||"").slice(0,60):"")||it.file));
  b.innerHTML=`<img src="${esc(it.thumb)}" loading="lazy" alt="">${it.kind==="video"?`<i class="len">${ic("play")}Clip</i>`:""}`;return b;}));}
 ov.addEventListener("click",async e=>{if(e.target===ov)return done();
  const t=e.target.closest(".adj-t");if(t){const on=!pick.has(t.dataset.f);on?pick.add(t.dataset.f):pick.delete(t.dataset.f);t.setAttribute("aria-pressed",String(on));
   ok.disabled=!pick.size;ok.textContent=pick.size?`Add ${pick.size}`:"Add";err.textContent="";return;}
  const b=e.target.closest("[data-ad]");if(!b)return;if(b.dataset.ad==="cancel")return done();
  if(!pick.size)return;ok.disabled=true;const r=await stCall("/add",{files:[...pick]});ok.disabled=false;
  if(!r.ok){err.textContent=r.error||"refused";return;}   // e.g. the cast holds 4
  applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));done();
  stMsg(`Added ${pick.size-(r.skipped||[]).length} to "${r.stack.name}".`+((r.skipped||[]).length?` ${r.skipped.length} skipped (hidden).`:""));});}

// ---- prompt notes: dialog(title, text, save). save(text) returns an error text to keep it open, or null once saved. Resolves true when saved ----
function noteDialog(title,text,save){return new Promise(res=>{
 const ov=document.createElement("div");ov.className="adj-back";
 ov.innerHTML=`<div class="adj nd" role="dialog" aria-modal="true" aria-label="${esc(title)}"><h3>${esc(title)}</h3>
  <p class="adj-note">A scene idea or a prompt. In a film a note becomes a beat: a picture is rendered from it, then animated.</p>
  <textarea class="nd-t" rows="6" maxlength="4000" aria-label="Note text">${esc(text||"")}</textarea><div class="adj-err" role="alert"></div>
  <div class="adj-bar"><button type="button" data-nd="cancel">Cancel</button><button type="button" class="adj-ok" data-nd="save">Save</button></div></div>`;
 const ta=ov.querySelector("textarea"),err=ov.querySelector(".adj-err"),ok=ov.querySelector(".adj-ok");let wait=false;
 const done=v=>{document.removeEventListener("keydown",key,true);ov.remove();res(v);};
 const key=e=>{if(e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();done(false);}};
 const go=async()=>{if(wait)return;const v=ta.value.trim();if(!v){err.textContent="Write something first.";return;}
  wait=true;ok.disabled=true;const m=await save(v);wait=false;ok.disabled=false;if(m){err.textContent=m;return;}done(true);};
 ov.addEventListener("click",e=>{if(e.target===ov)return done(false);const b=e.target.closest("[data-nd]");if(!b)return;if(b.dataset.nd==="cancel")done(false);else go();});
 document.addEventListener("keydown",key,true);document.body.append(ov);
 try{ta.focus({preventScroll:true});ta.setSelectionRange(ta.value.length,ta.value.length);}catch(_){}});}
const putStack=r=>applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));
async function addNote(st){let nid=null;
 const ok=await noteDialog("Add a note","",async v=>{const r=await stCallId(st.id,"/note",{text:v});if(!r.ok)return r.error||"refused";
  state.notes[r.note]=r.text;nid=r.note;putStack(r);return null;});
 if(ok)stMsg("Note added.");return ok?nid:null;}
async function noteEdit(it,sid=ST.open){if(!it||!it.note)return false;
 const ok=await noteDialog("Edit note",state.notes[it.id]??it.text,async v=>{const r=await stCallId(sid,"/note/"+encodeURIComponent(it.id),{text:v});
  if(!r.ok)return r.error||"refused";state.notes[it.id]=r.text;LB.tiles.delete(it.id);applyStacks(state.stacks);return null;});
 if(ok)stMsg("Note saved.");return ok;}

// ================= Arrange: order a rend stack's clips, pictures and notes, then make the film =================
// Order, trims and "left out" persist in localStorage omt_arrange_<stackId> until the film is made. Make film / Open in Film hand the beats
// to the Film page through sessionStorage "omt_send" = {to:"film", shots:[...], autoMovie, title}.
const AK=id=>"omt_arrange_"+id,isVid=f=>/\.(mp4|webm|mov)$/i.test(f);
window.arrange=async function(sid){
 await stacksFetch();const st=state.stacks.find(x=>x.id===sid);
 if(!st)return stMsg("That stack no longer exists.");
 if(st.locked_out)return stMsg("That stack is hidden. Unlock it first.");
 if(st.type!=="rend")return stMsg("Make film is for rend stacks.");
 const lib={};try{for(const x of await libItems())if(x.file)lib[x.file]=x;}catch(e){for(const x of state.library)if(x.file)lib[x.file]=x;}
 const mk=f=>noteItem(f)?{key:f,kind:"note",note:true}:{key:f,kind:isVid(f)?"video":"image",file:f};
 const textOf=x=>x.note?(state.notes[x.key]||""):((lib[x.file]||{}).prompt||"");
 const noText=x=>x.note||!OMTPriv.hiding?"(no prompt)":"(prompt hidden)";   // hidden prompts: the server sends none
 let sv={};try{sv=JSON.parse(localStorage.getItem(AK(sid))||"null")||{};}catch(e){}
 const rest=new Map(st.items.map(mk).map(x=>[x.key,x])),A={items:[],trims:{...(sv.trims||{})},out:new Set(sv.out||[]),dur:{}};
 for(const k of sv.order||[]){const x=rest.get(k);if(x){A.items.push(x);rest.delete(k);}}
 A.items.push(...rest.values());   // saved order first, anything new at the end
 const el=document.createElement("div");el.className="ar";el.setAttribute("role","dialog");el.setAttribute("aria-modal","true");el.setAttribute("aria-label","Make film: "+st.name);
 el.innerHTML=`<div class="ar-top"><button type="button" class="back" data-ar="close">${ic("back")}Back</button><h2 class="ar-title">Make film: ${esc(st.name)}</h2></div>
  <div class="ar-bar"><button type="button" data-ar="note">Add a note</button><button type="button" data-ar="auto">Auto order</button><span class="ar-sp"></span>
   <button type="button" data-ar="open">Open in Film</button><button type="button" class="ar-go" data-ar="make">Make film</button></div>
  <div class="ar-msg" role="status" aria-live="polite"></div><div class="ar-prop" hidden></div>
  <div class="ar-body"><ol class="ar-list"></ol></div><div class="ar-sum"></div>`;
 document.body.append(el);
 const list=el.querySelector(".ar-list"),msgEl=el.querySelector(".ar-msg"),prop=el.querySelector(".ar-prop"),sumEl=el.querySelector(".ar-sum"),body=el.querySelector(".ar-body");
 const asay=t=>{msgEl.textContent=t||"";};
 const active=()=>A.items.filter(x=>!A.out.has(x.key));
 const lab=x=>x.note?"Note":x.kind==="video"?"Clip":"Still";
 const persist=()=>{try{localStorage.setItem(AK(sid),JSON.stringify({order:A.items.map(x=>x.key),trims:A.trims,out:[...A.out]}));}catch(e){}};
 const thumb=x=>x.note?`<span class="ar-note">${esc((state.notes[x.key]||"").slice(0,160))}</span>`
  :x.kind==="video"?`<video src="/out/${encodeURIComponent(x.file)}#t=0.1" muted preload="metadata" playsinline></video><span class="ar-play" aria-hidden="true">${ic("play")}</span>`
  :`<img src="/api/thumb/${encodeURIComponent(x.file)}" alt="" loading="lazy">`;
 function summary(){const a=active(),c=a.filter(x=>x.kind==="video").length,p=a.filter(x=>x.kind==="image").length,n=a.filter(x=>x.note).length;
  sumEl.textContent=`${a.length} in the film: ${c} clip${c===1?"":"s"}, ${p} still${p===1?"":"s"}, ${n} note${n===1?"":"s"}`+(A.items.length>a.length?`, ${A.items.length-a.length} left out`:"")
   +(p||n?". Stills and notes are rendered on the GPU first (a few minutes each), then animated, then everything is stitched.":".");
  el.querySelector('[data-ar="auto"]').disabled=a.length<2;el.querySelector('[data-ar="make"]').disabled=!a.length;el.querySelector('[data-ar="open"]').disabled=!a.length;}
 function draw(focus){let n=0;
  list.innerHTML=A.items.map((x,i)=>{const off=A.out.has(x.key),tr=A.trims[x.key],d=A.dur[x.file];if(!off)n++;
   return `<li class="ar-row${off?" ar-off":""}" data-k="${esc(x.key)}">
    <button type="button" class="ar-h" data-ar="drag" aria-label="Drag to reorder, or press the arrow keys" title="Drag to reorder">${ic("grip")}</button>
    <span class="ar-n">${off?"–":n}</span><span class="ar-th">${thumb(x)}</span>
    <span class="ar-b"><span class="ar-k">${lab(x)}${x.kind==="video"&&d?`, ${d.toFixed(1)} s`:""}${off?", left out":""}</span><span class="ar-p">${esc(textOf(x)||noText(x))}</span></span>
    <span class="ar-ctl">${x.kind==="video"?`<label class="ar-tl">first <input type="number" class="ar-tr" data-ar="trim" min="0.5" step="0.5"${d?` max="${d.toFixed(1)}"`:""} placeholder="all" value="${tr||""}" aria-label="Keep only the first N seconds of this clip"> s</label>`:""}
     ${x.note?`<button type="button" data-ar="edit" aria-label="Edit the note">${ic("edit")}</button>`:""}
     <button type="button" data-ar="up" aria-label="Move up"${i===0?" disabled":""}>${ic("rise")}</button><button type="button" data-ar="down" aria-label="Move down"${i===A.items.length-1?" disabled":""}>${ic("fall")}</button>
     <button type="button" data-ar="out" aria-label="${off?"Put back in the film":"Leave out of the film"}" title="${off?"Put back in the film":"Leave out of the film"}">${ic(off?"undo":"x")}</button></span></li>`;}).join("");
  list.querySelectorAll("video").forEach(v=>v.addEventListener("loadedmetadata",()=>{   // learn each clip's length for the trim limit and the beat's seconds
   const row=v.closest(".ar-row"),x=A.items.find(y=>y.key===row.dataset.k);if(!x||!isFinite(v.duration))return;A.dur[x.file]=v.duration;
   const k=row.querySelector(".ar-k");if(k&&!/ s/.test(k.textContent))k.textContent=k.textContent.replace("Clip","Clip, "+v.duration.toFixed(1)+" s");
   const t=row.querySelector(".ar-tr");if(t)t.max=v.duration.toFixed(1);}));
  if(focus){const q=n=>list.querySelector(`[data-k="${focus[0]}"] [data-ar="${n}"]`);let b=q(focus[1]);if(!b||b.disabled)b=q(focus[1]==="up"?"down":"up");if(b&&!b.disabled)b.focus();}
  summary();persist();}
 const move=(k,d,f)=>{const i=A.items.findIndex(x=>x.key===k),j=i+d;if(i<0||j<0||j>=A.items.length)return;
  [A.items[i],A.items[j]]=[A.items[j],A.items[i]];draw([k,f||(d<0?"up":"down")]);};
 const key=e=>{if(e.key==="Escape"&&!document.querySelector(".adj-back,.pp-back")){e.preventDefault();e.stopImmediatePropagation();close();}};
 function close(){document.removeEventListener("keydown",key,true);el.remove();}
 document.addEventListener("keydown",key,true);

 // drag by the handle (pointer events); the arrow keys on a focused handle move it too
 let D=null;
 list.addEventListener("pointerdown",e=>{const h=e.target.closest(".ar-h");if(!h||e.button>0||!prop.hidden)return;e.preventDefault();
  try{list.setPointerCapture(e.pointerId);}catch(_){}   // capture on the list: the handle itself moves in the DOM while dragging
  const row=h.closest(".ar-row");row.classList.add("ar-drag");D={row,id:e.pointerId};});
 list.addEventListener("pointermove",e=>{if(!D||e.pointerId!==D.id)return;
  const br=body.getBoundingClientRect();if(e.clientY<br.top+48)body.scrollTop-=16;else if(e.clientY>br.bottom-48)body.scrollTop+=16;
  for(const r of list.children){if(r===D.row)continue;const b=r.getBoundingClientRect();
   if(e.clientY>=b.top&&e.clientY<=b.bottom){if(e.clientY<b.top+b.height/2)r.before(D.row);else r.after(D.row);break;}}});
 const dragEnd=e=>{if(!D||e.pointerId!==D.id)return;const row=D.row;D=null;row.classList.remove("ar-drag");
  const by=new Map(A.items.map(x=>[x.key,x]));A.items=[...list.children].map(r=>by.get(r.dataset.k));draw([row.dataset.k,"drag"]);};
 list.addEventListener("pointerup",dragEnd);list.addEventListener("pointercancel",dragEnd);
 list.addEventListener("keydown",e=>{const h=e.target.closest(".ar-h");if(h&&(e.key==="ArrowUp"||e.key==="ArrowDown")){e.preventDefault();move(h.closest(".ar-row").dataset.k,e.key==="ArrowUp"?-1:1,"drag");}});
 list.addEventListener("change",e=>{const t=e.target.closest('[data-ar="trim"]');if(!t)return;const k=t.closest(".ar-row").dataset.k,v=parseFloat(t.value);
  if(v>0){A.trims[k]=A.dur[k]?Math.min(v,A.dur[k]):v;t.value=A.trims[k];}else{delete A.trims[k];t.value="";}persist();});

 // Auto order: the writer proposes, you accept or cancel
 let prev=null;
 function closeProp(){prop.hidden=true;prop.innerHTML="";list.removeAttribute("inert");prev=null;}
 async function autoOrder(){const act=active();if(act.length<2)return;const btn=el.querySelector('[data-ar="auto"]');btn.disabled=true;
  asay("Asking the writer to read the prompts and look at each picture… this can take a minute.");
  let r;try{r=await post("/api/lib/order",{items:act.map(x=>x.note?{note:textOf(x),prompt:textOf(x)}:{file:x.file,prompt:textOf(x)})});}
  catch(e){r={ok:false,error:"lost connection ("+e.message+")"};}
  summary();if(!r.ok)return asay("Auto order failed: "+(r.error||"refused"));
  if(r.fallback)return asay("Auto order: "+(r.note||"your order is kept")+".");
  prev={act,order:r.order,why:r.why||[]};asay("");
  prop.innerHTML=`<h3>Proposed order</h3><ol>${r.order.map((i,k)=>{const x=act[i];
   return `<li><span class="ar-pt"><b>${k+1}.</b> ${lab(x)}: ${esc((textOf(x)||noText(x)).slice(0,90))}</span><em>${esc(prev.why[k]||"")}</em></li>`;}).join("")}</ol>
   <div class="ar-pbar"><button type="button" data-ar="reject">Cancel</button><button type="button" class="ar-go" data-ar="accept">Accept</button></div>`;
  prop.hidden=false;list.setAttribute("inert","");prop.scrollIntoView({block:"nearest"});}

 // hand the beats to the Film page
 async function toFilm(auto){const act=active();if(!act.length)return;const dflt=(state.film&&state.film.clip)||5;
  // hidden prompts: each item's stored prompt goes to the Film page as a reference (one call for all)
  const want=act.filter(x=>!x.note&&x.file).map(x=>x.file);let refs={};
  if(OMTPriv.hiding){try{refs=await OMTPriv.libRefs(want);}catch(e){return asay("Not handed to Film: "+(e.message||"could not get the prompts"));}
  }   // the lookup failed: nothing is handed over. An item missing from refs has no stored prompt (a beat from the picture alone)
  const pt=(x,t)=>refs[x.file]?{line:"",prompt:"",prompt_ref:refs[x.file]}:{prompt:t};
  const shots=act.map(x=>{const t=textOf(x);
   if(x.note)return{title:"Note",prompt:t,motion:"",seconds:dflt,image:null,video:null};
   if(x.kind==="video"){const tr=+A.trims[x.key]>0?+A.trims[x.key]:0,d=A.dur[x.file]||0,sec=tr?(d?Math.min(tr,d):tr):(d||dflt);
    return{title:"Clip",...pt(x,t),motion:"",seconds:Math.round(sec*100)/100,image:null,video:"/out/"+x.file,...(tr?{trim:tr}:{})};}
   return{title:"Still",...pt(x,t),motion:"",seconds:dflt,image:"/out/"+x.file,video:null};});
  try{sessionStorage.setItem("omt_send",JSON.stringify({to:"film",shots,autoMovie:!!auto,title:st.name,arrKey:auto?AK(sid):null,stack:sid}));}
  catch(e){return asay("Could not hand over to the Film page: browser storage is full ("+(e.name||"error")+").");}
  close();goTo("film");}

 el.addEventListener("click",async e=>{const b=e.target.closest("[data-ar]");if(!b||b.disabled)return;const a=b.dataset.ar,row=b.closest(".ar-row"),k=row&&row.dataset.k;
  if(a==="close")return close();
  if(a==="up")return move(k,-1);if(a==="down")return move(k,1);
  if(a==="out"){if(A.out.has(k))A.out.delete(k);else A.out.add(k);return draw([k,"out"]);}
  if(a==="edit"){if(await noteEdit({id:k,note:true},sid))draw([k,"edit"]);return;}
  if(a==="note"){const id=await addNote(st);if(id){A.items.push({key:id,kind:"note",note:true});draw();body.scrollTop=body.scrollHeight;}return;}
  if(a==="auto")return autoOrder();
  if(a==="accept"&&prev){const inP=new Set(prev.act),rest=A.items.filter(x=>!inP.has(x));A.items=prev.order.map(i=>prev.act[i]).concat(rest);closeProp();draw();return asay("The proposed order is applied. Drag or use the arrows to adjust it.");}
  if(a==="reject"){closeProp();return asay("Your order is kept.");}
  if(a==="make")return toFilm(true);if(a==="open")return toFilm(false);});
 draw();try{el.querySelector('[data-ar="close"]').focus({preventScroll:true});}catch(_){}
};

async function stackAct(a){const st=curStack();
 if(a==="back")return leaveStack();
 if(a==="new")return newStack();if(a==="lockall")return lockAgain();
 if(!st)return;
 if(a==="menu")return stackMenu(st);
 if(a==="rename"){const nm=await UI.askText({title:"Rename the stack",label:"Name",value:st.name,yes:"Rename"});if(!nm)return;
  const r=await stCall("",{name:nm});if(!r.ok)return stMsg("Not renamed: "+(r.error||"refused"));applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));return stMsg("Renamed.");}
 if(a==="cover"){ST.pick=true;draw();return;}
 if(a==="pickdone"){ST.pick=false;return draw();}
 if(a==="nocover")return setCover(null);
 if(a==="adjust")return adjustStack(st);
 if(a==="lock"){const r=await stCall("",{locked:!st.locked});if(!r.ok)return stMsg(r.error||"refused");applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));return stMsg(r.stack.locked?"Locked: it can't be dropped and its items can't be deleted.":"Unlocked.");}
 if(a==="hide")return hideStack(st);
 if(a==="smoke"){const r=await stCall("",{smoked:!st.smoked});if(!r.ok)return stMsg(r.error||"refused");applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));return stMsg(r.stack.smoked?"Smoked. Hold a tile to look.":"No longer smoked.");}
 if(a==="lockall")return lockAgain();
 if(a.startsWith("mk-")){const act=a.slice(3),its=stackItems(st).filter(x=>!x.note&&x.file),pics=its.filter(x=>x.kind==="image");
  const use=act==="describe"||act==="fable"?its.slice(0,8):pics;
  if(act==="describe"||act==="fable"?!use.length:pics.length<2)return stMsg(act==="describe"||act==="fable"?"This stack has no pictures or clips.":"This needs at least 2 pictures in the stack.");
  return openMake(act,use,{stack:st.id});}
 if(a==="drop")return dropStack(st);
 if(a==="arrange"){if(st.type!=="rend")return stMsg("Make film is for rend stacks.");return window.arrange(st.id);}
 if(a==="addnote"){if(st.type!=="rend")return stMsg("Notes go in rend stacks.");return addNote(st);}}
function newStack(){const d=UI.sheet({title:"New stack",done:"Cancel",body:`<input class="st-nm" maxlength="60" placeholder="Name" aria-label="Name" autocomplete="off" autofocus>
  <fieldset class="st-ty"><legend class="sr">What it is for</legend>${["model","rend"].map((t,k)=>`<label class="opt"><span><b>${t==="model"?"Model stack":"Rend stack"}</b><small>${TYPES[t]}</small></span><input type="radio" name="st-ty" value="${t}"${k?"":" checked"}></label>`).join("")}</fieldset>
  <div class="btns"><button type="button" class="big" data-sa="create">Create</button></div>`});
 const go=async()=>{const name=d.querySelector(".st-nm").value.trim(),type=d.querySelector('[name="st-ty"]:checked').value;
  let r;try{r=await post("/api/stacks",{name,type,items:[]});}catch(e){return stMsg("Not made: can't reach the server.");}
  if(!r.ok)return stMsg("Not made: "+(r.error||"refused"));d.close();applyStacks(state.stacks.concat([r.stack]));openStack(r.stack.id);};
 d.querySelector('[data-sa="create"]').onclick=go;d.querySelector(".st-nm").onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();go();}};}
async function onStacksClick(e){const c=e.target.closest(".st-card[data-id]");if(c)return openStack(c.dataset.id);
 const a=e.target.closest("[data-sa]");if(a)stackAct(a.dataset.sa);}

// ---- picking inside a stack: "Take out" instead of "Stack" ----
async function doUnstack(sel){const st=curStack();if(!st)return;const files=sel.filter(x=>isSrv(x)||x.note).map(x=>x.note?x.id:x.file);if(!files.length)return;
 const r=await busy("Removing…",()=>stCall("/remove",{files}));
 if(!r.ok)return say("Not removed: "+(r.error||"refused"),12000);
 setTag(false);applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));
 for(const x of sel)if(x.note)delete state.notes[x.id];
 say(`Took ${files.length} out of "${r.stack.name}". The files themselves are kept.`+(sel.some(x=>x.note)?" A removed note is deleted.":""),9000);}
const STACKACTS=[
 {act:"unstack",need:s=>s.length?(s.some(x=>isSrv(x)||x.note)?null:"Only items on the server are in a stack"):"Pick something first",run:doUnstack},
 ...TGACTS.filter(a=>a.act!=="stack"),
 {act:"cover",label:"Set as the cover",note:"The picture on the stack's card",need:s=>s.length!==1?"Pick exactly one picture":s[0].kind!=="image"?"Only a picture can be the cover":!isSrv(s[0])?"Not on the server":null,run:async s=>{await setCover(s[0].file);setTag(false);}},
 {act:"stack2",label:"Add to another stack",note:"",need:s=>s.some(isSrv)?null:"Only items on the server can go in a stack",run:s=>doStack(s)}];

// ================= review: the clips the check flagged, one after the other =================
const RV={d:null,list:[],i:0,line:null,at:0};
window.OMTReview={open:async items=>{let l=items;
 if(!l){try{l=(await libPage(0,300,WANT.look)).items;}catch(e){return UI.toast("Can't reach the server.");}}
 l=l.filter(i=>i.kind==="video"&&i.server);if(!l.length)return UI.toast("Every clip with a fault has been marked.");
 const d=document.createElement("dialog");d.className="rv";d.setAttribute("aria-label","Go through the clips");document.body.append(d);Object.assign(RV,{d,list:l.map(i=>({...i,src:i.src||i.b64})),i:0});
 d.addEventListener("close",()=>{if(RV.line)RV.line.stop();RV.line=null;RV.d=null;d.remove();if(lbq(".lb-grid"))draw();});
 d.addEventListener("keydown",e=>{if(e.target.matches&&e.target.matches("input"))return;const k={ArrowLeft:"bad",ArrowRight:"good"}[e.key];if(k){e.preventDefault();decide(k);}else if(e.key===" "&&!(e.target.closest&&e.target.closest("button"))){e.preventDefault();press(d.querySelector("video"),"play");}});
 d.addEventListener("click",e=>{const b=e.target.closest("[data-rv],[data-act]"),it=RV.list[RV.i];if(!b)return;const a=b.dataset.rv;
  if(a==="shut")return d.close();if(a==="undo")return undo();if(a==="see"){d.close();const f=lbq('.lb-f[data-f="bad"]');if(f)f.click();return;}
  if(a)return decide(a);press(d.querySelector("video"),b.dataset.act,it);});
 UI.open(d);card();}};
function card(){const d=RV.d,it=RV.list[RV.i],n=RV.list.length;if(!d)return;if(RV.line)RV.line.stop();RV.line=null;RV.at=Date.now();
 if(!it){const bad=RV.list.filter(x=>x.mark==="bad").length;
  d.innerHTML=`<div class="fin">${UI.ring(Math.min(50,n),Math.round(Math.min(50,n)*bad/n),8)}<h2>${bad} bad, ${n-bad} good</h2><p>The check was right about ${bad} of ${plural(n,"clip")}.${bad?" The bad ones wait under Bad until you delete them.":""}</p>
   <button type="button" class="big" data-rv="shut">Back to the Library</button>${bad?`<button type="button" class="txt" data-rv="see">See the bad ones</button>`:""}<button type="button" class="txt" data-rv="undo">Undo the last one</button></div>`;d.querySelector(".big").focus();return;}
 const f=it.faults||[],asked=(OMTPriv.unlocked||!OMTPriv.hiding)&&it.prompt?"Asked for: "+esc(it.prompt):esc(says(it));
 d.innerHTML=`<header class="vw-top"><button type="button" data-rv="shut" aria-label="Close">${ic("x")}</button><span>${RV.i+1} of ${n}</span><button type="button" data-rv="undo" aria-label="Undo the last one"${RV.i?"":" disabled"}>${ic("undo")}</button></header>
  <div class="rv-st"><video src="${esc(it.src)}" poster="${PRE+esc(encodeURIComponent(it.file))}" loop playsinline ${V.sound?"":"muted"} aria-label="Clip"></video></div>
  <div class="vw-bot">${clipLine(it)}${f.length?`<button type="button" class="why" data-act="fault">${ic("flag")}${esc(OMTFault(f[0]))}</button>${f.length>1?`<p class="sub">Also: ${f.slice(1,4).map(x=>esc(OMTFault(x))).join("; ")}</p>`:""}`:""}<p class="sub asked">${asked}</p>
   <div class="judge"><button type="button" class="bad" data-rv="bad">${ic("x")}Bad</button><button type="button" class="good" data-rv="good">${ic("ok")}Good</button></div></div>`;
 const v=d.querySelector("video"),st=d.querySelector(".rv-st");v.muted=!V.sound;v.play().catch(()=>{});["play","pause"].forEach(k=>v.addEventListener(k,()=>{st.classList.toggle("paused",k==="pause");RV.line&&RV.line.paint();}));RV.line=follow(d,()=>v);
 // swipe right: good, left: bad; a tap plays and pauses
 let x0=null,dx=0;const hot=k=>["bad","good"].forEach(c=>d.querySelector(".judge ."+c).classList.toggle("hot",c===k));
 st.onpointerdown=e=>{x0=e.clientX;dx=0;try{st.setPointerCapture(e.pointerId);}catch(_){}};
 st.onpointermove=e=>{if(x0===null)return;dx=e.clientX-x0;if(!RM.matches)v.style.transform=`translateX(${dx}px) rotate(${dx/40}deg)`;hot(dx>70?"good":dx<-70?"bad":"");};
 st.onpointerup=st.onpointercancel=e=>{if(x0===null)return;x0=null;v.style.transform="";hot("");if(e.type==="pointercancel")return;if(Math.abs(dx)>70)decide(dx>0?"good":"bad");else if(Math.abs(dx)<8)press(v,"play");};
 d.querySelector(".judge .bad").focus({preventScroll:true});}
// the next clip comes at once, the mark goes out beside it; a second tap within a moment was meant for the clip before
function decide(k){const it=RV.list[RV.i];if(!it||Date.now()-RV.at<350)return;it.mark=k;RV.i++;card();judge(it,k);}
function undo(){if(!RV.i)return;const it=RV.list[--RV.i];it.mark=null;card();judge(it,null);}
// it.kept: the mark the server has. When the last tap on a clip is answered, that is its mark, whatever was tapped and did not arrive
function judge(it,k){setMarks([it],k).then(r=>{if(r.ok)it.kept=k;else if(r.error)UI.toast(r.error);if(!marking.has(it.file))it.mark=it.kept||null;
 document.dispatchEvent(new CustomEvent("omt:marked",{detail:{files:[it.file],mark:it.mark||null}}));refreshLib();});}

const seekWord=()=>(OMTPriv.unlocked||!OMTPriv.hiding)?"Search your library":"Search models, stacks";
render.library=async part=>{const v=$("#view-library"),gen=++LB.gen;
 Object.assign(LB,{items:[],ids:new Set(),local:[],off:0,total:null,done:false,loading:false,err:"",doubt:false,tiles:new Map(),view:[]});
 const pend=ST.pending;ST.pending=null;ST.open=null;ST.pick=false;ST.items=[];if(pend)LB.filter="stacks";else if(FILTERS.some(([k])=>k===part))LB.filter=part;else if(tagged.size)LB.filter="all";   // arriving with something picked in the viewer: show the wall
 v.innerHTML=`<header class="top lb-top"><h1 class="sr">Library</h1><label class="find">${ic("search")}<input class="lb-search" type="search" placeholder="${seekWord()}" aria-label="${seekWord()}" value="${esc(LB.q)}" enterkeyhint="search"></label>
   <label class="upl rnd" title="Upload pictures">${ic("up")}<span class="sr">Upload pictures</span><input type="file" accept="image/*" multiple></label><button type="button" class="txt lb-tagit" data-act="tagit" aria-pressed="false">Select</button></header>
  <div class="chips lb-filters" role="group" aria-label="Show">${FILTERS.map(([k,t])=>`<button type="button" class="lb-f" data-f="${k}" aria-pressed="${LB.filter===k}">${t}</button>`).join("")}</div>
  <div class="st-page" hidden></div><div class="begin" hidden></div>
  <div class="lb-stacks" data-slot="stacks" hidden><button type="button" class="chip st-lockall" data-sa="lockall" hidden>${ic("lock")}Lock again</button><div class="st-grid"></div></div>
  <div class="wall lb-grid"></div><p class="none lb-empty" hidden></p><div class="lb-count" aria-live="polite"></div><div class="lb-more" aria-hidden="true"></div>`;
 $$(".lb-f",v).forEach(b=>b.onclick=()=>{if(ST.open||ST.pick){ST.open=null;ST.pick=false;ST.items=[];}
  LB.filter=b.dataset.f;$$(".lb-f",v).forEach(x=>x.setAttribute("aria-pressed",String(x===b)));b.scrollIntoView({block:"nearest",inline:"center",behavior:RM.matches?"auto":"smooth"});
  if(LB.filter==="stacks"){resetTags();stacksFetch();return draw();}
  fresh0();LB.view=[];applyTagUI();pruneTags();more();});
 const at=$('.lb-f[aria-pressed="true"]',v),row=at.parentElement;row.scrollLeft=at.offsetLeft+at.offsetWidth/2-row.clientWidth/2;   // a link can open a filter that is out of sight
 let qt;$(".lb-search",v).oninput=e=>{clearTimeout(qt);qt=setTimeout(()=>{LB.q=e.target.value;draw();pruneTags();if(!LB.done&&near())more();},150);};
 $(".lb-tagit",v).onclick=()=>setTag(!TG.on);
 const up=$(".upl input",v);up.onchange=async()=>{const n=up.files.length;if(!n)return;UI.toast(`Uploading ${plural(n,"picture")}…`,{ms:60000});const ids=await uploadFiles([...up.files]);up.value="";
  UI.toast(ids.length?`${plural(ids.length,"picture")} uploaded.`:"Nothing was uploaded.");if(curRoute()==="library"&&ids.length){if(LB.filter!=="all"&&LB.filter!=="image")$('.lb-f[data-f="all"]',v).click();else{fresh0();more();}scrollTo(0,0);}};
 $(".begin",v).addEventListener("click",e=>{if(e.target.closest('[data-lb="review"]'))OMTReview.open();});
 $(".lb-count",v).addEventListener("click",e=>{if(e.target.closest('[data-lb="again"]')){fresh0();more();}});
 $(".lb-stacks",v).addEventListener("click",onStacksClick);
 $(".st-page",v).addEventListener("click",e=>{const a=e.target.closest("button[data-sa]");if(a)stackAct(a.dataset.sa);});
 const g=$(".lb-grid",v);
 g.addEventListener("click",e=>{const t=e.target.closest(".lb-tile");
  if(TG.skipClick){TG.skipClick=false;return;}   // the click that ends a drag-select
  if(!t)return;const it=LB.view[+t.dataset.k];
  if(ST.pick){if(it&&it.kind==="image")setCover(it.file);else stMsg("Pick a picture: a clip can't be the cover.");return;}   // choosing a cover
  if(TG.on){toggleTile(+t.dataset.k);return;}
  if(e.shiftKey||e.ctrlKey||e.metaKey){setTag(true);toggleTile(+t.dataset.k);return;}   // the way a computer picks several
  if(t.classList.contains("lb-note")){noteEdit(it);return;}   // a note opens its editor
  openViewer(LB.view,+t.dataset.k,{from:t,wall:!ST.open});});
 g.addEventListener("dblclick",e=>{const t=e.target.closest(".lb-tile");if(TG.on&&t&&!t.classList.contains("lb-note"))openViewer(LB.view,+t.dataset.k,{from:t,wall:!ST.open});});   // while picking, a double-click looks at the picture
 g.addEventListener("contextmenu",e=>{if(e.target.closest(".lb-tile")&&matchMedia("(pointer:coarse)").matches)e.preventDefault();});
 g.addEventListener("keydown",e=>{const t=e.target;if((e.key==="Enter"||e.key===" ")&&t.classList&&t.classList.contains("lb-tile")){e.preventDefault();
  if(ST.pick){t.click();return;}
  if(t.classList.contains("lb-note")&&!TG.on){noteEdit(LB.view[+t.dataset.k]);return;}
  if(TG.on)toggleTile(+t.dataset.k);else openViewer(LB.view,+t.dataset.k,{from:t,wall:!ST.open});}});
 applyTagUI();stacksFetch();draw();const first=more();
 LB.local=await localItems();if(gen!==LB.gen)return;
 if(LB.io)LB.io.disconnect();
 LB.io=new IntersectionObserver(es=>{if(es.some(x=>x.isIntersecting)&&curRoute()==="library")more();},{rootMargin:"0px 0px 800px 0px"});
 LB.io.observe($(".lb-more",v));await first;if(gen!==LB.gen)return;if(LB.local.length)draw();pruneTags(true);
 if(pend){await stacksFetch();if(gen===LB.gen)await openStack(pend);}};
})();
