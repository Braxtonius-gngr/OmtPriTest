// ---- OMT show: the one-screen film studio (Task 11). Spec: docs/2026-12-15-omt-show-design.md §2, §6.1-6.5, §11.
// One self-contained module (show.js + show.css) in three parts, kept apart so another product can swap the first two:
//  * adapter  - pure functions that turn OMT's run / job records into the neutral model of spec §6.1:
//      {title, stage:{index,label,pct}, cast:[{name,look,face,turn:[front,threeq,back]}],
//       beats:[{title,line,seconds,parts,still,clip,state,checks:[{ok,label,detail}]}], preview:{src,kind}, changes:[{text,action}]}
//  * source   - OMT glue: polls GET /api/film/runs/{id} (2 s; 4 s after a failure, 10 s after 3), cancels, adjusts
//               (POST /api/film/runs/{rid}/adjust: estimate first, then confirm), follows a cast lock's chained film.
//  * renderer - draws the model and nothing else: it never reads an endpoint; its buttons call the source's hooks.
// Model-fed text is never read outside the block marked unlocked-only (backend/tests/test_show_js.py pins it).
// Film mode plays the build-up (Task 12, section "buildup") when opened with `from`, else opens straight to built.
// Mini mode (Task 13, sections "mini source" / "mini renderer"): a smaller, non-blocking panel for one generation or a
// batch (Image, Remix, the Library makers, Image->Video). window.openProduction(runId) is the show now (production.js is retired).
// window.OMTShow = {open({mode:'film',runId,from?,cast?,follow?}), open({mode:'mini',jobId,kind,refs,size,from,...}),
//  newJobId(kind), settle(jobId,response), endBatch(key), reopenMini(ids), miniShowing(), minimise(), close(),
//  adapters:{omtRun, omtJob, omtMini}, _render(model, ui), _model, _miniModel, _building, _speed, _reduce, _jump()}
(()=>{"use strict";
const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
const enc=encodeURIComponent;
const isObj=x=>!!x&&typeof x==="object";

/* adapter */
const ACTIVE=new Set(["queued","running"]);
const STAGES=["Story","Looks","Stills","Clips","Stitch"];
// the run's step kinds (filmrun.plan / castlock.lock_plan) -> stage dot
const KIND_STAGE={look:1,patchlook:1,split:2,anchor:2,img:2,vid:3,part:3,join:3,sfx:4,stitch:4};
const VIDEO_RX=/\.(mp4|webm|mov|m4v)$/i;
const CHECK_LABEL={face:"Faces match their references",pose:"Bodies look right",must_show:"Shows what the beat asks"};
const CHECK_ORDER=["face","pose","must_show"];
const base=f=>String(f||"").split("/").pop();
const fileUrl=f=>{if(!f)return null;f=String(f);return/^(\/|https?:|data:|blob:)/.test(f)?f:"/out/"+f.split("/").map(enc).join("/");};
const thumbUrl=f=>{if(!f)return null;f=String(f);return/^(https?:|data:|blob:)/.test(f)||VIDEO_RX.test(f)?fileUrl(f):"/api/thumb/"+enc(base(f));};
const stampOf=f=>{const m=/(\d{10,13})/.exec(base(f));if(!m)return 0;const n=+m[1];return n>1e12?n/1000:n;};
const reEsc=s=>String(s).replace(/[.*+?^${}()|[\]\\]/g,"\\$&");
const median=xs=>{const s=[...xs].sort((a,b)=>a-b),m=s.length>>1;return s.length%2?s[m]:(s[m-1]+s[m])/2;};
const isLock=r=>r.kind==="lock";
const itemsOf=b=>[...(Array.isArray(b.anchors)?b.anchors:[]),...(Array.isArray(b.parts)?b.parts:[])].filter(isObj);
const beatsOf=r=>(Array.isArray(r.beats)?r.beats:[]).map(b=>isObj(b)?b:{});
const secsOf=(r,b)=>{const s=+(b&&b.seconds);return s>0?s:(+((r.route||{}).clip)||5);};
const lookFiles=b=>isObj(b.files)?b.files:{};
const stillFile=(r,b)=>isLock(r)?(lookFiles(b).front||lookFiles(b).patch||Object.values(lookFiles(b))[0]||null)
 :(b.image||(itemsOf(b).find(x=>x.image)||{}).image||null);

function pctOf(r){if(r.status==="done")return 100;const t=+r.total_steps||0,d=+r.done_steps||0;return t?Math.min(99,Math.floor(100*d/t)):0;}

// stageIndex: writing -> 0 Story; cast lock -> 1 Looks; stills, anchors -> 2 Stills; clips, parts -> 3 Clips;
// sound + stitch -> 4 Stitch. Between steps (or once stopped) the outputs that exist say where it got to.
function stageIndex(r){if(!isObj(r))return 0;
 if(isLock(r))return 1;
 const c=r.current;if(isObj(c)&&KIND_STAGE[c.kind]!=null)return KIND_STAGE[c.kind];
 if(r.movie||r.status==="done")return 4;
 const bs=beatsOf(r),st=bs.filter(b=>stillFile(r,b)).length,cl=bs.filter(b=>b.video).length;
 if(bs.length&&cl===bs.length)return 4;
 if(cl||(bs.length&&st===bs.length&&r.only!=="images"&&r.status==="running"))return 3;
 if(st)return 2;
 return(+r.done_steps||0)>0?2:0;}
function stageLabel(r,idx){const n=beatsOf(r).length,c=isObj(r.current)?r.current:null;
 if(r.status==="done")return"Done";if(r.status==="cancelled")return"Cancelled";if(r.status==="error")return"Stopped";
 if(r.status==="queued")return STAGES[idx]+" · queued";
 const i=c&&Number.isInteger(c.beat)?c.beat:null,sub=c&&c.sub!=null&&isFinite(+c.sub)?+c.sub+1:null;let t=STAGES[idx];
 if(isLock(r))return i!=null?`${t} · look ${i+1} of ${n}`:t;
 if(c&&c.kind==="stitch")return t+" · joining the clips";
 if(c&&c.kind==="sfx"&&i!=null)return`${t} · sound, beat ${i+1} of ${n}`;
 if(c&&c.kind==="split"&&i!=null)return`${t} · splitting beat ${i+1} of ${n}`;
 if(i!=null){t+=` · beat ${i+1} of ${n}`;if(sub!=null&&(c.kind==="part"||c.kind==="anchor"))t+=` · ${c.kind==="part"?"part":"anchor still"} ${sub}`;return t;}
 return idx===0?t+" · starting":t;}

// who is in beat i (cast lock): [names]
function peopleInBeat(r,i){const ls=isObj(r.lock_summary)&&Array.isArray(r.lock_summary.characters)?r.lock_summary.characters:[];
 return ls.filter(c=>isObj(c)&&(c.states||[]).some(s=>isObj(s)&&(s.beats||[]).includes(i))).map(c=>String(c.name||""));}
function faceChecks(b){const o=[];const ch=isObj(b.checks)?b.checks:{};
 Object.values(ch).forEach(v=>{if(Array.isArray(v))o.push(...v);});if(Array.isArray(b.checks))o.push(...b.checks);
 itemsOf(b).forEach(x=>{if(Array.isArray(x.checks))o.push(...x.checks);});
 return o.filter(c=>isObj(c)&&c.check==="face");}
// a face check's per-person similarities, read from its reason ("face does not match Marcus 0.21, Walt 0.32 (needs 0.51)")
function faceScoresIn(c,names){const r=String(c.reason||""),o={};
 names.forEach(n=>{if(!n)return;const m=new RegExp("(?:^|[\\s,;])"+reEsc(n)+":?\\s+(\\d+(?:\\.\\d+)?)").exec(r);if(m)o[n]=+m[1];});return o;}
function faceScores(r,names){const sc={};
 beatsOf(r).forEach((b,i)=>{const inBeat=peopleInBeat(r,i);
  faceChecks(b).forEach(c=>{const got=faceScoresIn(c,names);
   if(!Object.keys(got).length&&c.status==="pass"&&inBeat.length===1&&isFinite(+c.score)&&c.score!=null)got[inBeat[0]]=+c.score;
   Object.entries(got).forEach(([n,v])=>(sc[n]=sc[n]||[]).push(v));});});
 return sc;}

// the reference slots: the look each person wears (in the beat being made, else their first turnaround look) and its frames
function castOf(r){
 const ls=isObj(r.lock_summary)&&Array.isArray(r.lock_summary.characters)?r.lock_summary.characters.filter(isObj):[];
 if(!ls.length)return(Array.isArray(r.cast)?r.cast:[]).filter(Boolean).map((f,i)=>({name:`Cast ${i+1}`,look:null,face:null,turn:[thumbUrl(f)]}));
 const names=ls.map((c,i)=>String(c.name||`Cast ${i+1}`)),sc=faceScores(r,names);
 const cur=isObj(r.current)&&Number.isInteger(r.current.beat)?r.current.beat:null;
 const lockChars=isObj(r.lock)&&Array.isArray(r.lock.characters)?r.lock.characters.filter(isObj):[];
 const filesFor=(ci,sid)=>{
  if(isLock(r)){const b=beatsOf(r).find(x=>x.cast_index===ci&&x.state===sid);return b?lookFiles(b):{};}
  const c=lockChars.find(x=>x.cast_index===ci),s=c&&(c.states||[]).find(x=>isObj(x)&&x.id===sid);return s&&isObj(s.files)?s.files:{};};
 return ls.map((c,k)=>{const sts=(c.states||[]).filter(isObj);
  let st=null;
  if(cur!=null)st=isLock(r)?(()=>{const b=beatsOf(r)[cur];return b&&b.cast_index===c.cast_index?sts.find(s=>s.id===b.state):null;})():sts.find(s=>(s.beats||[]).includes(cur));
  if(!st)st=sts.find(s=>{const f=filesFor(c.cast_index,s.id);return f.front&&(f.three_quarter||f.back);})||sts[0]||null;
  const f=st?filesFor(c.cast_index,st.id):{};
  let turn=[f.front,f.three_quarter,f.back].filter(Boolean);
  if(!turn.length)turn=[f.patch||(st&&st.file)||c.cast_file].filter(Boolean);
  const v=sc[names[k]];
  return{name:names[k],look:st?String(st.label||st.id||""):null,face:v&&v.length?Math.round(median(v)*100)/100:null,turn:turn.map(thumbUrl)};});}

function beatState(r,b,i){const cur=ACTIVE.has(r.status)&&isObj(r.current)&&r.current.beat===i;
 if(b.status==="error")return"error";
 if(cur||b.status==="running")return"rendering";
 if(b.needs_attention||itemsOf(b).some(x=>x.needs_attention)||b.needs_still)return"attention";
 if(b.status==="done")return"done";
 return stillFile(r,b)?"still":"waiting";}
function combine(list,names){const by=new Map();
 list.forEach(c=>{const k=String(c.check||"check");if(!by.has(k))by.set(k,[]);by.get(k).push(c);});
 const rank=k=>{const x=CHECK_ORDER.indexOf(k);return x<0?9:x;};
 return[...by.keys()].sort((a,b)=>rank(a)-rank(b)).map(k=>{const cs=by.get(k);
  const miss=cs.find(c=>c.status==="miss"),pass=cs.find(c=>c.status==="pass"),skip=cs.find(c=>c.status==="skipped");
  const ok=miss?false:pass?true:null;let detail="";
  if(ok===null)detail=skip?(String(skip.reason||"")||"skipped"):"not checked";
  else if(k==="face"){const all={};let need="";
   cs.forEach(c=>{Object.entries(faceScoresIn(c,names)).forEach(([n,v])=>(all[n]=all[n]||[]).push(v));const q=/needs\s+(\d+(?:\.\d+)?)/.exec(String(c.reason||""));if(q)need=q[1];});
   const ps=names.filter(n=>all[n]).map(n=>`${n} ${median(all[n]).toFixed(2)}`);
   detail=ps.length?ps.join(" · ")+(need&&ok===false?` (needs ${need})`:""):String((miss||pass).reason||"");}
  else detail=String((miss||pass).reason||"")||(k==="must_show"?"first, middle and last frame":"");
  return{ok,label:CHECK_LABEL[k]||k.replace(/_/g," "),detail};});}
// a beat's checks: the clip's (whole clip, or every part of a split beat); before the clip lands, a waiting line
function checksOf(r,b,names){
 if(isLock(r)){const l=(Array.isArray(b.checks)?b.checks:isObj(b.checks)?Object.values(b.checks).flat():[]).filter(isObj);return combine(l,names);}
 const ch=isObj(b.checks)?b.checks:{};
 const clip=[...(Array.isArray(ch.video)?ch.video:[]),...(Array.isArray(b.parts)?b.parts:[]).filter(isObj).flatMap(p=>Array.isArray(p.checks)?p.checks:[])].filter(isObj);
 if(clip.length)return combine(clip,names);
 const still=[...(Array.isArray(ch.image)?ch.image:[]),...(Array.isArray(b.anchors)?b.anchors:[]).filter(isObj).flatMap(a=>Array.isArray(a.checks)?a.checks:[])].filter(isObj);
 if(b.status==="done"&&(r.only==="images"||!b.video))return combine(still,names);
 if(b.status==="done"||b.status==="error")return[];
 return[{ok:null,label:"Checks run when the clip lands",detail:"faces, bodies, what the beat asks"}];}
function beatOf(r,b,i,names){const lock=isLock(r);
 const title=lock?[b.name,b.label||b.state].filter(Boolean).join(" · "):String(b.title||"");
 return{title:title||`${lock?"Look":"Beat"} ${i+1}`,line:typeof b.line==="string"?b.line:"",seconds:lock?null:secsOf(r,b),
  parts:Array.isArray(b.parts)?b.parts.filter(isObj).length:0,still:thumbUrl(stillFile(r,b)),clip:fileUrl(b.video),
  state:beatState(r,b,i),checks:checksOf(r,b,names)};}
// the preview: the movie once stitched, else the newest still or clip of the beat being worked on (its clip starts
// from that still), else the newest the run holds (file names carry their time)
function previewOf(r){if(r.movie)return{src:fileUrl(r.movie),kind:"movie"};
 const filesOf=b=>{const fs=[];if(isLock(r))Object.values(lookFiles(b)).forEach(f=>fs.push(f));
  else{fs.push(b.image,b.video);itemsOf(b).forEach(x=>fs.push(x.image,x.video));}return fs;};
 const newest=fs=>{let best=null,bt=-1;fs.filter(f=>typeof f==="string"&&f).forEach(f=>{const t=stampOf(f);if(t>=bt){bt=t;best=f;}});return best;};
 const bs=beatsOf(r),cur=bs.findIndex((b,i)=>beatState(r,b,i)==="rendering");
 const best=(cur>=0?newest(filesOf(bs[cur])):null)||newest(bs.flatMap(filesOf));
 return best?{src:fileUrl(best),kind:VIDEO_RX.test(best)?"clip":"still"}:{src:null,kind:"still"};}
// what was changed for you: accepted review flags that changed something, stale stills re-made, failed splits
const FLAG_WORDS={two_body_lone_state:n=>`Beat ${n} has two people and a look used only there, so it was split into parts with anchor stills.`,
 two_body:n=>`Beat ${n} has two people in contact, so it was split into parts with anchor stills.`,
 lone_state_patch:n=>`Beat ${n}: a look used only here was made as one patch picture instead of a full turnaround.`};
function changesOf(r){const out=[],seen=new Set();
 (Array.isArray(r.flags)?r.flags:[]).filter(f=>isObj(f)&&f.accepted&&f.action&&f.action!=="keep").forEach(f=>{
  const k=f.kind+":"+f.beat;if(seen.has(k))return;seen.add(k);const n=Number.isInteger(f.beat)?f.beat+1:"?";
  const text=f.reason?`Beat ${n}: ${f.reason} (${String(f.action).replace(/_/g," ")}).`:(FLAG_WORDS[f.kind]||(m=>`Beat ${m}: ${String(f.kind||"changed").replace(/_/g," ")} (${String(f.action).replace(/_/g," ")}).`))(n);
  out.push({text,action:String(f.action)});});
 beatsOf(r).forEach((b,i)=>{if(b.stale_note)out.push({text:`Beat ${i+1}: ${b.stale_note}.`,action:"rerender"});
  if(b.split_state==="whole")out.push({text:`Beat ${i+1}: the split failed, so it was rendered whole.`,action:"whole"});});
 return out;}
const emptyModel=()=>({title:"",stage:{index:0,label:"Loading",pct:0},cast:[],beats:[],preview:{src:null,kind:"still"},changes:[]});
function omtRun(r){if(!isObj(r))return emptyModel();const idx=stageIndex(r),cast=castOf(r),names=cast.map(c=>c.name);
 return{title:String(r.title||(isLock(r)?"Cast lock":"Untitled film")),stage:{index:idx,label:stageLabel(r,idx),pct:pctOf(r)},cast,
  beats:beatsOf(r).map((b,i)=>beatOf(r,b,i,names)),preview:previewOf(r),changes:changesOf(r)};}
// one generation (Image, Remix, Library makers, Image->Video): Queued -> Loading model -> Rendering -> Checks -> Done
const JOB_TITLE={image:"Image",remix:"Remix",extend:"Extend picture",video:"Image→Video",edit:"Edit"};
const MSTAGES=["Queued","Loading model","Rendering","Checks","Done"];
// where a running job is, from its live phase / step (a job still waiting for the GPU says "queued: …")
function jobStage(j){const ph=String(j.phase||"").toLowerCase(),step=+j.step||0,total=+j.total||0;
 if(/^queued/.test(ph))return{index:0,label:"Queued",frac:0};
 if(/writ/.test(ph))return{index:0,label:"Writing",frac:.01};
 if(/check/.test(ph))return{index:3,label:"Checks",frac:.98};
 if(/decod|sav|done/.test(ph))return{index:3,label:"Finishing",frac:.97};
 if(total>0&&step>0)return{index:2,label:`Rendering · step ${step}/${total}`,frac:Math.min(.96,step/total)};
 return{index:1,label:"Loading model",frac:.02};}
function omtJob(j){if(!isObj(j))return emptyModel();const step=+j.step||0,total=+j.total||0;
 let index=0,label="Queued";
 if(j.status==="done"){index=4;label="Done";}else if(j.status==="error"){label="Stopped";}else if(j.status==="cancelled"){label="Cancelled";}
 else if(j.status==="running"){const g=jobStage(j);index=g.index;label=g.label;}
 const pct=j.status==="done"?100:total?Math.min(99,Math.floor(100*step/total)):0;
 const preview=j.file?{src:fileUrl(j.file),kind:VIDEO_RX.test(j.file)?"clip":"still"}:typeof j.preview==="string"&&j.preview?{src:j.preview,kind:"live"}:{src:null,kind:"still"};
 return{title:JOB_TITLE[j.kind]||String(j.kind||"Job"),stage:{index,label,pct},cast:[],beats:[],preview,changes:[]};}
// the mini panel (Task 13): a session (one generation, a batch of them, or one Library maker job with its pictures
// "<job>.<k>") read against the jobs /api/jobs reports, plus what the page's own request answered (settled[id]).
// s = {title, jobs:[ids], sub, expect, tracked, again, refs, size, settled:{id:{ok, files, error}}}; jobs = {id: job record}
// -> {title, stage:{index,label,pct}, active, done, failed, error, pictures:[{state, file, src, thumb, kind, live, job, own,
//     repeatable}], refs, size, again}. States: waiting, rendering (live = the latent preview), done, error.
const ENDED=new Set(["done","error","cancelled"]);
function picOf(j,set,id){const f=(set&&Array.isArray(set.files)&&set.files.filter(Boolean)[0])||(isObj(j)&&j.file)||null;
 const rep=isObj(j)&&typeof j.repeatable==="boolean"?j.repeatable:null,base={file:f,job:id,own:id,repeatable:rep,live:null,error:""};
 if(f)return{...base,state:"done"};
 // the job record says it is still running: that wins over a failed answer to the page (a proxy's 5xx on a long request)
 if(isObj(j)&&j.status==="running")return{...base,state:"rendering",live:typeof j.preview==="string"&&j.preview?j.preview:null,stage:jobStage(j)};
 if(set&&set.ok===false)return{...base,state:"error",error:String(set.error||"failed")};
 if(set&&set.ok)return{...base,state:"done"};
 if(isObj(j)&&(j.status==="error"||j.status==="cancelled"))return{...base,state:"error",error:j.status==="cancelled"?"Cancelled":String(j.error||"failed")};
 if(isObj(j)&&j.status==="done")return{...base,state:"done"};
 if(isObj(j)&&j.status==="running")return{...base,state:"rendering",live:typeof j.preview==="string"&&j.preview?j.preview:null,stage:jobStage(j)};
 return{...base,state:"waiting"};}
function omtMini(s,jobs){if(!isObj(s))return null;jobs=isObj(jobs)?jobs:{};
 const st=isObj(s.settled)?s.settled:{},ids=(Array.isArray(s.jobs)?s.jobs:[]).map(String),pics=[];let umb=null,uset=null;
 if(s.sub&&ids.length){const id=ids[0];umb=isObj(jobs[id])?jobs[id]:null;uset=isObj(st[id])?st[id]:null;
  const kOf=j=>+String(j.id).slice(id.length+1)||0;
  const subs=Object.values(jobs).filter(j=>isObj(j)&&typeof j.id==="string"&&j.id.startsWith(id+".")).sort((a,b)=>kOf(a)-kOf(b));
  const files=uset&&Array.isArray(uset.files)?uset.files.filter(Boolean):null;
  if(files&&(files.length||uset.ok===false)){files.forEach(f=>{const sj=subs.find(j=>j.file===f);pics.push({file:f,state:"done",job:id,own:sj?String(sj.id):id,repeatable:null,live:null,error:""});});
   if(!files.length)pics.push({file:null,state:"error",job:id,own:id,repeatable:null,live:null,error:String(uset.error||"failed")});}
  else subs.forEach(j=>{const p=picOf(j,null,id);p.own=String(j.id);pics.push(p);});
  const rep=umb&&typeof umb.repeatable==="boolean"?umb.repeatable:null;pics.forEach(p=>{p.repeatable=rep;});}
 else ids.forEach(id=>pics.push(picOf(jobs[id],isObj(st[id])?st[id]:null,id)));
 const n=Math.max(+s.expect||0,pics.length,1);
 const ended=s.sub?(!!uset||(!!umb&&ENDED.has(umb.status))):pics.length>=n&&pics.every(p=>p.state==="done"||p.state==="error");
 if(ended)for(let k=pics.length-1;k>=0;k--){if(pics[k].state==="waiting"||pics[k].state==="rendering")pics.splice(k,1);}
 while(!ended&&pics.length<n)pics.push({file:null,state:"waiting",job:null,own:null,repeatable:null,live:null,error:""});
 const done=pics.filter(p=>p.state==="done"),bad=pics.filter(p=>p.state==="error"),cur=pics.find(p=>p.state==="rendering");
 const umbErr=s.sub&&!done.length&&umb&&(umb.status==="error"||umb.status==="cancelled")?(umb.status==="cancelled"?"Cancelled":String(umb.error||"failed")):"";
 const error=(bad[0]&&bad[0].error)||umbErr||(uset&&uset.ok===false?String(uset.error||""):"");const total=Math.max(pics.length,1);
 let index=0,label="Queued",pct=0;
 if(ended){if(done.length){index=4;label=bad.length?`Done · ${done.length} of ${done.length+bad.length}`:"Done";pct=100;}
  else{index=Math.max(0,Math.min(3,+s.reached||0));label=error==="Cancelled"?"Cancelled":"Stopped";pct=0;}}
 else{let g;
  if(cur)g=cur.stage;else if(s.sub&&umb&&umb.status==="running")g=done.length?{index:1,label:"Loading model",frac:0}:jobStage(umb);
  else if(s.tracked===false)g={index:2,label:"Working…",frac:0};else g={index:0,label:"Queued",frac:0};
  index=g.index;label=g.label;
  if(total>1){const k=cur?pics.indexOf(cur):Math.min(done.length+bad.length,total-1);label=`Picture ${k+1} of ${total} · ${label}`;}
  pct=Math.min(99,Math.floor(100*(done.length+bad.length+(cur?cur.stage.frac:0))/total));}
 return{title:String(s.title||JOB_TITLE[s.kind]||"Picture"),stage:{index,label,pct},active:!ended,done:ended&&done.length>0,failed:ended&&!done.length,error,
  pictures:pics.map(p=>({state:p.state,file:p.file,src:fileUrl(p.file),thumb:thumbUrl(p.file),kind:VIDEO_RX.test(p.file||"")?"clip":"still",
   live:p.live||null,job:p.job,own:p.own,repeatable:p.repeatable})),
  refs:(Array.isArray(s.refs)?s.refs:[]).filter(u=>typeof u==="string"&&u).slice(0,3),size:Array.isArray(s.size)&&+s.size[0]>0&&+s.size[1]>0?[+s.size[0],+s.size[1]]:null,
  again:s.again!==false};}
const adapters={omtRun,omtJob,omtMini};
/* end adapter */

/* source */
const POLL_MS=2000,RETRY_MS=4000,BACKOFF_MS=10000;
const STATES=(()=>{const D=[["clothed","clothed"],["underwear","in underwear"],["shirt_off","shirt off"],["pants_down","pants down"],["nude","nude"]],
 B=[["flaccid","flaccid"],["semi_erect","semi-erect"],["erect","erect"]],o=[];
 D.forEach(([d,l])=>{o.push([d,l]);if(d==="pants_down"||d==="nude")B.forEach(([b,bl])=>o.push([d+"_"+b,l+", "+bl]));});return o;})();
const SRC={id:null,run:null,gen:0,t:null,fails:0,gone:false,alias:{},live:false};
const stopPoll=()=>{clearTimeout(SRC.t);SRC.t=null;};
function needPoll(){const r=SRC.run;if(!r)return!SRC.gone;
 return ACTIVE.has(r.status)||(r.adjustments||[]).some(a=>isObj(a)&&ACTIVE.has(a.status))||(isLock(r)&&!!r.then_pending)||SRC.fails>0;}
function schedule(ms){stopPoll();if(!SRC.live||document.visibilityState==="hidden")return;SRC.t=setTimeout(poll,ms);}
async function poll(){stopPoll();if(!SRC.live||!SRC.id||document.visibilityState==="hidden")return;
 const id=SRC.id,gen=SRC.gen,ac=new AbortController(),to=setTimeout(()=>ac.abort(),8000);let data=null,status=0;
 try{const res=await window.fetch("/api/film/runs/"+enc(id),{cache:"no-store",signal:ac.signal});status=res.status;
  if(status!==404){if(!res.ok)throw new Error("HTTP "+status);data=await res.json();}}
 catch(e){clearTimeout(to);if(gen!==SRC.gen)return;SRC.fails++;push();schedule(SRC.fails>=3?BACKOFF_MS:RETRY_MS);return;}
 clearTimeout(to);if(gen!==SRC.gen)return;SRC.fails=0;
 if(status===404){SRC.gone=true;push();return;}
 const r=data&&data.run;if(!isObj(r)){schedule(RETRY_MS);return;}
 if(isLock(r)&&r.then_run&&r.then_run!==id){SRC.alias[id]=r.then_run;setRun(r.then_run);R.say("Cast locked: the film started");SRC.t=setTimeout(poll,50);return;}
 SRC.run=r;push();if(needPoll())schedule(POLL_MS);}
function setRun(id){SRC.id=String(id);SRC.run=null;SRC.gen++;SRC.fails=0;SRC.gone=false;}
document.addEventListener("visibilitychange",()=>{if(document.visibilityState==="hidden")stopPoll();else if(SRC.live&&!SRC.t&&needPoll())poll();});
addEventListener("omt:priv",()=>{if(SRC.live&&SRC.run)push();});
function uiOf(){const r=SRC.run;
 const ui={active:false,closeWord:"Close",note:"",noteKind:"",unit:"beat",adjustable:false,host:HOST};
 if(SRC.gone){ui.note="This run is gone (or its stack is hidden).";ui.noteKind="bad";return ui;}
 if(SRC.fails>0){ui.note="Can't reach the server, retrying…";ui.noteKind="off";}
 if(!r){ui.active=true;ui.closeWord="Minimise";return ui;}
 ui.active=ACTIVE.has(r.status);ui.closeWord=ui.active?"Minimise":"Close";ui.unit=isLock(r)?"look":"beat";ui.adjustable=!isLock(r);
 if(!ui.note){
  if(r.status==="error"){ui.note=`Stopped: ${String(r.error||"failed").replace(/\.$/,"")}. Use Try again on a beat.`;ui.noteKind="bad";}
  else if(r.status==="cancelled")ui.note="Cancelled: the stills and clips it finished are kept.";
  else if(r.status==="queued")ui.note=/ahead/.test(r.phase||"")?"Queued: waiting for the film run ahead.":"Queued: waiting for the GPU.";
  else if(r.kind==="adjust"&&r.parent)ui.note=`An adjustment of a film run: it changes only beat ${(+r.beat||0)+1}.`;}
 return ui;}
function push(){if(!SRC.live)return;R.render(SRC.run?omtRun(SRC.run):emptyModel(),uiOf());}
const adjTarget=()=>{const r=SRC.run;return r&&r.kind==="adjust"&&r.parent?r.parent:r&&r.id;};
async function postJ(url,body){let res,d;
 try{res=await window.fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body||{})});d=await res.json().catch(()=>({}));}
 catch(e){return{ok:false,error:"lost connection to the server"};}
 if(res.status===404)return{ok:false,error:"The film run is gone (or its stack is hidden)."};
 if(!d||!d.ok){const dt=d&&d.detail;return{ok:false,error:(d&&typeof d.error==="string"&&d.error)||(typeof dt==="string"&&dt)||(Array.isArray(dt)&&dt.map(x=>x&&x.msg).filter(Boolean).join("; "))||"refused"};}
 return d;}
async function adjust(i,action,opts,confirm){const rid=adjTarget();if(!rid)return{ok:false,error:"no run"};
 const body={beat:i,action,confirm:!!confirm};if(action==="patch"&&opts){body.state=opts.state;if(opts.person!=null&&opts.person!=="")body.person=+opts.person;}
 const d=await postJ("/api/film/runs/"+enc(rid)+"/adjust",body);if(!d.ok)return d;
 const text=((d.estimate||{}).text||"")+(confirm&&d.ahead?` (${d.ahead} run${d.ahead>1?"s":""} ahead of it)`:"");
 if(confirm){SRC.fails=0;stopPoll();setTimeout(poll,400);}
 return{ok:true,text};}
function patchChoices(i){const r=SRC.run;if(!r)return{people:[],states:STATES};
 const ls=isObj(r.lock_summary)&&Array.isArray(r.lock_summary.characters)?r.lock_summary.characters.filter(isObj):[];
 const ppl=ls.map(c=>({id:c.cast_index,name:String(c.name||""),sts:(c.states||[]).filter(s=>isObj(s)&&(s.beats||[]).includes(i))})).filter(p=>p.sts.length);
 const cur=new Set(ppl.flatMap(p=>p.sts.map(s=>s.id)));
 return{people:ppl.map(p=>({id:p.id,name:p.name})),states:STATES,state:(STATES.find(([id])=>!cur.has(id))||STATES[0])[0]};}
async function cancelRun(){const id=SRC.id;if(!id)return{ok:false,error:"no run"};
 const d=await postJ("/api/film/runs/"+enc(id)+"/cancel",{});if(d.ok){stopPoll();setTimeout(poll,300);}return d;}
// the step jobs behind beat i (job ids are not model-fed text)
function jobsOfBeat(i){const r=SRC.run,b=r&&beatsOf(r)[i];if(!b)return[];const o=[],j=isObj(b.job_ids)?b.job_ids:{};
 [["image","Still"],["video","Clip"],["sound","Sound"]].forEach(([k,l])=>{if(j[k])o.push([l,j[k]]);});
 (b.anchors||[]).forEach((a,k)=>{if(isObj(a)&&a.job)o.push([`Anchor still ${k+1}`,a.job]);});
 (b.parts||[]).forEach((p,k)=>{if(isObj(p)&&p.job)o.push([`Part ${k+1} clip`,p.job]);});
 if(r.kind==="adjust"&&isObj(r.patch)&&r.patch.job)o.push(["Patch look",r.patch.job]);return o;}
/* unlocked-only */
// Troubleshooting is unlocked (or hiding is off): the beat panel and the mini panel get "What was sent", read from the job records.
const SEE=()=>!!(window.OMTPriv&&(OMTPriv.unlocked||!OMTPriv.hiding));
async function jobsNow(){let d=null;try{const res=await window.fetch("/api/jobs?preview=0",{cache:"no-store"});if(res.ok)d=await res.json();}catch(e){}
 return d?[...(d.running||[]),...(d.recent||[])]:[];}
function sentOne(j){const s=j.sent;if(!s)return`<span class="sh-why">no record of what was sent</span>`;
 if(typeof window.sentHtml==="function")return window.sentHtml(j);
 const neg=s.negative==null?"(none sent)":String(s.negative).trim()?esc(s.negative):"(blank)";
 return`<div class="sh-why" style="white-space:pre-wrap"><b>Model:</b> ${esc(s.model||"")}\n<b>Prompt:</b> ${esc(s.prompt||"")}\n<b>Negative:</b> ${neg}</div>`;}
function beatTools(i){if(!(window.OMTPriv&&(OMTPriv.unlocked||!OMTPriv.hiding)))return[];
 const js=jobsOfBeat(i);if(!js.length)return[];
 return[{label:"What was sent",html:async()=>{const all=await jobsNow();
  return js.map(([l,id])=>{const j=all.find(x=>x&&x.id===id);
   return`<div class="sh-sj"><b>${esc(l)}</b> ${!j?`<span class="sh-why">· no longer kept on the server</span>`:j.hidden?`<span class="sh-why">· hidden (its stack is locked)</span>`:sentOne(j)}</div>`;}).join("");}}];}
// the mini panel: the job that made the picture it shows (a Library maker's picture is its own sub-job "<job>.<k>")
function miniTools(jid){if(!SEE()||!jid)return[];
 return[{label:"What was sent",html:async()=>{const j=(await jobsNow()).find(x=>x&&x.id===jid);
  return!j?`<p class="sh-why">No longer kept on the server.</p>`:j.hidden?`<p class="sh-why">Hidden (its stack is locked).</p>`:sentOne(j);}}];}
/* end unlocked-only */
// what beat i can be adjusted with (as the retired Production view did): Split when the run makes a movie, is not a lock and the beat is not
// already split; Patch when someone from the cast lock is in the beat
function canDo(i){const r=SRC.run,b=r&&beatsOf(r)[i];if(!b||isLock(r))return{split:false,patch:false};
 return{split:!!r.make_movie&&b.split_state!=="split",patch:patchChoices(i).people.length>0};}
const HOST={cancel:cancelRun,can:canDo,estimate:(i,a,o)=>adjust(i,a,o,false),confirm:(i,a,o)=>adjust(i,a,o,true),patchChoices,
 tools:i=>(typeof beatTools==="function"?beatTools(i):[])};
/* end source */

/* renderer */
const RM=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;
const PHONE=()=>matchMedia("(max-width: 600px)").matches;
const CAN_HOVER=()=>matchMedia("(hover: hover)").matches;
const NO_HOST={cancel:async()=>({ok:false,error:"not connected to a run"}),estimate:async()=>({ok:false,error:"not connected to a run"}),
 confirm:async()=>({ok:false,error:"not connected to a run"}),patchChoices:()=>({people:[],states:[]}),tools:()=>[],
 can:()=>({split:true,patch:true})};   // a fixture shows every button; each answers "not connected to a run"
const ADJ_WORD={retry:"Try again",split:"Split beat",patch:"Patch this beat"};
const STATE_WORD={waiting:"waiting",still:"still made",rendering:"rendering",done:"done",attention:"needs you",error:"failed"};
const VIEWS3=["front","three-quarter","back","three-quarter"];
const V={root:null,model:null,ui:null,open:false,sel:null,seen:null,selAuto:true,ask:null,tool:null,toolHtml:"",popFor:-1,popK:0,popT:null,
 cxAsk:false,cxMsg:"",flagsOn:false,moreOn:false,sigs:{},pvKey:"",lastSweep:0,prevFocus:null,saved:null,stageSay:""};
const Q=s=>V.root.querySelector(s);
const setText=(el,t)=>{if(el&&el.textContent!==t)el.textContent=t;};
const setHTML=(el,h)=>{if(el&&el.__h!==h){el.__h=h;el.innerHTML=h;}};
const host=()=>(V.ui&&V.ui.host)||NO_HOST;
function say(t){if(!V.root||!t)return;const s=Q(".sh-sr");s.textContent="";setTimeout(()=>{s.textContent=t;},30);}

function build(){if(V.root)return;
 const el=document.createElement("div");el.className="show sh-film pn-page";el.hidden=true;
 el.setAttribute("role","dialog");el.setAttribute("aria-modal","true");el.setAttribute("aria-labelledby","sh-title");
 el.innerHTML=`<div class="sh-bar pn-glass">
  <h2 class="sh-ttl" id="sh-title" tabindex="-1"></h2>
  <span class="sh-dots" role="list" aria-label="Stages">${STAGES.map(s=>`<i role="listitem" title="${s}" aria-label="${s}"></i>`).join("")}</span>
  <span class="sh-stg"></span><span class="sh-sp"></span>
  <button type="button" class="sh-pill" data-sh="flags" aria-expanded="false" hidden></button>
  <span class="sh-pct"></span>
  <button type="button" class="sh-btn sh-sm sh-ghost sh-min" data-sh="min">Minimise</button>
  <button type="button" class="sh-btn sh-sm sh-ghost sh-cx" data-sh="cancel">Cancel</button>
  <i class="sh-line" aria-hidden="true"></i></div>
 <div class="sh-refs"><div class="sh-lbl">References</div><div class="sh-slots" role="list" aria-label="References"></div></div>
 <div class="sh-pv"><div class="sh-out"></div><div class="sh-media"></div><div class="sh-scan" aria-hidden="true"></div>
  <button type="button" class="sh-play" data-sh="play" aria-label="Play the movie" hidden><span aria-hidden="true">▶</span></button>
  <div class="sh-note" hidden></div><div class="sh-cap"></div></div>
 <div class="sh-bp"><div class="sh-in pn-glass">
  <div class="sh-hd"><span class="sh-over sh-short"></span><span class="sh-over sh-long"></span>
   <button type="button" class="sh-btn sh-sm sh-ghost sh-pin" data-sh="pin" aria-pressed="false">Pin open</button>
   <button type="button" class="sh-btn sh-sm sh-ghost sh-x" data-sh="fold" aria-label="Close the beats">✕</button></div>
  <div class="sh-list" role="list"></div><div class="sh-det" aria-live="off"></div></div></div>
 <div class="sh-flags pn-glass" role="dialog" aria-label="Changed for you" hidden></div>
 <div class="sh-cxask pn-glass" role="alertdialog" aria-label="Cancel the run" hidden></div>
 <div class="sh-more pn-glass" role="list" hidden></div>
 <div class="sh-pop pn-glass" aria-hidden="true"><span class="sh-vw"></span><div class="sh-fig"></div><div class="sh-nm"></div><div class="sh-meta"></div></div>
 <div class="sh-sr" role="status" aria-live="polite"></div>`;
 document.body.append(el);V.root=el;
 el.addEventListener("click",onClick);el.addEventListener("change",onChange);el.addEventListener("keydown",onKey);
 // the foil follows the pointer, per panel, in percent of that panel's own box (never under reduced-motion)
 el.addEventListener("pointermove",e=>{if(e.pointerType==="touch"||RM())return;const p=e.target.closest&&e.target.closest(".pn-glass,.pn-panel");if(!p)return;
  const r=p.getBoundingClientRect();if(!r.width||!r.height)return;
  p.style.setProperty("--mx",(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*100).toFixed(1)+"%");
  p.style.setProperty("--my",(Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))*100).toFixed(1)+"%");});
 // the beats panel opens on hover (mouse), on focus inside it, when pinned, or when a beat is tapped
 const bp=Q(".sh-bp");
 bp.addEventListener("pointerenter",e=>{if(e.pointerType==="mouse")wide();});bp.addEventListener("pointerleave",e=>{if(e.pointerType==="mouse")setTimeout(wide,0);});
 bp.addEventListener("focusin",wide);bp.addEventListener("focusout",()=>setTimeout(wide,0));
 // reference slots: hover / focus / tap pops the turnaround card
 const slots=Q(".sh-slots");
 slots.addEventListener("pointerover",e=>{const s=e.target.closest(".sh-slot");if(s&&e.pointerType==="mouse"&&!s.contains(e.relatedTarget))slotOn(s,true);});
 slots.addEventListener("pointerout",e=>{const s=e.target.closest(".sh-slot");if(s&&e.pointerType==="mouse"&&!s.contains(e.relatedTarget))slotOn(s,false);});
 slots.addEventListener("focusin",e=>{const s=e.target.closest(".sh-slot");if(s&&!s.__tap)slotOn(s,true);});
 slots.addEventListener("focusout",e=>{const s=e.target.closest(".sh-slot");if(s&&!(e.relatedTarget&&e.relatedTarget.closest&&e.relatedTarget.closest(".sh-more,.sh-pop")))slotOn(s,false);});
 slots.addEventListener("pointerdown",e=>{const s=e.target.closest(".sh-slot");if(s&&e.pointerType!=="mouse"){s.__tap=true;setTimeout(()=>{s.__tap=false;},400);}});
 // a tap anywhere else folds what a tap opened
 document.addEventListener("pointerdown",e=>{if(!V.open)return;const t=e.target;
  if(V.popFor>=0&&!t.closest(".sh-slot,.sh-pop,.sh-more"))hidePop();
  if(V.moreOn&&!t.closest(".sh-slot,.sh-more,.sh-pop"))setMore(false);
  if(V.flagsOn&&!t.closest(".sh-flags,.sh-pill")){V.flagsOn=false;drawFlags();}
  if(bp.classList.contains("open")&&!t.closest(".sh-bp")&&!bp.classList.contains("pin")){bp.classList.remove("open");wide();}},true);
 let rz=null,across=innerWidth;addEventListener("resize",()=>{if(innerWidth!==across){across=innerWidth;V.seen=null;}   // turned, minimised or not: the list looks for the chosen row again
  if(!V.open)return;hidePop();if(V.moreOn)setMore(false);clearTimeout(rz);rz=setTimeout(()=>{V.sigs={};if(V.model)render(V.model,V.ui);},120);});
 document.addEventListener("focusin",e=>{const t0=e.target;
  if(V.open&&!V.root.contains(t0)&&!(t0&&t0.closest&&t0.closest('[aria-modal="true"]'))){const t=Q(".sh-ttl");if(t)t.focus({preventScroll:true});}});}

// ---- opening and closing: the page under the overlay cannot scroll while it shows -------------------------------------
// V.keepPage: the build-up (below) still needs the page on screen to gather it; it calls hidePage() when the gather ends
function show(){build();if(V.open)return;V.open=true;V.root.hidden=false;
 V.prevFocus=document.activeElement;if(!V.keepPage)hidePage();
 const t=Q(".sh-ttl");if(t)t.focus({preventScroll:true});}
// the page's own blocks step aside (display:none keeps their state) so nothing behind the overlay can scroll
function hidePage(){if(V.saved||!V.open)return;
 const de=document.documentElement,kids=[...document.body.children].filter(c=>c!==V.root&&!/^(SCRIPT|STYLE|LINK)$/.test(c.tagName)&&!c.hidden&&getComputedStyle(c).position!=="fixed");
 V.saved={y:scrollY,ov:de.style.overflow,kids:kids.map(c=>[c,c.style.display])};
 kids.forEach(c=>{[c,...c.querySelectorAll("video,audio")].forEach(m=>{if(/^(VIDEO|AUDIO)$/.test(m.tagName)&&!m.paused){try{m.pause();}catch(e){}}});c.style.display="none";});
 de.style.overflow="hidden";}
function hide(){if(!V.root||!V.open)return;if(typeof stopBuild==="function")stopBuild();V.open=false;V.root.hidden=true;hidePop();
 V.root.querySelectorAll("video").forEach(v=>{try{v.pause();}catch(e){}});
 const s=V.saved;
 if(s){s.kids.forEach(([c,d])=>{c.style.display=d;});document.documentElement.style.overflow=s.ov;scrollTo(0,s.y);}V.saved=null;
 const pill=document.getElementById("act-pill");
 if(pill&&!pill.hidden&&pill.focus)pill.focus();else if(V.prevFocus&&document.contains(V.prevFocus)&&V.prevFocus.focus)V.prevFocus.focus();}

// ---- render: everything from the model -----------------------------------------------------------------------------------
function render(model,ui){build();V.model=model||{};V.ui=Object.assign({active:false,closeWord:"Close",note:"",noteKind:"",unit:"beat",adjustable:true},ui||{});
 const m=V.model,u=V.ui;show();
 bar(m,u);refs(m);preview(m,u);beats(m,u);
 if(V.flagsOn)drawFlags();if(V.moreOn)drawMore();
 const st=(m.stage||{}).label||"";if(st&&st!==V.stageSay){const was=V.stageSay;V.stageSay=st;if(was)say(st);}}
const sig=(k,v)=>{const s=JSON.stringify(v);if(V.sigs[k]===s)return false;V.sigs[k]=s;return true;};
function bar(m,u){const st=m.stage||{},idx=Math.max(0,Math.min(4,+st.index||0)),p=Math.max(0,Math.min(100,+st.pct||0)),all=p>=100;
 setText(Q(".sh-ttl"),m.title||"Film");setText(Q(".sh-stg"),st.label||"");setText(Q(".sh-pct"),Math.round(p)+"%");
 Q(".sh-line").style.setProperty("--p",p+"%");
 const noLock=!(m.cast||[]).some(c=>c&&c.look);
 [...Q(".sh-dots").children].forEach((d,i)=>{const c=all||i<idx?"d":i===idx?(u.active?"a":"s"):"";if(d.className!==c)d.className=c;
  const t=STAGES[i]+(i===1&&noLock?": no lock":"")+(c==="d"?" (done)":c==="a"?" (now)":c==="s"?" (stopped here)":" (to do)");if(d.title!==t){d.title=t;d.setAttribute("aria-label",t);}});
 const n=(m.changes||[]).length,pill=Q(".sh-pill");pill.hidden=!n;setText(pill,n?`${n} change${n>1?"s":""}`:"");pill.setAttribute("aria-expanded",V.flagsOn?"true":"false");
 setText(Q(".sh-min"),u.closeWord||"Minimise");Q(".sh-cx").hidden=!u.active;if(!u.active&&V.cxAsk){V.cxAsk=false;drawCx();}
 const note=Q(".sh-note");setText(note,(u.note||"").replace("the Running tab","Activity"));note.hidden=!u.note;note.className="sh-note"+(u.noteKind?" sh-n-"+u.noteKind:"");}
function drawFlags(){const el=Q(".sh-flags"),cs=(V.model&&V.model.changes)||[];el.hidden=!V.flagsOn||!cs.length;
 setHTML(el,`<div class="sh-over sh-warn">Changed for you</div><ul>${cs.map(c=>`<li>${esc(c.text)}</li>`).join("")}</ul><div class="sh-row"><button type="button" class="sh-btn sh-sm sh-ghost" data-sh="flags-x">Close</button></div>`);
 Q(".sh-pill").setAttribute("aria-expanded",V.flagsOn?"true":"false");}
function drawCx(){const el=Q(".sh-cxask");el.hidden=!V.cxAsk&&!V.cxMsg;
 setHTML(el,V.cxMsg?`<p>${esc(V.cxMsg)}</p><div class="sh-row"><button type="button" class="sh-btn sh-sm sh-ghost" data-sh="cx-no">OK</button></div>`
  :`<p><b class="sh-bad">✕</b> Cancel this film? The stills and clips it finished are kept.</p><div class="sh-row"><button type="button" class="sh-btn sh-sm sh-red" data-sh="cx-yes">Yes, cancel it</button><button type="button" class="sh-btn sh-sm sh-ghost" data-sh="cx-no">Keep it going</button></div>`);
 if(!el.hidden){const b=el.querySelector("button");if(b)b.focus();}}

// ---- reference slots: up to 4; more than 4 -> three slots and a "+N" slot that opens a list --------------------------
const MAX_SLOTS=4;
function refs(m){const cast=(m.cast||[]).filter(Boolean),el=Q(".sh-slots");
 Q(".sh-refs").hidden=!cast.length;
 if(!sig("refs",cast))return;
 const many=cast.length>MAX_SLOTS,shown=many?cast.slice(0,MAX_SLOTS-1):cast;
 el.innerHTML=shown.map((c,i)=>{const f=c.face!=null&&isFinite(+c.face)?(+c.face).toFixed(2):"";
  const lab=c.look?`${c.name}: ${c.look}${f?", face match "+f:""}. Show the turnaround`:`${c.name} (no lock)`;
  return`<button type="button" class="sh-slot pn-glass${c.look?"":" sh-nolook"}" role="listitem" data-ci="${i}" aria-label="${esc(lab)}" title="${esc(c.look?c.look:"no lock")}">
   ${c.turn&&c.turn[0]?`<img src="${esc(c.turn[0])}" alt="" decoding="async">`:`<span class="sh-mono" aria-hidden="true">${esc((c.name||"?").trim()[0]||"?")}</span>`}
   ${f?`<span class="sh-ad">${f}</span>`:""}<span class="sh-nm">${esc(c.name)}</span></button>`;}).join("")
  +(many?`<button type="button" class="sh-slot sh-plus pn-glass" role="listitem" data-more="1" aria-expanded="false" aria-label="${cast.length-shown.length} more in the cast">+${cast.length-shown.length}</button>`:"");
 el.querySelectorAll("img").forEach(im=>{im.addEventListener("load",()=>im.classList.add("in"));im.addEventListener("error",()=>{im.hidden=true;});if(im.complete&&im.naturalWidth)im.classList.add("in");});
 if(V.popFor>=cast.length)hidePop();}
function setMore(on){V.moreOn=!!on;if(!on)V.moreByClick=false;drawMore();}
function slotOn(s,on){if(s.dataset.more){if(on&&!V.moreOn)setMore(true);return;}
 const i=+s.dataset.ci;if(on)showPop(i,s);else if(V.popFor===i&&!V.popByClick)hidePop();}
function drawMore(){const el=Q(".sh-more"),cast=((V.model&&V.model.cast)||[]).filter(Boolean),from=MAX_SLOTS-1;
 const plus=Q(".sh-plus");el.hidden=!V.moreOn||!plus;if(plus)plus.setAttribute("aria-expanded",V.moreOn?"true":"false");if(el.hidden)return;
 setHTML(el,cast.slice(from).map((c,k)=>{const f=c.face!=null&&isFinite(+c.face)?(+c.face).toFixed(2):"";
  return`<button type="button" class="sh-mrow" role="listitem" data-ci="${from+k}"${c.look?"":" disabled"}><b>${esc(c.name)}</b><small>${esc(c.look||"no lock")}${f?` · face ${f}`:""}</small></button>`;}).join(""));
 place(el,plus);}
// place a floating card next to the slot (to its right on a PC, under the slots on a phone), inside the screen
function place(el,anchor){const s=V.root.getBoundingClientRect(),r=anchor.getBoundingClientRect(),pw=el.offsetWidth,ph=el.offsetHeight;
 let L,T;if(PHONE()){L=Math.min(r.left-s.left,s.width-pw-8);T=r.bottom-s.top+8;}else{L=r.right-s.left+12;T=Math.min(r.top-s.top-30,s.height-ph-8);}
 el.style.left=Math.max(8,L)+"px";el.style.top=Math.max(8,T)+"px";}
function showPop(i,anchor){const c=((V.model&&V.model.cast)||[])[i];if(!c||!c.look||!(c.turn||[]).length){hidePop();return;}
 const pop=Q(".sh-pop"),fig=pop.querySelector(".sh-fig"),fr=c.turn.filter(Boolean);
 if(V.popFor!==i){fig.innerHTML=fr.map((u,k)=>`<img src="${esc(u)}" alt="" decoding="async" class="${k?"":"show"}">`).join("");
  setText(pop.querySelector(".sh-nm"),c.name);const f=c.face!=null&&isFinite(+c.face)?(+c.face).toFixed(2):"";
  setHTML(pop.querySelector(".sh-meta"),`Look used: ${esc(c.look)}${f?` · face match <b>${f}</b>`:" · no face score yet"}`);}
 pop.classList.add("on");pop.setAttribute("aria-hidden","false");place(pop,anchor||Q(`.sh-slot[data-ci="${i}"]`)||Q(".sh-plus"));
 if(V.popFor===i)return;V.popFor=i;V.popK=0;clearInterval(V.popT);turnFrame();
 if(fr.length>1&&!RM())V.popT=setInterval(()=>{V.popK++;turnFrame();},700);}
function turnFrame(){const pop=Q(".sh-pop"),ims=[...pop.querySelectorAll(".sh-fig img")],n=ims.length;if(!n)return;
 const seq=n>=3?[0,1,2,1]:n===2?[0,1]:[0],k=seq[V.popK%seq.length];ims.forEach((im,j)=>im.classList.toggle("show",j===k));
 const c=((V.model&&V.model.cast)||[])[V.popFor];setText(pop.querySelector(".sh-vw"),n>=3?VIEWS3[V.popK%4]:n===2?VIEWS3[k]:(c&&c.look)||"");}
function hidePop(){if(!V.root)return;clearInterval(V.popT);V.popT=null;V.popFor=-1;V.popByClick=false;const p=Q(".sh-pop");p.classList.remove("on");p.setAttribute("aria-hidden","true");}

// ---- preview: the still developing, then the clip, then the movie with a play button ---------------------------------
function preview(m,u){const pv=Q(".sh-pv"),p=m.preview||{},bs=m.beats||[],key=(p.src||"")+"|"+(p.kind||"");
 const media=Q(".sh-media"),out=Q(".sh-out");
 if(V.pvKey!==key){V.pvKey=key;
  pv.__gone=false;pv.__playing=false;
  if(!p.src){media.innerHTML="";out.hidden=false;}
  else{out.hidden=true;const old=[...media.children];let el;
   if(p.kind==="clip"||p.kind==="movie"){el=document.createElement("video");el.muted=p.kind==="clip";el.playsInline=true;el.preload="metadata";
    if(p.kind==="clip"){el.loop=true;el.autoplay=!RM();}else{const poster=(bs.find(b=>b&&b.still)||{}).still;if(poster)el.poster=poster;}
    const shown=()=>{el.classList.add("on");old.forEach(o=>o.remove());};
    // a movie whose file is gone keeps its poster and says so; a missing clip just leaves the stage as it was
    el.addEventListener("error",()=>{if(p.kind!=="movie"){el.remove();if(!media.children.length)out.hidden=false;return;}pv.__gone=true;el.removeAttribute("src");el.load();Q(".sh-play").hidden=true;
     setHTML(Q(".sh-cap"),"<b>The movie file is no longer on the server</b>");},{once:true});
    if(p.kind==="movie")shown();else el.addEventListener("loadeddata",shown,{once:true});el.src=p.src;
    if(p.kind==="clip"&&!RM()){const q=el.play();if(q&&q.catch)q.catch(()=>{});}}
   else{el=document.createElement("img");el.alt="";el.decoding="async";el.className=RM()?"":"raw";
    el.addEventListener("load",()=>{el.classList.add("on");old.forEach(o=>setTimeout(()=>o.remove(),650));if(!RM()){void el.offsetWidth;setTimeout(()=>el.classList.remove("raw"),80);}},{once:true});
    el.addEventListener("error",()=>{el.remove();if(!media.children.length)out.hidden=false;},{once:true});el.src=p.src;}
   media.append(el);}}
 pv.classList.toggle("movie",p.kind==="movie");Q(".sh-play").hidden=p.kind!=="movie"||!!pv.__playing||!!pv.__gone;
 const total=Math.round(bs.reduce((n,b)=>n+(+(b&&b.seconds)||0),0)),st=m.stage||{};
 let cap;
 if(p.kind==="movie"&&pv.__gone)cap="<b>The movie file is no longer on the server</b>";
 else if(p.kind==="movie")cap=(+st.pct||0)>=100?`<b>Movie ready</b>${total?` · ${total} s`:""} · press to play`:"<b>Stitching</b> the movie";
 else if(!p.src)cap=u.active?esc(st.label||"Starting"):"Nothing made yet";
 else cap=`<b>${esc(st.label||"")}</b>${p.kind==="still"?" · still":p.kind==="clip"?" · clip":p.kind==="live"?" · live":""}`;
 setHTML(Q(".sh-cap"),cap);Q(".sh-cap").hidden=p.kind==="movie"&&!!pv.__playing;setText(out,u.active?"Waiting for the first still":"No pictures yet");
 // the scan line sweeps once each time fresh data arrives while the run is going (no endless loop)
 const run=u.active&&p.kind!=="movie";pv.classList.toggle("run",run);
 if(run&&!RM()&&Date.now()-V.lastSweep>1500){V.lastSweep=Date.now();const sc=Q(".sh-scan");sc.classList.remove("go");void sc.offsetWidth;sc.classList.add("go");}}
function playMovie(){const pv=Q(".sh-pv"),v=pv.querySelector("video");if(!v)return;v.controls=true;pv.__playing=true;Q(".sh-play").hidden=true;Q(".sh-cap").hidden=true;
 const q=v.play();if(q&&q.catch)q.catch(()=>{});v.focus();}

// ---- beats: folded thumbnails with status dots; opens (400 px) over the preview; a sheet on a phone --------------------
function autoSel(bs){if(!bs.length)return null;let i=bs.findIndex(b=>b&&(b.state==="attention"||b.state==="error"));if(i>=0)return i;
 i=bs.findIndex(b=>b&&b.state==="rendering");if(i>=0)return i;i=bs.findIndex(b=>b&&b.state!=="done");return i>=0?i:0;}
// where the list scrolls (a short window): the row comes into view, and nothing moves while it can be seen. false: there is nothing laid out yet
function keepSeen(list,row){if(!row||!list.clientHeight)return false;const a=list.getBoundingClientRect(),b=row.getBoundingClientRect();
 list.scrollTop+=b.bottom>a.bottom?b.bottom-a.bottom:b.top<a.top?b.top-a.top:0;return true;}
function beats(m,u){const bs=m.beats||[],list=Q(".sh-list");
 if(V.want!=null&&V.want<bs.length){V.sel=V.want;V.want=null;V.selAuto=false;if(PHONE()||!CAN_HOVER())Q(".sh-bp").classList.add("open");}
 if(V.selAuto||V.sel==null||V.sel>=bs.length)V.sel=autoSel(bs);
 const unit=u.unit||"beat",total=Math.round(bs.reduce((n,b)=>n+(+(b&&b.seconds)||0),0));
 setText(Q(".sh-short"),`${bs.length} ${unit}${bs.length===1?"":"s"}`);
 setText(Q(".sh-long"),unit==="beat"?`Story · ${bs.length} beat${bs.length===1?"":"s"}${total?` · ${total} s`:""}`:`Cast lock · ${bs.length} look${bs.length===1?"":"s"}`);
 list.classList.toggle("many",bs.length>5);list.classList.toggle("grid",bs.length>8);
 while(list.children.length>bs.length)list.lastElementChild.remove();
 bs.forEach((b,i)=>{let r=list.children[i];b=b||{};
  if(!r){r=document.createElement("button");r.type="button";r.className="sh-brow";r.dataset.i=i;r.setAttribute("role","listitem");
   r.innerHTML=`<span class="sh-th"><img alt="" decoding="async" hidden><span class="sh-n">${i+1}</span><span class="sh-pt" aria-hidden="true"></span><span class="sh-dot" aria-hidden="true"></span></span><span class="sh-inf"><b></b><small></small><span class="sh-st"></span></span>`;
   const im=r.querySelector("img");im.addEventListener("load",()=>{im.hidden=false;});im.addEventListener("error",()=>{im.hidden=true;});list.append(r);}
  if(!sig("b"+i,[b,V.sel===i]))return;
  r.className=`sh-brow sh-${b.state||"waiting"}${b.still?" has":""}${V.sel===i?" sel":""}`;
  const im=r.querySelector("img");if((im.getAttribute("src")||"")!==(b.still||"")){if(b.still)im.src=b.still;else{im.removeAttribute("src");im.hidden=true;}}
  setHTML(r.querySelector(".sh-pt"),b.parts>1?"<i></i>".repeat(Math.min(6,b.parts)):"");
  setText(r.querySelector(".sh-inf b"),b.title||"");setText(r.querySelector(".sh-inf small"),b.line||"");
  const sw=STATE_WORD[b.state]||b.state||"";setText(r.querySelector(".sh-st"),sw);
  r.setAttribute("aria-pressed",V.sel===i?"true":"false");
  r.setAttribute("aria-label",`${unit==="look"?"Look":"Beat"} ${i+1}${b.title?", "+b.title:""}${b.seconds?`, ${Math.round(b.seconds)} seconds`:""}: ${sw}`);});
 Q(".sh-bp").hidden=!bs.length;detail(m,u);wide();if(V.seen!==V.sel&&keepSeen(list,list.children[V.sel]))V.seen=V.sel;}
function checkRow(c){const s=c.ok===true?["✓","sh-ok","passed"]:c.ok===false?["!","sh-warn","missed"]:["…","sh-dim","not yet"];
 return`<div class="sh-ck"><b class="${s[1]}" aria-hidden="true">${s[0]}</b><div><b>${esc(c.label)}</b><span class="sh-sro"> (${s[2]})</span>${c.detail?`<small>${esc(c.detail)}</small>`:""}</div></div>`;}
function askHTML(i){const a=V.ask;if(!a||a.i!==i)return"";const w=ADJ_WORD[a.a]||"Adjust";let h=`<div class="sh-ask" role="group" aria-label="${esc(w)}">`;
 if(a.phase==="pick"){const ch=host().patchChoices(i)||{};
  h+=`<label class="sh-lab">New look<select data-ask="state">${(ch.states||[]).map(([id,l])=>`<option value="${esc(id)}"${a.state===id?" selected":""}>${esc(l)}</option>`).join("")}</select></label>`;
  if((ch.people||[]).length>1)h+=`<label class="sh-lab">Who changes<select data-ask="person">${ch.people.map(p=>`<option value="${esc(p.id)}"${String(a.person)===String(p.id)?" selected":""}>${esc(p.name)}</option>`).join("")}</select></label>`;
  h+=`<div class="sh-row"><button type="button" class="sh-btn sh-sm" data-sh="ask-go">See what it costs</button><button type="button" class="sh-btn sh-sm sh-ghost" data-sh="ask-x">Keep as is</button></div>`;}
 else if(a.phase==="est")h+=`<p class="sh-why">Working out what it costs…</p>`;
 else if(a.phase==="confirm")h+=`<p><b>${esc(w)}, ${a.i+1}:</b> ${esc(a.text||"")}</p><div class="sh-row"><button type="button" class="sh-btn sh-sm sh-leaf" data-sh="ask-ok">Confirm</button><button type="button" class="sh-btn sh-sm sh-ghost" data-sh="ask-x">Keep as is</button></div>`;
 else if(a.phase==="send")h+=`<p class="sh-why">Queuing…</p>`;
 else if(a.phase==="done")h+=`<p><b class="sh-ok">✓</b> Queued${a.text?": "+esc(a.text):""}</p><div class="sh-row"><button type="button" class="sh-btn sh-sm sh-ghost" data-sh="ask-x">OK</button></div>`;
 else if(a.phase==="err")h+=`<p><b class="sh-bad">✕</b> ${esc(a.msg||"refused")}</p><div class="sh-row"><button type="button" class="sh-btn sh-sm sh-ghost" data-sh="ask-x">OK</button></div>`;
 return h+"</div>";}
function detail(m,u){const el=Q(".sh-det"),bs=m.beats||[],i=V.sel,b=i!=null?bs[i]:null;
 const tools=b?(host().tools(i)||[]):[],can=b&&u.adjustable?((host().can||NO_HOST.can)(i)||{}):{};
 if(!sig("det",[b,i,V.ask,V.tool,V.toolHtml,tools.map(t=>t.label),u.adjustable,u.unit,!!(u.host),can]))return;
 if(!b){el.innerHTML=`<p class="sh-why">No beats yet.</p>`;return;}
 const ae=document.activeElement,fa=ae&&el.contains(ae)?(ae.dataset.sh||ae.dataset.ask||ae.dataset.tool||""):"";
 const unit=u.unit==="look"?"Look":"Beat";
 let h=`<div class="sh-over">${unit} ${i+1}${b.seconds?` · ${Math.round(b.seconds)} s`:""}${b.parts>1?` · ${b.parts} parts`:""} · <span class="sh-${b.state}">${esc(STATE_WORD[b.state]||b.state||"")}</span></div>
  <h3 class="sh-dh">${esc(b.title||"")}</h3>${b.line?`<p class="sh-line1">${esc(b.line)}</p>`:""}`;
 const cs=b.checks||[];h+=cs.length?cs.map(checkRow).join(""):`<p class="sh-why">No checks on this ${unit.toLowerCase()}.</p>`;
 h+=`<div class="sh-row sh-acts">${u.adjustable?`<button type="button" class="sh-btn sh-sm sh-leaf" data-sh="adj" data-a="retry">Try again</button>`:""}${can.split?`<button type="button" class="sh-btn sh-sm" data-sh="adj" data-a="split">Split beat</button>`:""}${can.patch?`<button type="button" class="sh-btn sh-sm" data-sh="adj" data-a="patch">Patch this beat</button>`:""}${tools.map((t,k)=>`<button type="button" class="sh-btn sh-sm sh-cyan" data-tool="${k}" aria-expanded="${V.tool===k}">${esc(t.label)}</button>`).join("")}</div>`;
 h+=askHTML(i);if(V.tool!=null&&tools[V.tool])h+=`<div class="sh-tool">${V.toolHtml||`<p class="sh-why">Loading…</p>`}</div>`;
 el.innerHTML=h;
 if(fa){const f=el.querySelector(`[data-sh="${fa}"],[data-ask="${fa}"],[data-tool="${fa}"]`)||el.querySelector(".sh-ask button,.sh-acts button");if(f)f.focus({preventScroll:true});}}
function wide(){if(!V.root)return;const bp=Q(".sh-bp"),hov=CAN_HOVER()&&bp.matches(":hover")&&!PHONE();
 const w=hov||bp.classList.contains("pin")||bp.classList.contains("open")||(bp.contains(document.activeElement)&&!PHONE());
 bp.classList.toggle("wide",w);}
function selectBeat(i){V.sel=i;V.selAuto=false;if(V.ask&&V.ask.i!==i)V.ask=null;V.tool=null;V.toolHtml="";
 const bp=Q(".sh-bp");if(PHONE()||!CAN_HOVER())bp.classList.add("open");if(V.model)beats(V.model,V.ui);wide();
 if(PHONE())Q(".sh-in").scrollTop=0;}
async function ask(phase){const a=V.ask;if(!a)return;const o={state:a.state,person:a.person};
 a.phase=phase==="confirm"?"send":"est";redraw();
 const d=await(phase==="confirm"?host().confirm(a.i,a.a,o):host().estimate(a.i,a.a,o));if(V.ask!==a)return;
 if(!d||!d.ok){a.phase="err";a.msg=(d&&d.error)||"refused";}else if(phase==="confirm"){a.phase="done";a.text=d.text||"";say("Queued");}else{a.phase="confirm";a.text=d.text||"";}
 redraw();}
const redraw=()=>{V.sigs.det=null;if(V.model)detail(V.model,V.ui);};

// ---- events -------------------------------------------------------------------------------------------------------------
function onClick(e){const t=e.target;
 const row=t.closest(".sh-brow");if(row){selectBeat(+row.dataset.i);return;}
 const slot=t.closest(".sh-slot");if(slot){if(slot.dataset.more){if(V.moreOn&&V.moreByClick)setMore(false);else{setMore(true);V.moreByClick=true;}return;}const i=+slot.dataset.ci;
  // a click / tap opens the card (even when hover or focus already did) and keeps it; a second one closes it
  if(V.popFor===i&&V.popByClick)hidePop();else{showPop(i,slot);V.popByClick=V.popFor===i;}return;}
 const mr=t.closest(".sh-mrow");if(mr){showPop(+mr.dataset.ci,Q(".sh-plus"));V.popByClick=true;return;}
 if(t.closest(".sh-pop")){if(RM()||V.popT==null){V.popK++;turnFrame();}return;}   // reduced-motion: tap the card to turn the figure
 const tb=t.closest("[data-tool]");if(tb){const k=+tb.dataset.tool;if(V.tool===k){V.tool=null;V.toolHtml="";redraw();return;}
  V.tool=k;V.toolHtml="";redraw();const tool=(host().tools(V.sel)||[])[k];
  if(tool&&tool.html)Promise.resolve(tool.html()).then(h=>{if(V.tool===k){V.toolHtml=String(h||"");redraw();}}).catch(()=>{if(V.tool===k){V.toolHtml=`<p class="sh-why">Could not load it.</p>`;redraw();}});return;}
 const b=t.closest("[data-sh]");if(!b)return;const k=b.dataset.sh;
 if(k==="min")OMTShow.minimise();
 else if(k==="cancel"){V.cxAsk=true;V.cxMsg="";drawCx();}
 else if(k==="cx-yes"){V.cxAsk=false;V.cxMsg="Cancelling…";drawCx();host().cancel().then(d=>{V.cxMsg=d&&d.ok?"":"Could not cancel: "+((d&&d.error)||"refused");drawCx();if(d&&d.ok)say("Cancelling");});}
 else if(k==="cx-no"){V.cxAsk=false;V.cxMsg="";drawCx();Q(".sh-cx").focus();}
 else if(k==="flags"){V.flagsOn=!V.flagsOn;drawFlags();}
 else if(k==="flags-x"){V.flagsOn=false;drawFlags();Q(".sh-pill").focus();}
 else if(k==="play")playMovie();
 else if(k==="pin"){const bp=Q(".sh-bp"),on=!bp.classList.contains("pin");bp.classList.toggle("pin",on);if(!on)bp.classList.remove("open");
  b.setAttribute("aria-pressed",on?"true":"false");setText(b,on?"Unpin":"Pin open");wide();}
 else if(k==="fold"){const bp=Q(".sh-bp");bp.classList.remove("open","pin");const p=Q(".sh-pin");p.setAttribute("aria-pressed","false");setText(p,"Pin open");
  const r=Q(`.sh-brow[data-i="${V.sel}"]`);if(document.activeElement&&bp.contains(document.activeElement))document.activeElement.blur();wide();if(r&&!PHONE())r.focus({preventScroll:true});}
 else if(k==="adj"){if(V.sel==null)return;const a=b.dataset.a;V.ask={i:V.sel,a,phase:a==="patch"?"pick":"est",state:null,person:null};
  if(a==="patch"){const ch=host().patchChoices(V.sel)||{};V.ask.state=ch.state||((ch.states||[])[0]||[])[0]||null;V.ask.person=(ch.people||[]).length>1?ch.people[0].id:null;redraw();const s=Q('[data-ask="state"]');if(s)s.focus();}
  else ask("estimate");}
 else if(k==="ask-go")ask("estimate");
 else if(k==="ask-ok")ask("confirm");
 else if(k==="ask-x"){V.ask=null;redraw();}}
function onChange(e){const s=e.target.closest("[data-ask]");if(s&&V.ask)V.ask[s.dataset.ask]=s.value;}
function focusables(){return[...V.root.querySelectorAll('button:not([disabled]),a[href],select,video[controls],[tabindex]:not([tabindex="-1"])')].filter(x=>x.offsetParent!==null&&!x.closest("[hidden]"));}
function onKey(e){if(e.key==="Escape"){e.preventDefault();e.stopPropagation();
  if(V.cxAsk||V.cxMsg){V.cxAsk=false;V.cxMsg="";drawCx();return;}
  if(V.ask){V.ask=null;redraw();return;}
  if(V.popFor>=0||V.moreOn){hidePop();setMore(false);return;}
  if(V.flagsOn){V.flagsOn=false;drawFlags();return;}
  const bp=Q(".sh-bp");if(bp.classList.contains("open")||bp.classList.contains("pin")){bp.classList.remove("open","pin");setText(Q(".sh-pin"),"Pin open");Q(".sh-pin").setAttribute("aria-pressed","false");if(bp.contains(document.activeElement))Q(".sh-ttl").focus();wide();return;}
  OMTShow.minimise();return;}
 if(e.key==="Tab"){const f=focusables();if(!f.length){e.preventDefault();return;}const a=f[0],z=f[f.length-1],cur=document.activeElement;
  if(e.shiftKey&&(cur===a||cur===Q(".sh-ttl"))){e.preventDefault();z.focus();}else if(!e.shiftKey&&cur===z){e.preventDefault();a.focus();}return;}
 if((e.key==="ArrowDown"||e.key==="ArrowUp"||e.key==="ArrowRight"||e.key==="ArrowLeft")&&e.target.closest(".sh-brow")){
  const n=+e.target.dataset.i+(e.key==="ArrowDown"||e.key==="ArrowRight"?1:-1),r=Q(`.sh-brow[data-i="${n}"]`);if(r){e.preventDefault();r.focus();}}}
const R={render,say,hide};
/* end renderer */

/* buildup */
// The build-up (spec §2 goal 3, §6.3), ported from the approved mockup's gather / rise / fly helpers. It plays only when the
// caller passes `from` (the user pressed Generate, or Cast Lock's "lock, then film", with that page on screen):
//  1. gather: the page's blocks draw into the middle and fade; the blocks holding the cast stay, smaller (0.56 s)
//  2. rise: a line opens in the centre and rises to the top as the bar (1 s)
//  3. cast: each cast picture flies from its card into its reference slot (FLIP clone, 0.8 s, staggered 0.14 s)
//  4. panels: the preview scales in and the beats panel slides in (0.65 s)
// It never holds up the run (open() has already started polling), a click or Esc jumps to built, Minimise and Cancel
// work during it, and reduced-motion (or a reopen, the pill, a reload, a chained film) goes straight to built.
const BT={gather:560,rise:1000,fly:800,stagger:140,panels:650,panelDelay:120,castWait:1500};
const EASE="cubic-bezier(.2,.8,.2,1)";
const DBG={speed:1,reduce:false};   // OMTShow._speed (2 = half speed) and OMTShow._reduce: for checking the build-up by hand
const BU={on:false,gen:0,anims:[],page:[],flyers:[],timers:[],veil:null,hooked:false};
const dur=ms=>Math.max(0,Math.round(ms*(DBG.speed>0?DBG.speed:1)));
const later=ms=>new Promise(res=>{BU.timers.push(setTimeout(res,dur(ms)));});
const ctr=el=>{const r=el.getBoundingClientRect();return[r.left+r.width/2,r.top+r.height/2];};
const onScreen=el=>{if(!el||!el.isConnected)return false;const r=el.getBoundingClientRect();
 return r.width>0&&r.height>0&&r.bottom>0&&r.right>0&&r.top<innerHeight&&r.left<innerWidth;};
function anim(store,el,kf,opt){const o=Object.assign({fill:"forwards",easing:EASE},opt||{});o.duration=dur(o.duration||0);if(o.delay)o.delay=dur(o.delay);
 const a=el.animate(kf,o);store.push(a);return a.finished.catch(()=>{});}
// reduced-motion, a hidden tab, no `from` on screen, or the show already up: no build-up
function canBuild(from){return!!from&&!RM()&&!DBG.reduce&&!V.open&&document.visibilityState==="visible"&&typeof Element.prototype.animate==="function"&&onScreen(from);}
function gatherSet(from,cast){let els=[...from.children].filter(c=>!/^(SCRIPT|STYLE|LINK)$/.test(c.tagName)&&onScreen(c));
 if(els.length<2)els=[from];
 return els.slice(0,24).map(el=>({el,keep:cast.some(c=>el===c||el.contains(c))}));}
function gather(set,gen){const[cx,cy]=[innerWidth/2,innerHeight/2];
 return Promise.all(set.map(({el,keep})=>{const[x,y]=ctr(el);
  return anim(BU.page,el,[{transform:"none",opacity:1},{transform:`translate(${(cx-x)*.75}px,${(cy-y)*.75}px) scale(${keep?.6:.35})`,opacity:keep?1:0}],{duration:BT.gather});}));}
// a cast picture, cloned where it sits now (after the gather), above the overlay: it waits there, then flies
// (the mini panel passes its own root and list)
function hold(img,root=V.root,list=BU.flyers){const s=root.getBoundingClientRect(),a=img.getBoundingClientRect();if(!a.width||!a.height)return null;
 const c=document.createElement("img");c.src=img.currentSrc||img.src;c.alt="";c.className="sh-flyer";c.setAttribute("aria-hidden","true");
 Object.assign(c.style,{left:(a.left-s.left)+"px",top:(a.top-s.top)+"px",width:a.width+"px",height:a.height+"px"});root.append(c);list.push(c);return c;}
function rise(bar,root=V.root,store=BU.anims){const[,cy]=ctr(root),[,by]=ctr(bar),dy=cy-by;
 return anim(store,bar,[{transform:`translateY(${dy}px) scale(.03,.05)`,opacity:0},{transform:`translateY(${dy}px) scale(1,.05)`,opacity:1,offset:.45},{transform:"none",opacity:1}],{duration:BT.rise});}
function fly(c,to,root=V.root,store=BU.anims){const s=root.getBoundingClientRect(),a=c.getBoundingClientRect(),b=to.getBoundingClientRect();
 if(!b.width||!b.height)return anim(store,c,[{opacity:1},{opacity:0}],{duration:260});
 Object.assign(c.style,{left:(b.left-s.left)+"px",top:(b.top-s.top)+"px",width:b.width+"px",height:b.height+"px"});
 const k=a.height/b.height,dx=(a.left+a.width/2)-(b.left+b.width/2),dy=(a.top+a.height/2)-(b.top+b.height/2);
 return anim(store,c,[{transform:`translate(${dx}px,${dy}px) scale(${k})`},{transform:`translate(${dx*.4}px,${dy*.55-30}px) scale(${(k+1)/2})`,offset:.5},{transform:"none"}],
  {duration:BT.fly,easing:"cubic-bezier(.5,0,.25,1)"});}
// the slot a cast picture lands in: its own, or the "+N" slot for people past the third
function slotFor(i){const s=Q(`.sh-slot[data-ci="${i}"]`)||Q(".sh-plus");return s?[s,s.querySelector("img:not([hidden])")||s]:[null,null];}
function until(ok,ms,gen){return new Promise(res=>{const t0=Date.now();const tick=()=>{if(gen!==BU.gen||ok()||Date.now()-t0>=dur(ms))return res();BU.timers.push(setTimeout(tick,50));};tick();});}
function hookBuild(){if(BU.hooked)return;BU.hooked=true;
 // a click jumps to built; Minimise and Cancel jump to built and then do their job
 V.root.addEventListener("click",e=>{if(!BU.on)return;const act=e.target.closest&&e.target.closest('[data-sh="min"],[data-sh="cancel"]');finish();if(!act){e.preventDefault();e.stopPropagation();}},true);
 document.addEventListener("keydown",e=>{if(BU.on&&e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();finish();}},true);}
// a throw anywhere in the build-up never leaves the regions hidden: it jumps to built
async function buildUp(from,castEls){try{await buildSteps(from,castEls);}catch(e){finish();}}
async function buildSteps(from,castEls){const gen=++BU.gen,root=V.root;BU.on=true;hookBuild();
 root.classList.add("sh-bu","sh-pre");root.setAttribute("aria-busy","true");if(!root.hasAttribute("tabindex"))root.setAttribute("tabindex","-1");
 root.focus({preventScroll:true});
 const veil=document.createElement("div");veil.className="sh-veil";veil.setAttribute("aria-hidden","true");root.prepend(veil);BU.veil=veil;
 // 1. gather
 const vis=castEls.map(onScreen),set=gatherSet(from,castEls.filter((c,i)=>vis[i]));
 anim(BU.anims,veil,[{opacity:0},{opacity:1}],{duration:BT.gather});
 await gather(set,gen);if(gen!==BU.gen)return;
 const held=castEls.map((c,i)=>vis[i]?hold(c):null);
 BU.page.forEach(a=>{try{a.cancel();}catch(e){}});BU.page=[];hidePage();
 root.classList.remove("sh-pre");veil.remove();BU.veil=null;
 // 2. the bar rises
 root.classList.add("sh-b-bar");await rise(Q(".sh-bar"));if(gen!==BU.gen)return;
 // 3. the cast flies into the reference slots (the first poll is usually back by now; wait a little if not)
 root.classList.add("sh-b-cast","sh-fly");
 if(held.some(Boolean)){await until(()=>((V.model&&V.model.cast)||[]).length>0,BT.castWait,gen);if(gen!==BU.gen)return;
  // people with no card on the page (or past the cast pictures it had) show in their slots at once
  root.querySelectorAll(".sh-slot").forEach(s=>{const i=s.dataset.more?MAX_SLOTS-1:+s.dataset.ci;if(!held.slice(i).some(Boolean)||(!s.dataset.more&&!held[i]))s.classList.add("sh-got");});
  await Promise.all(held.map((c,i)=>c?later(i*BT.stagger).then(()=>{if(gen!==BU.gen)return;const[slot,to]=slotFor(i);
   return(slot?fly(c,to):anim(BU.anims,c,[{opacity:1},{opacity:0}],{duration:260})).then(()=>{if(slot)slot.classList.add("sh-got");c.remove();});}):null));
  if(gen!==BU.gen)return;}
 root.classList.remove("sh-fly");
 // 4. the preview scales in, the beats panel slides in
 root.classList.add("sh-b-panels");
 await Promise.all([anim(BU.anims,Q(".sh-pv"),[{opacity:0,transform:"scale(.94)"},{opacity:1,transform:"none"}],{duration:BT.panels}),
  anim(BU.anims,Q(".sh-bp"),[{opacity:0,transform:"translateX(40px)"},{opacity:1,transform:"none"}],{duration:BT.panels,delay:BT.panelDelay})]);
 if(gen!==BU.gen)return;
 finish();}
// stop the build-up where it is and clean up (the page's blocks get their own look back; the overlay keeps no build classes)
function stopBuild(){if(!BU.on)return;BU.on=false;BU.gen++;
 BU.timers.forEach(clearTimeout);BU.timers=[];
 [...BU.page,...BU.anims].forEach(a=>{try{a.cancel();}catch(e){}});BU.page=[];BU.anims=[];
 BU.flyers.forEach(f=>f.remove());BU.flyers=[];if(BU.veil){BU.veil.remove();BU.veil=null;}
 if(V.root){V.root.classList.remove("sh-bu","sh-pre","sh-b-bar","sh-b-cast","sh-b-panels","sh-fly");V.root.removeAttribute("aria-busy");
  V.root.querySelectorAll(".sh-got").forEach(s=>s.classList.remove("sh-got"));}}
// jump to built: the same screen a reopen shows
function finish(){if(!BU.on)return;const had=V.root&&(document.activeElement===V.root||!V.root.contains(document.activeElement));stopBuild();
 if(V.open){hidePage();if(had){const t=Q(".sh-ttl");if(t)t.focus({preventScroll:true});}}}
/* end buildup */

/* mini source */
// OMT glue for the mini panel (spec §2 goal 4, §6.5, §8). One session per generation, or per batch (the same `batch` key:
// later jobs join that panel; the first picture fills the preview and the rest line up as a strip). It polls
// GET /api/jobs?preview=1 (step / total and the live latent preview) only while its panel shows; parked, the activity pill
// carries on and reopens it (reopenMini). The page hands over what its own request answered (settle), so a job that is not
// tracked (Join) or has left the jobs list still finishes. Again: POST /api/jobs/{id}/again?job=<the page's new id>, so
// the panel follows the new job from its first step; a 409 / 404 (or a job the server can't replay) falls back to the
// page re-running its own last request (its resubmit), so no model-fed text reaches the browser for it either.
const MS={list:[],cur:null,t:null,fails:0,live:false,gen:0,jobs:{},lastId:0,seq:0};
// a tracked job the server never lists (the request never opened it: a dropped connection, a 5xx before the job) is lost
// once LOST_MS have passed since both the panel's first good poll and the job joining the panel
const LOST_MS=20000,LOST_TEXT="Lost track of this job. See the Running tab.";
// "<kind[:3]>-<ms % 1e9>", the server's own format (_job_open); never the same twice in one page
function newJobId(kind){let n=Date.now()%1e9;if(n<=MS.lastId&&MS.lastId-n<1e6)n=MS.lastId+1;MS.lastId=n;return`${String(kind||"job").slice(0,3)}-${n}`;}
const owns=(s,jid)=>s.jobs.some(id=>jid===id||jid.startsWith(id+"."));
function sessionOf(jid){jid=String(jid||"");return jid?MS.list.slice().reverse().find(s=>!s.gone&&owns(s,jid))||null:null;}
function trimSessions(){while(MS.list.length>8){const k=MS.list.findIndex(s=>s!==MS.cur);if(k<0)break;MS.list.splice(k,1);}}
const mStopPoll=()=>{clearTimeout(MS.t);MS.t=null;};
function mSchedule(ms){mStopPoll();if(!MS.live||document.visibilityState==="hidden")return;MS.t=setTimeout(mPoll,ms);}
function mModel(){const s=MS.cur;if(!s)return null;const m=omtMini(s,MS.jobs);if(m&&m.active)s.reached=Math.max(+s.reached||0,m.stage.index);return m;}
function mNeedPoll(){const s=MS.cur;if(!s)return false;if(s.againBusy||MS.fails>0)return true;const m=mModel();return!!(m&&m.active&&s.tracked!==false);}
async function mPoll(){mStopPoll();const s=MS.cur;if(!MS.live||!s||document.visibilityState==="hidden")return;
 if(s.tracked===false){mPush();return;}
 const gen=MS.gen,ac=new AbortController(),to=setTimeout(()=>ac.abort(),8000);let d=null;
 try{const res=await window.fetch("/api/jobs?preview=1",{cache:"no-store",signal:ac.signal});if(!res.ok)throw new Error("HTTP "+res.status);d=await res.json();}
 catch(e){clearTimeout(to);if(gen!==MS.gen)return;MS.fails++;mPush();mSchedule(MS.fails>=3?BACKOFF_MS:RETRY_MS);return;}
 clearTimeout(to);if(gen!==MS.gen)return;MS.fails=0;
 const m={};[...((d&&d.recent)||[]),...((d&&d.running)||[])].forEach(j=>{if(isObj(j)&&j.id!=null)m[String(j.id)]=j;});MS.jobs=m;
 mLost(s);mPush();if(mNeedPoll())mSchedule(POLL_MS);}
function mLost(s){const now=Date.now();if(!s.firstOk)s.firstOk=now;
 (s.sub?s.jobs.slice(0,1):s.jobs).forEach(id=>{const st=s.settled[id];
  if(MS.jobs[id]){s.seen[id]=true;if(st&&st.lost){delete s.settled[id];s.lost=false;}return;}   // it turned up after all
  if(s.seen[id]||st)return;
  if(now-Math.max(s.firstOk,s.added[id]||0)>=LOST_MS){s.settled[id]={ok:false,files:[],error:LOST_TEXT,lost:true};s.lost=true;}});}
document.addEventListener("visibilitychange",()=>{if(document.visibilityState==="hidden")mStopPoll();else if(MS.live&&!MS.t&&mNeedPoll())mPoll();});
addEventListener("omt:priv",()=>{if(MS.live)mPush();});
// the job to cancel: a maker's whole job, else the picture rendering now (or the next one waiting)
function runningId(s,m){if(s.sub)return s.jobs[0]||null;const p=m.pictures.find(x=>x.state==="rendering")||m.pictures.find(x=>x.state==="waiting"&&x.job);return p?p.job:null;}
function mPush(){const s=MS.cur;if(!s||!MR.isOpen())return;const m=mModel();if(!m)return;
 const p=m.pictures[MR.selected(m)]||null;
 const ui={sid:s.id,note:"",noteKind:"",againBusy:!!s.againBusy,host:MHOST,
  canAgain:m.again&&!m.active&&!s.againBusy&&!!(p&&p.job)&&(typeof s.resub[p.job]==="function"||p.repeatable!==false),
  canCancel:m.active&&s.tracked!==false&&!!runningId(s,m),tools:m.active||!p||p.state!=="done"?[]:miniTools(p.own||p.job)};
 if(!m.active)s.seenEnd=true;   // the end was on screen: the pill no longer brings this panel back on its own
 if(MS.fails>0){ui.note="Can't reach the server, retrying…";ui.noteKind="off";}
 else if(s.lost){ui.note=LOST_TEXT;ui.noteKind="bad";ui.canAgain=false;}
 else if(s.note){ui.note=s.note;ui.noteKind="bad";}
 else if(m.failed){ui.note=m.error==="Cancelled"?"Cancelled.":`Stopped: ${String(m.error||"failed").replace(/\.$/,"")}.`;ui.noteKind="bad";}
 else if(m.done&&m.error){ui.note=`Some did not finish: ${String(m.error).replace(/\.$/,"")}.`;ui.noteKind="off";}
 else if(s.againBusy&&m.active){ui.note="Making it again…";}
 MR.render(m,ui);}
async function mPost(url,body){try{const res=await window.fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body||{})});
  const d=await res.json().catch(()=>({}));return{status:res.status,d:isObj(d)?d:{}};}
 catch(e){return{status:0,d:{ok:false,error:"lost connection to the server"}};}}
// what the page's own request answered: {ok, file | files, error, cancelled}
function settle(jid,r){const s=sessionOf(jid);if(!s||!isObj(r))return false;jid=String(jid);
 // the server used another id (the page's one was taken): the panel follows that one
 if(typeof r.job==="string"&&r.job&&r.job!==jid&&s.jobs.includes(jid)){const k=s.jobs.indexOf(jid);s.jobs[k]=r.job;s.resub[r.job]=s.resub[jid];
  s.added[r.job]=s.added[jid];jid=r.job;}
 if(r.ok&&r.background)return true;   // taken in: it runs without this page, and the poll follows it
 const files=Array.isArray(r.files)?r.files.filter(f=>typeof f==="string"&&f):typeof r.file==="string"&&r.file?[r.file]:[];
 s.settled[jid]={ok:!!r.ok,files,error:r.ok?"":(r.cancelled?"Cancelled":String(r.error||"failed"))};
 if(s===MS.cur&&MR.isOpen()){mPush();mSchedule(300);}return true;}
// a batch ended (all made, or the page stopped early): the panel stops waiting for more
function endBatch(key){const s=MS.list.find(x=>x.key!=null&&x.key===String(key));if(!s)return;s.key=null;s.expect=Math.max(1,s.jobs.length);if(s===MS.cur)mPush();}
function miniOpen(o){const jid=String(o.jobId||newJobId(o.kind));
 const join=o.batch!=null?MS.list.find(x=>!x.gone&&x.key===String(o.batch)):null;
 if(join){if(!join.jobs.includes(jid)){join.jobs.push(jid);join.added[jid]=Date.now();}if(typeof o.resubmit==="function")join.resub[jid]=o.resubmit;
  join.expect=Math.max(+join.expect||0,+o.expect||0,join.jobs.length);if(join===MS.cur&&MR.isOpen()){mPush();mSchedule(300);}return jid;}
 const s={id:++MS.seq,key:o.batch!=null?String(o.batch):null,kind:String(o.kind||"image"),title:String(o.title||JOB_TITLE[o.kind]||"Picture"),
  jobs:[jid],sub:!!o.sub,expect:Math.max(1,+o.expect||1),tracked:o.tracked!==false,again:o.again!==false,
  refs:(Array.isArray(o.refs)?o.refs:[]).filter(u=>typeof u==="string"&&u).slice(0,3),size:Array.isArray(o.size)?o.size.slice(0,2):null,
  settled:{},resub:{},reached:0,gone:false,note:"",againBusy:false,added:{[jid]:Date.now()},seen:{},firstOk:0,lost:false,seenEnd:false};
 if(typeof o.resubmit==="function")s.resub[jid]=o.resubmit;
 MS.list.push(s);
 // quiet: the page itself shows the render (Make's viewfinder, the makers) and the big panel opens when it is tapped there or on
 // the pill. "Open the big progress panel by itself" (More, this device only) brings back the panel that jumps up.
 let big=false;try{big=localStorage.getItem("omt_bigshow")==="1";}catch(e){}
 if(!MR.isOpen()&&!big){trimSessions();return jid;}
 // one panel at a time: a panel already showing parks on the pill and the new one takes its place, built at once;
 // the build-up plays only when the panel was closed
 const wasOpen=MR.isOpen(),build=!wasOpen&&canMiniBuild(o.from);
 if(wasOpen&&MS.cur)mPark(MS.cur);
 if(V.open)window.OMTShow.minimise();
 MS.cur=s;trimSessions();mShowCur(build?{from:o.from,refEls:o.refEls}:null);return jid;}
// the jobs as last seen by this panel, brought up to date with the page's own poller (activity.js: window.omtJobs), so a
// panel reopened after a while never shows a stale state, and the pill's choice reads current statuses
function pageJobs(){const m={...MS.jobs},d=window.omtJobs;
 if(isObj(d))[...(d.recent||[]),...(d.running||[])].forEach(j=>{if(isObj(j)&&j.id!=null)m[String(j.id)]={...(m[String(j.id)]||{}),...j};});return m;}
function mShowCur(b){MS.live=true;MS.fails=0;MS.gen++;MS.jobs=pageJobs();MR.open(b);mPush();mPoll();}
// park: the panel goes, the session stays (the activity pill brings it back, built)
function mPark(s){if(s&&MS.cur===s&&MR.isOpen()){MS.live=false;mStopPoll();MS.gen++;MR.hide();}}
function reopenMini(ids){ids=(Array.isArray(ids)?ids:ids!=null?[ids]:[]).map(String).filter(Boolean);
 let s=null;for(const id of ids){s=sessionOf(id);if(s)break;}
 // nothing running and no flash naming a job: only a parked panel still going, or one whose end was never on screen
 if(!s&&!ids.length){const js=pageJobs();s=MS.list.slice().reverse().find(x=>{if(x.gone)return false;const m=omtMini(x,js);return!!(m&&(m.active||!x.seenEnd));})||null;}
 if(!s)return false;
 if(MR.isOpen()&&MS.cur===s)return true;
 if(MR.isOpen()&&MS.cur)mPark(MS.cur);
 if(V.open)window.OMTShow.minimise();
 MS.cur=s;mShowCur(null);return true;}
function miniMin(){mPark(MS.cur);if(window.omtJobsKick)window.omtJobsKick(100);}
// Keep: the panel closes; the result stays where the page put it
function miniKeep(){const s=MS.cur;if(s)s.gone=true;mPark(s);if(window.omtJobsKick)window.omtJobsKick(100);}
// Open in Library: the Library tab, with the viewer on what this panel made
function miniLibrary(){const m=mModel();if(!m)return;const fs=m.pictures.filter(p=>p.state==="done"&&p.file),cur=m.pictures[MR.selected(m)];
 const at=Math.max(0,fs.indexOf(cur));miniKeep();location.hash="#/library";
 if(fs.length)setTimeout(()=>{if(typeof window.openViewer==="function")window.openViewer(fs.map(p=>({src:p.src,file:p.file,id:"s:"+p.file,kind:p.kind==="clip"?"video":"image"})),at,{});},450);}
async function miniCancel(){const s=MS.cur,m=mModel();if(!s||!m)return;const id=runningId(s,m);if(!id)return;
 const r=await mPost("/api/jobs/"+enc(id)+"/cancel",{});s.note=r.d.ok?"":"Could not cancel: "+(r.d.error||"refused");MR.say(r.d.ok?"Cancelling":"");mPush();mSchedule(400);}
// Again (R4: the same request, a new seed) on the picture the panel shows (a maker's whole job). The server replays it by
// job id; a 409 / 404, or a job it can't replay (repeatable false: uploaded pictures), goes to the page's resubmit instead.
async function miniAgain(){const s=MS.cur,m=mModel();if(!s||!m||s.againBusy)return;
 const p=m.pictures[MR.selected(m)]||m.pictures.find(x=>x.job)||null,old=s.sub?s.jobs[0]:p&&p.job;if(!old)return;
 const resubmit=s.resub[old]||null;let nid=newJobId(s.kind);
 Object.assign(s,{againBusy:true,jobs:[nid],expect:s.sub?s.expect:1,settled:{},note:"",reached:0,key:null,lost:false,seen:{},seenEnd:false});s.resub[nid]=resubmit;s.added[nid]=Date.now();
 MR.again();MR.say("Making it again");MS.live=true;mPush();mSchedule(600);
 const viaPage=async()=>{if(typeof resubmit!=="function")return{ok:false,error:"this one can't be made again from here: make it again on its page"};
  try{return await resubmit(nid);}catch(e){return e instanceof TypeError?null:{ok:false,error:"the server answered with an error"};}};   // null: the connection dropped; the job may still be running
 let d;
 if(p&&p.repeatable===false&&typeof resubmit==="function")d=await viaPage();
 else{const r=await mPost("/api/jobs/"+enc(old)+"/again?job="+enc(nid)+"&background=1",{});
  if(r.status===409||r.status===404){const n2=newJobId(s.kind);if(s.jobs[0]===nid){s.jobs=[n2];s.added[n2]=Date.now();s.resub[n2]=resubmit;}nid=n2;d=await viaPage();}
  else if(r.status===0)d=null;else d=r.d;}
 s.againBusy=false;
 if(d&&d.job&&String(d.job)!==nid&&s.jobs[0]===nid)s.jobs=[String(d.job)];   // the server picked its own id
 if(!(d&&settle(s.jobs[0],d))&&s===MS.cur){mPush();mSchedule(POLL_MS);}}
const MHOST={min:miniMin,keep:miniKeep,again:miniAgain,library:miniLibrary,cancel:miniCancel};
/* end mini source */

/* mini renderer */
// The mini panel (spec §6.2, §6.5; mockup "Mini show"): a centred panel, max 960 × 640 (full screen on a phone), over a
// dimmed page. Unlike film mode it never hides the page and traps no focus (aria-modal="false"): a click on the dimmed
// page, Esc or Minimise parks it on the activity pill and the page stays usable. Bar 52 px; a 96 px reference column only
// when the generation has a reference; the preview shows an outline of the picture (its size) with a scan line, the live
// latent preview while it renders, and the picture developing out of a blur when it lands; a batch lines up under it as a
// strip. Done: Keep / Again / Open in Library. It reads only the model and calls the source's hooks (ui.host).
const M={root:null,open:false,model:null,ui:null,sid:null,sel:null,selAuto:true,pvKey:"",stripSig:"",refSig:"",actSig:"",
 tool:null,toolHtml:"",prevFocus:null,lastSweep:0,aspect:null,idxSay:-1,instant:false};
const MB={on:false,gen:0,anims:[],page:[],flyers:[],timers:[],hooked:false};
const NO_MHOST={min(){},keep(){},again(){},library(){},cancel(){}};
const MSTATE={waiting:"waiting",rendering:"rendering",done:"done",error:"failed"};
const Q2=s=>M.root.querySelector(s);
const mhost=()=>(M.ui&&M.ui.host)||NO_MHOST;
function mSay(t){if(!M.root||!t)return;const s=Q2(".sh-sr");s.textContent="";setTimeout(()=>{s.textContent=t;},30);}
function mBuildDom(){if(M.root)return;
 const el=document.createElement("div");el.className="show sh-mini shm-noref";el.hidden=true;
 el.innerHTML=`<div class="shm-dim" aria-hidden="true"></div>
 <div class="shm-panel pn-page" role="dialog" aria-modal="false" aria-labelledby="shm-title">
  <div class="shm-bar pn-glass">
   <h2 class="shm-ttl" id="shm-title" tabindex="-1"></h2>
   <span class="shm-dots" role="list" aria-label="Stages">${MSTAGES.map(s=>`<i role="listitem" title="${s}" aria-label="${s}"></i>`).join("")}</span>
   <span class="shm-stg"></span><span class="shm-sp"></span><span class="shm-pct"></span>
   <button type="button" class="sh-btn sh-sm sh-ghost shm-min" data-m="min">Minimise</button>
   <i class="shm-line" aria-hidden="true"></i></div>
  <div class="shm-refs" role="list" aria-label="References"></div>
  <div class="shm-pv">
   <div class="shm-stage"><div class="shm-out"><span class="shm-sz"></span><div class="shm-media"></div><div class="shm-scan" aria-hidden="true"></div></div>
    <div class="shm-note" hidden></div><div class="shm-cap" hidden></div><div class="shm-acts"></div></div>
   <div class="shm-strip" role="list" aria-label="Pictures" hidden></div>
   <div class="shm-tool" hidden></div></div></div>
 <div class="sh-sr" role="status" aria-live="polite"></div>`;
 document.body.append(el);M.root=el;
 el.addEventListener("click",mClick);
 // a click on the dimmed page parks the panel (the page stays usable)
 el.querySelector(".shm-dim").addEventListener("pointerdown",e=>{e.preventDefault();if(MB.on)mFinish();mhost().min();});
 // the foil follows the pointer, per panel, in percent of that panel's own box (never under reduced-motion or touch)
 el.addEventListener("pointermove",e=>{if(e.pointerType==="touch"||RM())return;const p=e.target.closest&&e.target.closest(".pn-glass");if(!p)return;
  const r=p.getBoundingClientRect();if(!r.width||!r.height)return;
  p.style.setProperty("--mx",(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*100).toFixed(1)+"%");
  p.style.setProperty("--my",(Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))*100).toFixed(1)+"%");});
 let rz=null;addEventListener("resize",()=>{if(!M.open)return;clearTimeout(rz);rz=setTimeout(fitOut,80);});
 // Esc: jumps to built during the build-up, else parks the panel; another dialog holding the focus (the viewer) keeps its key
 addEventListener("keydown",e=>{if(!M.open||e.key!=="Escape"||V.open)return;const a=document.activeElement;
  if(a&&a!==document.body&&!M.root.contains(a))return;
  e.preventDefault();e.stopImmediatePropagation();if(MB.on)mFinish();else mhost().min();},true);}
function mOpenPanel(b){mBuildDom();if(M.open)return;M.open=true;M.instant=true;M.root.hidden=false;
 const a=document.activeElement;M.prevFocus=a&&!M.root.contains(a)?a:M.prevFocus;
 const t=Q2(".shm-ttl");if(t)t.focus({preventScroll:true});
 if(b&&b.from)mBuild(b.from,(Array.isArray(b.refEls)?b.refEls:[]).filter(el=>el&&el.nodeType===1&&el.tagName==="IMG"));
 requestAnimationFrame(fitOut);}
function mHidePanel(){if(!M.root||!M.open)return;mStop();M.open=false;M.root.hidden=true;M.tool=null;M.toolHtml="";M.actSig="";M.pvKey="";M.stripSig="";
 M.root.querySelectorAll("video").forEach(v=>{try{v.pause();}catch(e){}});
 const a=document.activeElement,pill=document.getElementById("act-pill");
 if(!a||a===document.body||M.root.contains(a)){
  if(pill&&!pill.hidden&&pill.focus)pill.focus({preventScroll:true});
  else if(M.prevFocus&&M.prevFocus!==document.body&&document.contains(M.prevFocus)&&M.prevFocus.focus)M.prevFocus.focus({preventScroll:true});
  if(a&&M.root.contains(document.activeElement))a.blur();}}
function mReset(){M.sel=null;M.selAuto=true;M.pvKey="";M.stripSig="";M.refSig="";M.actSig="";M.tool=null;M.toolHtml="";M.aspect=null;M.idxSay=-1;
 if(M.root){Q2(".shm-media").innerHTML="";Q2(".shm-strip").innerHTML="";Q2(".shm-refs").innerHTML="";}}
// Again: the same panel follows a new job (the references stay)
function mAgainReset(){M.sel=null;M.selAuto=true;M.pvKey="";M.stripSig="";M.actSig="";M.tool=null;M.toolHtml="";M.idxSay=-1;if(M.root)Q2(".shm-media").innerHTML="";}
function mSelected(m){const ps=(m&&m.pictures)||[];if(!ps.length)return 0;
 if(!M.selAuto&&M.sel!=null&&M.sel<ps.length)return M.sel;
 let i=ps.findIndex(p=>p.state==="done");if(i<0)i=ps.findIndex(p=>p.state==="rendering");if(i<0)i=ps.findIndex(p=>p.state==="error");return i<0?0:i;}

function mRender(m,ui){mBuildDom();M.model=m||{};M.ui=ui||{};m=M.model;
 if(M.ui.sid!==M.sid){M.sid=M.ui.sid;mReset();}
 const st=m.stage||{},idx=Math.max(0,Math.min(4,+st.index||0)),p=Math.max(0,Math.min(100,+st.pct||0));
 setText(Q2(".shm-ttl"),m.title||"Picture");setText(Q2(".shm-stg"),st.label||"");setText(Q2(".shm-pct"),Math.round(p)+"%");
 Q2(".shm-line").style.setProperty("--p",p+"%");
 [...Q2(".shm-dots").children].forEach((d,i)=>{const c=m.done||i<idx?"d":i===idx?(m.active?"a":"s"):"";if(d.className!==c)d.className=c;
  const t=MSTAGES[i]+(c==="d"?" (done)":c==="a"?" (now)":c==="s"?" (stopped here)":" (to do)");if(d.title!==t){d.title=t;d.setAttribute("aria-label",t);}});
 mRefs(m.refs||[]);
 const sel=mSelected(m),pic=(m.pictures||[])[sel]||null;
 mMedia(pic,m);M.instant=false;mStrip(m,sel);mActs(m,M.ui);
 const note=Q2(".shm-note");setText(note,M.ui.note||"");note.hidden=!M.ui.note;note.className="shm-note"+(M.ui.noteKind?" sh-n-"+M.ui.noteKind:"");
 const n=(m.pictures||[]).length,cap=Q2(".shm-cap"),ct=n>1?`Picture ${sel+1} of ${n}${pic?" · "+MSTATE[pic.state]:""}`:"";setText(cap,ct);cap.hidden=!ct;
 // the scan line sweeps once each time fresh data arrives while it renders (no endless loop)
 const pv=Q2(".shm-pv");pv.classList.toggle("run",!!m.active);
 if(m.active&&!RM()&&!MB.on&&Date.now()-M.lastSweep>1500){M.lastSweep=Date.now();const sc=Q2(".shm-scan");sc.classList.remove("go");void sc.offsetWidth;sc.classList.add("go");}
 const say=m.done?"Done":m.failed?(st.label||"Stopped"):idx;if(say!==M.idxSay){const was=M.idxSay;M.idxSay=say;if(was!==-1)mSay(typeof say==="string"?say:(st.label||""));}
 fitOut();}
function mRefs(refs){const el=Q2(".shm-refs"),sig=JSON.stringify(refs);M.root.classList.toggle("shm-noref",!refs.length);if(sig===M.refSig)return;M.refSig=sig;
 el.innerHTML=refs.map((u,i)=>`<div class="shm-slot pn-glass" role="listitem"><img src="${esc(u)}" alt="" decoding="async"><span class="shm-nm">${refs.length>1?(i?"Reference "+(i+1):"Base"):"Reference"}</span></div>`).join("");
 el.querySelectorAll("img").forEach(im=>{const on=()=>im.classList.add("in");im.addEventListener("load",on);im.addEventListener("error",()=>{im.hidden=true;});if(im.complete&&im.naturalWidth)on();});}
function mAspect(a){if(isFinite(a)&&a>0&&Math.abs((M.aspect||0)-a)>.01){M.aspect=a;fitOut();}}
// the outline keeps the picture's shape (its size, then the real picture's) and fills the stage without scrolling
const ACT_BAND=58;   // the mini's bottom band: Keep / Again / Open in Library (Cancel) and the caption sit there, never on the picture
function fitOut(){if(!M.root||!M.open)return;const stg=Q2(".shm-stage"),out=Q2(".shm-out"),r=stg.getBoundingClientRect();if(!r.width||!r.height)return;
 const m=M.model||{},a=M.aspect||(m.size?m.size[0]/m.size[1]:4/5),pad=10;let w=r.width-pad*2,h=w/a;if(h>r.height-pad-ACT_BAND){h=r.height-pad-ACT_BAND;w=h*a;}
 out.style.width=Math.max(40,Math.floor(w))+"px";out.style.height=Math.max(40,Math.floor(h))+"px";out.style.marginBottom=(ACT_BAND-pad)+"px";}
function mMedia(p,m){const media=Q2(".shm-media"),size=m.size;
 setText(Q2(".shm-sz"),size?`${size[0]} × ${size[1]}`:(p&&p.state==="error"?"Not made":""));
 const key=p&&p.state==="done"&&p.src?"f|"+p.src:p&&p.state==="rendering"&&p.live?"l|"+(p.own||p.job||""):"";
 if(key!==M.pvKey){M.pvKey=key;const old=[...media.children],drop=()=>old.forEach(o=>o.remove());
  if(!key)drop();
  else if(key[0]==="l"){const im=document.createElement("img");im.alt="";im.className="live on";im.src=p.live;media.append(im);drop();}
  else if(p.kind==="clip"){const v=document.createElement("video");v.muted=true;v.loop=true;v.playsInline=true;v.preload="metadata";v.autoplay=!RM();
   v.addEventListener("loadeddata",()=>{v.classList.add("on");if(v.videoWidth)mAspect(v.videoWidth/v.videoHeight);drop();},{once:true});
   v.addEventListener("error",()=>{v.remove();},{once:true});v.src=p.src;media.append(v);if(!RM()){const q=v.play();if(q&&q.catch)q.catch(()=>{});}}
  else{const im=document.createElement("img"),dev=!RM()&&!M.instant;im.alt="";im.decoding="async";im.className=dev?"raw":"";
   // the picture develops out of a blur when it lands (built at once on a reopen or under reduced-motion)
   im.addEventListener("load",()=>{if(im.naturalWidth)mAspect(im.naturalWidth/im.naturalHeight);im.classList.add("on");old.forEach(o=>setTimeout(()=>o.remove(),650));
    if(dev){void im.offsetWidth;setTimeout(()=>im.classList.remove("raw"),80);}},{once:true});
   im.addEventListener("error",()=>{im.remove();},{once:true});im.src=p.src;media.append(im);}}
 else if(key&&key[0]==="l"){const im=media.querySelector("img.live");if(im&&im.getAttribute("src")!==p.live)im.src=p.live;}
 Q2(".shm-out").classList.toggle("has",!!key);}
function mStrip(m,sel){const el=Q2(".shm-strip"),ps=m.pictures||[];el.hidden=ps.length<2;Q2(".shm-pv").classList.toggle("batch",ps.length>1);
 if(ps.length<2){if(el.innerHTML)el.innerHTML="";M.stripSig="";return;}
 const sig=JSON.stringify([sel,ps.map(p=>[p.state,p.thumb,p.kind,p.state==="rendering"&&!!p.live])]);
 if(sig!==M.stripSig){M.stripSig=sig;const ae=document.activeElement,fk=ae&&el.contains(ae)?ae.dataset.k:null;
  el.innerHTML=ps.map((p,k)=>`<button type="button" class="shm-th sh-${p.state}${k===sel?" sel":""}" role="listitem" data-k="${k}" aria-pressed="${k===sel}" aria-label="Picture ${k+1}: ${MSTATE[p.state]||p.state}">${
   p.state==="done"&&p.thumb?(p.kind==="clip"?`<video src="${esc(p.thumb)}#t=0.5" muted preload="metadata"></video>`:`<img src="${esc(p.thumb)}" alt="" decoding="async">`)
   :p.state==="rendering"&&p.live?`<img class="lv" alt="">`:""}<span class="shm-k">${k+1}</span><span class="shm-dot" aria-hidden="true"></span></button>`).join("");
  if(fk!=null){const f=el.querySelector(`[data-k="${fk}"]`);if(f)f.focus({preventScroll:true});}}
 el.querySelectorAll(".shm-th").forEach((b,k)=>{const lv=b.querySelector("img.lv"),p=ps[k];if(lv&&p&&p.live&&lv.getAttribute("src")!==p.live)lv.src=p.live;});}
function mActs(m,u){const tools=u.tools||[],has=(m.pictures||[]).some(x=>x.state==="done"&&x.file);
 const sig=JSON.stringify([m.active,m.done,m.failed,u.canAgain,u.canCancel,u.againBusy,has,tools.map(t=>t.label),M.tool,M.toolHtml]);
 const tl=Q2(".shm-tool"),open=M.tool!=null&&tools[M.tool];tl.hidden=!open;if(open)setHTML(tl,M.toolHtml||`<p class="sh-why">Loading…</p>`);
 if(sig===M.actSig)return;M.actSig=sig;const el=Q2(".shm-acts"),ae=document.activeElement,fa=ae&&el.contains(ae)?(ae.dataset.m||ae.dataset.mtool||""):"";
 let h="";
 if(m.active){if(u.canCancel)h+=`<button type="button" class="sh-btn sh-sm sh-ghost sh-red" data-m="cancel">Cancel</button>`;}
 else{if(m.done)h+=`<button type="button" class="sh-btn sh-sm sh-leaf" data-m="keep">Keep</button>`;
  if(u.canAgain)h+=`<button type="button" class="sh-btn sh-sm" data-m="again">Again</button>`;
  if(has)h+=`<button type="button" class="sh-btn sh-sm sh-ghost" data-m="lib">Open in Library</button>`;
  if(!m.done)h+=`<button type="button" class="sh-btn sh-sm sh-ghost" data-m="close">Close</button>`;
  h+=tools.map((t,k)=>`<button type="button" class="sh-btn sh-sm sh-cyan" data-mtool="${k}" aria-expanded="${M.tool===k}">${esc(t.label)}</button>`).join("");}
 el.innerHTML=h;el.classList.toggle("on",!!h);
 if(fa){const f=el.querySelector(`[data-m="${fa}"],[data-mtool="${fa}"]`)||el.querySelector("button");if(f)f.focus({preventScroll:true});}}
function mClick(e){const t=e.target;
 const th=t.closest(".shm-th");if(th){M.sel=+th.dataset.k;M.selAuto=false;M.tool=null;M.toolHtml="";if(M.model)mRender(M.model,M.ui);return;}
 const tb=t.closest("[data-mtool]");if(tb){const k=+tb.dataset.mtool,tools=(M.ui&&M.ui.tools)||[];
  if(M.tool===k){M.tool=null;M.toolHtml="";}else{M.tool=k;M.toolHtml="";const tool=tools[k];
   if(tool&&tool.html)Promise.resolve(tool.html()).then(h=>{if(M.tool===k){M.toolHtml=String(h||"");if(M.model)mActs(M.model,M.ui);}})
    .catch(()=>{if(M.tool===k){M.toolHtml=`<p class="sh-why">Could not load it.</p>`;if(M.model)mActs(M.model,M.ui);}});}
  if(M.model)mActs(M.model,M.ui);return;}
 const b=t.closest("[data-m]");if(!b)return;const k=b.dataset.m,h=mhost();
 if(k==="min")h.min();else if(k==="keep"||k==="close")h.keep();else if(k==="again")h.again();else if(k==="lib")h.library();else if(k==="cancel")h.cancel();}

// ---- the mini build-up (spec §2 goal 4, mockup "Mini show"), with the film's timings (BT): the Generate button draws into
// the middle and folds away (0.56 s), the bar opens as a line there and rises (1 s), each reference picture drops into its
// slot (0.8 s, staggered 0.14 s), the outline of the picture scales in with its scan line (0.65 s). Never holds up the job
// (the request is already on its way), a click or Esc jumps to built, Minimise works during it.
function canMiniBuild(from){return!!from&&!RM()&&!DBG.reduce&&!M.open&&document.visibilityState==="visible"&&typeof Element.prototype.animate==="function"&&onScreen(from);}
const mLater=ms=>new Promise(res=>{MB.timers.push(setTimeout(res,dur(ms)));});
function mHook(){if(MB.hooked)return;MB.hooked=true;
 M.root.addEventListener("click",e=>{if(!MB.on)return;const act=e.target.closest&&e.target.closest('[data-m="min"]');mFinish();if(!act){e.preventDefault();e.stopPropagation();}},true);}
async function mBuild(from,refEls){try{await mBuildSteps(from,refEls);}catch(e){mFinish();}}
async function mBuildSteps(from,refEls){const gen=++MB.gen,root=M.root,panel=Q2(".shm-panel");MB.on=true;mHook();
 root.classList.add("shm-bu","shm-pre");root.setAttribute("aria-busy","true");
 // 1. gather: Generate draws into the middle and folds away; the reference pictures on the page come along, smaller
 const vis=refEls.map(onScreen),keep=refEls.filter((c,i)=>vis[i]),[cx,cy]=ctr(panel);
 anim(MB.anims,Q2(".shm-dim"),[{opacity:0},{opacity:1}],{duration:BT.gather});
 anim(MB.anims,panel,[{opacity:0},{opacity:1}],{duration:BT.gather});
 await Promise.all([from,...keep].filter(onScreen).map(el=>{const[x,y]=ctr(el),k=el!==from;
  return anim(MB.page,el,[{transform:"none",opacity:1},{transform:`translate(${(cx-x)*.75}px,${(cy-y)*.75}px) scale(${k?.6:.35})`,opacity:k?1:0}],{duration:BT.gather});}));
 if(gen!==MB.gen)return;
 const held=refEls.map((c,i)=>vis[i]?hold(c,root,MB.flyers):null);
 MB.page.forEach(a=>{try{a.cancel();}catch(e){}});MB.page=[];root.classList.remove("shm-pre");
 // 2. the bar rises
 root.classList.add("shm-b-bar");await rise(Q2(".shm-bar"),panel,MB.anims);if(gen!==MB.gen)return;
 // 3. each reference picture drops into its slot: it flies from where it gathered, or drops in from above
 const slots=[...root.querySelectorAll(".shm-slot")];
 if(slots.length){root.classList.add("shm-b-ref");
  await Promise.all(slots.map((sl,i)=>mLater(i*BT.stagger).then(()=>{if(gen!==MB.gen)return;const c=held[i],to=sl.querySelector("img:not([hidden])")||sl;
   if(c)return fly(c,to,root,MB.anims).then(()=>{sl.classList.add("shm-got");c.remove();});
   sl.classList.add("shm-got");
   return anim(MB.anims,sl,[{transform:"translateY(-60px) scale(1.12)",opacity:0},{opacity:1,offset:.6},{transform:"none",opacity:1}],{duration:BT.fly,easing:"cubic-bezier(.2,.9,.25,1.15)"});})));
  if(gen!==MB.gen)return;}
 MB.flyers.forEach(f=>f.remove());MB.flyers=[];
 // 4. the outline of the picture scales in with its scan line
 root.classList.add("shm-b-pv");fitOut();const sc=Q2(".shm-scan");sc.classList.remove("go");void sc.offsetWidth;sc.classList.add("go");M.lastSweep=Date.now();
 await anim(MB.anims,Q2(".shm-pv"),[{opacity:0,transform:"scale(.94)"},{opacity:1,transform:"none"}],{duration:BT.panels});
 if(gen!==MB.gen)return;mFinish();}
function mStop(){if(!MB.on)return;MB.on=false;MB.gen++;MB.timers.forEach(clearTimeout);MB.timers=[];
 [...MB.page,...MB.anims].forEach(a=>{try{a.cancel();}catch(e){}});MB.page=[];MB.anims=[];MB.flyers.forEach(f=>f.remove());MB.flyers=[];
 if(M.root){M.root.classList.remove("shm-bu","shm-pre","shm-b-bar","shm-b-ref","shm-b-pv");M.root.removeAttribute("aria-busy");
  M.root.querySelectorAll(".shm-got").forEach(s=>s.classList.remove("shm-got"));}}
// jump to built: the same panel a reopen shows
function mFinish(){if(!MB.on)return;mStop();if(M.open){fitOut();const t=Q2(".shm-ttl");if(t&&!M.root.contains(document.activeElement))t.focus({preventScroll:true});}}
const MR={render:mRender,open:mOpenPanel,hide:mHidePanel,isOpen:()=>M.open,selected:mSelected,again:mAgainReset,say:mSay};
/* end mini renderer */

// ---- public API -----------------------------------------------------------------------------------------------------------
// open({mode:'film', runId, from?, cast?, follow?})
//  from   the element the build-up gathers (the film page / form); omitted -> straight to built (pill, reload, chained film)
//  cast   the cast pictures on that page, in the run's cast order: each flies into its reference slot
//  follow true: only when the show is already up on lockRun (or on this run): a chained film; a minimised show stays on the pill
function startBuild(opts){build();if(!canBuild(opts.from))return false;V.keepPage=true;show();V.keepPage=false;
 buildUp(opts.from,(Array.isArray(opts.cast)?opts.cast:[]).filter(el=>el&&el.nodeType===1));return true;}
// open({mode:'mini', jobId, kind, title?, refs?, size?, from?, refEls?, batch?, expect?, sub?, tracked?, again?, resubmit?})
//  jobId    the id the page sends as `job` (OMTShow.newJobId(kind)); returns it
//  refs     reference picture URLs (Remix base, I2V source, a maker's pictures): the 96 px column; none -> no column
//  size     [w,h] of the picture being made (the outline); from / refEls: the Generate button and the reference <img>s on
//           the page (the build-up gathers them; it plays only when no mini panel is showing)
//  batch    a key shared by the jobs of one batch (they line up in one panel); endBatch(key) when the page's loop ends
//  sub      a Library maker: its pictures are the sub-jobs "<jobId>.<k>" (expect = how many)
//  tracked  false: no job record to follow (Join): the panel waits for settle(jobId, response)
//  resubmit (newJobId) => the page's own request again (Again's fallback when the server can't replay the job)
window.OMTShow={
 open(opts){opts=opts||{};
  if(opts.mode==="mini")return miniOpen(opts);
  if(opts.mode&&opts.mode!=="film")throw new Error("OMTShow.open: unknown mode "+opts.mode);
  let id=opts.runId;if(!id)return false;id=String(id);while(SRC.alias[id])id=SRC.alias[id];
  // follow: only an open show that is on this lock run (or already followed it to this film) switches; never another run
  if(opts.follow&&!(V.open&&(SRC.id===id||(opts.lockRun!=null&&SRC.id===String(opts.lockRun)))))return false;
  if(MR.isOpen()&&MS.cur)mPark(MS.cur);   // the film takes the screen: a mini panel parks on the pill
  if(SRC.id!==id){setRun(id);V.sel=V.seen=null;V.selAuto=true;V.ask=null;V.tool=null;V.pvKey="";V.sigs={};V.stageSay="";V.flagsOn=false;V.moreOn=false;V.moreByClick=false;V.cxAsk=false;V.cxMsg="";
   if(V.root){Q(".sh-media").innerHTML="";Q(".sh-pv").__playing=false;Q(".sh-list").innerHTML="";Q(".sh-slots").innerHTML="";}}
  if(opts.beat!=null)V.want=+opts.beat;   // opened from one beat (Film's "Fix this beat"): beats() picks it once the run is here
  // the run is already going: start polling first, the build-up (if any) only decorates the opening
  SRC.live=true;if(opts.from)startBuild(opts);push();stopPoll();poll();return true;},
 minimise(){if(MR.isOpen())mPark(MS.cur);stopBuild();SRC.live=false;stopPoll();hide();if(window.omtJobsKick)window.omtJobsKick(100);},
 close(){window.OMTShow.minimise();SRC.id=null;SRC.run=null;},
 adapters,
 newJobId,settle,endBatch,reopenMini,
 miniShowing(){return MR.isOpen();},
 get _miniModel(){return mModel();},
 // draw a model without a run (fixtures, Task 12's checks); ui is optional: {active, closeWord, note, unit, adjustable}
 _render(model,ui){SRC.live=false;stopPoll();V.sigs={};V.pvKey="";render(model,Object.assign({host:null},ui||{}));return V.root;},
 get _model(){return V.model;},
 get _building(){return BU.on;},
 get _speed(){return DBG.speed;},set _speed(v){DBG.speed=+v>0?+v:1;},
 get _reduce(){return DBG.reduce;},set _reduce(v){DBG.reduce=!!v;},
 _jump(){finish();},
};
// the Production view is retired (Task 12): every caller of the old hook now opens the show, straight to built
window.openProduction=runId=>window.OMTShow.open({mode:"film",runId});
})();
