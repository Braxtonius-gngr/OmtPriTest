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
  msg:"",err:"",offline:false,sawActive:false,seen:new Set(),lastHtml:"",modal:null,busy:false};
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
const cap=t=>t?t[0].toUpperCase()+t.slice(1):"";
const plural=(n,w,p)=>`${n} ${n===1?w:(p||w+"s")}`;
const say=(t,bad)=>{const a=A();if(a&&a.say)a.say(t,bad);};
function ranges(list){const xs=[...new Set((list||[]).filter(n=>Number.isInteger(n)))].sort((a,b)=>a-b).map(n=>n+1);if(!xs.length)return"";
 const out=[];let s=xs[0],p=xs[0];for(const x of xs.slice(1)){if(x===p+1){p=x;continue;}out.push(s===p?`${s}`:`${s}–${p}`);s=p=x;}
 out.push(s===p?`${s}`:`${s}–${p}`);return(xs.length===1?"beat ":"beats ")+out.join(", ");}

// ---- server calls ----------------------------------------------------------------------------------------------------
async function jfetch(u,opt){const r=await fetch(u,{cache:"no-store",...(opt||{})});let d=null;try{d=await r.json();}catch(e){d=null;}return{status:r.status,data:d||{}};}
const jpost=(u,b,signal)=>jfetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b),signal});
// optional backend routes, detected from FastAPI's /openapi.json (proposed names; none exist yet: they stay hidden)
async function caps(){if(CL.caps)return CL.caps;let p=[];
 try{const r=await fetch("/openapi.json");if(r.ok)p=Object.keys((await r.json()).paths||{});}catch(e){}
 CL.caps={regen:p.includes("/api/film/lock/{rid}/regen"),uses:p.includes("/api/film/lock/{rid}/uses")};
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
 if(res.status===404){F().lock=null;save();CL.msg="The cast lock is gone from the server, or its stack is hidden. Lock the cast again.";draw();redrawChips();return null;}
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
  if(res.status===404){F().lock=null;save();CL.msg="The cast lock is gone from the server, or its stack is hidden. Lock the cast again.";draw();redrawChips();return;}
  if(!res.data.ok){CL.poll=setTimeout(tick,4000);return;}
  absorb(res.data);save();
  if(ACTIVE.has(lk.status)){CL.sawActive=true;draw();say(lockLine(lk));CL.poll=setTimeout(tick,2000);return;}
  if(lk.status==="done"&&lk.thenPending&&(CL.thenWait=(CL.thenWait||0)+1)<=20){draw();CL.poll=setTimeout(tick,1000);return;}   // done: the server is starting the movie
  CL.thenWait=0;
  if(CL.sawActive||lk.pro||(lk.thenRun&&lk.thenSeen!==lk.thenRun)){CL.sawActive=false;await lockEnded();}else{draw();await checkNow();}
  redrawChips();};
 tick();}
const lockLine=lk=>(lk.status==="queued"?"The cast lock waits for the film ahead of it.":`Locking the cast${lk.run&&lk.run.looks_total?`, ${lk.run.looks_done} of ${plural(lk.run.looks_total,"look")}`:""}.`)+(lk.pro||lk.thenPending?" The movie starts by itself afterwards.":"");
async function lockEnded(){const lk=L();if(!lk)return;
 if(lk.status==="done"){CL.expanded=false;await checkNow();
  if(lk.thenRun&&lk.thenSeen!==lk.thenRun){lk.thenSeen=lk.thenRun;lk.pro=false;save();draw();   // the server started the movie: follow it
   say(lk.stale?"The movie is made with the beats as they were when you started it. For your later changes, make it again afterwards.":"");
   const a=A();if(a&&a.followRun)a.followRun(lk.thenRun,lk.thenN);openShow(lk.thenRun,{follow:true,lockRun:lk.id});return;}   // the show already followed it: never pops a minimised show back up
  if(lk.pro){lk.pro=false;save();draw();const sk=lk.thenSkipped||"";   // a stale chain already says to re-lock first
   say(/re-lock/i.test(sk)?sk+".":(sk||"The cast is locked, but the movie did not start")+". Press Make the movie to start it.",true);return;}
  say("");UI.toast("The cast is locked: every beat now has its own looks.");}
 else{const was=lk.pro;lk.pro=false;save();
  if(was)say((lk.thenSkipped||`The movie did not start: the cast lock ${lk.status==="cancelled"?"was cancelled":"stopped"}`)+". Try the lock again under Cast and the movie follows, or press Make the movie to go without it.",true);
  else say("");}
 draw();}

// ---- analyse -> estimate + review window -> lock run -------------------------------------------------------------------
function blocker(){if(!castBody().length)return"Add someone to the cast first.";if(!state.shots.length)return"Write the beats first.";return"";}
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
const clean=UI.plain,minutes=n=>plural(n,"minute"),estText=e=>`${plural(e.r,"picture")} to make, about ${minutes(e.min)}`;
const ACT_NOTE={add_cast_picture:"only noted: add the picture yourself"};
const sw=(attr,on,name,note)=>`<label class="sw"><span>${name}${note?`<small>${note}</small>`:""}</span><input type="checkbox" ${attr}${on?" checked":""}></label>`;
const SIDES=["Draw every look from the side too","Slower, and safer when someone turns around"];

function reviewHTML(a,host){const dec=a.dec,full=!!a.full,e=estimate(a,dec,full),fl=a.flags||[],modal=host==="modal";
 return`<p class="cl-est"><b>${esc(e.r?estText(e):"Nothing new to make: every look is ready")}</b><small>${esc([plural(e.people,"person","people"),plural(e.looks,"look"),e.reused?`${e.reused} already made`:""].filter(Boolean).join(", "))}${a.reused?". Same plan as before":""}</small></p>
 ${a.note?`<p class="sub" role="note">${esc(clean(a.note))}</p>`:""}
 ${descsHTML(a.plan)}
 ${(a.prompts||[]).length?`<details class="fp"><summary>Exact prompts for these looks <span class="fp-n">${a.prompts.length}</span></summary>${a.prompts.map(p=>`<div class="fp-text"><b>${esc(p.name||"cast")}, ${esc(p.state)}${p.view==="patch"?"":", "+esc(p.view)}</b><br>${esc(p.prompt)}</div>`).join("")}</details>`:""}
 ${fl.length?`<h3>${plural(fl.length,"thing")} to check first</h3>${fl.map(f=>sw(`data-flag="${esc(f.id)}"`,dec[f.id],esc(f.reason),`${dec[f.id]?"Fix":"Suggested"}: ${esc(f.suggest&&f.suggest.label)}${ACT_NOTE[f.suggest&&f.suggest.action]?` (${esc(ACT_NOTE[f.suggest.action])})`:""}`)).join("")}`:""}
 ${sw("data-cl-full",full,...SIDES)}
 <div class="btns"><button type="button" class="${modal?"big":"chip"}" data-cl="go-all">${fl.length?"Fix all and start":modal?"Lock the cast, then make the movie":`${UI.ic("lock")}Lock the cast`}</button>
  ${fl.length?`<button type="button" class="chip" data-cl="go">Start with these choices</button>`:""}
  ${modal?`<button type="button" class="chip" data-cl="skip">Make it without the lock</button>`:`<button type="button" class="chip" data-cl="cancel">Cancel</button>`}</div>
 ${CL.cd&&CL.cd.host===host?cdHTML():""}`;}
const cdText=c=>c.paused?"Paused. Nothing starts until you choose.":`Starts with the suggested fixes in <b>${c.left}</b> s`;
function cdHTML(){const c=CL.cd;return`<div class="cl-cd" role="timer" aria-label="Automatic start"><span class="cl-cd-t">${cdText(c)}</span>
  <button type="button" class="txt" data-cl="cd-pause">${c.paused?"Resume":"Pause"}</button><button type="button" class="txt" data-cl="cd-x">Don\u2019t start by itself</button>
  <div class="bar" aria-hidden="true"><i style="transform:scaleX(${(c.left/20).toFixed(3)})"></i></div></div>`;}
function startCountdown(host){stopCountdown();CL.cd={host,left:20,paused:false,t:null};
 const step=()=>{const c=CL.cd;if(!c||c.host!==host)return;
  if(!c.paused){c.left--;if(c.left<=0){CL.cd=null;fire(host,"go");return;}}
  paintCountdown();c.t=setTimeout(step,1000);};
 CL.cd.t=setTimeout(step,1000);}
function stopCountdown(){if(CL.cd)clearTimeout(CL.cd.t);CL.cd=null;}
function paintCountdown(){const box=CL.cd&&hostEl(CL.cd.host);const el=box&&box.querySelector(".cl-cd");if(!el)return;
 el.querySelector(".cl-cd-t").innerHTML=cdText(CL.cd);el.querySelector('[data-cl="cd-pause"]').textContent=CL.cd.paused?"Resume":"Pause";
 el.querySelector(".bar i").style.transform=`scaleX(${(CL.cd.left/20).toFixed(3)})`;}
const hostEl=h=>h==="modal"?(CL.modal&&CL.modal.querySelector(".cl-mbody")):document.getElementById("fm_lock");

async function analyse(host){const why=blocker();if(why){CL.err=why;draw();return null;}
 CL.err="";CL.msg="";CL.mode="analysing";CL.analysis=null;CL.host=host;CL.abort=new AbortController();paint(host);
 let a;try{a=await prepare(CL.abort.signal);}
 catch(e){CL.mode=null;CL.abort=null;if(e.name==="AbortError")return null;CL.err="The looks could not be planned: "+clean(e.message);
  if(host==="modal")closeModal();draw();return null;}
 CL.abort=null;a.dec={};(a.flags||[]).forEach(f=>a.dec[f.id]=!!f.default);a.full=!!(L()&&L().fullViews);
 CL.analysis=a;CL.mode="review";if(a.flags&&a.flags.length)startCountdown(host);paint(host);readDescs(a.plan);return a;}
async function startLock(a,decisions,pro,then){stopCountdown();CL.busy=true;
 const body={plan:a.plan,cast:castBody(),stack:F().stack||null,full_views:!!a.full,decisions,idea:idea(),beats:beatsBody(),
  previous:a.prev?a.prev.id:null,title:"Cast lock"+(F().title?": "+F().title:"")};
 if(pro&&then)body.then={...then,idea:idea(),lock_cast:castBody()};   // the server starts the movie itself when the lock finishes (idea + cast: its staleness check)
 let res;try{res=await jpost("/api/film/lock/run",body);
  if(!res.data.ok&&a.bare){res=await jpost("/api/film/lock/run",{...body,plan:a.bare});if(res.data.ok)CL.msg="The looks you had swapped did not fit the new lock, so the plan\u2019s own looks are used.";}}
 catch(e){res={status:0,data:{ok:false,error:"can\u2019t reach the server"}};}
 CL.busy=false;CL.mode=null;CL.analysis=null;
 if(!res.data.ok){CL.err="The cast lock did not start: "+(res.data.error||res.data.detail||"the server refused it");draw();return false;}
 const run=res.data.run||{};
 F().lock={id:run.id,status:run.status,rec:res.data.lock||null,recBlind:!!res.data.prompts_hidden,run:null,stale:false,changed:null,reanalyse:false,swaps:{},
  fullViews:!!a.full,est:res.data.estimate||null,cast:Array.isArray(run.cast)?run.cast.slice():castBody().map(c=>c.file),castLen:castBody().length,pro:!!pro,thenN:then?then.beats.length:0,thenRun:null,thenSeen:null,thenSkipped:null,thenPending:!!(pro&&then)};
 absorb({run});CL.lastSig=sig();CL.sawActive=ACTIVE.has(run.status);save();
 say(lockLine(L()));
 draw();redrawChips();attach();
 // "lock, then film" (pressed with the Film page in view): the build-up plays once, now; the slots fill as each look locks
 // and the film's stages follow in the same screen (show.js follows the lock run's then_run). A plain lock opens built.
 const a2=A();openShow(run.id,pro&&then&&a2&&a2.showFrom?a2.showFrom():{});return true;}
async function fire(host,act){const a=CL.analysis;if(!a||CL.busy)return;
 if(act==="go-all")(a.flags||[]).forEach(f=>a.dec[f.id]=true);
 const pro=host==="modal";let then=null;
 if(pro){const f=A();then=f&&f.chainBody?await f.chainBody():null;
  if(!then){if(!(f&&f.chainBody))say("The movie could not be prepared. Lock the cast, then press Make the movie again.",true);return;}   // chainBody already said why
  if(CL.analysis!==a)return;closeModal();}
 startLock(a,{...a.dec},pro,then);}

// ---- the Pro "Make the movie" flow ----------------------------------------------------------------------------------
async function startMovie(){const a=A();if(!a||!a.startRun)return;await a.startRun("all",true,false);}   // startRun opens the show (with its build-up)
async function makeMovie(){if(!state.shots.length)return say("Write or add a beat first.",true);
 if(!castBody().length)return startMovie();             // no cast: nothing to lock
 let lk=L();
 if(lk&&ACTIVE.has(lk.status)){const f=A(),then=f&&f.chainBody?await f.chainBody():null;if(!then)return;
  let r;try{r=await jpost("/api/film/lock/"+enc(lk.id)+"/then",{then:{...then,idea:idea(),lock_cast:castBody()}});}catch(e){r={data:{ok:false,error:"can\u2019t reach the server"}};}
  if(!r.data.ok){CL.err="The movie could not be put after the lock: "+(r.data.error||r.data.detail||"the server refused it");say(CL.err,true);draw();return;}
  lk.pro=true;lk.thenN=then.beats.length;absorb(r.data);CL.err="";save();draw();
  // lock-then-film pressed here with the page in view: the show opens on the lock run with its build-up (once, now);
  // the slots fill as each look locks and the show follows the film (then_run) in the same screen
  const f2=A();openShow(lk.id,f2&&f2.showFrom?f2.showFrom():{});
  return say(lockLine(lk));}
 if(lk&&lk.status==="done"){await checkNow();lk=L();if(lk&&lk.status==="done"&&!lk.stale)return startMovie();}
 openModal();analyse("modal");}                         // missing, stale or stopped: ask once, with the estimate

// ---- modal (the one question of the Pro flow) ----------------------------------------------------------------------------
function openModal(){closeModal();const lk=L(),stale=lk&&lk.status==="done"&&lk.stale;
 const d=UI.sheet({title:"Lock the cast first?",done:"Cancel",after:()=>{if(CL.modal===d)modalCancel();},
  body:`<p>${stale?"The film changed since the cast was locked.":"This film has people in it and no cast lock yet."} Locking makes one look for every outfit each person wears, so every beat shows the right one.</p><div class="cl-mbody"></div>`});
 CL.modal=d;d.addEventListener("click",e=>onAct(e,"modal"));d.addEventListener("change",e=>onChange(e,"modal"));}
function closeModal(){const d=CL.modal;if(!d)return;if(CL.cd&&CL.cd.host==="modal")stopCountdown();CL.modal=null;d.close();}
function modalCancel(){if(CL.abort)CL.abort.abort();CL.abort=null;CL.mode=null;CL.analysis=null;if(CL.modal)closeModal();else if(CL.cd&&CL.cd.host==="modal")stopCountdown();draw();}

// ---- drawing --------------------------------------------------------------------------------------------------------------
function paint(host){if(host==="modal"){const b=hostEl("modal");if(!b)return;
  b.innerHTML=CL.mode==="analysing"?analysingHTML(true):CL.mode==="review"&&CL.analysis?reviewHTML(CL.analysis,"modal"):"";
  const f=b.querySelector('[data-cl="go-all"]')||b.querySelector('[data-cl="cancel"]');if(f)f.focus();return;}
 draw();}
function analysingHTML(modal){return`<p class="sub" role="status">Reading the story and the cast pictures to plan the looks. This takes about half a minute.</p><div class="bar ind" aria-hidden="true"><i></i></div>
  <div class="btns">${modal?`<button type="button" class="chip" data-cl="skip">Make it without the lock</button>`:`<button type="button" class="chip" data-cl="cancel">Cancel</button>`}</div>`;}
function img(f,alt){if(!f)return`<span class="cl-ph" aria-hidden="true"></span>`;const src=thumb(f),on=CL.seen.has(src);
 return`<img class="cl-dev${on?" on":""}" src="${esc(src)}" alt="${esc(alt)}" loading="lazy" data-src="${esc(src)}">`;}
const see=()=>!!window.OMTPriv&&(OMTPriv.unlocked||!OMTPriv.hiding);
const descOf=s=>String((s&&s.desc)||(s&&s.desc_ref&&typeof FM_TEXT!=="undefined"&&FM_TEXT.get(s.desc_ref))||"");
function readDescs(plan){if(!see()||!window.fmReadRefs)return;const refs=[];(plan&&plan.characters||[]).forEach(c=>(c.states||[]).forEach(s=>{if(s.desc_ref)refs.push(s.desc_ref);}));
 if(refs.length)fmReadRefs(refs).then(got=>{if(got){CL.lastHtml="";draw();if(CL.modal&&CL.mode==="review"&&CL.analysis)paint("modal");}});}
function descsHTML(plan){if(!(OMTPriv.unlocked||!OMTPriv.hiding))return"";const rows=[];(plan&&plan.characters||[]).forEach(c=>(c.states||[]).forEach(s=>{const d=descOf(s);if(d)rows.push(`${esc(c.name||"cast "+(c.cast_index+1))}, ${esc(s.label||s.id)}: ${esc(d)}`);}));
 return rows.length?`<ul class="cl-looks sub">${rows.map(r=>`<li>${r}</li>`).join("")}</ul>`:"";}
function people(rec){return(rec&&rec.characters||[]).filter(c=>(c.states||[]).length);}
function mainState(c){return(c.states||[]).slice().sort((a,b)=>(b.beats||[]).length-(a.beats||[]).length)[0];}
function staleWhy(ch){if(!ch)return"";const w=[];if(ch.idea)w.push("the idea");if(ch.cast&&ch.cast.length)w.push("cast picture "+ch.cast.map(i=>i+1).join(", "));
 if(ch.beat_count)w.push("the number of beats");else if(ch.beats&&ch.beats.length)w.push(ranges(ch.beats));return w.length?"What changed: "+w.join(", ")+".":"";}
const head=(t,n)=>`<div class="cl-head"><h2>${t}</h2>${n?`<span>${n}</span>`:""}</div>`,doneOf=r=>r.looks_total?`${r.looks_done||0} of ${plural(r.looks_total,"look")}`:"";
function emptyHTML(){const why=blocker();
 return`${head("Cast lock")}<p class="sub">Reads the story, makes a look for every outfit each person wears, and gives every beat the right one.</p>
 <div class="btns"><button type="button" class="chip" data-cl="lock" ${why?"disabled aria-describedby=\"cl_why\"":""}>${UI.ic("lock")}Lock the cast</button></div>${why?`<p class="sub" id="cl_why">${esc(why)}</p>`:""}`;}
function runningHTML(lk){const r=lk.run||{},q=lk.status==="queued",p=r.renders_total?r.renders_done/r.renders_total:0;
 const phase=String(r.phase||"").replace(/^Cast lock:\s*/,"");
 return`${head("Locking the cast",doneOf(r))}<p class="sub" role="status">${q?"Waiting for the film ahead of it":esc(phase||"Starting")}</p>
 <div class="bar${q?" ind":""}" aria-hidden="true"><i style="transform:scaleX(${p.toFixed(3)})"></i></div>
 <p class="sub">${CL.offline?"Can\u2019t reach the server. The lock goes on.":`You can close this page.${lk.pro||lk.thenPending?" The movie starts by itself afterwards.":""}`}</p>
 ${peopleHTML(lk,false)}<div class="btns"><button type="button" class="chip" data-cl="cancel-run">Cancel</button></div>`;}
function peopleHTML(lk,full){const rec=lk.rec,caps=CL.caps||{};
 return people(rec).map(c=>`<h3>${esc(c.name||"Person "+(c.cast_index+1))}</h3><div class="cl-states">${(c.states||[]).map(s=>`<figure>${img(mainFile(s),(c.name||"")+", "+(s.label||s.id))}
   <figcaption><b>${esc(s.label||s.id)}</b><small>${esc(cap(ranges(s.beats))||"Not used")}</small>${(OMTPriv.unlocked||!OMTPriv.hiding)&&descOf(s)?`<small class="cl-desc">${esc(descOf(s))}</small>`:""}
   ${full&&caps.regen&&lk.status==="done"?`<button type="button" class="txt" data-cl="regen" data-ci="${+c.cast_index}" data-st="${esc(s.id)}" aria-label="Make ${esc(s.label||s.id)} again">Make again</button>`:""}</figcaption></figure>`).join("")}</div>`).join("");}
function lockedHTML(lk){const ps=people(lk.rec),n=ps.reduce((a,c)=>a+(c.states||[]).length,0);
 const fv=!!lk.fullViews,had=!!(lk.run&&lk.run.full_views);
 return`<button type="button" class="cl-sum" data-cl="toggle" aria-expanded="${CL.expanded}" aria-controls="cl_detail"><span class="cl-thumbs">${ps.map(c=>img(mainFile(mainState(c)),"")).join("")}</span>
  <span><b>Cast locked</b><small>${plural(ps.length,"person","people")}, ${plural(n,"look")}</small></span></button>
 ${lk.stale?`<div class="cl-stale" role="status"><p><b>The film changed since.</b> ${esc(staleWhy(lk.changed))} Locking again makes only what is new.</p><button type="button" class="chip" data-cl="relock">Lock again</button></div>`:""}
 <div id="cl_detail" ${CL.expanded?"":"hidden"}>${peopleHTML(lk,true)}
  ${sw("data-cl-full",fv,...SIDES)}
  ${fv!==had?`<p class="sub">${fv?"Lock again to add the pictures from the side.":"The pictures from the side that are made already stay."}</p>`:""}
  <div class="btns">${fv!==had&&!lk.stale?`<button type="button" class="chip" data-cl="relock">Lock again</button>`:""}<button type="button" class="chip" data-cl="forget">Forget this lock</button></div></div>`;}
function stoppedHTML(lk){const r=lk.run||{},bad=lk.status==="error";
 return`${head(`Cast lock ${bad?"stopped":"cancelled"}`,doneOf(r))}<p class="sub${bad?" bad":""}">${bad?esc(r.error||"A look failed."):"The looks it finished are kept and used again."}</p>
 ${peopleHTML(lk,false)}
 <div class="btns">${bad?`<button type="button" class="chip" data-cl="retry">Try the failed looks again</button>`:""}<button type="button" class="chip" data-cl="lock">Lock again</button><button type="button" class="chip" data-cl="forget">Forget it</button></div>`;}
function draw(){const box=document.getElementById("fm_lock");if(!box)return;const lk=L();let h;if(lk&&lk.rec)readDescs(lk.rec);
 if(CL.mode==="analysing"&&CL.host!=="modal")h=head("Cast lock")+analysingHTML(false);
 else if(CL.mode==="review"&&CL.analysis&&CL.host!=="modal")h=head("Cast lock")+reviewHTML(CL.analysis,"card");
 else if(lk&&ACTIVE.has(lk.status))h=runningHTML(lk);
 else if(lk&&lk.status==="done")h=lockedHTML(lk);
 else if(lk&&lk.rec)h=stoppedHTML(lk);
 else h=emptyHTML();
 h+=(CL.err?`<p class="sub bad" role="alert">${esc(CL.err)}</p>`:"")+(CL.msg?`<p class="sub" role="status">${esc(CL.msg)}</p>`:"");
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
  case"forget":if(!await UI.ask({title:"Forget this cast lock?",text:"Its looks stay in the Library. The beats go back to the plain cast pictures.",yes:"Forget it",no:"Keep it"})||L()!==lk)return;
   F().lock=null;save();CL.msg="";draw();redrawChips();return;
  case"cancel-run":b.disabled=true;b.textContent="Cancelling…";
   try{const r=await jpost("/api/film/runs/"+enc(lk.id)+"/cancel",{});if(!r.data.ok)CL.err="Not cancelled: "+(r.data.error||"the server refused it");}catch(x){CL.err="Not cancelled: can\u2019t reach the server.";}CL.lastHtml="";
   CL.sawActive=true;return attach();
  case"retry":b.disabled=true;
   try{const r=await jpost("/api/film/runs/"+enc(lk.id)+"/retry",{});if(!r.data.ok){CL.err="Not started: "+(r.data.error||"the server refused it");return draw();}
    CL.err="";absorb({run:r.data.run});CL.sawActive=true;save();draw();attach();}catch(x){CL.err="Not started: can\u2019t reach the server.";draw();}return;
  case"regen":{const ci=+b.dataset.ci,st=b.dataset.st;b.disabled=true;   // shown only when the backend has the route
   try{const r=await jpost("/api/film/lock/"+enc(lk.id)+"/regen",{cast_index:ci,state:st});if(!r.data.ok){CL.err="Not started: "+(r.data.error||"the server refused it");return draw();}
    if(r.data.run)absorb({run:r.data.run});lk.status=(r.data.run&&r.data.run.status)||"queued";CL.sawActive=true;save();draw();attach();}catch(x){CL.err="Not started: can\u2019t reach the server.";draw();}return;}}}
function onChange(e,host){const t=e.target;
 if(t.matches("[data-flag]")&&CL.analysis){CL.analysis.dec[t.dataset.flag]=t.checked;if(CL.cd){CL.cd.paused=true;}
  const keep=CL.cd;const box=hostEl(host);if(box){box.innerHTML=reviewHTML(CL.analysis,host);CL.cd=keep;const el=box.querySelector(`[data-flag="${t.dataset.flag}"]`);if(el)el.focus();}return;}
 if(t.matches("[data-cl-full]")){const lk=L();if(CL.analysis&&CL.mode==="review"){CL.analysis.full=t.checked;if(lk){lk.fullViews=t.checked;save();}
   if(CL.cd)CL.cd.paused=true;const box=hostEl(host);if(box){box.innerHTML=reviewHTML(CL.analysis,host);const el=box.querySelector("[data-cl-full]");if(el)el.focus();}return;}
  if(lk){lk.fullViews=t.checked;save();draw();const el=document.querySelector("#fm_lock [data-cl-full]");if(el)el.focus();}}}

// ---- the looks used in a beat, one chip each; a tap picks another one of that person ----------------------------------
function effUses(lk,i){const sw=lk.swaps&&lk.swaps[i];if(sw)return sw;const b=(lk.rec.beats||[]).find(x=>x.beat===i);return(b&&b.uses)||[];}
function charOf(lk,ci){return(lk.rec.characters||[]).find(c=>c.cast_index===ci)||null;}
let SHOTS=null;
function redrawChips(){if(SHOTS&&document.contains(SHOTS))shots(SHOTS);}
function shots(el){SHOTS=el;scheduleCheck();draw();   // the card's "write beats first" note follows the beats (Create adds them without an input event)

 el.querySelectorAll(".cl-bchips").forEach(x=>x.remove());const lk=L();
 if(!lk||lk.status!=="done"||!lk.rec||(lk.rec.beats||[]).length!==state.shots.length)return;
 const locked=!!F().activeRunId;
 [...el.children].forEach((sh,i)=>{if(!sh.classList.contains("shot"))return;const uses=effUses(lk,i),wrap=document.createElement("div");wrap.className="cl-bchips";
  wrap.setAttribute("role","group");wrap.setAttribute("aria-label",`Looks used in beat ${i+1}`);
  wrap.innerHTML=uses.map((u,k)=>{const c=charOf(lk,u.cast_index)||{},s=(c.states||[]).find(x=>x.id===u.state)||{},others=(c.states||[]).length>1;
    return`<button type="button" class="chip" data-k="${k}" ${locked||!others?"disabled":""}>${img(mainFile(s),"")}<span>${esc(c.name||"Person "+((u.cast_index|0)+1))}, ${esc(s.label||u.state)}</span></button>`;}).join("")
   +(lk.stale||lk.swaps&&lk.swaps[i]?`<p class="sub">${lk.stale?"From before the film changed: lock the cast again.":"Your own choice, saved on this device."}</p>`:"");
  const h=sh.querySelector("h3");if(h)h.after(wrap);else sh.prepend(wrap);develop(wrap);
  wrap.querySelectorAll("[data-k]").forEach(b=>b.onclick=()=>swapLook(i,+b.dataset.k));});}
function swapLook(i,k){const lk=L();if(!lk)return;const uses=effUses(lk,i),u=uses[k];if(!u)return;const c=charOf(lk,u.cast_index);if(!c)return;
 const orig=((lk.rec.beats||[]).find(x=>x.beat===i)||{}).uses||[],o=orig.find(x=>x.cast_index===u.cast_index);
 const d=UI.sheet({title:`${c.name||"Person "+(u.cast_index+1)} in beat ${i+1}`,body:(c.states||[]).map(s=>`<button type="button" class="opt" data-st="${esc(s.id)}" aria-pressed="${s.id===u.state}">${img(mainFile(s),"")}<span><b>${esc(s.label||s.id)}</b>${o&&o.state===s.id?"<small>What the plan chose</small>":""}</span>${s.id===u.state?UI.ic("ok"):""}</button>`).join("")
   +`<p class="sub">Saved on this device, and used the next time this beat is made with the film.</p>`});
 develop(d);d.addEventListener("click",e=>{const b=e.target.closest("[data-st]");if(!b)return;const st=b.dataset.st,next=uses.map((x,j)=>j===k?{cast_index:x.cast_index,state:st}:{...x});
  lk.swaps=lk.swaps||{};const same=orig.length===next.length&&next.every(x=>orig.some(y=>y.cast_index===x.cast_index&&y.state===x.state));
  if(same)delete lk.swaps[i];else lk.swaps[i]=next;save();d.close();shots(SHOTS);
  const nb=SHOTS&&SHOTS.children[i]&&SHOTS.children[i].querySelector(`.cl-bchips [data-k="${k}"]`);if(nb)nb.focus();});}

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
