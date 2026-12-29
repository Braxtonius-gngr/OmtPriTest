const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const safeShow=fn=>{try{return fn();}catch(e){console.warn("show:",e);}};   // a throw in the show must never fail a good render

// ---- state (settings + cast persisted in localStorage; outputs in IndexedDB) ----
const DEF_SETTINGS={device:"cuda",dtype:"bf16",prefixOn:false,autoPrefix:"",rulesOn:false,required:[],banned:[],repoOverrides:{}};
const state={models:[],library:[],castIds:[],legacyCast:[],stacks:[],notes:{},castStack:null,castHidden:false,smoked:new Set(),shots:[],writerIdea:"",film:null,settings:{...DEF_SETTINGS}};
function load(){try{const s=JSON.parse(localStorage.getItem("omt")||"{}");
 Object.assign(state.settings,s.settings||{});state.legacyCast=Array.isArray(s.castIds)?s.castIds.slice():[];state.castIds=[];state.shots=(Array.isArray(s.shots)?s.shots:[]).map(fmBeat);state.writerIdea=s.writerIdea||"";state.film=s.film||null;}catch(e){}}
// stills live in IndexedDB (shot.imageId); base64 data URLs in localStorage overflow its ~5 MB quota and silently stop all saving
function save(){try{localStorage.setItem("omt",JSON.stringify({settings:state.settings,castIds:state.legacyCast,writerIdea:state.writerIdea,film:state.film,
 shots:state.shots.map(x=>({...x,image:x.image&&String(x.image).startsWith("data:")?null:x.image}))}));}catch(e){}}

// ---- Film beats (omt-show Task 9): {title, line, prompt?, motion?, prompt_ref?, motion_ref?, seconds, image, video, …}.
// A beat is "written" when the film writer's text is held on the server (prompt_ref / motion_ref): the page shows its title and
// one-line story; its Scene / Motion appear only when Troubleshooting is unlocked. Text typed in a beat is the user's own and
// is sent as text. Old saves (text prompt, no line) load with line "" and their text kept as typed.
function fmBeat(x){x=x&&typeof x==="object"?x:{};const ref=v=>typeof v==="string"&&/^pr_/.test(v)?v:null;
 const o={...x,title:String(x.title||""),line:String(x.line||""),prompt:String(x.prompt||""),motion:String(x.motion||""),written:!!x.written};
 delete o.prompt_ref;delete o.motion_ref;delete o.camera_ref;
 if(ref(x.prompt_ref))o.prompt_ref=x.prompt_ref;if(ref(x.motion_ref))o.motion_ref=x.motion_ref;return o;}
// x.written: the beat came from the film writer or a hand-off (Prompt Lab, Library, Arrange, Fable); its Scene / Motion are
// the writer's, not the user's, so a locked page hides them. A beat the user made stays theirs, ✨ rewrites included.
// blank(x,f): nothing in that field yet (no words, no held text): an empty box to type into is always fine
const blank=(x,f)=>!x[f+"_ref"]&&!String(x[f]||"").trim();
// own(x,f): the user typed or ✨-rewrote that field of a written beat (x.own = {prompt?, motion?}): it is theirs, shown while locked
const own=(x,f)=>!!(x.own&&x.own[f]);
const FM_TEXT=new Map();   // held ref -> its text, read only while prompts may show (never saved; cleared when the page locks)
const fmSee=()=>!!window.OMTPriv&&(OMTPriv.unlocked||!OMTPriv.hiding);
// Troubleshooting unlocked (or hiding off): the text behind held refs, so written beats' boxes and Cast Lock looks can show it
let fmReadDenied=false;   // a 403 (the unlock ran out): no more reads until the next omt:priv
async function fmReadRefs(refs){if(fmReadDenied||!window.OMTPriv||!(OMTPriv.unlocked||!OMTPriv.hiding))return false;
 refs=[...new Set((refs||[]).filter(r=>typeof r==="string"&&/^pr_/.test(r)&&!FM_TEXT.has(r)))];if(!refs.length)return false;
 try{const res=await fetch("/api/promptrefs/read",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({refs})});
  if(res.status===403){fmReadDenied=true;return false;}
  if(!res.ok)return false;const j=await res.json();for(const r of refs)FM_TEXT.set(r,(j.texts||{})[r]??null);return true;}catch(e){return false;}}
const fmHeld=(x,f)=>fmSee()&&x[f+"_ref"]&&FM_TEXT.get(x[f+"_ref"])||"";
addEventListener("omt:priv",()=>{fmReadDenied=false;if(!fmSee())FM_TEXT.clear();if(document.querySelector("#fm_shots")&&window.FILM_API)FILM_API.drawShots();});   // unlock / lock: redraw the beats
const fmRefs=x=>({...(x.prompt_ref?{prompt_ref:x.prompt_ref}:{}),...(x.motion_ref?{motion_ref:x.motion_ref}:{})});
// one render's text: {prompt} (the beat's own words) or {prompt, prompt_ref} (held: the server puts the text in). clip: its motion, else the still's
const fmPf=(x,clip)=>{if(clip&&(x.motion_ref||String(x.motion||"").trim()))return x.motion_ref?{prompt:x.motion||"",prompt_ref:x.motion_ref}:{prompt:x.motion};
 return x.prompt_ref?{prompt:x.prompt||"",prompt_ref:x.prompt_ref}:{prompt:x.prompt||""};};
const FM_NOTE=new WeakSet();   // beats whose written prompt the user's Story line has just replaced (the note shows under the line)
// ✨ on a beat's Scene / Motion box holds the rewrite on the textarea (OMTPriv.setRef, no input event): copy it into the beat
// before anything reads the beats. Add / update only: typing drops a ref in the box's input handler, ↶ Undo in fmMirrorRef.
function fmSyncRefs(){document.querySelectorAll("#fm_shots textarea[data-f][data-k]").forEach(el=>{const x=state.shots.find(z=>z._k===el.dataset.k),f=el.dataset.f;
 if(!x||(f!=="prompt"&&f!=="motion")||!window.OMTPriv)return;const r=OMTPriv.ref(el);
 if(r&&r!==x[f+"_ref"]){x[f+"_ref"]=r;if(x.written)x.own={...(x.own||{}),[f]:true};}});}
function fmMirrorRef(el){const x=el&&state.shots.find(z=>z._k===el.dataset.k),f=el&&el.dataset.f;if(!x||!window.OMTPriv)return;
 const r=OMTPriv.ref(el);if(r)x[f+"_ref"]=r;else delete x[f+"_ref"];save();}

// ---- IndexedDB library ----
let _db;
function db(){return _db||(_db=new Promise((ok,no)=>{const q=indexedDB.open("omt",1);
 q.onupgradeneeded=()=>q.result.createObjectStore("lib",{keyPath:"id",autoIncrement:true});
 q.onsuccess=()=>{q.result.onclose=()=>{_db=null;};ok(q.result);};q.onerror=()=>no(q.error);}).catch(e=>{_db=null;throw e;}));}
async function idbTx(mode,fn,again=true){const d=await db();let t;
 try{t=d.transaction("lib",mode);}catch(e){_db=null;if(again)return idbTx(mode,fn,false);throw e;}   // a phone that slept can lose the connection: open it again
 return new Promise((ok,no)=>{const r=fn(t.objectStore("lib"));t.oncomplete=()=>ok(r&&r.result);t.onerror=()=>no(t.error);});}
const idbAll=()=>idbTx("readonly",s=>s.getAll());
// generated pictures/clips are indexed on the server (shared library); IndexedDB is only a fallback for offline uploads
const idbPut=it=>(it.kind==="image"||it.kind==="video")&&!it.local?Promise.resolve(null):idbTx("readwrite",s=>s.add({...it,ts:Date.now()}));
const idbDel=id=>idbTx("readwrite",s=>s.delete(id));

// ---- routing ----
// Five places. Every address a page ever had still opens the right one; a place can hold more than one old page (HOLDS).
const PAGE={make:"make",image:"make",video:"make",library:"library",film:"film",activity:"activity",running:"activity",box:"activity",
 more:"more",optimize:"optimize",captions:"captions",settings:"settings"};
const HOLDS={make:["image","video"],activity:["running","box"]},UNDER={optimize:"more",captions:"more",settings:"more"};
// An address can name a part of a place: #/make/clip, #/library/look, #/film/cast, #/activity/box, #/settings/models.
function route(){const [r="",part=""]=location.hash.replace(/^#\/?/,"").split("/"),p=PAGE[r||"make"]||"make",holds=HOLDS[p]||[p];
 $$(".page").forEach(x=>x.classList.toggle("on",x.id==="p-"+p));$$(".view").forEach(v=>v.classList.toggle("on",holds.includes(v.id.slice(5))));
 $$(".page:not(.on) video").forEach(v=>v.pause());if(document.body.dataset.page!==p)scrollTo(0,0);document.body.dataset.page=p;UI.closeAll();UI.tabs({on:UNDER[p]||p});holds.forEach(k=>render[k](part||(r==="box"?"box":"")));
 if(p==="make"){const at=MAKE_PARTS[part];OMTMake.mode(r==="video"?"clip":at?at[0]:part);OMTMake.visit();if(at)OMTMake.openTo(at[1]);}}
const MAKE_PARTS={camera:["edit","#rx_orbit"],fine:["picture","#im_steps"],words:["picture","#im_prompt"]};
addEventListener("hashchange",route);

const repoOf=m=>state.settings.repoOverrides[m.id]||m.repo_id;
const modelById=id=>state.models.find(m=>m.id===id);
function modelOpts(kind){return state.models.filter(m=>m.kind===kind)
 .map(m=>`<option value="${repoOf(m)}" data-id="${m.id}">${m.label}</option>`).join("")
 +`<option value="__custom__">— custom HF repo-id —</option>`;}
function selModel(sel){return modelById(sel.selectedOptions[0]?.dataset.id)||{};}
// mzqv video LoRA (models with video_lora, e.g. wan22-dasiwa-mzqv): strength + which save, per render, shown only for those models
let VLORAS=null;
const vlEsc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/"/g,"&quot;");
async function videoLoras(){try{VLORAS=await(await fetch("/api/video_loras")).json();}catch(e){VLORAS=VLORAS||{saves:[],default:null};}return VLORAS;}
// sv = a saved strength, want = a saved save ("" = default). The "default" option sends no file: the server takes the final
// save once it exists, else the newest step save; the info line names the file that resolves to.
function vloraRow(p,sv){return `<div id="${p}_vlwrap" style="display:none"><div class="row">
   <div><label>mzqv video LoRA strength (low-noise model only; 0 = off)</label><input id="${p}_vls" type="number" step="0.05" min="0" max="2" value="${vlEsc(sv??"")}"></div>
   <div><label>Video LoRA save</label><select id="${p}_vlf"></select></div></div>
   <div class="hint" id="${p}_vlinfo"></div></div>`;}
function vloraInfo(p){const i=$(`#${p}_vlinfo`);if(!i)return;const f=$(`#${p}_vlf`).value,s=$(`#${p}_vls`).value,d=(VLORAS||{}).default;
 const file=f||d;i.textContent=`mzqv LoRA: ${file||"no save yet"} at ${s===""?"the model's own strength":s} on the low-noise model`+(f?"":" (default save)")+(+s===0&&s!==""?": off, not loaded":"");}
function vloraShow(p,m,want){const w=$(`#${p}_vlwrap`);if(!w)return;const vl=m&&m.video_lora;w.style.display=vl?"":"none";if(!vl)return;
 const s=$(`#${p}_vls`);if(s.value==="")s.value=vl.strength;
 const sel=$(`#${p}_vlf`);
 if(!w.dataset.wired){w.dataset.wired="1";s.addEventListener("input",()=>vloraInfo(p));sel.addEventListener("change",()=>vloraInfo(p));}
 const fill=d=>{const cur=sel.options.length?sel.value:(want||""),sv=d.saves||[];
  sel.innerHTML=`<option value="">default: ${vlEsc(d.default||"no save yet")}</option>`+sv.map(x=>`<option value="${vlEsc(x)}">${vlEsc(x)}${x===d.default?" (default)":""}</option>`).join("");
  sel.value=sv.includes(cur)?cur:"";vloraInfo(p);};
 if(VLORAS)fill(VLORAS);videoLoras().then(fill);}
function vloraBody(p,m){if(!(m&&m.video_lora)||!$(`#${p}_vls`))return{};const s=$(`#${p}_vls`).value,f=$(`#${p}_vlf`).value;
 return{lora_strength:s===""?null:+s,lora_file:f||null};}
const onOff=on=>`<option value="1"${on?" selected":""}>on</option><option value="0"${on?"":" selected"}>off</option>`;
/* hand in */
// every answer says ok, or what went wrong. What is only handed in ("background") the browser finishes sending when the page is closed right
// after the tap; browsers do that for small requests only
const post=async(u,b)=>{const body=JSON.stringify(b),r=await(await fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body,keepalive:!!(b&&b.background)&&body.length<20000})).json();
 return r&&r.ok===undefined&&r.detail?{ok:false,error:[].concat(r.detail).map(d=>typeof d==="string"?d:`${(d.loc||[]).slice(-1)[0]}: ${d.msg}`).join("; ")}:r;};
const freshSeed=s=>s==null?s:Math.floor(Math.random()*2**31);   // Again (R4): the same request, a new take
// AI rewrite lives in rewrite.js (shared ✨ corner button on every prose box)
// inline maker/goal guidance for a model
const guideText=md=>(md&&md.guidance)?md.guidance:"";
const ipFields=md=>({ip_repo:md.ip_repo||null,ip_subfolder:md.ip_subfolder||null,ip_scale:md.ip_scale??null,
 ip_weight:md.ip_weight||null,ip_encoder:md.ip_encoder||null,cn_repo:md.cn_repo||null});
// reference-capable t2i models (edit mode or IP-Adapter)
const editModels=()=>state.models.filter(m=>m.kind==="t2i"&&m.ref_mode&&m.ref_mode!=="none");
const imgDims=b64=>new Promise(ok=>{const im=new Image();im.onload=()=>ok({w:im.width,h:im.height});im.onerror=()=>ok({w:1024,h:1024});im.src=b64;});
const r32=n=>Math.max(64,Math.round(n/32)*32);
const lid=v=>/^\d+$/.test(String(v))?+v:v;   // library ids: numbers (this device) or "s:<file>" (server)

// A render shown where it was asked for (a film beat, a Prompt Lab picture): the picture as it develops, a thin bar, Cancel, and in
// busy's text what the card is doing.
function live(busy,label,jid){
 const job=jid||Math.random().toString(36).slice(2),box=document.createElement("div");box.className="live";busy?.insertAdjacentElement("afterend",box);
 box.innerHTML='<div class="pv"></div><div class="bar"><i style="width:0"></i></div><button type="button" class="chip cx">Cancel</button>';
 const pv=box.querySelector(".pv"),bi=box.querySelector(".bar i"),cx=box.querySelector(".cx"),say=t=>{if(busy)busy.textContent=t;};say(label);
 cx.onclick=async()=>{cx.disabled=true;cx.textContent="Cancelling…";try{await post("/api/jobs/"+job+"/cancel",{});}catch(e){cx.disabled=false;cx.textContent="Cancel";}};
 let lastOk=Date.now(),stopped=false,waits=false;const tick=async()=>{if(document.hidden||waits){lastOk=Date.now();return;}try{const p=await(await fetch("/api/progress")).json();lastOk=Date.now();if(stopped||p.job!==job)return;
   say(jobDoing(p));bi.style.width=(p.phase==="denoising"&&p.total?Math.round(100*p.step/p.total):p.phase==="decoding"||p.phase==="done"?98:4)+"%";
   if(p.phase==="done"&&window.omtJobsKick)omtJobsKick(50);
   if(p.preview&&pv.dataset.src!==p.preview){pv.dataset.src=p.preview;pv.innerHTML=`<img src="${p.preview}" alt="">`;}
  }catch(e){if(!stopped&&Date.now()-lastOk>6000)say("Can\u2019t reach the server. It may still be making it");}};
 const line=e=>{const j=(e.detail.running||[]).find(x=>x.id===job);waits=!!j&&/^queued/.test(j.phase||"");if(waits)say(jobDoing(j));};addEventListener("omt:jobs",line);   // its place in the line
 const iv=setInterval(tick,500);tick();
 return{job,stop(){stopped=true;clearInterval(iv);removeEventListener("omt:jobs",line);box.remove();}};}   // stopped: a reply still on its way must not overwrite "done"
// ---- a job handed to the server ("background": it answers as soon as the job has its place in line) and followed by its id:
// activity.js asks /api/jobs for the whole page. Resolves with {ok, job, file, image, video, seed} or {ok:false, error, cancelled}.
const jobEnd=(j,file)=>file||j.status==="done"?{ok:true,job:j.id,file:file||j.file||null,image:file||j.file?"/out/"+(file||j.file):null,video:file||j.file?"/out/"+(file||j.file):null,seed:j.seed??null,hidden:!!j.hidden}
 :{ok:false,job:j.id,cancelled:j.status==="cancelled",error:j.status==="cancelled"?"stopped":j.error||"it did not finish"};
const follow=job=>new Promise(ok=>{let gone=0;const end=r=>{removeEventListener("omt:jobs",look);ok(r);};
 const look=async e=>{const d=e.detail,j=(d.recent||[]).find(x=>x.id===job);if(j)return end(jobEnd(j));if((d.running||[]).some(x=>x.id===job)){gone=0;return;}
  if(++gone!==4)return;   // four answers without it: the server keeps the last 100 jobs. Was it filed?
  let i=null;try{i=((await(await fetch("/api/library?limit=400",{cache:"no-store"})).json()).items||[]).find(x=>x.job===job);}catch(e){gone=0;return;}
  end(i?jobEnd({id:job,seed:i.seed},i.file):{ok:false,job,error:"the server lost track of it (it may have restarted)"});};
 addEventListener("omt:jobs",look);if(window.omtJobsKick)omtJobsKick(300);});
// accepted: r is the server's answer. show.later: the caller hands in the next one now; else wait for the end
async function ending(r,jid,mini,show){if(show&&show.mk&&r.job!==jid)OMTMake.swap(jid,r.job);const done=follow(r.job).then(f=>{if(mini)safeShow(()=>OMTShow.settle(r.job,f));return f;});
 if(show&&show.later)return{ok:true,job:r.job};const f=await done;if(!f.ok)throw new Error(f.error);return f;}
const LOST="Lost connection to the server. It may still be making it: see Activity.";
const tell=t=>UI.toast(t,{ms:9000});
// show (Task 13): the mini panel for this job, {kind, title, refs, refEls, size, from, batch, expect} (OMTShow.open, mode
// 'mini'); false: no panel (Prompt Lab tiles and film beats show their own progress). The page's own request is its resubmit.
// mk: the Make page's batch (make.js), which shows it in the viewfinder.
const pfxText=()=>state.settings.prefixOn&&String(state.settings.autoPrefix||"").trim()?state.settings.autoPrefix+" ":"";
// the words one picture is sent with, {prompt, prompt_ref}: a held prompt (or Auto-prefix) is joined on the server (OMTPriv.compose), plain text
// here, and text edited in the "Exact prompt" panel (_final) goes as written. null: your own rules check stops it
async function imgWords(o){const st=state.settings,w={prompt:o.prompt,prompt_ref:o.prompt_ref},pfxRef=st.prefixOn&&st.autoPrefixRef&&st.autoPrefixRefFor===st.autoPrefix?st.autoPrefixRef:null;
 const pfx=st.prefixOn&&!o._final?(pfxRef?{ref:pfxRef}:String(st.autoPrefix||"")):"";
 if(o._final){}
 else if(pfxRef||(o.prompt_ref&&pfx.trim()))Object.assign(w,await OMTPriv.compose([pfx,o.prompt_ref?{ref:o.prompt_ref}:(o.prompt||"")]," "));
 else if(!o.prompt_ref)w.prompt=pfxText()+(o.prompt||"");
 if(st.rulesOn){const c=await post("/api/check",{prompt:w.prompt,prompt_ref:w.prompt_ref||null,required:st.required,banned:st.banned});
  if(!c.ok){tell("Not sent, your rules check: "+(c.issues&&c.issues.length?c.issues.join(", "):c.error||"the prompt does not pass your required and banned words"));return null;}}
 return w;}
// quiet: no panel and no bar of its own, the page draws the job itself (Prompt Lab)
async function genImage(o,busy,label="working…",show){
 const w=await imgWords(o);if(!w)return null;const body={...o,...w};delete body._final;
 const mini=show!==false&&!(show&&show.quiet)&&!!window.OMTShow,jid=window.OMTShow?OMTShow.newJobId("image"):"ima-"+Date.now(),mk=show&&show.mk;
 if(mini)try{OMTShow.open({mode:'mini',jobId:jid,kind:"image",size:[body.width,body.height],...(show||{}),resubmit:nid=>resubmit(nid)});}catch(e){console.warn("mini show:",e);}   // the show never blocks a render
 const resubmit=nid=>post("/api/image",{...body,seed:freshSeed(body.seed),job:nid,background:true});   // Again, when the server can't replay this job
 if(mk)OMTMake.add(mk,jid);const L=show===false?live(busy,label,jid):null;
 try{const r=await post("/api/image",{...body,job:jid,background:true});if(mini)safeShow(()=>OMTShow.settle(jid,r));if(!r.ok){if(mk)OMTMake.drop(jid);throw new Error(r.error);}return await ending(r,jid,mini,show);}
 // a dropped connection (TypeError) may leave the job running: the panel keeps following it; any other failure (a non-JSON 5xx) ends it
 catch(e){if(mini&&!(e instanceof TypeError))safeShow(()=>OMTShow.settle(jid,{ok:false,error:e instanceof SyntaxError?"the server answered with an error":(e.message||"failed")}));throw e instanceof TypeError?new Error(LOST):e;}finally{if(L)L.stop();}}
const newJob=()=>window.OMTShow?OMTShow.newJobId("image"):"ima-"+Math.floor(Math.random()*1e9);
// a whole batch in one request, so that a page closed right after the tap can't cut it short: each picture gets its place in line, in this order,
// and the first one refused ends it. {jobs: the ids taken in, error: why not all of them, lost: the line went, so nobody knows yet}
async function genImages(list,show){
 const once=new Map(),words=o=>{const k=JSON.stringify([o.prompt,o.prompt_ref,o._final]);if(!once.has(k))once.set(k,imgWords(o));return once.get(k);};
 const said=await Promise.all(list.map(words)),mini=!!window.OMTShow;if(said.includes(null))return{jobs:[],error:"",lost:false};
 const l=list.map((o,k)=>{const b={...o,...said[k],job:o.job||newJob()};delete b._final;return b;});
 for(const b of l){if(mini)try{OMTShow.open({mode:'mini',jobId:b.job,kind:"image",size:[b.width,b.height],...show,resubmit:nid=>post("/api/image",{...b,seed:freshSeed(b.seed),job:nid,background:true})});}catch(e){console.warn("mini show:",e);}
  OMTMake.add(show.mk,b.job);}
 // what they have in common goes once: a photo from this phone is not sent four times
 const same=new Set(Object.keys(l[0]).filter(k=>l.every(b=>JSON.stringify(b[k])===JSON.stringify(l[0][k])))),part=(b,yes)=>Object.fromEntries(Object.entries(b).filter(([k])=>same.has(k)===yes));
 let r;try{r=await post("/api/batch",{shared:part(l[0],true),each:l.map(b=>part(b,false)),background:true});}
 catch(e){if(e instanceof TypeError)return{jobs:[],error:LOST,lost:true};r={error:"the server answered with an error"};}
 const got=r.jobs||[],no=got.find(x=>!x.ok),error=no?no.error||"the server refused it":got.length<l.length?r.error||"the server refused it":"",jobs=[];
 l.forEach((b,k)=>{const x=got[k]&&got[k].ok?got[k]:{ok:false,error};if(mini)safeShow(()=>OMTShow.settle(b.job,x));if(x.ok){jobs.push(x.job);ending(x,b.job,mini,{...show,later:true});}else OMTMake.drop(b.job);});
 return{jobs,error,lost:false};}
/* end hand in */
// a batch made on Make: make() gives its pictures; what was not taken is said in that mode's panel
async function sendBatch(mode,make,show,what="pictures"){let r={jobs:[],lost:false};
 try{const l=await make();r=await genImages(l,show);if(r.error)OMTMake.say(mode,(r.jobs.length?`Only ${r.jobs.length} of ${l.length} ${what} were sent: `:"Not sent: ")+r.error,1);}
 catch(e){OMTMake.say(mode,"Not sent: "+e.message,1);}
 OMTMake.sent(show.mk,r.lost);return r;}
async function genVideo(o,busy,label="working…",show){
 const mini=show!==false&&!!window.OMTShow,jid=window.OMTShow?OMTShow.newJobId("video"):"vid-"+Date.now(),mk=show&&show.mk;
 if(mini)try{OMTShow.open({mode:'mini',jobId:jid,kind:"video",title:"Clip",size:[o.width,o.height],...(show||{}),resubmit:nid=>resubmit(nid)});}catch(e){console.warn("mini show:",e);}   // the show never blocks a render
 const resubmit=nid=>post("/api/video",{...o,seed:freshSeed(o.seed),job:nid,background:true});   // Again, when the server can't replay this job
 if(mk)OMTMake.add(mk,jid);const L=show===false?live(busy,label,jid):null;
 try{const r=await post("/api/video",{...o,job:jid,background:true});if(mini)safeShow(()=>OMTShow.settle(jid,r));if(!r.ok){if(mk)OMTMake.drop(jid);throw new Error(r.error);}return await ending(r,jid,mini,show);}
 catch(e){if(mini&&!(e instanceof TypeError))safeShow(()=>OMTShow.settle(jid,{ok:false,error:e instanceof SyntaxError?"the server answered with an error":(e.message||"failed")}));throw e instanceof TypeError?new Error(LOST):e;}finally{if(L)L.stop();}}
// ---- uploads: files -> library images (downscaled to ≤1536px, JPEG) ----
function readImg(file){return new Promise((ok,no)=>{const u=URL.createObjectURL(file),im=new Image();
 im.onload=()=>{const k=Math.min(1,1536/Math.max(im.width,im.height)),c=document.createElement("canvas");
  c.width=Math.round(im.width*k);c.height=Math.round(im.height*k);c.getContext("2d").drawImage(im,0,0,c.width,c.height);
  URL.revokeObjectURL(u);ok(c.toDataURL("image/jpeg",0.92));};
 im.onerror=()=>{URL.revokeObjectURL(u);no(new Error("can't read "+file.name));};im.src=u;});}
function uploadBtn(label="Upload images"){return `<label class="upl">${label}<input type="file" accept="image/*" multiple hidden></label>`;}
async function uploadFiles(files){const ids=[];for(const f of files){try{const b64=await readImg(f);const r=await post("/api/upload",{b64,name:f.name});
  ids.push(r.ok?"s:"+r.file:await idbPut({kind:"image",b64,prompt:"(uploaded) "+f.name,seed:null,local:true}));}
  catch(e){tell(e.message);}}
 await refreshLib();return ids;}
function wireUploads(root,after){$$(".upl input",root).forEach(inp=>inp.onchange=async()=>{const ids=await uploadFiles([...inp.files]);inp.value="";after&&after(ids);});}

// ---- shared stacks: the cast lives in the server cast stack; state.castIds is its "s:<file>" view; smoked files come from the smoked stacks ----
function applyStacks(list,notes){state.stacks=list;if(notes)state.notes=notes;
 const c=list.find(s=>s.type==="cast"&&!s.locked_out);state.castStack=c||null;state.castHidden=list.some(s=>s.type==="cast"&&s.locked_out);
 state.castIds=c?c.items.filter(f=>!String(f).startsWith("note:")).map(f=>"s:"+f):[];
 state.smoked=new Set();for(const s of list)if(s.smoked&&!s.locked_out)for(const f of s.items||[])state.smoked.add(f);
 document.dispatchEvent(new CustomEvent("omt:stacks"));}
async function stacksFetch(){   // on failure keep what we had (offline must not empty the cast)
 try{const r=await fetch("/api/stacks",{cache:"no-store"});if(!r.ok)throw new Error(r.status);const j=await r.json();applyStacks(j.stacks||[],j.notes||{});}catch(e){}
 return state.stacks;}
window.stacksFetch=stacksFetch;window.applyStacks=applyStacks;
async function castEnsure(){   // the one cast stack, created on first need
 if(!state.castStack&&!state.castHidden)await stacksFetch();
 if(state.castHidden)return{error:"The cast stack is hidden. Unlock it in Library > Stacks first."};
 if(!state.castStack){let r;try{r=await post("/api/stacks",{name:"Cast",type:"cast",items:[]});}catch(e){return{error:"Lost connection ("+e.message+")"};}
  if(r.ok)applyStacks(state.stacks.concat([r.stack]));else await stacksFetch();}   // a second device may have made it first
 return state.castStack?{st:state.castStack}:{error:"Could not reach the cast stack."};}
window.castToggle=async id=>{
 if(!String(id).startsWith("s:"))return{ok:false,error:"Pictures saved only on this device can't join the shared cast."};
 const f=String(id).slice(2),e=await castEnsure();if(e.error)return{ok:false,error:e.error};
 const has=e.st.items.includes(f);
 if(!has&&e.st.items.filter(x=>!String(x).startsWith("note:")).length>=4)return{ok:false,error:"The cast is full (4 pictures). Remove one first."};
 let r;try{r=await post(`/api/stacks/${encodeURIComponent(e.st.id)}/${has?"remove":"add"}`,{files:[f]});}catch(x){return{ok:false,error:"Lost connection ("+x.message+")"};}
 if(!r.ok)return{ok:false,error:r.error||"refused"};
 applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));return{ok:true,on:!has};};
// first load after the upgrade: cast entries saved in this browser that are server files move into the cast stack (up to 4), then leave localStorage
async function castMigrate(){await stacksFetch();
 const leg=state.legacyCast.filter(x=>String(x).startsWith("s:"));if(!leg.length||state.castHidden)return;
 const have=new Set(state.castStack?state.castStack.items:[]),take=leg.map(x=>x.slice(2)).filter(f=>!have.has(f)).slice(0,Math.max(0,4-have.size));
 if(take.length){const e=await castEnsure();if(e.error)return;
  try{const r=await post(`/api/stacks/${encodeURIComponent(e.st.id)}/add`,{files:take});if(!r.ok)return;applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));}catch(x){return;}}
 const done=new Set([...have,...take].map(f=>"s:"+f));
 state.legacyCast=state.legacyCast.filter(x=>!done.has(x));save();}

/* library */
// the newest 400 items (the reel, the pickers); older ones come with libMore(). What a page works with is kept (libKeep), however old it is,
// and every refresh asks the server for it by name: deleted, or hidden behind a PIN since, it is gone here too
const libRow=e=>({id:"s:"+e.file,kind:e.kind,b64:"/out/"+e.file,thumb:"/api/thumb/"+encodeURIComponent(e.file),prompt:e.prompt||"",model:e.model||null,seed:e.seed,ts:(e.t||0)*1000,file:e.file,job:e.job||null,source:e.source||null,server:true,
 w:e.w,h:e.h,s:e.s,mark:e.mark||null,faults:e.faults||null});
const LIB_KEPT=new Map();
const libItem=id=>{id=lid(id);return state.library.find(i=>i.id===id)||LIB_KEPT.get(id)||null;},castItem=id=>libItem(id);   // (the pictures of the cast are asked for by name too)
const libKeep=it=>{if(it&&it.id!=null)LIB_KEPT.set(it.id,{...it,b64:it.b64||it.src});return it;};
// an item from its name alone, until the server has said more
const libGuess=f=>({id:"s:"+f,kind:/\.(mp4|webm|mov)$/i.test(f)?"video":"image",b64:"/out/"+f,thumb:"/api/thumb/"+encodeURIComponent(f),prompt:"",model:null,seed:null,ts:0,file:f,server:true});
// a mark made after the question went out is newer than the answer (a slow line), so it stays
const markedAt=new Map();let markNo=0;document.addEventListener("omt:marked",e=>{for(const f of e.detail.files)markedAt.set(f,[++markNo,e.detail.mark||null]);});
async function libNamed(files){const out=[],asked=markNo;for(let i=0;i<files.length;i+=50)
 out.push(...(await(await fetch("/api/library?limit=50&files="+encodeURIComponent(files.slice(i,i+50).join("|")),{cache:"no-store"})).json()).items.map(libRow));
 for(const i of out){const m=markedAt.get(i.file);if(m&&m[0]>asked)i.mark=m[1];}return out;}
async function libMore(){const n=state.library.filter(i=>i.server).length,r=await(await fetch(`/api/library?limit=400&offset=${n}`,{cache:"no-store"})).json();
 const have=new Set(state.library.map(i=>i.id)),add=(r.items||[]).map(libRow).filter(i=>!have.has(i.id));state.library=state.library.concat(add).sort((a,b)=>b.ts-a.ts);state.libCapped=n+add.length<(r.total||0)&&add.length>0;return add.length;}
let libAsked=0,libShown=0;
async function refreshLib(){
 const n=++libAsked,sp=stacksFetch();
 let j=null;try{j=await(await fetch("/api/library?limit=400",{cache:"no-store"})).json();}catch(e){}
 const own=await idbAll().catch(()=>null),loc=(own||[]).map(x=>({...x,local:true}));await sp;   // null: this phone blocks its own store, or lost it
 const srv=j?j.items.map(libRow):state.library.filter(i=>i.server),have=new Set([...srv,...loc].map(i=>i.id)),ask=[...new Set([...LIB_KEPT.keys(),...state.castIds])].filter(id=>!have.has(id)&&(String(id).startsWith("s:")?j:own));
 let got=null;try{got=new Map((await libNamed(ask.filter(id=>String(id).startsWith("s:")).map(id=>id.slice(2)))).map(i=>[i.id,i]));}catch(e){}
 if(n<libShown)return;libShown=n;   // a newer answer is in: this one may still hold what has been hidden or deleted since
 if(got)for(const id of ask){if(got.has(id))LIB_KEPT.set(id,got.get(id));else LIB_KEPT.delete(id);}
 state.libOff=!j;if(j){state.counts=j.counts||null;state.libRev=j.lib||null;state.libFrom=srv.length>=400?srv[srv.length-1].ts:-Infinity;}state.libCapped=srv.length>=400;state.library=srv.concat(loc).sort((a,b)=>b.ts-a.ts);
 if(state.counts)UI.tabs({look:state.counts.look||0});document.dispatchEvent(new CustomEvent("omt:library"));}
// /api/jobs carries the library's number. Another one than this list was read at: something was made, deleted, marked or hidden, here or on another
// device. What this page did itself is read again at once, so one answer is waited out; and it is not asked for more often than every 8 s
let libNew="",libNewAt=0;
const libNews=(v,now=Date.now())=>{if(!v||!state.libRev||v===state.libRev){libNew="";return false;}const was=libNew;libNew=v;if(!was||now-libNewAt<8000)return false;libNew="";libNewAt=now;return true;};
/* end library */
addEventListener("omt:jobs",e=>{const p=document.body.dataset.page;if(p!=="library"&&(p!=="make"||OMTMake.running()))return;if(libNews(e.detail.lib))refreshLib();else if(libNew)omtJobsKick(1500);});
window.libAct=async(id0,a)=>{const id=lid(id0),it=state.library.find(x=>x.id===id);
 if(a==="del"){if(String(id).startsWith("s:")){if(!await UI.ask({title:"Move it to the trash?",text:"It disappears from every device. The file stays on the box, in out/trash.",yes:"Move it"}))return{ok:false,cancelled:true};
   const r=await post("/api/library/delete",{file:String(id).slice(2)});if(!r.ok)return{ok:false,error:r.error||"delete failed"};}
  else{if(!await UI.ask({title:"Delete it?",text:"It is saved only on this device, so it cannot come back.",yes:"Delete it"}))return{ok:false,cancelled:true};await idbDel(id);}
  state.legacyCast=state.legacyCast.filter(x=>x!==id);save();}   // (the server drops a deleted file from every stack, the cast included)
 if(a==="addcast"&&(!it||it.kind==="image")){const c=await castToggle(id);if(!c.ok)return{ok:false,error:c.error};}
 await refreshLib();if(document.body.dataset.page==="film")window.redrawCast?.();   // (Make redraws itself: "omt:library")
 return{ok:true};};

// 🔊 audio pass: MMAudio writes matching sound for a clip (adds it to silent clips, replaces existing sound)
async function addSound(src,prompt,busy,stack){const file=String(src).split("/out/")[1];
 const pf=prompt&&typeof prompt==="object"?prompt:{prompt:prompt||""};   // {prompt} or {prompt, prompt_ref} (a held motion prompt)
 if(!file)throw new Error("this clip isn't on the server yet");
 const L=live(busy,"Making the sound");
 try{const r=await post("/api/audio",{file:decodeURIComponent(file),...pf,job:L.job,background:true,...(stack?{stack}:{})});if(!r.ok)throw new Error(r.error);return await ending(r,L.job,false,null);}
 catch(e){throw e instanceof TypeError?new Error(LOST):e;}
 finally{L.stop();}}
const render={};
function applyDefaults(m,ids){const d=m.defaults||{};for(const[k,el]of Object.entries(ids))if(d[k]!==undefined&&$(el))$(el).value=d[k];}

// ---- Make: pictures. make.js draws the screen, the reel, the modes and the shutter; here each mode has its words, its choices and
// the request it sends. The panels are built once, so what was typed is still there when you come back.
const SHAPES=[["Tall",832,1216],["Wide",1216,688],["Square",1024,1024],["Phone",768,1344]];
const exactAt=(id,get,opt)=>OMTFinal.attach($(id),get,{title:"What gets sent",...opt});
const refOpts=()=>editModels().map(m=>`<option value="${repoOf(m)}" data-id="${m.id}">${m.label}</option>`).join("");
const field=(label,input,cls="")=>`<label class="fld ${cls}">${label}${input}</label>`;
render.image=()=>{if(!$("#mk-picture")){$("#view-image").innerHTML=picturePanel()+editPanel()+`<div id="ex_card"></div>`+anglesPanel();wirePicture();wireEdit();OMTExtend.mount($("#ex_card"));wireAngles();}
 // what may have changed elsewhere since: model folders, the prefix and rules switches, saved presets
 for(const id of["#im_model","#rx_model","#tr_model"])$$("option[data-id]",$(id)).forEach(o=>{const m=modelById(o.dataset.id);if(m)o.value=repoOf(m);});
 $("#im_pfx").value=state.settings.prefixOn?"1":"0";$("#im_rules").value=state.settings.rulesOn?"1":"0";savedPresets();handOff();};

const picturePanel=()=>OMTMake.panelHTML("picture",{words:"im_words",fine:"im_fine",busy:"im_busy",cells:[["Model"],["Shape","im_shape"],["How many"]],
 left:`<button type="button" id="im_refs" data-left></button>`,go:`<button type="button" id="im_go" class="shutter" data-shutter></button>`,
 sheets:`<select id="im_model" hidden>${modelOpts("t2i")}</select><select id="im_n" hidden>${[1,2,3,4,6,8].map(n=>`<option>${n}</option>`).join("")}</select>`
 +UI.sheetHTML("im_words","Your words",`<textarea id="im_prompt" rows="5" aria-label="What do you want to see?" placeholder="What do you want to see?" autofocus></textarea>
  <div class="btns"><button type="button" class="chip" data-clear="im_prompt">Clear</button><select id="im_saved" aria-label="Saved presets" hidden></select></div>
  <div class="sent"><i id="im_exact"></i></div><p class="guide" id="im_guide"></p>`,"inl")
 +UI.sheetHTML("im_shape","Shape",`<div id="im_shapes"></div><div class="flds">${field("Width",`<input id="im_w" type="number" inputmode="numeric" min="256" max="2048" step="16" value="832">`)}${field("Height",`<input id="im_h" type="number" inputmode="numeric" min="256" max="2048" step="16" value="1216">`)}</div>`)
 +UI.sheetHTML("im_fine","Fine tune",`<div class="flds">${field("Steps",`<input id="im_steps" type="number" inputmode="numeric" min="1" value="8">`)}${field("Guidance",`<input id="im_cfg" type="number" inputmode="decimal" step="0.1" value="0">`)}
   ${field("Seed",`<input id="im_seed" inputmode="numeric" placeholder="Random">`)}${field("Seeds for a batch",`<input id="im_batch" placeholder="101, 202, 303">`)}
   ${field("Leave out (negative prompt)",`<input id="im_neg">`,"all")}
   ${field("LoRA",`<input id="im_lora" placeholder="user/repo or a path" autocapitalize="off" spellcheck="false">`)}${field("LoRA strength",`<input id="im_loras" type="number" inputmode="decimal" step="0.05" value="0.75">`)}
   ${field("Auto-prefix",`<select id="im_pfx">${onOff(state.settings.prefixOn)}</select>`)}${field("Rules check",`<select id="im_rules">${onOff(state.settings.rulesOn)}</select>`)}</div>
  <div id="im_i2wrap" hidden>${field("How closely to follow the picture (lower changes more)",`<input id="im_i2s" type="number" inputmode="decimal" step="0.05" min="0.1" max="1" value="0.55">`)}</div>
  <div id="im_custwrap" hidden>${field("Hugging Face name of the model",`<input id="im_cust" placeholder="user/repo" autocapitalize="off" spellcheck="false">`)}</div>
  <button type="button" class="txt" id="im_own">Back to the model's own settings</button>`,"inl fine")});
function wirePicture(){
 const m=$("#im_model"),ids={steps:"#im_steps",guidance:"#im_cfg"},md=()=>m.value==="__custom__"?{}:selModel(m),pr=OMTMake.prefs,num=id=>+$(id).value;
 let refs=[];const refItems=()=>{refs=refs.filter(id=>libItem(id));return refs.map(id=>libItem(id));},follows=()=>["edit","ipadapter"].includes(md().ref_mode);
 const seeds=()=>OMTMake.seeds($("#im_seed").value,$("#im_batch").value,num("#im_n")),count=()=>$("#im_batch").value.trim()?seeds().length:num("#im_n");
 const shapes=()=>{$("#im_shapes").innerHTML=SHAPES.map(([n,w,h],i)=>UI.optRow({attr:`data-shape="${i}"`,name:n,right:`${w} × ${h}`},num("#im_w")===w&&num("#im_h")===h)).join("");};
 const said=()=>{$("#im_i2wrap").hidden=follows()||!refs.length;$("#im_custwrap").hidden=m.value!=="__custom__";$("#im_guide").textContent=guideText(md());};
 const own=()=>{applyDefaults(md(),ids);said();};
 m.onchange=()=>{own();if(md().id){pr.model.picture=md().id;OMTMake.save();}};
 $("#im_n").value=String(pr.n);if(!$("#im_n").value)$("#im_n").value="4";$("#im_n").onchange=()=>{pr.n=num("#im_n");OMTMake.save();};
 $("#im_w").value=pr.w;$("#im_h").value=pr.h;["#im_w","#im_h"].forEach(i=>$(i).addEventListener("input",()=>{if(num("#im_w")>63&&num("#im_h")>63){pr.w=num("#im_w");pr.h=num("#im_h");OMTMake.save();}shapes();}));
 $("#im_shapes").onclick=e=>{const b=e.target.closest("[data-shape]");if(!b)return;const [,w,h]=SHAPES[+b.dataset.shape];$("#im_w").value=w;$("#im_h").value=h;$("#im_w").dispatchEvent(new Event("input",{bubbles:true}));$("#im_shape").close();};
 $("#im_own").onclick=()=>{own();["#im_seed","#im_batch","#im_neg","#im_lora"].forEach(i=>{$(i).value="";});OMTPriv.clearRef($("#im_neg"));$("#im_loras").value="0.75";$("#im_i2s").value="0.55";};
 OMTMake.firstModel("picture",m);own();shapes();
 const final=exactAt("#im_exact",()=>{const f=OMTPriv.field($("#im_prompt"));if(!f.prompt.trim()&&!f.prompt_ref)return null;
  const pt=String(state.settings.autoPrefix||"");
  return{...f,prefix:$("#im_pfx").value=="1"&&pt.trim()?pt+" ":"",negative:$("#im_neg").value,model_id:md().id||null};});
 OMTMake.panel("picture",{words:"#im_prompt",cells:()=>[OMTMake.nameOf(m),(SHAPES.find(x=>x[1]===num("#im_w")&&x[2]===num("#im_h"))||[`${num("#im_w")} × ${num("#im_h")}`])[0],$("#im_batch").value.trim()?`${count()} seeds`:count()],
  tap:[()=>OMTMake.chooseModel(m,()=>({w:num("#im_w"),h:num("#im_h")}),"#im_cust"),null,()=>OMTMake.chooseNum($("#im_n"),"How many")],
  go:()=>`Make ${UI.plural(count(),"picture")}`,steps:()=>num("#im_steps"),cost:()=>({model:md().id,w:num("#im_w"),h:num("#im_h"),steps:num("#im_steps"),n:count()}),
  tuned:()=>{const d=md().defaults||{};return d.steps!==undefined&&num("#im_steps")!==d.steps||d.guidance!==undefined&&num("#im_cfg")!==d.guidance||["#im_seed","#im_batch","#im_neg","#im_lora"].some(i=>$(i).value.trim());},
  left:()=>{const its=refItems();return{label:its.length?UI.plural(its.length,"picture"):"Use pictures",items:its};},
  onLeft:async()=>{const r=await UI.pick({title:"Use pictures",max:4,chosen:refItems().map(i=>i.id),note:md().ref_mode==="edit"?"The model keeps the face and look from them. The first one counts most.":md().ref_mode==="ipadapter"?"The model takes style and face from them.":"This model starts from the first one and changes it. How closely it follows is under Fine tune."});if(r){refs=r;said();OMTMake.redraw();}}});
 $("#im_go").onclick=async()=>{const btn=$("#im_go"),bad=t=>OMTMake.say("picture",t,1),f=OMTPriv.field($("#im_prompt"));
  state.settings.prefixOn=$("#im_pfx").value=="1";state.settings.rulesOn=$("#im_rules").value=="1";save();
  if(!f.prompt.trim()&&!f.prompt_ref&&final.override()==null){bad("Say what you want to see first.");return OMTMake.openTo("#im_prompt");}
  const repo=m.value==="__custom__"?$("#im_cust").value.trim():m.value;if(!repo){bad("Type the model's Hugging Face name first.");return OMTMake.openTo("#im_cust");}
  if(OMTMake.badSeed("picture","#im_seed","#im_batch"))return;
  const d=md(),base={repo_id:repo,model_id:d.id||null,...f,...OMTPriv.field($("#im_neg"),"negative_prompt"),width:num("#im_w"),height:num("#im_h"),steps:num("#im_steps"),
   guidance:num("#im_cfg"),device:state.settings.device,dtype:state.settings.dtype,lora:$("#im_lora").value||null,lora_scale:$("#im_lora").value?num("#im_loras"):null,ref_mode:"none",...ipFields(d)};
  const pics=refItems().map(i=>i.b64);   // in the order they were picked: the first one counts most
  if(pics.length){if(follows()){base.ref_mode=d.ref_mode;base.reference_images=pics;}else{base.init_image=pics[0];base.img2img_strength=num("#im_i2s")||0.55;}}
  Object.assign(base,OMTFinal.apply(base,final));if(base._final)delete base.prompt_ref;
  const list=seeds(),bk="im-"+Date.now(),mini={kind:"image",title:"Pictures",refs:pics,refEls:$$("#im_refs .thumb"),from:btn,batch:bk,expect:list.length,mk:bk,later:true};
  bad("");btn.disabled=true;OMTMake.batch(bk,"picture",{w:base.width,h:base.height,n:list.length,sec:OMTMake.secs({model:d.id,w:base.width,h:base.height,steps:base.steps})});
  await sendBatch("picture",()=>list.map(seed=>({...base,seed})),mini);btn.disabled=false;safeShow(()=>OMTShow.endBatch(bk));};}
// presets saved in the Prompt Lab: their words are lent to the box, so while prompts are hidden they go in unread. The dialog there offers the first
// words as the name: a name that starts like the prompt, or has three or more of its words in a row, is the day then, and one of your own stays
function savedPresets(){const sel=$("#im_saved"),ta=$("#im_prompt");let ps=[];try{ps=JSON.parse(localStorage.getItem("omt_presets")||"[]");}catch(e){}
 const bare=t=>String(t||"").trim().replace(/\s+/g," ").toLowerCase(),tells=(n,w)=>w.startsWith(n)||n.split(" ").length>2&&w.includes(n);
 const name=(p,i)=>!OMTPriv.hiding||!p.prompt||!tells(bare(p.name),bare(p.prompt))?String(p.name):p.t?`${UI.day(p.t)}, ${new Date(p.t).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"})}`:`Preset ${i+1}`;
 sel.hidden=!ps.length;sel.innerHTML=`<option value="">Saved presets</option>`+ps.map((p,i)=>`<option value="${i}">${UI.esc(name(p,i))}</option>`).join("");
 sel.onchange=()=>{const i=+sel.value,p=sel.value!==""&&ps[i],said="Preset from the Prompt Lab, sent as it was made";sel.value="";if(!p)return;OMTPriv.clearRef(ta);
  if(p.prompt_ref){ta.value="";OMTPriv.setRef(ta,p.prompt_ref,said,"Preset: "+name(p,i));}else{ta.value=p.prompt||"";OMTPriv.lend(ta,said,"Preset: "+name(p,i));}ta.dispatchEvent(new Event("input",{bubbles:true}));};}
addEventListener("omt:priv",()=>{if($("#im_saved"))savedPresets();});
// what another page sent here: a prompt (Prompt Lab, the Library), or a picture to edit or extend
function handOff(){let snd=null;try{snd=JSON.parse(sessionStorage.getItem("omt_send")||"null");}catch(e){}sessionStorage.removeItem("omt_send");if(!snd)return;
 if(snd.to==="image"){const ta=$("#im_prompt"),from=snd.from||"a Library item";OMTMake.mode("picture");OMTPriv.clearRef(ta);
  // hidden prompts: a held prompt arrives as a reference, or as a Library item the server turns into one; the box stays empty
  if(snd.prompt_ref){ta.value="";OMTPriv.setRef(ta,snd.prompt_ref,`Prompt from ${from}, sent as it was made`,`Prompt from ${from}`);}
  else if(snd.item){ta.value="";OMTPriv.libRef(snd.item).then(ref=>{if(!ta.value)OMTPriv.setRef(ta,ref,"Prompt from a Library item, sent as it was made","Prompt from a Library item");OMTMake.redraw();})
   .catch(e=>OMTMake.say("picture","Could not take the Library item's prompt: "+e.message,1));}
  else{ta.value=snd.prompt||"";if(ta.value)OMTPriv.lend(ta,`Prompt from ${from}, sent as it was made`,`Prompt from ${from}`);}}
 if(snd.to==="extend"&&snd.id)OMTMake.use(snd.id,"extend");
 if(snd.to==="remix"&&snd.id)OMTMake.use(snd.id,"edit");
 if((snd.to==="clip"||snd.to==="angles")&&snd.id)OMTMake.use(snd.id,snd.to);}

// ---- Make: edit. Picture 1 is the one in the viewfinder; picture 2 is optional, to take something from. ----
const editPanel=()=>OMTMake.panelHTML("edit",{words:"rx_words",fine:"rx_fine",busy:"rx_busy",cells:[["Model"],["Camera","rx_camsh"],["Framing"]],
 left:`<button type="button" id="rx_src" data-left></button>`,go:`<button type="button" id="rx_go" class="shutter" data-shutter></button>`,
 sheets:`<select id="rx_model" hidden>${refOpts()}</select><select id="rx_keep" hidden><option value="1">Keep</option><option value="0">Free</option></select>`
 +UI.sheetHTML("rx_words","What should change?",`<p class="pair"><span id="rx_base"></span><span id="rx_two"></span></p><textarea id="rx_what" rows="4" aria-label="What should change?" placeholder="What should change?" autofocus></textarea>
  <div id="rx_presets" class="btns"><button type="button" class="ghost" data-rp="nude">nude</button> <button type="button" class="ghost" data-rp="zoomout">zoom out</button> <button type="button" class="ghost" data-rp="zoomin">zoom in</button> <button type="button" class="ghost" data-rp="hideface">hide face</button> <button type="button" class="ghost" data-rp="showface">show face</button> <button type="button" class="ghost" data-rp="flaccid">flaccid</button> <button type="button" class="ghost" data-rp="erect">erect</button> <button type="button" class="ghost" data-rp="genitals2">genitals from pic 2</button> <button type="button" class="ghost" data-rp="clear">clear</button></div><div class="sent"><i id="rx_exact"></i></div><p id="rx_guide" class="guide"></p>`,"inl")
 +UI.sheetHTML("rx_camsh","Camera",`<div id="rx_cam"><p class="sub">Moves the camera instead of changing the picture, or as well. It uses the camera model, and the framing becomes free.</p>
<div class="flds"><div class="flds"><label class="fld">Orbit<select id="rx_orbit"><option value="">unchanged</option><option value="front">front, head-on</option><option value="l45">¾ left</option><option value="r45">¾ right</option><option value="l90">side (left)</option><option value="r90">side (right)</option><option value="br">back-right ¾</option><option value="bl">back-left ¾</option><option value="back">from behind</option></select></label>
<label class="fld">Height<select id="rx_elev"><option value="">unchanged</option><option value="below">from below, looking up</option><option value="low">low angle</option><option value="eye">eye level</option><option value="high">high angle</option><option value="above">overhead</option></select></label>
<label class="fld">Distance<select id="rx_frame"><option value="">unchanged</option><option value="ecu">extreme close-up</option><option value="cu">close-up</option><option value="med">medium</option><option value="full">full body</option><option value="wide">wide</option></select></label></div>
<div class="flds"><label class="fld">Centre on<select id="rx_focus"><option value="">unchanged</option><option value="face">face</option><option value="upper">chest / upper body</option><option value="torso">torso</option><option value="groin">groin</option><option value="under">underside, looking up</option><option value="legs">legs</option><option value="body">whole body</option></select></label>
<label class="fld">Face<select id="rx_face"><option value="">unchanged</option><option value="show">show it clearly</option><option value="hide">hide it</option></select></label>
<label class="fld all">Camera move (your words)<input id="rx_move" placeholder="e.g. pan down so he's seen head-on, face clear"></label></div></div>
  <p class="hint" id="rx_campv"></p><div class="btns" id="rx_shots"><button type="button" class="ghost" data-shot="oyster">Rocky Mountain Oyster Stare</button> <button type="button" class="ghost" data-shot="pov">POV Stud</button> <button type="button" class="ghost" data-shot="longup">Long Shot Up</button></div>
  <div class="btns"><button type="button" class="chip" id="rx_angles">4 angles: ¾ right, side, ¾ left, from below</button><button type="button" class="chip" id="rx_camoff">Leave the camera as it is</button></div></div>`)
 +UI.sheetHTML("rx_fine","Fine tune",`<div class="flds">${field("Seed",`<input id="rx_seed" type="number" inputmode="numeric" placeholder="Random">`)}</div>`,"inl fine")});
function wireEdit(){
 const CAMS=["orbit","elev","frame","focus","face"],sel=$("#rx_model"),keep=$("#rx_keep");let rxSrc=null,wasKeep="1";
 const second=()=>rxSrc!=null?libItem(rxSrc):null,pic=i=>`<span class="thumb sel"><img src="${UI.esc(i.thumb||i.b64)}" alt=""></span>`;
 let paired="";const pair=()=>{const b=OMTMake.base(),s=second(),k=[b&&b.id,s&&s.id].join();if(k===paired)return;paired=k;$("#rx_base").innerHTML=b?pic(b)+"<small>Picture 1 changes</small>":"";$("#rx_two").innerHTML=s?pic(s)+"<small>Picture 2, to take from</small>":"";};
 // one-click edit presets (fill the instruction box; they combine)
 const RX_PRESETS={nude:"make the person in the first picture completely nude, no clothing, same body and pose",
  zoomout:"reframe the first picture wider so the whole body and more of the surroundings are visible",
  zoomin:"reframe the first picture closer on the subject, a tighter crop",
  hideface:"turn the head away from the camera so the face is not visible, keep everything else the same",
  showface:"make the face clearly visible, looking toward the camera",
  flaccid:"the man is nude, penis flaccid",erect:"the man is nude, penis erect",
  genitals2:"take the genitals from the second picture"};
 $$("#rx_presets [data-rp]").forEach(bn=>bn.onclick=()=>{const k=bn.dataset.rp,t=$("#rx_what");
  if(k==="clear"){t.value="";return;}t.value=(t.value.trim()?t.value.replace(/[.,\s]+$/,"")+", ":"")+RX_PRESETS[k];});
 const rxGuide=()=>$("#rx_guide").textContent=guideText(selModel(sel));
 OMTMake.firstModel("edit",sel);sel.addEventListener("change",()=>{rxGuide();OMTMake.prefs.model.edit=selModel(sel).id;OMTMake.save();});rxGuide();
 // camera / viewpoint: picks compose one camera instruction for the edit model; the exact text is shown before sending
 const CAM={orbit:{front:"Move the camera so it faces the subject straight on, a front view.",r45:"Rotate the camera 45 degrees to the right around the subject, a three-quarter view.",
   r90:"Rotate the camera 90 degrees to the right around the subject, a side profile view.",l45:"Rotate the camera 45 degrees to the left around the subject, a three-quarter view.",
   l90:"Rotate the camera 90 degrees to the left around the subject, a side profile view.",back:"Rotate the camera 180 degrees to show the subject from behind."},
  elev:{below:"Lower the camera almost to the floor, a worm's-eye view looking straight up at the subject.",low:"Lower the camera to a low-angle shot looking up at the subject.",
   eye:"Put the camera at eye level.",high:"Raise the camera to a high-angle shot looking down at the subject.",above:"Move the camera directly overhead, a bird's-eye view looking down."},
  frame:{ecu:"Make it an extreme close-up.",cu:"Make it a close-up.",med:"Make it a medium shot.",full:"Make it a full-body shot, head to feet in frame.",wide:"Make it a wide shot with more of the surroundings."},
  focus:{face:"Centre the frame on the face.",upper:"Centre the frame on the chest and upper body.",torso:"Centre the frame on the torso.",groin:"Centre the frame on the groin.",
   under:"Centre the frame on the underside of the genitals and testicles, seen from below.",legs:"Centre the frame on the legs.",body:"Keep the whole body centred in frame."},
  face:{show:"The face is clearly visible, turned toward the camera.",hide:"The face is turned away or out of frame."}};
 // QMA grammar: "<qma> {azimuth} {elevation} {distance}" (relative to the original camera), then any extra direction
 const QMA={az:{"":"front view",front:"front view",r45:"front-right quarter view",r90:"right side view",br:"back-right quarter view",back:"back view",
   bl:"back-left quarter view",l90:"left side view",l45:"front-left quarter view"},
  el:{"":"eye-level shot",below:"low-angle shot",low:"low-angle shot",eye:"eye-level shot",high:"elevated shot",above:"high-angle shot"},
  di:{"":"medium shot",ecu:"close-up",cu:"close-up",med:"medium shot",full:"wide shot",wide:"wide shot"},
  extra:{below:"The camera is right at floor level, looking straight up.",above:"The camera looks almost straight down.",ecu:"Very tight framing.",full:"The whole body is in frame."}};
 const camParts=o=>{o=o||{};const v=k=>o[k]!==undefined?o[k]:$("#rx_"+k).value;
  const mv=(o.move!==undefined?o.move:$("#rx_move").value).trim(),mref=o.move===undefined?OMTPriv.ref($("#rx_move")):null;
  const used=["orbit","elev","frame","focus","face"].some(k=>v(k))||mv||mref;if(!used)return [];
  if(mref){const ex=[QMA.extra[v("elev")],QMA.extra[v("frame")],CAM.focus[v("focus")],CAM.face[v("face")]].filter(Boolean);   // a rewritten move is "<qma> view. extra": it brings its own head
   return[{ref:mref}," mzqv, same person, body, skin, lighting and setting."+(ex.length?" "+ex.join(" "):"")];}
  const mq=mv.match(/^<qma>\s*([^.]*?)\s*\.\s*(.*)$/i)||mv.match(/^<qma>\s*(.*?)\s*()$/i),mvx=mq?mq[2].trim():mv;
  const extra=[QMA.extra[v("elev")],QMA.extra[v("frame")],CAM.focus[v("focus")],CAM.face[v("face")],mvx&&mvx.replace(/[.\s]*$/,".")].filter(Boolean);
  return [`<qma> ${mq?mq[1]:QMA.az[v("orbit")]+" "+QMA.el[v("elev")]+" "+QMA.di[v("frame")]}. mzqv, same person, body, skin, lighting and setting.`+(extra.length?" "+extra.join(" "):"")];};
 const camText=o=>camParts(o).map(p=>OMTPriv.isRef(p)?"‹your rewritten camera move›":p).join("");
 const camPv=()=>{const t=camText();$("#rx_campv").textContent=t?"Camera instruction sent: \u201c"+t+"\u201d":"";if(t)keep.value="0";};
 $$("#rx_cam select, #rx_cam input").forEach(el=>el.addEventListener("input",camPv));camPv();
 // named special shots: fill "camera move" with a full description (the other camera picks reset so they don't conflict)
 const SHOTS={oyster:"Move the camera underneath him, right below the perineum, pointing straight up: an extreme close-up looking up at the underside of the testicles and the underside of the shaft, which fill the frame; the perineum and the edge of the anus are visible at the bottom of the frame",
  pov:"Switch to his own first-person point of view, looking straight down at his own body: his chest and abs foreshortened at the top of the frame, his genitals in the centre, his thighs and the floor below",
  longup:"Put the camera low and close beneath the penis and testicles, pointing up along the length of his body: the genitals large in the foreground, the abs in the middle, and his face at the top of the frame, clearly visible and looking down at the camera"};
 const SHOT_CAM={oyster:{elev:"below",frame:"ecu"},pov:{elev:"above",frame:"med"},longup:{elev:"below",frame:"full"}};
 $$("#rx_shots [data-shot]").forEach(b=>b.onclick=()=>{["orbit","elev","frame","focus","face"].forEach(k=>$("#rx_"+k).value=SHOT_CAM[b.dataset.shot][k]||"");
  $("#rx_move").value=SHOTS[b.dataset.shot];camPv();});
 $("#rx_camoff").onclick=()=>{CAMS.forEach(k=>$("#rx_"+k).value="");$("#rx_move").value="";OMTPriv.clearRef($("#rx_move"));keep.value=wasKeep;camPv();$("#rx_camsh").close();};
 const camName=()=>{const a=CAMS.map(k=>$("#rx_"+k)).filter(e=>e.value).map(e=>e.selectedOptions[0].textContent);if($("#rx_move").value.trim()||OMTPriv.ref($("#rx_move")))a.push("Your words");return!a.length?"As it is":a.length>1?`${a.length} changes`:a[0][0].toUpperCase()+a[0].slice(1);};
 // the whole instruction as parts, and which of them are OMT's words
 const RX_SAME="mzqv, same person, body, skin, lighting and setting.";
 const rxParts=(cam,hasSrc)=>{const what=$("#rx_what").value.trim(),wref=OMTPriv.ref($("#rx_what")),wp=wref?{ref:wref}:what,keep=!cam.length&&$("#rx_keep").value=="1";
  const task=cam.length&&(what||wref)?[...cam.slice(0,-1),cam[cam.length-1]+" ",wp]:[...cam,wp];
  const parts=[keep?"Keep the exact composition, camera angle, framing and layout of the first image. ":"",
   ...(hasSrc?["Using the second image, do this: ",...task," Keep everything else in the first image unchanged."]:task)];
  const head=(cam.find(p=>typeof p==="string"&&p.startsWith("<qma>"))||"").split(" "+RX_SAME)[0];
  const fixed=[[keep?parts[0]:"","\u201cKeep base framing exactly\u201d is on: set it to no to drop this"],[hasSrc?"Using the second image, do this: ":"","says which picture to take from: remove the source picture to drop this"],
   [hasSrc?" Keep everything else in the first image unchanged.":"","added with a source picture"],[head,"your camera picks, in the words this camera model was trained on"],
   [cam.length?RX_SAME:"","keeps the person and scene the same while the camera moves"]].filter(f=>f[0]);
  return{parts,fixed};};
 const rxFinal=exactAt("#rx_exact",async()=>{const cam=camParts();if(!$("#rx_what").value.trim()&&!OMTPriv.ref($("#rx_what"))&&!cam.length)return null;
   const p=rxParts(cam,!!second()),md=(cam.length&&state.models.find(m=>m.camera==="qma"))||selModel(sel);
   return{...await OMTPriv.compose(p.parts),fixed:p.fixed,model_id:md.id||null,prefix:pfxText()};},
  {empty:"Say what to change, tap a quick edit or move the camera to see it here.",note:"\u201c4 angles\u201d sends this with each of its four camera views in turn."});
 // ~1 MP at the picture's own shape: below that Qwen-Image 2.1 edit falls back to copying it (no camera move, crunchy look)
 const size=b=>{const w=b&&b.w||1024,h=b&&b.h||1024,ar=w/h,MP=1024*1024,sz=Math.max(MP,Math.min(w*h,1536*1536));return[r32(Math.sqrt(sz*ar)),r32(Math.sqrt(sz/ar))];};
 const mdOf=cam=>cam.length&&state.models.find(m=>m.camera==="qma")||selModel(sel);
 const rxBody=async(cam,panel)=>{const b=OMTMake.base(),s=second(),md=mdOf(cam),d=md.defaults||{},own=panel&&panel.override();if(!md.id)throw new Error("this box has no model that can edit");
  // the camera first, then the words; a rewritten box goes as {ref} and the server joins it (OMTPriv.compose)
  const pr=own!=null?OMTFinal.apply({},panel):await OMTPriv.compose(rxParts(cam,!!s).parts),[width,height]=size(b);
  return{repo_id:repoOf(md),model_id:md.id,...pr,width,height,steps:d.steps||30,guidance:d.guidance??4,seed:OMTMake.seeds($("#rx_seed").value,"",1)[0],
    device:state.settings.device,dtype:state.settings.dtype,ref_mode:"edit",reference_images:s?[b.b64,s.b64]:[b.b64],ref_seeds:[b.seed,s&&s.seed].filter(x=>x!=null),...ipFields(md)};};
 const rxShow=()=>{const b=OMTMake.base(),s=second();return{kind:"remix",title:"Edit",refs:[b.thumb||b.b64,...(s?[s.thumb||s.b64]:[])],refEls:$$("#rx_base .thumb, #rx_src .thumb"),later:true};};
 const ready=cam=>{const b=OMTMake.base(),bad=t=>OMTMake.say("edit",t,1);bad("");if(!b){bad("Choose a picture to change first.");return false;}
  if(!cam.length&&!$("#rx_what").value.trim()&&!OMTPriv.ref($("#rx_what"))&&rxFinal.override()==null){bad("Say what should change, or move the camera.");OMTMake.openTo("#rx_what");return false;}return!OMTMake.badSeed("edit","#rx_seed");};
 const begin=(id,cam,n)=>{const [w,h]=size(OMTMake.base()),md=mdOf(cam);OMTMake.batch(id,"edit",{w,h,n,sec:OMTMake.secs({model:md.id,w,h,steps:(md.defaults||{}).steps})});};
 OMTMake.panel("edit",{words:"#rx_what",cells:()=>[camParts().length?OMTMake.short(mdOf([1]).id):OMTMake.nameOf(sel),camName(),keep.value==="1"?"Keep":"Free"],
  tap:[()=>{if(camParts().length)return tell("The camera uses its own model. Leave the camera as it is to choose another.");const [w,h]=size(OMTMake.base());OMTMake.chooseModel(sel,()=>({w,h}));},null,
   ()=>{if(camParts().length)return tell("The camera moves, so the framing is free.");OMTMake.flip(keep);wasKeep=keep.value;}],
  go:()=>"Edit it",steps:()=>(mdOf(camParts()).defaults||{}).steps,cost:()=>{const [w,h]=size(OMTMake.base()),md=mdOf(camParts());return{model:md.id,w,h,steps:(md.defaults||{}).steps};},
  tuned:()=>!!$("#rx_seed").value.trim(),left:()=>{pair();const s=second();return{label:s?"Taking from":"Take from",items:s?[s]:[]};},onBase:pair,
  onLeft:async()=>{const r=await UI.pick({title:"Take something from",chosen:second()?[rxSrc]:[],note:"Say what to take in your words, like \u201cthe jacket from picture 2\u201d."});if(r){rxSrc=r.length?r[0]:null;pair();rxFinal.refresh();OMTMake.redraw();}}});
 pair();
 $("#rx_go").onclick=async()=>{const btn=$("#rx_go"),cam=camParts();if(!ready(cam))return;const mk="rx-"+Date.now();btn.disabled=true;begin(mk,cam,1);
  await sendBatch("edit",async()=>[await rxBody(cam,rxFinal)],{...rxShow(),from:btn,mk});btn.disabled=false;};
 const ANGLES=[["¾ right",{orbit:"r45"}],["side",{orbit:"r90"}],["¾ left",{orbit:"l45"}],["from below",{elev:"below"}]];
 $("#rx_angles").onclick=async()=>{const btn=$("#rx_angles"),cams=ANGLES.map(([,o])=>camParts({orbit:"",elev:"",...o}));if(!ready(cams[0]))return;$("#rx_camsh").close();
  const bk="ra-"+Date.now(),mini={from:$("#rx_go"),batch:bk,expect:ANGLES.length,mk:bk};btn.disabled=true;begin(bk,cams[0],ANGLES.length);
  await sendBatch("edit",()=>Promise.all(cams.map(c=>rxBody(c))),{...rxShow(),...mini},"angles");btn.disabled=false;safeShow(()=>OMTShow.endBatch(bk));};}

// ---- Make: four angles of one person, from the picture in the viewfinder and up to two more of them ----
const anglesPanel=()=>OMTMake.panelHTML("angles",{words:"tr_words",fixed:1,fine:"tr_fine",busy:"tr_busy",cells:[["Model"],["One sheet"],["Match front"]],
 left:`<button type="button" id="tr_ref" data-left></button>`,go:`<button type="button" id="tr_go" class="shutter" data-shutter></button>`,
 sheets:`<select id="tr_model" hidden>${refOpts()}</select><select id="tr_sheet" hidden><option value="1">Yes</option><option value="0">No</option></select><select id="tr_mesh" hidden><option value="0">No</option><option value="1">Yes</option></select>`
 +UI.sheetHTML("tr_words","Four angles",`<p class="sub">Front, three-quarter, back and a T-pose, on plain white, locked to the person in the picture. More photos of the same person make them more alike.</p><div class="sent"><i id="tr_exact"></i></div>`)
 +UI.sheetHTML("tr_fine","Fine tune",`<div class="flds">${field("Seed",`<input id="tr_seed" type="number" inputmode="numeric" placeholder="Random" value="101">`)}</div><p class="hint">The four views use this seed and the three after it.</p>`,"inl fine")});
function wireAngles(){
 const TR_POS=["front view: the person stands facing the camera straight on, arms relaxed at the sides",
  "three-quarter view: rotate the person about 45 degrees to their left, so one shoulder is nearer the camera and the face is seen at three-quarter angle",
  "back view: rotate the person 180 degrees so we see their back, the back of the head and the backs of the legs; the face is NOT visible",
  "T-pose: the person faces the camera with both arms raised straight out to the sides at shoulder height, palms down, feet shoulder-width apart"];
 const TR_TEXT=(k,who,anchor)=>`Change the pose and camera angle to a ${TR_POS[k]}. This new angle is required: do not copy the pose or framing of the reference images. Photorealistic, full body of exactly ${who}: identical face and facial features, identical eye shape and color, nose, lips, jawline and ears, identical skin tone, skin texture and any marks or tattoos, identical hair color, length and style, identical height, build and body proportions. Do not beautify, idealize, age or change the person.${anchor} Plain solid white background, even soft studio light, whole body in frame head to feet, sharp focus, no text, no watermark.`;
 let more=[];   // up to two more photos of the same person
 const sel=$("#tr_model"),photos=()=>{const b=OMTMake.base();return[b,...more.filter(id=>!b||id!==b.id).map(libItem)].filter(Boolean).slice(0,3);},d=()=>selModel(sel).defaults||{};
 OMTMake.firstModel("angles",sel);sel.addEventListener("change",()=>{OMTMake.prefs.model.angles=selModel(sel).id;OMTMake.save();});
 const trPrompt=(k,n,mesh)=>{const who=n>1?`the person shown in reference images 1 to ${n} (all the same person)`:"the person in reference image 1";
  const anchor=mesh&&k>0?` Reference image ${n+1} is a front view of this person: use it only for identity, not for pose.`:"";
  return TR_TEXT(k,who,anchor);};
 const trFinal=TR_POS.map((p,k)=>exactAt("#tr_exact",()=>{const t=trPrompt(k,Math.max(1,photos().length),$("#tr_mesh").value==="1");
   return{prompt:t,fixed:[[t,"OMT\u2019s turnaround instruction for this angle"]],what:"image",model_id:selModel(sel).id||null,prefix:pfxText()};},
  {open:false,title:`What gets sent: ${["front","three-quarter","back","T-pose"][k]}`}));
 OMTMake.panel("angles",{text:()=>"Front, three-quarter, back and a T-pose",cells:()=>[OMTMake.nameOf(sel),$("#tr_sheet").value==="1"?"Yes":"No",$("#tr_mesh").value==="1"?"Yes":"No"],
  tap:[()=>OMTMake.chooseModel(sel,()=>({w:896,h:1152})),()=>OMTMake.flip($("#tr_sheet")),()=>OMTMake.flip($("#tr_mesh"))],
  go:()=>"Make 4 angles",steps:()=>d().steps||30,cost:()=>({model:selModel(sel).id,w:896,h:1152,steps:d().steps||30,n:4}),tuned:()=>$("#tr_seed").value.trim()!=="101",
  left:()=>{const p=photos().slice(1);return{label:p.length?`${UI.plural(p.length,"photo")} more`:"Add photos",items:p};},
  onLeft:async()=>{const r=await UI.pick({title:"More photos of this person",max:2,chosen:more.filter(id=>libItem(id)),note:"Up to 2 more of the same person, from other sides."});if(r){more=r;OMTMake.redraw();}}});
 $("#tr_go").onclick=async()=>{const btn=$("#tr_go"),bad=t=>OMTMake.say("angles",t,1),pics=photos(),md=selModel(sel);bad("");if(!pics.length)return bad("Choose a photo of the person first.");if(!md.id)return bad("This box has no model that can do this.");if(OMTMake.badSeed("angles","#tr_seed"))return;
  const seed=OMTMake.seeds($("#tr_seed").value,"",1)[0],src=pics.map(i=>i.b64),n=src.length,steps=d().steps||30,bk="tr-"+Date.now(),ids=TR_POS.map(newJob);
  const mini={kind:"image",title:"Four angles",refs:src,refEls:$$("#tr_ref .thumb"),from:btn,batch:bk,expect:TR_POS.length,mk:bk,later:true};
  btn.disabled=true;OMTMake.batch(bk,"angles",{w:896,h:1152,n:TR_POS.length,sec:OMTMake.secs({model:md.id,w:896,h:1152,steps})});
  // a later angle can follow the front view before it is made ("job:<id>"), and the last one lays the sheet
  await sendBatch("angles",()=>TR_POS.map((p,k)=>{const mesh=$("#tr_mesh").value==="1"&&k>0,last=k===TR_POS.length-1;
    return{job:ids[k],repo_id:repoOf(md),model_id:md.id,...OMTFinal.apply({prompt:trPrompt(k,n,mesh)},trFinal[k]),width:896,height:1152,steps,guidance:d().guidance??4,seed:seed+k,
     device:state.settings.device,dtype:state.settings.dtype,ref_mode:"edit",reference_images:mesh?[...src,"job:"+ids[0]]:src,...(last&&$("#tr_sheet").value==="1"?{sheet:ids.slice(0,-1)}:{}),...ipFields(md)};}),mini,"angles");btn.disabled=false;safeShow(()=>OMTShow.endBatch(bk));};}

// ---- Make: clips ----
function vidForm(p){return OMTMake.panelHTML("clip",{words:`${p}_words`,fine:`${p}_fine`,busy:`${p}_busy`,cells:[["Model"],["Length"],["Sound"]],
 left:`<button type="button" id="${p}_end" data-left></button>`,go:`<button type="button" id="vd_go" class="shutter" data-shutter></button>`,
 sheets:`<select id="${p}_model" hidden>${modelOpts("i2v")}</select><select id="${p}_len" hidden></select><select id="${p}_snd" hidden><option value="1">On</option><option value="0">Off</option></select>`
 +UI.sheetHTML(`${p}_words`,"What should happen?",`<p class="pair"><span id="vd_src"></span></p><textarea id="${p}_prompt" rows="4" aria-label="What should happen?" placeholder="What should happen?" autofocus></textarea>
  <div class="btns"><button type="button" class="chip" data-clear="${p}_prompt">Clear</button></div><div class="sent"><i id="${p}_exact"></i></div><p class="guide" id="${p}_guide"></p>`,"inl")
 +UI.sheetHTML(`${p}_fine`,"Fine tune",`<div class="flds">${field("Shape",`<select id="${p}_shape"><option value="like">Like the picture</option><option value="wide">Wide</option><option value="tall">Tall</option><option value="square">Square</option><option value="own">Your own size</option></select>`,"all")}
   ${field("Width",`<input id="${p}_w" type="number" inputmode="numeric" step="64" value="1024">`)}${field("Height",`<input id="${p}_h" type="number" inputmode="numeric" step="64" value="576">`)}
   ${field("Frames",`<input id="${p}_nf" type="number" inputmode="numeric" value="121">`)}${field("Frames a second",`<input id="${p}_fps" type="number" inputmode="numeric" value="24">`)}
   ${field("Steps",`<input id="${p}_steps" type="number" inputmode="numeric" value="8">`)}${field("Guidance",`<input id="${p}_cfg" type="number" inputmode="decimal" step="0.1" value="1">`)}
   ${field("Seed",`<input id="${p}_seed" inputmode="numeric" placeholder="Random">`,"all")}
   ${field("Leave out (negative prompt)",`<input id="${p}_neg">`,"all")}
   ${field("LoRA",`<input id="${p}_lora" placeholder="user/repo or a path" autocapitalize="off" spellcheck="false">`)}${field("LoRA strength",`<input id="${p}_loras" type="number" inputmode="decimal" step="0.05" value="0.75">`)}</div>
  ${vloraRow(p)}
  <div id="${p}_custwrap" hidden>${field("Hugging Face name of the model",`<input id="${p}_cust" placeholder="user/repo" autocapitalize="off" spellcheck="false">`)}</div>
  <button type="button" class="txt" id="${p}_own">Back to the model's own settings</button>`,"inl fine")});}
function vidBody(p,image){const m=$(`#${p}_model`);const custom=m.value==="__custom__";
 const repo=custom?$(`#${p}_cust`).value.trim():m.value;const lora=$(`#${p}_lora`).value||null;
 return {repo_id:repo,model_id:custom?null:(selModel(m).id||null),...OMTPriv.field($(`#${p}_prompt`)),image,...OMTPriv.field($(`#${p}_neg`),"negative_prompt"),
  width:+$(`#${p}_w`).value,height:+$(`#${p}_h`).value,num_frames:+$(`#${p}_nf`).value,fps:+$(`#${p}_fps`).value,
  steps:+$(`#${p}_steps`).value,guidance:+$(`#${p}_cfg`).value,seed:OMTMake.seeds($(`#${p}_seed`).value,"",1)[0],
  device:state.settings.device,dtype:state.settings.dtype,lora,lora_scale:lora?+$(`#${p}_loras`).value:null,...vloraBody(p,selModel(m))};}
render.video=()=>{if(!$("#mk-clip")){$("#view-video").innerHTML=vidForm("vd");wireClip();}
 $$("#vd_model option[data-id]").forEach(o=>{const m=modelById(o.dataset.id);if(m)o.value=repoOf(m);});};
function wireClip(){
 const m=$("#vd_model"),pr=OMTMake.prefs,num=id=>+$(id).value,md=()=>m.value==="__custom__"?{}:selModel(m),def=()=>({width:1024,height:576,num_frames:121,fps:24,steps:8,guidance:1,...(md().defaults||{})});
 const graph=()=>(md().comfy||{}).graph,ends=()=>md().backend==="comfyui"&&graph()!=="h3ref"&&graph()!=="ltx25",loud=()=>((ROUTES||{}).has_sound||[]).includes(md().id),top=()=>((ROUTES||{}).clip_max||{})[md().id]||5;
 let end=null,cast=[];   // the picture it ends on, or pictures of the cast: which one a model takes
 const secs=()=>num("#vd_nf")/(num("#vd_fps")||24),like=b=>$("#vd_shape").value==="own"?[num("#vd_w"),num("#vd_h")]:OMTMake.clipSize(def(),b&&b.w>0&&b.h>0?b.w/b.h:0,$("#vd_shape").value);
 const size=()=>{const [w,h]=like(OMTMake.base());$("#vd_w").value=w;$("#vd_h").value=h;};
 const length=s=>{const d=def();$("#vd_nf").value=s?filmFrames(md().id,s,num("#vd_fps")||d.fps):d.num_frames;};
 const lengths=()=>{const now=Math.round(secs()),all=[...new Set([3,5,8,10,15,20].filter(s=>s<=top()).concat(now))].sort((a,b)=>a-b);$("#vd_len").innerHTML=all.map(s=>`<option value="${s}"${s===now?" selected":""}>${s} s</option>`).join("");};
 const own=()=>{const d=def();$("#vd_fps").value=d.fps;$("#vd_steps").value=d.steps;$("#vd_cfg").value=d.guidance;if($("#vd_shape").value==="own")$("#vd_shape").value=pr.cshape;length(pr.len?Math.min(pr.len,top()):0);size();lengths();
  $("#vd_custwrap").hidden=m.value!=="__custom__";$("#vd_guide").textContent=guideText(md());vloraShow("vd",md());OMTMake.redraw();};
 m.onchange=()=>{own();if(md().id){pr.model.clip=md().id;OMTMake.save();}};
 $("#vd_shape").value=pr.cshape;$("#vd_shape").addEventListener("change",()=>{const v=$("#vd_shape").value;if(v!=="own"){pr.cshape=v;OMTMake.save();size();}OMTMake.redraw();});
 ["#vd_w","#vd_h"].forEach(i=>$(i).addEventListener("input",()=>{$("#vd_shape").value="own";OMTMake.redraw();}));
 ["#vd_nf","#vd_fps"].forEach(i=>$(i).addEventListener("input",lengths));
 $("#vd_len").onchange=()=>{pr.len=num("#vd_len");OMTMake.save();length(pr.len);};
 $("#vd_snd").value=pr.sound===false?"0":"1";$("#vd_snd").onchange=()=>{pr.sound=$("#vd_snd").value==="1";OMTMake.save();};
 $("#vd_own").onclick=()=>{pr.len=null;OMTMake.save();["#vd_seed","#vd_neg","#vd_lora"].forEach(i=>{$(i).value="";});OMTPriv.clearRef($("#vd_neg"));$("#vd_loras").value="0.75";own();};
 const src=()=>{const b=OMTMake.base();$("#vd_src").innerHTML=b?`<span class="thumb"><img src="${UI.esc(b.thumb||b.b64)}" alt=""></span><small>The clip starts from this picture</small>`:"";};
 OMTMake.firstModel("clip",m);own();src();loadRoutes().then(()=>{own();});
 const final=exactAt("#vd_exact",()=>{const f=OMTPriv.field($("#vd_prompt"));if(!f.prompt.trim()&&!f.prompt_ref)return null;
  return{...f,what:"video",negative:$("#vd_neg").value,model_id:md().id||null};});
 OMTMake.panel("clip",{words:"#vd_prompt",shape:it=>{const [w,h]=like(it);return w/h;},cells:()=>[OMTMake.nameOf(m),`${Math.round(secs())} s`,md().id==="fastpan2"?$("#vd_snd").value==="1"?"On":"Off":loud()?"On":"None"],
  tap:[()=>OMTMake.chooseModel(m,(d,id)=>({w:d.width,h:d.height,frames:filmFrames(id,Math.min(secs(),((ROUTES||{}).clip_max||{})[id]||5),d.fps)}),"#vd_cust"),
   ()=>OMTMake.chooseNum($("#vd_len"),"Length",`${OMTMake.nameOf(m)} makes clips of up to ${top()} seconds.`),
   ()=>md().id==="fastpan2"?OMTMake.flip($("#vd_snd")):tell(loud()?"This model always makes sound with the picture.":"This model makes no sound. Add it afterwards: open the clip, then All tools.")],
  go:()=>"Make the clip",steps:()=>num("#vd_steps"),cost:()=>({model:md().id,w:num("#vd_w"),h:num("#vd_h"),steps:num("#vd_steps"),frames:num("#vd_nf")}),
  tuned:()=>{const d=def();return num("#vd_steps")!==d.steps||num("#vd_cfg")!==d.guidance||num("#vd_fps")!==d.fps||$("#vd_shape").value!=="like"||["#vd_seed","#vd_neg","#vd_lora"].some(i=>$(i).value.trim());},
  left:()=>{const its=(md().refs?cast:end!=null?[end]:[]).map(libItem).filter(Boolean);return md().refs?{label:its.length?UI.plural(its.length,"picture"):"Use pictures",items:its}:{off:!ends(),label:its.length?"Ends on":"End on",items:its};},
  onLeft:async()=>{const refs=md().refs,r=await UI.pick(refs?{title:"Pictures of the cast",max:4,chosen:cast.filter(id=>libItem(id)),note:"The people in them keep their faces. The clip still starts from the picture in the viewfinder."}:{title:"End on",chosen:end!=null&&libItem(end)?[end]:[],note:"The clip moves from the first picture to this one."});if(!r)return;if(refs)cast=r;else end=r.length?r[0]:null;OMTMake.redraw();},
  onBase:()=>{size();src();}});
 $("#vd_go").onclick=async()=>{const btn=$("#vd_go"),bad=t=>OMTMake.say("clip",t,1),b=OMTMake.base();bad("");if(!b)return bad("Choose a picture to start from first.");size();
  const f=OMTPriv.field($("#vd_prompt"));if(!f.prompt.trim()&&!f.prompt_ref&&final.override()==null){bad("Say what should happen first.");return OMTMake.openTo("#vd_prompt");}if(OMTMake.badSeed("clip","#vd_seed"))return;
  const body=OMTFinal.apply(vidBody("vd",b.b64),final);delete body._final;if(!body.repo_id){bad("Type the model's Hugging Face name first.");return OMTMake.openTo("#vd_cust");}
  if(md().refs&&cast.length)body.ref_images=cast.map(libItem).filter(Boolean).map(i=>i.b64);else if(ends()&&end!=null&&libItem(end))body.last_image=libItem(end).b64;
  if(md().id==="fastpan2"&&$("#vd_snd").value==="0")body.sound=false;
  const mk="vd-"+Date.now();btn.disabled=true;OMTMake.batch(mk,"clip",{w:body.width,h:body.height,n:1,sec:OMTMake.secs({model:body.model_id,w:body.width,h:body.height,steps:body.steps,frames:body.num_frames})});
  let lost=false;try{await genVideo(body,null,"",{refs:[b.thumb||b.b64],from:btn,mk,later:true});}
  catch(e){lost=e.message===LOST;bad("Not sent: "+e.message);}
  finally{btn.disabled=false;OMTMake.sent(mk,lost);}};}

// ---- Film: an idea, up to four people, and beats. The writer makes the beats from the idea; every beat gets a still, then a clip;
// the gold button makes what is missing and joins the clips. One beat is on the screen at a time, all of them are in the strip.
/* beats */
// what a beat is at: [class, words]. it: the library's item for its clip (what the check found, your mark), when there is one
const beatState=(x,it)=>!x.video?x.image?["still","Still ready"]:["none","Not started"]:it&&it.mark==="bad"?["look","Marked bad"]
 :it&&(it.faults||[]).length&&it.mark!=="good"?["look","Needs a look"]:["clip","Clip ready"];
// under "Make the movie": what is ready, and how long the rest takes (seconds for one still and for one clip; null: not known)
const movieLine=(shots,still,clip)=>{const n=shots.length,stills=shots.filter(x=>!x.image&&!x.video).length,clips=shots.filter(x=>!x.video).length;
 if(!n)return"Write or add a beat first";if(!clips)return"Every clip is ready: this joins them";
 const min=clip==null||(stills&&still==null)?null:Math.max(1,Math.round((stills*(still||0)+clips*clip)/60));
 return`${n-clips} of ${n} clip${n===1?"":"s"} ready${min==null?"":`, about ${min} minute${min===1?"":"s"} to go`}`;};
// what a Library item brings to a beat: a picture is its still, a clip is its clip, as long as it is
const beatFrom=(it,secs)=>({seconds:it.kind==="video"&&it.s>0?Math.round(it.s*10)/10:secs,image:it.kind==="image"?it.src:null,video:it.kind==="video"?it.src:null});
// Undo after a beat was removed: it goes back where it was, and what was added since stays
const beatBack=(l,x,i)=>[...l.slice(0,i),x,...l.slice(i)];
// what is being made here, by beat. The beats are drawn anew when another one gets ready, when one is added, and when you come back to Film: then
// its line moves along, with the picture and Cancel behind it, and its buttons wait. on false: it failed, and the line says why until it is tried again
const GOING=new Map();   // beat key -> {line, on}
const goOn=root=>GOING.forEach((g,k)=>{const s=root.querySelector(`.shot[data-b="${k}"]`),to=s&&s.querySelector(".fb");if(!to)return;
 if(to!==g.line){const box=g.line.nextElementSibling;g.line.id=to.id;to.replaceWith(g.line);if(box&&box.classList.contains("live"))g.line.after(box);}
 if(g.on)s.querySelectorAll("[data-act]").forEach(b=>{if(b.dataset.act!=="del")b.disabled=true;});});
// what a beat's line says; a fault is read out
const lineSay=(e,t,bad)=>{e.textContent=t||"";e.classList.toggle("bad",!!bad);if(bad)e.setAttribute("role","alert");else e.removeAttribute("role");};
/* end beats */
let ROUTES=null;
async function loadRoutes(){if(!ROUTES){try{ROUTES=await(await fetch("/api/routes")).json();}catch(e){ROUTES={routes:{},clip_max:{},frame_rule:{},has_sound:[]};}}return ROUTES;}
const FILM_DEF={route:"best",title:"",logline:"",total:30,clip:5,beats:"",style:"",img:"",vid:"",isteps:30,vsteps:6,vw:1024,vh:576,vfps:16,vcfg:"",seed:101,lora:"",loras:0.75};
function filmFrames(id,sec,fps){const R=(ROUTES&&ROUTES.frame_rule)||{};let n=Math.max(1,Math.round(sec*fps));
 const r=R[id]||(String(id||"").startsWith("wan")?"4k+1":"any"),m=/^(\d+)k\+?(\d*)$/.exec(r);   // "Ak+B": 17k+5 (H3), 8k+1 (LTX), 4k+1 (Wan)
 if(m){const A=+m[1],B=+(m[2]||0);n=A*Math.max(1,Math.round((n-B)/A))+B;}return n;}
let FM_RUN={t:null,gen:0};   // the Film page's poll of its server run (one at a time, across re-renders)
render.film=async part=>{await refreshLib();await loadRoutes();
 const F=state.film=Object.assign({},FILM_DEF,state.film||{}),{esc,ic,plural}=UI;
 for(const x of state.shots)if(!x.image&&x.imageId){const it=state.library.find(i=>i.id===x.imageId);if(it)x.image=it.b64;}
 const cast=()=>state.castIds.map(castItem).filter(Boolean);
 const RT=ROUTES.routes||{};
 const opts=list=>list.map(m=>`<option value="${repoOf(m)}" data-id="${m.id}">${esc(m.label)}</option>`).join("");
 $("#view-film").innerHTML=`<header class="top"><h1 id="fm_title"></h1></header>
 <div class="ftabs" role="tablist" aria-label="Film">${[["idea","Idea"],["cast","Cast"],["beats","Beats"]].map(([k,t])=>`<button type="button" role="tab" id="fb_${k}" data-ft="${k}" aria-controls="ft_${k}">${t}</button>`).join("")}</div>
 <p class="sub" id="fm_note" role="status"></p>
 <section class="ft" id="ft_idea" role="tabpanel" aria-labelledby="fb_idea">
  <label for="fm_idea">The idea</label><textarea id="fm_idea" rows="4" placeholder="A sentence or two is enough">${esc(state.writerIdea)}</textarea>
  <label for="fm_style">Style notes</label><input id="fm_style" value="${esc(F.style)}" placeholder="Moody light, lots of close-ups, slow build">
  <div class="cells"><button type="button" data-sheet="fs_route"><small>Route</small><b></b></button><button type="button" data-sheet="fs_len"><small>Length</small><b></b></button><button type="button" data-sheet="fs_len"><small>Beats</small><b></b></button></div>
  <label class="sw"><span>Think first<small>Better beats, in about two minutes instead of half a minute</small></span><input type="checkbox" id="fm_deep"></label>
  <div class="btns" id="fm_again"><button type="button" class="chip" id="fm_upgrade">${ic("star")}Improve the beats</button><button type="button" class="chip" data-sheet="fs_fine">${ic("tune")}Fine tune</button></div>
  <p class="sub" id="fm_wbusy" role="status"></p><p class="sub" id="fm_logline"></p></section>
 <section class="ft" id="ft_cast" role="tabpanel" aria-labelledby="fb_cast"><div id="fm_cast" class="cast"></div>
  <div class="btns"><button type="button" class="chip" id="fm_who">${ic("plus")}Add someone</button></div><div class="card" id="fm_lock"></div></section>
 <section class="ft" id="ft_beats" role="tabpanel" aria-labelledby="fb_beats"><div id="fm_movie_out" data-vw-group hidden></div><div id="fm_shots" data-vw-group></div>
  <div class="strip" role="group" aria-label="Beats"><div id="fm_tiles"></div><button type="button" id="fm_add" aria-label="Add a beat">${ic("plus")}</button></div>
  <div class="fall"><h2>All beats</h2><p class="sub" id="fm_tot"></p><div class="btns"><button type="button" class="chip" id="fm_allimg"></button><button type="button" class="chip" id="fm_allvid"></button></div></div></section>
 <div class="fbar"><p id="fm_batch" role="status"></p><div id="fm_run"></div><div class="fnew"><button type="button" id="fm_create"></button></div><div class="frow"><button type="button" class="shutter row" id="fm_movie" data-shutter><span class="lens"></span><span><strong>Make the movie</strong><small id="fm_line"></small></span></button><button type="button" class="chip" id="fm_first">Stills first</button></div></div>
 ${UI.sheetHTML("fs_route","Route",`<div id="fm_routes">${Object.entries(RT).map(([k,r])=>UI.optRow({attr:`data-route="${k}"`,name:r.label,note:r.blurb},F.route===k)).join("")}</div>`)}
 ${UI.sheetHTML("fs_len","Length and beats",`<div class="nums" role="group" aria-label="The whole film">${[10,20,30,45,60,90].map(n=>`<button type="button" data-total="${n}">${n} s</button>`).join("")}</div>
  <div class="flds">${field("Whole film, seconds",`<input id="fm_total" type="number" inputmode="numeric" min="1" value="${F.total}">`)}${field("Each clip, seconds",`<input id="fm_clip" type="number" inputmode="decimal" min="1" step="0.5" value="${F.clip}">`)}
   ${field("Beats (empty: as many as fit)",`<input id="fm_beats" type="number" inputmode="numeric" min="1" max="20" value="${F.beats}">`,"all")}</div><p class="sub" id="fm_lenhint"></p>`)}
 ${UI.sheetHTML("fs_fine","Fine tune",`<h3>Stills</h3><div class="flds">${field("Model",`<select id="fm_img">${opts(editModels())}</select>`,"all")}
   ${field("Steps",`<input id="fm_isteps" type="number" inputmode="numeric" value="${F.isteps}">`)}${field("Seed",`<input id="fm_seed" type="number" inputmode="numeric" value="${F.seed}">`)}
   ${field("Extra LoRA",`<input id="fm_lora" value="${esc(F.lora)}" autocapitalize="off" spellcheck="false">`)}${field("LoRA strength",`<input id="fm_loras" type="number" inputmode="decimal" step="0.05" value="${F.loras}">`)}</div>
  <h3>Clips</h3><div class="flds">${field("Model",`<select id="fm_vid">${opts(state.models.filter(m=>m.kind==="i2v"))}</select>`,"all")}
   ${field("Steps",`<input id="fm_vsteps" type="number" inputmode="numeric" value="${F.vsteps}">`)}${field("Guidance",`<input id="fm_vcfg" type="number" inputmode="decimal" step="0.1" value="${F.vcfg}">`)}</div>
  ${vloraRow("fm",F.vls)}<p class="sub" id="fm_sound"></p>
  <h3>Size of the film</h3><div class="flds">${field("Width",`<input id="fm_vw" type="number" inputmode="numeric" value="${F.vw}">`)}${field("Height",`<input id="fm_vh" type="number" inputmode="numeric" value="${F.vh}">`)}${field("Pictures a second",`<input id="fm_vfps" type="number" inputmode="numeric" value="${F.vfps}">`,"all")}</div>
  <label class="sw"><span>Connect the beats<small>Each clip ends on the next beat\u2019s still. For H3 and Wan 2.2, with the stills made first</small></span><input type="checkbox" id="fm_chain"${F.chain?" checked":""}></label>`)}`;
 const iSel=$("#fm_img"),vSel=$("#fm_vid"),val=id=>$(id).value;
 // several entries share a repo-id (all Qwen 2.1 variants, all H3 variants): select by model id, never by value
 const pick=(sel,id)=>{const o=[...sel.options].find(o=>o.dataset.id===id);if(o)sel.selectedIndex=o.index;};
 const cmax=()=>(ROUTES.clip_max||{})[selModel(vSel).id]||5;
 const fps=()=>+val("#fm_vfps")||16;
 const persist=()=>{Object.assign(F,{img:selModel(iSel).id||"",vid:selModel(vSel).id||"",isteps:+val("#fm_isteps"),vsteps:+val("#fm_vsteps"),
   vcfg:val("#fm_vcfg"),vw:+val("#fm_vw"),vh:+val("#fm_vh"),vfps:+val("#fm_vfps"),seed:+val("#fm_seed"),lora:val("#fm_lora"),loras:+val("#fm_loras"),
   total:+val("#fm_total"),clip:+val("#fm_clip"),beats:val("#fm_beats"),style:val("#fm_style"),chain:$("#fm_chain").checked,
   vls:val("#fm_vls"),vlf:$("#fm_vlf").options.length?val("#fm_vlf"):(F.vlf||"")});state.writerIdea=val("#fm_idea");
   for(const [id,k] of [["#fm_idea","ideaRef"],["#fm_style","styleRef"]]){const el=$(id),r=el&&OMTPriv.ref(el);F[k]=r?{ref:r,for:el.value}:null;}   // a ✨ rewrite held for the box
   save();};   // vls/vlf: video LoRA strength + save
 const vidDefaults=()=>{const d=selModel(vSel).defaults||{};
   if(d.steps!==undefined)$("#fm_vsteps").value=d.steps;if(d.guidance!==undefined)$("#fm_vcfg").value=d.guidance;
   if(d.width)$("#fm_vw").value=d.width;if(d.height)$("#fm_vh").value=d.height;if(d.fps)$("#fm_vfps").value=d.fps;};
 const soundHint=()=>{$("#fm_sound").textContent=(ROUTES.has_sound||[]).includes(selModel(vSel).id)?"This model makes sound with the clip.":"This model makes silent clips. Sound can be added to each one.";};
 const lenHint=()=>{const c=Math.min(+val("#fm_clip")||5,cmax()),n=+val("#fm_beats")||Math.max(1,Math.round((+val("#fm_total")||0)/c)),b=$$("#ft_idea .cells b");
   $("#fm_lenhint").textContent=`${plural(n,"beat")} of about ${c} s, ${Math.round(n*c)} s in all. This clip model goes up to ${cmax()} s`+(+val("#fm_clip")>cmax()?", so longer clips are cut to that.":".");
   b[0].textContent=(RT[F.route]||{label:"None"}).label;b[1].textContent=`${Math.round(n*c)} s`;b[2].textContent=n;const w=$(".fnew small");if(w){w.textContent=`${plural(n,"beat")}, ${Math.round(n*c)} s, route ${b[0].textContent}`;$(".fnew .lens").innerHTML=UI.small(n,0);}$$("#fs_len [data-total]").forEach(x=>x.setAttribute("aria-pressed",String(x.dataset.total===val("#fm_total"))));};
 // the film's name, and the writer's buttons: a new film's gold button writes the beats, after that it is a quiet one under the idea
 const titled=()=>{const n=state.shots.length,c=$("#fm_create"),home=$(n?"#fm_again":".fnew");if(c.parentElement!==home)home.prepend(c);$("#fm_title").textContent=F.title||(n?"Film":"New film");$("#fm_logline").textContent=F.logline||"";
   c.className=n?"chip":"shutter row";c.innerHTML=n?`${ic("star")}Write the beats again`:`<span class="lens"></span><span><strong>Write the beats</strong><small></small></span>`;$("#fm_upgrade").hidden=!n;if(!n)lenHint();};
 const wsay=(t,bad)=>{const n=state.shots.length;$("#fm_wbusy").textContent=n?t:"";if(!n)say(t,bad);};   // next to the button that was pressed
 const totHint=()=>{const n=state.shots.length,t=state.shots.reduce((a,x)=>a+(+x.seconds||0),0),i=state.shots.filter(x=>!x.image).length,v=state.shots.filter(x=>x.image&&!x.video).length;$(".fall").hidden=!n;
   $("#fm_tot").textContent=`${plural(n,"beat")}, ${+t.toFixed(1)} s in all`;$("#fm_allimg").textContent=i?`Make ${plural(i,"missing still")}`:"Make every still again";$("#fm_allvid").textContent=v?`Make ${plural(v,"missing clip")}`:"Make every clip again";bar();};
 const applyRoute=k=>{const r=RT[k];if(!r)return;F.route=k;
   pick(iSel,r.image.model);if(r.image.steps)$("#fm_isteps").value=r.image.steps;
   pick(vSel,r.video.model);vidDefaults();vloraShow("fm",selModel(vSel),F.vlf);const v=r.video;
   if(v.steps!==undefined)$("#fm_vsteps").value=v.steps;if(v.width)$("#fm_vw").value=v.width;if(v.height)$("#fm_vh").value=v.height;if(v.fps)$("#fm_vfps").value=v.fps;
   if(r.clip)$("#fm_clip").value=r.clip;
   $("#fm_routes").innerHTML=Object.entries(RT).map(([n,x])=>UI.optRow({attr:`data-route="${n}"`,name:x.label,note:x.blurb},n===k)).join("");soundHint();lenHint();persist();drawShots();};
 // stills are rendered at the clip's aspect ratio (long side 1024) so the video doesn't crop/stretch a square still
 const stillDims=()=>{const w=+val("#fm_vw")||1024,h=+val("#fm_vh")||576,k=1024/Math.max(w,h),r16=x=>Math.max(256,Math.round(x*k/16)*16);return[r16(w),r16(h)];};
 const stillBody=x=>{const md=selModel(iSel),d=md.defaults||{},lora=val("#fm_lora")||null,c=cast(),[w,h]=stillDims();
   return{repo_id:iSel.value,model_id:md.id,...fmPf(x),width:w,height:h,steps:+val("#fm_isteps")||d.steps||30,
    guidance:d.guidance??5,seed:+val("#fm_seed"),device:state.settings.device,dtype:state.settings.dtype,lora,lora_scale:lora?+val("#fm_loras"):null,
    reference_images:c.length?c.map(i=>i.b64):[],ref_mode:c.length?md.ref_mode:"none",...ipFields(md)};};
 const clipBody=(x,i)=>{const md=selModel(vSel),g=(md.comfy||{}).graph,extra={};
   if(md.refs){const c=cast();if(c.length)extra.ref_images=c.map(z=>z.b64);}            // cast -> reference pictures 2..N
   if($("#fm_chain").checked&&md.backend==="comfyui"&&g!=="h3ref"&&g!=="ltx25"){const nx=state.shots[i+1];if(nx&&nx.image)extra.last_image=nx.image;}
   return{...extra,repo_id:vSel.value,model_id:md.id||null,...fmPf(x,true),image:x.image,negative_prompt:"",
    width:+val("#fm_vw"),height:+val("#fm_vh"),num_frames:filmFrames(md.id,Math.min(+x.seconds||F.clip,cmax()),fps()),fps:fps(),
    steps:+val("#fm_vsteps"),guidance:+val("#fm_vcfg")||0,seed:+val("#fm_seed"),device:state.settings.device,dtype:state.settings.dtype,...vloraBody("fm",md)};};
 const shotsEl=$("#fm_shots"),frames=x=>`${filmFrames(selModel(vSel).id,Math.min(+x.seconds||F.clip,cmax()),fps())} pictures, ${fps()} a second`+(+x.seconds>cmax()?`. This model stops at ${cmax()} s`:"");
 const syncBtns=()=>{const busy=!!F.activeRunId;$("#fm_allimg").disabled=$("#fm_first").disabled=busy||!state.shots.length;$("#fm_allvid").disabled=busy||!state.shots.some(x=>x.image);$("#fm_upgrade").disabled=busy||!state.shots.length;
   $("#fm_movie").disabled=busy;$("#fm_create").disabled=busy;bar();};
 // seconds for one still, and for one of the clips still to make (null: this box never timed that model)
 const times=()=>{const [w,h]=stillDims(),vm=selModel(vSel).id,l=state.shots.filter(x=>!x.video).map(x=>OMTMake.secs({model:vm,w:+val("#fm_vw"),h:+val("#fm_vh"),steps:+val("#fm_vsteps"),frames:filmFrames(vm,Math.min(+x.seconds||F.clip,cmax()),fps())}));
   return[OMTMake.secs({model:selModel(iSel).id,w,h,steps:+val("#fm_isteps")}),l.some(v=>v==null)?null:l.reduce((a,b)=>a+b,0)/(l.length||1)];};
 // the bar under every tab: the gold button, or the run that is going on the server
 const bar=()=>{const b=$(".fbar"),n=state.shots.length,k=state.shots.filter(x=>x.video).length;$(".fnew",b).hidden=!!n||!!F.activeRunId;$(".frow",b).hidden=!n||!!F.activeRunId;if(!n)return;
   $("#fm_movie .lens").innerHTML=UI.small(n,k);$("#fm_line").textContent=movieLine(state.shots,...times());$("#fm_first").hidden=!state.shots.some(x=>!x.image&&!x.video);};
 const beatHead=(x,i)=>`Beat ${i+1}${x.title?`: ${esc(x.title)}`:""}${+x.trim>0?` <small>Uses the first ${+x.trim} s of the clip</small>`:""}`;
 const beatSay=(i,t,bad)=>{const e=$("#fm_busy"+i);if(e)lineSay(e,t,bad);};
 const srvRef=v=>v&&String(v).includes("/out/")?"/out/"+String(v).split("/out/")[1]:null;   // stills saved only on this device are rendered again
 const small=(v,big)=>{const f=srvRef(v);return f?`/api/thumb/${encodeURIComponent(f.slice(5))}${big?"?big=1":""}`:v||"";},smk=v=>{const f=srvRef(v);return f&&state.smoked.has(f.slice(5))?" smk":"";};
 const clipOf=x=>{const f=srvRef(x.video);return f&&state.library.find(i=>i.file===f.slice(5))||null;};
 const at=()=>F.at==="movie"&&F.movie?"movie":(state.shots.find(x=>x._k===F.at)||state.shots[0]||{})._k||null;
 // k: the beat to put on the screen (or "movie"); none: only show again what is chosen
 const lookAt=k=>{if(k){F.at=k;save();}const c=at(),on=F.tab==="beats"&&$("#p-film").classList.contains("on"),strip=$("#ft_beats .strip");
   $$("#fm_shots>.shot").forEach(e=>e.classList.toggle("on",e.dataset.b===c));$("#fm_movie_out").hidden=c!=="movie";$("#fm_shots").hidden=c==="movie";
   $$("#fm_tiles button").forEach(b=>{const yes=b.dataset.at===c;b.setAttribute("aria-pressed",String(yes));if(yes&&on)strip.scrollTo({left:b.offsetLeft+b.offsetWidth/2-strip.clientWidth/2,behavior:k&&!UI.calm.matches?"smooth":"auto"});});
   $$("#fm_shots video").forEach(v=>{if(on&&c!=="movie"&&v.closest(".shot.on")&&!v.closest(".smk")&&!UI.calm.matches)v.play().catch(()=>{});else v.pause();});};
 const tabTo=k=>{if(F.tab!==k&&filmOn()){scrollTo(0,0);wsay("");}F.tab=k;$$("#view-film .ft").forEach(e=>{e.hidden=e.id!=="ft_"+k;});$$("#view-film .ftabs button").forEach(b=>b.setAttribute("aria-selected",String(b.dataset.ft===k)));lookAt();save();};
 const tiles=()=>{$("#fm_tiles").innerHTML=(F.movie?`<button type="button" data-at="movie" aria-label="The movie" class="mv${smk(F.movie)}"><img src="${esc(small(F.movie))}" alt=""><b>Movie</b></button>`:"")
   +state.shots.map((x,i)=>{const [k,t]=beatState(x,clipOf(x)),pic=x.video||x.image;return`<button type="button" data-at="${x._k}" aria-label="Beat ${i+1}${x.title?`: ${esc(x.title)}`:""}. ${t}"${smk(pic)?' class="smk"':""}>${pic?`<img src="${esc(small(srvRef(pic)?pic:x.image))}" alt="">`:""}<b>${i+1}</b><i class="${k}"></i></button>`;}).join("");};
 const seen=()=>state.shots.map(x=>{const it=clipOf(x);return it?[it.mark,it.faults]:0;}),screen=(x,i)=>{const [k,t]=beatState(x,clipOf(x));
   return`<div class="screen${smk(x.video||x.image)}">${x.video?`<video src="${esc(x.video)}" poster="${esc(srvRef(x.video)?small(x.video,1):x.image||"")}" muted loop playsinline preload="none" data-vw data-prompt="${(OMTPriv.unlocked||!OMTPriv.hiding)?esc(x.motion||x.prompt):""}"></video>`
    :x.image?`<img src="${esc(x.image)}" alt="" loading="lazy" data-vw data-prompt="${(OMTPriv.unlocked||!OMTPriv.hiding)?esc(x.prompt):""}">`:`<p class="none">No still yet</p>`}${x.video||x.image?`<button type="button" class="vw-x" aria-label="Open beat ${i+1} full screen"></button>`:""}<i class="st ${k}">${t}</i><span class="fb" id="fm_busy${i}"></span></div>`;};
 const fmKey=()=>Math.random().toString(36).slice(2,10);
 const drawShots=()=>{fmSyncRefs();const vid=selModel(vSel).id,see=OMTPriv.unlocked||!OMTPriv.hiding,a=document.activeElement,typing=a&&shotsEl.contains(a)&&a.dataset.f?[a.dataset.k,a.dataset.f,a.selectionStart,a.selectionEnd]:null;
  $("#ft_beats").style.setProperty("--ar",((+val("#fm_vw")||16)/(+val("#fm_vh")||9)).toFixed(4));shotsEl.__seen=JSON.stringify(seen());
  shotsEl.innerHTML=state.shots.map((x,i)=>{x._k=x._k||fmKey();return`<div class="shot" data-b="${x._k}">${screen(x,i)}${clipOf(x)?`<div class="cap bv">${OMTVerdict(clipOf(x))}</div>`:""}
   <div class="bside"><div class="chips wrap bacts"><button type="button" class="chip" data-act="img" data-i="${i}">${x.image?"New still":"Make the still"}</button><button type="button" class="chip" data-act="vid" data-i="${i}" ${x.image?"":"disabled"}>${x.video?"New clip":"Make the clip"}</button>
    ${x.video?`<button type="button" class="chip" data-act="sfx" data-i="${i}">Add sound</button>`:""}${x.ran&&x.image?`<button type="button" class="chip" data-act="fix" data-i="${i}">Fix this beat</button>`:""}<button type="button" class="chip" data-act="del" data-i="${i}" aria-label="Remove beat ${i+1}">${ic("trash")}</button></div>
   <div class="fields"><h3 id="fm_h${i}">${beatHead(x,i)}</h3>
   <label for="fm_l${i}">What happens</label><textarea id="fm_l${i}" data-i="${i}" data-k="${x._k}" data-f="line" rows="2" placeholder="One sentence is enough">${esc(x.line)}</textarea>
   <p class="sub gold" id="fm_ln${i}" role="status">${FM_NOTE.has(x)?"Your words now replace the written prompt":""}</p>
   ${(OMTPriv.unlocked||!OMTPriv.hiding||!x.written||blank(x,"prompt")||own(x,"prompt"))?`<label for="fm_p${i}">What we see</label><textarea id="fm_p${i}" data-i="${i}" data-k="${x._k}" data-f="prompt" rows="3">${esc(x.prompt||fmHeld(x,"prompt"))}</textarea>`:""}
   ${(OMTPriv.unlocked||!OMTPriv.hiding||!x.written||blank(x,"motion")||own(x,"motion"))?`<label for="fm_m${i}">What moves</label><textarea id="fm_m${i}" data-i="${i}" data-k="${x._k}" data-f="motion" rows="2">${esc(x.motion||fmHeld(x,"motion"))}</textarea>`:""}
   ${!see&&x.written&&!((blank(x,"prompt")||own(x,"prompt"))&&(blank(x,"motion")||own(x,"motion")))?`<p class="sub">Written for you: what we see and what moves stay on the server until you unlock Troubleshooting. Change the line above to use your own words instead.</p>`:""}
   <div class="flds">${field("Title",`<input id="fm_t${i}" data-i="${i}" data-k="${x._k}" data-f="title" value="${esc(x.title)}">`)}${field("Seconds",`<input data-i="${i}" data-k="${x._k}" data-f="seconds" type="number" inputmode="decimal" min="1" step="0.5" value="${x.seconds||F.clip}">`)}</div>
   <p class="sub" id="fm_fr${i}">${frames(x)}</p><span class="fp-at" data-k="${x._k}"></span>
   ${(OMTPriv.unlocked||!OMTPriv.hiding)&&x.sent&&((x.sent.img&&x.sent.img!==x.prompt)||(x.sent.vid&&x.sent.vid!==(x.motion||x.prompt)))?`<div class="sub">${x.sent.img&&x.sent.img!==x.prompt?`<p>still sent as: ${esc(x.sent.img)}</p>`:""}${x.sent.vid&&x.sent.vid!==(x.motion||x.prompt)?`<p>clip sent as: ${esc(x.sent.vid)}</p>`:""}</div>`:""}
   </div></div></div>`;}).join("")||`<div class="screen empty"><p class="none">No beats yet. Write the idea and let the writer make them, or add one of your own.</p><button type="button" class="chip" data-ft="idea">Write the idea</button></div>`;
  tiles();
  // boxes shown for a beat that holds a ref: the box keeps the beat's words (or stays empty) and sends the held text
  // unlocked, the held text fills the box (read from the server, never saved): editing it makes it your words
  const fillBox=el=>{const x=state.shots.find(z=>z._k===el.dataset.k),f=el.dataset.f,r=x&&x[f+"_ref"];if(!r)return;
   if(String(x[f]||"").trim())return OMTPriv.setRef(el,r);
   const t=fmHeld(x,f);if(t&&!el.value)el.value=t;
   if(el.value)OMTPriv.setRef(el,r,"written for you — sent as written");
   else OMTPriv.setRef(el,r,"written for you — kept on the server, sent as written","written for you (kept on the server): type here to use your own words");};
  $$("textarea[data-f][data-k]",shotsEl).forEach(fillBox);
  if(see)fmReadRefs(state.shots.flatMap(x=>[x.prompt_ref,x.motion_ref])).then(got=>{if(got)$$("textarea[data-f][data-k]",shotsEl).forEach(el=>{if(!el.value)fillBox(el);});});
  $$("[data-f]",shotsEl).forEach(el=>el.oninput=()=>{const i=+el.dataset.i,x=state.shots.find(z=>z._k===el.dataset.k)||state.shots[i],f=el.dataset.f;if(!x)return;
    if(f==="seconds"){x.seconds=+el.value||1;const fr=$("#fm_fr"+i);if(fr)fr.textContent=frames(x);totHint();}
    else if(f==="title"){x.title=el.value;const h=$("#fm_h"+i);if(h)h.innerHTML=beatHead(x,i);}
    else if(f==="line"){const old=x.line||"";x.line=el.value;
     if(x.written&&!(OMTPriv.unlocked||!OMTPriv.hiding)){x.written=false;
      if(!own(x,"prompt")){delete x.prompt_ref;x.prompt=x.line;}if(!own(x,"motion")){delete x.motion_ref;x.motion="";}delete x.own;FM_NOTE.add(x);   // a written beat you cannot see: your words replace its written prompt
      save();drawShots();return;}
     if(!x.written&&!x.prompt_ref&&(!String(x.prompt||"").trim()||x.prompt===old)){x.prompt=x.line;   // a beat of your own: its line is its prompt until you write a scene (an ✨ ref stays)
      const pe=$(`textarea[data-k="${x._k}"][data-f="prompt"]`,shotsEl);if(pe&&pe.value!==x.prompt)pe.value=x.prompt;}}
    else{x[f]=el.value;const r=OMTPriv.ref(el);if(r)x[f+"_ref"]=r;else delete x[f+"_ref"];if(x.written)x.own={...(x.own||{}),[f]:true};}   // your words: shown while locked   // typing drops the box's held text (priv.js clears it first)
    save();});
  if(!shotsEl.__fmUndo){shotsEl.__fmUndo=true;   // ↶ Undo of a ✨ rewrite on a beat box: the beat follows the box (back to the earlier ref, or none)
   shotsEl.addEventListener("click",e=>{const u=e.target.closest(".rw-undo"),w=u&&u.closest(".rw-wrap"),el=w&&w.querySelector("textarea[data-f][data-k]");if(el)setTimeout(()=>fmMirrorRef(el),0);});}
  $$("[data-act]",shotsEl).forEach(b=>b.onclick=()=>runBeat(+b.dataset.i,b.dataset.act,b));
  if(F.activeRunId)$$("[data-act]",shotsEl).forEach(b=>{b.disabled=true;b.title="Waiting for the film to finish";});goOn(shotsEl);
  $$(".fp-at",shotsEl).forEach(at=>{const X=()=>state.shots.find(z=>z._k===at.dataset.k)||{},scope=at.closest(".shot"),note="Change the words in the boxes above. With a cast lock, a whole-film run names that beat\u2019s own looks; every beat lists what was sent afterwards.";
   OMTFinal.attach(at,()=>{const x=X(),f=fmPf(x);return String(f.prompt||"").trim()||f.prompt_ref?{...f,cast:cast().length,model_id:selModel(iSel).id||null,prefix:pfxText()}:null;},{open:false,edit:false,scope,title:"Exact prompt: still",note});
   OMTFinal.attach(at,()=>{const x=X(),f=fmPf(x,true);return String(f.prompt||"").trim()||f.prompt_ref?{...f,what:"video",cast:cast().length,model_id:selModel(vSel).id||null}:null;},{open:false,edit:false,scope,title:"Exact prompt: clip",note});});
  if(window.castLock)castLock.shots(shotsEl);   // Cast Lock: each beat's state chips
  totHint();syncBtns();lookAt();
  if(typing){const e=$(`[data-k="${typing[0]}"][data-f="${typing[1]}"]`,shotsEl);if(e){e.focus({preventScroll:true});try{e.setSelectionRange(typing[2],typing[3]);}catch(x){}}}UI.grow(shotsEl);};   // a still that arrives does not stop you typing
 const stk=()=>F.stack?{stack:F.stack}:{};   // beats from a Library stack: stills, clips and the movie go back into it
 // reference legend ("Image 1 is the lead. …"): the same helper as a server run, so single beats and runs match
 // pf = {prompt} or {prompt, prompt_ref}: a held prompt goes as its ref and comes back as one ({prompt:"", prompt_ref}); while
 // prompts are hidden the server answers with a ref even for typed text (the result carries its legend)
 const refLabel=async(pf,model_id,n,what)=>{if(!n)return pf;let r;try{r=await post("/api/film/label",{...pf,model_id,cast:n,what});}catch(e){return pf;}
  if(r&&r.ok)return r.prompt_ref?{prompt:"",prompt_ref:r.prompt_ref}:{prompt:r.prompt};
  if(r&&/expired/i.test(r.error||""))throw new Error(r.error);return pf;};
 // ---- server film runs: Render all stills / Animate all / Make the movie run on the server and survive closing the page ----
 const say=(t,bad)=>{const el=$("#fm_batch");if(!el)return;el.textContent=t||"";el.classList.toggle("bad",!!bad);bar();};
 const runBody=(only,make,force)=>{fmSyncRefs();const md=selModel(iSel),vm=selModel(vSel),c=cast();
  return{only,make_movie:!!make,force:!!force,title:F.title||"",...stk(),cast:c.map(i=>i.file||String(i.b64||"").split("/out/")[1]).filter(Boolean),...(window.castLock?castLock.runExtra():{}),
   beats:state.shots.map(x=>({title:x.title||"",prompt:x.prompt||"",motion:x.motion||"",...fmRefs(x),seconds:+x.seconds||null,image:srvRef(x.image),video:srvRef(x.video),...(x.image&&!srvRef(x.image)?{image_local:true}:{}),...(+x.trim>0?{trim:+x.trim}:{})})),
   route:{clip:+F.clip||5,chain:$("#fm_chain").checked,device:state.settings.device,dtype:state.settings.dtype,prefix:state.settings.prefixOn?state.settings.autoPrefix+" ":"",sound:false,
    image:{repo_id:iSel.value,model_id:md.id||null,steps:+val("#fm_isteps")||null,seed:+val("#fm_seed"),lora:val("#fm_lora")||null,lora_scale:+val("#fm_loras")},
    video:{repo_id:vSel.value,model_id:vm.id||null,steps:+val("#fm_vsteps"),guidance:+val("#fm_vcfg")||0,width:+val("#fm_vw"),height:+val("#fm_vh"),fps:fps(),seed:+val("#fm_seed"),...vloraBody("fm",vm)}}};};
 const showMovie=v=>{F.movie=v;$("#fm_movie_out").innerHTML=v?`<div class="screen${smk(v)}"><video src="${esc(v)}" poster="${esc(small(v,1))}" playsinline preload="none" data-vw></video><button type="button" class="vw-x play" aria-label="Play the movie">${ic("play")}</button><i class="st clip">The movie</i></div>
   <div class="bside"><div class="chips wrap bacts"><a class="chip" href="${esc(v)}" download="${(F.title||"film").replace(/[^\w -]/g,"")}.mp4">${ic("save")}Download the movie</a></div></div>`:"";tiles();};
 const applyRun=run=>{let changed=false;const seen=F.runSeen&&F.runSeen.id===run.id?F.runSeen:(F.runSeen={id:run.id});   // each output is applied once
  (run.beats||[]).forEach((b,i)=>{const key=run.id+":"+i,x=state.shots.find(z=>z.runKey===key||z.ran===key);if(!x)return;   // only the beat this run was started for
   if(b.made_image&&seen[i+":img"]!==b.made_image){seen[i+":img"]=b.made_image;x.image="/out/"+b.made_image;x.imageId=null;if(!b.made_video){x.video=null;if(x.sent)delete x.sent.vid;}
    if(b.sent_image)x.sent={...(x.sent||{}),img:b.sent_image};changed=true;}
   if(b.made_video&&seen[i+":vid"]!==b.made_video){seen[i+":vid"]=b.made_video;x.video="/out/"+b.made_video;if(b.sent_video)x.sent={...(x.sent||{}),vid:b.sent_video};changed=true;}});
  if(run.movie&&seen.movie!==run.movie){seen.movie=run.movie;showMovie("/out/"+run.movie);changed=true;}
  if(changed){save();drawShots();fresh();}};
 // a beat fixed in the show after the run ended (Try again, Split, Patch) changes that run: take what is new
 const recheck=async()=>{const id=F.runSeen&&F.runSeen.id;if(!id||F.activeRunId||!state.shots.some(x=>x.ran))return;try{const r=await(await fetch("/api/film/runs/"+encodeURIComponent(id),{cache:"no-store"})).json();if(r.run&&!F.activeRunId&&$("#fm_shots")===shotsEl)applyRun(r.run);}catch(e){}};
 // new clips are read by the quick check a few seconds later: ask the library again, and draw what it found
 const fresh=()=>[600,4000,9000].forEach(ms=>setTimeout(()=>{if($("#fm_shots")===shotsEl)refreshLib();},ms));
 const showRun=run=>{applyRun(run);const st=$("#fm_run_st");if(!st)return;
  const tot=run.total_steps||0,d=run.done_steps||0,left=leftSaid(run.eta_s);
  st.textContent=jobDoing({phase:run.phase,kind:"film"});$("#fm_run_left").textContent=(left?left[0].toUpperCase()+left.slice(1)+". ":"")+"Tap to watch, or close the page.";
  $("#fm_run_bar").innerHTML=UI.small(tot,d);
  (run.beats||[]).forEach((b,i)=>{const el=$("#fm_busy"+i);if(!el)return;
   if(b.status==="running"){beatSay(i,"Rendering on the server");el.dataset.run="1";}
   else if(b.status==="error"){beatSay(i,b.error||"It failed",true);el.dataset.run="1";}
   else if(b.needs_still){beatSay(i,"Its still is only on this device: make the still again, then the clip",true);el.dataset.run="1";}
   else if(el.dataset.run){beatSay(i,"");delete el.dataset.run;}});};
 const finishRun=run=>{applyRun(run);F.activeRunId=null;state.shots.forEach(z=>{if(z.runKey&&z.runKey.startsWith(run.id+":")){z.ran=z.runKey;delete z.runKey;}});save();const box=$("#fm_run");if(box)box.innerHTML="";drawShots();
  if(!box)return;
  (run.beats||[]).forEach((b,i)=>{if(b.status==="error")beatSay(i,b.error||"It failed",true);else if(b.needs_still)beatSay(i,"Its still is only on this device: make the still again, then the clip",true);});
  if(run.status==="done"){if(run.only==="images")say("Every still is ready.");else if(run.only==="videos")say("Every clip is ready.");
   else{say("The movie is ready.");if(run.movie){if(F.tab==="beats"&&!(document.activeElement&&shotsEl.contains(document.activeElement)))lookAt("movie");else UI.toast("The movie is ready.",{action:"See it",run:()=>{F.at="movie";tabTo("beats");},ms:9000});}}}
  else if(run.status==="cancelled")say("Cancelled. The stills and clips it finished are kept.");
  else{say(`${(run.failed||[]).length?`Beat ${run.failed.map(i=>i+1).join(", ")} failed. `:""}The run stopped: ${run.error||"it did not finish"}`,true);
   box.innerHTML=`<button type="button" class="chip" id="fm_run_retry">Try the failed beats again</button>`;
   $("#fm_run_retry").onclick=async e=>{const n=(run.beats||[]).length;
    if(state.shots.length!==n)return say(`Not started: this film now has ${plural(state.shots.length,"beat")} and that run had ${n}, so its results could not be matched to your beats. Use Make the movie instead.`,true);
    e.target.disabled=true;let r;try{r=await post("/api/film/runs/"+encodeURIComponent(run.id)+"/retry",{});}catch(x){r={ok:false,error:x.message};}
    if(!r.ok){e.target.disabled=false;return say("Not started: "+(r.error||"the server refused it"),true);}
    state.shots.forEach((z,k)=>z.runKey=r.run.id+":"+k);   // finishRun removed the tags; the retried run writes to the same beats
    F.activeRunId=r.run.id;save();say("");attachRun(r.run.id,r.run);};}};
 const attachRun=(id,first)=>{clearTimeout(FM_RUN.t);const gen=++FM_RUN.gen,box=$("#fm_run");if(!box)return;GOING.forEach((g,k)=>g.on||GOING.delete(k));   // the run says what goes wrong now
  box.innerHTML=`<div class="frun"><button type="button" class="shutter row" id="fm_run_pv"><span class="lens" id="fm_run_bar">${UI.small(0,0)}</span><span><strong id="fm_run_st">Starting</strong><small id="fm_run_left">Tap to watch, or close the page.</small></span></button><button type="button" class="txt" id="fm_run_cx">Cancel</button></div>`;drawShots();
  $("#fm_run_pv").onclick=()=>{if(window.OMTShow)OMTShow.open({mode:"film",runId:id});};   // reopen: straight to built, no build-up
  $("#fm_run_cx").onclick=async e=>{e.target.disabled=true;let r;
   try{r=await post("/api/film/runs/"+encodeURIComponent(id)+"/cancel",{});}catch(x){r={ok:false,error:"can\u2019t reach the server"};}
   if(r.ok)$("#fm_run_st").textContent="Cancelling";else{e.target.disabled=false;tell("Not cancelled: "+(r.error||"the server refused it"));}
   clearTimeout(FM_RUN.t);FM_RUN.t=setTimeout(tick,400);};
  const tick=async()=>{FM_RUN.t=null;if(gen!==FM_RUN.gen||!$("#fm_run")||!$("#view-film").classList.contains("on"))return;   // left the page: it re-attaches on return
   if(document.hidden){FM_RUN.t=setTimeout(tick,2000);return;}   // tab hidden: no requests
   let run;try{const res=await fetch("/api/film/runs/"+encodeURIComponent(id),{cache:"no-store"});
    if(res.status===404){F.activeRunId=null;save();box.innerHTML="";drawShots();return say("That run is gone from the server, or its stack is hidden.",true);}
    run=(await res.json()).run;}
   catch(e){const st=$("#fm_run_st");if(st)st.textContent="Can\u2019t reach the server. The film goes on";FM_RUN.t=setTimeout(tick,4000);return;}
   if(gen!==FM_RUN.gen)return;
   if(run.status==="queued"||run.status==="running"){showRun(run);FM_RUN.t=setTimeout(tick,2000);}else finishRun(run);};
  if(first)showRun(first);tick();};
 // the rules check over every beat's still prompt: a held one is checked on the server (with the Auto-prefix joined there)
 const fmRulesOk=async()=>{if(!state.settings.rulesOn)return true;fmSyncRefs();const pre=pfxText();
  for(const [k,x] of state.shots.entries()){let b;
   try{b=x.prompt_ref?(pre.trim()?await OMTPriv.compose([pre,{ref:x.prompt_ref}],""):{prompt_ref:x.prompt_ref}):{prompt:pre+(x.prompt||"")};}
   catch(e){say(`Not started. Your rules check, beat ${k+1}: ${e.message}`,true);return false;}
   const c=await post("/api/check",{...b,required:state.settings.required,banned:state.settings.banned});
   if(!c.ok){say(`Not started. Your rules check, beat ${k+1}: `+(c.issues&&c.issues.length?c.issues.join(", "):c.error||"it does not pass your required and banned words"),true);return false;}}
  return true;};
 // a run refused with 410 (a held prompt expired): say so on each beat whose ref is gone; the beats are kept (edit the Story line)
 const markExpired=async msg=>{for(const [i,x] of state.shots.entries())for(const r of [x.prompt_ref,x.motion_ref].filter(Boolean)){let st=0;
   try{st=(await fetch("/api/check",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({prompt_ref:r,required:[],banned:[]})})).status;}catch(e){}
   if(st===410){if($("#fm_busy"+i))beatSay(i,"The words written for this beat have expired on the server. Change What happens to use your own",true);break;}}};
 const startRun=async(only,make,force)=>{if(!state.shots.length)return say("Write or add a beat first.",true);persist();
  if(only!=="videos"&&!await fmRulesOk())return;
  F.activeRunId="starting";say("Starting…");drawShots();let r;
  try{r=await post("/api/film/run",runBody(only,make,force));}catch(e){r={ok:false,error:"can\u2019t reach the server"};}
  if(!r.ok){F.activeRunId=null;drawShots();if(/expired/i.test(r.error||""))markExpired(r.error);return say("Not started: "+(r.error||"the server refused it"),true);}
  F.activeRunId=r.run.id;F.runSeen={id:r.run.id};state.shots.forEach((z,k)=>z.runKey=r.run.id+":"+k);save();say("");attachRun(r.run.id,r.run);
  if(window.OMTShow)OMTShow.open({mode:"film",runId:r.run.id,...showFrom()});};   // pressed here with the page in view: the build-up plays
 // the show's build-up (show.js) gathers the Film page and flies each cast picture (in the run's cast order) into its slot
 const showFrom=()=>({from:$("#view-film"),cast:state.castIds.map(id=>[...document.querySelectorAll("#fm_cast [data-cid]")].find(el=>el.dataset.cid===String(id))).filter(Boolean)});
 // Pro chain (castlock.js): the film body to send with the cast lock run, so the server starts the movie itself when the lock finishes
 const chainBody=async()=>{if(!state.shots.length){say("Write or add a beat first.",true);return null;}persist();
  if(!await fmRulesOk())return null;
  const b=runBody("all",true,false);delete b.lock;delete b.lock_id;return b;};   // the server adds the lock's looks and accepted splits
 // follow the film run the server started after the lock: n = how many beats it was started with (outputs are applied only when the page still has those)
 const followRun=(id,n)=>{if(!id||F.activeRunId)return false;F.activeRunId=id;F.runSeen={id};
  if(!n||n===state.shots.length)state.shots.forEach((z,k)=>z.runKey=id+":"+k);
  save();attachRun(id,null);return true;};
 const runBeat=async(i,act,b)=>{const x=state.shots[i],busy=$("#fm_busy"+i);
  if(act==="fix"){const [id,n]=x.ran.split(":");return OMTShow.open({mode:"film",runId:id,beat:+n});}
  if(act==="del"){fmSyncRefs();const next=state.shots[i+1]||state.shots[i-1];state.shots.splice(i,1);F.at=next?next._k:null;save();titled();drawShots();
   UI.toast(`Beat ${i+1} removed.`,{action:"Undo",ms:9000,run:()=>{state.shots=beatBack(state.shots,x,i);F.at=x._k;save();titled();drawShots();}});return true;}
  GOING.set(x._k,{line:busy,on:true});goOn(shotsEl);beatSay(i,"Starting");
  // a film run, a redraw or another visit to this page may have come in between: the page as it stands now is drawn
  const over=()=>{const f=window.FILM_API;save();f.drawShots();return f;};
  try{if(act==="img"){if(!selModel(iSel).id)throw new Error("Pick a model for the stills first: Idea, Fine tune");
     fmSyncRefs();const sb={...stillBody(x),...stk()};if(!String(sb.prompt||"").trim()&&!sb.prompt_ref)throw new Error("Say what happens in this beat first");
     {const lp=await refLabel(fmPf(sb),sb.model_id,cast().length,"image");delete sb.prompt_ref;Object.assign(sb,lp);}
     const r=await genImage(sb,busy,"Making the still",false);if(!r){GOING.delete(x._k);over();return false;}x.sent=sb.prompt_ref?{}:{img:sb.prompt};
     x.image=r.file?"/out/"+r.file:r.image;x.video=null;x.imageId=null;if(x.sent)delete x.sent.vid;  /* a server link: survives reloads, works on every device */}
   else if(act==="sfx"){fmSyncRefs();const r=await addSound(x.video,fmPf(x,true),busy,F.stack||null);x.video=r.video;
     await idbPut({kind:"video",b64:r.video,prompt:(x.motion||"")+" [+sound]"});}
   else{if(!x.image)throw new Error("Make the still first");
     fmSyncRefs();const vb={...clipBody(x,i),...stk()};
     if(vb.ref_images&&vb.ref_images.length){const lp=await refLabel(fmPf(vb),vb.model_id,vb.ref_images.length,"video");delete vb.prompt_ref;Object.assign(vb,lp);}
     const r=await genVideo(vb,busy,"Making the clip",false);x.video=r.video;x.sent={...(x.sent||{})};if(vb.prompt_ref)delete x.sent.vid;else x.sent.vid=vb.prompt;await idbPut({kind:"video",b64:r.video,prompt:x.motion,seed:r.seed});}
   GOING.delete(x._k);over().fresh();return true;}
  catch(e){const mine=e.message==="stopped";   // you cancelled it: said once, and not as a fault
   if(mine)GOING.delete(x._k);else{lineSay(busy,e.message,true);GOING.set(x._k,{line:busy,on:false});}   // (its own line says so: the beat may have been removed meanwhile, and come back with Undo)
   over();if(mine)beatSay(state.shots.indexOf(x),"Cancelled");return false;}};
 const runAll=async act=>{const list=state.shots.map((x,i)=>i).filter(i=>act==="img"?!state.shots[i].image:(state.shots[i].image&&!state.shots[i].video));let force=false;
  if(!list.length){const w=act==="img"?"still":"clip";
   if(!await UI.ask({title:`Every beat has a ${w}`,text:`Make all of them again? The ${w}s you have stay in the Library.`,yes:"Make them again",no:"Keep them"}))return;force=true;}
  await startRun(act==="img"?"images":"videos",false,force);};
 const direct=async upgrade=>{persist();fmSyncRefs();const ib=OMTPriv.field($("#fm_idea"),"idea"),idea=ib.idea.trim();   // ✨ on the idea / style: sent as refs
  if(!idea&&!ib.idea_ref&&!upgrade){tabTo("idea");wsay("Write the idea first. One sentence is enough.");return $("#fm_idea").focus();}
  const body={...ib,idea,route:F.route,total_seconds:+val("#fm_total")||null,clip_seconds:Math.min(+val("#fm_clip")||5,cmax()),
   beats:+val("#fm_beats")||null,image_model_id:selModel(iSel).id||null,video_model_id:selModel(vSel).id||null,cast:cast().length,...OMTPriv.field($("#fm_style"),"style"),deep:$("#fm_deep").checked};
  if(upgrade){body.draft=state.shots.map(x=>({title:x.title||"",prompt:x.prompt||"",motion:x.motion||"",...fmRefs(x),seconds:+x.seconds||null}));   // held text: the server's ref wins over "prompt"
   if(!body.beats)body.beats=state.shots.length;}
  $("#fm_create").disabled=$("#fm_upgrade").disabled=true;
  wsay((upgrade?"Improving the beats":"Writing the beats")+(body.deep?". This takes about two minutes…":"…"));const old={shots:state.shots,title:F.title,logline:F.logline,stack:F.stack,movie:F.movie,at:F.at},was=F.tab;
  try{const r=await post("/api/direct",body);if(!r.ok)throw new Error(r.error||"the writer did not answer");
   state.shots=r.beats.map(x=>fmBeat({title:x.title,line:x.line||"",prompt:x.scene||"",motion:x.motion||"",prompt_ref:x.prompt_ref,motion_ref:x.motion_ref,seconds:x.seconds,image:null,video:null,written:true}));if(!upgrade)F.stack=null;   // a new film is not tied to a stack
   F.title=r.title||"";F.logline=r.logline||"";F.at=null;wsay("");const put=()=>{showMovie(F.movie);titled();save();drawShots();};F.movie=null;put();say("");tabTo("beats");
   UI.toast(`${plural(r.beats.length,"beat")}, ${r.total} s. Read them first, then make the stills.`,{action:"Undo",ms:12000,run:()=>{state.shots=old.shots;Object.assign(F,{title:old.title,logline:old.logline,stack:old.stack,movie:old.movie,at:old.at});put();if(!state.shots.length)tabTo(was);}});}
  catch(e){wsay(`Nothing changed: ${UI.plain(e.message)}`,true);}
  finally{$("#fm_create").disabled=false;syncBtns();}};
 // wire up
 for(const [id,k] of [["#fm_idea","ideaRef"],["#fm_style","styleRef"]]){const v=F[k],el=$(id);if(v&&v.ref&&el&&el.value===v.for)OMTPriv.setRef(el,v.ref);}
 if(F.img||F.vid){pick(iSel,F.img);pick(vSel,F.vid);}else applyRoute(F.route);
 if(F.vcfg===""){vidDefaults();persist();}
 $("#fm_routes").onclick=e=>{const b=e.target.closest("[data-route]");if(b){applyRoute(b.dataset.route);$("#fs_route").close();}};
 $("#fs_len .nums").onclick=e=>{const b=e.target.closest("[data-total]");if(b){$("#fm_total").value=b.dataset.total;persist();lenHint();}};
 $("#view-film .ftabs").onclick=$("#ft_beats").onclick=e=>{const b=e.target.closest("[data-ft],[data-at],[data-do=mark]");if(!b)return;const d=b.dataset;   // tabs, the strip, good or bad
  if(d.ft)tabTo(d.ft);else if(d.at)lookAt(d.at);else{const it=state.library.find(i=>i.id===lid(d.id));if(it)OMTMark([it],d.k||null);}};
 iSel.onchange=()=>{persist();bar();};
 vSel.onchange=()=>{vidDefaults();soundHint();lenHint();persist();drawShots();vloraShow("fm",selModel(vSel),F.vlf);};
 vloraShow("fm",selModel(vSel),F.vlf);$("#fm_vlf").addEventListener("change",persist);
 $$("#view-film input, #view-film textarea").forEach(el=>{if(!el.dataset.f)el.addEventListener("change",()=>{persist();lenHint();bar();});});
 let typing;[$("#fm_idea"),$("#fm_style")].forEach(el=>el.addEventListener("input",()=>{clearTimeout(typing);typing=setTimeout(()=>{if(el.isConnected)persist();},400);}));   // a phone may close the page before the box is left
 ["#fm_total","#fm_clip","#fm_beats"].forEach(id=>$(id).addEventListener("input",lenHint));
 $("#fm_vfps").addEventListener("change",drawShots);
 $("#fm_create").onclick=()=>direct(false);
 $("#fm_upgrade").onclick=()=>direct(true);
 $("#fm_allimg").onclick=()=>runAll("img");
 $("#fm_allvid").onclick=()=>runAll("vid");$("#fm_first").onclick=()=>$("#fm_allimg").click();
 // one click: fill in what's missing, then stitch all clips into one movie
 $("#fm_movie").onclick=async()=>{if(!state.shots.length)return say("Write or add a beat first.",true);
  if(window.castLock)return castLock.makeMovie();   // Pro: asks "Lock the cast first?" when the lock is missing or stale
  await startRun("all",true,false);};
 if(F.activeRunId==="starting")F.activeRunId=null;
 if(F.activeRunId)setTimeout(()=>attachRun(F.activeRunId,null),0);   // re-attach: progress, or the outputs of a run that finished while the page was closed
 $("#fm_add").onclick=()=>{const x=fmBeat({seconds:Math.min(+val("#fm_clip")||5,cmax())});state.shots.push(x);titled();drawShots();lookAt(x._k);if(UI.wide.matches)$(`[data-k="${x._k}"][data-f="line"]`,shotsEl).focus();};
 F.tab=["idea","cast","beats"].find(k=>k===part)||F.tab||(state.shots.length?"beats":"idea");titled();soundHint();lenHint();drawShots();showMovie(F.movie);tabTo(F.tab);OMTMake.timed().then(()=>{if($("#fm_shots")===shotsEl)bar();});recheck();
 // the cast: only the people in it, large; more are added from the library
 const drawCast=async refetch=>{if(refetch)await stacksFetch();if(!$("#fm_cast"))return;
  const who=cast(),lk=F.lock&&F.lock.rec&&F.lock.rec.characters||[],left=state.legacyCast.length;
  $("#fm_cast").innerHTML=(who.length?who.map((c,i)=>`<figure><button type="button" class="pic" data-see="${i}" aria-label="Open person ${i+1}"><img data-cid="${esc(c.id)}" src="${esc(c.server?c.thumb+"?big=1":c.b64)}" alt=""></button><figcaption><b>${esc((lk.find(z=>z.cast_index===i)||{}).name||`Person ${i+1}`)}</b><button type="button" class="txt" data-out="${esc(c.id)}" aria-label="Take person ${i+1} out">Take out</button></figcaption></figure>`).join("")
   :`<p class="none">${state.castHidden?"The cast is in a stack behind your PIN. Unlock it in the Library, under Stacks.":"Nobody yet. Add up to four people, and every still follows their pictures."}</p>`)
  +(left?`<p class="sub" id="fm_cast_note">${plural(left,"cast picture")} saved only on this device can\u2019t join the shared cast. <button type="button" class="chip" id="fm_cast_clr">Forget ${left>1?"them":"it"}</button></p>`:"");
  $("#fm_who").hidden=who.length>=4||!!state.castHidden;const clr=$("#fm_cast_clr");if(clr)clr.onclick=()=>{state.legacyCast=[];save();drawCast();};};
 const castSwap=async ids=>{for(const id of ids){const r=await castToggle(id);if(!r.ok){tell(r.error);break;}}drawCast();drawShots();refreshLib();};
 $("#fm_cast").onclick=e=>{const b=e.target.closest("[data-see],[data-out]");if(!b)return;if(b.dataset.out)return castSwap([lid(b.dataset.out)]);openViewer(cast(),+b.dataset.see,{from:b.querySelector("img")});};
 $("#fm_who").onclick=async()=>{const had=state.castIds.slice(),now=await UI.pick({title:"Who is in the film?",max:4,chosen:had});if(now)castSwap([...had.filter(x=>!now.some(y=>String(y)===String(x))),...now.filter(x=>!had.some(y=>String(y)===String(x)))]);};
 window.redrawCast=()=>drawCast(true);drawCast();
 window.FILM_API={startRun,drawShots,fresh,say,chainBody,followRun,showFrom,recheck,seen:()=>JSON.stringify(seen())!==shotsEl.__seen&&drawShots()};if(window.castLock)castLock.mount();   // Cast Lock card (frontend/castlock.js)
 // hand-off from the Library's Arrange screen: sessionStorage "omt_send" = {to:"film", shots:[...], autoMovie:bool, title, arrKey}
 const askHandoff=n=>new Promise(res=>{let v=null;   // "replace" | "add" | null = change nothing
  const d=UI.sheet({title:`This film already has ${plural(n,"beat")}`,done:"Cancel",after:()=>res(v),body:UI.optRow({attr:'data-h="replace"',name:n===1?"Replace it":`Replace all ${n}`,note:"What they made stays in the Library"})+UI.optRow({attr:'data-h="add"',name:"Add the new ones after them"})});
  d.addEventListener("click",e=>{const b=e.target.closest("[data-h]");if(b){v=b.dataset.h;d.close();}});});
 {let snd=null;try{snd=JSON.parse(sessionStorage.getItem("omt_send")||"null");}catch(e){}
  let hold=false;
  if(snd&&snd.to==="film"&&Array.isArray(snd.shots)&&F.activeRunId){const id=F.activeRunId;let st=null,run=null;
   try{const res=await fetch("/api/film/runs/"+encodeURIComponent(id),{cache:"no-store"});
    if(res.status===404)st="gone";else if(res.ok){run=(await res.json()).run;st=run&&run.status;}}catch(e){st=null;}
   if(F.activeRunId===id&&(st==="gone"||st==="done"||st==="error"||st==="cancelled")){   // the run is over: take its outputs, release the beats
    FM_RUN.gen++;clearTimeout(FM_RUN.t);if(run)applyRun(run);
    F.activeRunId=null;state.shots.forEach(z=>{if(z.runKey&&z.runKey.startsWith(id+":"))delete z.runKey;});
    if(run&&run.movie)F.movie="/out/"+run.movie;
    save();const box=$("#fm_run");if(box)box.innerHTML="";drawShots();}
   else if(F.activeRunId){hold=true;   // still going (or the server could not be asked): refuse, and keep the beats for later
    $("#fm_note").textContent=`${plural(snd.shots.length,"beat")} from the Library ${snd.shots.length===1?"waits":"wait"} until this film is finished. Open Film again then${st?"":" (the server can\u2019t be reached right now)"}.`;}}
  if(!hold&&snd&&snd.to==="film"&&Array.isArray(snd.shots)){sessionStorage.removeItem("omt_send");$("#fm_note").textContent="";
   const sec=Math.min(+val("#fm_clip")||5,cmax());
   const add=snd.shots.filter(x=>x&&typeof x==="object").map(x=>fmBeat({title:x.title,line:x.line,prompt:x.prompt,motion:x.motion,prompt_ref:x.prompt_ref,motion_ref:x.motion_ref,written:true,   // written beats keep their refs
    seconds:+x.seconds>0?+x.seconds:sec,image:x.image||null,video:x.video||null,...(+x.trim>0?{trim:+x.trim}:{})}));
   if(add.length){const had=state.shots.length;let how="replace";if(had)how=await askHandoff(had);
    if(!how)say("Nothing changed.");   // Cancel: nothing changes, nothing runs
    else{state.shots=how==="replace"?add:state.shots.concat(add);if(how==="replace"&&snd.title)F.title=String(snd.title);if(how==="replace"){F.logline="";F.movie=null;}F.at=null;
     if(how==="replace")F.stack=snd.stack?String(snd.stack):null;else if(snd.stack)F.stack=String(snd.stack);   // results go back into the source stack
     {const box=$("#fm_run");if(box&&!F.activeRunId)box.innerHTML="";}
     save();titled();showMovie(F.movie);drawShots();F.at=add[0]._k;tabTo("beats");
     say(`${plural(add.length,"beat")} from the Library ${how==="replace"?"added.":"added after yours."}${snd.autoMovie&&how!=="replace"?" Press Make the movie when you are ready.":""}`);
     // auto-run only for Replace (or when there were no beats): never on top of beats the user kept
     if(snd.autoMovie&&how==="replace"){if(snd.arrKey)try{localStorage.removeItem(snd.arrKey);}catch(e){}   // made: the saved arrangement is done
      setTimeout(()=>{if($("#fm_movie")&&!$("#fm_movie").disabled)$("#fm_movie").click();},0);}}}}}};

const filmOn=()=>window.FILM_API&&$("#p-film").classList.contains("on");
["omt:library","omt:marked"].forEach(k=>document.addEventListener(k,()=>{if(filmOn())FILM_API.seen();}));
addEventListener("omt:finished",e=>{if(filmOn()&&e.detail.some(j=>j.kind==="film"))FILM_API.recheck();});

// ---- Models & Settings ----
// part: one card by itself (#/settings/models, from More); without it the whole page with buttons to jump
const SETTINGS_PARTS={pin:"Troubleshooting",switches:"Switches",helpers:"Prompt helpers",runtime:"Runtime",models:"Models",writers:"Writer prompts"};
render.settings=part=>{part=Object.hasOwn(SETTINGS_PARTS,part||"")?part:"";$("#p-settings h1").textContent=part?SETTINGS_PARTS[part]:"Models and settings";$("#view-settings").dataset.part=part;
 const s=state.settings,named=state.models.filter(m=>m.repo_id);   // FastPAN2 runs from its own folder and has no repo-id to override
 $("#view-settings").innerHTML=`
 <div class="card" data-part="helpers"><h2>Prompt helpers</h2><p class="sub">Your own words and rules, saved in this browser.</p>
  <label for="st_pfx">Auto-prefix: put in front of every picture prompt while it is on</label><textarea id="st_pfx" rows="3">${UI.esc(s.autoPrefix)}</textarea>
  <div class="row"><div><label for="st_pfxon">Auto-prefix</label><select id="st_pfxon">${onOff(s.prefixOn)}</select></div>
   <div><label for="st_rules">Rules check</label><select id="st_rules">${onOff(s.rulesOn)}</select></div></div>
  <label for="st_req">Words a prompt must have, with commas between</label><input id="st_req" value="${UI.esc(s.required.join(", "))}">
  <label for="st_ban">Words a prompt must not have</label><input id="st_ban" value="${UI.esc(s.banned.join(", "))}"></div>
 <div class="card" data-part="runtime"><h2>Runtime</h2><p class="sub">What models run on. Leave it at cuda and bf16 unless a model needs something else.</p><div class="row">
  <div><label for="st_dev">Device</label><select id="st_dev">${["cuda","cpu"].map(v=>`<option${s.device===v?" selected":""}>${v}</option>`).join("")}</select></div>
  <div><label for="st_dt">Precision</label><select id="st_dt">${["bf16","fp16","fp32"].map(v=>`<option${s.dtype===v?" selected":""}>${v}</option>`).join("")}</select></div></div></div>
 <div class="card" data-part="models"><h2>Models</h2><details class="fold"${part==="models"?" open":""}><summary>Where each one is loaded from (${named.length})</summary><p class="sub">The Hugging Face name or the folder of each model. Clear a box to go back to the built-in one.</p>
  ${named.map(m=>`<label for="st_m_${m.id}">${m.label}${repoOf(m).startsWith("your-user/")?" (not set yet)":""}</label>
   <input id="st_m_${m.id}" data-mid="${m.id}" value="${repoOf(m)}" placeholder="${m.repo_id}" autocapitalize="off" spellcheck="false">`).join("")}</details></div>
 <div class="st-save" data-part="helpers runtime models"><button id="st_save" class="big">${part?"Save":"Save helpers, runtime and models"}</button> <span class="hint" id="st_ok" role="status"></span></div>`;
 $("#st_save").onclick=()=>{const list=v=>v.split(",").map(x=>x.trim()).filter(Boolean);
  Object.assign(s,{device:$("#st_dev").value,dtype:$("#st_dt").value,autoPrefix:$("#st_pfx").value,
   autoPrefixRef:OMTPriv.ref($("#st_pfx"))||null,autoPrefixRefFor:$("#st_pfx").value,   // a rewritten Auto-prefix stays on the server
   prefixOn:$("#st_pfxon").value=="1",rulesOn:$("#st_rules").value=="1",required:list($("#st_req").value),banned:list($("#st_ban").value)});
  s.repoOverrides={};$$("[data-mid]").forEach(el=>{const m=modelById(el.dataset.mid);const v=el.value.trim();if(v&&v!==m.repo_id)s.repoOverrides[m.id]=v;});
  save();render.settings(part);$("#st_ok").textContent="Saved.";};
 if(s.autoPrefixRef&&s.autoPrefixRefFor===s.autoPrefix)OMTPriv.setRef($("#st_pfx"),s.autoPrefixRef);};
addEventListener("omt:ref-expired",e=>{const s=state.settings;if(s.autoPrefixRef&&e.detail.ids.includes(s.autoPrefixRef)){s.autoPrefixRef=null;save();}});


// ---- Activity, the box tools: a sheet over the page, asked for only while it is open. ----
let _boxTimer;
render.box=part=>{const v=$("#view-box"),esc=UI.esc;clearInterval(_boxTimer);v.innerHTML=UI.sheetHTML("bx","Box tools",`<dl class="facts" id="bx_stat"></dl>
  <div class="btns"><button type="button" class="chip" id="bx_free">Empty the picture memory</button><button type="button" class="chip" id="bx_rst">Restart OMT</button><button type="button" class="chip" id="bx_upd">Update and restart</button><button type="button" class="chip" id="bx_ref">Check again</button></div>
  <p class="sub" id="bx_msg" role="status"></p>
  <div class="flds">${field("Idle minutes before it sleeps by itself",`<input id="ah_min" type="number" inputmode="numeric" min="5" value="${(window.omtJobs&&omtJobs.autohib||{}).minutes||30}">`,"all")}</div>
  <h3>Server log</h3><pre id="bx_log"></pre>`);
 const d=$("#bx"),msg=t=>{$("#bx_msg").textContent=t;},row=(k,t)=>`<dt>${k}</dt><dd>${esc(t)}</dd>`,gb=n=>n==null?"?":Math.round(n),says=t=>!t||/^(error|fatal)\b/.test(t)?"Not known":t;
 async function refresh(){if(!d.isConnected||!d.open)return clearInterval(_boxTimer);
  try{const s=await(await fetch("/api/box/status")).json(),g=s.gpu;
   $("#bx_stat").innerHTML=row("OMT",`${s.busy?"Making something":"Idle"}, running for ${upFor(s.uptime_s)}`)+row("Card",g?`${g.name}, ${g.util_pct}% busy`:says(s.gpu_raw))
    +(g?row("Picture memory",`${gb(g.mem_used_mb/1024)} of ${gb(g.mem_total_mb/1024)} GB`):"")+row("Memory",`${gb(s.ram_gb.MemAvailable)} of ${gb(s.ram_gb.MemTotal)} GB free`)
    +row("Model disk",s.volume_mounted?`${gb(s.volume.used_gb)} of ${gb(s.volume.total_gb)} GB used`:"Not connected")+row("Loaded now",s.loaded_models.length?s.loaded_models.join(", "):"Nothing")+row("Version",says(s.commit));
   const l=await(await fetch("/api/box/logs?n=80")).json(),el=$("#bx_log");
   if(!l.ok&&!l.lines){el.textContent=l.error||"The server log is not available.";return;}   // hidden prompts: "unlock Troubleshooting to read the server log"
   const end=el.scrollTop+el.clientHeight>=el.scrollHeight-20,t=(l.lines||[]).join("");if(el.textContent!==t){el.textContent=t;if(end)el.scrollTop=el.scrollHeight;}
  }catch(e){$("#bx_stat").innerHTML=row("OMT","Not answering. It may be restarting, asleep or off");}}
 async function act(path,ask){if(ask&&!await UI.ask(ask))return;msg("Working…");
  try{const r=await(await fetch("/api/box/"+path,{method:"POST"})).json();msg(r.msg||(r.ok?"Done.":"The server refused it."));}catch(e){msg("Sent. The server went down to restart.");}
  setTimeout(refresh,1500);}
 $("#bx_ref").onclick=refresh;$("#bx_free").onclick=()=>act("free");
 $("#bx_rst").onclick=()=>act("restart",{title:"Restart OMT?",text:"Anything being made right now is lost. It is back in about a minute.",yes:"Restart it"});
 $("#bx_upd").onclick=()=>act("update",{title:"Update and restart?",text:"This fetches the newest version. Anything being made right now is lost.",yes:"Update it"});
 $("#ah_min").onchange=()=>post("/api/autohib",{minutes:Math.max(5,+$("#ah_min").value||30)}).then(()=>window.omtJobsKick&&omtJobsKick(0));
 d.addEventListener("sheet:open",()=>{clearInterval(_boxTimer);_boxTimer=setInterval(refresh,5000);refresh();});if(part==="box")UI.open(d);};

// ---- Prompt Lab: one idea becomes a handful of prompts, each gets a picture, you vote, and the writer makes the next ones.
// Four switchable modes (Vision-Led, Rolling-Prompt, Control-Probing, Winners-Send). ----
/* lab */
// a prompt remembers the job of its picture until the picture is here: what was finished while the phone was locked is found again
const labFill=(pop,lib)=>{let n=0;for(const x of pop){const it=x.job&&lib.find(i=>i.job===x.job);if(!it)continue;x.file=it.file;x.full=!!x.jobFull;for(const k of["job","jobFull","img","err"])delete x[k];n++;}return n;};
// a quick picture takes 12 steps, or the model's own number when that is smaller (a Turbo one is done after 8)
const quickSteps=d=>Math.min(12,(d&&d.steps)||12);
/* end lab */
const OPT_LEVELS={basic:{vision:false,rolling:false,probe:false,send:false},smart:{vision:false,rolling:true,probe:true,send:true},full:{vision:true,rolling:true,probe:true,send:true}};
const OPT_MODES=[["vision","Vision-Led","The writer looks at the pictures you voted on, not only at their words"],["rolling","Rolling-Prompt","Liked ones carry over unchanged into the next round"],
 ["probe","Control-Probing","A new prompt changes one thing and keeps its seed, so you see which change helped"],["send","Winners-Send","Use a result in Make or Film, or save its prompt as a preset"]];
const optLoad=()=>{try{return JSON.parse(localStorage.getItem("omt_opt")||"null");}catch(e){return null;}};
const optSave=O=>{try{const strip=p=>p.map(x=>({...x,img:x.file?undefined:x.img&&String(x.img).startsWith("data:")?undefined:x.img}));
 localStorage.setItem("omt_opt",JSON.stringify({...O,pop:strip(O.pop),history:O.history.slice(-30).map(h=>({...h,pop:strip(h.pop)}))}));}catch(e){}};
// pictures on their way: followed once each, also after a reload; the page that is open now draws them
const LAB={on:new Set(),lives:new Map(),draw:()=>{},still(){for(const l of LAB.lives.values())l.stop();LAB.lives.clear();},
 wait(x){const job=x.job;if(!job||LAB.on.has(job))return;LAB.on.add(job);follow(job).then(f=>{LAB.on.delete(job);if(x.job!==job)return;
  if(f.ok){x.file=f.file;x.full=!!x.jobFull;delete x.img;delete x.err;}else x.err=f.cancelled?"Stopped":"Not made: "+f.error;delete x.job;delete x.jobFull;if(state.opt)optSave(state.opt);LAB.draw(x);});}};
render.optimize=()=>{const v=$("#view-optimize"),{esc,ic,plural}=UI;
 const O=state.opt||(state.opt=Object.assign({describe:"",avoid:"",style:"",n:6,seedBase:1000,gen:0,pop:[],history:[],level:"full",quality:"preview",
  modes:{...OPT_LEVELS.full},model:""},optLoad()||{}));
 const all=()=>O.history.flatMap(h=>h.pop).concat(O.pop);labFill(all(),state.library);LAB.still();
 v.innerHTML=`<div class="lab"><details class="fold" id="ol_idea"${O.pop.length&&!UI.wide.matches?"":" open"}><summary>The idea</summary>
   <label for="op_desc">What you want</label><textarea id="op_desc" rows="3" placeholder="One idea, in a sentence or two">${esc(O.describe)}</textarea>
   <label for="op_avoid">What to avoid, in every picture</label><input id="op_avoid" value="${esc(O.avoid)}">
   <label for="op_style">Style, added to every prompt</label><input id="op_style" value="${esc(O.style)}">
   <select id="op_model" hidden>${modelOpts("t2i")}</select>
   <div class="cells"><button type="button" id="ol_m"><small>Model</small><b></b></button><button type="button" data-sheet="ol_set"><small>Prompts</small><b></b></button><button type="button" data-sheet="ol_set"><small>Level</small><b></b></button></div>
   <p class="sub" id="op_guide"></p></details>
  <section class="lab-r" id="ol_r"><div class="lh"><h2>Round <span id="op_gen"></span></h2></div><div class="chips" id="op_hist" role="group" aria-label="Every round"></div><p class="sub" id="op_viewing"></p><div class="lab-w" id="op_grid" data-vw-group></div></section></div>
  <div class="fbar"><p id="op_stat" role="status"></p><div class="frow"><button type="button" class="shutter row" id="op_evolve"><span class="lens"></span><span><strong>Evolve</strong><small id="op_votes"></small></span></button>
   <button type="button" class="shutter row" id="op_cont"><span class="lens"></span><span><strong>Go on from this round</strong><small>It becomes the newest one</small></span></button></div></div>
  ${UI.sheetHTML("ol_set","Rounds",`<div class="flds">${field("Prompts in each round",`<input id="op_n" type="number" inputmode="numeric" min="2" max="12" value="${O.n}">`)}${field("First seed",`<input id="op_seed" type="number" inputmode="numeric" value="${O.seedBase}">`)}
    ${field("Pictures",`<select id="op_q"><option value="preview">Quick</option><option value="full">Full quality</option></select>`)}${field("Level",`<select id="op_level"><option value="basic">Basic</option><option value="smart">Smart</option><option value="full">Full</option><option value="custom">Custom</option></select>`)}</div><p class="sub" id="op_how"></p>
   ${OPT_MODES.map(([k,t,d])=>`<label class="sw"><span>${t}<small>${d}</small></span><input type="checkbox" role="switch" data-mode="${k}"${O.modes[k]?" checked":""}></label>`).join("")}
   <div class="btns"><button type="button" class="chip" id="op_export">${ic("save")}Save every round as a file</button></div>`)}`;
 // "Write the prompts" is the gold button of an empty page; after that it is "Start again", next to the round
 const start=document.createElement("div");start.innerHTML=`<button type="button" id="op_start"></button>`;const sb=start.firstElementChild;
 const grid=$("#op_grid"),stat=(t,bad)=>{const e=$("#op_stat");e.textContent=t||"";e.classList.toggle("bad",!!bad);},mSel=$("#op_model");
 {const o=[...mSel.options].find(o=>o.dataset.id===O.model);if(o)mSel.selectedIndex=o.index;}
 $("#op_q").value=O.quality;$("#op_level").value=O.level;
 let viewing=null,busy=false;   // viewing: index into history while an earlier round is on the page
 const md0=()=>selModel(mSel),shown=()=>viewing===null?O.pop:O.history[viewing].pop,votes=()=>O.pop.filter(x=>x.vote).length,src=x=>x.file?"/out/"+x.file:(x.img||"");
 const bar=()=>{const has=!!O.pop.length,old=viewing!==null,n=votes(),b=$$("#ol_idea .cells b"),ev=$("#op_evolve"),home=has?$("#ol_r .lh"):$("#view-optimize .frow");
  if(sb.parentElement!==home)home.append(sb);sb.className=has?"txt":"shutter row";sb.disabled=busy;sb.innerHTML=has?"Start again":`<span class="lens">${UI.small(O.n,0)}</span><span><strong>Write ${plural(O.n,"prompt")}</strong><small>and make a picture of each</small></span>`;
  ev.hidden=!has||old;ev.disabled=busy||n<1;$(".lens",ev).innerHTML=UI.small(O.n,n);$("#op_votes").textContent=n?`the next round from ${plural(n,"vote")}`:"Vote first: Good or Bad";
  $("#op_cont").hidden=!old;$("#op_cont").disabled=busy;$("#op_cont .lens").innerHTML=UI.small(1,0);$("#ol_r").hidden=!has;$("#op_gen").textContent=old?O.history[viewing].gen:O.gen;
  b[0].textContent=OMTMake.nameOf(mSel);b[1].textContent=O.n;b[2].textContent=O.level[0].toUpperCase()+O.level.slice(1);$("#op_guide").textContent=guideText(md0());$("#op_how").textContent=`Quick pictures take ${quickSteps(md0().defaults)} steps, at 768 pixels.`;
  $("#op_hist").innerHTML=O.history.length?O.history.map((h,k)=>`<button type="button" data-h="${k}" aria-pressed="${viewing===k}" aria-label="Round ${h.gen}">${h.gen}</button>`).join("")+`<button type="button" data-h="now" aria-pressed="${!old}">${O.gen}, newest</button>`:"";
  $("#op_viewing").textContent=old?"An earlier round. Your votes on it are kept as they were.":"";};
 const sync=()=>{O.describe=$("#op_desc").value;O.avoid=$("#op_avoid").value;O.style=$("#op_style").value;O.n=Math.max(2,Math.min(12,+$("#op_n").value||6));O.seedBase=+$("#op_seed").value||1000;O.model=md0().id||"";optSave(O);bar();};
 for(const id of["op_desc","op_avoid","op_style","op_n","op_seed"])$("#"+id).addEventListener("change",sync);
 mSel.onchange=()=>{O.model=md0().id||"";optSave(O);bar();};$("#ol_m").onclick=()=>OMTMake.chooseModel(mSel,d=>({w:d.width||1024,h:d.height||1024}));
 $("#op_q").onchange=()=>{O.quality=$("#op_q").value;optSave(O);};
 $("#op_level").onchange=()=>{const L=$("#op_level").value;O.level=L;if(OPT_LEVELS[L])O.modes={...OPT_LEVELS[L]};$$("[data-mode]",v).forEach(c=>c.checked=!!O.modes[c.dataset.mode]);optSave(O);draw();};
 $$("[data-mode]",v).forEach(c=>c.onchange=()=>{O.modes[c.dataset.mode]=c.checked;O.level="custom";$("#op_level").value="custom";optSave(O);draw();});

 // a lab item's prompt + the style box: text, or {prompt_ref} when either is held on the server (hidden prompts)
 const labPrompt=x=>{const se=$("#op_style"),sp=se?OMTPriv.part(se):O.style;
  return OMTPriv.compose([x.prompt_ref?{ref:x.prompt_ref}:String(x.prompt||"").trim(),OMTPriv.isRef(sp)?sp:String(sp||"").trim()],", ");};
 const labBox=(id,name,v)=>{const el=$(id);return el?OMTPriv.field(el,name):{[name]:v};};
 // hand one picture to the server; it is drawn when it is here (LAB.wait), whatever this page does meanwhile
 const shoot=async(x,full)=>{const md=md0(),repo=repoOf(md)||mSel.value,d=md.defaults||{};
  const W=d.width||1024,H=d.height||1024,k=full?1:768/Math.max(W,H);delete x.err;
  try{const pr=await labPrompt(x),av=$("#op_avoid");
   const r=await genImage({repo_id:repo,model_id:md.id||null,...pr,...(av?OMTPriv.field(av,"negative_prompt"):{negative_prompt:O.avoid}),
    width:r32(W*Math.min(1,k)),height:r32(H*Math.min(1,k)),steps:full?(d.steps||30):quickSteps(d),guidance:d.guidance??4,
    seed:x.seed,device:state.settings.device,dtype:state.settings.dtype},null,"",{quiet:true,later:true});
   if(r&&r.job){x.job=r.job;if(full)x.jobFull=true;LAB.wait(x);}else x.err="Not sent";}
  catch(e){x.err="Not sent: "+e.message;}
  optSave(O);LAB.draw(x);return!!x.job;};
 const shootAll=async()=>{for(const x of O.pop.slice())if(!src(x)&&!x.job&&!await shoot(x,O.quality==="full")&&/reach|connection/i.test(x.err||""))break;};

 const nameIt=was=>UI.askText({title:"Save as a preset",label:"Name",value:was,yes:"Save it"});
 const send=async(x,to)=>{let pp;try{pp=await labPrompt(x);}catch(e){return tell("Not sent: "+e.message);}const p=pp.prompt||"",held=pp.prompt_ref||null;
  if(to==="preset"){const name=await nameIt(held?"Prompt Lab":p.slice(0,40));if(!name)return;
   const ps=JSON.parse(localStorage.getItem("omt_presets")||"[]");ps.unshift({name,prompt:p,...(held?{prompt_ref:held}:{}),model:md0().id||null,t:Date.now()});
   localStorage.setItem("omt_presets",JSON.stringify(ps.slice(0,100)));return UI.toast(`Saved "${name}". It is in Make, under Saved presets.`);}
  if(to==="film"){state.shots.push({title:"From Prompt Lab",line:"",written:true,prompt:p,...(held?{prompt_ref:held}:{}),motion:"",seconds:(state.film&&state.film.clip)||5,image:src(x)||null,video:null});
   save();location.hash="#/film";return;}
  sessionStorage.setItem("omt_send",JSON.stringify({to,prompt:p,...(held?{prompt_ref:held}:{}),from:"the Prompt Lab",id:x.file?"s:"+x.file:null,src:src(x)}));location.hash="#/";};
 const uses=x=>[...(src(x)&&!x.full&&!x.job&&viewing===null?[["full","Make it at full quality","The same words and the same seed"]]:[]),
  ...(O.modes.send&&src(x)?[["image","Make more with these words","Opens Make with the words filled in"],["remix","Edit this picture","Opens Make, on Edit"],["film","Add it to the film","A new beat with this picture as its still"],["preset","Save the words as a preset","Make lists it under Saved presets"]]:[])];
 function use(x){const d=UI.sheet({title:"Use this one",done:"Cancel",body:uses(x).map(([k,name,note])=>UI.optRow({attr:`data-use="${k}"`,name,note})).join("")});
  d.addEventListener("click",e=>{const b=e.target.closest("[data-use]");if(!b)return;d.close();if(b.dataset.use==="full")shoot(x,true);else send(x,b.dataset.use);});}

 function tile(x){const d=document.createElement("figure"),ro=viewing!==null,s=src(x),see=OMTPriv.unlocked||!OMTPriv.hiding,words=(OMTPriv.unlocked||!OMTPriv.hiding)?esc(x.prompt):"";d.className="lt";
  const how=[x.kept?"Kept from the last round":"",x.changed&&see?"Changed: "+x.changed:"",x.full?"Full quality":"",ro&&x.vote?x.vote===1?"Voted good":"Voted bad":""].filter(Boolean).join(". ");
  d.innerHTML=`<div class="screen">${s?`<img src="${esc(x.file?`/api/thumb/${encodeURIComponent(x.file)}?big=1`:s)}" data-full="${esc(s)}" alt="" loading="lazy" data-vw data-prompt="${words}"><button type="button" class="vw-x" aria-label="Open the picture"></button>`:""}<i class="fb${x.err?" bad":""}">${esc(x.err||"")}</i></div>
   ${ro?"":`<div class="judges"><button type="button" class="gb bad" data-v="-1" aria-pressed="${x.vote===-1}">${ic("x")}Bad</button><button type="button" class="gb good" data-v="1" aria-pressed="${x.vote===1}">${ic("ok")}Good</button></div>`}
   <p class="sub">${esc(how)}</p>${words?`<button type="button" class="w" aria-expanded="false"><span data-cut>${words}</span></button>`:""}
   ${uses(x).length?`<button type="button" class="chip" data-a="use">Use this one</button>`:!s&&!x.job&&!ro?`<button type="button" class="chip" data-a="make">Make the picture</button>`:""}`;
  $$("[data-v]",d).forEach(b=>b.onclick=()=>{const n=+b.dataset.v;x.vote=x.vote===n?0:n;$$("[data-v]",d).forEach(o=>o.setAttribute("aria-pressed",+o.dataset.v===x.vote));optSave(O);bar();});
  const a=$("[data-a]",d);if(a)a.onclick=()=>a.dataset.a==="use"?use(x):shoot(x,O.quality==="full");
  const w=$(".w",d);if(w)w.onclick=()=>w.setAttribute("aria-expanded",String(w.getAttribute("aria-expanded")!=="true"));
  if(x.job)LAB.lives.set(x,live($(".fb",d),"Waiting for its turn",x.job));return d;}
 function draw(){LAB.still();grid.replaceChildren(...shown().map(tile));bar();}
 LAB.draw=x=>{if(!grid.isConnected)return;const i=shown().indexOf(x),l=LAB.lives.get(x);if(l){l.stop();LAB.lives.delete(x);}if(i>=0&&grid.children[i])grid.children[i].replaceWith(tile(x));bar();
  if(viewing===null&&O.pop.length&&O.pop.every(p=>src(p)||p.err)&&!busy)stat("");};
 $("#op_hist").onclick=e=>{const b=e.target.closest("[data-h]");if(!b)return;viewing=b.dataset.h==="now"?null:+b.dataset.h;stat("");draw();};
 $("#op_cont").onclick=()=>{const h=O.history[viewing],was={history:O.history,gen:O.gen,pop:O.pop};O.history=O.history.slice(0,viewing);O.gen=h.gen;O.pop=h.pop.map(x=>({...x}));viewing=null;O.pop.forEach(LAB.wait);optSave(O);draw();
  UI.toast(`Going on from round ${O.gen}. The later ones left this page.`,{action:"Undo",ms:9000,run:()=>{Object.assign(O,was);viewing=null;optSave(O);if(grid.isConnected)draw();}});};

 const seedFor=(i)=>O.modes.probe?O.seedBase+i:O.seedBase+O.gen*100+i;
 const labItems=r=>r.prompt_refs?r.prompt_refs.map(id=>({prompt_ref:id})):(r.prompts||[]).map(p=>({prompt:p}));   // hidden prompts: R2 refs
 const during=async(t,f)=>{busy=true;stat(t);bar();try{const note=await f();busy=false;stat(note||"");draw();if(!UI.wide.matches)$("#ol_idea").open=false;await shootAll();}catch(e){busy=false;stat("Nothing changed: "+e.message,true);bar();}};
 sb.onclick=async()=>{sync();if(!O.describe.trim()&&!OMTPriv.ref($("#op_desc"))){$("#ol_idea").open=true;stat("Write what you want first.",true);return $("#op_desc").focus();}
  if(O.pop.length&&!await UI.ask({title:"Start again?",text:"The rounds leave this page. Their pictures stay in the Library.",yes:"Start again"}))return;
  during("Writing the prompts…",async()=>{const r=await post("/api/evolve/seed",{...OMTPriv.field($("#op_desc"),"describe"),...OMTPriv.field($("#op_avoid"),"avoid"),...OMTPriv.field($("#op_style"),"style"),n:O.n,guidance:(md0().guidance||null)});
   if(!r.ok)throw new Error(r.error);O.history=[];O.gen=1;viewing=null;O.pop=labItems(r).map((x,i)=>({...x,vote:0,seed:seedFor(i)}));optSave(O);});};
 $("#op_evolve").onclick=()=>{sync();if(votes()<1||busy)return;
  const liked=O.pop.filter(x=>x.vote===1),disliked=O.pop.filter(x=>x.vote===-1);
  const keep=O.modes.rolling?liked:[],want=Math.max(1,O.n-keep.length);
  const vote=x=>x.prompt_ref?{prompt_ref:x.prompt_ref}:x.prompt;   // votes on held prompts go back as references
  during(O.modes.vision?"The writer is looking at your picks…":"Writing the next round…",async()=>{
   const body={...labBox("#op_desc","describe",O.describe),liked:liked.map(vote),disliked:disliked.map(vote),...labBox("#op_style","style",O.style),n:want,guidance:(md0().guidance||null),probe:!!O.modes.probe};
   if(O.modes.vision){body.liked_images=liked.map(src).filter(s=>s.startsWith("/out/"));body.disliked_images=disliked.map(src).filter(s=>s.startsWith("/out/"));}
   const r=await post("/api/evolve/next",body);if(!r.ok)throw new Error(r.error);
   O.history.push({gen:O.gen,pop:O.pop});O.gen++;   // the same items, so a picture still on its way lands in its own round
   const fresh=labItems(r).map((x,i)=>({...x,vote:0,changed:(r.changed||[])[i]||""}));
   O.pop=keep.map(x=>({...x,vote:0,kept:true,changed:""})).concat(fresh).map((x,i)=>({...x,seed:x.kept?x.seed:seedFor(i)}));O.pop.forEach(LAB.wait);optSave(O);scrollTo(0,0);
   return O.modes.vision&&r.vision===false?"The big writer was busy, so this round went by the words only.":"";});};
 $("#op_export").onclick=()=>{const data={describe:O.describe,avoid:O.avoid,style:O.style,generation:O.gen,modes:O.modes,
   current:O.pop.map(x=>({prompt:(OMTPriv.unlocked||!OMTPriv.hiding)?x.prompt:undefined,prompt_ref:x.prompt_ref,vote:x.vote,file:x.file,changed:x.changed,kept:!!x.kept})),
   history:O.history.map(h=>({gen:h.gen,pop:h.pop.map(x=>({prompt:(OMTPriv.unlocked||!OMTPriv.hiding)?x.prompt:undefined,prompt_ref:x.prompt_ref,vote:x.vote,file:x.file}))}))};
  const b=new Blob([JSON.stringify(data,null,2)],{type:"application/json"}),a=document.createElement("a");a.href=URL.createObjectURL(b);a.download="prompt-lab.json";a.click();};
 all().forEach(LAB.wait);draw();};
addEventListener("omt:priv",()=>{if(document.body.dataset.page==="optimize")render.optimize();});

// ---- Captions: label the training pictures in the caption-terms vocabulary, review them, build the set, train ----
/* captions */
const capMissing=(it,fields)=>fields.filter(f=>!(it.labels||{})[f.name]).map(f=>f.name);
const capGone=(was,now,tapped)=>Object.keys(was||{}).filter(n=>n!==tapped&&was[n]&&!(now||{})[n]);   // tied to the label you tapped, and empty now
const capState=(it,fields)=>{const m=capMissing(it,fields);return m.length===fields.length?["none","No labels yet"]:m.length?["look","Missing: "+m.join(", ")]:it.reviewed?["ok","Reviewed"]:["draft","Not reviewed"];};
// the next picture to review after this one, from the top again at the end (null: none left)
const capNext=(items,at)=>{const n=items.length,i=items.findIndex(x=>x.file===at);for(let k=1;k<=n;k++){const x=items[(i+k)%n];if(!x.reviewed&&x.file!==at)return x.file;}return null;};
/* end captions */
let _capTimer=null;
render.captions=async()=>{const v=$("#view-captions"),{esc,ic,plural}=UI,row=(id,name,note)=>UI.optRow({attr:`id="${id}"`,name,note});
 clearInterval(_capTimer);v.innerHTML=`<p class="sub">Loading the pictures…</p>`;let D=null,shown=60;
 const ask=async()=>{const r=await fetch("/api/captions",{cache:"no-store"});if(!r.ok)throw new Error();const j=await r.json();if(!j.items||!j.terms)throw new Error();return j;};
 try{D=await ask();}catch(e){v.innerHTML=`<p class="none">The training pictures could not be loaded. They are kept on the box, so it has to be on.</p><div class="btns mid"><button type="button" class="chip" data-again>Try again</button></div>`;$("[data-again]",v).onclick=()=>render.captions();return;}
 const fields=()=>D.terms.fields,min=()=>D.terms.min_per_term||10,left=()=>D.items.filter(i=>!i.reviewed).length;
 v.innerHTML=`<p class="sub">Every training picture gets the trigger word and then one term for each field. The writer drafts them and you check them.</p>
  <div class="btns"><button type="button" class="big" id="cp_next"></button></div><p class="sub" id="cp_prog" role="status"></p>
  <details class="fold"><summary>Draft, build and train</summary><div id="cp_tools">
   ${UI.optRow({attr:'id="cp_auto"',name:"Draft the missing labels",note:"The writer looks at every picture that has none"})}
   ${UI.optRow({attr:'id="cp_redo"',name:"Draft again",note:"Every picture you have not reviewed. Reviewed ones stay as they are"})}
   ${UI.optRow({attr:'id="cp_off"',name:"Fix them while the box is off",note:"Downloads one page with every picture and its labels"})}
   ${UI.optRow({attr:'id="cp_load"',name:"Load a labels file",note:"my-labels.json, from that page"})}
   ${UI.optRow({attr:'id="cp_build"',name:"Build the v4 training set",note:"When every picture has all its labels"})}
   ${UI.optRow({attr:'id="cp_train"',name:"Train v4",note:"3000 steps, about 1 to 1.5 hours on the card"})}
   <input type="file" id="cp_file" accept=".json,application/json" hidden></div></details>
  <details class="fold"><summary>Term counts <span class="sub" id="cp_balhint"></span></summary><div id="cp_bal"></div></details>
  <div class="flds cp-f">${field("Show",`<select id="cp_show"><option value="all">All</option><option value="unrev">Not reviewed</option><option value="missing">Missing a label</option><option value="rev">Reviewed</option></select>`)}
   ${field("Field",`<select id="cp_f"><option value="">Any</option>${fields().map(fd=>`<option>${esc(fd.name)}</option>`).join("")}</select>`)}${field("Term",`<select id="cp_t"><option value="">Any</option></select>`)}</div>
  <p class="sub" id="cp_count"></p><div class="cp-g" id="cp_grid"></div><div id="cp_more"></div>`;
 const prog=t=>{$("#cp_prog").textContent=t;};
 const list=()=>{const f=$("#cp_f").value,t=$("#cp_t").value,sh=$("#cp_show").value;
  return D.items.filter(it=>(!f||!t||(it.labels||{})[f]===t)&&(sh==="all"||(sh==="unrev"&&!it.reviewed)||(sh==="rev"&&it.reviewed)||(sh==="missing"&&capMissing(it,fields()).length)));};
 const drawBal=()=>{let few=0;$("#cp_bal").innerHTML=fields().map(fd=>`<h3>${esc(fd.name)}</h3><div class="chips wrap">${fd.terms.map(t=>{const n=(D.counts[fd.name]||{})[t]||0;if(n<min())few++;
   return`<button type="button" class="chip${n<min()?" few":""}" data-bf="${esc(fd.name)}" data-bt="${esc(t)}">${esc(t)} <i>${n}</i></button>`;}).join("")}</div>`).join("");
  $("#cp_balhint").textContent=few?`${few} with fewer than ${min()} pictures`:"";};
 $("#cp_bal").onclick=e=>{const a=e.target.closest("[data-bf]");if(!a)return;$("#cp_f").value=a.dataset.bf;fillTerms();$("#cp_t").value=a.dataset.bt;$("#cp_show").value="all";shown=60;drawGrid();$("#cp_count").scrollIntoView({block:"center"});};
 const fillTerms=()=>{const fd=fields().find(x=>x.name===$("#cp_f").value);$("#cp_t").innerHTML=`<option value="">Any</option>`+(fd?fd.terms.map(t=>`<option>${esc(t)}</option>`).join(""):"");$("#cp_t").disabled=!fd;};
 const drawTop=()=>{const n=left();$("#cp_next").textContent=n?`Review ${plural(n,"picture")}`:"Look through them";};
 const drawGrid=()=>{const L=list(),miss=D.items.filter(i=>capMissing(i,fields()).length).length;drawTop();
  $("#cp_count").textContent=`${plural(L.length,"picture")}. ${D.items.length-left()} of ${D.items.length} reviewed${miss?`, ${miss} missing a label`:""}.`;
  $("#cp_grid").innerHTML=L.slice(0,shown).map(it=>{const[k,t]=capState(it,fields());return`<button type="button" data-f="${esc(it.file)}" aria-label="Picture ${D.items.indexOf(it)+1}: ${esc(t)}"><img src="/api/capimg/${encodeURIComponent(it.file)}" alt="" loading="lazy"><i class="${k}"></i></button>`;}).join("");
  $("#cp_more").innerHTML=L.length>shown?`<button type="button" class="chip" id="cp_mo">Show more, ${L.length-shown} left</button>`:"";
  const mo=$("#cp_mo");if(mo)mo.onclick=()=>{shown+=60;drawGrid();};};
 $("#cp_grid").onclick=e=>{const b=e.target.closest("[data-f]");if(b)openOne(b.dataset.f);};
 // one picture and its terms: a tap on a term saves it; "Reviewed" goes on to the next one that is not
 function openOne(file){let it=D.items.find(x=>x.file===file);if(!it)return;let busy=false;
  const d=UI.sheet({title:"Picture",cls:"tall cp-one",body:"",after:()=>{if($("#cp_grid")){drawGrid();load(true);}}}),bd=$(".bd",d),foot=document.createElement("footer");$(".sh",d).append(foot);
  const draw=top=>{const i=D.items.indexOf(it),[k,t]=capState(it,fields()),y=bd.scrollTop;$("h2",d).textContent=`${i+1} of ${D.items.length}`;
   bd.innerHTML=`<button type="button" class="cp-pic" aria-label="Open the picture"><img src="/api/capimg/${encodeURIComponent(it.file)}?full=1" alt=""></button><div class="cp-t"><p class="sub ${k}">${esc(t)}${it.reviewed||!it.auto?"":". Drafted by the writer"}</p><p class="cp-w">${esc(it.caption||"")}</p>
    ${fields().map(fd=>`<h3>${esc(fd.name)}</h3><div class="chips wrap" role="group" aria-label="${esc(fd.name)}">${fd.terms.map(x=>`<button type="button" class="chip" data-fd="${esc(fd.name)}" data-t="${esc(x)}" aria-pressed="${(it.labels||{})[fd.name]===x}">${esc(x)}</button>`).join("")}</div>`).join("")}
    ${(D.terms.extras||[]).length?`<h3>Extras</h3><div class="chips wrap" role="group" aria-label="Extras">${D.terms.extras.map(x=>`<button type="button" class="chip" data-ex="${esc(x)}" aria-pressed="${(it.extras||[]).includes(x)}">${esc(x)}</button>`).join("")}</div>`:""}<p class="sub cp-n">${esc(it.file)}</p></div>`;
   foot.innerHTML=`<button type="button" class="chip" data-go="-1" aria-label="The one before">${ic("back")}</button><button type="button" class="chip" data-go="1" aria-label="The next one">${ic("go")}</button><button type="button" class="chip" data-rv="${it.reviewed?0:1}">${it.reviewed?"Not reviewed after all":"Reviewed, next"}</button>`;bd.scrollTop=top?0:y;};
  const keep=async(lab,ex,rv)=>{busy=true;try{const r=await post("/api/captions/item",{file:it.file,labels:lab,extras:ex,reviewed:rv});if(!r.ok)throw new Error(r.error||"refused");Object.assign(it,{labels:r.labels,extras:r.extras,caption:r.caption,reviewed:rv});return true;}
   catch(e){UI.toast("Not saved: "+(e instanceof TypeError?"can\u2019t reach the server.":e.message));return false;}finally{busy=false;}};
  d.addEventListener("click",async e=>{const b=e.target.closest("button");if(!b||busy)return;
   if(b.matches(".cp-pic"))return UI.peek(`/api/capimg/${encodeURIComponent(it.file)}?full=1`);
   if(b.dataset.fd){const old=it.labels,was=(old||{})[b.dataset.fd],sel=`[data-fd="${CSS.escape(b.dataset.fd)}"][data-t="${CSS.escape(b.dataset.t)}"]`;await keep({...(it.labels||{}),[b.dataset.fd]:was===b.dataset.t?null:b.dataset.t},it.extras||[],!!it.reviewed);draw();
    const g=capGone(old,it.labels,b.dataset.fd);if(g.length)UI.toast(`Choose ${g.join(" and ")} again. It was tied to the label you changed.`);const n=$(sel,bd);if(n)n.focus({preventScroll:true});
    const to=g.length&&$(`[data-fd="${CSS.escape(g[0])}"]`,bd);if(to)to.scrollIntoView({block:"center"});return;}
   if(b.dataset.ex){const has=(it.extras||[]).includes(b.dataset.ex);await keep(it.labels||{},has?it.extras.filter(x=>x!==b.dataset.ex):(it.extras||[]).concat(b.dataset.ex),!!it.reviewed);draw();const n=$(`[data-ex="${CSS.escape(b.dataset.ex)}"]`,bd);if(n)n.focus({preventScroll:true});return;}
   if(b.dataset.go){const L=D.items;it=L[(L.indexOf(it)+ +b.dataset.go+L.length)%L.length];return draw(true);}
   if(b.dataset.rv){const yes=b.dataset.rv==="1",m=yes?capMissing(it,fields()):[];
    if(m.length&&!await UI.ask({title:`${m.length===1?"One label is":`${m.length} labels are`} still empty`,text:`Missing: ${m.join(", ")}. The training set needs every label.`,yes:"Mark it reviewed anyway"}))return;
    if(!await keep(it.labels||{},it.extras||[],yes))return;if(!yes)return draw();
    const n=capNext(D.items,it.file);if(!n){d.close();return UI.toast("Every picture is reviewed.");}it=D.items.find(x=>x.file===n);draw(true);const f=$("[data-rv]",foot);if(f)f.focus();}});
  d.addEventListener("keydown",e=>{const k={ArrowLeft:"-1",ArrowRight:"1"}[e.key];if(k&&!busy){e.preventDefault();$(`[data-go="${k}"]`,foot).click();}});
  draw(true);}
 $("#cp_next").onclick=()=>{const n=capNext(D.items,null);openOne(n||D.items[0]&&D.items[0].file);};
 const drawProg=()=>{const p=D.progress||{},t=D.training||{};
  prog([p.running?`Drafting labels: ${p.done} of ${p.total}${p.errors?`, ${p.errors} failed`:""}.`:"",
   t.running?`Training v4: step ${t.step||0}${t.total?` of ${t.total}`:""}.`:t.exit?t.exit[0]==="0"?"The last v4 training finished.":"The last v4 training failed. Its log is ref_lora_v4_train.log.":"",
   t.checkpoints&&t.checkpoints.length?`Saved versions: ${t.checkpoints.join(", ")}.`:"",D.built?"The v4 training set is built.":""].filter(Boolean).join(" "));};
 const load=async keepGrid=>{try{D=await ask();}catch(e){return;}if(!$("#cp_bal"))return;drawBal();drawProg();if(keepGrid)drawTop();else drawGrid();};
 $("#cp_f").onchange=()=>{fillTerms();shown=60;drawGrid();};$("#cp_t").onchange=$("#cp_show").onchange=()=>{shown=60;drawGrid();};
 const start=async only=>{const r=await post("/api/captions/auto",{only_missing:only});prog(r.ok?`${plural(r.queued,"picture")} in line for the writer.`:r.error);if(r.ok)load(true);};
 $("#cp_off").onclick=()=>{prog("Building the page. The download starts in about half a minute.");location.href="/api/captions/offline";};
 $("#cp_load").onclick=()=>$("#cp_file").click();   // my-labels.json from the offline caption page (scripts/caption_page.py)
 $("#cp_file").onchange=async e=>{const file=e.target.files[0];e.target.value="";if(!file)return;let d;try{d=JSON.parse(await file.text());}catch(x){return prog("That file is not a labels file.");}
  const known=new Set(D.items.map(i=>i.file)),todo=Object.entries(d||{}).filter(([f,x])=>known.has(f)&&x&&x.labels);
  if(!todo.length)return prog("That file has no labels for these pictures.");
  if(!await UI.ask({title:`Replace the labels of ${plural(todo.length,"picture")}?`,text:"The labels in the file take their place.",yes:"Replace them"}))return;let n=0;
  for(const[f,x]of todo){try{const r=await post("/api/captions/item",{file:f,labels:x.labels,extras:x.extras||[],reviewed:!!x.reviewed});if(r.ok)n++;}catch(_){}prog(`Loading the labels: ${n} of ${todo.length}`);}
  await load(false);prog(`Loaded the labels of ${n} of ${plural(todo.length,"picture")}.`);};
 $("#cp_auto").onclick=()=>start(true);
 $("#cp_redo").onclick=async()=>{if(await UI.ask({title:"Draft the labels again?",text:"The writer does every picture you have not marked reviewed. Your reviewed ones stay as they are.",yes:"Draft them"}))start(false);};
 $("#cp_build").onclick=async()=>{const r=await post("/api/captions/build",{});
  UI.sheet(r.ok?{title:"The training set is built",body:`<dl class="facts">${Object.entries(r.per_state||{}).map(([k,n])=>`<dt>${esc(k)}</dt><dd>${plural(n,"picture")}</dd>`).join("")}<dt>Config</dt><dd>${esc(r.config)}</dd></dl><h3>One of the captions</h3><p class="sub">${esc(r.sample_caption)}</p>`}
   :{title:"Not built",body:`<p>${esc(r.error)}.</p>${(r.problems||[]).slice(0,10).map(f=>`<p class="sub">${esc(f)}</p>`).join("")}`});if(r.ok)load(true);};
 $("#cp_train").onclick=async()=>{if(!await UI.ask({title:"Train v4 now?",text:"3000 steps take about 1 to 1.5 hours on the card, about $1.40 to $2 at $1.40 an hour. Pictures and clips wait until it is done. You can stop it in Activity.",yes:"Train it"}))return;
  const r=await post("/api/captions/train",{});if(r.ok)await load(true);prog(r.ok?"Training started. You can follow it here and in Activity.":r.error);};
 fillTerms();drawBal();drawProg();drawGrid();
 _capTimer=setInterval(async()=>{if(!v.classList.contains("on")){clearInterval(_capTimer);return;}
  if((D.progress||{}).running||(D.training||{}).running){const before=(D.progress||{}).done;await load(true);if((D.progress||{}).done!==before&&!document.querySelector("dialog.cp-one"))drawGrid();}},4000);};

// ---- Activity: what is being made, what waits, the box, what finished and the log. The server keeps the list, so all of it is
// still there after a lost connection. activity.js asks once for the whole page ("omt:jobs"); only what changed is drawn again. ----
/* activity */
// what a job is called: [while it runs, afterwards]
const JOB_WORDS={image:["Making a picture","Picture"],video:["Making a clip","Clip"],audio:["Adding sound","Sound"],extend:["Extending a picture","Extended picture"],movie:["Joining the clips","Movie"],film:["Making the film","Film"],
 fester:["Making a Fester picture","Fester picture"],recursify:["Making a Recursify picture","Recursify picture"],meld:["Melding the pictures","Meld"],"meld-write":["Writing the meld","Meld words"],frank:["Building a Frankenstein","Frankenstein"],
 stir:["Stirring the pictures","Stir"],fable:["Writing a story","Story"],"fable-make":["Making a story picture","Story picture"],order:["Putting the pieces in order","Order"],direct:["Writing the beats","Film beats"],evolve:["Writing new prompts","New prompts"],
 rewrite:["Improving your words","Better words"],write:["Writing a prompt","Prompt"],describe:["Describing pictures","Description"],caption:["Labelling training pictures","Captions"],train:["Training the LoRA","Training"]};
const jobWords=j=>{const k=String(j.kind||"job"),t=k.replace(/-/g," "),part=/^film-\w+\./.test(String(j.id));if(k==="film"&&/^Cast lock/.test(j.phase||""))return["Locking the cast","Cast lock"];
 return part&&k==="image"?["Making a still for the film","Film still"]:part&&k==="video"?["Making a clip for the film","Film clip"]:JOB_WORDS[k]||["Working: "+t,t[0].toUpperCase()+t.slice(1)];};
const jobDoing=j=>{const p=String(j.phase||"");if(/^queued/.test(p))return/film run/.test(p)?"Waiting for the film ahead of it":"Waiting for the card";
 if(p==="denoising")return j.total?`Step ${j.step||0} of ${j.total}`:"Starting";if(p==="decoding")return`Finishing the ${/video|film/.test(j.kind||"")?"clip":"picture"}`;
 const t=/^loading/.test(p)?"Loading the model":p==="done"?"Finishing":p.replace(/^(Film|Cast lock): /,"").replace(/ \((LLM|FastPAN2|MMAudio)\)$/,"");return t?t[0].toUpperCase()+t.slice(1):"Starting";};
const upFor=s=>{const m=Math.floor(s/60),h=Math.floor(m/60),d=Math.floor(h/24);
 return!m?"less than a minute":!h?`${m} min`:!d?`${h} h${m%60?` ${m%60} min`:""}`:`${d} day${d>1?"s":""}${h%24?` ${h%24} h`:""}`;};
const jobModel=m=>{const w=/^writer: (?:.*\/)?([^:]+)/.exec(String(m||""));return w?w[1]:OMTMake.short(m);};
// under a job's name: which model, how large
const jobSize=j=>[j.hidden?"In a hidden stack":jobModel(j.model),j.size?String(j.size).replace("x","\u00a0×\u00a0"):"",j.frames?`${j.frames} pictures`:""].filter(Boolean).join(", ");
// its first words, where prompts may be seen
const jobSaid=j=>(OMTPriv.unlocked||!OMTPriv.hiding)&&!j.hidden&&j.prompt?OMTMake.words({prompt:j.prompt,model:j.model}):"";
const waitingJob=j=>/^queued/i.test(j.phase||""),nth=n=>n+(n%100>10&&n%100<14?"th":["th","st","nd","rd"][n%10]||"th");
// the jobs in line, told apart: id -> [name, what stands under it]. First come, first served, so the list is the line. at: a time in words
const waitRows=(l,at)=>{let n=0;return new Map(l.filter(waitingJob).map(j=>{const said=jobSaid(j),name=jobWords(j)[1],place=/film run/.test(j.phase)?jobDoing(j):++n===1?"Next in line":nth(n)+" in line",what=[said?name:"",jobSize(j)].filter(Boolean).join(", ");
 return[j.id,[said||name,[place,what,said?"":`Handed in ${at(j.started)}`].filter(Boolean).join(". ")]];}));};
const leftSaid=s=>s>0?`${UI.about(s)} left`:"";   // a film's time, as the server works it out
// what the switch for the phone does right now. p: {on, set, to} of /api/jobs
const pingSaid=p=>!p.set?"This box has no phone address yet: it goes into data/ping_url.":!p.on?"Off. Nothing is sent to your phone.":`One line to ${p.to} when a film or a clip is done and you are not looking at OMT. It never says what is in it.`;
// the switch for sleeping. ah: autohib of /api/jobs. until: the time it is kept awake until, "" for not
const sleepSaid=(ah,until)=>!ah.ready?"It can\u2019t: the small service on the box that turns it off isn\u2019t running. Turn the box off yourself when you are done.":!ah.enabled?"Off. The box stays on, and costs money, until you turn it off."
 :`After ${ah.minutes} minutes without a tap or a render. `+(ah.busy?"Something is being made, so the clock stands still.":until?`Kept awake until ${until}.`:ah.used?`Still in use: ${ah.used}.`:ah.idle_s<60?"In use right now.":`Idle for ${upFor(ah.idle_s)}, asleep in ${upFor(ah.sleeps_in_s)}.`);
const realError=e=>e.level==="error"&&!/ CANCELLED after /.test(String(e.msg));   // a cancel is written down as an error, but nothing went wrong
/* end activity */
const _so=window._sentOpen||(window._sentOpen=new Set());   // the open "What was sent" folds, by job
const sentHtml=j=>{if(!(OMTPriv.unlocked||!OMTPriv.hiding))return"";const esc=UI.esc,s=j.sent;if(!s)return"";const neg=s.negative==null?"(none sent)":String(s.negative).trim()?esc(s.negative):"(blank)";
 const set=[s.size,s.frames?s.frames+" frames"+(s.fps?" @ "+s.fps+" fps":""):"",s.steps!=null?s.steps+" steps":"",s.guidance!=null?"guidance "+s.guidance:"",s.seed!=null?"seed "+s.seed:"",s.strength!=null?"strength "+s.strength:""].filter(Boolean).join(", ");
 const pics=[s.start_image?"start picture":"",s.refs?s.refs+" reference picture"+(s.refs>1?"s":"")+(s.ref_mode?" ("+s.ref_mode+")":""):"",s.end_frame?"end frame":""].filter(Boolean).join(", ");
 const L=[["Model",esc(s.model||"")]];if(s.loras&&s.loras.length)L.push(["LoRAs",esc(s.loras.join(", "))]);L.push(["Settings",esc(set)]);if(pics)L.push(["Pictures",esc(pics)]);
 L.push(["Prompt",(OMTPriv.unlocked||!OMTPriv.hiding)?esc(s.prompt||""):""],["Negative",neg],["Switches that changed it",s.switches&&s.switches.length?esc(s.switches.join("; ")):"none"]);if(s.notes&&s.notes.length)L.push(["Notes",esc(s.notes.join("; "))]);
 return`<details class="fold sent" data-sid="${esc(j.id)}"${_so.has(j.id)?" open":""}><summary>Exactly what was sent</summary><div>${L.map(([k,v])=>`<b>${k}:</b> ${v}`).join("\n")}</div></details>`;};
const wireSent=sel=>$$(sel+" details[data-sid]").forEach(d=>d.ontoggle=()=>d.open?_so.add(d.dataset.sid):_so.delete(d.dataset.sid));
window.sentHtml=sentHtml;window.wireSent=wireSent;   // the show (show.js, unlocked only) shows the same panel

const ACT={on:null,off:null,evs:[],since:0,ok:0,all:false,logs:false,open:new Set()};
render.running=()=>{const v=$("#view-running"),{esc,ic,ring,clock,plural}=UI;
 v.innerHTML=`<div class="two"><div><div id="rn_now"></div><h2>The box</h2><div class="box"><p class="power" id="rn_srv">Asking the box…</p><div class="meter" id="rn_mem" hidden><span>Picture memory</span><i></i><b></b></div><p class="sub" id="rn_sys"></p>
   <label class="sw"><span>Sleep by itself<small id="ah_txt"></small></span><input type="checkbox" id="ah_on" disabled></label>
   <label class="sw"><span>Ping my phone<small id="pg_txt"></small></span><input type="checkbox" id="pg_on" disabled></label>
   <div class="btns"><button type="button" class="chip" id="pg_test" hidden>Send a test ping</button><button type="button" class="chip" id="ah_keep">Stay awake 1 hour</button><button type="button" class="chip" data-sheet="bx">Box tools</button></div></div></div>
  <div><h2>Finished</h2><div id="rn_recent"></div><h2>Log</h2><label class="sw"><span>Only errors and warnings</span><input type="checkbox" id="rn_err" checked></label><div id="rn_log"></div></div></div>`;
 const put=(e,h)=>{if(!e||e._h===h)return false;e._h=h;e.innerHTML=h;return true;},tm=t=>t?new Date(t*1000).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"}):"";
 const long=x=>x<90?plural(Math.max(1,Math.round(x)),"second"):upFor(x),see=()=>OMTPriv.unlocked||!OMTPriv.hiding,small=f=>`/api/thumb/${encodeURIComponent(f)}`;
 // ---- being made, and waiting ----
 const card=j=>waitingJob(j)?`<div class="now wait"><span class="w"><b data-cut></b><small></small></span><button type="button" class="txt" data-cancel="${esc(j.id)}">Remove</button></div>`
  :`<div class="now"><button type="button" class="pic" data-open="${esc(j.id)}" aria-label="Watch it being made" disabled><span class="pv"></span><span class="g"></span></button><span class="w"><b></b><small></small><small class="do"></small></span>${QUIET.test(j.kind)?"":`<button type="button" class="txt" data-cancel="${esc(j.id)}">Cancel</button>`}<div class="more"></div></div>`;
 const drawNow=d=>{const steps=d.running.filter(j=>/^film-\w+\./.test(j.id)),l=d.running.filter(j=>!steps.includes(j)||!d.running.some(u=>j.id.startsWith(u.id+"."))).sort((a,b)=>waitingJob(a)-waitingJob(b)),box=$("#rn_now");
  const key=l.map(j=>j.id+waitingJob(j)).join();if(box._k!==key){box._k=key;box.innerHTML=l.map(card).join("")||`<div class="now idle"><p>Nothing is being made.</p><a class="chip" href="#/">Make something</a></div>`;}
  const wait=waitRows(l,tm);
  l.forEach((j,i)=>{const c=box.children[i],[name]=jobWords(j),on=steps.find(x=>x.id.startsWith(j.id+".")&&!waitingJob(x))||j,film=j.kind==="film",w=wait.get(j.id);put($(".w b",c),esc(w?w[0]:name));
   if(w)return put($(".w small",c),esc(w[1]));
   put($(".w small",c),esc(film?[jobDoing(j),leftSaid(j.left_s)].filter(Boolean).join(", "):jobSize(j)));put($(".do",c),esc(film&&on!==j?`${jobWords(on)[0]}: ${jobDoing(on).toLowerCase()}`:film?"":jobDoing(j)));
   const s=OMTMake.left(on),n=on.total||8;put($(".g",c),ring(Math.min(50,n),on.total?on.step||0:0,9)+(s!=null?`<b>${clock(s)}</b>`:""));if(on.preview)put($(".pv",c),`<img src="${esc(on.preview)}" alt="" data-vw>`);
   const b=$(".pic",c);b.disabled=!(film||on.preview);
   const quiet=d.now-(on.heartbeat||on.started),stuck=(on.phase==="denoising"&&quiet>180)||(on.phase==="loading"&&quiet>900)||(/ComfyUI/.test(on.phase||"")&&quiet>240)||(on.phase==="decoding"&&quiet>600);
   if(put($(".more",c),(stuck?`<p class="sub bad">Nothing has moved for ${Math.floor(quiet/60)} minutes. It may be stuck: the log shows the last thing it did.</p>`:"")
     +(j.prompt&&(OMTPriv.unlocked||!OMTPriv.hiding)?`<p class="sub">${esc(j.prompt.slice(0,180))}</p>`:"")+sentHtml(j)))wireSent("#rn_now");});};
 $("#rn_now").onclick=async e=>{const c=e.target.closest("[data-cancel]"),o=e.target.closest("[data-open]");
  if(c){c.disabled=true;c.textContent="Stopping…";let r;try{r=await post("/api/jobs/"+encodeURIComponent(c.dataset.cancel)+"/cancel",{});}catch(x){r={ok:false,error:"can\u2019t reach the server"};}if(!r.ok){c.disabled=false;c.textContent="Cancel";tell(OMTMake.stopLine([r]));}return;}
  if(!o)return;const m=/^film-(\w+)/.exec(o.dataset.open);if(m&&window.OMTShow)return OMTShow.open({mode:"film",runId:m[1]});const im=$("img",o);if(im)UI.peek(im.src);};
 // ---- the box ----
 const drawBox=d=>{const y=d.sys||{},g=y.gpu,ah=d.autohib||{},on=$("#ah_on");put($("#rn_srv"),`<b>On</b> for ${upFor(y.up??d.now-d.boot)}`);
  $("#rn_mem").hidden=!g;if(g){const u=g.mem_used/1024,t=g.mem_total/1024;$("#rn_mem i").style.setProperty("--p",Math.min(100,100*u/Math.max(t,1)).toFixed(0)+"%");put($("#rn_mem b"),`${Math.round(u)} of ${Math.round(t)} GB`);}
  put($("#rn_sys"),[y.writer_up===false?"The AI writer is off: Improve, Describe and writing beats won\u2019t work.":"",y.comfy_up===false?"ComfyUI is off: most clip models won\u2019t work.":""].filter(Boolean).join(" "));
  if(!on._busy){on.checked=!!(ah.enabled&&ah.ready);on.disabled=!ah.ready;}$("#ah_keep").hidden=!ah.enabled||!ah.ready;
  put($("#ah_txt"),esc(sleepSaid(ah,ah.keep_until*1000>Date.now()?tm(ah.keep_until):"")));
  const p=d.ping||{},pg=$("#pg_on");if(!pg._busy){pg.checked=!!(p.on&&p.set);pg.disabled=!p.set;}$("#pg_test").hidden=!p.on||!p.set;put($("#pg_txt"),esc(pingSaid(p)));};
 $("#pg_on").onchange=async e=>{const t=e.target,want=t.checked;t._busy=true;let r;try{r=await post("/api/ping",{on:want});}catch(x){r=null;}t._busy=false;if(!r||r.ok===false){t.checked=!want;tell("Not saved: can\u2019t reach the server");}omtJobsKick(0);};
 $("#pg_test").onclick=async e=>{const b=e.currentTarget;b.disabled=true;let r;try{r=await post("/api/ping",{test:true});}catch(x){r=null;}b.disabled=false;if(r&&r.ok)UI.toast("Sent. It should be on your phone now.");else tell("It did not get out: "+(r&&r.error||"can\u2019t reach the server"));};
 $("#ah_on").onchange=async e=>{const t=e.target,want=t.checked;t._busy=true;let r;try{r=await post("/api/autohib",{enabled:want});}catch(x){r=null;}t._busy=false;if(!r||r.ok===false){t.checked=!want;tell("Not saved: "+(r&&r.error||"can\u2019t reach the server"));}omtJobsKick(0);};
 $("#ah_keep").onclick=async()=>{try{await post("/api/autohib",{keep_minutes:60});UI.toast("It stays awake for an hour.");}catch(x){tell("Can\u2019t reach the server.");}omtJobsKick(0);};
 // ---- finished ----
 const SOME=10,bad=j=>j.status!=="done",ENDED={error:"Failed",interrupted:"Cut off by a restart",cancelled:"Cancelled"};
 const drawDone=d=>{const l=d.recent,shown=ACT.all?l:l.slice(0,SOME),box=$("#rn_recent");
  const h=shown.map(j=>{const it=j.file&&state.library.find(i=>i.file===j.file),look=it&&(it.faults||[]).length&&!it.mark,name=jobWords(j)[1],took=j.finished?long(j.finished-(j.began||j.started)):"";
    const words=jobSaid(j);
    return`<div class="did${bad(j)?" bad":""}">${j.file?`<button type="button" class="pic" data-file="${esc(j.file)}" aria-label="Open this ${esc(name.toLowerCase())}"><img src="${small(j.file)}" alt="" loading="lazy"></button>`:`<span class="pic">${ic(j.status==="error"?"flag":bad(j)?"x":"ok")}</span>`}
     <details data-fin="${esc(j.id)}"${ACT.open.has(j.id)?" open":""}><summary><span><b data-cut>${esc(words||name)}</b><small>${esc([ENDED[j.status]||"",words?name:"",j.hidden?"":jobModel(j.model)].filter(Boolean).join(", "))}</small></span>${look?`<i class="why">${ic("flag")}<span class="sr">Needs a look</span></i>`:""}</summary>
      <p class="sub">${esc([`${UI.day(j.started*1000)}, ${tm(j.started)}`,took?`took ${took}`:"",jobSize(j),j.seed!=null?`seed ${j.seed}${j.seed_asked!=null?` (you asked for ${j.seed_asked})`:""}`:""].filter(Boolean).join(". "))}</p>${j.error?`<p class="sub bad">${esc(UI.plain(j.error).slice(0,400))}</p>`:""}${sentHtml(j)}</details></div>`;}).join("")
   +(l.length>SOME?`<button type="button" class="chip" data-all>${ACT.all?"Show fewer":`Show all ${l.length}`}</button>`:"");
  if(put(box,h||`<p class="sub">Nothing yet.</p>`)){wireSent("#rn_recent");$$("details[data-fin]",box).forEach(e=>e.addEventListener("toggle",x=>{if(x.target===e)e.open?ACT.open.add(e.dataset.fin):ACT.open.delete(e.dataset.fin);}));}};
 $("#rn_recent").onclick=e=>{const f=e.target.closest("[data-file]");if(e.target.closest("[data-all]")){ACT.all=!ACT.all;if(window.omtJobs)drawDone(omtJobs);}
  else if(f){const l=((window.omtJobs||{}).recent||[]).filter(j=>j.file).map(j=>state.library.find(i=>i.file===j.file)||{src:"/out/"+j.file,file:j.file,id:"s:"+j.file});openViewer(l,Math.max(0,l.findIndex(x=>x.file===f.dataset.file)),{from:$("img",f)});}};
 // ---- the log, newest first ----
 const drawLog=()=>{const only=$("#rn_err").checked,l=ACT.evs.filter(e=>!only||e.level!=="info").reverse(),n=ACT.logs?300:30;
  put($("#rn_log"),l.slice(0,n).map(e=>`<p${realError(e)?' class="bad"':""}><time>${tm(e.t)}</time><span>${esc(e.msg)}</span></p>`).join("")+(l.length>30?`<button type="button" class="chip" data-logs>${ACT.logs?"Show fewer":"Show older"}</button>`:"")||`<p class="sub">${only?"No errors or warnings.":"Nothing yet."}</p>`);};
 $("#rn_err").onchange=drawLog;$("#rn_log").onclick=e=>{if(e.target.closest("[data-logs]")){ACT.logs=!ACT.logs;drawLog();}};
 const off=()=>{removeEventListener("omt:jobs",ACT.on);removeEventListener("omt:jobs-error",ACT.off);ACT.on=ACT.off=null;};
 const draw=async d=>{if(!v.classList.contains("on"))return off();ACT.ok=Date.now();v.classList.remove("lost");drawNow(d);drawBox(d);drawDone(d);
  try{const ev=await(await fetch("/api/events?since="+ACT.since,{cache:"no-store"})).json();if(ev.events.length){ACT.evs=ACT.evs.concat(ev.events).slice(-800);ACT.since=ev.events[ev.events.length-1].t;drawLog();}}catch(e){}};
 const lost=()=>{if(!v.classList.contains("on"))return off();v.classList.add("lost");put($("#rn_srv"),`<b>Can\u2019t reach it</b>${ACT.ok?` for ${long((Date.now()-ACT.ok)/1000)}`:""}`);put($("#rn_sys"),"It may be restarting, asleep or off. This page keeps trying.");if(!ACT.ok){$("#rn_now")._k="";$("#rn_now").innerHTML="";}};
 off();ACT.on=e=>draw(e.detail);ACT.off=()=>lost();addEventListener("omt:jobs",ACT.on);addEventListener("omt:jobs-error",ACT.off);
 drawLog();if(window.omtJobs&&omtJobs.sys)draw(omtJobs);OMTMake.timed();if(window.omtJobsKick)omtJobsKick(0);
};
// the Activity tab: the ring turns with the job on the card, the badge counts what waits behind it
const QUIET=/^(direct|write|rewrite|evolve|order|describe|fable|meld-write)$/;   // QUIET: the AI writers, seconds long
addEventListener("omt:jobs",e=>{const run=e.detail.running.filter(j=>!QUIET.test(j.kind));UI.tabs({job:run.find(j=>!waitingJob(j))||null,waiting:run.filter(waitingJob).length});});
addEventListener("omt:jobs-error",()=>UI.tabs({job:null,waiting:0}));

// back after a while: another device may have made, marked, hidden or deleted something
let leftAt=0;document.addEventListener("visibilitychange",()=>{if(document.hidden)leftAt=Date.now();else if(leftAt&&Date.now()-leftAt>10000)refreshLib();});

// ---- boot ----
(async()=>{load();try{state.models=await(await fetch("/api/models",{cache:"no-store"})).json();}catch(e){state.models=[];}
 try{await castMigrate();}catch(e){}
 if(document.readyState==="loading")await new Promise(r=>document.addEventListener("DOMContentLoaded",r,{once:true}));   // Library, More and others are drawn by scripts after this one
 route();refreshLib();})();
