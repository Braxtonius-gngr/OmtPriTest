// ---- OMT Cast Lock UI (Film page): the lock card, beat state chips, the review window (fix before finalize) and the
// one-click Pro "Make the movie" flow. Frontend only: it talks to the Cast Lock endpoints in backend/app.py
// (/api/film/lock/analyse, /run, /{id}, /{id}/check) and to the film-run endpoints.
//
// Hooks it needs from app.js (render.film): a #fm_lock placeholder card, window.FILM_API = {startRun, drawShots, say},
// castLock.mount() after the page is drawn, castLock.shots(el) at the end of drawShots, castLock.runExtra() spread into
// the film-run body, and castLock.makeMovie() as the Make the movie click.
//
// The lock lives in the film state as F.lock = {id, status, rec, run, stale, changed, reanalyse, swaps, fullViews, est,
// cast, castLen, pro}. Server text (names, labels, reasons, phases) is always escaped, and no handler is built from it.
//
// The show (show.js, OMTShow): a lock run and its chained film open in it (see "the show" at the bottom of this file).
(()=>{"use strict";
const CL={poll:null,gen:0,checkT:null,lastSig:null,caps:null,mode:null,analysis:null,abort:null,cd:null,expanded:false,
  msg:"",err:"",offline:false,sawActive:false,seen:new Set(),lastHtml:"",modal:null,swapOpen:null,busy:false};
const ACTIVE=new Set(["queued","running"]);
const reduced=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;
const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
const enc=encodeURIComponent;
const F=()=>state.film||(state.film={});
const L=()=>F().lock||null;
const A=()=>window.FILM_API||null;
const onFilm=()=>{const v=document.getElementById("view-film");return !!(v&&v.classList.contains("on")&&document.getElementById("fm_lock"));};
const castList=()=>state.castIds.map(castItem).filter(Boolean);
const castFile=i=>String(i.file||String(i.b64||"").split("/out/")[1]||"").split("?")[0];
const castBody=()=>castList().map(i=>({label:"",file:castFile(i)})).filter(c=>c.file);
const castReady=()=>castBody().length===state.castIds.length;   // false while the library list is (re)loading: never check then
// written beats go as their refs (hidden prompts, Task 9): the server puts the text in, so plans and fingerprints use the real words
const beatsBody=()=>{if(window.fmSyncRefs)fmSyncRefs();return state.shots.map(x=>({prompt:x.prompt||"",motion:x.motion||"",...(x.prompt_ref?{prompt_ref:x.prompt_ref}:{}),...(x.motion_ref?{motion_ref:x.motion_ref}:{})}));};
const idea=()=>state.writerIdea||"";
const sig=()=>JSON.stringify([idea(),state.shots.map(x=>[x.prompt||"",x.motion||"",x.prompt_ref||"",x.motion_ref||""]),castBody().map(c=>c.file)]);
const thumb=f=>f?"/api/thumb/"+enc(String(f).split("/").pop()):"";
const mainFile=s=>{const f=(s&&s.files)||{};return f.patch||f.front||f.three_quarter||f.side||f.back||null;};
const plural=(n,w,p)=>`${n} ${n===1?w:(p||w+"s")}`;
const say=t=>{const a=A();if(a&&a.say)a.say(t);};
function ranges(list){const xs=[...new Set((list||[]).filter(n=>Number.isInteger(n)))].sort((a,b)=>a-b).map(n=>n+1);if(!xs.length)return"";
 const out=[];let s=xs[0],p=xs[0];for(const x of xs.slice(1)){if(x===p+1){p=x;continue;}out.push(s===p?`${s}`:`${s}–${p}`);s=p=x;}
 out.push(s===p?`${s}`:`${s}–${p}`);return(xs.length===1?"beat ":"beats ")+out.join(", ");}

// ---- server calls ----------------------------------------------------------------------------------------------------
async function jfetch(u,opt){const r=await fetch(u,{cache:"no-store",...(opt||{})});let d=null;try{d=await r.json();}catch(e){d=null;}return{status:r.status,data:d||{}};}
const jpost=(u,b,signal)=>jfetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b),signal});
// optional backend routes, detected from FastAPI's /openapi.json (proposed names; none exist yet: they stay hidden)
async function caps(){if(CL.caps)return CL.caps;let p=[];
 try{const r=await fetch("/openapi.json");if(r.ok)p=Object.keys((await r.json()).paths||{});}catch(e){}
 CL.caps={regen:p.includes("/api/film/lock/{rid}/regen"),uses:p.includes("/api/film/lock/{rid}/uses"),adjust:p.includes("/api/film/runs/{rid}/adjust")};
 return CL.caps;}

// ---- staleness: checked when the page opens and (debounced) after any idea, beat or cast edit -----------------------
function absorb(d){const lk=L();if(!lk||!d)return;
 if(d.status)lk.status=d.status;if(d.lock){lk.rec=d.lock;lk.recBlind=!!d.prompts_hidden;}   // the server marks a reply read while prompts are hidden: its looks' words are blank
 if(d.estimate)lk.est=d.estimate;
 if("stale"in d)lk.stale=!!d.stale;if("changed"in d)lk.changed=d.changed||null;if("reanalyse"in d)lk.reanalyse=!!d.reanalyse;
 const r=d.run||{};lk.run={phase:r.phase||"",looks_done:r.looks_done||0,looks_total:r.looks_total||0,renders_done:r.renders_done||0,
  renders_total:r.renders_total||0,error:r.error||null,failed:r.failed||[],full_views:!!r.full_views};
 if(Array.isArray(r.cast))lk.cast=r.cast.slice();if(lk.fullViews===undefined)lk.fullViews=!!r.full_views;
 const t=k=>(k in d?d[k]:r[k]);   // the movie the server starts after the lock: its run, why not, or still waiting
 if(t("then_run")!==undefined)lk.thenRun=t("then_run")||null;if(t("then_skipped")!==undefined)lk.thenSkipped=t("then_skipped")||null;
 if(t("then_pending")!==undefined)lk.thenPending=!!t("then_pending");}
async function checkNow(){const lk=L();if(!lk||lk.status!=="done"||!castReady())return null;const s=sig();
 let res;try{res=await jpost("/api/film/lock/"+enc(lk.id)+"/check",{idea:idea(),beats:beatsBody(),cast:castBody()});}catch(e){return null;}
 if(L()!==lk)return null;
 if(res.status===404){F().lock=null;save();CL.msg="The cast lock is gone (or its stack is hidden): lock the cast again.";draw();redrawChips();return null;}
 if(!res.data.ok)return null;
 absorb(res.data);if(castBody().length!==(lk.castLen??castBody().length))lk.stale=true;   // a person added or removed: always re-plan
 CL.lastSig=s;save();draw();redrawChips();return lk;}
function scheduleCheck(){clearTimeout(CL.checkT);CL.checkT=setTimeout(()=>{const lk=L();if(lk&&lk.status==="done"&&sig()!==CL.lastSig)checkNow();},1500);}

// ---- following the lock run (same pattern as film runs: 2 s poll, none while the tab is hidden) ------------------------
function attach(){clearTimeout(CL.poll);const gen=++CL.gen;
 const tick=async()=>{CL.poll=null;if(gen!==CL.gen||!onFilm())return;
  if(document.hidden){CL.poll=setTimeout(tick,2000);return;}
  const lk=L();if(!lk)return;let res;
  try{res=await jfetch("/api/film/lock/"+enc(lk.id));}
  catch(e){CL.offline=true;draw();CL.poll=setTimeout(tick,4000);return;}
  if(gen!==CL.gen||L()!==lk)return;CL.offline=false;
  if(res.status===404){F().lock=null;save();CL.msg="The cast lock is gone (or its stack is hidden): lock the cast again.";draw();redrawChips();return;}
  if(!res.data.ok){CL.poll=setTimeout(tick,4000);return;}
  absorb(res.data);save();
  if(ACTIVE.has(lk.status)){CL.sawActive=true;draw();CL.poll=setTimeout(tick,2000);return;}
  if(lk.status==="done"&&lk.thenPending&&(CL.thenWait=(CL.thenWait||0)+1)<=20){draw();CL.poll=setTimeout(tick,1000);return;}   // done: the server is starting the movie
  CL.thenWait=0;
  if(CL.sawActive||lk.pro||(lk.thenRun&&lk.thenSeen!==lk.thenRun)){CL.sawActive=false;await lockEnded();}else{draw();await checkNow();}
  redrawChips();};
 tick();}
async function lockEnded(){const lk=L();if(!lk)return;
 if(lk.status==="done"){CL.expanded=false;await checkNow();
  if(lk.thenRun&&lk.thenSeen!==lk.thenRun){lk.thenSeen=lk.thenRun;lk.pro=false;save();draw();   // the server started the movie: follow it
   say("Cast locked: the movie started on the server"+(lk.stale?" (you edited the film after pressing Make the movie: the movie uses the beats as they were then. Re-lock and make it again to use your edits).":"."));
   const a=A();if(a&&a.followRun)a.followRun(lk.thenRun,lk.thenN);openShow(lk.thenRun,{follow:true,lockRun:lk.id});return;}   // the show already followed it: never pops a minimised show back up
  if(lk.pro){lk.pro=false;save();draw();const sk=lk.thenSkipped||"";   // a stale chain already says to re-lock first
   say(/re-lock/i.test(sk)?sk+".":(sk||"Cast locked, but the server did not start the movie")+". Press Make the movie to start it.");return;}
  say("Cast locked: every beat now uses its own looks.");}
 else{const was=lk.pro;lk.pro=false;save();
  if(was)say((lk.thenSkipped||`The movie was not started: the cast lock ${lk.status==="cancelled"?"was cancelled":"stopped"}`)+". Retry the lock (the movie then follows), or press Make the movie to go without it.");}
 draw();}

// ---- analyse -> estimate + review window -> lock run -------------------------------------------------------------------
function blocker(){if(!castBody().length)return"Add 1 to 4 people to the cast first.";if(!state.shots.length)return"Write or add beats first.";return"";}
// a re-lock without a new analysis: the stored plan with its beats' uses (and this device's swaps), when only cast pictures changed
function canReusePlan(lk){return!!(lk&&lk.rec&&!lk.recBlind&&lk.status==="done"&&!lk.reanalyse&&(lk.rec.beats||[]).length===state.shots.length
 &&castBody().length===(lk.castLen??-1)&&(lk.rec.characters||[]).length);}
function planFrom(rec,withSwaps){const p=JSON.parse(JSON.stringify({version:rec.version,characters:rec.characters||[],beats:rec.beats||[]}));
 const sw=withSwaps&&L()&&L().swaps;if(sw)p.beats.forEach(b=>{if(sw[b.beat])b.uses=sw[b.beat].map(u=>({...u}));});return p;}
async function prepare(signal){const lk=L();const prev=lk&&lk.id&&lk.rec?{id:lk.id,rec:lk.rec,cast:lk.cast||[],blind:!!lk.recBlind}:null;
 if(canReusePlan(lk)){const sw=!!(lk.swaps&&Object.keys(lk.swaps).length);
  return{plan:planFrom(lk.rec,sw),bare:sw?planFrom(lk.rec,false):null,flags:[],estimate:lk.est||null,note:null,fallback:false,prev,reused:true};}
 const res=await jpost("/api/film/lock/analyse",{idea:idea(),beats:beatsBody(),cast:castBody(),full_views:!!(lk&&lk.fullViews)},signal);
 if(!res.data.ok)throw new Error(res.data.error||res.data.detail||`the analysis failed (${res.status})`);
 return{plan:res.data.plan,flags:res.data.flags||[],estimate:res.data.estimate||null,note:res.data.note||null,fallback:!!res.data.fallback,prev};}
// the estimate, recomputed here as flags are toggled and the 4-angle toggle changes (same counts as castlock.estimate)
function estimate(a,dec,full){const now=castBody().map(c=>c.file);let t=0,p=0,r=0,reused=0;const people=new Set();
 for(const c of a.plan.characters||[])for(const s of c.states||[]){people.add(c.cast_index);let kind=s.kind||"turnaround";
  const f=(a.flags||[]).find(x=>x.kind==="lone_state_patch"&&x.cast_index===c.cast_index&&x.state===s.id);if(f&&!dec[f.id])kind="turnaround";
  if(a.prev&&sameLook(a.prev,c,s,kind,full,now)){reused++;continue;}
  if(kind==="patch"){p++;r++;}else{t++;r+=full?4:3;}}
 const rs=(a.estimate&&a.estimate.render_s)||120,min=Math.max(1,Math.round(r*rs/60));
 return{t,p,r,reused,min,rs,people:people.size,looks:t+p+reused};}
function sameLook(prev,c,s,kind,full,now){const ci=c.cast_index;if((prev.cast||[])[ci]!==now[ci])return false;
 if(s.desc_ref||s.change_ref||prev.blind)return false;   // hidden prompts: the looks' words stay on the server, so the page cannot tell (the server still reuses)
 const pc=(prev.rec.characters||[]).find(x=>x.cast_index===ci);const ps=pc&&(pc.states||[]).find(x=>x.id===s.id);if(!ps)return false;
 if((ps.desc||"")!==(s.desc||"")||(ps.kind||"turnaround")!==kind||(ps.base_state||null)!==(kind==="patch"?s.base_state||null:null))return false;
 const need=kind==="patch"?["patch"]:(full?["front","three_quarter","back","side"]:["front","three_quarter","back"]);
 return need.every(v=>(ps.files||{})[v]);}
const estText=e=>`Will create ${plural(e.t,"turnaround set")}${e.p?` + ${plural(e.p,"patch","patches")}`:""} ≈ ${plural(e.r,"render")} ≈ ${e.min} min`;
const ACT_NOTE={add_cast_picture:"recorded only: add the picture yourself",split:"recorded only: beats are not split automatically yet"};

function reviewHTML(a,host){const dec=a.dec,full=!!a.full,e=estimate(a,dec,full),fl=a.flags||[];
 return`<div class="cl-est"><div class="cl-est-main">${esc(e.r?estText(e):"Nothing new to render: every look is already made")}</div>
  <div class="hint">${plural(e.people,"person","people")} · ${plural(e.looks,"look")} · about ${Math.round(e.rs)} s a render${e.reused?` · ${e.reused} already made`:""}${a.reused?" · same plan as before":""}</div></div>
 ${a.note?`<div class="cl-warn" role="note">${esc(a.note)}</div>`:""}
 ${descsHTML(a.plan)}
 ${(a.prompts||[]).length?`<details class="fp"><summary>Exact prompts for these looks <span class="fp-n">· ${a.prompts.length}</span></summary>${a.prompts.map(p=>`<div class="fp-text"><b>${esc(p.name||"cast")} · ${esc(p.state)}${p.view==="patch"?"":" · "+esc(p.view)}</b><br>${esc(p.prompt)}</div>`).join("")}</details>`:""}
 ${fl.length?`<div class="cl-flags"><div class="cl-sub">Before it starts: ${plural(fl.length,"thing")} to check</div><ul>${fl.map(f=>`<li>
   <label class="cl-flag"><input type="checkbox" data-flag="${esc(f.id)}" ${dec[f.id]?"checked":""}>
   <span><span class="cl-why">${esc(f.reason)}</span><span class="cl-fix">${dec[f.id]?"Fix":"Suggested"}: ${esc(f.suggest&&f.suggest.label)}${ACT_NOTE[f.suggest&&f.suggest.action]?` <em>(${esc(ACT_NOTE[f.suggest.action])})</em>`:""}</span></span></label></li>`).join("")}</ul></div>`:""}
 <label class="cl-toggle"><input type="checkbox" data-cl-full ${full?"checked":""}> Full 4-angle turnarounds (adds a side view to each)</label>
 <div class="cl-actions">
  <button type="button" class="cl-btn cl-primary" data-cl="go-all">${fl.length?"Fix all &amp; go":host==="modal"?"🔒 Lock cast &amp; make the movie":"🔒 Lock cast"}</button>
  ${fl.length?`<button type="button" class="cl-btn ghost" data-cl="go">Go with these choices</button>`:""}
  ${host==="modal"?`<button type="button" class="cl-btn ghost" data-cl="skip">Make it without the lock</button>`:""}
  <button type="button" class="cl-btn ghost" data-cl="cancel">Cancel</button></div>
 ${CL.cd&&CL.cd.host===host?cdHTML():""}`;}
function cdHTML(){const c=CL.cd;return`<div class="cl-cd${c.paused?" paused":""}" role="timer" aria-label="Automatic start">
  <span class="cl-cd-t">${c.paused?"Paused: nothing starts until you choose.":`Starting with the suggested fixes in <b>${c.left}</b> s`}</span>
  <button type="button" class="cl-btn ghost cl-small" data-cl="cd-pause">${c.paused?"Resume":"Pause"}</button>
  <button type="button" class="cl-btn ghost cl-small cl-x" data-cl="cd-x" aria-label="Stop the automatic start">✕</button>
  <div class="cl-cdbar" aria-hidden="true"><i style="transform:scaleX(${(c.left/20).toFixed(3)})"></i></div></div>`;}
function startCountdown(host){stopCountdown();CL.cd={host,left:20,paused:false,t:null};
 const step=()=>{const c=CL.cd;if(!c||c.host!==host)return;
  if(!c.paused){c.left--;if(c.left<=0){CL.cd=null;fire(host,"go");return;}}
  paintCountdown();c.t=setTimeout(step,1000);};
 CL.cd.t=setTimeout(step,1000);}
function stopCountdown(){if(CL.cd)clearTimeout(CL.cd.t);CL.cd=null;}
function paintCountdown(){const box=CL.cd&&hostEl(CL.cd.host);const el=box&&box.querySelector(".cl-cd");if(!el)return;
 el.querySelector(".cl-cd-t").innerHTML=CL.cd.paused?"Paused: nothing starts until you choose.":`Starting with the suggested fixes in <b>${CL.cd.left}</b> s`;
 el.classList.toggle("paused",CL.cd.paused);el.querySelector('[data-cl="cd-pause"]').textContent=CL.cd.paused?"Resume":"Pause";
 el.querySelector(".cl-cdbar i").style.transform=`scaleX(${(CL.cd.left/20).toFixed(3)})`;}
const hostEl=h=>h==="modal"?(CL.modal&&CL.modal.querySelector(".cl-mbody")):document.getElementById("fm_lock");

async function analyse(host){const why=blocker();if(why){CL.err=why;draw();return null;}
 CL.err="";CL.msg="";CL.mode="analysing";CL.analysis=null;CL.host=host;CL.abort=new AbortController();paint(host);
 let a;try{a=await prepare(CL.abort.signal);}
 catch(e){CL.mode=null;CL.abort=null;if(e.name==="AbortError")return null;CL.err="Could not plan the looks: "+e.message;
  if(host==="modal")closeModal();draw();return null;}
 CL.abort=null;a.dec={};(a.flags||[]).forEach(f=>a.dec[f.id]=!!f.default);a.full=!!(L()&&L().fullViews);
 CL.analysis=a;CL.mode="review";if(a.flags&&a.flags.length)startCountdown(host);paint(host);readDescs(a.plan);return a;}
async function startLock(a,decisions,pro,then){stopCountdown();CL.busy=true;
 const body={plan:a.plan,cast:castBody(),stack:F().stack||null,full_views:!!a.full,decisions,idea:idea(),beats:beatsBody(),
  previous:a.prev?a.prev.id:null,title:"Cast lock"+(F().title?": "+F().title:"")};
 if(pro&&then)body.then={...then,idea:idea(),lock_cast:castBody()};   // the server starts the movie itself when the lock finishes (idea + cast: its staleness check)
 let res;try{res=await jpost("/api/film/lock/run",body);
  if(!res.data.ok&&a.bare){res=await jpost("/api/film/lock/run",{...body,plan:a.bare});if(res.data.ok)CL.msg="Your state swaps did not fit the new lock, so the plan's own looks are used.";}}
 catch(e){res={status:0,data:{ok:false,error:"lost connection ("+e.message+")"}};}
 CL.busy=false;CL.mode=null;CL.analysis=null;
 if(!res.data.ok){CL.err="Could not start the cast lock: "+(res.data.error||res.data.detail||"refused");draw();return false;}
 const run=res.data.run||{};
 F().lock={id:run.id,status:run.status,rec:res.data.lock||null,recBlind:!!res.data.prompts_hidden,run:null,stale:false,changed:null,reanalyse:false,swaps:{},
  fullViews:!!a.full,est:res.data.estimate||null,cast:Array.isArray(run.cast)?run.cast.slice():castBody().map(c=>c.file),castLen:castBody().length,pro:!!pro,thenN:then?then.beats.length:0,thenRun:null,thenSeen:null,thenSkipped:null,thenPending:!!(pro&&then)};
 absorb({run});CL.lastSig=sig();CL.sawActive=ACTIVE.has(run.status);save();
 say(pro?"Cast lock started: the movie follows on the server when it finishes.":res.data.ahead?"Cast lock queued behind another film run.":"Cast lock started on the server.");
 draw();redrawChips();attach();
 // "lock, then film" (pressed with the Film page in view): the build-up plays once, now; the slots fill as each look locks
 // and the film's stages follow in the same screen (show.js follows the lock run's then_run). A plain lock opens built.
 const a2=A();openShow(run.id,pro&&then&&a2&&a2.showFrom?a2.showFrom():{});return true;}
async function fire(host,act){const a=CL.analysis;if(!a||CL.busy)return;
 if(act==="go-all")(a.flags||[]).forEach(f=>a.dec[f.id]=true);
 const pro=host==="modal";let then=null;
 if(pro){const f=A();then=f&&f.chainBody?await f.chainBody():null;
  if(!then){if(!(f&&f.chainBody))say("Could not prepare the movie: lock the cast, then press Make the movie again.");return;}   // chainBody already said why
  if(CL.analysis!==a)return;closeModal();}
 startLock(a,{...a.dec},pro,then);}

// ---- the Pro "Make the movie" flow ----------------------------------------------------------------------------------
async function startMovie(){const a=A();if(!a||!a.startRun)return;await a.startRun("all",true,false);}   // startRun opens the show (with its build-up)
async function makeMovie(){if(!state.shots.length)return alert("write or add some beats first");
 if(!castBody().length)return startMovie();             // no cast: nothing to lock
 let lk=L();
 if(lk&&ACTIVE.has(lk.status)){const f=A(),then=f&&f.chainBody?await f.chainBody():null;if(!then)return;
  let r;try{r=await jpost("/api/film/lock/"+enc(lk.id)+"/then",{then:{...then,idea:idea(),lock_cast:castBody()}});}catch(e){r={data:{ok:false,error:"lost connection"}};}
  if(!r.data.ok){CL.err="The movie could not be queued behind the lock: "+(r.data.error||r.data.detail||"refused");draw();return;}
  lk.pro=true;lk.thenN=then.beats.length;absorb(r.data);CL.err="";save();draw();
  // lock-then-film pressed here with the page in view: the show opens on the lock run with its build-up (once, now);
  // the slots fill as each look locks and the show follows the film (then_run) in the same screen
  const f2=A();openShow(lk.id,f2&&f2.showFrom?f2.showFrom():{});
  return say("The movie starts on the server as soon as the cast lock finishes: you can close this page.");}
 if(lk&&lk.status==="done"){await checkNow();lk=L();if(lk&&lk.status==="done"&&!lk.stale)return startMovie();}
 openModal();analyse("modal");}                         // missing, stale or stopped: ask once, with the estimate

// ---- modal (the one question of the Pro flow) ----------------------------------------------------------------------------
function openModal(){closeModal();const ov=document.createElement("div");ov.className="cl-ov";
 const lk=L(),stale=lk&&lk.status==="done"&&lk.stale;
 ov.innerHTML=`<div class="cl-dlg" role="dialog" aria-modal="true" aria-labelledby="cl_mt">
  <h3 id="cl_mt">Lock the cast first? <span class="cl-rec">Recommended</span></h3>
  <p class="cl-lede">${stale?"The cast lock is out of date for this film.":"This film has a cast but no cast lock yet."} Locking gives every person one look per outfit and body state, so each beat shows the right one. It runs on the server with the movie, so you can close the page.</p>
  <div class="cl-mbody"></div></div>`;
 CL.modal=ov;CL.modalReturn=document.activeElement;document.body.append(ov);
 ov.addEventListener("click",e=>{if(e.target===ov)return modalCancel();onAct(e,"modal");});
 ov.addEventListener("change",e=>onChange(e,"modal"));
 ov.addEventListener("keydown",e=>{if(e.key==="Escape"){e.preventDefault();e.stopPropagation();return modalCancel();}
  if(e.key==="Tab"){const f=[...ov.querySelectorAll("button:not([disabled]),input:not([disabled])")];if(!f.length)return;
   const i=f.indexOf(document.activeElement);if(e.shiftKey&&i<=0){e.preventDefault();f[f.length-1].focus();}else if(!e.shiftKey&&i===f.length-1){e.preventDefault();f[0].focus();}}});
 requestAnimationFrame(()=>ov.classList.add("on"));}
function closeModal(){if(!CL.modal)return;if(CL.cd&&CL.cd.host==="modal")stopCountdown();CL.modal.remove();CL.modal=null;
 const r=CL.modalReturn;CL.modalReturn=null;if(r&&r.focus&&document.contains(r))r.focus();}
function modalCancel(){if(CL.abort)CL.abort.abort();CL.abort=null;CL.mode=null;CL.analysis=null;closeModal();draw();}

// ---- drawing --------------------------------------------------------------------------------------------------------------
function paint(host){if(host==="modal"){const b=hostEl("modal");if(!b)return;
  b.innerHTML=CL.mode==="analysing"?analysingHTML(true):CL.mode==="review"&&CL.analysis?reviewHTML(CL.analysis,"modal"):"";
  const f=b.querySelector('[data-cl="go-all"]')||b.querySelector('[data-cl="cancel"]');if(f)f.focus();return;}
 draw();}
function analysingHTML(modal){return`<div class="cl-busy" role="status"><span class="cl-spin" aria-hidden="true"></span>
  <span>Reading the story and the cast pictures to plan the looks… (about 30 s)</span></div>
  <div class="cl-shim" aria-hidden="true"><i></i></div>
  <div class="cl-actions">${modal?`<button type="button" class="cl-btn ghost" data-cl="skip">Make it without the lock</button>`:""}<button type="button" class="cl-btn ghost" data-cl="cancel">Cancel</button></div>`;}
function img(f,alt,cls){if(!f)return`<span class="cl-ph ${cls||""}" aria-hidden="true"></span>`;const src=thumb(f),on=CL.seen.has(src);
 return`<img class="cl-dev ${on?"on":""} ${cls||""}" src="${esc(src)}" alt="${esc(alt)}" loading="lazy" data-src="${esc(src)}">`;}
const see=()=>!!window.OMTPriv&&(OMTPriv.unlocked||!OMTPriv.hiding);
const descOf=s=>String((s&&s.desc)||(s&&s.desc_ref&&typeof FM_TEXT!=="undefined"&&FM_TEXT.get(s.desc_ref))||"");
function readDescs(plan){if(!see()||!window.fmReadRefs)return;const refs=[];(plan&&plan.characters||[]).forEach(c=>(c.states||[]).forEach(s=>{if(s.desc_ref)refs.push(s.desc_ref);}));
 if(refs.length)fmReadRefs(refs).then(got=>{if(got){CL.lastHtml="";draw();if(CL.modal&&CL.mode==="review"&&CL.analysis)paint("modal");}});}
function descsHTML(plan){if(!(OMTPriv.unlocked||!OMTPriv.hiding))return"";const rows=[];(plan&&plan.characters||[]).forEach(c=>(c.states||[]).forEach(s=>{const d=descOf(s);if(d)rows.push(`${esc(c.name||"cast "+(c.cast_index+1))} · ${esc(s.label||s.id)}: ${esc(d)}`);}));
 return rows.length?`<ul class="cl-looks hint">${rows.map(r=>`<li>${r}</li>`).join("")}</ul>`:"";}
function people(rec){return(rec&&rec.characters||[]).filter(c=>(c.states||[]).length);}
function mainState(c){return(c.states||[]).slice().sort((a,b)=>(b.beats||[]).length-(a.beats||[]).length)[0];}
function staleWhy(ch){if(!ch)return"";const w=[];if(ch.idea)w.push("the idea");if(ch.cast&&ch.cast.length)w.push("cast picture "+ch.cast.map(i=>i+1).join(", "));
 if(ch.beat_count)w.push("the number of beats");else if(ch.beats&&ch.beats.length)w.push(ranges(ch.beats));return w.length?"Changed: "+w.join(", ")+".":"";}
function emptyHTML(){const why=blocker();
 return`<div class="cl-head"><h2>Cast lock</h2></div>
 <p class="cl-lede">One click reads the story, makes a look for every outfit and body state each person needs, and gives every beat the right one.</p>
 <div class="cl-actions"><button type="button" class="cl-btn cl-primary cl-big" data-cl="lock" ${why?"disabled aria-describedby=\"cl_why\"":""}>🔒 Lock cast</button>
 ${why?`<span class="hint" id="cl_why">${esc(why)}</span>`:""}</div>`;}
function runningHTML(lk){const r=lk.run||{},q=lk.status==="queued",p=r.renders_total?r.renders_done/r.renders_total:0;
 const phase=String(r.phase||"").replace(/^Cast lock:\s*/,"");
 return`<div class="cl-head"><h2>🔒 Locking the cast</h2><span class="cl-count">${r.looks_done||0}/${r.looks_total||0} looks</span></div>
 <div class="hint" role="status">${q?"Queued behind another film run…":esc(phase||"working…")}${r.renders_total?` · ${r.renders_done}/${r.renders_total} renders`:""}</div>
 <div class="cl-bar${q?" ind":""}" aria-hidden="true"><i style="transform:scaleX(${p.toFixed(3)})"></i></div>
 <div class="hint"><b>Running on the server: you can close this page.</b>${(lk.pro||lk.thenPending)?" Then the movie starts on its own, on the server.":""}</div>
 ${CL.offline?`<div class="hint">Can't reach the server, retrying… (the lock keeps going)</div>`:""}
 ${peopleHTML(lk,false)}
 <div class="cl-actions"><button type="button" class="cl-btn ghost" data-cl="cancel-run">✋ Cancel</button></div>`;}
function peopleHTML(lk,full){const rec=lk.rec,caps=CL.caps||{};
 return`<div class="cl-people">${people(rec).map(c=>`<div class="cl-person"><div class="cl-pname">${esc(c.name||"cast "+(c.cast_index+1))}</div>
  <div class="cl-states">${(c.states||[]).map(s=>`<div class="cl-state">${img(mainFile(s),(c.name||"")+", "+(s.label||s.id),"cl-sthumb")}
   <div class="cl-stxt"><b>${esc(s.label||s.id)}</b><span class="hint">${esc(ranges(s.beats)||"not used")}${s.kind==="patch"?" · patch":""}</span>${(OMTPriv.unlocked||!OMTPriv.hiding)&&descOf(s)?`<span class="hint cl-desc">${esc(descOf(s))}</span>`:""}</div>
   ${full&&caps.regen&&lk.status==="done"?`<button type="button" class="cl-btn ghost cl-icon" data-cl="regen" data-ci="${+c.cast_index}" data-st="${esc(s.id)}" aria-label="Regenerate ${esc(s.label||s.id)}">↻</button>`:""}</div>`).join("")}</div></div>`).join("")}</div>`;}
function lockedHTML(lk){const ps=people(lk.rec),n=ps.reduce((a,c)=>a+(c.states||[]).length,0);
 const fv=!!lk.fullViews,had=!!(lk.run&&lk.run.full_views);
 return`<button type="button" class="cl-sum" data-cl="toggle" aria-expanded="${CL.expanded}" aria-controls="cl_detail">
  <span class="cl-sum-t">🔒 Cast locked · ${plural(ps.length,"person","people")} · ${plural(n,"look")}</span>
  <span class="cl-thumbs">${ps.map(c=>img(mainFile(mainState(c)),c.name||"","cl-mini")).join("")}</span><span class="cl-chev" aria-hidden="true">▾</span></button>
 ${lk.stale?`<div class="cl-stale" role="status"><span><b>Cast changed — </b>re-lock redoes only what changed. <span class="hint">${esc(staleWhy(lk.changed))}</span></span>
  <button type="button" class="cl-btn cl-primary cl-small" data-cl="relock">Re-lock</button></div>`:""}
 <div id="cl_detail" class="cl-detail" ${CL.expanded?"":"hidden"}>${peopleHTML(lk,true)}
  <label class="cl-toggle"><input type="checkbox" data-cl-full ${fv?"checked":""}> Full 4-angle turnarounds (adds a side view)</label>
  ${fv!==had?`<div class="hint">${fv?"Re-lock to add the side views.":"Turning this off keeps the side views already made."} <button type="button" class="cl-btn ghost cl-small" data-cl="relock">Re-lock</button></div>`:""}
  <div class="cl-actions"><button type="button" class="cl-btn ghost cl-small" data-cl="forget">Forget this lock</button></div></div>`;}
function stoppedHTML(lk){const r=lk.run||{};
 return`<div class="cl-head"><h2>Cast lock ${lk.status==="cancelled"?"cancelled":"stopped"}</h2><span class="cl-count">${r.looks_done||0}/${r.looks_total||0} looks</span></div>
 ${lk.status==="error"?`<div class="cl-warn">${esc(r.error||"a look failed")}</div>`:`<p class="cl-lede">The looks it finished are kept and reused.</p>`}
 ${peopleHTML(lk,false)}
 <div class="cl-actions">${lk.status==="error"?`<button type="button" class="cl-btn cl-primary" data-cl="retry">↻ Retry the failed looks</button>`:""}
  <button type="button" class="cl-btn ${lk.status==="error"?"ghost":"cl-primary"}" data-cl="lock">🔒 Lock again</button>
  <button type="button" class="cl-btn ghost cl-small" data-cl="forget">Forget</button></div>`;}
function draw(){const box=document.getElementById("fm_lock");if(!box)return;const lk=L();let h;if(lk&&lk.rec)readDescs(lk.rec);
 if(CL.mode==="analysing"&&CL.host!=="modal")h=`<div class="cl-head"><h2>Cast lock</h2></div>`+analysingHTML(false);
 else if(CL.mode==="review"&&CL.analysis&&CL.host!=="modal")h=`<div class="cl-head"><h2>Cast lock</h2></div>`+reviewHTML(CL.analysis,"card");
 else if(lk&&ACTIVE.has(lk.status))h=runningHTML(lk);
 else if(lk&&lk.status==="done")h=lockedHTML(lk);
 else if(lk&&lk.rec)h=stoppedHTML(lk);
 else h=emptyHTML();
 h+=(CL.err?`<div class="cl-warn" role="alert">${esc(CL.err)}</div>`:"")+(CL.msg?`<div class="hint cl-msg" role="status">${esc(CL.msg)}</div>`:"");
 box.classList.toggle("cl-locked",!!(lk&&lk.status==="done"&&!CL.mode));box.classList.toggle("cl-isstale",!!(lk&&lk.stale));
 if(h===CL.lastHtml&&box.firstChild)return;CL.lastHtml=h;
 const fa=document.activeElement&&box.contains(document.activeElement)?document.activeElement.getAttribute("data-cl"):null;
 box.innerHTML=h;develop(box);
 if(fa){const el=box.querySelector(`[data-cl="${fa}"]`);if(el)el.focus();}}
function develop(root){root.querySelectorAll("img.cl-dev:not(.on)").forEach(im=>{const ok=()=>{CL.seen.add(im.dataset.src);im.classList.add("on");};
 if(im.complete&&im.naturalWidth)ok();else{im.addEventListener("load",ok,{once:true});im.addEventListener("error",()=>im.classList.add("on","cl-bad"),{once:true});}});}

// ---- events -------------------------------------------------------------------------------------------------------------
async function onAct(e,host){const b=e.target.closest("[data-cl]");if(!b||b.disabled)return;const act=b.dataset.cl;const lk=L();
 switch(act){
  case"lock":return analyse("card");
  case"cancel":if(CL.abort)CL.abort.abort();CL.abort=null;stopCountdown();CL.mode=null;CL.analysis=null;if(host==="modal")closeModal();return draw();
  case"go":case"go-all":return fire(host,act);
  case"skip":if(CL.abort)CL.abort.abort();CL.abort=null;stopCountdown();CL.mode=null;CL.analysis=null;closeModal();draw();return startMovie();
  case"cd-pause":if(CL.cd){CL.cd.paused=!CL.cd.paused;paintCountdown();}return;
  case"cd-x":{stopCountdown();const el=b.closest(".cl-cd");if(el)el.remove();return;}
  case"toggle":CL.expanded=!CL.expanded;return draw();
  case"relock":return analyse("card");
  case"forget":if(!confirm("Forget this cast lock? Its looks stay in the library; beats go back to the plain cast pictures."))return;
   F().lock=null;save();CL.msg="";draw();redrawChips();return;
  case"cancel-run":b.disabled=true;b.textContent="cancelling…";
   try{const r=await jpost("/api/film/runs/"+enc(lk.id)+"/cancel",{});if(!r.data.ok)b.textContent=r.data.error||"could not cancel";}catch(x){b.textContent="could not cancel";}
   CL.sawActive=true;return attach();
  case"retry":b.disabled=true;
   try{const r=await jpost("/api/film/runs/"+enc(lk.id)+"/retry",{});if(!r.data.ok){CL.err="Retry: "+(r.data.error||"refused");return draw();}
    CL.err="";absorb({run:r.data.run});CL.sawActive=true;save();draw();attach();}catch(x){CL.err="Retry: lost connection";draw();}return;
  case"regen":{const ci=+b.dataset.ci,st=b.dataset.st;b.disabled=true;   // shown only when the backend has the route
   try{const r=await jpost("/api/film/lock/"+enc(lk.id)+"/regen",{cast_index:ci,state:st});if(!r.data.ok){CL.err="Regenerate: "+(r.data.error||"refused");return draw();}
    if(r.data.run)absorb({run:r.data.run});lk.status=(r.data.run&&r.data.run.status)||"queued";CL.sawActive=true;save();draw();attach();}catch(x){CL.err="Regenerate: lost connection";draw();}return;}}}
function onChange(e,host){const t=e.target;
 if(t.matches("[data-flag]")&&CL.analysis){CL.analysis.dec[t.dataset.flag]=t.checked;if(CL.cd){CL.cd.paused=true;}
  const keep=CL.cd;const box=hostEl(host);if(box){box.innerHTML=reviewHTML(CL.analysis,host);CL.cd=keep;const el=box.querySelector(`[data-flag="${t.dataset.flag}"]`);if(el)el.focus();}return;}
 if(t.matches("[data-cl-full]")){const lk=L();if(CL.analysis&&CL.mode==="review"){CL.analysis.full=t.checked;if(lk){lk.fullViews=t.checked;save();}
   if(CL.cd)CL.cd.paused=true;const box=hostEl(host);if(box){box.innerHTML=reviewHTML(CL.analysis,host);const el=box.querySelector("[data-cl-full]");if(el)el.focus();}return;}
  if(lk){lk.fullViews=t.checked;save();draw();const el=document.querySelector("#fm_lock [data-cl-full]");if(el)el.focus();}}}

// ---- beat state chips (and the adjustment entries, shown only when the backend has the routes) -------------------------
function effUses(lk,i){const sw=lk.swaps&&lk.swaps[i];if(sw)return sw;const b=(lk.rec.beats||[]).find(x=>x.beat===i);return(b&&b.uses)||[];}
function charOf(lk,ci){return(lk.rec.characters||[]).find(c=>c.cast_index===ci)||null;}
let SHOTS=null;
function redrawChips(){if(SHOTS&&document.contains(SHOTS))shots(SHOTS);}
function shots(el){SHOTS=el;scheduleCheck();draw();   // the card's "write beats first" note follows the beats (Create adds them without an input event)

 el.querySelectorAll(".cl-bchips").forEach(x=>x.remove());const lk=L();
 if(!lk||lk.status!=="done"||!lk.rec||(lk.rec.beats||[]).length!==state.shots.length)return;
 const locked=!!F().activeRunId,caps=CL.caps||{},after=!!(F().runSeen&&F().runSeen.id);
 [...el.children].forEach((sh,i)=>{if(!sh.classList.contains("shot"))return;const uses=effUses(lk,i);
  const sw=!!(lk.swaps&&lk.swaps[i]);const wrap=document.createElement("div");wrap.className="cl-bchips"+(lk.stale?" cl-dim":"");
  wrap.setAttribute("role","group");wrap.setAttribute("aria-label",`Looks used in beat ${i+1}`);
  wrap.innerHTML=`<span class="cl-blab">${lk.stale?"Looks (out of date)":"Looks"}</span>`+uses.map((u,k)=>{const c=charOf(lk,u.cast_index)||{};
    const s=(c.states||[]).find(x=>x.id===u.state)||{};const others=(c.states||[]).length>1;
    return`<button type="button" class="cl-chip" data-k="${k}" ${locked||!others?"disabled":""} aria-haspopup="menu" aria-expanded="false"
     title="${locked?"locked while the film runs on the server":others?"tap to swap this look":"this person has one look"}">${img(mainFile(s),"","cl-cthumb")}
     <span>${esc(c.name||"cast "+((u.cast_index|0)+1))} · ${esc(s.label||u.state)}</span>${others&&!locked?`<span class="cl-chev" aria-hidden="true">▾</span>`:""}</button>`;}).join("")
   +(sw?`<span class="hint cl-swapped">swapped (saved on this device)</span>`:"")
   +(caps.adjust&&after&&state.shots[i]&&state.shots[i].image?`<button type="button" class="cl-chip cl-more" aria-haspopup="menu" aria-expanded="false" aria-label="Beat ${i+1} adjustments" ${locked?"disabled":""}>⋯</button>`:"");
  const h=sh.querySelector("h3");if(h)h.after(wrap);else sh.prepend(wrap);develop(wrap);
  wrap.querySelectorAll(".cl-chip[data-k]").forEach(b=>b.onclick=()=>swapMenu(wrap,b,i,+b.dataset.k));
  const m=wrap.querySelector(".cl-more");if(m)m.onclick=()=>adjustMenu(wrap,m,i);});}
function closeMenus(){document.querySelectorAll(".cl-menu").forEach(m=>m.remove());document.querySelectorAll('.cl-chip[aria-expanded="true"]').forEach(b=>b.setAttribute("aria-expanded","false"));
 document.removeEventListener("pointerdown",outside,true);document.removeEventListener("keydown",menuKey,true);}
function outside(e){if(!e.target.closest(".cl-menu")&&!e.target.closest(".cl-chip"))closeMenus();}
function menuKey(e){const m=document.querySelector(".cl-menu");if(!m)return;
 if(e.key==="Escape"){e.preventDefault();e.stopPropagation();const o=m.__owner;closeMenus();if(o)o.focus();return;}
 if(e.key==="ArrowDown"||e.key==="ArrowUp"){const it=[...m.querySelectorAll("[role=menuitem]")];if(!it.length)return;e.preventDefault();
  const i=it.indexOf(document.activeElement);it[(i+(e.key==="ArrowDown"?1:-1)+it.length)%it.length].focus();}}
function openMenu(wrap,btn,html){const was=btn.getAttribute("aria-expanded")==="true";closeMenus();if(was)return null;
 const m=document.createElement("div");m.className="cl-menu";m.setAttribute("role","menu");m.innerHTML=html;m.__owner=btn;
 wrap.append(m);btn.setAttribute("aria-expanded","true");
 setTimeout(()=>{document.addEventListener("pointerdown",outside,true);document.addEventListener("keydown",menuKey,true);},0);
 const f=m.querySelector("[role=menuitem]");if(f)f.focus();return m;}
function swapMenu(wrap,btn,i,k){const lk=L();if(!lk)return;const uses=effUses(lk,i),u=uses[k];if(!u)return;const c=charOf(lk,u.cast_index);if(!c)return;
 const orig=((lk.rec.beats||[]).find(x=>x.beat===i)||{}).uses||[];const o=orig.find(x=>x.cast_index===u.cast_index);
 const m=openMenu(wrap,btn,`<div class="cl-mhead">${esc(c.name||"")} in beat ${i+1}: pick a look</div>`+(c.states||[]).map(s=>`<button type="button" role="menuitem" class="cl-mi${s.id===u.state?" cur":""}" data-st="${esc(s.id)}" ${s.id===u.state?'aria-current="true"':""}>
   ${img(mainFile(s),"","cl-cthumb")}<span>${esc(s.label||s.id)}${o&&o.state===s.id?' <em class="hint">(the plan\'s choice)</em>':""}</span></button>`).join("")
   +`<div class="hint cl-mfoot">Saved on this device and used by the next run.</div>`);
 if(!m)return;develop(m);
 m.querySelectorAll("[data-st]").forEach(b=>b.onclick=()=>{const st=b.dataset.st;const next=uses.map((x,j)=>j===k?{cast_index:x.cast_index,state:st}:{...x});
  lk.swaps=lk.swaps||{};const same=orig.length===next.length&&next.every(x=>orig.some(y=>y.cast_index===x.cast_index&&y.state===x.state));
  if(same)delete lk.swaps[i];else lk.swaps[i]=next;save();closeMenus();shots(SHOTS);
  const nb=SHOTS&&SHOTS.children[i]&&SHOTS.children[i].querySelector(`.cl-chip[data-k="${k}"]`);if(nb)nb.focus();});}
function adjustMenu(wrap,btn,i){const rid=F().runSeen&&F().runSeen.id;if(!rid)return;
 const m=openMenu(wrap,btn,`<button type="button" role="menuitem" class="cl-mi" data-adj="patch">Patch this beat</button><button type="button" role="menuitem" class="cl-mi" data-adj="adjust">Adjust</button>`);
 if(!m)return;m.querySelectorAll("[data-adj]").forEach(b=>b.onclick=async()=>{closeMenus();
  try{const r=await jpost("/api/film/runs/"+enc(rid)+"/adjust",{beat:i,action:b.dataset.adj});say(r.data.ok?`beat ${i+1}: adjustment started`:"adjust: "+(r.data.error||"refused"));}
  catch(x){say("adjust: lost connection");}});}

// ---- film-run hook: a fresh, finished lock goes with every film run (its id, or the record when beats were swapped) ------
function runExtra(){const lk=L();if(!lk||lk.status!=="done"||lk.stale||!lk.rec||(lk.rec.beats||[]).length!==state.shots.length)return{};
 if(!lk.swaps||!Object.keys(lk.swaps).length)return{lock:lk.id};
 const rec=JSON.parse(JSON.stringify(lk.rec));(rec.beats||[]).forEach(b=>{if(lk.swaps[b.beat])b.uses=lk.swaps[b.beat];});return{lock:rec,lock_id:lk.id};}   // lock_id: the server reads its split flags

// ---- mounting: called by render.film each time the Film page is drawn -----------------------------------------------------
async function discover(){const files=castBody().map(c=>c.file);if(!files.length||!castReady())return;const same=r=>JSON.stringify(r.cast||[])===JSON.stringify(files);
 let runs=[];try{const r=await jfetch("/api/film/runs");runs=(r.data.runs||[]).filter(x=>x.kind==="lock"&&same(x));}catch(e){return;}
 if(L()||!runs.length)return;
 const act=runs.find(x=>ACTIVE.has(x.status));   // a lock started on another device (or before a reload) for this cast
 const pick=act||runs.find(x=>x.status==="done"&&x.lock&&(x.lock.beats||[]).length===state.shots.length);
 if(!pick)return;
 F().lock={id:pick.id,status:pick.status,rec:pick.lock||null,recBlind:!!pick.prompts_hidden,stale:false,swaps:{},fullViews:!!pick.full_views,cast:files.slice(),castLen:files.length,adopted:true};
 absorb({run:pick});
 if(!act){const lk=await checkNow();if(!lk||lk.stale){if(L()&&L().adopted)F().lock=null;save();CL.lastHtml="";draw();redrawChips();return;}}   // not this film's lock
 save();draw();redrawChips();if(act)attach();}
function mount(){const box=document.getElementById("fm_lock");if(!box)return;CL.lastHtml="";CL.err="";
 if(CL.mode==="analysing"&&CL.abort){CL.abort.abort();CL.abort=null;}CL.mode=CL.mode==="review"&&CL.host==="card"?"review":null;
 if(!box.__cl){box.__cl=true;box.addEventListener("click",e=>onAct(e,"card"));box.addEventListener("change",e=>onChange(e,"card"));}
 const v=document.getElementById("view-film");
 if(v&&!v.__cl){v.__cl=true;
  v.addEventListener("input",e=>{if(!e.target.closest("#fm_lock"))scheduleCheck();});
  v.addEventListener("change",e=>{if(!e.target.closest("#fm_lock"))scheduleCheck();});
  v.addEventListener("click",e=>{if(e.target.closest("#fm_cast")){scheduleCheck();setTimeout(()=>{if(!L()||L().status!=="done")draw();},1600);}});}
 draw();caps().then(()=>{draw();redrawChips();});
 const lk=L();if(lk){CL.sawActive=ACTIVE.has(lk.status);attach();}else discover();}
addEventListener("omt:priv",()=>{if(onFilm()){CL.lastHtml="";draw();if(CL.modal&&CL.mode==="review"&&CL.analysis)paint("modal");}});   // unlock / lock: looks' descriptions show or go
document.addEventListener("visibilitychange",()=>{const lk=L();if(!document.hidden&&lk&&ACTIVE.has(lk.status)&&!CL.poll&&onFilm())attach();});

window.castLock={mount,shots,runExtra,makeMovie,checkNow,_cl:CL};

// ---- the show ---------------------------------------------------------------------------------------------------------------
// The Production view and its placeholder hook are retired (Task 12): runs open in the show. opts: {from, cast} play the
// build-up, {follow:true} only follows when the show is already up.
function openShow(runId,opts){if(!runId||!window.OMTShow)return false;return OMTShow.open({mode:"film",runId,...(opts||{})});}
// the Film page may already be on screen when this script arrives (it loads after app.js)
if(document.getElementById("fm_lock"))mount();
})();
