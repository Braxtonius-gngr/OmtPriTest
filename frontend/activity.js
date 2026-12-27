// ---- OMT activity bar: one /api/jobs poller for the whole page (emits "omt:jobs"), a 3 px top line,
// a status pill beside the nav and a small drawer listing the running job and the queue. Hidden jobs never show
// a prompt, file name or preview. Spec: docs/2026-12-12-omt-activity-bar-and-rewrite-spec.md (section A).
(()=>{
 const LLM=/^(direct|write|rewrite|evolve|order|describe|fable|meld-write)$/;
 const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
 const labelRaw=k=>{k=String(k||"");if(LLM.test(k))return"Writer";if(/train/.test(k))return"Training";if(/movie/.test(k))return"Movie";
  if(/video/.test(k))return"Video";if(/audio|sfx|sound/.test(k))return"Sound";if(/caption/.test(k))return"Captions";
  if(/image|fester|recursify|meld|frank|stir|fable-make/.test(k))return"Image";return k?k[0].toUpperCase()+k.slice(1):"Job";};
 const label=k=>esc(labelRaw(k));
 const queued=j=>/^queued/i.test(j.phase||"");
 const hidden=j=>!!j.hidden;   // a stack-hidden job; a blank prompt only means prompts are hidden (Task 8): kind + model still show
 const dur=x=>{x=Math.max(0,Math.round(x));const m=Math.floor(x/60),h=Math.floor(m/60);return h?`${h}h ${m%60}m`:m?`${m}m ${x%60}s`:`${x}s`;};
 const RM=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;

 // ---- DOM ----
 const line=document.createElement("div");line.id="act-line";line.setAttribute("aria-hidden","true");line.innerHTML="<i></i>";
 const pill=document.createElement("button");pill.type="button";pill.id="act-pill";pill.hidden=true;pill.setAttribute("aria-haspopup","dialog");pill.setAttribute("aria-expanded","false");
 const sr=document.createElement("span");sr.className="act-sr";sr.setAttribute("role","status");sr.setAttribute("aria-live","polite");
 const dr=document.createElement("div");dr.id="act-drawer";dr.hidden=true;dr.setAttribute("role","dialog");dr.setAttribute("aria-modal","false");dr.setAttribute("aria-label","Activity");
 dr.innerHTML=`<div class="act-dh"><b>Activity</b><button type="button" class="act-x" aria-label="Close">✕</button></div><div class="act-list"></div><a href="#/running" class="act-run">Open Running page</a>`;
 document.body.prepend(line);document.body.append(dr,sr);
 const nav=document.querySelector("header nav");(nav?nav.parentNode:document.body).insertBefore(pill,nav||null);
 const fill=line.querySelector("i"),list=dr.querySelector(".act-list");

 // ---- state ----
 let cancelling={},last=null,fails=0,timer=null,flash=null,flashT=null,fadeT=null,prevRun=new Map(),samples={},etaHeld={},announced="";
 const say=t=>{if(t&&t!==announced){announced=t;sr.textContent=t;}};
 const pickActive=run=>{const live=run.filter(j=>!queued(j));return live.find(j=>!LLM.test(j.kind))||live[0]||null;};
 const eta=j=>{if(!(j.step>=3&&j.total>0))return"";const s=(samples[j.id]||[]);if(s.length<2)return"";
  const a=s[0],b=s[s.length-1];if(b.s<=a.s||b.t<=a.t)return"";
  let e=(j.total-j.step)/((b.s-a.s)/(b.t-a.t));const h=etaHeld[j.id];if(h!=null&&e>h*1.5)e=h;etaHeld[j.id]=e;
  return`~${dur(e)} left`;};
 const sample=(run,now)=>{const keep={};run.forEach(j=>{if(!(j.total>0))return;const s=samples[j.id]||[];
   if(!s.length||s[s.length-1].s!==j.step)s.push({s:j.step||0,t:now});while(s.length>5)s.shift();keep[j.id]=s;});samples=keep;Object.keys(etaHeld).forEach(k=>{if(!keep[k])delete etaHeld[k];});};

 function setLine(mode,p){line.className=mode?"on "+mode:"";if(mode==="det"||mode==="done")fill.style.transform=`scaleX(${Math.max(.02,Math.min(1,p))})`;else fill.style.transform="";}
 function setPill(html,cls){if(!html){pill.hidden=true;pill.className="";closeDrawer(false);return;}pill.hidden=false;pill.className=cls||"";pill.innerHTML=html;}
 // mobile: the header wraps, so the pill docks top-right just below the header (or at the top once it scrolls away)
 const dock=()=>{if(pill.hidden||innerWidth>=600){pill.style.top="";return;}const h=document.querySelector("header");
  pill.style.top=Math.max(7,h?Math.round(h.getBoundingClientRect().bottom)+6:7)+"px";};
 addEventListener("scroll",dock,{passive:true});addEventListener("resize",dock);
 function render(d){requestAnimationFrame(dock);
  const run=d?d.running:[],act=pickActive(run),q=run.filter(queued).length,qs=q?` <span class="act-q">+${q} queued</span>`:"";
  if(fails>=3){setLine("");setPill(`<span class="act-t">Can't reach the server, retrying…</span>`,"off");return;}
  if(act){const det=act.step>0&&act.total>0,e=eta(act);
   setLine(det?"det":"ind",det?act.step/act.total:0);
   setPill(`<span class="act-dot"></span><span class="act-k">${act.kind==="film"&&act.phase?esc(act.phase):label(act.kind)}</span><span class="act-n">${det?`${act.step}/${act.total}`:"…"}</span>${e?`<span class="act-e">${e}</span>`:""}${qs}`,"run");
   pill.setAttribute("aria-label",`${label(act.kind)} running${det?`, step ${act.step} of ${act.total}`:""}${q?`, ${q} queued`:""}. ${/^film-/.test(String(act.id))&&window.openProduction?"Open the film show":"Open activity"}`);}
  else if(q){setLine("ind");setPill(`<span class="act-dot"></span><span class="act-k">Waiting for GPU</span>${qs}`,"run");pill.setAttribute("aria-label",`Waiting for GPU, ${q} queued. Open activity`);}
  else if(flash){setLine(flash.err?"err":"done",1);
   if(flash.err){setPill(`<span class="act-k">✕ Failed</span><span class="act-e">${esc(flash.msg)}</span><span class="act-v">details</span>`,"err");pill.setAttribute("aria-label","Failed: "+flash.msg+". Open details");}
   else{const n=flash.n;setPill(`<span class="act-k">✓ ${n>1?n+" done":"Done"}</span>${flash.file?`<span class="act-v">View</span>`:""}`,"done");pill.setAttribute("aria-label",(n>1?n+" done":"Done")+(flash.file?". View result":""));}}
  else{setLine("");setPill("");}
  if(!dr.hidden)drawDrawer();}

 function drawDrawer(){const d=last||{running:[]},run=d.running,now=d.now||Date.now()/1000,act=pickActive(run);
  const row=(j,big)=>{const det=j.step>0&&j.total>0,hid=hidden(j);
   return`<div class="act-job${big?" big":""}"><div><b>${label(j.kind)}</b>${j.model&&!hid?` · <span class="act-m">${esc(j.model)}</span>`:""}</div>
    ${big?`<div class="act-p">${hid?"Working on a hidden item":j.prompt&&(OMTPriv.unlocked||!OMTPriv.hiding)?"“"+esc(String(j.prompt).slice(0,90))+"”":"Prompt hidden (unlock Troubleshooting to see it)"}</div>
     <div class="act-bar"><i style="transform:scaleX(${det?Math.min(1,j.step/j.total):0})"></i></div>
     <div class="act-h">${queued(j)?"waiting for the GPU":esc(j.phase||"")}${det?` · ${j.step}/${j.total}`:""} · ${dur(now-j.started)}${det&&eta(j)?" · "+eta(j):""}</div>`
    :`<div class="act-h">${queued(j)?"queued":esc(j.phase||"")} · ${dur(now-j.started)}</div>`}
    ${LLM.test(j.kind)?"":`<button type="button" class="act-c" data-cancel="${esc(j.id)}" aria-label="Cancel ${label(j.kind)}"${cancelling[j.id]?" disabled":""}>${esc(cancelling[j.id]||"Cancel")}</button>`}</div>`;};
  let h="";
  if(flash&&flash.err&&!run.length)h+=`<div class="act-job err"><b>✕ Failed</b><div class="act-h">${esc(flash.full)}</div></div>`;
  if(flash&&!flash.err&&flash.file&&!run.length)h+=`<div class="act-job"><b>✓ Done</b> <button type="button" class="act-c act-view">View</button></div>`;
  if(act)h+=row(act,true);
  run.filter(j=>j!==act).forEach(j=>{h+=row(j,false);});
  list.innerHTML=h||`<div class="act-h">Nothing running.</div>`;}

 // ---- drawer open/close + focus trap ----
 const sheet=()=>innerWidth<600;
 function openDrawer(){drawDrawer();dr.hidden=false;dr.classList.toggle("sheet",sheet());pill.setAttribute("aria-expanded","true");
  if(!sheet()){const r=pill.getBoundingClientRect();dr.style.top=(r.bottom+6)+"px";dr.style.left=Math.max(8,Math.min(innerWidth-328,r.left))+"px";}
  else{dr.style.top="";dr.style.left="";}
  (dr.querySelector("button")||dr).focus();}
 function closeDrawer(refocus=true){if(dr.hidden)return;dr.hidden=true;pill.setAttribute("aria-expanded","false");if(refocus&&!pill.hidden)pill.focus();}
 function viewFlash(){if(!flash||!flash.file||typeof window.openViewer!=="function")return false;const f=flash.file;
  window.openViewer([{src:"/out/"+encodeURIComponent(f),file:f,id:"s:"+f,kind:/\.(mp4|webm|mov)$/i.test(f)?"video":"image",prompt:""}],0,{from:pill});return true;}
 // a film or cast-lock run on the pill reopens the show (show.js, via window.openProduction): straight to built, never the
 // build-up (no `from`); a minimised show comes back as it was. Any other job opens the drawer.
 const filmRun=()=>{if(fails>=3||flash||!last)return null;const a=pickActive(last.running);const m=a&&/^film-([0-9A-Za-z]+)/.exec(String(a.id));return m?m[1]:null;};
 // a picture's mini show (show.js) parked on the pill comes back, built: the one following the job running now; with nothing
 // running, the one the flash names (✓ Done / ✕ Failed of its job), else only a parked panel still going or never seen ending.
 // null: the pill means something else ("Can't reach the server"): the drawer, as before
 const miniIds=()=>{if(fails>=3||!last)return null;const a=pickActive(last.running);if(a)return[a.id];if(last.running.length)return last.running.map(j=>j.id);
  return flash?(flash.ids||[]).filter(Boolean):[];};
 pill.addEventListener("click",e=>{if(flash&&!flash.err&&e.target.closest(".act-v")&&viewFlash())return;
  const mi=miniIds();if(mi&&(mi.length||!flash)&&window.OMTShow&&OMTShow.reopenMini&&OMTShow.reopenMini(mi)){closeDrawer(false);return;}
  const fr=filmRun();if(fr&&typeof window.openProduction==="function"){closeDrawer(false);window.openProduction(fr);return;}
  dr.hidden?openDrawer():closeDrawer();});
 dr.addEventListener("click",async e=>{if(e.target.closest(".act-x"))return closeDrawer();
  if(e.target.closest(".act-view")){closeDrawer(false);viewFlash();return;}
  if(e.target.closest(".act-run"))return closeDrawer(false);
  const b=e.target.closest("[data-cancel]");if(!b)return;const id=b.dataset.cancel;cancelling[id]="Cancelling…";drawDrawer();
  try{const r=await(await fetch("/api/jobs/"+encodeURIComponent(id)+"/cancel",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"})).json();
   if(!r.ok)cancelling[id]=r.error||"Could not cancel";}catch(_){cancelling[id]="Could not cancel";}if(!dr.hidden)drawDrawer();kick(300);});
 document.addEventListener("keydown",e=>{if(dr.hidden)return;if(e.key==="Escape"){e.preventDefault();closeDrawer();return;}
  if(e.key==="Tab"){const f=[...dr.querySelectorAll("button:not([disabled]),a[href]")];if(!f.length)return;
   const a=f[0],z=f[f.length-1];if(e.shiftKey&&document.activeElement===a){e.preventDefault();z.focus();}else if(!e.shiftKey&&document.activeElement===z){e.preventDefault();a.focus();}}});
 document.addEventListener("pointerdown",e=>{if(!dr.hidden&&!dr.contains(e.target)&&!pill.contains(e.target))closeDrawer(false);});

 // ---- finish detection: done / error flashes ----
 function finished(d){const now=d.now,ids=new Set(d.running.map(j=>j.id));const ended=[];
  prevRun.forEach((j,id)=>{if(!ids.has(id)){const r=(d.recent||[]).find(x=>x.id===id);if(r)ended.push(r);}});
  prevRun=new Map(d.running.map(j=>[j.id,j]));Object.keys(cancelling).forEach(k=>{if(!ids.has(k))delete cancelling[k];});
  if(!ended.length)return;dispatchEvent(new CustomEvent("omt:finished",{detail:ended}));
  const err=ended.find(j=>j.status==="error"&&!LLM.test(j.kind));   // writer errors show inline at the box, not as a red flash
  if(err){const m=hidden(err)?"a hidden item failed":String(err.error||"something went wrong");setFlash({err:true,ids:[err.id],msg:m.length>60?m.slice(0,57)+"…":m,full:m.slice(0,400)},6000);say(`${label(err.kind)} failed`);return;}
  // no "Done" flash for quick writer calls (spec: suppressed for jobs under 2 s; writer jobs show only while running)
  const ok=ended.filter(j=>j.status==="done"&&!LLM.test(j.kind)&&(j.finished-j.started)>=2);if(!ok.length)return;
  if(d.running.some(j=>!LLM.test(j.kind)))return;   // only when the last render finishes
  const n=(flash&&!flash.err?flash.n:0)+ok.length,vis=ok.slice().reverse().find(j=>j.file&&!j.hidden);
  setFlash({n,ids:[...(flash&&!flash.err&&flash.ids||[]),...ok.map(j=>j.id)],file:vis?vis.file:(flash&&flash.file)||null},2500);say(n>1?`${n} done`:"Done");}
 function setFlash(f,ms){flash=f;clearTimeout(flashT);clearTimeout(fadeT);pill.classList.remove("fade");flashT=setTimeout(()=>{pill.classList.add("fade");fadeT=setTimeout(()=>{fadeT=null;flash=null;render(last);},RM()?0:180);},ms);}

 // ---- the poller (single loop for the page) ----
 const runningOn=()=>{const v=document.getElementById("view-running");return!!(v&&v.classList.contains("on"));};
 const watching=()=>!!(window.OMTMake&&OMTMake.watching());   // a render develops in Make's viewfinder
 function next(){const busy=last&&last.running.length;let ms=busy?1500:6000;if(runningOn())ms=Math.min(ms,2000);if(busy&&watching())ms=700;return ms;}
 function schedule(ms){clearTimeout(timer);timer=null;if(document.visibilityState==="hidden")return;timer=setTimeout(poll,ms??next());}
 let inflight=false;
 async function poll(){clearTimeout(timer);timer=null;if(document.visibilityState==="hidden"||inflight)return;inflight=true;
  const ac=new AbortController(),to=setTimeout(()=>ac.abort(),5000);   // a hibernated box must read as offline, not hang the poller
  try{const res=await window.fetch(runningOn()||watching()?"/api/jobs":"/api/jobs?preview=0",{cache:"no-store",signal:ac.signal});if(!res.ok)throw new Error("HTTP "+res.status);
   const d=await res.json();fails=0;const wasIdle=!last||!last.running.length;last=d;window.omtJobs=d;
   sample(d.running,d.now);finished(d);
   const act=pickActive(d.running);if(wasIdle&&act&&!LLM.test(act.kind))say(`${label(act.kind)} started`);
   render(d);dispatchEvent(new CustomEvent("omt:jobs",{detail:d}));}
  catch(e){fails++;render(last&&fails<3?last:null);dispatchEvent(new CustomEvent("omt:jobs-error",{detail:{fails,error:String(e)}}));}
  finally{clearTimeout(to);inflight=false;schedule();}}
 function kick(ms=400){schedule(ms);}
 window.omtJobsKick=kick;
 document.addEventListener("visibilitychange",()=>{if(document.visibilityState==="hidden"){clearTimeout(timer);timer=null;}else poll();});
 // any POST to the API may start a job: look again shortly so the bar appears within ~1 s
 const _fetch=window.fetch.bind(window);
 window.fetch=(u,o)=>{const p=_fetch(u,o);try{const url=typeof u==="string"?u:(u&&u.url)||"";
   if(o&&String(o.method||"").toUpperCase()==="POST"&&/\/api\//.test(url)&&!/\/api\/jobs/.test(url)){kick(450);setTimeout(()=>kick(0),1600);}}catch(_){}return p;};
 addEventListener("hashchange",()=>kick(50));
 poll();
})();
