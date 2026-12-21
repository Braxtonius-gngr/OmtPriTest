// ---- OMT Production view (UI pass Task 10; design section 8, cast lock spec Addendum 2).
// A live view of one film run, in the Prism Noir look (prism.css classes, production.css layout). It implements the
// window.openProduction(runId) hook castlock.js calls (and FILM_API.startRun, the Film page button, the activity pill).
//
// Data: GET /api/film/runs/{id} only (Task 8 fields: stages, counts, eta_s, lock_summary, flags, beats[].job_ids ...),
// polled every 2 s while the view is open and the tab is visible, stopped once the run (and its adjustments) ended.
// The live step ("clip · step 14/24") comes from the shared /api/jobs poller's "omt:jobs" event: no extra requests.
// Adjustments: POST /api/film/runs/{rid}/adjust, first {confirm:false} (the estimate, shown), then {confirm:true}.
// Built once and updated in place: stage tabs keyed by stage id, cast cards by cast index, timeline cells by beat
// index (each cell has a signature and is touched only when it changes). Server text is always escaped.
// Exposes window.openProduction(runId) -> true, window.production = {open, close, minimise, state}.
(()=>{"use strict";
const POLL_MS=2000,OFF_MS=4000;
const ACTIVE=new Set(["queued","running"]);
const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
const enc=encodeURIComponent;
const RM=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;
const PHONE=()=>matchMedia("(max-width: 599.98px)").matches;
const thumb=f=>f?"/api/thumb/"+enc(String(f).split("/").pop()):"";
const outUrl=f=>"/out/"+String(f).split("/").map(enc).join("/");
const plural=(n,w,p)=>`${n} ${n===1?w:(p||w+"s")}`;
const dur=x=>{x=Math.max(0,Math.round(x));const m=Math.floor(x/60),h=Math.floor(m/60);return h?`${h}h ${m%60}m`:m?`${m} min`:`${x}s`;};
const mmss=s=>{s=Math.max(0,Math.round(s));return`${Math.floor(s/60)}:${String(s%60).padStart(2,"0")}`;};
const secs=(run,b)=>{const s=+(b&&b.seconds);return s>0?s:(+((run.route||{}).clip)||5);};
const nowS=()=>{const d=window.omtJobs;return d&&d.now?d.now+(Date.now()-(PV.jobsAt||Date.now()))/1000:Date.now()/1000;};

// check names (checks.py) -> words; statuses -> symbol + word + class (colour never alone)
const CHK={face:"Faces match their looks",pose:"Bodies look right",must_show:"Must show"};
const CHK_SHORT={face:"face",pose:"bodies",must_show:"must show"};
const RES={pass:["✓","passed","pn-ok"],miss:["!","missed","pn-warn"],skipped:["–","skipped","pv-dim"],unavailable:["?","not checked","pv-dim"]};
const WHAT=k=>{const m=/^(anchor|part)(\d+)$/.exec(String(k));if(m)return m[1]==="anchor"?`Anchor still ${+m[2]+1}`:`Part ${+m[2]+1} clip`;return{image:"Still",video:"Clip"}[k]||String(k);};
const STEP_WORD={img:"still",look:"look",vid:"clip",sfx:"sound",split:"splitting",anchor:"anchor still",part:"part",join:"joining parts",stitch:"stitching the movie",patchlook:"patch look"};
const ADJ_WORD={retry:"Try again",split:"Split beat",patch:"Patch this beat"};
// the state vocabulary (castlock.py: DRESS x BODY, a body state only with pants_down / nude) for Patch this beat
const STATES=(()=>{const D=[["clothed","clothed"],["underwear","in underwear"],["shirt_off","shirt off"],["pants_down","pants down"],["nude","nude"]],
 B=[["flaccid","flaccid"],["semi_erect","semi-erect"],["erect","erect"]],o=[];
 D.forEach(([d,l])=>{o.push([d,l]);if(d==="pants_down"||d==="nude")B.forEach(([b,bl])=>o.push([d+"_"+b,l+", "+bl]));});return o;})();

const PV={id:null,run:null,open:false,built:false,t:null,gen:0,fails:0,gone:false,sel:null,selAuto:true,sheet:true,
 cells:new Map(),sigs:new Map(),stripSig:"",segSig:"",castSig:"",flagSig:"",drawerSig:"",headSig:"",movieSig:"",
 ask:null,sentFor:null,jobs:null,jobsT:0,cancelAsk:false,cancelMsg:"",stageKey:null,movieShown:false,review:false,joining:false,
 alias:{},polls:0,prevFocus:null,jobsAt:0};
let root=null;const Q=s=>root.querySelector(s);
const setText=(el,t)=>{if(el&&el.textContent!==t)el.textContent=t;};
const setHTML=(el,h)=>{if(el&&el.__h!==h){el.__h=h;el.innerHTML=h;}};
const setAttr=(el,k,v)=>{if(!el)return;if(v==null){if(el.hasAttribute(k))el.removeAttribute(k);}else if(el.getAttribute(k)!==String(v))el.setAttribute(k,v);};
const setHidden=(el,h)=>{if(el&&el.hidden!==!!h)el.hidden=!!h;};
const setCls=(el,c)=>{if(el&&el.className!==c)el.className=c;};
const say=t=>{const s=root&&Q(".pv-sr");if(s&&t){s.textContent="";setTimeout(()=>{s.textContent=t;},30);}};

// ---- the "what was sent" panel: the Running page's renderer when it has been drawn, else the same rendering here --------
const _so=window._sentOpen||(window._sentOpen=new Set());
function sentLocal(j){if(!(window.OMTPriv&&(OMTPriv.unlocked||!OMTPriv.hiding)))return"";/* only when unlocked (Task 8) */const s=j.sent;if(!s)return"";const neg=s.negative==null?"(none sent)":String(s.negative).trim()?esc(s.negative):"(blank)";
 const set=[s.size,s.frames?s.frames+" frames"+(s.fps?" @ "+s.fps+" fps":""):"",s.steps!=null?s.steps+" steps":"",s.guidance!=null?"guidance "+s.guidance:"",s.seed!=null?"seed "+s.seed:"",s.strength!=null?"strength "+s.strength:""].filter(Boolean).join(" · ");
 const pics=[s.start_image?"start picture":"",s.refs?s.refs+" reference picture"+(s.refs>1?"s":"")+(s.ref_mode?" ("+s.ref_mode+")":""):"",s.end_frame?"end frame":""].filter(Boolean).join(", ");
 const L=[["Model",esc(s.model||"")]];if(s.loras&&s.loras.length)L.push(["LoRAs",esc(s.loras.join(", "))]);L.push(["Settings",esc(set)]);if(pics)L.push(["Pictures",esc(pics)]);
 L.push(["Prompt",(OMTPriv.unlocked||!OMTPriv.hiding)?esc(s.prompt||""):""],["Negative",neg],["Switches that changed it",s.switches&&s.switches.length?esc(s.switches.join("; ")):"none"]);if(s.notes&&s.notes.length)L.push(["Notes",esc(s.notes.join("; "))]);
 return `<details data-sid="${esc(j.id)}" ${_so.has(j.id)?"open":""} style="margin-top:4px"><summary class="hint" style="cursor:pointer">what was sent</summary><div class="hint" style="white-space:pre-wrap;margin:4px 0 0 14px">${L.map(([k,v])=>`<b>${k}:</b> ${v}`).join("\n")}</div></details>`;}
const sentHtml=j=>(typeof window.sentHtml==="function"?window.sentHtml:sentLocal)(j);

// ---- building the dialog (once) ---------------------------------------------------------------------------------------
const CHEV=`<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>`;
function build(){if(PV.built)return;PV.built=true;
 root=document.createElement("div");root.id="pv";root.className="pv pn-page";root.hidden=true;
 root.setAttribute("role","dialog");root.setAttribute("aria-modal","true");root.setAttribute("aria-labelledby","pv-title");
 root.innerHTML=`<div class="pv-scroll">
 <div class="pv-head">
  <div class="pv-id"><div class="pn-ring pv-ring" role="img" aria-label="0 percent done"><span class="pv-pct">0</span><span class="pv-pc" aria-hidden="true">%</span></div>
   <div class="pv-idt"><div class="pn-over pv-over">Making the movie</div><h2 id="pv-title" class="pn-serif pn-leaf-text pv-title" tabindex="-1">Film run</h2></div></div>
  <div class="pv-acts"><span class="pv-note">You can close this: it keeps running</span>
   <button type="button" class="pn-btn pn-gold pv-min" data-pv="min" aria-label="Minimise"><span class="pv-min-t">Minimise</span><span class="pv-min-i">${CHEV}</span></button>
   <button type="button" class="pn-btn pn-red pv-cx" data-pv="cancel">Cancel</button></div>
 </div>
 <div class="pv-cxask" hidden></div>
 <div class="pv-banner" hidden></div>
 <div class="pn-plaque pv-strip" role="list" aria-label="Stages"></div>
 <div class="pv-stepper"><div class="pv-segs" aria-hidden="true"></div><div class="pv-stepl"><span class="pv-stept"></span><span class="pn-mono pv-counts"></span></div></div>
 <div class="pv-row1"><div class="pv-cast" role="list" aria-label="Cast"></div><div class="pv-flags"></div></div>
 <div class="pv-main">
  <section class="pn-panel pn-brackets pv-tl" aria-labelledby="pv-tlh"><i class="pn-bk1"></i><i class="pn-bk2"></i>
   <div class="pv-tlhead"><h3 id="pv-tlh" class="pn-serif pv-tlt">Timeline <span class="pn-mono pv-tlmeta"></span></h3><span class="pv-tlhint">tap a beat to see it</span></div>
   <div class="pv-movie" hidden></div>
   <div class="pv-ticks pn-mono" aria-hidden="true"></div>
   <div class="pv-cells" role="group" aria-label="Beats"></div>
   <div class="pv-legend"><span><b class="pn-ok">✓</b> passed every check</span><span><b class="pn-re">↻</b> missed once, re-rendered, then passed</span><span class="pv-lg-warn"><b class="pn-warn">!</b> missed: needs you, film carries on</span><span><b class="pn-bad">✕</b> failed to render</span></div>
   <div class="pv-foot"><div class="pn-track"><div class="pn-fill pv-fill"></div></div><div class="pn-mono pv-footl"><span class="pv-now"></span><span class="pv-eta"></span></div></div>
  </section>
  <aside class="pn-panel pv-drawer" aria-label="Selected beat"><button type="button" class="pn-btn pn-gold pv-sheet-x" data-pv="sheet-x" aria-label="Close the beat panel">✕</button><div class="pv-dbody"></div></aside>
 </div>
 <div class="pv-nowbar pn-cell pv-live-bar"><span class="pn-mono pv-nowt"></span><span class="pn-mono pv-nowe"></span></div>
 <div class="pv-pnote"><span class="pv-pnote-t">You can close this: it keeps running</span><button type="button" class="pn-btn pn-red pv-cx2" data-pv="cancel">Cancel the run</button></div>
 </div><div class="pv-sr" role="status" aria-live="polite"></div>`;
 document.body.append(root);
 root.addEventListener("click",onClick);
 root.addEventListener("change",onChange);
 root.addEventListener("keydown",onKey);
 root.addEventListener("pointerover",e=>{const c=e.target.closest(".pv-cell");if(c&&e.pointerType==="mouse")preview(+c.dataset.i,true);});
 root.addEventListener("pointerout",e=>{const c=e.target.closest(".pv-cell");if(c&&e.pointerType==="mouse"&&!c.contains(e.relatedTarget))preview(+c.dataset.i,+c.dataset.i===PV.sel&&PHONE());});
 if(window.ResizeObserver){const ro=new ResizeObserver(pad);ro.observe(Q(".pv-drawer"));ro.observe(Q(".pv-nowbar"));}
 let rz=null;addEventListener("resize",()=>{pad();clearTimeout(rz);rz=setTimeout(()=>{if(PV.open&&PV.run){PV.sigs.clear();PV.drawerSig="";timeline(PV.run);drawDrawer();pad();}},150);});
}
// phone: the beat panel is a bottom sheet over the "Now" bar; keep the scroll area clear of both
function pad(){if(!root)return;const sc=Q(".pv-scroll");if(!PHONE()){sc.style.paddingBottom="";return;}
 const d=Q(".pv-drawer"),n=Q(".pv-nowbar"),h=(d&&d.getClientRects().length?d.offsetHeight:0)+(n?n.offsetHeight:0)+16;sc.style.paddingBottom=h+"px";}

// ---- opening, minimising ----------------------------------------------------------------------------------------------
function reset(id){PV.id=id;PV.run=null;PV.gen++;PV.fails=0;PV.gone=false;PV.sel=null;PV.selAuto=true;PV.sheet=!PHONE();PV.panelKey="";PV.ask=null;PV.sentFor=null;
 PV.cancelAsk=false;PV.cancelMsg="";PV.stageKey=null;PV.movieShown=false;PV.review=false;PV.joining=false;
 PV.stripSig=PV.segSig=PV.castSig=PV.flagSig=PV.drawerSig=PV.headSig=PV.movieSig="";PV.sigs.clear();PV.cells.clear();
 [".pv-strip",".pv-segs",".pv-cast",".pv-flags",".pv-dbody",".pv-ticks",".pv-movie"].forEach(s=>{const el=Q(s);el.__h=null;el.innerHTML="";});
 setHidden(Q(".pv-movie"),true);Q(".pv-tl").classList.remove("pv-has-movie");setHidden(Q(".pv-banner"),true);setHidden(Q(".pv-cxask"),true);
 // outlines of what is coming, at once (no spinner)
 const cells=Q(".pv-cells");cells.innerHTML=[5,4,7,6].map(f=>`<div class="pv-skel" style="flex:${f}" aria-hidden="true"></div>`).join("");cells.__skel=true;
 setText(Q(".pv-title"),"Loading the run…");setText(Q(".pv-now"),"");setText(Q(".pv-eta"),"");}
function show(){const was=PV.open;root.hidden=false;PV.open=true;document.documentElement.classList.add("pv-lock");
 if(!was){PV.prevFocus=document.activeElement;const t=Q(".pv-title");if(t)t.focus({preventScroll:true});}
 pad();}
function stopPoll(){clearTimeout(PV.t);PV.t=null;}
function minimise(){if(!root||!PV.open)return;root.hidden=true;PV.open=false;stopPoll();document.documentElement.classList.remove("pv-lock");
 root.querySelectorAll("video.pv-prev").forEach(v=>v.remove());const mv=Q(".pv-movie video");if(mv&&!mv.paused)mv.pause();
 const pill=document.getElementById("act-pill");
 if(pill&&!pill.hidden)pill.focus();else if(PV.prevFocus&&document.contains(PV.prevFocus)&&PV.prevFocus.focus)PV.prevFocus.focus();
 if(window.omtJobsKick)window.omtJobsKick(100);}
function close(){minimise();PV.id=null;PV.run=null;}
function open(runId){if(!runId)return false;let id=String(runId);
 // a lock-only run stays in the Film page's lock card (design 8); a lock with the movie chained behind it opens here
 try{const st=typeof state!=="undefined"?state:null,lk=st&&st.film&&st.film.lock;
  if(lk&&lk.id===id&&!lk.pro&&!lk.thenRun&&!lk.thenPending&&!PV.alias[id]){const el=document.getElementById("fm_lock");
   if(el&&el.scrollIntoView)el.scrollIntoView({behavior:RM()?"auto":"smooth",block:"center"});return true;}}catch(e){}
 build();while(PV.alias[id])id=PV.alias[id];
 if(PV.id!==id)reset(id);
 show();stopPoll();poll();return true;}

// ---- polling (2 s, none while the tab is hidden or the view is minimised; offline keeps the view) ---------------------
function needPoll(){const r=PV.run;if(!r)return!PV.gone;
 return ACTIVE.has(r.status)||(r.adjustments||[]).some(a=>ACTIVE.has(a.status))||(r.kind==="lock"&&!!r.then_pending)||PV.fails>0;}
function schedule(ms){stopPoll();if(!PV.open||document.visibilityState==="hidden")return;PV.t=setTimeout(poll,ms);}
async function poll(){stopPoll();if(!PV.open||!PV.id||document.visibilityState==="hidden")return;
 const id=PV.id,gen=PV.gen;PV.polls++;
 const ac=new AbortController(),to=setTimeout(()=>ac.abort(),8000);
 let data=null,status=0;
 try{const res=await window.fetch("/api/film/runs/"+enc(id),{cache:"no-store",signal:ac.signal});status=res.status;
  if(status!==404){if(!res.ok)throw new Error("HTTP "+status);data=await res.json();}}
 catch(e){clearTimeout(to);if(gen!==PV.gen)return;PV.fails++;banner();schedule(OFF_MS);return;}
 clearTimeout(to);if(gen!==PV.gen)return;
 PV.fails=0;
 if(status===404){PV.gone=true;banner();return;}
 const run=data&&data.run;if(!run){schedule(OFF_MS);return;}
 if(run.kind==="lock"&&run.then_run&&run.then_run!==id){   // the server started the movie after the lock: follow it
  PV.alias[id]=run.then_run;reset(run.then_run);say("Cast locked: the movie started");PV.t=setTimeout(poll,50);return;}
 apply(run);
 if(needPoll())schedule(POLL_MS);}
document.addEventListener("visibilitychange",()=>{if(document.visibilityState==="hidden")stopPoll();else if(PV.open&&!PV.t&&needPoll())poll();});
addEventListener("omt:jobs",e=>{PV.jobsAt=Date.now();if(PV.open&&PV.run){live();drawDrawer();}});

// ---- what the run is doing ------------------------------------------------------------------------------------------
function stepJob(run){const d=window.omtJobs;if(!d||!run||!run.job)return null;
 return(d.running||[]).find(j=>String(j.id).startsWith(run.job+".")&&j.total>0)||null;}
function curText(run){const c=run.current;if(!c||!ACTIVE.has(run.status))return"";
 let w=STEP_WORD[c.kind]||c.kind||"";if((c.kind==="part"||c.kind==="anchor")&&c.sub!=null)w+=" "+(+c.sub+1);return w;}
function beatItems(b){return[...(b.anchors||[]),...(b.parts||[])].filter(x=>x&&typeof x==="object");}
function allChecks(b){const o=[];Object.values(b.checks||{}).forEach(v=>{if(Array.isArray(v))o.push(...v);});beatItems(b).forEach(x=>{if(Array.isArray(x.checks))o.push(...x.checks);});return o.filter(Boolean);}
// "missed: needs you" worded from the beat's retries and the auto-retry switch (run.auto_retry, from the server)
function missWords(run,b){const items=beatItems(b).filter(x=>x.needs_attention);
 if((+b.retries||0)>0||items.some(x=>(+x.retries||0)>0))return"missed again after a re-render: needs you";
 return run&&run.auto_retry===false?"missed: needs you (automatic retry is off)":"missed: needs you";}
function legendWarn(run){return run&&run.auto_retry?"missed, re-rendered once, missed again: needs you, film carries on":"missed: needs you, film carries on (automatic retry is off)";}
function info(run,b,i){const cur=ACTIVE.has(run.status)&&run.current&&run.current.beat===i;const items=beatItems(b),cs=allChecks(b);
 const miss=cs.find(c=>c.status==="miss");
 if(b.status==="error")return{k:"bad",sym:"✕",word:"failed",long:"failed to render"};
 if(cur||b.status==="running")return{k:"live",sym:"",word:"rendering",long:"rendering now"};
 if(b.needs_attention||items.some(x=>x.needs_attention))return{k:"warn",sym:"!",word:miss?CHK_SHORT[miss.check]||miss.check:"needs you",long:missWords(run,b)+", the film carries on"};
 if(b.needs_still)return{k:"warn",sym:"!",word:"needs a still",long:"needs a still on the server first"};
 const re=(+b.retries||0)>0||items.some(x=>(+x.retries||0)>0);
 if(re&&b.status==="done")return{k:"re",sym:"↻",word:"retried",long:"missed once, re-rendered, then passed"};
 if(re)return{k:"re",sym:"↻",word:"re-render",long:"missed once: it renders again"};
 if(b.status==="done"&&cs.some(c=>c.status==="pass"))return{k:"ok",sym:"✓",word:"passed",long:"passed every check"};
 if(b.status==="done")return{k:"done",sym:"✓",word:"done",long:"done (no checks ran)"};
 if(b.image&&run.only!=="images")return{k:"wait",sym:"◦",word:"still made",long:"still made, clip waiting"};
 return{k:"wait",sym:"◦",word:"waiting",long:"waiting"};}
const BAR={ok:"pn-bar-ok",re:"pn-bar-re",warn:"pn-bar-warn",bad:"pn-bar-bad",done:"pv-bar-done",wait:"",live:""};
const TXT={ok:"pn-ok",re:"pn-re",warn:"pn-warn",bad:"pn-bad",done:"pv-done",wait:"pv-dim",live:""};
function partInfo(p){if(!p||typeof p!=="object")return{k:"wait",sym:"◦",word:"waiting"};
 if(p.status==="error")return{k:"bad",sym:"✕",word:"failed"};if(p.needs_attention)return{k:"warn",sym:"!",word:"needs you"};
 if((+p.retries||0)>0)return{k:"re",sym:"↻",word:p.video?"retried":"re-render"};
 if(p.video)return(p.checks||[]).some(c=>c.status==="pass")?{k:"ok",sym:"✓",word:"passed"}:{k:"done",sym:"✓",word:"done"};
 return{k:"wait",sym:"◦",word:"waiting"};}
function peopleIn(run,i){const ls=run.lock_summary;if(!ls||!ls.characters)return[];
 return ls.characters.map(c=>({c,sts:(c.states||[]).filter(s=>(s.beats||[]).includes(i))})).filter(x=>x.sts.length);}
function retriesOf(run){return(run.beats||[]).reduce((n,b)=>n+(+b.retries||0)+beatItems(b).reduce((m,x)=>m+(+x.retries||0),0),0);}

// ---- applying a run to the view (in place) -------------------------------------------------------------------------
function apply(run){const first=!PV.run;PV.run=run;
 head(run);banner();strip(run);cast(run);flags(run);
 if(PV.selAuto||PV.sel==null||PV.sel>=(run.beats||[]).length)PV.sel=autoSel(run);
 timeline(run);movie(run);drawDrawer();live();announce(run,first);pad();}
function autoSel(run){const bs=run.beats||[];if(!bs.length)return null;
 if(run.kind==="adjust"&&Number.isInteger(run.beat))return run.beat;
 const k=bs.map((b,i)=>info(run,b,i).k);let i=k.findIndex(x=>x==="warn"||x==="bad");if(i>=0)return i;
 if(run.current&&Number.isInteger(run.current.beat))return run.current.beat;i=k.indexOf("re");return i>=0?i:0;}
function overLine(run){if(run.kind==="adjust")return`${ADJ_WORD[run.action]||"Adjusting"}: beat ${(+run.beat||0)+1}`;
 if(run.kind==="lock")return"Locking the cast";if(run.only==="images")return"Rendering the stills";if(run.only==="videos")return"Animating the beats";
 return run.make_movie?"Making the movie":"Film run";}
function pct(run){if(run.status==="done")return 100;const t=+run.total_steps||0,d=+run.done_steps||0;return t?Math.min(99,Math.floor(100*d/t)):0;}
function head(run){const p=pct(run),act=ACTIVE.has(run.status);
 setText(Q(".pv-over"),overLine(run));setText(Q(".pv-title"),run.title||(run.kind==="lock"?"Cast lock":"Untitled film"));
 setText(Q(".pv-pct"),String(p));setAttr(Q(".pv-ring"),"aria-label",`${p} percent done`);
 const note=act?"You can close this: it keeps running":run.status==="done"?"Finished":run.status==="cancelled"?"Cancelled":"Stopped";
 setText(Q(".pv-note"),note);setText(Q(".pv-pnote-t"),note);
 setText(Q(".pv-min-t"),act?"Minimise":"Close");setAttr(Q(".pv-min"),"aria-label",act?"Minimise":"Close");
 setHidden(Q(".pv-cx"),!act);setHidden(Q(".pv-cx2"),!act);if(!act&&PV.cancelAsk){PV.cancelAsk=false;cxAsk();}}
function banner(){if(!root)return;const el=Q(".pv-banner"),r=PV.run;let h="",cls="pv-banner";
 if(PV.gone){h=`<b>✕</b> This run is gone (or its stack is hidden). <button type="button" class="pn-btn pn-gold" data-pv="close">Close</button>`;cls+=" pv-b-bad";}
 else if(PV.fails>0){h=`<b>↻</b> Can't reach the server, retrying…`;cls+=" pv-b-off";}
 else if(r&&r.kind==="adjust"&&r.parent){h=`<span>This is an adjustment of a film run: it changes only beat ${(+r.beat||0)+1}${r.status==="done"?" (it has been applied to the film run)":""}.</span> <button type="button" class="pn-btn pn-gold" data-pv="parent">Open the film run</button>`;
  if(r.status==="error"){h=`<b>✕</b> The adjustment stopped: ${esc(String(r.error||"failed").replace(/\.$/,""))}.${r.patch&&r.patch.stale?` Why: ${esc(r.patch.stale)}.`:""} The film run is unchanged. <button type="button" class="pn-btn pn-gold" data-pv="parent">Open the film run</button>`;cls+=" pv-b-bad";}}
 else if(r&&r.kind==="lock"&&(r.status==="error"||r.status==="cancelled"||r.then_skipped||r.then_pending)){   // Task F: the movie chained behind a lock
  const sk=String(r.then_skipped||"").replace(/^the movie was not started:\s*/i,"").replace(/\.$/,""),relock=/re-lock/i.test(sk);
  const mv=sk?` ${esc(sk[0].toUpperCase()+sk.slice(1))}.${relock?"":" Press Make the movie on the Film page to start it."}`:"";
  if(r.status==="error"){h=`<b>✕</b> The cast lock stopped: ${esc(String(r.error||"a look failed").replace(/\.$/,""))}.${sk?" The movie won't start.":""} On the Film page, retry the failed looks from the cast lock card${sk?" (the movie then starts on its own)":""}, or lock the cast again.`;cls+=" pv-b-bad";}
  else if(r.status==="cancelled")h=`<b>✋</b> The cast lock was cancelled: the looks it finished are kept.${sk?" The movie won't start.":""} Lock the cast again on the Film page${sk?", then press Make the movie":""}.`;
  else if(sk){h=`<b>!</b> Cast locked, but the movie did not start.${mv}`;cls+=" pv-b-bad";}
  else if(r.then_pending)h=r.status==="queued"?`<b>◦</b> Queued: waiting for the film run ahead. The movie starts when the lock finishes.`:`<b>◦</b> The movie starts when the lock finishes, on the server: you can close this.`;}
 else if(r&&r.status==="error"){const f=(r.failed||[]).map(i=>i+1);h=`<b>✕</b> Stopped: ${esc(String(r.error||"failed").replace(/\.$/,""))}.${f.length&&!/beat/i.test(r.error||"")?` Failed beat${f.length>1?"s":""}: ${f.join(", ")}.`:""} Use Try again on a beat, or retry the failed beats on the Film page.`;cls+=" pv-b-bad";}
 else if(r&&r.status==="cancelled"){h=`<b>✋</b> Cancelled: the stills and clips it finished are kept.`;}
 else if(r&&r.status==="queued"){h=`<b>◦</b> Queued: ${esc(/ahead/.test(r.phase||"")?"waiting for the film run ahead":"waiting for the GPU")}.`;}
 setCls(el,cls);setHTML(el,h);setHidden(el,!h);}
function counts(run){const c=run.counts||{};return{p:+c.passed||0,r:+c.retried||0,a:+c.attention||0,f:+c.failed||0};}
function countsHTML(run){const c=counts(run);if(run.kind==="lock"||!(c.p+c.r+c.a+c.f))return"";   // no checks ran: no "0✓ 0↻ 0!"
 return`<span class="pv-cnt" aria-label="${c.p} passed, ${c.r} retried, ${c.a} need you, ${c.f} failed"><span class="pn-ok">${c.p}✓</span> <span class="pn-re">${c.r}↻</span> <span class="pn-warn">${c.a}!</span>${c.f?` <span class="pn-bad">${c.f}✕</span>`:""}</span>`;}
function strip(run){const st=(run.stages||[]).filter(s=>s&&s.id);const el=Q(".pv-strip");
 const ids=st.map(s=>s.id).join(",");
 if(PV.stripSig!==ids){PV.stripSig=ids;el.innerHTML=st.map(s=>`<span class="pn-tab" role="listitem" data-st="${esc(s.id)}"><span class="pv-tsym" aria-hidden="true"></span><span class="pv-tl-l">${esc(s.label)}</span><span class="pv-tx"></span><span class="pv-sro"></span></span>`).join("");}
 st.forEach(s=>{const t=el.querySelector(`[data-st="${window.CSS&&CSS.escape?CSS.escape(String(s.id)):String(s.id).replace(/["\\]/g,"\\$&")}"]`);if(!t)return;
  setCls(t,"pn-tab"+(s.state==="active"?" on":s.state==="todo"?" off":" pv-done-tab"));setAttr(t,"aria-current",s.state==="active"?"step":null);
  setText(t.querySelector(".pv-tsym"),s.state==="done"?"✓":"");setText(t.querySelector(".pv-sro"),s.state==="done"?" (done)":s.state==="active"?" (now)":" (to do)");
  setHTML(t.querySelector(".pv-tx"),s.id==="checks"?`<span class="pn-mono">${countsHTML(run)}</span>`:"");});
 setHidden(el,!st.length);
 // phone stepper
 const segs=Q(".pv-segs"),sig=st.map(s=>s.state).join(",");
 if(PV.segSig!==sig){PV.segSig=sig;segs.innerHTML=st.map(s=>`<i class="pv-seg pv-seg-${esc(s.state)}"></i>`).join("");}
 const ai=st.findIndex(s=>s.state==="active"),di=st.filter(s=>s.state==="done").length;
 const at=ai>=0?ai:Math.min(di,st.length-1);
 setHTML(Q(".pv-stept"),st.length?`Stage ${at+1} of ${st.length} · <span class="pv-gold">${esc((st[at]||{}).label||"")}</span>${ai<0&&run.status==="done"?" ✓":""}`:"");
 const ch=countsHTML(run);setHTML(Q(".pv-counts"),ch);setHidden(Q(".pv-counts"),!ch);}
function cast(run){const ch=((run.lock_summary||{}).characters||[]).filter(Boolean);const el=Q(".pv-cast");
 const sig=JSON.stringify(ch.map(c=>[c.cast_index,c.name,(c.states||[]).map(s=>[s.id,s.label,(s.beats||[]).join(".")])]));
 if(PV.castSig===sig)return;PV.castSig=sig;
 el.innerHTML=ch.map(c=>{const nm=String(c.name||"");return`<div class="pn-panel pn-trace pv-card" role="listitem" data-ci="${esc(c.cast_index)}"><div class="pn-mono-plate" aria-hidden="true">${esc((nm.trim()[0]||"?").toUpperCase())}</div>
  <div class="pv-cn"><span class="pv-name">${esc(nm)}</span> <span class="pn-mono pv-img">IMG ${Number.isInteger(c.cast_index)?c.cast_index+1:"?"}</span>
  <div class="pv-tags">${(c.states||[]).map(s=>`<span class="pn-tag" title="${esc((s.beats||[]).length?"beats "+s.beats.map(x=>x+1).join(", "):"not used")}">${esc(s.label||s.id)}</span>`).join("")}</div></div></div>`;}).join("");
 setHidden(el,!ch.length);}
function flags(run){const fl=(run.flags||[]).filter(Boolean);const el=Q(".pv-flags");const sig=JSON.stringify(fl);
 if(PV.flagSig===sig)return;PV.flagSig=sig;
 el.innerHTML=fl.map(f=>{const out=f.accepted?`applied: ${String(f.action||"fix").replace(/_/g," ")}`:"kept as is";
  return`<div class="pn-flag pv-flag" role="note"><span class="pn-serif pv-fsym" aria-hidden="true">!</span><span class="pv-ftx">${Number.isInteger(f.beat)?`Beat ${f.beat+1}: `:""}${esc(f.reason||f.kind||"")}</span><span class="pn-mono pv-fout"><span class="pv-sro">Outcome: </span>${esc(out)}</span></div>`;}).join("");
 setHidden(el,!fl.length);}

// ---- timeline: cells keyed by beat index, touched only when their signature changes ---------------------------------
function timeline(run){const cells=Q(".pv-cells"),bs=run.beats||[];
 if(cells.__skel){cells.innerHTML="";cells.__skel=false;}
 const total=bs.reduce((n,b)=>n+secs(run,b),0);
 setText(Q(".pv-tlmeta"),run.kind==="lock"?`· ${plural(bs.length,"look")}`:`· ${plural(bs.length,"beat")} · ${Math.round(total)}s`);
 setText(Q(".pv-tlt").firstChild,run.kind==="lock"?"Looks ":"Timeline ");
 setHidden(Q(".pv-legend"),run.kind==="lock");setHTML(Q(".pv-lg-warn"),`<b class="pn-warn">!</b> ${esc(legendWarn(run))}`);
 const tk=run.kind==="lock"?"":[0,.25,.5,.75,1].map(f=>`<span>${mmss(total*f)}</span>`).join("");setHTML(Q(".pv-ticks"),tk);
 while(PV.cells.size>bs.length){const k=PV.cells.size-1;PV.cells.get(k).remove();PV.cells.delete(k);PV.sigs.delete(k);}
 bs.forEach((b,i)=>{let c=PV.cells.get(i);if(!c){c=mkCell(i);cells.append(c);PV.cells.set(i,c);}cell(run,b,i,c);});}
function mkCell(i){const c=document.createElement("button");c.type="button";c.dataset.i=i;
 c.innerHTML=`<span class="pv-media" aria-hidden="true"><img alt="" loading="lazy" decoding="async" hidden></span><span class="pn-n pv-n"></span><span class="pv-parts" aria-hidden="true"></span><span class="pn-s pv-s"></span><span class="pv-lv" hidden><span class="pn-mono pv-lvt"></span><span class="pn-track"><span class="pn-fill pv-lvf"></span></span></span>`;
 const img=c.querySelector("img");img.addEventListener("load",()=>{img.hidden=false;img.classList.add("pv-dev");});img.addEventListener("error",()=>{img.hidden=true;});
 return c;}
function liveBits(run,i){const sj=stepJob(run);const w=curText(run);
 if(sj)return{t:`${w} · step ${sj.step||0}/${sj.total}`,p:Math.min(1,(sj.step||0)/sj.total)};
 return{t:w||"rendering",p:null};}
function cell(run,b,i,c){const inf=info(run,b,i),lv=inf.k==="live"?liveBits(run,i):null,ph=PHONE();
 const parts=(b.parts||[]).filter(x=>x&&typeof x==="object"),title=b.title||b.label||b.name||"";
 const sig=JSON.stringify([inf,lv,b.image,title,secs(run,b),parts.map(p=>[partInfo(p),p.seconds]),PV.sel===i,ph,run.kind]);
 if(PV.sigs.get(i)===sig)return;PV.sigs.set(i,sig);
 setCls(c,`pn-cell pv-cell pv-k-${inf.k} ${BAR[inf.k]||""}${inf.k==="live"?" pn-live":""}${PV.sel===i?" pv-sel":""}${b.image?" pv-has-img":""}`);
 c.style.flex=ph?"none":`${secs(run,b)} 1 0`;if(ph)c.style.width=Math.max(84,Math.round(secs(run,b)*16))+"px";else c.style.width="";
 const img=c.querySelector("img"),src=b.image?thumb(b.image):"";if(img.getAttribute("src")!==src){if(src){img.hidden=true;img.src=src;}else{img.removeAttribute("src");img.hidden=true;}}
 const n=run.kind==="lock"?`${i+1} · ${[b.name,b.label||b.state].filter(Boolean).join(" · ")}`:ph?`${i+1}`:`${i+1}${title?" · "+title:""}`;
 setText(c.querySelector(".pv-n"),n);
 setHTML(c.querySelector(".pv-parts"),parts.length>1?parts.map((p,k)=>{const q=partInfo(p);return`<span class="pv-part pv-k-${q.k} ${BAR[q.k]||""}" style="flex:${+p.seconds>0?+p.seconds:1} 1 0"><span class="${TXT[q.k]}">${q.sym}</span><span class="pv-pk">${k+1}</span></span>`;}).join(""):"");
 const s=c.querySelector(".pv-s");setCls(s,`pn-s pv-s ${TXT[inf.k]||""}`);setHidden(s,inf.k==="live");
 setHTML(s,inf.k==="live"?"":`<b aria-hidden="true">${inf.sym}</b> ${esc(inf.word)}`);
 const l=c.querySelector(".pv-lv");setHidden(l,!lv);
 if(lv){setText(l.querySelector(".pv-lvt"),lv.t);const f=l.querySelector(".pv-lvf");f.style.transform=`scaleX(${lv.p==null?0.04:Math.max(.02,lv.p)})`;}
 setAttr(c,"aria-pressed",PV.sel===i?"true":"false");
 setAttr(c,"aria-label",`${run.kind==="lock"?"Look":"Beat"} ${i+1}${title?", "+title:""}, ${Math.round(secs(run,b))} seconds: ${lv?"rendering now, "+lv.t:inf.long}${parts.length>1?`, split into ${parts.length} parts`:""}`);}
// muted looping preview on hover (mouse) or on the selected tile (phone); never under reduced motion
function preview(i,on){const r=PV.run,c=PV.cells.get(i);if(!r||!c)return;const b=(r.beats||[])[i];const m=c.querySelector(".pv-media");let v=m.querySelector("video.pv-prev");
 if(!on||!b||!b.video||RM()){if(v)v.remove();return;}
 if(v)return;v=document.createElement("video");v.className="pv-prev";v.muted=true;v.loop=true;v.playsInline=true;v.autoplay=true;v.preload="metadata";
 if(b.image)v.poster=thumb(b.image);v.src=outUrl(b.video);v.setAttribute("aria-hidden","true");m.append(v);const p=v.play();if(p&&p.catch)p.catch(()=>{});}
function select(i){if(!PV.run)return;const was=PV.sel;PV.sel=i;PV.selAuto=false;PV.sheet=true;PV.sentFor=null;if(PV.ask&&PV.ask.i!==i)PV.ask=null;
 [was,i].forEach(k=>{if(k!=null&&PV.cells.get(k)){PV.sigs.delete(k);cell(PV.run,PV.run.beats[k],k,PV.cells.get(k));}});
 if(PHONE()){if(was!=null&&was!==i)preview(was,false);preview(i,true);}
 drawDrawer();pad();
 if(PHONE()){const d=Q(".pv-drawer");if(d)d.scrollTop=0;}}

// ---- live bits from the jobs poller: the active cell and the footer only ----------------------------------------------
function live(){const run=PV.run;if(!run)return;const bs=run.beats||[];
 const ci=run.current&&Number.isInteger(run.current.beat)?run.current.beat:null;
 if(ci!=null&&PV.cells.get(ci))cell(run,bs[ci],ci,PV.cells.get(ci));
 const p=pct(run);Q(".pv-fill").style.transform=`scaleX(${Math.max(.005,p/100)})`;
 const act=ACTIVE.has(run.status),sj=act?stepJob(run):null,w=curText(run);
 let nw;if(run.status==="queued")nw="QUEUED: WAITING FOR THE GPU";else if(!act)nw=run.status==="done"?"FINISHED":run.status==="cancelled"?"CANCELLED":"STOPPED";
 else if(run.current&&run.current.kind==="stitch")nw="STITCHING THE MOVIE";
 else nw=[ci!=null?`BEAT ${ci+1}/${bs.length}`:"",w.toUpperCase(),sj?`STEP ${sj.step||0}/${sj.total}`:`STEP ${Math.min((+run.done_steps||0)+1,+run.total_steps||1)}/${+run.total_steps||1}`].filter(Boolean).join(" · ");
 const ago=run.started?`STARTED ${dur(nowS()-run.started).toUpperCase()} AGO`:"";
 const left=act&&run.eta_s!=null?`~${dur(run.eta_s).toUpperCase()} LEFT`:"";
 const took=!act&&run.started&&run.finished?`TOOK ${dur(run.finished-run.started).toUpperCase()}`:"";
 setText(Q(".pv-now"),nw);setText(Q(".pv-eta"),[left,act?ago:took].filter(Boolean).join(" · "));
 // phone "Now" bar
 const pn=!act?nw:run.status==="queued"?"NOW: QUEUED":"NOW: "+[ci!=null?`BEAT ${ci+1}`:"",w.toUpperCase(),sj?`${sj.step||0}/${sj.total}`:""].filter(Boolean).join(" · ");
 setText(Q(".pv-nowt"),pn);setText(Q(".pv-nowe"),left?left.replace(" LEFT",""):"");
 Q(".pv-nowbar").classList.toggle("pn-live",act&&run.status==="running");}

// ---- the movie: cells join into one bar (scaleX, 300 ms), then the player replaces the timeline ---------------------
function movie(run){const has=!!run.movie,tl=Q(".pv-tl"),mv=Q(".pv-movie");
 if(!has){if(PV.movieShown){PV.movieShown=false;PV.review=false;tl.classList.remove("pv-has-movie");setHidden(mv,true);PV.movieSig="";}return;}
 const go=()=>{PV.joining=false;Q(".pv-cells").classList.remove("pv-join");PV.movieShown=true;drawMovie(run);};
 if(!PV.movieShown&&!PV.joining){if(PV.open&&!RM()&&PV.cells.size&&!PV.review&&PV.stageKey!=null){PV.joining=true;Q(".pv-cells").classList.add("pv-join");setTimeout(()=>go(),300);}else go();}
 else if(PV.movieShown)drawMovie(run);}
function drawMovie(run){const tl=Q(".pv-tl"),mv=Q(".pv-movie"),r=PV.run||run;
 const bs=r.beats||[],took=r.started&&r.finished?Math.max(1,Math.round((r.finished-r.started)/60)):null,rt=retriesOf(r);
 const sig=JSON.stringify([r.movie,took,bs.length,rt,PV.review,r.status]);
 tl.classList.toggle("pv-has-movie",!PV.review);setHidden(mv,false);
 if(PV.movieSig===sig)return;PV.movieSig=sig;
 const v=mv.querySelector("video");const keep=v&&v.dataset.m===r.movie;
 const end=`<div class="pv-end"><div class="pn-serif pv-endt">${r.status==="done"?`Done${took?` in ${took} min`:""}`:"Movie"} · ${plural(bs.length,"beat")} · ${plural(rt,"retry","retries")}</div>
  <div class="pv-endb">${PV.review?`<button type="button" class="pn-btn pn-gold" data-pv="back">Back to the movie</button>`:`<button type="button" class="pn-btn pn-leaf" data-pv="watch">Watch</button>`}
  <a class="pn-btn pn-gold" data-pv="dl" href="${esc(outUrl(r.movie))}" download>Download</a>
  ${PV.review?"":`<button type="button" class="pn-btn pn-gold" data-pv="review">Adjust a beat</button>`}</div></div>`;
 if(keep){const e=mv.querySelector(".pv-end");if(e)e.outerHTML=end;}
 else mv.innerHTML=`<video class="pv-player" data-m="${esc(r.movie)}" controls playsinline preload="metadata" src="${esc(outUrl(r.movie))}"${bs[0]&&bs[0].image?` poster="${esc(thumb(bs[0].image))}"`:""}></video>`+end;
 setHidden(mv.querySelector(".pv-player"),PV.review);}

// ---- the drawer for the selected beat ----------------------------------------------------------------------------------
function checksHTML(b){const groups=[];
 Object.entries(b.checks||{}).forEach(([k,v])=>{if(Array.isArray(v)&&v.length)groups.push([WHAT(k),v]);});
 (b.anchors||[]).forEach((a,k)=>{if(a&&Array.isArray(a.checks)&&a.checks.length)groups.push([WHAT("anchor"+k),a.checks,a]);});
 (b.parts||[]).forEach((p,k)=>{if(p&&Array.isArray(p.checks)&&p.checks.length)groups.push([WHAT("part"+k),p.checks,p]);});
 if(!groups.length)return`<p class="pv-why">No checks on this beat yet${b.status==="done"?" (checks are off, or nobody from the cast lock is in it)":""}.</p>`;
 const ms=b.must_show;
 return groups.map(([g,list,it])=>`${groups.length>1?`<div class="pv-cg">${esc(g)}${it&&it.must_show?`: <span class="pv-why">${esc(it.must_show)}</span>`:""}</div>`:""}<ul class="pv-checks">${list.map(c=>{
  const r=RES[c.status]||["?",String(c.status||""),"pv-dim"];let name=CHK[c.check]||String(c.check||"check");
  if(c.check==="must_show"){const m=(it&&it.must_show)||ms;if(m&&!(groups.length>1&&it))name+=": "+m;}
  return`<li><b class="${r[2]} pv-csym" aria-hidden="true">${r[0]}</b><span><b>${esc(name)}</b> <span class="pv-cw ${r[2]}">${esc(r[1])}</span>${c.reason?`<br><span class="pv-why">${esc(c.reason)}</span>`:""}</span></li>`;}).join("")}</ul>`).join("");}
function jobsOf(run,b){const o=[];const j=b.job_ids||{};
 [["image","Still"],["video","Clip"],["sound","Sound"]].forEach(([k,l])=>{if(j[k])o.push([l,j[k]]);});
 (b.anchors||[]).forEach((a,k)=>{if(a&&a.job)o.push([`Anchor still ${k+1}`,a.job]);});(b.parts||[]).forEach((p,k)=>{if(p&&p.job)o.push([`Part ${k+1} clip`,p.job]);});
 if(run.kind==="adjust"&&run.patch&&run.patch.job)o.push(["Patch look",run.patch.job]);return o;}
function findJob(id){for(const d of[window.omtJobs,PV.jobs])if(d)for(const j of[...(d.running||[]),...(d.recent||[])])if(j&&j.id===id)return j;return null;}
async function fetchJobs(){if(Date.now()-PV.jobsT<8000)return;PV.jobsT=Date.now();
 try{const r=await window.fetch("/api/jobs?preview=0",{cache:"no-store"});if(r.ok){PV.jobs=await r.json();PV.drawerSig="";drawDrawer();}}catch(e){}}
function sentPanel(run,b){const js=jobsOf(run,b);
 if(!js.length)return`<p class="pv-why">Nothing was sent for this beat yet.</p>`;
 let miss=false;const h=js.map(([l,id])=>{const j=findJob(id);if(!j){miss=true;return`<div class="pv-sj"><b>${esc(l)}</b> <span class="pv-why">· this job's record is no longer kept on the server (it keeps the last 100 jobs)</span></div>`;}
  if(j.hidden||!j.sent)return`<div class="pv-sj"><b>${esc(l)}</b> <span class="pv-why">· ${j.hidden?"hidden (its stack is locked)":"no record of what was sent"}</span></div>`;
  return`<div class="pv-sj"><b>${esc(l)}</b>${sentHtml(j)}</div>`;}).join("");
 if(miss)fetchJobs();return h;}
function askHTML(run,i){const a=PV.ask;if(!a||a.i!==i)return"";const w=ADJ_WORD[a.a]||"Adjust";let h=`<div class="pv-ask" role="group" aria-label="${esc(w)}">`;
 if(a.phase==="pick"){const ppl=peopleIn(run,i);
  h+=`<label class="pv-lab">New state<select class="pv-sel" data-ask="state">${STATES.map(([id,l])=>`<option value="${id}"${a.state===id?" selected":""}>${esc(l)}</option>`).join("")}</select></label>`;
  if(ppl.length>1)h+=`<label class="pv-lab">Who changes<select class="pv-sel" data-ask="person">${ppl.map(p=>`<option value="${esc(p.c.cast_index)}"${+a.person===p.c.cast_index?" selected":""}>${esc(p.c.name)}</option>`).join("")}</select></label>`;
  h+=`<div class="pv-askb"><button type="button" class="pn-btn pn-gold" data-pv="ask-go">See what it costs</button><button type="button" class="pn-btn pn-gold" data-pv="ask-x">Keep as is</button></div>`;}
 else if(a.phase==="est")h+=`<p class="pv-why">Working out what ${esc(w.toLowerCase())} costs…</p>`;
 else if(a.phase==="confirm")h+=`<p><b>${esc(w)}, beat ${i+1}:</b> ${esc((a.est||{}).text||"")}</p><div class="pv-askb"><button type="button" class="pn-btn pn-gold" data-pv="ask-ok">Confirm</button><button type="button" class="pn-btn pn-gold" data-pv="ask-x">Keep as is</button></div>`;
 else if(a.phase==="send")h+=`<p class="pv-why">Queuing…</p>`;
 else if(a.phase==="done")h+=`<p><b class="pn-ok">✓</b> Queued: ${esc(a.msg||"")}</p><div class="pv-askb"><button type="button" class="pn-btn pn-gold" data-pv="ask-x">OK</button></div>`;
 else if(a.phase==="err")h+=`<p><b class="pn-bad">✕</b> ${esc(a.msg||"refused")}</p><div class="pv-askb">${a.a==="patch"?`<button type="button" class="pn-btn pn-gold" data-pv="ask-back">Pick another state</button>`:""}<button type="button" class="pn-btn pn-gold" data-pv="ask-x">OK</button></div>`;
 return h+`</div>`;}
function drawDrawer(){const body=Q(".pv-dbody"),run=PV.run;if(!run)return;const i=PV.sel,b=i!=null?(run.beats||[])[i]:null;
 const adjs=(run.adjustments||[]).filter(a=>a&&a.beat===i);
 const jb=PV.sentFor===i&&b?jobsOf(run,b).map(([,id])=>{const j=findJob(id);return j?[id,!!j.sent,!!j.hidden]:[id];}):null;
 const lvt=b&&info(run,b,i).k==="live"?liveBits(run,i).t:"";
 const sig=JSON.stringify([i,b,lvt,run.status,run.kind,run.make_movie,run.lock_summary,adjs,PV.ask,PV.sentFor,jb,PV.movieShown&&!PV.review,PHONE()]);
 Q(".pv-main").classList.toggle("pv-sheet-off",!PV.sheet);
 if(PV.drawerSig===sig)return;
 // the Patch state picker is open and in use: never pull it from under the user (forced redraws clear drawerSig first)
 const ae=document.activeElement;if(PV.drawerSig&&PV.ask&&PV.ask.phase==="pick"&&ae&&body.contains(ae)&&ae.closest(".pv-ask"))return;
 PV.drawerSig=sig;
 if(!b){body.innerHTML=`<p class="pv-why">No beats yet.</p>`;return;}
 const fa=document.activeElement&&body.contains(document.activeElement)?(document.activeElement.dataset.pv||document.activeElement.dataset.ask||""):"";
 const inf=info(run,b,i),ppl=peopleIn(run,i),lock=run.kind==="lock",title=b.title||b.label||"";
 const refs=ppl.map(p=>`${esc(p.c.name)} (${p.sts.map(s=>esc(s.label||s.id)).join(", ")})`).join(", ");
 const thumbs=ppl.flatMap(p=>p.sts.filter(s=>s.file).map(s=>`<img class="pv-ref" src="${esc(thumb(s.file))}" alt="${esc(p.c.name+", "+(s.label||s.id))}" onerror="this.hidden=true">`)).join("");
 const leaf=!(PV.movieShown&&!PV.review);
 const canSplit=run.make_movie&&run.kind!=="lock"&&b.split_state!=="split",canPatch=ppl.length>0;
 let h=`<div class="pv-dtop"><div class="pv-dthumb">${b.image?`<img src="${esc(thumb(b.image))}" alt="" onerror="this.hidden=true">`:""}</div>
  <div><h3 class="pn-serif pv-dh">${lock?"Look":"Beat"} ${i+1}${title?" · "+esc(title):""}</h3><div class="pv-dsub"><span class="pn-mono">${Math.round(secs(run,b))}s</span>${refs?" · "+refs:""}</div>
  <div class="pv-dst ${TXT[inf.k]||""}"><b aria-hidden="true">${inf.sym||"◦"}</b> ${esc(inf.k==="live"?"rendering now: "+liveBits(run,i).t:inf.long)}</div></div></div>`;
 if(b.status==="error"&&b.error)h+=`<p class="pv-err"><b class="pn-bad">✕</b> ${esc(b.error)}</p>`;
 if(b.split_state==="split")h+=`<p class="pv-why">Split into ${plural((b.parts||[]).length,"part")} with ${plural((b.anchors||[]).length,"anchor still")}.</p>`;
 else if(b.split_state==="whole")h+=`<p class="pv-why"><b class="pn-warn">!</b> The split failed, so the beat was kept whole and rendered as one shot${b.split_why?`: ${esc(b.split_why)}`:""}.</p>`;
 if(!lock){h+=`<div class="pn-over pv-dover">Checks · first, middle, last frame</div>`+checksHTML(b);
  if((+b.retries||0)>0)h+=`<p class="pv-why"><b class="pn-re">↻</b> Re-rendered ${plural(+b.retries,"time")}${b.retry_hint?`: ${esc(b.retry_hint)}`:""}.</p>`;
  if(b.needs_attention){const mw=missWords(run,b);h+=`<p class="pv-why"><b class="pn-warn">!</b> ${esc(mw[0].toUpperCase()+mw.slice(1))}. The film carries on without waiting: try again, split or patch it.</p>`;}}
 if(thumbs)h+=`<div class="pv-dover pn-over">References used</div><div class="pv-refs">${thumbs}</div>`;
 if(adjs.length)h+=`<div class="pv-dover pn-over">Adjustments</div><ul class="pv-adjs">${adjs.map(a=>{const s=a.status||"queued",sym=s==="done"?"✓":s==="error"?"✕":s==="cancelled"?"✋":"◦",c=s==="done"?"pn-ok":s==="error"?"pn-bad":"pv-dim";
  return`<li><b class="${c}" aria-hidden="true">${sym}</b> ${esc(ADJ_WORD[a.action]||a.action||"")}${a.state?" ("+esc(String(a.state).replace(/_/g," "))+")":""} · <span class="${c}">${esc(s)}</span>${a.error?` · ${esc(a.error)}`:""}${a.stale?` · why: ${esc(a.stale)}`:""}${a.split_whole?` · split failed, kept whole: ${esc(a.split_whole)}`:""}${a.restitched?" · movie re-stitched":""}</li>`;}).join("")}</ul>`;
 if((b.history||[]).length)h+=`<p class="pv-why">${plural(b.history.length,"earlier version")} kept on the server.</p>`;
 h+=`<div class="pv-dacts">${lock?"":`<button type="button" class="pn-btn ${leaf?"pn-leaf":"pn-gold"}" data-pv="adj" data-a="retry">Try again</button>`}
  ${canSplit?`<button type="button" class="pn-btn pn-gold" data-pv="adj" data-a="split">Split beat</button>`:""}
  ${canPatch&&!lock?`<button type="button" class="pn-btn pn-gold" data-pv="adj" data-a="patch">Patch this beat</button>`:""}
  <button type="button" class="pn-btn pn-cyan" data-pv="sent" aria-expanded="${PV.sentFor===i}">What was sent</button></div>`;
 h+=askHTML(run,i);
 if(PV.sentFor===i)h+=`<div class="pv-sent">${sentPanel(run,b)}</div>`;
 body.innerHTML=h;
 body.querySelectorAll(".pv-sent details[data-sid]").forEach(d=>d.ontoggle=()=>d.open?_so.add(d.dataset.sid):_so.delete(d.dataset.sid));
 const pk=JSON.stringify([PV.ask&&PV.ask.phase,PV.sentFor]);if(pk!==PV.panelKey){PV.panelKey=pk;const el=body.querySelector(".pv-sent")||body.querySelector(".pv-ask");if(el&&el.scrollIntoView)el.scrollIntoView({block:"nearest",behavior:"auto"});}
 if(fa){const el=body.querySelector(`[data-pv="${fa}"],[data-ask="${fa}"]`)||body.querySelector(".pv-ask button,.pv-dacts button:not([disabled])");if(el)el.focus({preventScroll:true});}}

// ---- adjustments: estimate first (confirm:false), then confirm:true ------------------------------------------------
function adjTarget(){const r=PV.run;return r&&r.kind==="adjust"&&r.parent?r.parent:r&&r.id;}
async function adjust(confirm){const a=PV.ask,rid=adjTarget();if(!a||!rid)return;
 const body={beat:a.i,action:a.a,confirm:!!confirm};if(a.a==="patch"){body.state=a.state;if(a.person!=null&&a.person!=="")body.person=+a.person;}
 a.phase=confirm?"send":"est";PV.drawerSig="";drawDrawer();let res,d;
 try{res=await window.fetch("/api/film/runs/"+enc(rid)+"/adjust",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  d=await res.json().catch(()=>({}));}catch(e){d={ok:false,error:"lost connection to the server"};res={status:0};}
 if(PV.ask!==a)return;
 if(res.status===404){a.phase="err";a.msg="The film run is gone (or its stack is hidden).";}
 else if(!d||!d.ok){a.phase="err";const dt=d&&d.detail;
  a.msg=(d&&typeof d.error==="string"&&d.error)||(typeof dt==="string"&&dt)||(Array.isArray(dt)&&dt.map(x=>x&&x.msg).filter(Boolean).join("; "))||(res.status===422?"The server refused this request (bad input)":"refused");}
 else if(!confirm){a.phase="confirm";a.est=d.estimate||{};}
 else{a.phase="done";a.msg=((d.estimate||{}).text||"")+(d.ahead?` (${plural(d.ahead,"run")} ahead of it)`:"");
  say(`${ADJ_WORD[a.a]||"Adjustment"} for beat ${a.i+1} queued`);PV.fails=0;stopPoll();setTimeout(poll,400);}
 PV.drawerSig="";drawDrawer();}

// ---- cancel (after a confirm) ---------------------------------------------------------------------------------------
function cxAsk(){const el=Q(".pv-cxask");
 if(!PV.cancelAsk&&!PV.cancelMsg){setHidden(el,true);el.innerHTML="";return;}
 el.innerHTML=PV.cancelMsg?`<span>${esc(PV.cancelMsg)}</span>`:`<span><b class="pn-bad">✕</b> Cancel this run? The stills and clips it finished are kept.</span>
  <button type="button" class="pn-btn pn-red" data-pv="cx-yes">Yes, cancel it</button><button type="button" class="pn-btn pn-gold" data-pv="cx-no">Keep it going</button>`;
 setHidden(el,false);const b=el.querySelector("button");if(b)b.focus();}
async function cancelRun(){const id=PV.id;PV.cancelAsk=false;PV.cancelMsg="Cancelling…";cxAsk();let d;
 try{const r=await window.fetch("/api/film/runs/"+enc(id)+"/cancel",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});d=await r.json().catch(()=>({}));}
 catch(e){d={ok:false,error:"lost connection"};}
 PV.cancelMsg=d&&d.ok?"":"Could not cancel: "+((d&&d.error)||"refused");cxAsk();if(d&&d.ok)say("Cancelling the run");stopPoll();setTimeout(poll,300);}

// ---- events ---------------------------------------------------------------------------------------------------------
function onClick(e){const c=e.target.closest(".pv-cell");if(c&&root.contains(c)){select(+c.dataset.i);return;}
 const b=e.target.closest("[data-pv]");if(!b)return;const k=b.dataset.pv,r=PV.run;
 if(k==="min"){if(r&&!ACTIVE.has(r.status))close();else minimise();}
 else if(k==="close")close();
 else if(k==="cancel"){PV.cancelAsk=true;PV.cancelMsg="";cxAsk();}
 else if(k==="cx-yes")cancelRun();
 else if(k==="cx-no"){PV.cancelAsk=false;cxAsk();Q(".pv-cx").focus();}
 else if(k==="adj"){if(PV.sel==null)return;const a=b.dataset.a;
  PV.ask={i:PV.sel,a,phase:a==="patch"?"pick":"est",state:null,person:null};
  if(a==="patch"){const ppl=peopleIn(r,PV.sel),cur=new Set(ppl.flatMap(p=>p.sts.map(s=>s.id)));PV.ask.state=(STATES.find(([id])=>!cur.has(id))||STATES[0])[0];PV.ask.person=ppl.length>1?ppl[0].c.cast_index:null;
   PV.drawerSig="";drawDrawer();const s=Q('[data-ask="state"]');if(s)s.focus();}
  else adjust(false);}
 else if(k==="ask-go")adjust(false);
 else if(k==="ask-ok")adjust(true);
 else if(k==="ask-back"){PV.ask.phase="pick";PV.drawerSig="";drawDrawer();}
 else if(k==="ask-x"){PV.ask=null;PV.drawerSig="";drawDrawer();const t=Q('.pv-dacts [data-pv="adj"]');if(t)t.focus();}
 else if(k==="sent"){PV.sentFor=PV.sentFor===PV.sel?null:PV.sel;if(PV.sentFor!=null&&r)jobsOf(r,r.beats[PV.sel]).forEach(([,id])=>_so.add(id));PV.drawerSig="";drawDrawer();}
 else if(k==="parent"&&r&&r.parent){reset(r.parent);show();poll();}
 else if(k==="watch"){const v=Q(".pv-player");if(v){v.scrollIntoView({behavior:RM()?"auto":"smooth",block:"center"});v.focus();const p=v.play();if(p&&p.catch)p.catch(()=>{});}}
 else if(k==="review"){PV.review=true;PV.movieSig="";drawMovie(r);const f=PV.cells.get(PV.sel||0);if(f)f.focus();}
 else if(k==="back"){PV.review=false;PV.movieSig="";drawMovie(r);const w=Q('[data-pv="watch"]');if(w)w.focus();}
 else if(k==="sheet-x"){PV.sheet=false;drawDrawer();pad();const f=PV.cells.get(PV.sel);if(f)f.focus();}}
function onChange(e){const s=e.target.closest("[data-ask]");if(!s||!PV.ask)return;PV.ask[s.dataset.ask]=s.value;}
function focusables(){return[...root.querySelectorAll('button:not([disabled]),a[href],select,video[controls],summary,[tabindex]:not([tabindex="-1"])')].filter(x=>x.offsetParent!==null&&!x.closest("[hidden]"));}
function onKey(e){if(e.key==="Escape"){e.preventDefault();e.stopPropagation();
  if(PV.cancelAsk){PV.cancelAsk=false;cxAsk();Q(".pv-cx").focus();return;}
  if(PV.ask){PV.ask=null;PV.drawerSig="";drawDrawer();return;}
  minimise();return;}
 if(e.key==="Tab"){const f=focusables();if(!f.length){e.preventDefault();return;}const a=f[0],z=f[f.length-1],cur=document.activeElement;
  if(e.shiftKey&&(cur===a||!root.contains(cur)||cur===Q(".pv-title"))){e.preventDefault();z.focus();}
  else if(!e.shiftKey&&cur===z){e.preventDefault();a.focus();}return;}
 if((e.key==="ArrowRight"||e.key==="ArrowLeft")&&e.target.closest(".pv-cell")){const i=+e.target.dataset.i+(e.key==="ArrowRight"?1:-1),c=PV.cells.get(i);if(c){e.preventDefault();c.focus();}}}
// focus never leaves the dialog while it is open
document.addEventListener("focusin",e=>{if(PV.open&&root&&!root.contains(e.target)){const t=Q(".pv-title");if(t)t.focus({preventScroll:true});}});

// ---- announcements: one polite message per stage change ---------------------------------------------------------------
function announce(run,first){const a=(run.stages||[]).find(s=>s.state==="active");const key=run.status+":"+(a?a.id:"");
 if(PV.stageKey===key)return;const was=PV.stageKey;PV.stageKey=key;if(first||was==null)return;
 if(run.status==="running"&&a)say(`Now: ${a.label}`);else if(run.status==="done")say(run.movie?"The movie is ready":"The run finished");
 else if(run.status==="error")say("The run stopped");else if(run.status==="cancelled")say("The run was cancelled");}

window.openProduction=open;
window.production={open,close,minimise,get state(){return{id:PV.id,open:PV.open,polls:PV.polls,sel:PV.sel,run:PV.run};}};
})();
