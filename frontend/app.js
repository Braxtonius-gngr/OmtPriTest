const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];

// ---- state (settings + cast persisted in localStorage; outputs in IndexedDB) ----
const DEF_SETTINGS={device:"cuda",dtype:"bf16",prefixOn:false,autoPrefix:"",rulesOn:false,required:[],banned:[],repoOverrides:{}};
const state={models:[],library:[],castIds:[],shots:[],settings:{...DEF_SETTINGS}};
function load(){try{const s=JSON.parse(localStorage.getItem("omt")||"{}");
 Object.assign(state.settings,s.settings||{});state.castIds=s.castIds||[];state.shots=s.shots||[];}catch(e){}}
function save(){try{localStorage.setItem("omt",JSON.stringify({settings:state.settings,castIds:state.castIds,shots:state.shots}));}catch(e){}}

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
const ipFields=md=>({ip_repo:md.ip_repo||null,ip_subfolder:md.ip_subfolder||null,ip_scale:md.ip_scale??null,
 ip_weight:md.ip_weight||null,ip_encoder:md.ip_encoder||null,cn_repo:md.cn_repo||null});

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
 wireUploads($("#library"),()=>{const r=location.hash.replace(/^#\/?/,"")||"image";if(r==="image")window.redrawRefs?.();else if(render[r])render[r]();});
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
 await refreshLib();if(location.hash.startsWith("#/film"))render.film();};

const render={};
function addRes(c,b64,kind){const d=document.createElement("div");d.className="item";
 d.innerHTML=`${kind==="video"?`<video src="${b64}" controls loop></video>`:`<img src="${b64}">`}`;c.prepend(d);}
function applyDefaults(m,ids){const d=m.defaults||{};for(const[k,el]of Object.entries(ids))if(d[k]!==undefined&&$(el))$(el).value=d[k];}

// ---- Image ----
render.image=()=>{$("#view-image").innerHTML=`
 <div class="card">
  <label>Model (text→image)</label><select id="im_model">${modelOpts("t2i")}</select>
  <label id="im_custwrap" style="display:none">Custom HF repo-id</label><input id="im_cust" placeholder="user/repo">
  <div id="im_refwrap" style="display:none"><label>Reference images (up to 4; this model keeps faces/identity from them)</label>
   <div id="im_refs" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center"></div></div>
  <label>Prompt</label><textarea id="im_prompt"></textarea>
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
 <div class="card"><h2>Results, newest first</h2><div id="im_res" class="grid"></div></div>`;
 const m=$("#im_model"),ids={width:"#im_w",height:"#im_h",steps:"#im_steps",guidance:"#im_cfg"};
 const refSel=new Set();
 const drawRefs=()=>{const md=selModel(m),on=!!md.ref_mode&&md.ref_mode!=="none";$("#im_refwrap").style.display=on?"block":"none";
  const imgs=state.library.filter(i=>i.kind==="image");
  $("#im_refs").innerHTML=imgs.map(i=>`<img class="thumb${refSel.has(i.id)?" sel":""}" data-id="${i.id}" src="${i.b64}">`).join("")+uploadBtn("Upload");
  $$("#im_refs .thumb").forEach(t=>t.onclick=()=>{const id=+t.dataset.id;
   if(refSel.has(id))refSel.delete(id);else if(refSel.size<4)refSel.add(id);else return alert("max 4 reference images");drawRefs();});
  wireUploads($("#im_refs"),ids=>{for(const id of ids)if(refSel.size<4)refSel.add(id);drawRefs();});};
 m.onchange=()=>{$("#im_custwrap").style.display=m.value==="__custom__"?"block":"none";applyDefaults(selModel(m),ids);drawRefs();};
 window.redrawRefs=drawRefs;
 applyDefaults(selModel(m),ids);refreshLib().then(drawRefs);
 $("#im_go").onclick=async()=>{
  state.settings.prefixOn=$("#im_pfx").value=="1";state.settings.rulesOn=$("#im_rules").value=="1";save();
  const repo=m.value==="__custom__"?$("#im_cust").value:m.value;if(!repo)return alert("pick or type a repo-id");
  const md=m.value==="__custom__"?{}:selModel(m);
  const base={repo_id:repo,model_id:md.id||null,prompt:$("#im_prompt").value,negative_prompt:$("#im_neg").value,
   width:+$("#im_w").value,height:+$("#im_h").value,steps:+$("#im_steps").value,
   guidance:+$("#im_cfg").value,device:state.settings.device,dtype:state.settings.dtype,
   lora:$("#im_lora").value||null,lora_scale:$("#im_lora").value?+$("#im_loras").value:null,
   ref_mode:"none",...ipFields(md)};
  const refs=md.ref_mode&&md.ref_mode!=="none"?state.library.filter(i=>refSel.has(i.id)).map(i=>i.b64):[];
  if(refs.length){base.ref_mode=md.ref_mode;base.reference_images=refs;}
  const btn=$("#im_go");btn.disabled=true;
  try{for(const seed of seedsFrom($("#im_seed").value,$("#im_batch").value)){
    $("#im_busy").textContent=`working… seed ${seed}`;
    const r=await genImage({...base,seed},$("#im_busy"),`seed ${seed}`);if(!r)break;
    addRes($("#im_res"),r.image,"image");await idbPut({kind:"image",b64:r.image,prompt:base.prompt,seed});}
   $("#im_busy").textContent="done";}
  catch(e){$("#im_busy").textContent="error: "+e.message;}
  finally{btn.disabled=false;refreshLib();}};};

// ---- Image → Video ----
function vidForm(p,srcPicker){return `
  <label>Model (image→video)</label><select id="${p}_model">${modelOpts("i2v")}</select>
  <label id="${p}_custwrap" style="display:none">Custom HF repo-id</label><input id="${p}_cust" placeholder="user/repo">
  ${srcPicker}
  <label>Motion prompt</label><textarea id="${p}_prompt"></textarea>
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
 const fill=()=>{$(`#${p}_custwrap`).style.display=m.value==="__custom__"?"block":"none";applyDefaults(selModel(m),ids);};
 m.onchange=fill;fill();}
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

// ---- Film: cast (≤4 reference images) reused across every shot ----
render.film=async()=>{await refreshLib();
 const cast=state.castIds.map(id=>state.library.find(i=>i.id===id)).filter(Boolean);
 $("#view-film").innerHTML=`
 <div class="card"><h2>Cast</h2>
  <div style="display:flex;gap:8px;flex-wrap:wrap">${cast.map(i=>`<img class="thumb" src="${i.b64}">`).join("")||'<span class="hint">Use “+cast” in the library below (max 4).</span>'}</div>
  <label>Image model for shots (reference-capable)</label><select id="fm_model">${state.models.filter(m=>m.kind==="t2i"&&m.ref_mode&&m.ref_mode!=="none").map(m=>`<option data-id="${m.id}" value="${repoOf(m)}">${m.label}</option>`).join("")}</select>
  <div class="row"><div><label>Seed</label><input id="fm_seed" type="number" value="101"></div>
   <div><label>LoRA repo-id / path</label><input id="fm_lora"></div>
   <div><label>LoRA strength</label><input id="fm_loras" type="number" step="0.05" value="0.75"></div></div></div>
 <div class="card"><h2>Video settings for shots</h2>${vidForm("fv","")}</div>
 <div class="card"><h2>Shots</h2><div id="fm_shots"></div><button class="ghost" id="fm_add">+ shot</button></div>`;
 vidWire("fv");
 const shotsEl=$("#fm_shots");
 shotsEl.innerHTML=state.shots.map((s,i)=>`<div class="shot"><h3>Shot ${i+1}</h3>
  <label>Scene prompt</label><textarea data-i="${i}" data-f="prompt">${s.prompt||""}</textarea>
  <label>Motion prompt</label><input data-i="${i}" data-f="motion" value="${(s.motion||"").replace(/"/g,"&quot;")}">
  <button data-act="img" data-i="${i}">Render still</button> <button data-act="vid" data-i="${i}" ${s.image?"":"disabled"}>Animate</button>
  <button class="ghost" data-act="del" data-i="${i}">Remove</button> <span class="hint" id="fm_busy${i}"></span>
  <div class="grid">${s.image?`<div class="item"><img src="${s.image}"></div>`:""}${s.video?`<div class="item"><video src="${s.video}" controls loop></video></div>`:""}</div></div>`).join("");
 $$("[data-f]",shotsEl).forEach(el=>el.oninput=()=>{state.shots[+el.dataset.i][el.dataset.f]=el.value;save();});
 $("#fm_add").onclick=()=>{state.shots.push({prompt:"",motion:""});save();render.film();};
 $$("[data-act]",shotsEl).forEach(b=>b.onclick=async()=>{const i=+b.dataset.i,s=state.shots[i],busy=$("#fm_busy"+i);
  if(b.dataset.act==="del"){state.shots.splice(i,1);save();return render.film();}
  b.disabled=true;busy.textContent="working…";
  try{if(b.dataset.act==="img"){const m=$("#fm_model"),md=selModel(m);if(!md.id)throw new Error("no reference-capable model");
    const d=md.defaults||{},lora=$("#fm_lora").value||null;
    const r=await genImage({repo_id:m.value,model_id:md.id,prompt:s.prompt,width:d.width||1024,height:d.height||1024,steps:d.steps||30,
     guidance:d.guidance??5,seed:+$("#fm_seed").value,device:state.settings.device,dtype:state.settings.dtype,
     lora,lora_scale:lora?+$("#fm_loras").value:null,reference_images:cast.map(c=>c.b64),ref_mode:md.ref_mode,...ipFields(md)},busy,"still");
    if(!r)return;s.image=r.image;s.video=null;await idbPut({kind:"image",b64:r.image,prompt:s.prompt,seed:r.seed});}
   else{const body=vidBody("fv",s.image);body.prompt=s.motion||s.prompt;
    const r=await genVideo(body,busy,"animating");s.video=r.video;await idbPut({kind:"video",b64:r.video,prompt:body.prompt,seed:body.seed});}
   save();render.film();}
  catch(e){busy.textContent="error: "+e.message;b.disabled=false;}});};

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

// ---- boot ----
(async()=>{load();try{state.models=await(await fetch("/api/models")).json();}catch(e){state.models=[];}
 route();refreshLib();})();
