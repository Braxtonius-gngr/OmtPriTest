// compose.js - the prompt composer and the "what gets sent" card.
// Loaded before app.js (classic script, globals). Presets are data: each one owns a SLOT,
// and a slot holds one value at a time, so opposite presets can no longer stack up and
// cancel each other out. The card shows the exact prompt the server gets, coloured by
// where each piece came from, plus every attachment and the conflicts it can spot.

// ---- presets ----
// slot: what the preset controls. Two presets in the same slot replace each other.
// gen: wording for generating; edit: wording for editing a base picture (Remix). Leave one
// out and the preset only shows where it has wording. To add a hotkey, add a line here.
const OMT_SLOTS={framing:"Framing",face:"Face",clothing:"Clothing",state:"State",source:"From picture 2"};
const OMT_PRESETS=[
 {id:"zoomin",label:"zoom in",slot:"framing",value:"in",
  gen:"close-up, tight crop on the subject",
  edit:"reframe the first picture closer on the subject, a tighter crop"},
 {id:"zoomout",label:"zoom out",slot:"framing",value:"out",
  gen:"wide shot, the whole body head to feet and more of the surroundings in frame",
  edit:"reframe the first picture wider so the whole body and more of the surroundings are visible"},
 {id:"hideface",label:"hide face",slot:"face",value:"hide",
  gen:"head turned away from the camera, face not visible",
  edit:"turn the head away from the camera so the face is not visible, keep everything else the same"},
 {id:"showface",label:"show face",slot:"face",value:"show",
  gen:"face clearly visible, looking toward the camera",
  edit:"make the face clearly visible, looking toward the camera"},
 {id:"nude",label:"nude",slot:"clothing",value:"nude",
  gen:"completely nude, no clothing",
  edit:"make the person in the first picture completely nude, no clothing, same body and pose"},
 {id:"flaccid",label:"flaccid",slot:"state",value:"flaccid",
  gen:"nude, penis flaccid",edit:"the man is nude, penis flaccid"},
 {id:"erect",label:"erect",slot:"state",value:"erect",
  gen:"nude, penis erect",edit:"the man is nude, penis erect"},
 {id:"genitals2",label:"genitals from pic 2",slot:"source",value:"genitals2",
  edit:"take the genitals from the second picture"}];
const omtPreset=id=>OMT_PRESETS.find(p=>p.id===id);

// Words that put a slot in a state when they show up in free text (yours, the prefix, a
// LoRA's habits). Used only to flag contradictions, never to change the prompt.
const OMT_WORDS={
 framing:{in:["close-up","close up","closeup","tight crop","tighter crop","zoom in","macro"],
  out:["wide shot","full body","head to feet","zoom out","wider framing","long shot"]},
 face:{hide:["face not visible","face hidden","turned away","faceless","hide face","no face","face is not visible"],
  show:["face visible","face clearly visible","looking at the camera","looking toward the camera","show face","eye contact"]},
 clothing:{nude:["nude","naked","no clothing","unclothed","bare skin"],
  clothed:["shirt","jeans","pants","trousers","underwear","boxers","briefs","shorts","clothed","dressed","jacket","towel","swimsuit","jockstrap"]},
 state:{flaccid:["flaccid"],erect:["erect","erection","aroused"]}};

// Pick presets for one context ("gen" or "edit"); returns the chosen ids in slot order.
function omtChips(ctx,chosen,limit){
 const list=OMT_PRESETS.filter(p=>p[ctx]&&(!limit||limit.includes(p.id)));
 const slots=[...new Set(list.map(p=>p.slot))];
 return `<div class="omt-chips">${slots.map(s=>`<div class="omt-slot"><span>${OMT_SLOTS[s]}</span>${
  list.filter(p=>p.slot===s).map(p=>`<button type="button" class="omt-chip${chosen.includes(p.id)?" on":""}" data-preset="${p.id}" aria-pressed="${chosen.includes(p.id)}">${p.label}</button>`).join("")}</div>`).join("")}</div>`;}
// Toggle a preset: picking one clears any other preset in the same slot.
function omtToggle(chosen,id){const p=omtPreset(id);if(!p)return chosen;
 if(chosen.includes(id))return chosen.filter(x=>x!==id);
 return [...chosen.filter(x=>omtPreset(x)?.slot!==p.slot),id];}
function omtWireChips(root,get,set){root.querySelectorAll("[data-preset]").forEach(b=>b.onclick=()=>{
 set(omtToggle(get(),b.dataset.preset));
 root.querySelectorAll("[data-preset]").forEach(x=>{const on=get().includes(x.dataset.preset);x.classList.toggle("on",on);x.setAttribute("aria-pressed",on);});});}
const omtPresetPieces=(ids,ctx)=>ids.map(omtPreset).filter(p=>p&&p[ctx]).map(p=>({src:"preset",text:p[ctx],label:p.label,slot:p.slot,value:p.value,id:p.id}));

// ---- LoRA trigger words ----
// settings.loraTriggers: "part of the LoRA name = trigger", one per line. Model entries can
// carry a trigger too (Wan adult: nsfwsks). A known trigger is put first when it is missing.
function omtTrigger(body,model){
 if(model&&model.id==="wan22-adult")return "nsfwsks";
 const lora=(body.lora||"").toLowerCase();if(!lora)return null;
 for(const line of (state.settings.loraTriggers||"").split("\n")){const [k,v]=line.split("=").map(s=>(s||"").trim());
  if(k&&v&&lora.includes(k.toLowerCase()))return v;}
 return null;}

// ---- compose ----
// pieces: [{src:"trigger"|"prefix"|"you"|"preset"|"auto", text, join?}] in prompt order.
function omtJoin(pieces){let out="";
 for(const p of pieces){const t=(p.text||"").trim();if(!t)continue;
  if(!out){out=t;continue;}
  out=p.join!==undefined?out+p.join+t:(/[.:;!?]$/.test(out)?out+" "+t:out.replace(/[,\s]+$/,"")+", "+t);}
 return out;}

const OMT_STOP=new Set("with from that this have into your their there about very more most some than then them they were been being same only just like also over under while where which what when other each such".split(" "));
// Words that are negated nearby ("no shirt", "without clothing") do not count.
function omtFind(text,words){const low=text.toLowerCase(),hits=[];
 for(const w of words){let i=low.indexOf(w);
  while(i>=0){const before=low.slice(Math.max(0,i-14),i),edge=i===0||/[^a-z]/.test(low[i-1]),after=low[i+w.length];
   if(edge&&(!after||/[^a-z]/.test(after))&&!/\b(no|not|without|remove|removed|off)\s+(\w+\s+)?$/.test(before))hits.push(w);
   i=low.indexOf(w,i+1);}}
 return hits;}

// Returns [{level:"error"|"warn"|"info", msg, fix?:{label, run}}].
function omtConflicts(c){const out=[],pieces=c.pieces.filter(p=>(p.text||"").trim());
 const SRC={trigger:"LoRA trigger",prefix:"auto-prefix",you:"your words",preset:"preset",auto:"built-in wording"};
 const who=p=>p.src==="preset"?`the “${p.label}” preset`:SRC[p.src]||p.src;
 // 1. one slot, two values (preset vs text, prefix vs text, ...)
 for(const [slot,vals] of Object.entries(OMT_WORDS)){const seen={};
  for(const p of pieces){
   if(p.src==="preset"&&p.slot===slot){(seen[p.value]=seen[p.value]||[]).push(who(p));continue;}
   for(const [v,words] of Object.entries(vals)){const h=omtFind(p.text,words);
    if(h.length)(seen[v]=seen[v]||[]).push(`${who(p)} (“${h[0]}”)`);}}
  const vs=Object.keys(seen);
  if(vs.length>1)
   out.push({level:"warn",msg:`${OMT_SLOTS[slot]} pulls two ways: ${vs.map(v=>`${v} from ${[...new Set(seen[v])].join(" + ")}`).join(" vs ")}. The model splits the difference.`});}
 // 2. Remix keeps the framing but a preset reframes
 if(c.keepFraming&&pieces.some(p=>p.src==="preset"&&p.slot==="framing"))
  out.push({level:"warn",msg:"“Keep base framing exactly” is on, but a zoom preset asks for new framing. They cancel; set Keep framing to “no”.",fix:c.fixKeep&&{label:"Set Keep framing to no",run:c.fixKeep}});
 // 3. the same word in prompt and negative
 const pos=omtJoin(pieces).toLowerCase(),neg=(c.negative||"").toLowerCase();
 if(neg){const words=[...new Set(neg.match(/[a-z][a-z-]{3,}/g)||[])].filter(w=>!OMT_STOP.has(w)&&new RegExp(`\\b${w}\\b`).test(pos));
  if(words.length)out.push({level:"warn",msg:`In the prompt AND the negative prompt: ${words.slice(0,6).join(", ")}. Those cancel out.`});}
 // 4. trigger word
 if(c.trigger){const first=pieces[0];
  if(first&&first.src==="trigger"&&first.added)out.push({level:"info",msg:`${first.moved?"Moved":"Added"} the LoRA trigger “${c.trigger}” to the start (it has to come first).`});}
 else if(c.body.lora)out.push({level:"info",msg:"A LoRA is attached but no trigger word is known for it. If it has one, add it in Models & Settings → LoRA trigger words."});
 if(c.body.lora&&+c.body.lora_scale>1)out.push({level:"warn",msg:`LoRA strength ${c.body.lora_scale} is above 1: it can drown out your words and the presets.`});
 // 5. a picture that is followed hard leaves little room for presets
 if(c.body.init_image&&+c.body.img2img_strength<0.35&&pieces.some(p=>p.src==="preset"))
  out.push({level:"warn",msg:`Follow strength ${c.body.img2img_strength} keeps the reference almost as is, so the presets barely show. Raise it to let them change the picture.`});
 // 6. rules (the same check the server runs, shown before sending)
 if(state.settings.rulesOn){for(const w of state.settings.required)if(!pos.includes(w.toLowerCase()))out.push({level:"error",msg:`Rules check: required word “${w}” is missing.`});
  for(const w of state.settings.banned)if(pos.includes(w.toLowerCase()))out.push({level:"error",msg:`Rules check: banned word “${w}” is in the prompt.`});}
 return out;}

// Build the full composition for a request body. body.prompt is the user's text unless
// opts.pieces is given. The prefix and the trigger are added here, the only place they are.
function omtCompose(body,opts={}){const md=opts.model||{};
 let pieces=opts.pieces?opts.pieces.slice():[{src:"you",text:body.prompt||""}];
 if(opts.prefix!==false&&state.settings.prefixOn&&(state.settings.autoPrefix||"").trim())
  pieces.unshift({src:"prefix",text:state.settings.autoPrefix,join:" "});
 const trig=omtTrigger(body,md);
 if(trig){const re=new RegExp(`\\b${trig}\\b[,\\s]*`,"i"),i=pieces.findIndex(p=>re.test(p.text||""));
  const first=i===0&&new RegExp(`^\\s*${trig}\\b`,"i").test(pieces[0].text);
  if(!first){if(i>=0)pieces[i]={...pieces[i],text:pieces[i].text.replace(re,"").trim()};   // move it to the front
   pieces.unshift({src:"trigger",text:trig,added:true,moved:i>=0,join:" "});}}
 const c={body,pieces,negative:body.negative_prompt||"",trigger:trig,edit:!!opts.edit,keepFraming:opts.keepFraming,fixKeep:opts.fixKeep};
 c.prompt=omtJoin(pieces);c.conflicts=omtConflicts(c);return c;}

// ---- consent (Remix on an uploaded picture) ----
const omtConsent={get(){try{return JSON.parse(localStorage.getItem("omt_consent")||"{}");}catch(e){return {};}},
 has(id){return !!this.get()[id];},set(id){const m=this.get();m[id]=Date.now();try{localStorage.setItem("omt_consent",JSON.stringify(m));}catch(e){}}};

// ---- the card ----
const esc=s=>String(s??"").replace(/[&<>"]/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[ch]));
// opts: {title, comp, model, refs:[{b64, role, id?}], numbers:{label:value}, stage, consentFor:[libId],
//        mode:"send"|"peek"}. Resolves true when the user sends, false when they clear.
function omtCard(opts){return new Promise(done=>{
 document.querySelector(".omt-ov")?.remove();
 const {comp}=opts,ov=document.createElement("div");ov.className="omt-ov";
 const SRC={trigger:"trigger",prefix:"auto-prefix",you:"your words",preset:"preset",auto:"built in"};
 const used=[...new Set(comp.pieces.filter(p=>(p.text||"").trim()).map(p=>p.src))];
 const lv={error:"⛔",warn:"⚠️",info:"ℹ️"};
 const needConsent=(opts.consentFor||[]).filter(id=>id!=null&&!omtConsent.has(id));
 const errors=comp.conflicts.filter(x=>x.level==="error").length;
 let prev="";
 const promptHtml=comp.pieces.filter(p=>(p.text||"").trim()).map(p=>{
  const t=p.text.trim(),sep=!prev?"":p.join!==undefined?p.join:/[.:;!?]$/.test(prev)?" ":", ";prev=t;
  return `${esc(sep)}<span class="omt-p omt-${p.src}" title="${esc(p.src==="preset"?"preset: "+p.label:SRC[p.src])}">${esc(t)}</span>`;}).join("");
 ov.innerHTML=`<div class="omt-card" role="dialog" aria-modal="true" aria-label="${esc(opts.title)}">
  <div class="omt-head"><b>${esc(opts.title)}</b><span>${esc(opts.model?.label||comp.body.repo_id||"")}</span></div>
  <div class="omt-body">
   ${comp.conflicts.length?`<ul class="omt-issues">${comp.conflicts.map((x,i)=>`<li class="omt-${x.level}">${lv[x.level]} ${esc(x.msg)}${x.fix?` <button type="button" class="omt-fix" data-fix="${i}">${esc(x.fix.label)}</button>`:""}</li>`).join("")}</ul>`
    :`<div class="omt-clean">✓ Nothing is pulling against anything else.</div>`}
   <div class="omt-lbl">Prompt the model gets</div>
   <div class="omt-prompt">${promptHtml||'<i class="hint">(empty)</i>'}</div>
   <div class="omt-legend">${used.map(s=>`<span class="omt-p omt-${s}">${SRC[s]}</span>`).join("")}</div>
   ${comp.negative?`<div class="omt-lbl">Negative prompt</div><div class="omt-prompt omt-neg">${esc(comp.negative)}</div>`:""}
   ${(opts.refs||[]).length?`<div class="omt-lbl">Pictures attached</div><div class="omt-refs">${opts.refs.map(r=>`<figure><img src="${r.b64}" alt=""><figcaption>${esc(r.role)}</figcaption></figure>`).join("")}</div>`:""}
   ${comp.body.lora?`<div class="omt-lbl">LoRA</div><div class="omt-kv"><span>${esc(comp.body.lora)}</span><b>strength ${esc(comp.body.lora_scale)}</b>${comp.trigger?`<b>trigger ${esc(comp.trigger)}</b>`:""}</div>`:""}
   ${opts.numbers?`<div class="omt-lbl">Settings</div><div class="omt-kv">${Object.entries(opts.numbers).filter(([,v])=>v!==undefined&&v!==null&&v!=="").map(([k,v])=>`<span>${esc(k)} <b>${esc(v)}</b></span>`).join("")}</div>`:""}
   ${needConsent.length?`<label class="omt-consent"><input type="checkbox" id="omt_ok"> The person in the picture is me, or an adult who agreed to this edit.</label>`:""}
  </div>
  <div class="omt-foot"><button type="button" class="ghost" id="omt_clear">Clear</button>
   ${opts.mode==="peek"?"":`<button type="button" id="omt_send">${errors?"Fix the ⛔ first":comp.conflicts.some(x=>x.level==="warn")?"Send anyway":"Send"}</button>`}</div></div>`;
 document.body.append(ov);
 const send=ov.querySelector("#omt_send"),ok=ov.querySelector("#omt_ok");
 const gate=()=>{if(send)send.disabled=!!errors||(ok&&!ok.checked);};gate();if(ok)ok.onchange=gate;
 const close=sent=>{ov.classList.add(sent?"omt-sent":"omt-gone");
  if(opts.stage){opts.stage.classList.remove("omt-pulse");void opts.stage.offsetWidth;opts.stage.classList.add("omt-pulse");}
  document.removeEventListener("keydown",key);setTimeout(()=>ov.remove(),260);done(sent);};
 const key=e=>{if(e.key==="Escape")close(false);};document.addEventListener("keydown",key);
 ov.addEventListener("click",e=>{if(e.target===ov)close(false);});
 ov.querySelector("#omt_clear").onclick=()=>close(false);
 if(send)send.onclick=()=>{if(ok&&ok.checked)needConsent.forEach(id=>omtConsent.set(id));close(true);};
 ov.querySelectorAll("[data-fix]").forEach(b=>b.onclick=()=>{comp.conflicts[+b.dataset.fix].fix.run();close(false);});
 (send||ov.querySelector("#omt_clear")).focus();});}

// Review gate used by genImage/genVideo. Opens the card when review is on, or when there is
// something to look at (a conflict, or a consent box to tick). Resolves to the composition or null.
async function omtReview(body,opts={}){const comp=omtCompose(body,opts);
 const must=comp.conflicts.some(x=>x.level!=="info")||(opts.consentFor||[]).some(id=>id!=null&&!omtConsent.has(id));
 const consent=(opts.consentFor||[]).some(id=>id!=null&&!omtConsent.has(id));
 if(opts.noReview&&!consent&&!comp.conflicts.some(x=>x.level==="error"))return comp;
 if(state.settings.reviewOn===false&&!must)return comp;
 return await omtCard({...opts,comp,mode:"send"})?comp:null;}
