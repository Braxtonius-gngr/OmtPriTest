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
 q.onsuccess=()=>ok(q.result);q.onerror=()=>no(q.error);}));}
async function idbTx(mode,fn){const d=await db();return new Promise((ok,no)=>{const t=d.transaction("lib",mode);
 const r=fn(t.objectStore("lib"));t.oncomplete=()=>ok(r&&r.result);t.onerror=()=>no(t.error);});}
const idbAll=()=>idbTx("readonly",s=>s.getAll());
// generated pictures/clips are indexed on the server (shared library); IndexedDB is only a fallback for offline uploads
const idbPut=it=>(it.kind==="image"||it.kind==="video")&&!it.local?Promise.resolve(null):idbTx("readwrite",s=>s.add({...it,ts:Date.now()}));
const idbDel=id=>idbTx("readwrite",s=>s.delete(id));

// ---- routing ----
// Five places. Every address a page ever had still opens the right one; a place can hold more than one old page (HOLDS).
const PAGE={make:"make",image:"make",video:"make",library:"library",film:"film",activity:"activity",running:"activity",box:"activity",
 more:"more",optimize:"optimize",captions:"captions",settings:"settings"};
const HOLDS={make:["image","video"],activity:["running","box"]},UNDER={optimize:"more",captions:"more",settings:"more"};
function route(){const r=location.hash.replace(/^#\/?/,"")||"make",p=PAGE[r]||"make",holds=HOLDS[p]||[p];
 $$(".page").forEach(x=>x.classList.toggle("on",x.id==="p-"+p));$$(".view").forEach(v=>v.classList.toggle("on",holds.includes(v.id.slice(5))));
 document.body.dataset.page=p;UI.closeAll();UI.tabs({on:UNDER[p]||p});holds.forEach(k=>render[k]());
 if(p==="make"){if(r==="video")OMTMake.mode("clip");OMTMake.visit();}}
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
const seedsFrom=(single,batch)=>{const b=batch.split(",").map(s=>s.trim()).filter(Boolean).map(Number);
 return b.length?b:[single.trim()===""?Math.floor(Math.random()*2**31):+single];};
const post=async(u,b)=>(await fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)})).json();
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

// Live progress: poll /api/progress while a request runs; show "step i/N" + the server's preview image.
function live(busy,label,jid){
 const job=jid||Math.random().toString(36).slice(2),box=document.createElement("div");box.className="live";
 busy?.insertAdjacentElement("afterend",box);
 const t0=Date.now();box.innerHTML='<div class="pv"></div><div class="bar"><i></i></div><div class="lt hint" style="margin-top:3px"></div><a href="#" class="hint cx" style="font-size:12px">✋ cancel</a>';
 box.querySelector(".cx").onclick=async e=>{e.preventDefault();e.target.textContent="cancelling…";try{await post("/api/jobs/"+job+"/cancel",{});}catch(_){}};
 const pv=box.querySelector(".pv"),bi=box.querySelector(".bar i"),lt=box.querySelector(".lt");bi.style.transition="width .25s ease";
 const PH={loading:"loading model…",decoding:"decoding…",done:"finishing…"};
 let lastOk=Date.now(),stopped=false;const tick=async()=>{if(document.hidden){lastOk=Date.now();return;}try{const p=await(await fetch("/api/progress")).json();lastOk=Date.now();if(stopped||p.job!==job)return;
   const pct=p.total?Math.round(100*p.step/p.total):0,el=((Date.now()-t0)/1000).toFixed(1);
   const txt=p.phase==="denoising"?`step ${p.step}/${p.total||"?"} · ${pct}%`:(PH[p.phase]||p.phase);
   if(busy)busy.textContent=`${label} — ${txt} · ${el}s`;
   bi.style.width=(p.phase==="denoising"?pct:(p.phase==="loading"?6:(p.phase==="decoding"?97:0)))+"%";
   lt.textContent=`${txt} · ${el}s · started ${new Date(t0).toLocaleTimeString()}`;
   if(p.phase==="done"&&window.omtJobsKick)omtJobsKick(50);
   if(p.preview&&pv.dataset.src!==p.preview){pv.dataset.src=p.preview;pv.innerHTML=`<img src="${p.preview}">`;}
  }catch(e){const g=Math.round((Date.now()-lastOk)/1000);if(g>=6)lt.textContent=`Lost contact with the server for ${g} s. The job may still be running: see Activity.`;}};
 const iv=setInterval(tick,300);tick();
 return{job,stop(){stopped=true;clearInterval(iv);box.remove();}};}   // stopped: a reply still on its way must not overwrite "done"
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
async function genImage(o,busy,label="working…",show){
 const st=state.settings,body={...o},pfxRef=st.prefixOn&&st.autoPrefixRef&&st.autoPrefixRefFor===st.autoPrefix?st.autoPrefixRef:null;
 // hidden prompts: a prompt (or Auto-prefix) held on the server is joined there (OMTPriv.compose); plain text as before
 const asIs=!!body._final;delete body._final;   // the text was edited in the "Exact prompt" panel: sent as written
 const pfx=st.prefixOn&&!asIs?(pfxRef?{ref:pfxRef}:String(st.autoPrefix||"")):"";
 if(asIs){}
 else if(pfxRef||(o.prompt_ref&&pfx.trim()))Object.assign(body,await OMTPriv.compose([pfx,o.prompt_ref?{ref:o.prompt_ref}:(o.prompt||"")]," "));
 else if(!o.prompt_ref)body.prompt=pfxText()+(o.prompt||"");
 if(st.rulesOn){const c=await post("/api/check",{prompt:body.prompt,prompt_ref:body.prompt_ref||null,required:st.required,banned:st.banned});
  if(!c.ok){tell("Not sent, your rules check: "+(c.issues&&c.issues.length?c.issues.join(", "):c.error||"the prompt does not pass your required and banned words"));return null;}}
 const mini=show!==false&&!!window.OMTShow,jid=window.OMTShow?OMTShow.newJobId("image"):"ima-"+Date.now(),mk=show&&show.mk;
 if(mini)try{OMTShow.open({mode:'mini',jobId:jid,kind:"image",size:[body.width,body.height],...(show||{}),resubmit:nid=>resubmit(nid)});}catch(e){console.warn("mini show:",e);}   // the show never blocks a render
 const resubmit=nid=>post("/api/image",{...body,seed:freshSeed(body.seed),job:nid,background:true});   // Again, when the server can't replay this job
 if(mk)OMTMake.add(mk,jid);const L=show===false?live(busy,label,jid):null;
 try{const r=await post("/api/image",{...body,job:jid,background:true});if(mini)safeShow(()=>OMTShow.settle(jid,r));if(!r.ok){if(mk)OMTMake.drop(jid);throw new Error(r.error);}return await ending(r,jid,mini,show);}
 // a dropped connection (TypeError) may leave the job running: the panel keeps following it; any other failure (a non-JSON 5xx) ends it
 catch(e){if(mini&&!(e instanceof TypeError))safeShow(()=>OMTShow.settle(jid,{ok:false,error:e instanceof SyntaxError?"the server answered with an error":(e.message||"failed")}));throw e instanceof TypeError?new Error(LOST):e;}finally{if(L)L.stop();}}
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
const castItem=id=>state.library.find(i=>i.id===id)||(state.libCapped?libItem(id):null);
// first load after the upgrade: cast entries saved in this browser that are server files move into the cast stack (up to 4), then leave localStorage
async function castMigrate(){await stacksFetch();
 const leg=state.legacyCast.filter(x=>String(x).startsWith("s:"));if(!leg.length||state.castHidden)return;
 const have=new Set(state.castStack?state.castStack.items:[]),take=leg.map(x=>x.slice(2)).filter(f=>!have.has(f)).slice(0,Math.max(0,4-have.size));
 if(take.length){const e=await castEnsure();if(e.error)return;
  try{const r=await post(`/api/stacks/${encodeURIComponent(e.st.id)}/add`,{files:take});if(!r.ok)return;applyStacks(state.stacks.map(s=>s.id===r.stack.id?r.stack:s));}catch(x){return;}}
 const done=new Set([...have,...take].map(f=>"s:"+f));
 state.legacyCast=state.legacyCast.filter(x=>!done.has(x));save();}

// the newest 400 items (the reel, the pickers); older ones come with libMore(), and one picked elsewhere through libItem()
const libRow=e=>({id:"s:"+e.file,kind:e.kind,b64:"/out/"+e.file,thumb:"/api/thumb/"+encodeURIComponent(e.file),prompt:e.prompt||"",model:e.model||null,seed:e.seed,ts:(e.t||0)*1000,file:e.file,job:e.job||null,source:e.source||null,server:true,
 w:e.w,h:e.h,s:e.s,mark:e.mark||null,faults:e.faults||null});
const LIB_OLD=new Map();   // items outside the newest 400 that a page is working with
function libItem(id){id=lid(id);const it=state.library.find(i=>i.id===id)||LIB_OLD.get(id);if(it)return it;
 if(!String(id).startsWith("s:"))return null;const f=String(id).slice(2),x={id,kind:/\.(mp4|webm|mov)$/i.test(f)?"video":"image",b64:"/out/"+f,thumb:"/api/thumb/"+encodeURIComponent(f),prompt:"",model:null,seed:null,ts:0,file:f,server:true};
 LIB_OLD.set(id,x);return x;}
const libKeep=it=>{if(it&&it.id!=null&&!state.library.some(i=>i.id===it.id))LIB_OLD.set(it.id,{...it,b64:it.b64||it.src});};   // sent from the Library: its size and words come along
async function libMore(){const n=state.library.filter(i=>i.server).length,r=await(await fetch(`/api/library?limit=400&offset=${n}`,{cache:"no-store"})).json();
 const have=new Set(state.library.map(i=>i.id)),add=(r.items||[]).map(libRow).filter(i=>!have.has(i.id));state.library=state.library.concat(add).sort((a,b)=>b.ts-a.ts);state.libCapped=n+add.length<(r.total||0)&&add.length>0;return add.length;}
async function refreshLib(){
 const sp=stacksFetch();
 let srv=[];try{const j=await(await fetch("/api/library?limit=400",{cache:"no-store"})).json();srv=j.items.map(libRow);state.counts=j.counts||null;state.libOff=false;}catch(e){state.libOff=true;srv=state.library.filter(i=>i.server);}
 const loc=(await idbAll()).map(x=>({...x,local:true}));
 await sp;state.libCapped=srv.length>=400;state.library=srv.concat(loc).sort((a,b)=>b.ts-a.ts);
 if(state.counts)UI.tabs({look:state.counts.look||0});document.dispatchEvent(new CustomEvent("omt:library"));}
window.libAct=async(id0,a)=>{const id=lid(id0),it=state.library.find(x=>x.id===id);
 if(a==="del"){if(String(id).startsWith("s:")){if(!confirm("Move this to the server trash (out/trash)? It disappears from every device."))return{ok:false,cancelled:true};
   const r=await post("/api/library/delete",{file:String(id).slice(2)});if(!r.ok)return{ok:false,error:r.error||"delete failed"};}
  else{if(!confirm("Delete this item saved only on this device?"))return{ok:false,cancelled:true};await idbDel(id);}
  state.legacyCast=state.legacyCast.filter(x=>x!==id);save();}   // (the server drops a deleted file from every stack, the cast included)
 if(a==="addcast"&&(!it||it.kind==="image")){const c=await castToggle(id);if(!c.ok)return{ok:false,error:c.error};}
 await refreshLib();if(document.body.dataset.page==="film")window.redrawCast?.();   // (Make redraws itself: "omt:library")
 return{ok:true};};

// 🔊 audio pass: MMAudio writes matching sound for a clip (adds it to silent clips, replaces existing sound)
async function addSound(src,prompt,busy,stack){const file=String(src).split("/out/")[1];
 const pf=prompt&&typeof prompt==="object"?prompt:{prompt:prompt||""};   // {prompt} or {prompt, prompt_ref} (a held motion prompt)
 if(!file)throw new Error("this clip isn't on the server yet");
 const L=live(busy,"sound");
 try{const r=await post("/api/audio",{file:decodeURIComponent(file),...pf,job:L.job,background:true,...(stack?{stack}:{})});if(!r.ok)throw new Error(r.error);return await ending(r,L.job,false,null);}
 catch(e){throw e instanceof TypeError?new Error(LOST):e;}
 finally{L.stop();}}
const render={};
function addRes(c,b64,kind,prompt){const d=document.createElement("div");d.className="item";const words=prompt&&typeof prompt==="object"?prompt.prompt||"":prompt||"";d.dataset.prompt=words;
 d.innerHTML=`${kind==="video"?`<video src="${b64}" controls loop playsinline data-vw></video><button type="button" class="vw-x" aria-label="Open in viewer">⤢</button>`:`<img src="${b64}" data-vw>`}`;c.prepend(d);
 if(kind==="video"&&String(b64).includes("/out/")){const b=document.createElement("button");b.className="ghost";b.textContent="🔊 Add sound";
  const h=document.createElement("span");h.className="hint";d.append(b,h);
  b.onclick=async()=>{b.disabled=true;try{const r=await addSound(b64,prompt,h);addRes(c,r.video,"video",prompt);
   await idbPut({kind:"video",b64:r.video,prompt:words+" [+sound]"});h.textContent="sound added (new clip above)";}
   catch(e){h.textContent="error: "+e.message;b.disabled=false;}};}}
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
 let refs=[];const refItems=()=>refs.map(libItem).filter(Boolean),follows=()=>["edit","ipadapter"].includes(md().ref_mode);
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
  left:()=>({label:refs.length?UI.plural(refs.length,"picture"):"Use pictures",items:refItems()}),
  onLeft:async()=>{const r=await UI.pick({title:"Use pictures",max:4,chosen:refs,note:md().ref_mode==="edit"?"The model keeps the face and look from them. The first one counts most.":md().ref_mode==="ipadapter"?"The model takes style and face from them.":"This model starts from the first one and changes it. How closely it follows is under Fine tune."});if(r){refs=r;said();OMTMake.redraw();}}});
 $("#im_go").onclick=async()=>{const btn=$("#im_go"),bad=t=>OMTMake.say("picture",t,1),f=OMTPriv.field($("#im_prompt"));
  state.settings.prefixOn=$("#im_pfx").value=="1";state.settings.rulesOn=$("#im_rules").value=="1";save();
  if(!f.prompt.trim()&&!f.prompt_ref&&final.override()==null){bad("Say what you want to see first.");return OMTMake.openTo("#im_prompt");}
  const repo=m.value==="__custom__"?$("#im_cust").value.trim():m.value;if(!repo){bad("Type the model's Hugging Face name first.");return OMTMake.openTo("#im_cust");}
  const d=md(),base={repo_id:repo,model_id:d.id||null,...f,...OMTPriv.field($("#im_neg"),"negative_prompt"),width:num("#im_w"),height:num("#im_h"),steps:num("#im_steps"),
   guidance:num("#im_cfg"),device:state.settings.device,dtype:state.settings.dtype,lora:$("#im_lora").value||null,lora_scale:$("#im_lora").value?num("#im_loras"):null,ref_mode:"none",...ipFields(d)};
  const pics=refItems().map(i=>i.b64);   // in the order they were picked: the first one counts most
  if(pics.length){if(follows()){base.ref_mode=d.ref_mode;base.reference_images=pics;}else{base.init_image=pics[0];base.img2img_strength=num("#im_i2s")||0.55;}}
  Object.assign(base,OMTFinal.apply(base,final));if(base._final)delete base.prompt_ref;
  const list=seeds(),bk="im-"+Date.now(),mini={kind:"image",title:"Pictures",refs:pics,refEls:$$("#im_refs .thumb"),from:btn,batch:bk,expect:list.length,mk:bk,later:true};
  bad("");btn.disabled=true;OMTMake.batch(bk,"picture",{w:base.width,h:base.height,n:list.length,sec:OMTMake.secs({model:d.id,w:base.width,h:base.height,steps:base.steps})});
  try{for(const seed of list)if(!await genImage({...base,seed},null,"",mini))break;}
  catch(e){bad("Not sent: "+e.message);}
  finally{btn.disabled=false;OMTMake.sent(bk);safeShow(()=>OMTShow.endBatch(bk));}};}
// presets saved in the Prompt Lab
function savedPresets(){const sel=$("#im_saved"),ta=$("#im_prompt");let ps=[];try{ps=JSON.parse(localStorage.getItem("omt_presets")||"[]");}catch(e){}
 sel.hidden=!ps.length;sel.innerHTML=`<option value="">Saved presets</option>`+ps.map((p,i)=>`<option value="${i}">${String(p.name).replace(/</g,"&lt;")}</option>`).join("");
 sel.onchange=()=>{const p=ps[+sel.value];sel.value="";if(!p)return;OMTPriv.clearRef(ta);
  if(p.prompt_ref){ta.value="";OMTPriv.setRef(ta,p.prompt_ref,"Preset from the Prompt Lab, sent as it was made","Preset: "+p.name);}else ta.value=p.prompt||"";ta.dispatchEvent(new Event("input",{bubbles:true}));};}
// what another page sent here: a prompt (Prompt Lab, the Library), or a picture to edit or extend
function handOff(){let snd=null;try{snd=JSON.parse(sessionStorage.getItem("omt_send")||"null");}catch(e){}sessionStorage.removeItem("omt_send");if(!snd)return;
 if(snd.to==="image"){const ta=$("#im_prompt"),from=snd.from||"a Library item";OMTMake.mode("picture");OMTPriv.clearRef(ta);
  // hidden prompts: a held prompt arrives as a reference, or as a Library item the server turns into one; the box stays empty
  if(snd.prompt_ref){ta.value="";OMTPriv.setRef(ta,snd.prompt_ref,`Prompt from ${from}, sent as it was made`,`Prompt from ${from}`);}
  else if(snd.item){ta.value="";OMTPriv.libRef(snd.item).then(ref=>{if(!ta.value)OMTPriv.setRef(ta,ref,"Prompt from a Library item, sent as it was made","Prompt from a Library item");OMTMake.redraw();})
   .catch(e=>OMTMake.say("picture","Could not take the Library item's prompt: "+e.message,1));}
  else ta.value=snd.prompt||"";}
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
  <p class="hint" id="rx_campv"></p><div class="btns" id="rx_shots"><button type="button" class="ghost" data-shot="oyster">🦪 Rocky Mountain Oyster Stare</button> <button type="button" class="ghost" data-shot="pov">👇 POV Stud</button> <button type="button" class="ghost" data-shot="longup">⬆️ Long Shot Up</button></div>
  <div class="btns"><button type="button" class="chip" id="rx_angles">4 angles: ¾ right, side, ¾ left, from below</button><button type="button" class="chip" id="rx_camoff">Leave the camera as it is</button></div></div>`)
 +UI.sheetHTML("rx_fine","Fine tune",`<div class="flds">${field("Seed",`<input id="rx_seed" type="number" inputmode="numeric" placeholder="Random">`)}</div>`,"inl fine")});
function wireEdit(){
 const CAMS=["orbit","elev","frame","focus","face"],sel=$("#rx_model"),keep=$("#rx_keep");let rxSrc=null,wasKeep="1";
 const second=()=>rxSrc!=null?libItem(rxSrc):null,pic=i=>`<span class="thumb sel"><img src="${UI.esc(i.thumb||i.b64)}" alt=""></span>`;
 const pair=()=>{const b=OMTMake.base(),s=second();$("#rx_base").innerHTML=b?pic(b)+"<small>Picture 1 changes</small>":"";$("#rx_two").innerHTML=s?pic(s)+"<small>Picture 2, to take from</small>":"";};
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
   const p=rxParts(cam,rxSrc!=null),md=(cam.length&&state.models.find(m=>m.camera==="qma"))||selModel(sel);
   return{...await OMTPriv.compose(p.parts),fixed:p.fixed,model_id:md.id||null,prefix:pfxText()};},
  {empty:"Say what to change, tap a quick edit or move the camera to see it here.",note:"\u201c4 angles\u201d sends this with each of its four camera views in turn."});
 // ~1 MP at the picture's own shape: below that Qwen-Image 2.1 edit falls back to copying it (no camera move, crunchy look)
 const size=b=>{const w=b&&b.w||1024,h=b&&b.h||1024,ar=w/h,MP=1024*1024,sz=Math.max(MP,Math.min(w*h,1536*1536));return[r32(Math.sqrt(sz*ar)),r32(Math.sqrt(sz/ar))];};
 const mdOf=cam=>cam.length&&state.models.find(m=>m.camera==="qma")||selModel(sel);
 const doRemix=async(cam,mini,panel)=>{const b=OMTMake.base(),s=second(),md=mdOf(cam),d=md.defaults||{},own=panel&&panel.override();if(!md.id)throw new Error("this box has no model that can edit");
  // the camera first, then the words; a rewritten box goes as {ref} and the server joins it (OMTPriv.compose)
  const pr=own!=null?OMTFinal.apply({},panel):await OMTPriv.compose(rxParts(cam,!!s).parts),[width,height]=size(b);
  return genImage({repo_id:repoOf(md),model_id:md.id,...pr,width,height,steps:d.steps||30,guidance:d.guidance??4,seed:$("#rx_seed").value.trim()===""?Math.floor(Math.random()*2**31):+$("#rx_seed").value,
    device:state.settings.device,dtype:state.settings.dtype,ref_mode:"edit",reference_images:s?[b.b64,s.b64]:[b.b64],ref_seeds:[b.seed,s&&s.seed].filter(x=>x!=null),...ipFields(md)},null,"",
    {kind:"remix",title:"Edit",refs:[b.thumb||b.b64,...(s?[s.thumb||s.b64]:[])],refEls:$$("#rx_base .thumb, #rx_src .thumb"),later:true,...mini});};
 const ready=cam=>{const b=OMTMake.base(),bad=t=>OMTMake.say("edit",t,1);bad("");if(!b){bad("Choose a picture to change first.");return false;}
  if(!cam.length&&!$("#rx_what").value.trim()&&!OMTPriv.ref($("#rx_what"))&&rxFinal.override()==null){bad("Say what should change, or move the camera.");OMTMake.openTo("#rx_what");return false;}return true;};
 const begin=(id,cam,n)=>{const [w,h]=size(OMTMake.base()),md=mdOf(cam);OMTMake.batch(id,"edit",{w,h,n,sec:OMTMake.secs({model:md.id,w,h,steps:(md.defaults||{}).steps})});};
 OMTMake.panel("edit",{words:"#rx_what",cells:()=>[camParts().length?OMTMake.short(mdOf([1]).id):OMTMake.nameOf(sel),camName(),keep.value==="1"?"Keep":"Free"],
  tap:[()=>{if(camParts().length)return tell("The camera uses its own model. Leave the camera as it is to choose another.");const [w,h]=size(OMTMake.base());OMTMake.chooseModel(sel,()=>({w,h}));},null,
   ()=>{if(camParts().length)return tell("The camera moves, so the framing is free.");OMTMake.flip(keep);wasKeep=keep.value;}],
  go:()=>"Edit it",steps:()=>(mdOf(camParts()).defaults||{}).steps,cost:()=>{const [w,h]=size(OMTMake.base()),md=mdOf(camParts());return{model:md.id,w,h,steps:(md.defaults||{}).steps};},
  tuned:()=>!!$("#rx_seed").value.trim(),left:()=>{const s=second();return{label:s?"Taking from":"Take from",items:s?[s]:[]};},onBase:pair,
  onLeft:async()=>{const r=await UI.pick({title:"Take something from",chosen:rxSrc!=null?[rxSrc]:[],note:"Say what to take in your words, like \u201cthe jacket from picture 2\u201d."});if(r){rxSrc=r.length?r[0]:null;pair();rxFinal.refresh();OMTMake.redraw();}}});
 pair();
 $("#rx_go").onclick=async()=>{const btn=$("#rx_go"),cam=camParts();if(!ready(cam))return;const mk="rx-"+Date.now();btn.disabled=true;begin(mk,cam,1);
  try{await doRemix(cam,{from:btn,mk},rxFinal);}catch(e){OMTMake.say("edit","Not sent: "+e.message,1);}finally{btn.disabled=false;OMTMake.sent(mk);}};
 const ANGLES=[["¾ right",{orbit:"r45"}],["side",{orbit:"r90"}],["¾ left",{orbit:"l45"}],["from below",{elev:"below"}]];
 $("#rx_angles").onclick=async()=>{const btn=$("#rx_angles"),cams=ANGLES.map(([,o])=>camParts({orbit:"",elev:"",...o}));if(!ready(cams[0]))return;$("#rx_camsh").close();
  const bk="ra-"+Date.now(),mini={from:$("#rx_go"),batch:bk,expect:ANGLES.length,mk:bk};btn.disabled=true;begin(bk,cams[0],ANGLES.length);
  try{for(const cam of cams)if(!await doRemix(cam,mini))break;}
  catch(e){OMTMake.say("edit","Not sent: "+e.message,1);}finally{btn.disabled=false;OMTMake.sent(bk);safeShow(()=>OMTShow.endBatch(bk));}};}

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
  onLeft:async()=>{const r=await UI.pick({title:"More photos of this person",max:2,chosen:more,note:"Up to 2 more of the same person, from other sides."});if(r){more=r;OMTMake.redraw();}}});
 $("#tr_go").onclick=async()=>{const btn=$("#tr_go"),bad=t=>OMTMake.say("angles",t,1),pics=photos(),md=selModel(sel);bad("");if(!pics.length)return bad("Choose a photo of the person first.");if(!md.id)return bad("This box has no model that can do this.");
  const sv=$("#tr_seed").value.trim(),seed=sv===""?Math.floor(Math.random()*2**31):+sv,src=pics.map(i=>i.b64),n=src.length,steps=d().steps||30,bk="tr-"+Date.now(),jobs=[];
  const mini={kind:"image",title:"Four angles",refs:src,refEls:$$("#tr_ref .thumb"),from:btn,batch:bk,expect:TR_POS.length,mk:bk,later:true};
  btn.disabled=true;OMTMake.batch(bk,"angles",{w:896,h:1152,n:TR_POS.length,sec:OMTMake.secs({model:md.id,w:896,h:1152,steps})});
  // handed in at once: a later angle can follow the front view before it is made ("job:<id>"), and the last one lays the sheet
  try{for(let k=0;k<TR_POS.length;k++){const mesh=$("#tr_mesh").value==="1"&&k>0,last=k===TR_POS.length-1;
    const r=await genImage({repo_id:repoOf(md),model_id:md.id,...OMTFinal.apply({prompt:trPrompt(k,n,mesh)},trFinal[k]),width:896,height:1152,steps,guidance:d().guidance??4,seed:seed+k,
     device:state.settings.device,dtype:state.settings.dtype,ref_mode:"edit",reference_images:mesh?[...src,"job:"+jobs[0]]:src,...(last&&$("#tr_sheet").value==="1"?{sheet:jobs.slice()}:{}),...ipFields(md)},null,"",mini);
    if(!r)break;jobs.push(r.job);}}
  catch(e){bad(`${jobs.length?`Only ${jobs.length} of 4 angles were sent: `:"Not sent: "}${e.message}`);}
  finally{btn.disabled=false;OMTMake.sent(bk);safeShow(()=>OMTShow.endBatch(bk));}};}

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
  onLeft:async()=>{const refs=md().refs,r=await UI.pick(refs?{title:"Pictures of the cast",max:4,chosen:cast,note:"The people in them keep their faces. The clip still starts from the picture in the viewfinder."}:{title:"End on",chosen:end!=null?[end]:[],note:"The clip moves from the first picture to this one."});if(!r)return;if(refs)cast=r;else end=r.length?r[0]:null;OMTMake.redraw();},
  onBase:()=>{size();src();}});
 $("#vd_go").onclick=async()=>{const btn=$("#vd_go"),bad=t=>OMTMake.say("clip",t,1),b=OMTMake.base();bad("");if(!b)return bad("Choose a picture to start from first.");size();
  const f=OMTPriv.field($("#vd_prompt"));if(!f.prompt.trim()&&!f.prompt_ref&&final.override()==null){bad("Say what should happen first.");return OMTMake.openTo("#vd_prompt");}
  const body=OMTFinal.apply(vidBody("vd",b.b64),final);delete body._final;if(!body.repo_id){bad("Type the model's Hugging Face name first.");return OMTMake.openTo("#vd_cust");}
  if(md().refs&&cast.length)body.ref_images=cast.map(libItem).filter(Boolean).map(i=>i.b64);else if(ends()&&end!=null)body.last_image=libItem(end).b64;
  if(md().id==="fastpan2"&&$("#vd_snd").value==="0")body.sound=false;
  const mk="vd-"+Date.now();btn.disabled=true;OMTMake.batch(mk,"clip",{w:body.width,h:body.height,n:1,sec:OMTMake.secs({model:body.model_id,w:body.width,h:body.height,steps:body.steps,frames:body.num_frames})});
  try{await genVideo(body,null,"",{refs:[b.thumb||b.b64],from:btn,mk,later:true});}
  catch(e){bad("Not sent: "+e.message);}
  finally{btn.disabled=false;OMTMake.sent(mk);}};}

// ---- Film: cast (≤4 reference images) reused across every shot + script writer ----
// ---- Film: route preset -> director writes an optimized beat sheet -> review -> stills -> clips ----
let ROUTES=null;
async function loadRoutes(){if(!ROUTES){try{ROUTES=await(await fetch("/api/routes")).json();}catch(e){ROUTES={routes:{},clip_max:{},frame_rule:{},has_sound:[]};}}return ROUTES;}
const FILM_DEF={route:"best",title:"",logline:"",total:30,clip:5,beats:"",style:"",img:"",vid:"",isteps:30,vsteps:6,vw:1024,vh:576,vfps:16,vcfg:"",seed:101,lora:"",loras:0.75};
function filmFrames(id,sec,fps){const R=(ROUTES&&ROUTES.frame_rule)||{};let n=Math.max(1,Math.round(sec*fps));
 const r=R[id]||(String(id||"").startsWith("wan")?"4k+1":"any"),m=/^(\d+)k\+?(\d*)$/.exec(r);   // "Ak+B": 17k+5 (H3), 8k+1 (LTX), 4k+1 (Wan)
 if(m){const A=+m[1],B=+(m[2]||0);n=A*Math.max(1,Math.round((n-B)/A))+B;}return n;}
let FM_RUN={t:null,gen:0};   // the Film page's poll of its server run (one at a time, across re-renders)
render.film=async()=>{await refreshLib();await loadRoutes();
 const F=state.film=Object.assign({},FILM_DEF,state.film||{});
 for(const x of state.shots)if(!x.image&&x.imageId){const it=state.library.find(i=>i.id===x.imageId);if(it)x.image=it.b64;}
 const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/"/g,"&quot;");
 const cast=()=>state.castIds.map(castItem).filter(Boolean);
 const RT=ROUTES.routes||{};
 const opts=list=>list.map(m=>`<option value="${repoOf(m)}" data-id="${m.id}">${esc(m.label)}</option>`).join("");
 $("#view-film").innerHTML=`
 <div class="card"><h2>Route</h2>
  <div class="row" id="fm_routes">${Object.entries(RT).map(([k,r])=>`<div><button type="button" data-route="${k}" class="${F.route===k?"":"ghost"}" style="width:100%">${esc(r.label)}</button><div class="hint">${esc(r.blurb)}</div></div>`).join("")}</div>
  <div class="row">
   <div><label>Image generator (stills)</label><select id="fm_img">${opts(editModels())}</select></div>
   <div><label>Still steps</label><input id="fm_isteps" type="number" value="${F.isteps}"></div></div>
  <div class="row">
   <div><label>Video generator (motion)</label><select id="fm_vid">${opts(state.models.filter(m=>m.kind==="i2v"))}</select></div>
   <div><label>Clip steps</label><input id="fm_vsteps" type="number" value="${F.vsteps}"></div>
   <div><label>Guidance</label><input id="fm_vcfg" type="number" step="0.1" value="${F.vcfg}"></div></div>
  ${vloraRow("fm",F.vls)}
  <div class="row">
   <div><label>Width</label><input id="fm_vw" type="number" value="${F.vw}"></div>
   <div><label>Height</label><input id="fm_vh" type="number" value="${F.vh}"></div>
   <div><label>FPS</label><input id="fm_vfps" type="number" value="${F.vfps}"></div>
   <div><label>Seed</label><input id="fm_seed" type="number" value="${F.seed}"></div></div>
  <div class="row">
   <div><label>Extra LoRA for stills (optional)</label><input id="fm_lora" value="${esc(F.lora)}"></div>
   <div><label>LoRA strength</label><input id="fm_loras" type="number" step="0.05" value="${F.loras}"></div></div>
  <div class="hint" id="fm_sound"></div>
  <label style="display:inline-flex;gap:6px;align-items:center;margin-top:6px"><input type="checkbox" id="fm_chain" style="width:auto" ${F.chain?"checked":""}> Connect beats: end each clip on the next beat's still (H3 and Wan 2.2 models; render all stills first)</label></div>
 <div class="card"><h2>Cast</h2>
  <div class="hint">Tap pictures to add/remove them as references (max 4). Every still uses the cast.</div>
  <div id="fm_cast" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px"></div></div>
 <div class="card"><h2>Idea</h2>
  <label>Loose idea</label><textarea id="fm_idea" placeholder="a sentence or two is enough">${esc(state.writerIdea)}</textarea>
  <label>Director notes / style (optional)</label><input id="fm_style" value="${esc(F.style)}" placeholder="e.g. moody light, lots of close-ups, slow build">
  <div class="row">
   <div><label>Total length (s)</label><input id="fm_total" type="number" min="1" value="${F.total}"></div>
   <div><label>Clip length (s)</label><input id="fm_clip" type="number" min="1" step="0.5" value="${F.clip}"></div>
   <div><label>Beats (blank = auto)</label><input id="fm_beats" type="number" min="1" max="20" value="${F.beats}"></div></div>
  <div class="hint" id="fm_lenhint"></div>
  <label style="display:inline-flex;gap:6px;align-items:center;margin-top:6px"><input type="checkbox" id="fm_deep" style="width:auto"> 🧠 Deep think (writer reasons first: better beats, ~1 min instead of ~10 s)</label>
  <div class="row"><div><button id="fm_create">🎬 Create</button></div>
   <div><button class="ghost" id="fm_upgrade">✨ Upgrade beats</button></div></div>
  <span class="hint" id="fm_wbusy"></span></div>
 <div class="card" id="fm_lock"></div>
 <div class="card"><h2 id="fm_title">${esc(F.title||"Beats")}</h2><div class="hint" id="fm_logline">${esc(F.logline)}</div>
  <div class="hint" id="fm_note" role="status" style="color:#f5c26b"></div>
  <div id="fm_shots" data-vw-group></div>
  <div class="row"><div><button class="ghost" id="fm_add">+ beat</button></div>
   <div><button id="fm_allimg">Render all stills</button></div>
   <div><button id="fm_allvid">Animate all</button></div></div>
  <div class="hint" id="fm_tot"></div> <span class="hint" id="fm_batch"></span>
  <div style="margin-top:8px"><button id="fm_movie">🎬 Make the movie</button> <span class="hint">renders missing stills, animates missing beats, then stitches every clip into one MP4 with sound</span></div>
  <div id="fm_run"></div>
  <div id="fm_movie_out"></div></div>`;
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
 const soundHint=()=>{$("#fm_sound").textContent=(ROUTES.has_sound||[]).includes(selModel(vSel).id)
   ?"🔊 this video model generates sound":"🔇 this video model is silent (no audio track)";};
 const lenHint=()=>{const t=+val("#fm_total")||0,c=Math.min(+val("#fm_clip")||5,cmax()),n=+val("#fm_beats")||Math.max(1,Math.round(t/c));
   $("#fm_lenhint").textContent=`→ ${n} beat${n>1?"s":""} × ~${c}s ≈ ${Math.round(n*c)}s · this video model handles up to ${cmax()}s per clip`+(+val("#fm_clip")>cmax()?" (clip length capped)":"");};
 const totHint=()=>{const t=state.shots.reduce((a,x)=>a+(+x.seconds||0),0);
   $("#fm_tot").textContent=state.shots.length?`Film: ${state.shots.length} beats · ${t.toFixed(1)}s total`:"";};
 const applyRoute=k=>{const r=RT[k];if(!r)return;F.route=k;
   pick(iSel,r.image.model);if(r.image.steps)$("#fm_isteps").value=r.image.steps;
   pick(vSel,r.video.model);vidDefaults();vloraShow("fm",selModel(vSel),F.vlf);const v=r.video;
   if(v.steps!==undefined)$("#fm_vsteps").value=v.steps;if(v.width)$("#fm_vw").value=v.width;if(v.height)$("#fm_vh").value=v.height;if(v.fps)$("#fm_vfps").value=v.fps;
   if(r.clip)$("#fm_clip").value=r.clip;
   $$("#fm_routes [data-route]").forEach(b=>b.className=b.dataset.route===k?"":"ghost");soundHint();lenHint();persist();drawShots();};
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
 const shotsEl=$("#fm_shots");
 const syncBtns=()=>{const busy=!!F.activeRunId;$("#fm_allimg").disabled=busy||!state.shots.length;$("#fm_allvid").disabled=busy||!state.shots.some(x=>x.image);$("#fm_upgrade").disabled=busy||!state.shots.length;
  $("#fm_movie").disabled=busy;$("#fm_create").disabled=busy;};
 const beatHead=(x,i)=>`Beat ${i+1}${x.title?" — "+esc(x.title):""}${+x.trim>0?` <span class="hint">✂ first ${+x.trim}s of the clip</span>`:""}`;
 const fmKey=()=>Math.random().toString(36).slice(2,10);
 const drawShots=()=>{fmSyncRefs();const vid=selModel(vSel).id,see=OMTPriv.unlocked||!OMTPriv.hiding;
  shotsEl.innerHTML=state.shots.map((x,i)=>{x._k=x._k||fmKey();return`<div class="shot"><h3 id="fm_h${i}">${beatHead(x,i)}</h3>
   <label for="fm_t${i}">Title</label><input id="fm_t${i}" data-i="${i}" data-k="${x._k}" data-f="title" value="${esc(x.title)}" placeholder="a few words">
   <label for="fm_l${i}">Story line</label><input id="fm_l${i}" data-i="${i}" data-k="${x._k}" data-f="line" value="${esc(x.line)}" placeholder="one sentence: what happens in this beat">
   <div class="hint" id="fm_ln${i}" role="status" style="color:#f5c26b">${FM_NOTE.has(x)?"Your words now replace the written prompt":""}</div>
   ${(OMTPriv.unlocked||!OMTPriv.hiding||!x.written||blank(x,"prompt")||own(x,"prompt"))?`<label>Scene (opening still)</label><textarea data-i="${i}" data-k="${x._k}" data-f="prompt">${esc(x.prompt||fmHeld(x,"prompt"))}</textarea>`:""}
   ${(OMTPriv.unlocked||!OMTPriv.hiding||!x.written||blank(x,"motion")||own(x,"motion"))?`<label>Motion</label><textarea data-i="${i}" data-k="${x._k}" data-f="motion" rows="2">${esc(x.motion||fmHeld(x,"motion"))}</textarea>`:""}
   ${!see&&x.written&&!((blank(x,"prompt")||own(x,"prompt"))&&(blank(x,"motion")||own(x,"motion")))?`<div class="hint">Written for you: the scene and motion stay on the server (unlock Troubleshooting to read them). Edit the Story line to use your own words instead.</div>`:""}
   <div class="row"><div><label>Seconds</label><input data-i="${i}" data-f="seconds" type="number" min="1" step="0.5" value="${x.seconds||F.clip}"></div>
    <div><label>&nbsp;</label><span class="hint" id="fm_fr${i}">${filmFrames(vid,Math.min(+x.seconds||F.clip,cmax()),fps())} frames @ ${fps()}fps</span></div></div>
   <span class="fp-at" data-k="${x._k}"></span>
   <button data-act="img" data-i="${i}">Render still</button> <button data-act="vid" data-i="${i}" ${x.image?"":"disabled"}>Animate</button>
   ${x.video?`<button class="ghost" data-act="sfx" data-i="${i}">🔊 Add sound</button>`:""}
   <button class="ghost" data-act="del" data-i="${i}">Remove</button> <span class="hint" id="fm_busy${i}"></span>
   ${(OMTPriv.unlocked||!OMTPriv.hiding)&&x.sent&&((x.sent.img&&x.sent.img!==x.prompt)||(x.sent.vid&&x.sent.vid!==(x.motion||x.prompt)))?`<div class="hint" style="margin-top:4px">${x.sent.img&&x.sent.img!==x.prompt?`<div>still sent as: ${esc(x.sent.img)}</div>`:""}${x.sent.vid&&x.sent.vid!==(x.motion||x.prompt)?`<div>clip sent as: ${esc(x.sent.vid)}</div>`:""}</div>`:""}
   <div class="grid">${x.image?`<div class="item"><img src="${x.image}" data-vw data-prompt="${(OMTPriv.unlocked||!OMTPriv.hiding)?esc(x.prompt):""}"></div>`:""}${x.video?`<div class="item"><video src="${x.video}" controls loop playsinline data-vw data-prompt="${(OMTPriv.unlocked||!OMTPriv.hiding)?esc(x.motion||x.prompt):""}"></video><button type="button" class="vw-x" aria-label="Open in viewer">⤢</button></div>`:""}</div></div>`;}).join("");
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
    if(f==="seconds"){x.seconds=+el.value||1;const fr=$("#fm_fr"+i);if(fr)fr.textContent=`${filmFrames(selModel(vSel).id,Math.min(+x.seconds,cmax()),fps())} frames @ ${fps()}fps`+(+x.seconds>cmax()?` (capped at ${cmax()}s)`:"");totHint();}
    else if(f==="title"){x.title=el.value;const h=$("#fm_h"+i);if(h)h.innerHTML=beatHead(x,i);}
    else if(f==="line"){const old=x.line||"";x.line=el.value;
     if(x.written&&!(OMTPriv.unlocked||!OMTPriv.hiding)){x.written=false;
      if(!own(x,"prompt")){delete x.prompt_ref;x.prompt=x.line;}if(!own(x,"motion")){delete x.motion_ref;x.motion="";}delete x.own;FM_NOTE.add(x);   // a written beat you cannot see: your words replace its written prompt
      save();const at=el.selectionStart;drawShots();const ne=$("#fm_l"+i);if(ne){ne.focus();try{ne.setSelectionRange(at,at);}catch(e){}}return;}
     if(!x.written&&!x.prompt_ref&&(!String(x.prompt||"").trim()||x.prompt===old)){x.prompt=x.line;   // a beat of your own: its line is its prompt until you write a scene (an ✨ ref stays)
      const pe=$(`textarea[data-k="${x._k}"][data-f="prompt"]`,shotsEl);if(pe&&pe.value!==x.prompt)pe.value=x.prompt;}}
    else{x[f]=el.value;const r=OMTPriv.ref(el);if(r)x[f+"_ref"]=r;else delete x[f+"_ref"];if(x.written)x.own={...(x.own||{}),[f]:true};}   // your words: shown while locked   // typing drops the box's held text (priv.js clears it first)
    save();});
  if(!shotsEl.__fmUndo){shotsEl.__fmUndo=true;   // ↶ Undo of a ✨ rewrite on a beat box: the beat follows the box (back to the earlier ref, or none)
   shotsEl.addEventListener("click",e=>{const u=e.target.closest(".rw-undo"),w=u&&u.closest(".rw-wrap"),el=w&&w.querySelector("textarea[data-f][data-k]");if(el)setTimeout(()=>fmMirrorRef(el),0);});}
  $$("[data-act]",shotsEl).forEach(b=>b.onclick=()=>runBeat(+b.dataset.i,b.dataset.act,b));
  if(F.activeRunId)$$("[data-act]",shotsEl).forEach(b=>{b.disabled=true;b.title="locked while the film runs on the server";});
  $$(".fp-at",shotsEl).forEach(at=>{const X=()=>state.shots.find(z=>z._k===at.dataset.k)||{},scope=at.closest(".shot"),note="Change the words in the boxes above. With a cast lock, a whole-film run names that beat\u2019s own looks; every beat lists what was sent afterwards.";
   OMTFinal.attach(at,()=>{const x=X(),f=fmPf(x);return String(f.prompt||"").trim()||f.prompt_ref?{...f,cast:cast().length,model_id:selModel(iSel).id||null,prefix:pfxText()}:null;},{open:false,edit:false,scope,title:"Exact prompt: still",note});
   OMTFinal.attach(at,()=>{const x=X(),f=fmPf(x,true);return String(f.prompt||"").trim()||f.prompt_ref?{...f,what:"video",cast:cast().length,model_id:selModel(vSel).id||null}:null;},{open:false,edit:false,scope,title:"Exact prompt: clip",note});});
  if(window.castLock)castLock.shots(shotsEl);   // Cast Lock: each beat's state chips
  totHint();syncBtns();};
 const stk=()=>F.stack?{stack:F.stack}:{};   // beats from a Library stack: stills, clips and the movie go back into it
 // reference legend ("Image 1 is the lead. …"): the same helper as a server run, so single beats and runs match
 // pf = {prompt} or {prompt, prompt_ref}: a held prompt goes as its ref and comes back as one ({prompt:"", prompt_ref}); while
 // prompts are hidden the server answers with a ref even for typed text (the result carries its legend)
 const refLabel=async(pf,model_id,n,what)=>{if(!n)return pf;let r;try{r=await post("/api/film/label",{...pf,model_id,cast:n,what});}catch(e){return pf;}
  if(r&&r.ok)return r.prompt_ref?{prompt:"",prompt_ref:r.prompt_ref}:{prompt:r.prompt};
  if(r&&/expired/i.test(r.error||""))throw new Error(r.error);return pf;};
 // ---- server film runs: Render all stills / Animate all / Make the movie run on the server and survive closing the page ----
 const say=t=>{const el=$("#fm_batch");if(el)el.textContent=t;};
 const srvRef=v=>v&&String(v).includes("/out/")?"/out/"+String(v).split("/out/")[1]:null;   // stills saved only on this device are rendered again
 const runBody=(only,make,force)=>{fmSyncRefs();const md=selModel(iSel),vm=selModel(vSel),c=cast();
  return{only,make_movie:!!make,force:!!force,title:F.title||"",...stk(),cast:c.map(i=>i.file||String(i.b64||"").split("/out/")[1]).filter(Boolean),...(window.castLock?castLock.runExtra():{}),
   beats:state.shots.map(x=>({title:x.title||"",prompt:x.prompt||"",motion:x.motion||"",...fmRefs(x),seconds:+x.seconds||null,image:srvRef(x.image),video:srvRef(x.video),...(x.image&&!srvRef(x.image)?{image_local:true}:{}),...(+x.trim>0?{trim:+x.trim}:{})})),
   route:{clip:+F.clip||5,chain:$("#fm_chain").checked,device:state.settings.device,dtype:state.settings.dtype,prefix:state.settings.prefixOn?state.settings.autoPrefix+" ":"",sound:false,
    image:{repo_id:iSel.value,model_id:md.id||null,steps:+val("#fm_isteps")||null,seed:+val("#fm_seed"),lora:val("#fm_lora")||null,lora_scale:+val("#fm_loras")},
    video:{repo_id:vSel.value,model_id:vm.id||null,steps:+val("#fm_vsteps"),guidance:+val("#fm_vcfg")||0,width:+val("#fm_vw"),height:+val("#fm_vh"),fps:fps(),seed:+val("#fm_seed"),...vloraBody("fm",vm)}}};};
 const showMovie=v=>{$("#fm_movie_out").innerHTML=`<video src="${v}" controls playsinline style="width:100%;max-width:720px;margin-top:8px;border-radius:8px"></video>
    <div><a href="${v}" download="${(F.title||"film").replace(/[^\w -]/g,"")}.mp4">⬇ Download the movie</a></div>`;};
 const applyRun=run=>{let changed=false;const seen=F.runSeen&&F.runSeen.id===run.id?F.runSeen:(F.runSeen={id:run.id});   // each output is applied once
  (run.beats||[]).forEach((b,i)=>{const x=state.shots.find(z=>z.runKey===run.id+":"+i);if(!x)return;   // only the beat this run was started for
   if(b.made_image&&seen[i+":img"]!==b.made_image){seen[i+":img"]=b.made_image;x.image="/out/"+b.made_image;x.imageId=null;if(!b.made_video){x.video=null;if(x.sent)delete x.sent.vid;}
    if(b.sent_image)x.sent={...(x.sent||{}),img:b.sent_image};changed=true;}
   if(b.made_video&&seen[i+":vid"]!==b.made_video){seen[i+":vid"]=b.made_video;x.video="/out/"+b.made_video;if(b.sent_video)x.sent={...(x.sent||{}),vid:b.sent_video};changed=true;}});
  if(run.movie&&seen.movie!==run.movie){seen.movie=run.movie;F.movie="/out/"+run.movie;changed=true;}
  if(changed){save();drawShots();}};
 const showRun=run=>{applyRun(run);const st=$("#fm_run_st");if(!st)return;
  const tot=run.total_steps||0,d=run.done_steps||0;
  st.textContent=run.status==="queued"?(/ahead/.test(run.phase||"")?"queued behind another film run…":"queued: waiting for the GPU…")
   :`${String(run.phase||"working").replace(/^Film: /,"")} · step ${Math.min(d+1,tot)}/${tot}`;
  const bar=$("#fm_run_bar");if(bar)bar.style.width=(tot?Math.round(100*d/tot):0)+"%";
  (run.beats||[]).forEach((b,i)=>{const el=$("#fm_busy"+i);if(!el)return;
   if(b.status==="running"){el.textContent="⏳ rendering on the server…";el.dataset.run="1";}
   else if(b.status==="error"){el.textContent="error: "+(b.error||"failed");el.dataset.run="1";}
   else if(b.needs_still){el.textContent="needs a still on the server first (its still is only on this device): render it, then Animate";el.dataset.run="1";}
   else if(el.dataset.run){el.textContent="";delete el.dataset.run;}});};
 const finishRun=run=>{applyRun(run);F.activeRunId=null;state.shots.forEach(z=>{if(z.runKey&&z.runKey.startsWith(run.id+":"))delete z.runKey;});save();drawShots();syncBtns();$("#fm_upgrade").disabled=!state.shots.length;
  (run.beats||[]).forEach((b,i)=>{const el=$("#fm_busy"+i);if(el&&b.needs_still)el.textContent="needs a still on the server first (its still is only on this device)";});
  const box=$("#fm_run");if(!box)return;box.innerHTML="";
  (run.beats||[]).forEach((b,i)=>{const el=$("#fm_busy"+i);if(el&&b.status==="error")el.textContent="error: "+(b.error||"failed");});
  if(run.status==="done"){if(run.only==="images")say("all stills rendered (on the server)");else if(run.only==="videos")say("all beats animated (on the server)");
   else{say(`movie ready: ${run.beats.length} beats`);if(run.movie)showMovie("/out/"+run.movie);}}
  else if(run.status==="cancelled")say("run cancelled: the stills and clips it finished are kept");
  else{say("run stopped: "+(run.error||"failed"));
   box.innerHTML=`<div class="hint" style="margin-top:6px">${(run.failed||[]).length?`Failed beat${run.failed.length>1?"s":""}: ${run.failed.map(i=>i+1).join(", ")}. `:""}<button type="button" class="ghost" id="fm_run_retry" style="padding:2px 10px">↻ Retry the failed beats</button></div>`;
   $("#fm_run_retry").onclick=async e=>{const n=(run.beats||[]).length;
    if(state.shots.length!==n)return say(`retry: not started. This page now has ${state.shots.length} beat${state.shots.length===1?"":"s"} and the run had ${n}, so its new stills and clips could not be matched to your beats. Use Make the movie (or Render all / Animate all) instead.`);
    e.target.disabled=true;let r;try{r=await post("/api/film/runs/"+encodeURIComponent(run.id)+"/retry",{});}catch(x){r={ok:false,error:x.message};}
    if(!r.ok){e.target.disabled=false;return say("retry: "+(r.error||"refused"));}
    state.shots.forEach((z,k)=>z.runKey=r.run.id+":"+k);   // finishRun removed the tags; the retried run writes to the same beats
    F.activeRunId=r.run.id;save();attachRun(r.run.id,r.run);};}};
 const attachRun=(id,first)=>{clearTimeout(FM_RUN.t);const gen=++FM_RUN.gen,box=$("#fm_run");if(!box)return;drawShots();syncBtns();$("#fm_upgrade").disabled=true;
  box.innerHTML=`<div class="hint" style="margin-top:8px"><b>Running on the server: you can close this page.</b> <span id="fm_run_st"></span>
   <button type="button" class="ghost" id="fm_run_cx" style="padding:2px 10px">✋ Cancel</button> <button type="button" class="ghost" id="fm_run_pv" style="padding:2px 10px">Open the show</button></div><div class="bar"><i id="fm_run_bar" style="width:0%;transition:width .25s ease"></i></div>`;
  $("#fm_run_pv").onclick=()=>{if(window.OMTShow)OMTShow.open({mode:"film",runId:id});};   // reopen: straight to built, no build-up
  $("#fm_run_cx").onclick=async e=>{e.target.disabled=true;e.target.textContent="cancelling…";
   try{const r=await post("/api/film/runs/"+encodeURIComponent(id)+"/cancel",{});if(!r.ok){e.target.textContent=r.error||"could not cancel";}}catch(x){e.target.textContent="could not cancel";}
   clearTimeout(FM_RUN.t);FM_RUN.t=setTimeout(tick,400);};
  const tick=async()=>{FM_RUN.t=null;if(gen!==FM_RUN.gen||!$("#fm_run")||!$("#view-film").classList.contains("on"))return;   // left the page: it re-attaches on return
   if(document.hidden){FM_RUN.t=setTimeout(tick,2000);return;}   // tab hidden: no requests
   let run;try{const res=await fetch("/api/film/runs/"+encodeURIComponent(id),{cache:"no-store"});
    if(res.status===404){F.activeRunId=null;save();box.innerHTML="";drawShots();syncBtns();return say("the server run is gone (or its stack is hidden)");}
    run=(await res.json()).run;}
   catch(e){const st=$("#fm_run_st");if(st)st.textContent="lost contact with the server, retrying… (the run keeps going)";FM_RUN.t=setTimeout(tick,4000);return;}
   if(gen!==FM_RUN.gen)return;
   if(run.status==="queued"||run.status==="running"){showRun(run);FM_RUN.t=setTimeout(tick,2000);}else finishRun(run);};
  if(first)showRun(first);tick();};
 // the rules check over every beat's still prompt: a held one is checked on the server (with the Auto-prefix joined there)
 const fmRulesOk=async()=>{if(!state.settings.rulesOn)return true;fmSyncRefs();const pre=pfxText();
  for(const [k,x] of state.shots.entries()){let b;
   try{b=x.prompt_ref?(pre.trim()?await OMTPriv.compose([pre,{ref:x.prompt_ref}],""):{prompt_ref:x.prompt_ref}):{prompt:pre+(x.prompt||"")};}
   catch(e){alert(`Rule check: beat ${k+1}: ${e.message}`);return false;}
   const c=await post("/api/check",{...b,required:state.settings.required,banned:state.settings.banned});
   if(!c.ok){alert(`Rule check: beat ${k+1}: `+(c.issues&&c.issues.length?c.issues.join(", "):c.error||"the prompt does not pass your required / banned words"));return false;}}
  return true;};
 // a run refused with 410 (a held prompt expired): say so on each beat whose ref is gone; the beats are kept (edit the Story line)
 const markExpired=async msg=>{for(const [i,x] of state.shots.entries())for(const r of [x.prompt_ref,x.motion_ref].filter(Boolean)){let st=0;
   try{st=(await fetch("/api/check",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({prompt_ref:r,required:[],banned:[]})})).status;}catch(e){}
   if(st===410){const el=$("#fm_busy"+i);if(el)el.textContent="error: "+(msg||"prompt reference expired: make it again")+" (edit this beat's Story line to use your own words)";break;}}};
 const startRun=async(only,make,force)=>{if(!state.shots.length)return alert("write or add some beats first");persist();
  if(only!=="videos"&&!await fmRulesOk())return;
  F.activeRunId="starting";drawShots();let r;
  try{r=await post("/api/film/run",runBody(only,make,force));}catch(e){r={ok:false,error:"lost connection ("+e.message+")"};}
  if(!r.ok){F.activeRunId=null;drawShots();if(/expired/i.test(r.error||""))markExpired(r.error);return say("could not start the server run: "+(r.error||"refused"));}
  F.activeRunId=r.run.id;F.runSeen={id:r.run.id};state.shots.forEach((z,k)=>z.runKey=r.run.id+":"+k);save();say(r.ahead?"queued on the server behind another film run":"started on the server");attachRun(r.run.id,r.run);
  if(window.OMTShow)OMTShow.open({mode:"film",runId:r.run.id,...showFrom()});};   // pressed here with the page in view: the build-up plays
 // the show's build-up (show.js) gathers the Film page and flies each cast picture (in the run's cast order) into its slot
 const showFrom=()=>({from:$("#view-film"),cast:state.castIds.map(id=>[...document.querySelectorAll("#fm_cast [data-cid]")].find(el=>el.dataset.cid===String(id))).filter(Boolean)});
 // Pro chain (castlock.js): the film body to send with the cast lock run, so the server starts the movie itself when the lock finishes
 const chainBody=async()=>{if(!state.shots.length){alert("write or add some beats first");return null;}persist();
  if(!await fmRulesOk())return null;
  const b=runBody("all",true,false);delete b.lock;delete b.lock_id;return b;};   // the server adds the lock's looks and accepted splits
 // follow the film run the server started after the lock: n = how many beats it was started with (outputs are applied only when the page still has those)
 const followRun=(id,n)=>{if(!id||F.activeRunId)return false;F.activeRunId=id;F.runSeen={id};
  if(!n||n===state.shots.length)state.shots.forEach((z,k)=>z.runKey=id+":"+k);
  save();attachRun(id,null);return true;};
 const runBeat=async(i,act,b)=>{const x=state.shots[i],busy=$("#fm_busy"+i);
  if(act==="del"){fmSyncRefs();state.shots.splice(i,1);save();drawShots();return true;}
  if(b)b.disabled=true;if(busy)busy.textContent="working…";
  try{if(act==="img"){if(!selModel(iSel).id)throw new Error("pick an image generator");
     fmSyncRefs();const sb={...stillBody(x),...stk()};if(!String(sb.prompt||"").trim()&&!sb.prompt_ref)throw new Error("this beat has no prompt: write its Story line");
     {const lp=await refLabel(fmPf(sb),sb.model_id,cast().length,"image");delete sb.prompt_ref;Object.assign(sb,lp);}
     const r=await genImage(sb,busy,"still",false);if(!r){if(b)b.disabled=false;return false;}x.sent=sb.prompt_ref?{}:{img:sb.prompt};
     x.image=r.file?"/out/"+r.file:r.image;x.video=null;x.imageId=null;if(x.sent)delete x.sent.vid;  /* a server link: survives reloads, works on every device */}
   else if(act==="sfx"){fmSyncRefs();const r=await addSound(x.video,fmPf(x,true),busy,F.stack||null);x.video=r.video;
     await idbPut({kind:"video",b64:r.video,prompt:(x.motion||"")+" [+sound]"});}
   else{if(!x.image)throw new Error("render the still first");
     fmSyncRefs();const vb={...clipBody(x,i),...stk()};
     if(vb.ref_images&&vb.ref_images.length){const lp=await refLabel(fmPf(vb),vb.model_id,vb.ref_images.length,"video");delete vb.prompt_ref;Object.assign(vb,lp);}
     const r=await genVideo(vb,busy,"animating",false);x.video=r.video;x.sent={...(x.sent||{})};if(vb.prompt_ref)delete x.sent.vid;else x.sent.vid=vb.prompt;await idbPut({kind:"video",b64:r.video,prompt:x.motion,seed:r.seed});}
   save();drawShots();return true;}
  catch(e){if(busy)busy.textContent="error: "+e.message;if(b)b.disabled=false;return false;}};
 const runAll=async act=>{const list=state.shots.map((x,i)=>i).filter(i=>act==="img"?!state.shots[i].image:(state.shots[i].image&&!state.shots[i].video));let force=false;
  if(!list.length){if(!confirm(act==="img"?"Every beat has a still. Re-render all stills?":"Every beat is animated. Re-animate all?"))return;force=true;}
  await startRun(act==="img"?"images":"videos",false,force);};
 const direct=async upgrade=>{persist();fmSyncRefs();const ib=OMTPriv.field($("#fm_idea"),"idea"),idea=ib.idea.trim();   // ✨ on the idea / style: sent as refs
  if(!idea&&!ib.idea_ref&&!upgrade)return alert("write a loose idea first");
  const body={...ib,idea,route:F.route,total_seconds:+val("#fm_total")||null,clip_seconds:Math.min(+val("#fm_clip")||5,cmax()),
   beats:+val("#fm_beats")||null,image_model_id:selModel(iSel).id||null,video_model_id:selModel(vSel).id||null,cast:cast().length,...OMTPriv.field($("#fm_style"),"style"),deep:$("#fm_deep").checked};
  if(upgrade){body.draft=state.shots.map(x=>({title:x.title||"",prompt:x.prompt||"",motion:x.motion||"",...fmRefs(x),seconds:+x.seconds||null}));   // held text: the server's ref wins over "prompt"
   if(!body.beats)body.beats=state.shots.length;}
  $("#fm_create").disabled=$("#fm_upgrade").disabled=true;
  $("#fm_wbusy").textContent=upgrade?"director is upgrading the beats…":"director is writing the film…";
  try{const r=await post("/api/direct",body);if(!r.ok)throw new Error(r.error||"director failed");
   state.shots=r.beats.map(x=>fmBeat({title:x.title,line:x.line||"",prompt:x.scene||"",motion:x.motion||"",prompt_ref:x.prompt_ref,motion_ref:x.motion_ref,seconds:x.seconds,image:null,video:null,written:true}));if(!upgrade)F.stack=null;   // a new film is not tied to a stack
   F.title=r.title||"";F.logline=r.logline||"";save();
   $("#fm_title").textContent=F.title||"Beats";$("#fm_logline").textContent=F.logline;
   $("#fm_wbusy").textContent=`${upgrade?"upgraded":"written"}: ${r.beats.length} beats · ${r.total}s — review/edit, then render`+(upgrade?" (stills cleared: prompts changed; old ones stay in the library)":"");
   drawShots();}
  catch(e){$("#fm_wbusy").textContent="error: "+e.message;}
  finally{$("#fm_create").disabled=false;syncBtns();}};
 // wire up
 for(const [id,k] of [["#fm_idea","ideaRef"],["#fm_style","styleRef"]]){const v=F[k],el=$(id);if(v&&v.ref&&el&&el.value===v.for)OMTPriv.setRef(el,v.ref);}
 if(F.img||F.vid){pick(iSel,F.img);pick(vSel,F.vid);}else applyRoute(F.route);
 if(F.vcfg===""){vidDefaults();persist();}
 $$("#fm_routes [data-route]").forEach(b=>b.onclick=()=>applyRoute(b.dataset.route));
 iSel.onchange=persist;
 vSel.onchange=()=>{vidDefaults();soundHint();lenHint();persist();drawShots();vloraShow("fm",selModel(vSel),F.vlf);};
 vloraShow("fm",selModel(vSel),F.vlf);$("#fm_vlf").addEventListener("change",persist);
 $$("#view-film input, #view-film textarea").forEach(el=>{if(!el.dataset.f)el.addEventListener("change",()=>{persist();lenHint();});});
 ["#fm_total","#fm_clip","#fm_beats"].forEach(id=>$(id).addEventListener("input",lenHint));
 $("#fm_vfps").addEventListener("change",drawShots);
 $("#fm_create").onclick=()=>direct(false);
 $("#fm_upgrade").onclick=()=>direct(true);
 $("#fm_allimg").onclick=()=>runAll("img");
 $("#fm_allvid").onclick=()=>runAll("vid");
 // one click: fill in what's missing, then stitch all clips into one movie
 $("#fm_movie").onclick=async()=>{if(!state.shots.length)return alert("write or add some beats first");
  if(window.castLock)return castLock.makeMovie();   // Pro: asks "Lock the cast first?" when the lock is missing or stale
  await startRun("all",true,false);};
 if(F.movie)$("#fm_movie_out").innerHTML=`<div class="hint" style="margin-top:6px">Last movie:</div><video src="${F.movie}" controls playsinline style="width:100%;max-width:720px;border-radius:8px"></video>`;
 if(F.activeRunId==="starting")F.activeRunId=null;
 if(F.activeRunId)setTimeout(()=>attachRun(F.activeRunId,null),0);   // re-attach: progress, or the outputs of a run that finished while the page was closed
 $("#fm_add").onclick=()=>{state.shots.push(fmBeat({seconds:Math.min(+val("#fm_clip")||5,cmax())}));save();drawShots();};
 soundHint();lenHint();drawShots();
 // cast picker (local redraw only, so scroll position is kept)
 const drawCast=async refetch=>{if(refetch)await stacksFetch();
  const lib=state.library.filter(i=>i.kind==="image"),have=new Set(lib.map(i=>i.id)),imgs=state.castIds.filter(id=>!have.has(id)).map(castItem).filter(Boolean).concat(lib);   // cast pictures older than the library list come first
  const left=state.legacyCast.length;
  $("#fm_cast").innerHTML=imgs.map(i=>`<img class="thumb${state.castIds.includes(i.id)?" sel":""}" data-cid="${i.id}" src="${i.thumb||i.b64}" loading="lazy">`).join("")
  +(imgs.length?"":'<span class="hint">No pictures yet — upload in the library below.</span>')
  +(left?`<div class="hint" id="fm_cast_note">${left} cast picture${left>1?"s":""} saved only on this device can't join the shared cast. <button type="button" id="fm_cast_clr">Forget ${left>1?"them":"it"}</button></div>`:"");
  const clr=$("#fm_cast_clr");if(clr)clr.onclick=()=>{state.legacyCast=[];save();drawCast();};
  $$("#fm_cast .thumb").forEach(t=>t.onclick=async()=>{const id=lid(t.dataset.cid);
   const r=await castToggle(id);if(!r.ok)alert(r.error);
   drawCast();refreshLib();});};
 window.redrawCast=()=>drawCast(true);drawCast();
 window.FILM_API={startRun,drawShots,say,chainBody,followRun,showFrom};if(window.castLock)castLock.mount();   // Cast Lock card (frontend/castlock.js)
 // hand-off from the Library's Arrange screen: sessionStorage "omt_send" = {to:"film", shots:[...], autoMovie:bool, title, arrKey}
 const askHandoff=n=>new Promise(res=>{   // small in-page choice (not confirm()): "replace" | "add" | null = cancel
  const ov=document.createElement("div");ov.setAttribute("style","position:fixed;inset:0;z-index:2000;background:#000000b8;display:flex;align-items:center;justify-content:center;padding:8px");
  ov.innerHTML=`<div role="alertdialog" aria-modal="true" aria-label="Beats from the Library" style="max-width:420px;width:100%;box-sizing:border-box;padding:16px;background:#15181d;border:1px solid #2a2e36;border-radius:12px;color:#e7e9ee">
   <h3 style="margin:0 0 8px;font-size:16px">The Film page already has ${n} beat${n>1?"s":""}</h3>
   <p style="margin:0 0 16px;font-size:14px">Replace them with the beats from the Library, add the new ones after them, or cancel and change nothing.</p>
   <div style="display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end"><button type="button" class="ghost" data-h="cancel">Cancel</button><button type="button" class="ghost" data-h="add">Add after</button><button type="button" data-h="replace">Replace the current ${n}</button></div></div>`;
  const done=v=>{document.removeEventListener("keydown",key,true);ov.remove();res(v);};
  const key=e=>{if(e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();done(null);}};
  ov.addEventListener("click",e=>{if(e.target===ov)return done(null);const b=e.target.closest("[data-h]");if(b)done(b.dataset.h==="cancel"?null:b.dataset.h);});
  document.addEventListener("keydown",key,true);document.body.append(ov);const c=ov.querySelector('[data-h="cancel"]');if(c)c.focus();});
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
    const msg="A film run is still going on the server for these beats, so the "+snd.shots.length+" beat"+(snd.shots.length>1?"s":"")+" from the Library were not added yet: they would mix with the beats being rendered. They are kept: open the Film page again after the run finishes (or cancel it) and they will be offered then."+(st?"":" (The server could not be reached to check the run.)");
    $("#fm_note").textContent=msg;say(msg);}}
  if(!hold&&snd&&snd.to==="film"&&Array.isArray(snd.shots)){sessionStorage.removeItem("omt_send");$("#fm_note").textContent="";
   const sec=Math.min(+val("#fm_clip")||5,cmax());
   const add=snd.shots.filter(x=>x&&typeof x==="object").map(x=>fmBeat({title:x.title,line:x.line,prompt:x.prompt,motion:x.motion,prompt_ref:x.prompt_ref,motion_ref:x.motion_ref,written:true,   // written beats keep their refs
    seconds:+x.seconds>0?+x.seconds:sec,image:x.image||null,video:x.video||null,...(+x.trim>0?{trim:+x.trim}:{})}));
   if(add.length){const had=state.shots.length;let how="replace";if(had)how=await askHandoff(had);
    if(!how)$("#fm_batch").textContent="Hand-off cancelled: the beats are unchanged.";   // Cancel: nothing changes, nothing runs
    else{state.shots=how==="replace"?add:state.shots.concat(add);if(how==="replace"&&snd.title){F.title=String(snd.title);$("#fm_title").textContent=F.title;}
     if(how==="replace")F.stack=snd.stack?String(snd.stack):null;else if(snd.stack)F.stack=String(snd.stack);   // results go back into the source stack
     {const box=$("#fm_run");if(box&&!F.activeRunId)box.innerHTML="";}
     save();drawShots();
     $("#fm_batch").textContent=`${add.length} beat${add.length>1?"s":""} from the Library `+(how==="replace"?"replace the old ones.":"added after the current ones.")+(snd.autoMovie&&how!=="replace"?" Press Make the movie when you are ready.":"");
     // auto-run only for Replace (or when there were no beats): never on top of beats the user kept
     if(snd.autoMovie&&how==="replace"){if(snd.arrKey)try{localStorage.removeItem(snd.arrKey);}catch(e){}   // made: the saved arrangement is done
      setTimeout(()=>{if($("#fm_movie")&&!$("#fm_movie").disabled)$("#fm_movie").click();},0);}}}}}};

// ---- Models & Settings ----
render.settings=()=>{const s=state.settings,named=state.models.filter(m=>m.repo_id);   // FastPAN2 runs from its own folder and has no repo-id to override
 $("#view-settings").innerHTML=`
 <div class="card"><h2>Prompt helpers</h2>
  <label>Auto-prefix (prepended to image prompts when on)</label><textarea id="st_pfx">${s.autoPrefix}</textarea>
  <div class="row"><div><label>Auto-prefix</label><select id="st_pfxon">${onOff(s.prefixOn)}</select></div>
   <div><label>Rules check</label><select id="st_rules">${onOff(s.rulesOn)}</select></div></div>
  <label>Required words (comma)</label><input id="st_req" value="${s.required.join(", ")}">
  <label>Banned words (comma)</label><input id="st_ban" value="${s.banned.join(", ")}"></div>
 <div class="card"><h2>Runtime</h2><div class="row">
  <div><label>Device</label><select id="st_dev">${["cuda","cpu"].map(v=>`<option${s.device===v?" selected":""}>${v}</option>`).join("")}</select></div>
  <div><label>Dtype</label><select id="st_dt">${["bf16","fp16","fp32"].map(v=>`<option${s.dtype===v?" selected":""}>${v}</option>`).join("")}</select></div></div></div>
 <div class="card"><h2>Models</h2><details><summary>Change where a model is loaded from (${named.length})</summary><div class="hint">Override repo-ids here. Entries still on a <code>your-user/…</code> placeholder are marked.</div>
  ${named.map(m=>`<label>${m.label} <span class="hint">(${m.kind}${repoOf(m).startsWith("your-user/")?" · placeholder":""})</span></label>
   <input data-mid="${m.id}" value="${repoOf(m)}" placeholder="${m.repo_id}">`).join("")}</details></div>
 <div class="st-save"><button id="st_save">Save helpers, runtime and models</button> <span class="hint" id="st_ok" role="status"></span></div>`;
 $("#st_save").onclick=()=>{const list=v=>v.split(",").map(x=>x.trim()).filter(Boolean);
  Object.assign(s,{device:$("#st_dev").value,dtype:$("#st_dt").value,autoPrefix:$("#st_pfx").value,
   autoPrefixRef:OMTPriv.ref($("#st_pfx"))||null,autoPrefixRefFor:$("#st_pfx").value,   // a rewritten Auto-prefix stays on the server
   prefixOn:$("#st_pfxon").value=="1",rulesOn:$("#st_rules").value=="1",required:list($("#st_req").value),banned:list($("#st_ban").value)});
  s.repoOverrides={};$$("[data-mid]").forEach(el=>{const m=modelById(el.dataset.mid);const v=el.value.trim();if(v&&v!==m.repo_id)s.repoOverrides[m.id]=v;});
  save();render.settings();$("#st_ok").textContent="saved";};
 if(s.autoPrefixRef&&s.autoPrefixRefFor===s.autoPrefix)OMTPriv.setRef($("#st_pfx"),s.autoPrefixRef);};
addEventListener("omt:ref-expired",e=>{const s=state.settings;if(s.autoPrefixRef&&e.detail.ids.includes(s.autoPrefixRef)){s.autoPrefixRef=null;save();}});


// ---- box: run the VM from the phone (status, logs, free GPU, restart, update) ----
let _boxTimer;
render.box=()=>{const v=$("#view-box");v.innerHTML=`
 <div class="card"><h2>Box</h2><div id="bx_stat" class="hint">checking…</div>
  <button id="bx_ref" class="ghost">Refresh</button> <button id="bx_free" class="ghost">Free GPU</button>
  <button id="bx_rst">Restart server</button> <button id="bx_upd" class="ghost">Update &amp; restart</button>
  <div id="bx_msg" class="hint"></div></div>
 <div class="card"><h2>Logs</h2><pre id="bx_log" style="white-space:pre-wrap;font-size:12px;max-height:50vh;overflow:auto;margin:0"></pre></div>`;
 const msg=t=>$("#bx_msg").textContent=t;
 const bar=(a,b)=>b?`${a}/${b} (${Math.round(100*a/b)}%)`:"?";
 async function refresh(){if(!$("#bx_stat"))return clearInterval(_boxTimer);
  try{const s=await(await fetch("/api/box/status")).json();const g=s.gpu;
   $("#bx_stat").innerHTML=`<b style="color:var(--acc)">server up</b> · ${Math.floor(s.uptime_s/60)} min · ${s.busy?"<b>generating</b>":"idle"}<br>
    GPU: ${g?`${g.name} · VRAM ${bar(g.mem_used_mb,g.mem_total_mb)} MB · ${g.util_pct}% util`:(s.gpu_raw||"n/a")}<br>
    RAM free: ${s.ram_gb.MemAvailable??"?"} / ${s.ram_gb.MemTotal??"?"} GB · Volume: ${s.volume_mounted?bar(s.volume.used_gb,s.volume.total_gb)+" GB":"<b>NOT MOUNTED</b>"}<br>
    Loaded: ${s.loaded_models.length?s.loaded_models.join(", "):"none"} · ${s.commit}`;
   const l=await(await fetch("/api/box/logs?n=80")).json();const el=$("#bx_log");
   if(!l.ok&&!l.lines){el.textContent=l.error||"The server log is not available.";return;}   // hidden prompts: "unlock Troubleshooting to read the server log"
   const atEnd=el.scrollTop+el.clientHeight>=el.scrollHeight-20;el.textContent=(l.lines||[]).join("");if(atEnd)el.scrollTop=el.scrollHeight;
  }catch(e){$("#bx_stat").innerHTML=`<b style="color:#e07a7a">server not answering</b> (restarting, or the VM/Tailscale is down)`;}}
 async function act(path,confirmMsg){if(confirmMsg&&!confirm(confirmMsg))return;msg("…");
  try{const r=await(await fetch("/api/box/"+path,{method:"POST"})).json();msg(r.msg);}catch(e){msg("sent; server went down to restart");}
  setTimeout(refresh,1500);}
 $("#bx_ref").onclick=refresh;
 $("#bx_free").onclick=()=>act("free");
 $("#bx_rst").onclick=()=>act("restart","Restart the server? Any running generation is lost.");
 $("#bx_upd").onclick=()=>act("update","Pull the latest code and restart?");
 clearInterval(_boxTimer);_boxTimer=setInterval(refresh,5000);refresh();};

// ---- Prompt optimizer (evolutionary) — test page ----
// ---- Prompt Lab: evolutionary prompt optimizer with four switchable modes (Vision-Led, Rolling-Prompt, Control-Probing, Winners-Send) ----
const OPT_LEVELS={basic:{vision:false,rolling:false,probe:false,send:false},smart:{vision:false,rolling:true,probe:true,send:true},full:{vision:true,rolling:true,probe:true,send:true}};
const optLoad=()=>{try{return JSON.parse(localStorage.getItem("omt_opt")||"null");}catch(e){return null;}};
const optSave=O=>{try{const strip=p=>p.map(x=>({...x,img:x.file?undefined:x.img&&String(x.img).startsWith("data:")?undefined:x.img}));
 localStorage.setItem("omt_opt",JSON.stringify({...O,pop:strip(O.pop),history:O.history.slice(-30).map(h=>({...h,pop:strip(h.pop)}))}));}catch(e){}};
render.optimize=()=>{const v=$("#view-optimize");
 const O=state.opt||(state.opt=Object.assign({describe:"",avoid:"",style:"",n:6,seedBase:1000,gen:0,pop:[],history:[],level:"full",quality:"preview",
  modes:{...OPT_LEVELS.full},model:""},optLoad()||{}));
 const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/"/g,"&quot;");
 const MODES=[["vision","🔭 Vision-Led","the writer looks at the pictures you voted on, not just their prompts"],
  ["rolling","🔁 Rolling-Prompt","liked results carry over unchanged; every generation is kept and you can continue from any of them"],
  ["probe","🧪 Control-Probing","same seed per slot; each new prompt changes one thing, so you see which change helped"],
  ["send","📤 Winners-Send","send any result to Image, Remix or Film, or save its prompt as a preset"]];
 v.innerHTML=`
 <div class="card"><h2>Prompt optimizer</h2>
  <div class="hint">Seed prompts from an idea, render them, vote 👍/👎, then evolve. Everything runs on your box.</div>
  <div class="row">
   <div><label>Model</label><select id="op_model">${modelOpts("t2i")}</select></div>
   <div><label>Population</label><input id="op_n" type="number" min="2" max="12" value="${O.n}"></div>
   <div><label>Seed base</label><input id="op_seed" type="number" value="${O.seedBase}"></div>
   <div><label>Render</label><select id="op_q"><option value="preview">fast preview (12 steps, 768px)</option><option value="full">full quality</option></select></div>
   <div><label>Level</label><select id="op_level"><option value="basic">Basic</option><option value="smart">Smart</option><option value="full">Full</option><option value="custom">Custom</option></select></div></div>
  <div style="display:flex;flex-wrap:wrap;gap:12px;margin:8px 0">${MODES.map(([k,t,d])=>`<label title="${d}" style="display:inline-flex;gap:6px;align-items:center"><input type="checkbox" data-mode="${k}" style="width:auto" ${O.modes[k]?"checked":""}> ${t}</label>`).join("")}</div>
  <div class="hint" id="op_modehint"></div>
  <label>Describe what you want</label><textarea id="op_desc" rows="2">${esc(O.describe)}</textarea>
  <label>What to avoid <span class="hint">(negative prompt on every image)</span></label><input id="op_avoid" value="${esc(O.avoid)}">
  <label>Style override <span class="hint">(appended to every prompt)</span></label><input id="op_style" value="${esc(O.style)}">
  <div id="op_guide" class="hint"></div>
  <div style="margin-top:8px"><button id="op_start">Start / reseed</button>
   <button id="op_evolve" class="ghost" disabled>Evolve ▸ <span id="op_votes">0</span> votes</button>
   <button id="op_export" class="ghost">Export JSON</button> <span class="hint" id="op_stat"></span></div></div>
 <div class="card"><h2>Generation <span id="op_gen">${O.gen}</span> <span class="hint" id="op_viewing"></span></h2>
  <div id="op_hist" style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px"></div><div id="op_grid" class="grid"></div></div>`;
 const grid=$("#op_grid"),stat=t=>{$("#op_stat").textContent=t;},mSel=$("#op_model");
 {const o=[...mSel.options].find(o=>o.dataset.id===O.model);if(o)mSel.selectedIndex=o.index;}
 $("#op_q").value=O.quality;$("#op_level").value=O.level;
 const md0=()=>selModel(mSel);
 const showGuide=()=>{$("#op_guide").textContent=guideText(md0());};
 const modeHint=()=>{$("#op_modehint").textContent=MODES.filter(([k])=>O.modes[k]).map(([,t,d])=>`${t}: ${d}.`).join(" ")||"Basic: text-only evolution, new seeds each generation.";};
 mSel.onchange=()=>{O.model=md0().id||"";showGuide();optSave(O);};showGuide();modeHint();
 $("#op_q").onchange=()=>{O.quality=$("#op_q").value;optSave(O);};
 $("#op_level").onchange=()=>{const L=$("#op_level").value;O.level=L;if(OPT_LEVELS[L])O.modes={...OPT_LEVELS[L]};
  $$("[data-mode]").forEach(c=>c.checked=!!O.modes[c.dataset.mode]);modeHint();optSave(O);drawPop(O.pop,false);};
 $$("[data-mode]").forEach(c=>c.onchange=()=>{O.modes[c.dataset.mode]=c.checked;O.level="custom";$("#op_level").value="custom";modeHint();optSave(O);drawPop(O.pop,false);});
 const sync=()=>{O.describe=$("#op_desc").value;O.avoid=$("#op_avoid").value;O.style=$("#op_style").value;
  O.n=Math.max(2,Math.min(12,+$("#op_n").value||6));O.seedBase=+$("#op_seed").value||1000;O.model=md0().id||"";optSave(O);};
 const votes=()=>O.pop.filter(x=>x.vote).length;
 const updVotes=()=>{$("#op_votes").textContent=votes();$("#op_evolve").disabled=votes()<1||viewing!==null;};
 let viewing=null;   // index into history when looking at a past generation
 const src=x=>x.file?"/out/"+x.file:(x.img||"");
 const renderOne=async(x,i,full,tile)=>{const md=md0(),repo=repoOf(md)||mSel.value,d=md.defaults||{};
  const W=d.width||1024,H=d.height||1024,k=full?1:768/Math.max(W,H);
  const pr=await labPrompt(x),av=$("#op_avoid");
  const r=await genImage({repo_id:repo,model_id:md.id||null,...pr,...(av?OMTPriv.field(av,"negative_prompt"):{negative_prompt:O.avoid}),
   width:r32(W*Math.min(1,k)),height:r32(H*Math.min(1,k)),steps:full?(d.steps||30):12,guidance:d.guidance??4,
   seed:x.seed,device:state.settings.device,dtype:state.settings.dtype},tile.st,`g${O.gen}·${i+1}${full?" full":""}`,false);
  if(r&&r.image){x.file=r.file||null;x.img=r.file?null:r.image;x.full=!!full;optSave(O);return true;}return false;};
 // a lab item's prompt + the style box: text, or {prompt_ref} when either is held on the server (hidden prompts)
 const labPrompt=x=>{const se=$("#op_style"),sp=se?OMTPriv.part(se):O.style;
  return OMTPriv.compose([x.prompt_ref?{ref:x.prompt_ref}:String(x.prompt||"").trim(),OMTPriv.isRef(sp)?sp:String(sp||"").trim()],", ");};
 const labBox=(id,name,v)=>{const el=$(id);return el?OMTPriv.field(el,name):{[name]:v};};
 const send=async(x,to)=>{let pp;try{pp=await labPrompt(x);}catch(e){return stat("could not send: "+e.message);}const p=pp.prompt||"",held=pp.prompt_ref||null;
  if(to==="preset"){const name=prompt("Name this preset:",held?"Prompt Lab item":p.slice(0,40));if(!name)return;
   const ps=JSON.parse(localStorage.getItem("omt_presets")||"[]");ps.unshift({name,prompt:p,...(held?{prompt_ref:held}:{}),model:md0().id||null,t:Date.now()});
   localStorage.setItem("omt_presets",JSON.stringify(ps.slice(0,100)));stat(`saved preset "${name}" (find it under the Image prompt)`);return;}
  if(to==="film"){state.shots.push({title:"from Prompt Lab",line:"",written:true,prompt:p,...(held?{prompt_ref:held}:{}),motion:"",seconds:(state.film&&state.film.clip)||5,image:src(x)||null,video:null});
   save();location.hash="#/film";return;}
  sessionStorage.setItem("omt_send",JSON.stringify({to,prompt:p,...(held?{prompt_ref:held}:{}),from:"the Prompt Lab",id:x.file?"s:"+x.file:null,src:src(x)}));location.hash="#/";};
 function tile(x,i,ro){const d=document.createElement("div");d.className="item";
  d.style.cssText="display:flex;flex-direction:column;gap:4px;padding:6px;aspect-ratio:auto;overflow:visible";
  const badges=[x.kept?"★ kept":"",x.changed&&(OMTPriv.unlocked||!OMTPriv.hiding)?"changed: "+esc(x.changed):"",x.full?"full":""].filter(Boolean).join(" · ");
  d.innerHTML=`${src(x)?`<img src="${src(x)}" data-vw data-prompt="${(OMTPriv.unlocked||!OMTPriv.hiding)?esc(x.prompt):""}" style="aspect-ratio:1;object-fit:cover;border-radius:6px">`:`<div class="ph" style="aspect-ratio:1;background:#111;display:flex;align-items:center;justify-content:center;color:#888;font-size:12px">…</div>`}
   <div class="st hint" style="min-height:14px">${badges}</div>
   <div class="pr" style="font-size:11px;max-height:58px;overflow:auto">${(OMTPriv.unlocked||!OMTPriv.hiding)?esc(x.prompt):""}</div>
   ${ro?"":`<div><button class="up ghost" style="padding:2px 10px">👍</button> <button class="dn ghost" style="padding:2px 10px">👎</button>
     ${!x.full&&src(x)?`<button class="fu ghost" style="padding:2px 8px" title="re-render at full quality, same seed">⬆ Full</button>`:""}</div>`}
   ${O.modes.send&&src(x)?`<div style="display:flex;flex-wrap:wrap;gap:4px">${[["image","→ Image"],["remix","→ Remix"],["film","→ Film"],["preset","★ Preset"]].map(([k,t])=>`<button class="ghost" data-send="${k}" style="padding:2px 8px;font-size:11px">${t}</button>`).join("")}</div>`:""}`;
  const st=d.querySelector(".st");
  if(!ro){const up=d.querySelector(".up"),dn=d.querySelector(".dn");
   const paint=()=>{up.style.background=x.vote===1?"var(--acc)":"";dn.style.background=x.vote===-1?"#e07a7a":"";};
   const setVote=val=>{x.vote=x.vote===val?0:val;paint();updVotes();optSave(O);};up.onclick=()=>setVote(1);dn.onclick=()=>setVote(-1);paint();
   const fu=d.querySelector(".fu");if(fu)fu.onclick=async()=>{fu.disabled=true;try{if(await renderOne(x,i,true,{st}))drawPop(O.pop,false);}catch(e){st.textContent="error: "+e.message;fu.disabled=false;}};}
  $$("[data-send]",d).forEach(b=>b.onclick=()=>send(x,b.dataset.send));
  return{el:d,st};}
 const drawHist=()=>{$("#op_hist").innerHTML=O.history.map((h,k)=>`<button class="${viewing===k?"":"ghost"}" data-h="${k}" style="padding:2px 10px">gen ${h.gen}</button>`).join("")
   +(O.history.length?`<button class="${viewing===null?"":"ghost"}" data-h="now" style="padding:2px 10px">gen ${O.gen} (current)</button>`:"");
  $$("#op_hist [data-h]").forEach(b=>b.onclick=()=>{viewing=b.dataset.h==="now"?null:+b.dataset.h;
   if(viewing===null)drawPop(O.pop,false);else drawPop(O.history[viewing].pop,true);
   $("#op_viewing").innerHTML=viewing===null?"":`(viewing gen ${O.history[viewing].gen}) <button class="ghost" id="op_cont" style="padding:2px 10px">Continue from here</button>`;
   const c=$("#op_cont");if(c)c.onclick=()=>{const h=O.history[viewing];O.history=O.history.slice(0,viewing);O.gen=h.gen;O.pop=h.pop.map(x=>({...x}));viewing=null;
    $("#op_viewing").textContent="";$("#op_gen").textContent=O.gen;optSave(O);drawPop(O.pop,false);drawHist();stat(`continuing from generation ${O.gen}`);};
   drawHist();updVotes();});};
 function drawPop(pop,ro){grid.innerHTML="";pop.forEach((x,i)=>grid.appendChild(tile(x,i,ro).el));updVotes();}
 async function renderPop(){$("#op_gen").textContent=O.gen;drawPop(O.pop,false);drawHist();
  const todo=O.pop.map((x,i)=>i).filter(i=>!src(O.pop[i]));
  for(let k=0;k<todo.length;k++){const i=todo[k];stat(`rendering ${k+1}/${todo.length}…`);
   const t=tile(O.pop[i],i,false);grid.replaceChild(t.el,grid.children[i]);
   try{if(await renderOne(O.pop[i],i,O.quality==="full",t))grid.replaceChild(tile(O.pop[i],i,false).el,grid.children[i]);else t.st.textContent="✕ no image";}
   catch(e){t.st.textContent="✕ "+(e.message||"error");}}
  stat(`generation ${O.gen} ready: vote, then Evolve`);optSave(O);}
 const seedFor=(i)=>O.modes.probe?O.seedBase+i:O.seedBase+O.gen*100+i;
 const labItems=r=>r.prompt_refs?r.prompt_refs.map(id=>({prompt_ref:id})):(r.prompts||[]).map(p=>({prompt:p}));   // hidden prompts: R2 refs
 $("#op_start").onclick=async()=>{sync();if(!O.describe.trim()&&!OMTPriv.ref($("#op_desc")))return alert("Describe what you want first.");
  stat("seeding population…");$("#op_start").disabled=true;
  try{const r=await post("/api/evolve/seed",{...OMTPriv.field($("#op_desc"),"describe"),...OMTPriv.field($("#op_avoid"),"avoid"),...OMTPriv.field($("#op_style"),"style"),n:O.n,guidance:(md0().guidance||null)});
   if(!r.ok)throw new Error(r.error);O.history=[];O.gen=1;viewing=null;O.pop=labItems(r).map((x,i)=>({...x,vote:0,seed:seedFor(i)}));await renderPop();}
  catch(e){stat("seed failed: "+e.message);}finally{$("#op_start").disabled=false;}};
 $("#op_evolve").onclick=async()=>{sync();if(votes()<1)return;
  const liked=O.pop.filter(x=>x.vote===1),disliked=O.pop.filter(x=>x.vote===-1);
  const keep=O.modes.rolling?liked:[],want=Math.max(1,O.n-keep.length);
  stat((O.modes.vision?"writer is looking at your picks":"evolving")+"…");$("#op_evolve").disabled=true;
  const vote=x=>x.prompt_ref?{prompt_ref:x.prompt_ref}:x.prompt;   // votes on held prompts go back as references
  try{const body={...labBox("#op_desc","describe",O.describe),liked:liked.map(vote),disliked:disliked.map(vote),...labBox("#op_style","style",O.style),n:want,guidance:(md0().guidance||null),probe:!!O.modes.probe};
   if(O.modes.vision){body.liked_images=liked.map(src).filter(s=>s.startsWith("/out/"));body.disliked_images=disliked.map(src).filter(s=>s.startsWith("/out/"));}
   const r=await post("/api/evolve/next",body);if(!r.ok)throw new Error(r.error);
   O.history.push({gen:O.gen,pop:O.pop.map(x=>({...x}))});O.gen++;
   const fresh=labItems(r).map((x,i)=>({...x,vote:0,changed:(r.changed||[])[i]||""}));
   O.pop=keep.map(x=>({...x,vote:0,kept:true,changed:""})).concat(fresh).map((x,i)=>({...x,seed:x.kept?x.seed:seedFor(i)}));
   if(O.modes.vision&&r.vision===false)stat("note: the big writer was busy, so this round was text-only");
   await renderPop();}
  catch(e){stat("evolve failed: "+e.message);updVotes();}};
 $("#op_export").onclick=()=>{const data={describe:O.describe,avoid:O.avoid,style:O.style,generation:O.gen,modes:O.modes,
   current:O.pop.map(x=>({prompt:(OMTPriv.unlocked||!OMTPriv.hiding)?x.prompt:undefined,prompt_ref:x.prompt_ref,vote:x.vote,file:x.file,changed:x.changed,kept:!!x.kept})),
   history:O.history.map(h=>({gen:h.gen,pop:h.pop.map(x=>({prompt:(OMTPriv.unlocked||!OMTPriv.hiding)?x.prompt:undefined,prompt_ref:x.prompt_ref,vote:x.vote,file:x.file}))}))};
  const b=new Blob([JSON.stringify(data,null,2)],{type:"application/json"}),a=document.createElement("a");a.href=URL.createObjectURL(b);a.download="prompt-lab.json";a.click();};
 drawPop(O.pop,false);drawHist();};

// ---- Captions: label the v4 training set in the caption-terms vocabulary, review, build, train ----
let _capTimer=null;
render.captions=async()=>{const v=$("#view-captions");
 const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/"/g,"&quot;");
 v.innerHTML=`<div class="card"><h2>v4 LoRA captions</h2>
  <div class="hint">Every training picture gets the trigger, then one term per field from your caption-terms list, in order, then any extras.
   Qwen3.5 looks at each picture and drafts the labels; you review and fix them; then build the v4 dataset and train.</div>
  <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px"><button id="cp_auto">🤖 Auto-label missing</button>
   <button class="ghost" id="cp_redo">🤖 Re-label everything not reviewed</button><button class="ghost" id="cp_build">🔨 Build v4 dataset</button>
   <button class="ghost" id="cp_train">🏋 Train v4</button><button class="ghost" id="cp_off">Download the offline page</button><button class="ghost" id="cp_load">Load a labels file</button><input type="file" id="cp_file" accept=".json,application/json" hidden></div>
  <div class="hint" id="cp_prog" style="margin-top:6px"></div></div>
 <div class="card"><h2>Balance <span class="hint" id="cp_balhint"></span></h2><div id="cp_bal" style="font-size:12px;line-height:1.7"></div></div>
 <div class="card"><h2>Pictures</h2>
  <div class="row"><div><label>Field</label><select id="cp_f"><option value="">any</option></select></div>
   <div><label>Term</label><select id="cp_t"><option value="">any</option></select></div>
   <div><label>Show</label><select id="cp_show"><option value="all">all</option><option value="unrev">not reviewed</option><option value="missing">missing a field</option><option value="rev">reviewed</option></select></div></div>
  <div class="hint" id="cp_count"></div><div id="cp_grid" class="grid"></div><div id="cp_more" style="margin-top:8px"></div></div>`;
 let D=null,shown=24;
 const fields=()=>D.terms.fields;
 const missing=it=>fields().some(fd=>!(it.labels||{})[fd.name]);
 const list=()=>{const f=$("#cp_f").value,t=$("#cp_t").value,sh=$("#cp_show").value;
  return D.items.filter(it=>(!f||!t||(it.labels||{})[f]===t)&&(sh==="all"||(sh==="unrev"&&!it.reviewed)||(sh==="rev"&&it.reviewed)||(sh==="missing"&&missing(it))));};
 const drawBal=()=>{const min=D.terms.min_per_term||10;$("#cp_balhint").textContent=`(red = fewer than ${min} pictures; tap a term to filter)`;
  $("#cp_bal").innerHTML=fields().map(fd=>`<div><b>${esc(fd.name)}</b>: `+fd.terms.map(t=>{const n=(D.counts[fd.name]||{})[t]||0;
   return `<a href="#" data-bf="${esc(fd.name)}" data-bt="${esc(t)}" style="color:${n<min?"#f87171":"inherit"};text-decoration:none">${esc(t)} ${n}</a>`;}).join(" · ")+"</div>").join("");
  $$("#cp_bal [data-bf]").forEach(a=>a.onclick=e=>{e.preventDefault();$("#cp_f").value=a.dataset.bf;fillTerms();$("#cp_t").value=a.dataset.bt;shown=24;drawGrid();});};
 const fillTerms=()=>{const fd=fields().find(x=>x.name===$("#cp_f").value);$("#cp_t").innerHTML=`<option value="">any</option>`+(fd?fd.terms.map(t=>`<option>${esc(t)}</option>`).join(""):"");};
 const card=it=>{const d=document.createElement("div");d.className="item";d.style.cssText="display:flex;flex-direction:column;gap:4px;padding:6px;aspect-ratio:auto;overflow:visible";
  const draw=()=>{d.innerHTML=`<a href="/api/capimg/${encodeURIComponent(it.file)}?full=1" target="_blank"><img src="/api/capimg/${encodeURIComponent(it.file)}" loading="lazy" style="width:100%;border-radius:6px"></a>
   <div class="hint" style="font-size:11px">${esc(it.file)}${it.reviewed?" · ✅ reviewed":it.auto?" · 🤖 draft":""}${missing(it)?" · <span style='color:#f87171'>missing a field</span>":""}</div>
   <div style="font-size:11px">${esc(it.caption||"(no labels yet)")}</div>
   <div><button class="ghost ed" style="padding:2px 8px">edit</button> <label style="display:inline-flex;gap:4px;align-items:center;font-size:12px"><input type="checkbox" class="rv" style="width:auto" ${it.reviewed?"checked":""}> reviewed</label></div>
   <div class="fx" style="display:none"></div>`;
   d.querySelector(".ed").onclick=()=>{const fx=d.querySelector(".fx");if(fx.style.display==="block"){fx.style.display="none";return;}
    fx.style.display="block";fx.innerHTML=fields().map(fd=>`<label style="font-size:11px">${esc(fd.name)}</label><select data-fd="${esc(fd.name)}"><option value="">—</option>${fd.terms.map(t=>`<option ${(it.labels||{})[fd.name]===t?"selected":""}>${esc(t)}</option>`).join("")}</select>`).join("")
     +`<label style="font-size:11px">extras</label>`+(D.terms.extras||[]).map(x=>`<label style="display:inline-flex;gap:4px;font-size:11px"><input type="checkbox" data-ex="${esc(x)}" style="width:auto" ${(it.extras||[]).includes(x)?"checked":""}>${esc(x)}</label>`).join(" ");
    $$("select,input",fx).forEach(el=>el.onchange=()=>saveIt(false));};
   d.querySelector(".rv").onchange=()=>saveIt(true);};
  const saveIt=async markRv=>{const fx=d.querySelector(".fx"),lab={...(it.labels||{})};
   if(fx.style.display==="block"){$$("select[data-fd]",fx).forEach(s=>lab[s.dataset.fd]=s.value||null);it.extras=$$("[data-ex]",fx).filter(c=>c.checked).map(c=>c.dataset.ex);}
   const rv=d.querySelector(".rv").checked;
   const r=await post("/api/captions/item",{file:it.file,labels:lab,extras:it.extras||[],reviewed:rv});
   if(r.ok){const open=fx.style.display==="block";it.labels=r.labels;it.extras=r.extras;it.caption=r.caption;it.reviewed=rv;
    if(!open)draw();else{d.querySelector("div[style*='font-size:11px']:not(.hint)").textContent=r.caption;}}};
  draw();return d;};
 const drawGrid=()=>{const L=list();$("#cp_count").textContent=`${L.length} pictures · ${D.items.filter(i=>i.reviewed).length}/${D.items.length} reviewed · ${D.items.filter(missing).length} missing a field`;
  const g=$("#cp_grid");g.innerHTML="";L.slice(0,shown).forEach(it=>g.appendChild(card(it)));
  $("#cp_more").innerHTML=L.length>shown?`<button class="ghost" id="cp_mo">show more (${L.length-shown} left)</button>`:"";
  const mo=$("#cp_mo");if(mo)mo.onclick=()=>{shown+=48;drawGrid();};};
 const drawProg=()=>{const p=D.progress||{},t=D.training||{};
  $("#cp_prog").innerHTML=[p.running?`🤖 auto-labelling ${p.done}/${p.total}${p.errors?` (${p.errors} failed)`:""}…`:"",
   t.running?`🏋 training v4: step ${t.step||0}/${t.total||"?"}`:(t.exit?`🏋 last v4 training ${t.exit[0]==="0"?"finished ✅":"failed ❌ (see ref_lora_v4_train.log)"}`:""),
   t.checkpoints&&t.checkpoints.length?`checkpoints: ${t.checkpoints.map(esc).join(", ")}`:"",D.built?"v4 dataset built ✔":""].filter(Boolean).join("<br>")||"";};
 const load=async(keepGrid)=>{D=await(await fetch("/api/captions",{cache:"no-store"})).json();
  if(!$("#cp_f").options[1]){$("#cp_f").innerHTML=`<option value="">any</option>`+fields().map(fd=>`<option>${esc(fd.name)}</option>`).join("");}
  drawBal();drawProg();if(!keepGrid)drawGrid();};
 $("#cp_f").onchange=()=>{fillTerms();shown=24;drawGrid();};$("#cp_t").onchange=$("#cp_show").onchange=()=>{shown=24;drawGrid();};
 const start=async only=>{const r=await post("/api/captions/auto",{only_missing:only});$("#cp_prog").textContent=r.ok?`queued ${r.queued} pictures…`:r.error;load(true);};
 $("#cp_off").onclick=()=>{$("#cp_prog").textContent="Building the page. The download starts in about half a minute.";location.href="/api/captions/offline";};
 $("#cp_load").onclick=()=>$("#cp_file").click();   // my-labels.json from the offline caption page (scripts/caption_page.py)
 $("#cp_file").onchange=async e=>{const file=e.target.files[0];e.target.value="";if(!file)return;let d;try{d=JSON.parse(await file.text());}catch(x){alert("That file is not a labels file.");return;}
  const known=new Set(D.items.map(i=>i.file)),todo=Object.entries(d||{}).filter(([f,x])=>known.has(f)&&x&&x.labels);
  if(!todo.length){alert("No labels for these pictures in that file.");return;}
  if(!confirm(`Replace the labels of ${todo.length} pictures with the ones in this file?`))return;let n=0;
  for(const[f,x]of todo){const r=await post("/api/captions/item",{file:f,labels:x.labels,extras:x.extras||[],reviewed:!!x.reviewed});if(r.ok)n++;$("#cp_prog").textContent=`loading labels ${n}/${todo.length}…`;}
  await load(false);$("#cp_prog").textContent=`Loaded labels for ${n} of ${todo.length} pictures.`;};
 $("#cp_auto").onclick=()=>start(true);
 $("#cp_redo").onclick=()=>{if(confirm("Re-draft every picture you have not marked reviewed? Your reviewed ones are kept."))start(false);};
 $("#cp_build").onclick=async()=>{const r=await post("/api/captions/build",{});
  alert(r.ok?`Built: ${JSON.stringify(r.per_state)}\nConfig: ${r.config}\nExample caption:\n${r.sample_caption}`:`${r.error}${r.problems?"\n"+r.problems.slice(0,10).join("\n"):""}`);load(true);};
 $("#cp_train").onclick=async()=>{if(!confirm("Train mzqv v4 on the A100 now?\n\n3000 steps, roughly 1 to 1.5 hours of GPU time (about $1.40 to $2 at $1.40/hr). Image and video generation wait until it finishes. You can cancel it from the Running tab."))return;
  const r=await post("/api/captions/train",{});alert(r.ok?"Training started: progress shows here and on the Running tab.":r.error);load(true);};
 await load(false);
 clearInterval(_capTimer);_capTimer=setInterval(async()=>{if(!$("#view-captions").classList.contains("on")){clearInterval(_capTimer);return;}
  if((D.progress||{}).running||(D.training||{}).running){const before=(D.progress||{}).done;await load(true);if((D.progress||{}).done!==before)drawGrid();}},4000);};

// ---- Running: what the box is doing right now. The server keeps the job list, so this still works after a disconnect. ----
let _runTimer=null,_runL=null,_runE=null,_evs=[],_evT=0,_runLastOk=0,_runLast=null,_etaSeen={};
render.running=()=>{
 $("#view-running").innerHTML=`
 <div class="card"><h2>Server</h2><div id="rn_srv" class="hint">checking…</div><div id="rn_sys" style="margin-top:6px"></div></div>
 <div class="card"><h2>Running now</h2><div id="rn_now"><span class="hint">checking…</span></div></div>
 <div class="card"><h2>Recent jobs</h2><div id="rn_recent" class="hint">—</div></div>
 <div class="card"><h2>Event log <span class="hint">(your local time)</span></h2>
  <label style="display:inline-flex;gap:6px;align-items:center"><input type="checkbox" id="rn_err" style="width:auto"> errors and warnings only</label>
  <pre id="rn_log" style="max-height:360px;overflow:auto;white-space:pre-wrap;font-size:12px;margin-top:8px"></pre></div>`;
 const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;");
 const tm=t=>t?new Date(t*1000).toLocaleTimeString():"—";
 const dur=x=>{x=Math.max(0,Math.round(x));const m=Math.floor(x/60),h=Math.floor(m/60);return h?`${h}h ${m%60}m`:m?`${m}m ${x%60}s`:`${x}s`;};
 const bar=(label,used,total)=>`<div class="hint">${label}: ${(used/1024).toFixed(1)} / ${(total/1024).toFixed(0)} GB</div><div class="bar"><i style="width:${Math.min(100,100*used/Math.max(total,1))}%"></i></div>`;
 const icon={done:"✅",error:"❌",interrupted:"⚠️",cancelled:"✋"};
 const _so=window._sentOpen||(window._sentOpen=new Set());
 const sentHtml=j=>{if(!(OMTPriv.unlocked||!OMTPriv.hiding))return"";const s=j.sent;if(!s)return"";const neg=s.negative==null?"(none sent)":String(s.negative).trim()?esc(s.negative):"(blank)";
  const set=[s.size,s.frames?s.frames+" frames"+(s.fps?" @ "+s.fps+" fps":""):"",s.steps!=null?s.steps+" steps":"",s.guidance!=null?"guidance "+s.guidance:"",s.seed!=null?"seed "+s.seed:"",s.strength!=null?"strength "+s.strength:""].filter(Boolean).join(" · ");
  const pics=[s.start_image?"start picture":"",s.refs?s.refs+" reference picture"+(s.refs>1?"s":"")+(s.ref_mode?" ("+s.ref_mode+")":""):"",s.end_frame?"end frame":""].filter(Boolean).join(", ");
  const L=[["Model",esc(s.model||"")]];if(s.loras&&s.loras.length)L.push(["LoRAs",esc(s.loras.join(", "))]);L.push(["Settings",esc(set)]);if(pics)L.push(["Pictures",esc(pics)]);
  L.push(["Prompt",(OMTPriv.unlocked||!OMTPriv.hiding)?esc(s.prompt||""):""],["Negative",neg],["Switches that changed it",s.switches&&s.switches.length?esc(s.switches.join("; ")):"none"]);if(s.notes&&s.notes.length)L.push(["Notes",esc(s.notes.join("; "))]);
  return `<details data-sid="${esc(j.id)}" ${_so.has(j.id)?"open":""} style="margin-top:4px"><summary class="hint" style="cursor:pointer">what was sent</summary><div class="hint" style="white-space:pre-wrap;margin:4px 0 0 14px">${L.map(([k,v])=>`<b>${k}:</b> ${v}`).join("\n")}</div></details>`;};
 const wireSent=sel=>$$(sel+" details[data-sid]").forEach(d=>d.ontoggle=()=>d.open?_so.add(d.dataset.sid):_so.delete(d.dataset.sid));
 window.sentHtml=sentHtml;window.wireSent=wireSent;   // the show (show.js, unlocked only) shows the same "what was sent" panel
 const drawLog=()=>{const only=$("#rn_err")?.checked,el=$("#rn_log");if(!el)return;
  const atBottom=el.scrollTop+el.clientHeight>=el.scrollHeight-20;
  el.textContent=_evs.filter(e=>!only||e.level!=="info").map(e=>`${tm(e.t)}  ${e.level==="info"?"":"["+e.level.toUpperCase()+"] "}${e.job?"("+e.job+") ":""}${e.msg}`).join("\n")||"(no events yet)";
  if(atBottom)el.scrollTop=el.scrollHeight;};
 $("#rn_err").onchange=drawLog;
 const tick=async _d=>{
  if(!$("#view-running").classList.contains("on")){removeEventListener("omt:jobs",_runL);removeEventListener("omt:jobs-error",_runE);_runL=_runE=null;return;}
  try{
   if(!_d)throw new Error("server not reachable");const d=_d;_runLastOk=Date.now();_runLast=d;
   const now=d.now,sy=d.sys||{},g=sy.gpu,r=sy.ram;
   $("#rn_srv").innerHTML=`🟢 Up since ${tm(d.boot)} (${dur(now-d.boot)}) · GPU ${d.gpu_busy?"<b>busy</b>":"idle"} · writer ${sy.writer_up?"🟢":"🔴"} · ComfyUI ${sy.comfy_up?"🟢":"🔴"}`;
   $("#rn_sys").innerHTML=(g?bar(`GPU memory (${esc(g.name)}, load ${g.util}%)`,g.mem_used,g.mem_total):"")
    +(r?bar("RAM",r.total-r.avail,r.total)+(r.swap_total?bar("Swap",r.swap_used,r.swap_total):""):"");
   $("#rn_now").innerHTML=d.running.length?d.running.map(j=>{
     const hb=now-(j.heartbeat||j.started),pct=j.total?Math.min(100,Math.round(100*(j.step||0)/j.total)):0;
     let eta="";if(j.step>0&&j.total){const e=_etaSeen[j.id];if(!e||j.step<e.s)_etaSeen[j.id]={s:j.step,t:now};
      else if(j.step>e.s){eta=` · ~${dur((now-e.t)/(j.step-e.s)*(j.total-j.step))} left`;}}
     const stuck=(j.phase==="denoising"&&hb>180)||(j.phase==="loading"&&hb>900)||(/ComfyUI/.test(j.phase||"")&&hb>240)||(j.phase==="decoding"&&hb>600);
     return `<div class="shot"><b>${esc(j.kind)}</b> · ${esc(j.model||"")}${j.size?" · "+j.size:""}${j.frames?" · "+j.frames+" frames":""}
      <div class="hint">started ${tm(j.started)} · running ${dur(now-j.started)} · <b>${esc(j.phase||"")}</b>${j.total&&j.phase==="denoising"?` · step ${j.step||0}/${j.total} (${pct}%)`:""}${eta}</div>
      <div class="bar"><i style="width:${j.phase==="denoising"||j.kind==="film"?pct:(j.phase==="decoding"?97:5)}%"></i></div>
      <div class="hint">${stuck?`⚠️ <b>no progress for ${dur(hb)}</b>. It may be stuck; the event log below shows the last thing it did.`:`last update ${dur(hb)} ago`}</div>
      ${j.prompt&&(OMTPriv.unlocked||!OMTPriv.hiding)?`<div class="hint" style="margin-top:4px">“${esc(j.prompt.slice(0,180))}”</div>`:""}${sentHtml(j)}
      ${j.preview?`<img src="${j.preview}" data-vw style="max-width:280px;margin-top:6px;border-radius:6px">`:""}
      ${/^(direct|write|rewrite|evolve)$/.test(j.kind)?"":`<div><button class="ghost" data-cancel="${j.id}" style="padding:2px 10px;margin-top:6px">✋ Cancel</button></div>`}</div>`;}).join("")
    :`<span class="hint">Nothing running right now.</span>`;
   $$("#rn_now [data-cancel]").forEach(b=>b.onclick=async()=>{b.disabled=true;b.textContent="cancelling…";const r=await post("/api/jobs/"+b.dataset.cancel+"/cancel",{});if(!r.ok)b.textContent=r.error;});
   wireSent("#rn_now");const ah=d.autohib||{};if(!$("#rn_hib")){$("#rn_sys").insertAdjacentHTML("afterend",`<div id="rn_hib" style="margin-top:8px"></div>`);}
   const ahEl=$("#rn_hib");if(!ahEl.dataset.wired||ahEl.dataset.k!==String(ah.enabled)+ah.minutes+ah.has_key){ahEl.dataset.wired=1;ahEl.dataset.k=String(ah.enabled)+ah.minutes+ah.has_key;
    ahEl.innerHTML=`<label style="display:inline-flex;gap:6px;align-items:center"><input type="checkbox" id="ah_on" style="width:auto" ${ah.enabled?"checked":""}> 💤 Auto-hibernate this machine after</label>
     <input id="ah_min" type="number" min="5" value="${ah.minutes||30}" style="width:70px;display:inline-block"> idle minutes
     <button class="ghost" id="ah_keep" style="padding:2px 10px">Keep awake 1h</button><div class="hint" id="ah_txt"></div>`;
    const upd=async b=>{await post("/api/autohib",b);};
    $("#ah_on").onchange=()=>upd({enabled:$("#ah_on").checked,minutes:+$("#ah_min").value||30});
    $("#ah_min").onchange=()=>upd({minutes:+$("#ah_min").value||30});
    $("#ah_keep").onclick=()=>upd({keep_minutes:60});}
   $("#ah_txt").textContent=!ah.has_key?"Needs the Hyperstack API key on the box first (see the setup note).":
    !ah.enabled?"Off: the machine stays on (and billing) until you hibernate it.":
    ah.busy?"A job is running, so the idle timer is paused.":
    `Idle ${dur(ah.idle_s)}. Hibernates in ${dur(ah.sleeps_in_s)}${ah.keep_until*1000>Date.now()?` (kept awake until ${tm(ah.keep_until)})`:""}. Resume it from the Hyperstack console.`;
   $("#rn_recent").innerHTML=d.recent.length?d.recent.map(j=>`<div style="padding:4px 0;border-bottom:1px solid rgba(127,127,127,.15)">${icon[j.status]||"•"} <b>${tm(j.started)}</b> · ${esc(j.kind)} · ${esc(j.model||"")} · ${j.finished?dur(j.finished-j.started):"—"}${j.seed!=null?` · seed ${j.seed}${j.seed_asked!=null?` (you asked ${j.seed_asked})`:""}`:""}${j.file?` · <a href="/out/${encodeURIComponent(j.file)}" target="_blank">open result</a>`:""}${j.error?`<div class="hint" style="color:#f87171">${esc(j.error.slice(0,300))}</div>`:""}${sentHtml(j)}</div>`).join(""):"No finished jobs yet.";wireSent("#rn_recent");
   const ev=await(await fetch("/api/events?since="+_evT,{cache:"no-store"})).json();
   if(ev.events.length){_evs=_evs.concat(ev.events).slice(-800);_evT=ev.events[ev.events.length-1].t;drawLog();}
  }catch(e){
   const ago=_runLastOk?dur((Date.now()-_runLastOk)/1000):"";
   const last=_runLast&&_runLast.running.length?` When last seen it was running <b>${esc(_runLast.running[0].kind)}</b> on ${esc(_runLast.running[0].model||"")}.`:"";
   $("#rn_srv").innerHTML=`🔴 <b>Can't reach the server${ago?` for ${ago}`:""}.</b> It may be restarting, have crashed, or the machine may be hibernated.${last} This page keeps retrying every 2s.`;
  }};
 drawLog();if(_runL){removeEventListener("omt:jobs",_runL);removeEventListener("omt:jobs-error",_runE);}
 _runL=e=>tick(e.detail);_runE=e=>{if(e.detail.fails>=1)tick(null);};addEventListener("omt:jobs",_runL);addEventListener("omt:jobs-error",_runE);
 if(window.omtJobs&&window.omtJobs.running&&window.omtJobs.sys)tick(window.omtJobs);if(window.omtJobsKick)omtJobsKick(0);
};
// the Activity tab: the ring turns with the job on the card, the badge counts what waits behind it
const waitingJob=j=>/^queued/i.test(j.phase||"");
addEventListener("omt:jobs",e=>{const run=e.detail.running.filter(j=>!/^(direct|write|rewrite|evolve|order|describe|fable|meld-write)$/.test(j.kind));UI.tabs({job:run.find(j=>!waitingJob(j))||null,waiting:run.filter(waitingJob).length});});
addEventListener("omt:jobs-error",()=>UI.tabs({job:null,waiting:0}));

// ---- boot ----
(async()=>{load();try{state.models=await(await fetch("/api/models",{cache:"no-store"})).json();}catch(e){state.models=[];}
 try{await castMigrate();}catch(e){}route();refreshLib();})();
