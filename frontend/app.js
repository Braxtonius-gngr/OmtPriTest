const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];

// ---- state (settings + cast persisted in localStorage; outputs in IndexedDB) ----
const DEF_SETTINGS={device:"cuda",dtype:"bf16",prefixOn:false,autoPrefix:"",rulesOn:false,required:[],banned:[],repoOverrides:{}};
const state={models:[],library:[],castIds:[],shots:[],writerIdea:"",settings:{...DEF_SETTINGS}};
function load(){try{const s=JSON.parse(localStorage.getItem("omt")||"{}");
 Object.assign(state.settings,s.settings||{});state.castIds=s.castIds||[];state.shots=s.shots||[];state.writerIdea=s.writerIdea||"";}catch(e){}}
function save(){try{localStorage.setItem("omt",JSON.stringify({settings:state.settings,castIds:state.castIds,shots:state.shots,writerIdea:state.writerIdea}));}catch(e){}}

// ---- IndexedDB library ----
let _db;
function db(){return _db||(_db=new Promise((ok,no)=>{const q=indexedDB.open("omt",1);
 q.onupgradeneeded=()=>q.result.createObjectStore("lib",{keyPath:"id",autoIncrement:true});
 q.onsuccess=()=>ok(q.result);q.onerror=()=>no(q.error);}));}
async function idbTx(mode,fn){const d=await db();return new Promise((ok,no)=>{const t=d.transaction("lib",mode);
 const r=fn(t.objectStore("lib"));t.oncomplete=()=>ok(r&&r.result);t.onerror=()=>no(t.error);});}
const idbAll=()=>idbTx("readonly",s=>s.getAll());
const idbPut=it=>idbTx("readwrite",s=>s.add({...it,ts:Date.now()}));
const idbDel=id=>idbTx("readwrite",s=>s.delete(id));

// ---- routing ----
function route(){let r=location.hash.replace(/^#\/?/,"")||"image";if(!render[r])r="image";
 $$(".view").forEach(v=>v.classList.remove("on"));$("#view-"+r).classList.add("on");
 $$("nav a").forEach(a=>a.classList.toggle("active",a.dataset.r===r));render[r]();}
addEventListener("hashchange",route);

const repoOf=m=>state.settings.repoOverrides[m.id]||m.repo_id;
const modelById=id=>state.models.find(m=>m.id===id);
function modelOpts(kind){return state.models.filter(m=>m.kind===kind)
 .map(m=>`<option value="${repoOf(m)}" data-id="${m.id}">${m.label}</option>`).join("")
 +`<option value="__custom__">— custom HF repo-id —</option>`;}
function selModel(sel){return modelById(sel.selectedOptions[0]?.dataset.id)||{};}
const onOff=on=>`<option value="1"${on?" selected":""}>on</option><option value="0"${on?"":" selected"}>off</option>`;
const seedsFrom=(single,batch)=>{const b=batch.split(",").map(s=>s.trim()).filter(Boolean).map(Number);
 return b.length?b:[single.trim()===""?Math.floor(Math.random()*2**31):+single];};
const post=async(u,b)=>(await fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)})).json();
// ---- per-model/goal AI rewrite (proxied to the big LLM via /api/rewrite) ----
async function aiRewrite(text,goal,md,btn,set){
 if(!text||text.trim().length<3)return alert("Type a rough prompt first, then AI rewrite.");
 const o=btn.textContent;btn.disabled=true;btn.textContent="rewriting…";
 try{const r=await post("/api/rewrite",{text,goal,model_label:(md&&md.label)||null,guidance:(md&&md.guidance)||null});
  if(!r.ok)throw new Error(r.error);set(r.text);}
 catch(e){alert("AI rewrite failed: "+e.message);}
 finally{btn.disabled=false;btn.textContent=o;}}
// inline maker/goal guidance for a model
const guideText=md=>(md&&md.guidance)?("💡 "+md.guidance):"";
const ipFields=md=>({ip_repo:md.ip_repo||null,ip_subfolder:md.ip_subfolder||null,ip_scale:md.ip_scale??null,
 ip_weight:md.ip_weight||null,ip_encoder:md.ip_encoder||null,cn_repo:md.cn_repo||null});
// reference-capable t2i models (edit mode or IP-Adapter)
const editModels=()=>state.models.filter(m=>m.kind==="t2i"&&m.ref_mode&&m.ref_mode!=="none");
const imgDims=b64=>new Promise(ok=>{const im=new Image();im.onload=()=>ok({w:im.width,h:im.height});im.onerror=()=>ok({w:1024,h:1024});im.src=b64;});
const r32=n=>Math.max(64,Math.round(n/32)*32);

// Live progress: poll /api/progress while a request runs; show "step i/N" + the server's preview image.
function live(busy,label){
 const job=Math.random().toString(36).slice(2),box=document.createElement("div");box.className="live";
 busy?.insertAdjacentElement("afterend",box);
 const PH={loading:"loading model…",decoding:"decoding…",done:"finishing…"};
 const tick=async()=>{try{const p=await(await fetch("/api/progress")).json();if(p.job!==job)return;
   const txt=p.phase==="denoising"?`step ${p.step}/${p.total||"?"}`:(PH[p.phase]||p.phase);
   if(busy)busy.textContent=`${label} — ${txt}`;
   if(p.preview){box.innerHTML=`<img src="${p.preview}"><div class="bar"><i style="width:${p.total?100*p.step/p.total:0}%"></i></div>`;}
  }catch(e){}};
 const iv=setInterval(tick,700);
 return{job,stop(){clearInterval(iv);box.remove();}};}
async function genImage(o,busy,label="working…"){
 const prefix=state.settings.prefixOn?state.settings.autoPrefix+" ":"";
 const body={...o,prompt:prefix+o.prompt};
 if(state.settings.rulesOn){const c=await post("/api/check",{prompt:body.prompt,required:state.settings.required,banned:state.settings.banned});
  if(!c.ok){alert("Rule check: "+c.issues.join(", "));return null;}}
 const L=live(busy,label);
 try{const r=await post("/api/image",{...body,job:L.job});if(!r.ok)throw new Error(r.error);return r;}finally{L.stop();}}
async function genVideo(o,busy,label="working…"){
 const L=live(busy,label);
 try{const r=await post("/api/video",{...o,job:L.job});if(!r.ok)throw new Error(r.error);return r;}finally{L.stop();}}
// ---- uploads: files -> library images (downscaled to ≤1536px, JPEG) ----
function readImg(file){return new Promise((ok,no)=>{const u=URL.createObjectURL(file),im=new Image();
 im.onload=()=>{const k=Math.min(1,1536/Math.max(im.width,im.height)),c=document.createElement("canvas");
  c.width=Math.round(im.width*k);c.height=Math.round(im.height*k);c.getContext("2d").drawImage(im,0,0,c.width,c.height);
  URL.revokeObjectURL(u);ok(c.toDataURL("image/jpeg",0.92));};
 im.onerror=()=>{URL.revokeObjectURL(u);no(new Error("can't read "+file.name));};im.src=u;});}
function uploadBtn(label="Upload images"){return `<label class="upl">${label}<input type="file" accept="image/*" multiple hidden></label>`;}
function wireUploads(root,after){$$(".upl input",root).forEach(inp=>inp.onchange=async()=>{
 const ids=[];for(const f of inp.files){try{ids.push(await idbPut({kind:"image",b64:await readImg(f),prompt:"(uploaded) "+f.name,seed:null}));}
  catch(e){alert(e.message);}}
 inp.value="";await refreshLib();after&&after(ids);});}

async function refreshLib(){$("#library").innerHTML=
 `<div class="card"><h2>Saved on this machine</h2><div class="hint">Add images to the film cast, or upload your own.</div>${uploadBtn()}<div id="libgrid" class="grid"></div></div>`;
 wireUploads($("#library"),()=>{const r=location.hash.replace(/^#\/?/,"")||"image";if(r==="image")window.redrawRefs?.();else if(r==="film")window.redrawCast?.();else if(render[r])render[r]();});
 state.library=await idbAll();state.library.sort((a,b)=>b.ts-a.ts);
 $("#libgrid").innerHTML=state.library.map(it=>`
  <div class="item">${it.kind==="video"?`<video src="${it.b64}" muted></video>`:`<img src="${it.b64}">`}
   <span class="tag">${it.kind}${state.castIds.includes(it.id)?" · cast":""}</span>
   ${it.kind==="image"?`<button class="ghost" style="position:absolute;bottom:6px;right:6px;padding:4px 8px" onclick="libAct(${it.id},'addcast')">+cast</button>`:""}
   <button style="position:absolute;bottom:34px;right:6px;padding:4px 8px" onclick="libAct(${it.id},'del')">✕</button></div>`).join("");}
window.libAct=async(id,a)=>{const it=state.library.find(x=>x.id===id);
 if(a==="del"){await idbDel(id);state.castIds=state.castIds.filter(x=>x!==id);save();}
 if(a==="addcast"&&it&&it.kind==="image"){
  if(state.castIds.includes(id))state.castIds.splice(state.castIds.indexOf(id),1);
  else if(state.castIds.length<4)state.castIds.push(id);save();}
 await refreshLib();const r=location.hash.replace(/^#\/?/,"")||"image";
 if(r==="image")window.redrawRefs?.();else if(r==="film")window.redrawCast?.();};

// ---- crop dialog: resolves to a JPEG data URL of the boxed area, or null if cancelled ----
function cropBox(src){return new Promise(done=>{
 const ov=document.createElement("div");ov.className="cropov";
 ov.innerHTML=`<div class="cropbar"><span>Drag a box around ONE person</span><button type="button" class="ghost" data-a="no">Cancel</button><button type="button" data-a="ok">Use crop</button></div>
  <div class="cropwrap"><img src="${src}"><div class="cropsel"></div></div>`;
 document.body.append(ov);
 const img=$("img",ov),sel=$(".cropsel",ov);let a=null,b=null;
 const pt=e=>{const r=img.getBoundingClientRect();return{x:Math.max(0,Math.min(r.width,e.clientX-r.left)),y:Math.max(0,Math.min(r.height,e.clientY-r.top))};};
 const paint=()=>{if(!a||!b)return;const x=Math.min(a.x,b.x),y=Math.min(a.y,b.y);
  Object.assign(sel.style,{display:"block",left:x+"px",top:y+"px",width:Math.abs(a.x-b.x)+"px",height:Math.abs(a.y-b.y)+"px"});};
 img.style.touchAction="none";img.draggable=false;
 img.onpointerdown=e=>{e.preventDefault();img.setPointerCapture(e.pointerId);a=pt(e);b=a;paint();};
 img.onpointermove=e=>{if(a&&e.buttons){b=pt(e);paint();}};
 const close=v=>{ov.remove();done(v);};
 $$("button",ov).forEach(btn=>btn.onclick=()=>{
  if(btn.dataset.a==="no")return close(null);
  if(!a||!b||Math.abs(a.x-b.x)<10||Math.abs(a.y-b.y)<10)return alert("drag a box first");
  const k=img.naturalWidth/img.getBoundingClientRect().width;
  const x=Math.min(a.x,b.x)*k,y=Math.min(a.y,b.y)*k,w=Math.abs(a.x-b.x)*k,h=Math.abs(a.y-b.y)*k;
  const c=document.createElement("canvas");c.width=Math.round(w);c.height=Math.round(h);
  c.getContext("2d").drawImage(img,x,y,w,h,0,0,c.width,c.height);
  close(c.toDataURL("image/jpeg",0.95));});});}

const render={};
function addRes(c,b64,kind){const d=document.createElement("div");d.className="item";
 d.innerHTML=`${kind==="video"?`<video src="${b64}" controls loop></video>`:`<img src="${b64}">`}`;c.prepend(d);}
function applyDefaults(m,ids){const d=m.defaults||{};for(const[k,el]of Object.entries(ids))if(d[k]!==undefined&&$(el))$(el).value=d[k];}

// ---- Image ----
render.image=()=>{$("#view-image").innerHTML=`
 <div class="card">
  <label>Model (text→image)</label><select id="im_model">${modelOpts("t2i")}</select>
  <label id="im_custwrap" style="display:none">Custom HF repo-id</label><input id="im_cust" placeholder="user/repo">
  <div id="im_refwrap"><label id="im_reflbl">Reference images</label>
   <div id="im_refs" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center"></div>
   <div id="im_i2wrap" style="display:none"><div class="row">
    <div><label>Follow strength (how hard to keep the reference picture; lower = more change)</label>
     <input id="im_i2s" type="number" step="0.05" min="0.1" max="1" value="0.55"></div></div></div>
  </div>
  <label>Prompt</label><textarea id="im_prompt"></textarea>
  <div class="row" style="align-items:center"><button class="ghost" id="im_rw" type="button">✨ AI rewrite for this model</button></div>
  <div id="im_guide" class="hint"></div>
  <label>Negative prompt (allowed)</label><input id="im_neg">
  <div class="row">
   <div><label>Width</label><input id="im_w" type="number" value="1024"></div>
   <div><label>Height</label><input id="im_h" type="number" value="1024"></div>
   <div><label>Steps</label><input id="im_steps" type="number" value="30"></div>
   <div><label>Guidance (CFG)</label><input id="im_cfg" type="number" step="0.1" value="5"></div></div>
  <div class="row">
   <div><label>Seed (blank=random)</label><input id="im_seed"></div>
   <div><label>Batch seeds (comma)</label><input id="im_batch" placeholder="101,202,303,404"></div>
   <div><label>LoRA repo-id / path</label><input id="im_lora"></div>
   <div><label>LoRA strength</label><input id="im_loras" type="number" step="0.05" value="0.75"></div></div>
  <div class="row">
   <div><label>Auto-prefix</label><select id="im_pfx">${onOff(state.settings.prefixOn)}</select></div>
   <div><label>Rules check</label><select id="im_rules">${onOff(state.settings.rulesOn)}</select></div></div>
  <button id="im_go">Make pictures</button> <span class="hint" id="im_busy"></span>
 </div>
 <div class="card"><h2>Character turnaround</h2>
  <div class="hint">Pick 1–3 photos of the SAME person (more angles = more accurate) → four clean angles (front, 3/4, back, T-pose) locked to that person, plus one combined sheet. Best accuracy: Qwen-Image 2.1 Omni (35-step), not the turbo.</div>
  <div id="tr_ref" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:10px"></div>
  <div class="hint">More than one person in a photo? Select it, tap <b>✂ Crop one person</b>, drag a box around that person, and the crop replaces it in your selection.</div>
  <button class="ghost" id="tr_crop" type="button">✂ Crop one person</button>
  <div class="row" style="margin-top:10px">
   <div><label>Model (reference-capable)</label><select id="tr_model">${editModels().map(m=>`<option value="${repoOf(m)}" data-id="${m.id}">${m.label}</option>`).join("")}</select></div>
   <div><label>Seed (blank=random)</label><input id="tr_seed" type="number" value="101"></div>
   <div><label>Combine into one sheet</label><select id="tr_sheet"><option value="1">yes</option><option value="0">no</option></select></div>
   <div><label>Match angles to the front view</label><select id="tr_mesh"><option value="0">no</option><option value="1">yes</option></select></div></div>
  <button id="tr_go">Make 4 angles</button> <span class="hint" id="tr_busy"></span>
  <div id="tr_res" class="grid"></div>
 </div>
 <div class="card"><h2>Remix / edit a picture</h2>
  <div class="hint">Edit the base picture. A preset or your own instruction. The source picture is OPTIONAL — add it only when you want to pull something from a second picture (then say so, e.g. "from picture 2").</div>
  <label>Base picture (the one to edit)</label><div id="rx_base" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center"></div>
  <label>Source picture (optional — take something from here)</label><div id="rx_src" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center"></div>
  <label>What to do</label><textarea id="rx_what"></textarea>
  <div id="rx_presets" class="hint">Presets: <button type="button" class="ghost" data-rp="nude">nude</button> <button type="button" class="ghost" data-rp="zoomout">zoom out</button> <button type="button" class="ghost" data-rp="zoomin">zoom in</button> <button type="button" class="ghost" data-rp="hideface">hide face</button> <button type="button" class="ghost" data-rp="showface">show face</button> <button type="button" class="ghost" data-rp="flaccid">flaccid</button> <button type="button" class="ghost" data-rp="erect">erect</button> <button type="button" class="ghost" data-rp="genitals2">genitals from pic 2</button> <button type="button" class="ghost" data-rp="clear">clear</button></div>
  <div class="row" style="align-items:center"><button class="ghost" id="rx_rw" type="button">✨ AI rewrite</button></div>
  <div id="rx_guide" class="hint"></div>
  <div class="row">
   <div><label>Keep base framing exactly</label><select id="rx_keep"><option value="1">yes</option><option value="0">no, new composition</option></select></div>
   <div><label>Model (reference-capable)</label><select id="rx_model">${editModels().map(m=>`<option value="${repoOf(m)}" data-id="${m.id}">${m.label}</option>`).join("")}</select></div>
   <div><label>Seed (blank=random)</label><input id="rx_seed" type="number" value="101"></div></div>
  <button id="rx_go">Remix</button> <span class="hint" id="rx_busy"></span>
  <div id="rx_res" class="grid"></div>
 </div>
 <div class="card"><h2>Results, newest first</h2><div id="im_res" class="grid"></div></div>`;
 const m=$("#im_model"),ids={width:"#im_w",height:"#im_h",steps:"#im_steps",guidance:"#im_cfg"};
 const refSel=new Set();
 // reference picker: shown for EVERY model. edit/ipadapter models use all refs;
 // "none" models use the FIRST ref as an img2img base picture (with follow strength).
 const drawRefs=()=>{const md=selModel(m);
  const lbl=md.ref_mode==="edit"?"Reference images (up to 4) — this model keeps the face/identity from them"
   :md.ref_mode==="ipadapter"?"Reference images (up to 4) — style and face via IP-Adapter"
   :"Reference pictures (up to 4) — this model edits the FIRST one as a base picture; use follow strength below";
  $("#im_reflbl").textContent=lbl;
  $("#im_guide").textContent=guideText(md);
  $("#im_i2wrap").style.display=(md.ref_mode==="none"&&refSel.size>0)?"block":"none";
  const imgs=state.library.filter(i=>i.kind==="image");
  $("#im_refs").innerHTML=imgs.map(i=>`<img class="thumb${refSel.has(i.id)?" sel":""}" data-id="${i.id}" src="${i.b64}">`).join("")+uploadBtn("Upload");
  $$("#im_refs .thumb").forEach(t=>t.onclick=()=>{const id=+t.dataset.id;
   if(refSel.has(id))refSel.delete(id);else if(refSel.size<4)refSel.add(id);else return alert("max 4 reference images");drawRefs();});
  wireUploads($("#im_refs"),ids=>{for(const id of ids)if(refSel.size<4)refSel.add(id);drawRefs();});};
 m.onchange=()=>{$("#im_custwrap").style.display=m.value==="__custom__"?"block":"none";applyDefaults(selModel(m),ids);drawRefs();};
 window.redrawRefs=drawRefs;
 $("#im_rw").onclick=()=>aiRewrite($("#im_prompt").value,"image",selModel(m),$("#im_rw"),t=>{$("#im_prompt").value=t;});
 applyDefaults(selModel(m),ids);refreshLib().then(drawRefs);
 // refs in the order the user picked them (the first pick is the dominant one)
 const pickedRefs=()=>[...refSel].map(id=>state.library.find(i=>i.id===id)).filter(Boolean).map(i=>i.b64);
 $("#im_go").onclick=async()=>{
  state.settings.prefixOn=$("#im_pfx").value=="1";state.settings.rulesOn=$("#im_rules").value=="1";save();
  const repo=m.value==="__custom__"?$("#im_cust").value:m.value;if(!repo)return alert("pick or type a repo-id");
  const md=m.value==="__custom__"?{}:selModel(m);
  const base={repo_id:repo,model_id:md.id||null,prompt:$("#im_prompt").value,negative_prompt:$("#im_neg").value,
   width:+$("#im_w").value,height:+$("#im_h").value,steps:+$("#im_steps").value,
   guidance:+$("#im_cfg").value,device:state.settings.device,dtype:state.settings.dtype,
   lora:$("#im_lora").value||null,lora_scale:$("#im_lora").value?+$("#im_loras").value:null,
   ref_mode:"none",...ipFields(md)};
  const refs=pickedRefs();
  if(refs.length){
   if(md.ref_mode==="edit"||md.ref_mode==="ipadapter"){base.ref_mode=md.ref_mode;base.reference_images=refs;}
   else{base.init_image=refs[0];base.img2img_strength=+$("#im_i2s").value||0.55;}}
  const btn=$("#im_go");btn.disabled=true;
  try{for(const seed of seedsFrom($("#im_seed").value,$("#im_batch").value)){
    $("#im_busy").textContent=`working… seed ${seed}`;
    const r=await genImage({...base,seed},$("#im_busy"),`seed ${seed}`);if(!r)break;
    addRes($("#im_res"),r.image,"image");await idbPut({kind:"image",b64:r.image,prompt:base.prompt,seed});}
   $("#im_busy").textContent="done";}
  catch(e){$("#im_busy").textContent="error: "+e.message;}
  finally{btn.disabled=false;refreshLib();}};
 // ---- turnaround ----
 // Lay the angle shots side by side on one white canvas (one reference image for edit models and the cast).
 const trSheet=async(b64s)=>{const load=(b,k)=>new Promise((ok,no)=>{const i=new Image(),t=setTimeout(()=>no(new Error(`angle ${k+1} did not load`)),20000);
   i.onload=()=>{clearTimeout(t);ok(i);};i.onerror=()=>{clearTimeout(t);no(new Error(`angle ${k+1} is not a readable image`));};i.src=b;});
  const ims=await Promise.all(b64s.map(load));
  const h=Math.min(...ims.map(i=>i.naturalHeight)),w=Math.max(...ims.map(i=>Math.round(i.naturalWidth*h/i.naturalHeight))),gap=16;
  const cols=ims.length>2?2:ims.length,rows=Math.ceil(ims.length/cols);
  const c=document.createElement("canvas");c.width=cols*w+gap*(cols+1);c.height=rows*h+gap*(rows+1);
  const g=c.getContext("2d");g.fillStyle="#fff";g.fillRect(0,0,c.width,c.height);
  ims.forEach((im,k)=>{const iw=Math.round(im.naturalWidth*h/im.naturalHeight),cx=gap+(k%cols)*(w+gap),cy=gap+Math.floor(k/cols)*(h+gap);
   g.drawImage(im,cx+(w-iw)/2,cy,iw,h);});
  return c.toDataURL("image/jpeg",0.92);};
 const TR_POS=["front view: the person stands facing the camera straight on, arms relaxed at the sides",
  "three-quarter view: rotate the person about 45 degrees to their left, so one shoulder is nearer the camera and the face is seen at three-quarter angle",
  "back view: rotate the person 180 degrees so we see their back, the back of the head and the backs of the legs; the face is NOT visible",
  "T-pose: the person faces the camera with both arms raised straight out to the sides at shoulder height, palms down, feet shoulder-width apart"];
 let trRefs=[];   // up to 3 photos of one person
 const drawTR=()=>{const imgs=state.library.filter(i=>i.kind==="image");
  $("#tr_ref").innerHTML=imgs.map(i=>`<img class="thumb${trRefs.includes(i.id)?" sel":""}" data-tid="${i.id}" src="${i.b64}">`).join("")+uploadBtn("Upload");
  $$("#tr_ref .thumb").forEach(t=>t.onclick=()=>{const id=+t.dataset.tid;
   if(trRefs.includes(id))trRefs=trRefs.filter(x=>x!==id);else if(trRefs.length<3)trRefs.push(id);else alert("3 photos max");drawTR();});
  wireUploads($("#tr_ref"),ids=>{for(const id of ids)if(trRefs.length<3&&!trRefs.includes(id))trRefs.push(id);drawTR();});};
 drawTR();
 // Crop one person: drag a box on the last selected photo; the crop is saved to the library and swapped into the selection.
 $("#tr_crop").onclick=async()=>{const id=trRefs[trRefs.length-1],it=state.library.find(i=>i.id===id);
  if(!it)return alert("select the photo to crop first");
  const out=await cropBox(it.b64);if(!out)return;
  const nid=await idbPut({kind:"image",b64:out,prompt:"cropped person"});
  trRefs[trRefs.length-1]=nid;await refreshLib();drawTR();};
 {const o=[...$("#tr_model").options].find(o=>o.dataset.id==="qwen-omni-35");if(o)o.selected=true;}
 // One run's settings, kept so a single angle can be redone later with the same person and model.
 let trRun=null;
 const TR_NAME=["1 front","2 three-quarter","3 back","4 T-pose"];
 const trAngle=async(k,seed,busy)=>{const {photos,md,mesh,shots}=trRun,d=md.defaults||{};
  const front=mesh&&k>0&&shots[0]?[shots[0]]:[],refs=[...photos,...front],n=photos.length;
  const who=n>1?`the person shown in reference images 1 to ${n} (all the same person)`:"the person in reference image 1";
  const anchor=front.length?` Reference image ${n+1} is a front view of this person: use it only for identity, not for pose.`:"";
  const prompt=`Change the pose and camera angle to a ${TR_POS[k]}. This new angle is required: do not copy the pose or framing of the reference images. Photorealistic, full body of exactly ${who}: identical face and facial features, identical eye shape and color, nose, lips, jawline and ears, identical skin tone, skin texture and any marks or tattoos, identical hair color, length and style, identical height, build and body proportions. Do not beautify, idealize, age or change the person.${anchor} Plain solid white background, even soft studio light, whole body in frame head to feet, sharp focus, no text, no watermark.`;
  const r=await genImage({repo_id:trRun.repo,model_id:md.id,prompt,
   width:896,height:1152,steps:d.steps||30,guidance:d.guidance??4,seed,
   device:state.settings.device,dtype:state.settings.dtype,
   ref_mode:"edit",reference_images:refs,...ipFields(md)},busy,`${TR_NAME[k]}`);
  if(r)await idbPut({kind:"image",b64:r.image,prompt:"turnaround "+TR_POS[k],seed});
  return r&&r.image;};
 // Draw the 4 angle tiles (each with a redo button) and the combined sheet under them.
 const trDraw=()=>{const el=$("#tr_res");el.innerHTML="";
  trRun.shots.forEach((b64,k)=>{if(!b64)return;const d=document.createElement("div");d.className="item";
   d.innerHTML=`<img src="${b64}"><div class="tag">${TR_NAME[k]}</div><button class="redo" type="button">↻ redo</button>`;
   $(".redo",d).onclick=()=>trRedo(k);el.append(d);});
  if(trRun.sheet){const d=document.createElement("div");d.className="item wide";
   d.innerHTML=`<img src="${trRun.sheet}"><div class="tag">combined sheet</div>`;el.append(d);}};
 const trMakeSheet=async()=>{if($("#tr_sheet").value!=="1"||trRun.shots.filter(Boolean).length<TR_POS.length)return;
  $("#tr_busy").textContent="combining the 4 angles into one sheet…";
  trRun.sheet=await trSheet(trRun.shots);
  await idbPut({kind:"image",b64:trRun.sheet,prompt:"turnaround sheet (4 angles)",seed:trRun.seed});};
 const trBusy=on=>{$("#tr_go").disabled=on;$$("#tr_res .redo").forEach(b=>b.disabled=on);};
 // Redo one angle with a fresh seed (the other angles and the person stay as they are), then rebuild the sheet.
 const trRedo=async(k)=>{if(!trRun)return;trBusy(true);
  const seed=Math.floor(Math.random()*2**31);
  try{const img=await trAngle(k,seed,$("#tr_busy"));
   if(img){trRun.shots[k]=img;trRun.sheet=null;await trMakeSheet();trDraw();
    $("#tr_busy").textContent=`${TR_NAME[k]} redone (seed ${seed}); sheet updated`;}}
  catch(e){$("#tr_busy").textContent="error: "+e.message;}
  finally{trBusy(false);refreshLib();}};
 $("#tr_go").onclick=async()=>{const photos=trRefs.map(id=>state.library.find(i=>i.id===id)).filter(Boolean).map(i=>i.b64);if(!photos.length)return alert("pick 1–3 photos of the person");
  const md=selModel($("#tr_model"));if(!md.id)return alert("pick a reference-capable model");
  const sv=$("#tr_seed").value.trim(),seed=sv===""?Math.floor(Math.random()*2**31):+sv;
  trRun={photos,md,repo:$("#tr_model").value,mesh:$("#tr_mesh").value==="1",seed,shots:[],sheet:null};
  $("#tr_res").innerHTML="";trBusy(true);
  try{for(let k=0;k<TR_POS.length;k++){
    $("#tr_busy").textContent=`angle ${k+1}/4 — ${TR_NAME[k]}…`;
    const img=await trAngle(k,seed+k,$("#tr_busy"));if(!img)break;
    trRun.shots[k]=img;trDraw();}
   try{await trMakeSheet();trDraw();}
   catch(e){$("#tr_busy").textContent="4 angles saved, but the sheet failed: "+e.message;return;}
   $("#tr_busy").textContent="done — tap ↻ redo on any bad angle; the sheet at the bottom updates itself";}
  catch(e){$("#tr_busy").textContent="error: "+e.message;}
  finally{trBusy(false);refreshLib();}};
 // ---- remix ----
 let rxBase=null,rxSrc=null,rxC=null;   // rxC = base picture dimensions (canvas matches it to keep framing)
 const drawRX=(which)=>{const el=$(which==="b"?"#rx_base":"#rx_src");
  const sel=which==="b"?rxBase:rxSrc;
  const imgs=state.library.filter(i=>i.kind==="image"&&i.id!==sel);
  el.innerHTML=imgs.map(i=>`<img class="thumb${sel===i.id?" sel":""}" data-rid="${i.id}" src="${i.b64}">`).join("")+uploadBtn("Upload");
  $$(".thumb",el).forEach(t=>t.onclick=async()=>{
   if(which==="b"){rxBase=rxBase===+t.dataset.rid?null:+t.dataset.rid;
    const it=state.library.find(i=>i.id===rxBase);
    rxC=it?await imgDims(it.b64):null;drawRX("b");drawRX("s");}
   else{rxSrc=rxSrc===+t.dataset.rid?null:+t.dataset.rid;drawRX("s");drawRX("b");}});
  wireUploads(el,ids=>{if(ids.length){if(which==="b"&&!rxBase)rxBase=ids[0];if(which==="s"&&!rxSrc)rxSrc=ids[0];}drawRX("b");drawRX("s");});};
 drawRX("b");drawRX("s");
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
 const rxGuide=()=>$("#rx_guide").textContent=guideText(selModel($("#rx_model")));
 $("#rx_model").addEventListener("change",rxGuide);rxGuide();
 $("#rx_rw").onclick=()=>aiRewrite($("#rx_what").value,"edit",selModel($("#rx_model")),$("#rx_rw"),t=>{$("#rx_what").value=t;});
 $("#rx_go").onclick=async()=>{
  const b=state.library.find(i=>i.id===rxBase),s=state.library.find(i=>i.id===rxSrc);
  if(!b)return alert("pick the base picture");
  const what=$("#rx_what").value.trim();if(!what)return alert("say what to do (or tap a preset)");
  const md=selModel($("#rx_model"));if(!md.id)return alert("pick a reference-capable model");
  const d=md.defaults||{},keep=$("#rx_keep").value=="1";
  const prompt=(keep?"Keep the exact composition, camera angle, framing and layout of the first image. ":"")
   +(s?"Using the second image, do this: "+what+" Keep everything else in the first image unchanged.":what);
  const seed=+$("#rx_seed").value||Math.floor(Math.random()*2**31);
  const bw=rxC?r32(Math.min(rxC.w,1536)):(d.width||1024),bh=rxC?r32(Math.min(rxC.h,1536)):(d.height||1024);
  const btn=$("#rx_go");btn.disabled=true;$("#rx_busy").textContent="working…";
  try{const r=await genImage({repo_id:$("#rx_model").value,model_id:md.id,prompt,
    width:bw,height:bh,steps:d.steps||30,guidance:d.guidance??4,seed,
    device:state.settings.device,dtype:state.settings.dtype,
    ref_mode:"edit",reference_images:s?[b.b64,s.b64]:[b.b64],...ipFields(md)},$("#rx_busy"),"remix");
   if(r){addRes($("#rx_res"),r.image,"image");await idbPut({kind:"image",b64:r.image,prompt:"remix: "+what,seed});
    $("#rx_busy").textContent="done";}}
  catch(e){$("#rx_busy").textContent="error: "+e.message;}
  finally{btn.disabled=false;refreshLib();}};};

// ---- Image → Video ----
function vidForm(p,srcPicker){return `
  <label>Model (image→video)</label><select id="${p}_model">${modelOpts("i2v")}</select>
  <label id="${p}_custwrap" style="display:none">Custom HF repo-id</label><input id="${p}_cust" placeholder="user/repo">
  ${srcPicker}
  <label>Motion prompt</label><textarea id="${p}_prompt"></textarea>
  <div class="row" style="align-items:center"><button class="ghost" id="${p}_rw" type="button">✨ AI rewrite motion</button></div>
  <div id="${p}_guide" class="hint"></div>
  <label>Negative prompt (allowed)</label><input id="${p}_neg">
  <div class="row">
   <div><label>Width</label><input id="${p}_w" type="number" value="1024"></div>
   <div><label>Height</label><input id="${p}_h" type="number" value="576"></div>
   <div><label>Frames</label><input id="${p}_nf" type="number" value="81"></div>
   <div><label>FPS</label><input id="${p}_fps" type="number" value="16"></div></div>
  <div class="row">
   <div><label>Steps</label><input id="${p}_steps" type="number" value="30"></div>
   <div><label>Guidance (CFG)</label><input id="${p}_cfg" type="number" step="0.1" value="5"></div>
   <div><label>Seed (blank=random)</label><input id="${p}_seed"></div>
   <div><label>LoRA repo-id / path</label><input id="${p}_lora"></div>
   <div><label>LoRA strength</label><input id="${p}_loras" type="number" step="0.05" value="0.75"></div></div>`;}
function vidWire(p){const m=$(`#${p}_model`),ids={width:`#${p}_w`,height:`#${p}_h`,num_frames:`#${p}_nf`,fps:`#${p}_fps`,steps:`#${p}_steps`,guidance:`#${p}_cfg`};
 const fill=()=>{$(`#${p}_custwrap`).style.display=m.value==="__custom__"?"block":"none";applyDefaults(selModel(m),ids);
  const g=$(`#${p}_guide`);if(g)g.textContent=guideText(selModel(m));};
 m.onchange=fill;fill();
 const rw=$(`#${p}_rw`);if(rw)rw.onclick=()=>aiRewrite($(`#${p}_prompt`).value,"motion",selModel(m),rw,t=>{$(`#${p}_prompt`).value=t;});}
function vidBody(p,image){const m=$(`#${p}_model`);const custom=m.value==="__custom__";
 const repo=custom?$(`#${p}_cust`).value:m.value;const lora=$(`#${p}_lora`).value||null;
 return {repo_id:repo,model_id:custom?null:(selModel(m).id||null),prompt:$(`#${p}_prompt`).value,image,negative_prompt:$(`#${p}_neg`).value,
  width:+$(`#${p}_w`).value,height:+$(`#${p}_h`).value,num_frames:+$(`#${p}_nf`).value,fps:+$(`#${p}_fps`).value,
  steps:+$(`#${p}_steps`).value,guidance:+$(`#${p}_cfg`).value,seed:seedsFrom($(`#${p}_seed`).value,"")[0],
  device:state.settings.device,dtype:state.settings.dtype,lora,lora_scale:lora?+$(`#${p}_loras`).value:null};}

render.video=async()=>{await refreshLib();const imgs=state.library.filter(i=>i.kind==="image");
 $("#view-video").innerHTML=`<div class="card">${vidForm("vd",`
  <label>Source image (from your library)</label>
  <div id="vd_src" style="display:flex;flex-wrap:wrap;gap:8px">${imgs.map(i=>`<img class="thumb" data-id="${i.id}" src="${i.b64}">`).join("")}${uploadBtn("Upload")}</div>`)}
  <button id="vd_go">Make video</button> <span class="hint" id="vd_busy"></span></div>
 <div class="card"><h2>Results, newest first</h2><div id="vd_res" class="grid"></div></div>`;
 vidWire("vd");let src=null;
 wireUploads($("#vd_src"),()=>render.video());
 $$("#vd_src .thumb").forEach(t=>t.onclick=()=>{$$("#vd_src .thumb").forEach(x=>x.classList.remove("sel"));t.classList.add("sel");src=+t.dataset.id;});
 $("#vd_go").onclick=async()=>{const it=state.library.find(i=>i.id===src);if(!it)return alert("pick a source image");
  const body=vidBody("vd",it.b64);if(!body.repo_id)return alert("pick or type a repo-id");
  const btn=$("#vd_go");btn.disabled=true;$("#vd_busy").textContent="working… (video takes a while)";
  try{const r=await genVideo(body,$("#vd_busy"),"video");addRes($("#vd_res"),r.video,"video");
   await idbPut({kind:"video",b64:r.video,prompt:body.prompt,seed:body.seed});$("#vd_busy").textContent="done";}
  catch(e){$("#vd_busy").textContent="error: "+e.message;}
  finally{btn.disabled=false;refreshLib();}};};

// ---- Film: cast (≤4 reference images) reused across every shot + script writer ----
render.film=async()=>{await refreshLib();
 const cast=()=>state.castIds.map(id=>state.library.find(i=>i.id===id)).filter(Boolean);
 $("#view-film").innerHTML=`
 <div class="card"><h2>Cast</h2>
  <div class="hint">Tap a picture to add or remove it from the cast (max 4). Every shot uses the cast as references.</div>
  <div id="fm_cast" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px"></div>
  <label>Image model for shots (reference-capable)</label><select id="fm_model">${editModels().map(m=>`<option data-id="${m.id}" value="${repoOf(m)}">${m.label}</option>`).join("")}</select>
  <div class="row"><div><label>Seed</label><input id="fm_seed" type="number" value="101"></div>
   <div><label>LoRA repo-id / path</label><input id="fm_lora"></div>
   <div><label>LoRA strength</label><input id="fm_loras" type="number" step="0.05" value="0.75"></div></div></div>
 <div class="card"><h2>Script writer</h2>
  <div class="hint">Write your idea in 1–3 sentences. The writer (a big LLM) turns it into a shot list. Then edit any shot's prompt and render.</div>
  <label>Your idea</label><textarea id="fm_idea">${state.writerIdea}</textarea>
  <div class="row"><div><label>Number of shots</label><input id="fm_n" type="number" value="6" min="1" max="20"></div>
   <div><label>&nbsp;</label><button id="fm_write">Write script</button></div></div>
  <span class="hint" id="fm_wbusy"></span></div>
 <div class="card"><h2>Video settings for shots</h2>${vidForm("fv","")}</div>
 <div class="card"><h2>Shots</h2><div id="fm_shots"></div><button class="ghost" id="fm_add">+ shot</button></div>`;
 vidWire("fv");
 const shotsEl=$("#fm_shots");
 shotsEl.innerHTML=state.shots.map((s,i)=>`<div class="shot"><h3>Shot ${i+1}</h3>
  <label>Scene prompt</label><textarea data-i="${i}" data-f="prompt">${s.prompt||""}</textarea>
  <div class="hint">Presets: <button type="button" class="ghost" data-sp="nude" data-i="${i}">nude</button> <button type="button" class="ghost" data-sp="zoomin" data-i="${i}">zoom in</button> <button type="button" class="ghost" data-sp="zoomout" data-i="${i}">zoom out</button></div>
  <label>Motion prompt</label><input data-i="${i}" data-f="motion" value="${(s.motion||"").replace(/"/g,"&quot;")}">
  <button data-act="img" data-i="${i}">Render still</button> <button data-act="vid" data-i="${i}" ${s.image?"":"disabled"}>Animate</button>
  <button class="ghost" data-act="del" data-i="${i}">Remove</button> <span class="hint" id="fm_busy${i}"></span>
  <div class="grid">${s.image?`<div class="item"><img src="${s.image}"></div>`:""}${s.video?`<div class="item"><video src="${s.video}" controls loop></video></div>`:""}</div></div>`).join("");
 $$("[data-f]",shotsEl).forEach(el=>el.oninput=()=>{state.shots[+el.dataset.i][el.dataset.f]=el.value;save();});
 // per-shot presets: append to that shot's scene prompt (they combine)
 const SHOT_PRESETS={nude:"the person is completely nude, no clothing",zoomin:"tighter crop, closer on the subject",zoomout:"wider framing, more of the scene visible"};
 $$("[data-sp]",shotsEl).forEach(b=>b.onclick=()=>{const i=+b.dataset.i,cur=state.shots[i].prompt||"";
  state.shots[i].prompt=(cur.trim()?cur.replace(/[.,\s]+$/,"")+", ":"")+SHOT_PRESETS[b.dataset.sp];
  const ta=shotsEl.querySelector(`textarea[data-f="prompt"][data-i="${i}"]`);if(ta)ta.value=state.shots[i].prompt;save();});
 $("#fm_add").onclick=()=>{state.shots.push({prompt:"",motion:""});save();render.film();};
 $$("[data-act]",shotsEl).forEach(b=>b.onclick=async()=>{const i=+b.dataset.i,s=state.shots[i],busy=$("#fm_busy"+i);
  if(b.dataset.act==="del"){state.shots.splice(i,1);save();return render.film();}
  b.disabled=true;busy.textContent="working…";
  try{if(b.dataset.act==="img"){const m=$("#fm_model"),md=selModel(m);if(!md.id)throw new Error("no reference-capable model");
    const d=md.defaults||{},lora=$("#fm_lora").value||null,c=cast();
    const r=await genImage({repo_id:m.value,model_id:md.id,prompt:s.prompt,width:d.width||1024,height:d.height||1024,steps:d.steps||30,
     guidance:d.guidance??5,seed:+$("#fm_seed").value,device:state.settings.device,dtype:state.settings.dtype,
     lora,lora_scale:lora?+$("#fm_loras").value:null,
     reference_images:c.length?c.map(x=>x.b64):null,ref_mode:c.length?md.ref_mode:"none",...ipFields(md)},busy,"still");
    if(!r)return;s.image=r.image;s.video=null;await idbPut({kind:"image",b64:r.image,prompt:s.prompt,seed:r.seed});}
   else{const body=vidBody("fv",s.image);body.prompt=s.motion||s.prompt;
    const r=await genVideo(body,busy,"animating");s.video=r.video;await idbPut({kind:"video",b64:r.video,prompt:body.prompt,seed:body.seed});}
   save();render.film();}
  catch(e){busy.textContent="error: "+e.message;b.disabled=false;}});
 // cast picker (local redraw only, so scroll position is kept)
 const drawCast=()=>{const imgs=state.library.filter(i=>i.kind==="image");
  $("#fm_cast").innerHTML=imgs.map(i=>`<img class="thumb${state.castIds.includes(i.id)?" sel":""}" data-cid="${i.id}" src="${i.b64}">`).join("")
  +(imgs.length?"":'<span class="hint">No pictures yet — upload in the library below.</span>');
  $$("#fm_cast .thumb").forEach(t=>t.onclick=()=>{const id=+t.dataset.cid;
   if(state.castIds.includes(id))state.castIds.splice(state.castIds.indexOf(id),1);
   else if(state.castIds.length<4)state.castIds.push(id);else return alert("max 4 cast members");
   save();drawCast();refreshLib();});};
 window.redrawCast=drawCast;drawCast();
 $("#fm_write").onclick=async()=>{
  const idea=$("#fm_idea").value.trim();if(!idea)return alert("write your idea first");
  state.writerIdea=idea;save();
  const btn=$("#fm_write");btn.disabled=true;$("#fm_wbusy").textContent="writing… (the LLM thinks for a bit)";
  try{const r=await post("/api/write",{idea,shots:+$("#fm_n").value||6});
   if(!r.ok)throw new Error(r.error||"writer failed");
   state.shots=r.shots.map(s=>({prompt:s.prompt,motion:s.motion,image:null,video:null}));
   save();$("#fm_wbusy").textContent="script ready — edit any shot, then render";render.film();}
  catch(e){$("#fm_wbusy").textContent="error: "+e.message;}
  finally{btn.disabled=false;}};};

// ---- Models & Settings ----
render.settings=()=>{const s=state.settings;
 $("#view-settings").innerHTML=`
 <div class="card"><h2>Runtime</h2><div class="row">
  <div><label>Device</label><select id="st_dev">${["cuda","cpu"].map(v=>`<option${s.device===v?" selected":""}>${v}</option>`).join("")}</select></div>
  <div><label>Dtype</label><select id="st_dt">${["bf16","fp16","fp32"].map(v=>`<option${s.dtype===v?" selected":""}>${v}</option>`).join("")}</select></div></div></div>
 <div class="card"><h2>Prompt helpers</h2>
  <label>Auto-prefix (prepended to image prompts when on)</label><textarea id="st_pfx">${s.autoPrefix}</textarea>
  <div class="row"><div><label>Auto-prefix</label><select id="st_pfxon">${onOff(s.prefixOn)}</select></div>
   <div><label>Rules check</label><select id="st_rules">${onOff(s.rulesOn)}</select></div></div>
  <label>Required words (comma)</label><input id="st_req" value="${s.required.join(", ")}">
  <label>Banned words (comma)</label><input id="st_ban" value="${s.banned.join(", ")}"></div>
 <div class="card"><h2>Models</h2><div class="hint">Override repo-ids here. Entries still on a <code>your-user/…</code> placeholder are marked.</div>
  ${state.models.map(m=>`<label>${m.label} <span class="hint">(${m.kind}${repoOf(m).startsWith("your-user/")?" · placeholder":""})</span></label>
   <input data-mid="${m.id}" value="${repoOf(m)}" placeholder="${m.repo_id}">`).join("")}</div>
 <button id="st_save">Save</button> <span class="hint" id="st_ok"></span>`;
 $("#st_save").onclick=()=>{const list=v=>v.split(",").map(x=>x.trim()).filter(Boolean);
  Object.assign(s,{device:$("#st_dev").value,dtype:$("#st_dt").value,autoPrefix:$("#st_pfx").value,
   prefixOn:$("#st_pfxon").value=="1",rulesOn:$("#st_rules").value=="1",required:list($("#st_req").value),banned:list($("#st_ban").value)});
  s.repoOverrides={};$$("[data-mid]").forEach(el=>{const m=modelById(el.dataset.mid);const v=el.value.trim();if(v&&v!==m.repo_id)s.repoOverrides[m.id]=v;});
  save();render.settings();$("#st_ok").textContent="saved";};};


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
   const atEnd=el.scrollTop+el.clientHeight>=el.scrollHeight-20;el.textContent=l.lines.join("");if(atEnd)el.scrollTop=el.scrollHeight;
  }catch(e){$("#bx_stat").innerHTML=`<b style="color:#e07a7a">server not answering</b> (restarting, or the VM/Tailscale is down)`;}}
 async function act(path,confirmMsg){if(confirmMsg&&!confirm(confirmMsg))return;msg("…");
  try{const r=await(await fetch("/api/box/"+path,{method:"POST"})).json();msg(r.msg);}catch(e){msg("sent; server went down to restart");}
  setTimeout(refresh,1500);}
 $("#bx_ref").onclick=refresh;
 $("#bx_free").onclick=()=>act("free");
 $("#bx_rst").onclick=()=>act("restart","Restart the server? Any running generation is lost.");
 $("#bx_upd").onclick=()=>act("update","Pull the latest code and restart?");
 clearInterval(_boxTimer);_boxTimer=setInterval(refresh,5000);refresh();};

// ---- boot ----
(async()=>{load();try{state.models=await(await fetch("/api/models")).json();}catch(e){state.models=[];}
 route();refreshLib();})();
