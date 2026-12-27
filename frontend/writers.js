// ---- Writer prompts (Models & Settings): see and edit the local writers' system prompts, pick presets, try them ----
// Mounts itself into #view-settings (MutationObserver, like terms.js); talks to /api/writers. All server text is escaped.
(()=>{
 const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
 const words=t=>(String(t||"").trim().match(/\S+/g)||[]).length;
 const api=(u,b)=>fetch(u,b===undefined?{cache:"no-store"}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)})
  .then(async r=>{let j;try{j=await r.json();}catch(e){j=null;}if(!j||typeof j!=="object")j={ok:false,error:`HTTP ${r.status}`};
   if(!r.ok&&j.ok!==false)j={ok:false,error:j.detail?String(j.detail):`HTTP ${r.status}`};return j;})
  .catch(e=>({ok:false,error:"network: "+(e&&e.message||e)}));
 const AREAS=["Rewrite","Film","Library","Prompt Lab"];
 const S={data:null,sel:null,drafts:{},samples:{},outs:{},undo:[],loading:null,trying:false};
 const W=id=>S.data&&S.data.writers.find(w=>w.id===id);
 const card=()=>document.getElementById("wp_card");
 const q=s=>{const c=card();return c?c.querySelector(s):null;};
 const msg=(t,err)=>{const m=q(".wp-msg");if(m){m.textContent=t||"";m.classList.toggle("err",!!err);}};

 // ---- Troubleshooting (hidden prompts, omt-show Task 8): set / change the PIN, unlock for 30 minutes (or a year with Remember this device), lock now ----
 function mountTB(){const v=document.getElementById("view-settings");
  if(!v||!v.querySelector("#sw_card")||v.querySelector("#tb_card"))return;
  const c=document.createElement("div");c.className="card tb";c.id="tb_card";c.dataset.part="pin";
  const pin=(id,lab,ac)=>`<label for="${id}">${lab}</label><input id="${id}" type="password" inputmode="numeric" pattern="[0-9]*" maxlength="12" autocomplete="${ac}">`;
  c.innerHTML=`<h2>Troubleshooting</h2>
   <div class="hint">Unlock to see, on this browser for 30 minutes (or a year, with \u201cRemember this device\u201d ticked), the prompts sent to the models and each job\u2019s \u201cwhat was sent\u201d. This PIN is separate from stack PINs and never opens a hidden stack.</div>
   <div class="tb-state" role="status" aria-live="polite">checking…</div>
   <div class="tb-row tb-unlock" hidden>${pin("tb_pin","PIN","current-password")}<button type="button" id="tb_unlock">Unlock</button>
    <label class="tb-rem" for="tb_remember"><input id="tb_remember" type="checkbox"> Remember this device (stays unlocked for a year; changing the PIN signs every device out)</label></div>
   <div class="tb-row tb-lockrow" hidden><button type="button" class="ghost" id="tb_lock">Lock now</button></div>
   <div class="tb-hide">${row(switches().find(s=>s.key===HIDE[1]),{id:true})}</div>
   <details class="tb-set"><summary>Set the PIN</summary><div class="tb-setf">
    <div class="tb-old">${pin("tb_old","Current PIN","current-password")}</div>
    ${pin("tb_new","New PIN (4\u201312 digits)","new-password")}${pin("tb_new2","New PIN again","new-password")}
    <button type="button" id="tb_setpin">Save PIN</button></div></details>
   <div class="tb-msg" role="status" aria-live="polite"></div>`;
  v.querySelector("#sw_card").before(c);
  const $t=s=>c.querySelector(s),say=(t,err)=>{const m=$t(".tb-msg");m.textContent=t||"";m.classList.toggle("err",!!err);};
  const call=(u,b)=>api(u,b===undefined?{}:b);
  $t("#tb_unlock").onclick=async()=>{const p=$t("#tb_pin").value.trim();if(!p)return say("Type the PIN first.",true);
   const b=$t("#tb_unlock");b.disabled=true;const j=await call("/api/debug/unlock",{pin:p,remember:$t("#tb_remember").checked});b.disabled=false;$t("#tb_pin").value="";
   if(!j.ok)return say(j.error||"Could not unlock",true);say($t("#tb_remember").checked?"This device is remembered for a year.":"Unlocked for 30 minutes on this browser.");$t("#tb_remember").checked=false;await OMTPriv.refresh();drawTB();};
  $t("#tb_pin").onkeydown=e=>{if(e.key==="Enter")$t("#tb_unlock").click();};
  $t("#tb_lock").onclick=async()=>{const j=await call("/api/debug/lock");if(!j.ok)return say(j.error||"Could not lock",true);say(OMTPriv.remembered?"This device is forgotten.":"Locked.");await OMTPriv.refresh();drawTB();};
  $t("#tb_setpin").onclick=async()=>{const n=$t("#tb_new").value.trim(),n2=$t("#tb_new2").value.trim(),old=$t("#tb_old").value.trim();
   if(!/^\d{4,12}$/.test(n))return say("The PIN is 4 to 12 digits.",true);if(n!==n2)return say("The two new PINs differ.",true);
   if(OMTPriv.hasPin&&!old)return say("Type the current PIN to change it.",true);
   const b=$t("#tb_setpin");b.disabled=true;const j=await call("/api/debug/pin",{pin:n,...(OMTPriv.hasPin?{old}:{})});b.disabled=false;
   ["#tb_old","#tb_new","#tb_new2"].forEach(s=>{$t(s).value="";});
   if(!j.ok)return say(j.error||"Could not save the PIN",true);
   say(OMTPriv.hasPin?"PIN changed. Every unlocked browser is locked again.":"PIN saved. Unlock with it above.");$t(".tb-set").open=false;await OMTPriv.refresh();drawTB();};
  drawTB();OMTPriv.refresh();}
 function drawTB(){const c=document.getElementById("tb_card");if(!c||!window.OMTPriv)return;const P=OMTPriv,$t=s=>c.querySelector(s);
  $t(".tb-state").textContent=!P.ready?"checking…":!P.hasPin?"No Troubleshooting PIN yet. Set one below; then you can unlock."
   :P.unlocked&&P.remembered?"This device is remembered: prompts and \u201cwhat was sent\u201d show here until you forget it or the PIN changes."
   :P.unlocked?`Unlocked on this browser: prompts and \u201cwhat was sent\u201d show for ${P.minutesLeft<1?"less than a minute":P.minutesLeft+" more minute"+(P.minutesLeft===1?"":"s")}.`
   :P.hidePrompts?"Locked: prompts are hidden on every page.":"Locked. The Hide prompts switch is off, so prompts show anyway.";
  $t(".tb-unlock").hidden=!P.ready||!P.hasPin||P.unlocked;$t(".tb-lockrow").hidden=!P.unlocked;$t("#tb_lock").textContent=P.remembered?"Forget this device":"Lock now";
  $t(".tb-old").hidden=!P.hasPin;$t(".tb-set summary").textContent=P.hasPin?"Change the PIN":"Set the PIN";
  if(P.ready&&!P.hasPin&&!$t(".tb-set").dataset.auto){$t(".tb-set").open=true;$t(".tb-set").dataset.auto=1;}
  paint();}
 addEventListener("omt:priv",drawTB);

 function mount(){const v=document.getElementById("view-settings");
  if(!v||!v.querySelector(".card")||v.querySelector("#wp_card"))return;
  const c=document.createElement("div");c.className="card wp";c.id="wp_card";c.dataset.part="writers";
  c.innerHTML=`<h2>Writer prompts</h2>
   <p class="sub">What each AI writer is told, word for word: Improve, Describe, Fable, Meld, Auto order and the Prompt Lab.
    Pick a preset or edit the text, <b>Try it</b> on a sample, then <b>Save</b>. Nothing is added to your prompts unless a switch says so.</p>
   <div class="wp-grid"><nav class="wp-list" aria-label="Writers"><div class="hint">loading…</div></nav><div class="wp-detail"></div></div>`;
  const g=document.createElement("div");g.className="card sws";g.id="sw_card";g.dataset.part="switches";
  g.innerHTML=`<h2>Switches</h2><p class="sub">These apply to the whole app, on every device, and save as you change them. With all of them off, your text is sent as it is.</p>
   <div class="sw-body"><div class="hint">loading…</div></div>`;
  const j=document.createElement("nav");j.className="st-jump";j.setAttribute("aria-label","Settings sections");
  v.prepend(j,g);v.appendChild(c);
  const secs=[["Troubleshooting",()=>v.querySelector("#tb_card")],["Switches",()=>g],...[...v.querySelectorAll(":scope>.card:not([id])")].map(k=>[k.querySelector("h2").textContent,()=>k]),["Writer prompts",()=>c]];
  secs.forEach(([t,el])=>{const b=document.createElement("button");b.type="button";b.className="ghost";b.textContent=t;
   b.onclick=()=>{const k=el();if(!k)return;k.scrollIntoView({block:"start"});const h=k.querySelector("h2");h.tabIndex=-1;h.focus({preventScroll:true});};j.append(b);});
  c.addEventListener("click",onClick);c.addEventListener("input",onInput);c.addEventListener("change",onChange);
  if(S.data){drawSwitches();drawList();drawDetail();}else load();}

 function load(keepSel){if(S.loading)return S.loading;
  S.loading=api("/api/writers").then(j=>{S.loading=null;
   if(!j.ok){[q(".wp-list"),document.querySelector("#sw_card .sw-body")].forEach((l,k)=>{if(!l||S.data)return;
     l.innerHTML=`<div class="wp-err">Could not load ${k?"the switches":"the writers"}: ${esc(j.error)}</div><button type="button" class="ghost">Try again</button>`;l.querySelector("button").onclick=()=>load();});return;}
   S.data=j;if(!keepSel||!W(S.sel))S.sel=S.sel&&W(S.sel)?S.sel:(j.writers[0]||{}).id;drawSwitches();drawList();drawDetail();});return S.loading;}

 function drawList(){const l=q(".wp-list");if(!l||!S.data)return;
  const areas=[...AREAS,...new Set(S.data.writers.map(w=>w.area).filter(a=>!AREAS.includes(a)))];
  l.innerHTML=areas.map(a=>{const ws=S.data.writers.filter(w=>w.area===a);if(!ws.length)return"";
   return `<div class="wp-area">${esc(a)}</div>`+ws.map(w=>{const d=S.drafts[w.id]!==undefined;
    const badge=w.override?"custom":(w.customised?"preset":"");
    return `<button type="button" class="wp-row${w.id===S.sel?" on":""}" data-wid="${esc(w.id)}" aria-current="${w.id===S.sel}">
     <span class="wp-l">${esc(w.label)}${badge?` <span class="wp-badge">${badge}</span>`:""}${d?` <span class="wp-badge wp-unsaved">unsaved</span>`:""}</span>
     <span class="wp-w">${esc(w.where_used)}</span></button>`;}).join("");}).join("");}

 function curPreset(w){return S.drafts[w.id]?S.drafts[w.id].preset:w.preset;}
 function curText(w){return S.drafts[w.id]?S.drafts[w.id].text:w.active;}
 function presetInfo(w,pid){return (w.preset_info||[]).find(p=>p.id===pid)||null;}

 /* switches */
 // id, name in the settings, what it says, what it does. The Settings page and the search in More both draw from this list
 // through window.OMTSwitches; the tests run this part by itself.
 const HIDE=["wp_hideprompts","hide_prompts","Hide prompts from all pages (unlock in Troubleshooting to see them)",()=>"On: the prompts sent to the models, AI rewrites and each job\u2019s \u201cwhat was sent\u201d stay on the server; pages show your own words, the kind of job and the model."];
 const SW=[["wp_safety","safety_line","Add the safety line after every writer prompt",()=>(S.data||{}).floor],
  ["wp_canon","canon_line","Keep to my story: add the canon line after every writer prompt",()=>(S.data||{}).canon],
  ["wp_ownages","own_ages","Never add an age or body detail I didn\u2019t write",()=>"The AI writers are told not to, and any age they add anyway is taken out. An age you write is kept exactly. Off: the writer may guess"],
  ["wp_pan2rw","pan2_rewrite","PAN2 video: let an AI writer expand my motion prompt",()=>"PAN2 was trained on long timed captions, so short prompts are expanded from the first frame. The job lists the text it sent. Off: your words go as written"],
  ["wp_story","story_rules","Film writers: strict story rules",()=>"Every action you wrote appears, in your order, and nothing after your last event. Off: the writer may shape the story"],
  ["wp_push","push_in","Video: add the push-in or zoom after render when the prompt asks for one",()=>"The video models ignore \u201cslow push-in\u201d, so a smooth 12% zoom is added to the finished clip"],
  ["wp_trigger","auto_trigger","Put the LoRA trigger word first in image prompts when it's missing",()=>"mzqv, (or the model's own trigger word)"],
  ["wp_legend","ref_legend","Film: label reference pictures in prompts",()=>"Adds \u201cImage 1 is \u2026, Image 2 is \u2026\u201d before film still and clip prompts that use cast pictures"],
  ["wp_vneg","video_negative","LTX 2.5 video: use its default negative when yours is blank",()=>(S.data||{}).ltx_negative],
  ["wp_rwnotes","rw_model_notes","AI rewrite: add target-model notes",()=>"How the chosen model likes prompts, plus \u201cwrite only what the model should render\u201d"],
  ["wp_rwsubj","rw_keep_subject","AI rewrite: keep my subject and people exactly",()=>"Keep the subject, the people (gender, age group, number) and the content as written"],
  ["wp_rwmzqv","rw_mzqv_rule","AI rewrite: strict mzqv rule",()=>"After an mzqv line: never restate its terms, never add framing, camera, body or pose words"],
  ["wp_bneg","blank_negative","Image guidance: send a blank negative prompt when yours is empty",()=>"Qwen-Image applies the guidance setting (true CFG) only when a negative prompt is sent. On: an empty negative is sent as a blank one, so guidance works. Off: nothing is sent, and guidance has no effect on Qwen models. Covers Make, the Library\u2019s tools and Cast Lock. Each job's \"what was sent\" in Activity shows it"],
  ["wp_rlock","rerender_before_lock","Film: render again beats made before the cast lock",()=>"On: when a film uses a cast lock, a beat still made before the lock's newest look (and the clip made from it) is rendered again from the lock's looks. Off: existing stills and clips are kept and only missing ones are made. The beat says when this happened"],
  ["wp_rshape","edit_refs_keep_shape","Edits: pass reference pictures whole, in their own shape",()=>"On: each reference picture reaches the edit model whole (Qwen sizes it itself). Off: it is centre-cropped to the output shape, so a tall full-body picture used for a wide still loses the head and feet, and faces drift. Covers Make, film stills, Cast Lock and the Library\u2019s tools. The job's events say when a reference had another shape"],
  ["wp_eseed","edit_new_seed","Edits: don't reuse a reference picture's seed",()=>"If an edit would use the same seed as one of its reference pictures, add 1. With the same seed the result only redraws the reference (no change, over-sharpened). The job's events say when this happens"],
  ["wp_rwbudget","rw_budget","AI rewrite: hard word limit",()=>"For example 25\u201360 words for image prompts, 8\u201330 after an mzqv line"],
  ["wp_quick","quick_check","Quick check on every clip",()=>"Looks at each finished clip for a jump to another scene, a freeze, a flash or a black frame. No AI, a fraction of a second. It only flags: find them in Library, Needs a look. It can\u2019t see faces, hands or lettering"],
  ["wp_ckbeats","check_beats","Check each film beat",()=>"Checks run on film runs that use a cast lock, on the beats where someone from the cast lock appears (plain Fast / Best / Robust runs without a cast lock are not checked). A miss is recorded on the beat; nothing is changed or retried unless you switch that on below"],
  ["wp_ckface","check_face","Check: same person (face match)",()=>"Compares each face in the result with its cast picture. No face in frame is skipped, never counted as a miss; a face that is clearly someone else is a miss"],
  ["wp_ckpose","check_pose","Check: bodies look right (pose)",()=>"Looks at body pose and count for two-person beats"],
  ["wp_ckmust","check_must_show","Check: must show (vision writer)",()=>"Asks the vision writer whether what the beat must show is visible. If it is unavailable the check is recorded as unavailable"],
  ["wp_ckretry","auto_retry_checks","Retry a beat automatically when a check misses",()=>"Off by default. One retry per beat; a split beat retries once per anchor still and once per part. Each retry is listed on the beat and in the job's \u201cwhat was sent\u201d record"],
  ["wp_ckevict","check_writer_may_evict","Must-show check may unload the render model (slower next render)",()=>"Off by default: when the vision writer won't fit beside the render model, the must-show check is recorded as unavailable instead"],
  ["wp_split2","split_two_person","Split two-person beats automatically",()=>"2\u20133 short parts, one contact or motion change each, from anchor stills"],
  ["wp_splitevict","split_writer_may_evict","Beat splitter may unload the render model",()=>"If off and the writer won't fit, the beat is kept whole and the run says so"]];
 const SN=[["wp_facemin","face_min","Face match threshold (0\u20131)",0,1,0.05,false],["wp_cbudget","check_budget_s","Check time budget per render (seconds)",5,120,1,true],
  ["wp_facefloor","face_match_floor","Face match floor (0\u20131): with extra people in frame, a face below this is not counted as the cast member",0,1,0.05,false],
  ["wp_posekp","pose_kp_conf","Pose: keypoint confidence a limb needs (0.05\u20130.95)",0.05,0.95,0.05,false],
  ["wp_posepx","pose_merge_px","Pose: pixels within which two bodies share a point (1\u201364)",1,64,1,true],
  ["wp_poseshared","pose_merge_shared","Pose: shared points that mean two bodies are merged (1\u201317)",1,17,1,true]];
 // the switches by what they touch; test_switches.py checks that every switch is in exactly one group
 // kept in this browser only, not on the server
 const BIG=["wp_bigshow","omt_bigshow","Open the big progress panel by itself",()=>"On this device only. On: the large panel opens over the page when a picture or clip starts. Off: it opens when you tap the ring"];
 const switches=()=>[...SW,HIDE,BIG].map(([id,key,name,note])=>({id,key,name,note:String(note()||""),group:(GROUPS.find(g=>g[1].includes(key))||[key===HIDE[1]?"Troubleshooting":"This device"])[0]}));
 const GROUPS=[["What OMT may add to a prompt",["auto_trigger","ref_legend","video_negative","blank_negative","pan2_rewrite"]],
  ["AI writers",["own_ages","rw_keep_subject","canon_line","story_rules","safety_line","rw_model_notes","rw_mzqv_rule","rw_budget"]],
  ["Edits, film and video",["edit_refs_keep_shape","edit_new_seed","rerender_before_lock","split_two_person","split_writer_may_evict","push_in"]],
  ["Checks",["quick_check","check_beats","check_face","check_pose","check_must_show","auto_retry_checks","check_writer_may_evict"]]];
 function onNow(k){if(k===BIG[1]){try{return localStorage.getItem(k)==="1";}catch(e){return false;}}
  return k===HIDE[1]?!!(window.OMTPriv&&OMTPriv.hidePrompts):!!((S.data&&S.data.settings||{})[k]);}
 /* end switches */
 const numbers=()=>SN.map(([id,key,name,lo,hi,step])=>({id,key,name,lo,hi,step}));
 // hidden prompts are turned off again only by someone who can unlock them
 const stuck=k=>k===HIDE[1]&&!!window.OMTPriv&&(!OMTPriv.ready||OMTPriv.hidePrompts&&!OMTPriv.unlocked);
 async function setSwitch(k,v){
  if(k===BIG[1]){try{localStorage.setItem(k,v?"1":"0");return{ok:true};}catch(e){return{ok:false,error:"this browser keeps no settings"};}}
  const j=await api("/api/writer-settings",{[k]:v});if(!j.ok)return j;if(S.data)S.data.settings=j.settings;if(k===HIDE[1]&&window.OMTPriv)await OMTPriv.refresh();return j;}
 // one switch as a row, wherever it is shown (Settings, the sheets and the search in More): the listener below saves it
 const row=(s,{id,group}={})=>{const long=s.key==="canon_line"&&s.note;
  return`<label class="sw"><span>${esc(s.name)}${group?`<small>${esc(s.group)}</small>`:""}${s.note&&!long?`<small>${esc(s.note)}</small>`:""}${s.key===HIDE[1]?`<small class="tb-need">${stuck(s.key)&&OMTPriv.ready?"Unlock first to turn it off.":""}</small>`:""}</span>
   <input type="checkbox"${id?` id="${s.id}"`:""} data-switch="${s.key}"${onNow(s.key)?" checked":""}${stuck(s.key)?" disabled":""}></label>${long?`<details class="fold"><summary>Read the text it adds</summary><p class="sub">${esc(s.note)}</p></details>`:""}`;};
 const numRow=(n,id)=>`<label class="num"><span>${esc(n.name)}</span><input type="number" inputmode="decimal"${id?` id="${n.id}"`:""} data-number="${n.key}" min="${n.lo}" max="${n.hi}" step="${n.step}" value="${esc(String((S.data&&S.data.settings||{})[n.key]??""))}"></label>`;
 // the rows of one group (Checks also holds the fine-tune numbers)
 const groupRows=(g,id)=>switches().filter(s=>s.group===g).map(s=>row(s,{id})).join("")+(g==="Checks"?`<details class="fold"><summary>Fine-tune the checks</summary>${numbers().map(n=>numRow(n,id)).join("")}</details>`:"");
 const tally=g=>{const l=switches().filter(s=>s.group===g);return`${l.filter(s=>onNow(s.key)).length} of ${l.length} on`;};
 // every copy on the page shows what is set now
 function paint(){document.querySelectorAll("input[data-switch]").forEach(e=>{const k=e.dataset.switch;if(!e._busy){e.checked=onNow(k);e.disabled=stuck(k);}const need=e.parentElement.querySelector(".tb-need");if(need)need.textContent=stuck(k)&&window.OMTPriv&&OMTPriv.ready?"Unlock first to turn it off.":"";});
  document.querySelectorAll("input[data-number]").forEach(e=>{if(e!==document.activeElement&&S.data)e.value=S.data.settings[e.dataset.number]??"";});
  document.querySelectorAll("[data-tally]").forEach(e=>{e.textContent=S.data||e.dataset.tally==="This device"?tally(e.dataset.tally):"";});}
 document.addEventListener("change",async e=>{const t=e.target;if(!t.matches)return;
  if(t.matches("input[data-switch]")){const k=t.dataset.switch,want=t.checked;t._busy=t.disabled=true;const j=await setSwitch(k,want);t._busy=false;t.disabled=false;
   if(!j.ok)UI.toast(`Not saved: ${j.error||"refused"}`);else if(k===HIDE[1])UI.toast(want?"Prompts are hidden on every page.":"Prompts show on every page and every device.");paint();}
  else if(t.matches("input[data-number]")){const n=SN.find(x=>x[1]===t.dataset.number),was=(S.data&&S.data.settings||{})[n[1]];let v=parseFloat(t.value);
   if(!isFinite(v)){t.value=was??"";return UI.toast("Type a number.");}
   v=Math.min(n[4],Math.max(n[3],v));if(n[6])v=Math.round(v);t.disabled=true;const j=await setSwitch(n[1],v);t.disabled=false;t.value=j.ok?j.settings[n[1]]??v:was??"";UI.toast(j.ok?"Saved.":`Not saved: ${j.error||"refused"}`);}});
 function drawSwitches(){const box=document.querySelector("#sw_card .sw-body");if(!box||!S.data)return;
  if(!box.querySelector("details"))box.innerHTML=GROUPS.map(([t],n)=>`<details class="sw-g"${n?"":" open"}><summary><b>${esc(t)}</b><span class="sw-n" data-tally="${esc(t)}"></span></summary>${groupRows(t,true)}</details>`).join("");
  paint();}   // open groups stay open
 window.OMTSwitches={all:switches,groups:()=>GROUPS.map(g=>g[0]),rows:groupRows,row,paint,on:onNow,load:()=>load(true),ready:()=>!!S.data};

 function drawDetail(){const box=q(".wp-detail"),w=W(S.sel);if(!box)return;
  if(!w){box.innerHTML=`<div class="hint">No writers registered.</div>`;return;}
  const pid=curPreset(w),pi=presetInfo(w,pid),tryable=(S.data.tryable||[]).includes(w.id);
  box.innerHTML=`<div class="wp-head"><h3>${esc(w.label)}</h3><div class="hint">${esc(w.where_used)} · <code>${esc(w.id)}</code></div></div>
   <label for="wp_preset">Preset</label>
   <select id="wp_preset">${(w.preset_info||[]).map(p=>`<option value="${esc(p.id)}"${p.id===pid?" selected":""}>${esc(p.name)}</option>`).join("")}</select>
   <div class="wp-when hint">${esc(pi?pi.when:"")}</div>
   <label for="wp_text">Prompt <span class="wp-state"></span> <span class="wp-wc"></span></label>
   <textarea id="wp_text" rows="12" spellcheck="false" maxlength="8000"></textarea>
   ${w.notes?`<div class="hint wp-notes">${esc(w.notes)}</div>`:""}
   <div class="wp-acts"><button type="button" id="wp_save">Save</button><button type="button" class="ghost" id="wp_reset">Reset to default</button>
    <button type="button" class="ghost" id="wp_undo"${S.undo.length?"":" hidden"}>Undo last save</button></div>
   <div class="wp-msg" role="status" aria-live="polite"></div>
   <div class="wp-try"><h4>Try it</h4>
    <div class="wp-tg"><div><label for="wp_sample">Sample input <span class="hint">${esc(w.sample_hint)}</span></label>
      <textarea id="wp_sample" rows="5" placeholder="${esc(w.sample_hint)}"></textarea></div>
     <div><label id="wp_out_l">Output</label><div class="wp-out" aria-labelledby="wp_out_l" aria-live="polite"></div></div></div>
    <button type="button" class="ghost" id="wp_try"${tryable?"":" disabled"}>Try it</button>
    <span class="hint">${tryable?"Runs this writer once with the text above (saved or not). Nothing is rendered.":"No sample runner for this writer yet."}</span></div>`;
  q("#wp_text").value=curText(w);
  q("#wp_sample").value=S.samples[w.id]!==undefined?S.samples[w.id]:(w.sample||"");
  const o=S.outs[w.id];if(o){const el=q(".wp-out");el.textContent=o.text;el.classList.toggle("err",!!o.err);}
  sync();}

 function sync(){const w=W(S.sel);if(!w)return;const t=q("#wp_text");if(!t)return;
  q(".wp-wc").textContent=`· ${words(t.value)} words`;
  const d=S.drafts[w.id];const st=q(".wp-state");
  st.textContent=d?"· unsaved changes":(w.override?"· your edit":(w.preset!=="pro"?"· preset":"· built-in default"));
  st.classList.toggle("wp-dirty",!!d);
  const u=q("#wp_undo");if(u)u.hidden=!S.undo.length;}

 function setDraft(w,text,preset){const base=presetInfo(w,preset);
  if(preset===w.preset&&text===w.active)delete S.drafts[w.id];else S.drafts[w.id]={text,preset};
  if(base&&text===base.text&&preset===w.preset&&!w.override)delete S.drafts[w.id];
  drawList();sync();}

 function onInput(e){const w=W(S.sel);if(!w)return;
  if(e.target.id==="wp_text")setDraft(w,e.target.value,curPreset(w));
  else if(e.target.id==="wp_sample")S.samples[w.id]=e.target.value;}

 async function onChange(e){const t=e.target;if(t.id!=="wp_preset")return;const w=W(S.sel);if(!w)return;
  const p=presetInfo(w,t.value);if(!p)return;const d=S.drafts[w.id];
  if(d&&d.text!==presetInfo(w,d.preset)?.text&&d.text!==w.active&&!await UI.ask({title:"Replace your text?",text:"What you typed here is not saved yet.",yes:"Replace it"})){t.value=d.preset;return;}
  q(".wp-when").textContent=p.when;q("#wp_text").value=p.text;setDraft(w,p.text,p.id);msg("Preset loaded: press Save to use it, or Try it first.");}

 async function post(id,body,what){const w=W(id);const prev={id,override:w.override||null,preset:w.preset==="pro"?null:w.preset,label:w.label};
  const j=await api(`/api/writers/${encodeURIComponent(id)}${what==="reset"?"/reset":""}`,what==="reset"?{}:body);
  if(!j.ok){msg(j.error||"failed",true);return false;}
  if(what!=="undo")S.undo.push(prev);delete S.drafts[id];await load(true);return true;}

 async function onClick(e){const b=e.target.closest("button");if(!b||!card().contains(b))return;
  if(b.dataset.wid){if(b.dataset.wid===S.sel)return;S.sel=b.dataset.wid;drawList();drawDetail();
   if(matchMedia("(max-width:760px)").matches){const d=q(".wp-detail");if(d)d.scrollIntoView({behavior:"smooth",block:"start"});}return;}
  const w=W(S.sel);if(!w)return;
  if(b.id==="wp_save"){b.disabled=true;const t=q("#wp_text").value;
   if(t.length>8000){msg("The prompt is too long (at most 8000 characters).",true);b.disabled=false;return;}
   if(await post(w.id,{prompt:t,preset:q("#wp_preset").value})){msg(`Saved. ${W(w.id).override?"Your edit":"The preset"} is now in use.`);}
   const s=q("#wp_save");if(s)s.disabled=false;}
  else if(b.id==="wp_reset"){if(!await UI.ask({title:`Reset "${w.label}"?`,text:"It goes back to the built-in words. You can undo this.",yes:"Reset it"}))return;
   if(await post(w.id,null,"reset"))msg("Back to the built-in default.");}
  else if(b.id==="wp_undo"){const u=S.undo.pop();if(!u){sync();return;}
   const ok=await post(u.id,{prompt:u.override,preset:u.preset},"undo");
   if(ok){S.sel=u.id;drawList();drawDetail();msg(`Undone: "${u.label}" is back to what it was.`);}else S.undo.push(u);}
  else if(b.id==="wp_try"){if(S.trying)return;S.trying=true;b.disabled=true;const out=q(".wp-out");out.classList.remove("err");out.textContent="Writing…";
   const id=w.id;const j=await api(`/api/writers/${encodeURIComponent(id)}/try`,{sample:q("#wp_sample").value,prompt:q("#wp_text").value});
   S.trying=false;S.outs[id]=j.ok?{text:j.output||"(empty reply)"}:{text:j.error||"failed",err:true};
   if(S.sel===id){const o=q(".wp-out");if(o){o.textContent=S.outs[id].text;o.classList.toggle("err",!j.ok);}const tb=q("#wp_try");if(tb)tb.disabled=false;}}}

 window.addEventListener("beforeunload",e=>{if(Object.keys(S.drafts).length){e.preventDefault();e.returnValue="";}});
 const root=document.querySelector("main")||document.body;
 new MutationObserver(()=>{mount();mountTB();}).observe(root,{childList:true,subtree:true});mount();mountTB();
})();
