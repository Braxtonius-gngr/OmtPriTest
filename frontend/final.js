// ---- The exact prompt, shown before it is sent: window.OMTFinal (loaded before app.js) -----------------------------------
// Every tool that makes a picture or clip has one panel: the full text, with what OMT adds marked and explained, and an
// "Edit" that sends exactly what is in the box and nothing else. Own words stay plain; the server answers /api/prompt/final
// with the same functions a render uses, so the panel and the render cannot disagree.
(()=>{
 const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/"/g,"&quot;");
 const panels=new Set(),SW=["auto_trigger","ref_legend","video_negative","pan2_rewrite"];   // the switches a panel can flip (Models & Settings holds them all)
 const sw=(k,on)=>SW.includes(k)?`<button type="button" class="ghost fp-sw" data-sw="${k}" data-to="${on?1:0}">${on?"Turn on":"Turn off"}</button>`:"",off=k=>sw(k,false);
 // attach(anchor, get, {refs}): get() -> the /api/prompt/final body, or null when there is nothing to show yet.
 // Returns {refresh, override}: override() is the edited text, or null.
 function attach(anchor,get,opt={}){if(!anchor)return{refresh(){},override:()=>null};
  const box=document.createElement("details");box.className="fp";box.open=opt.open!==false;
  box.innerHTML=`<summary>${esc(opt.title||"Exact prompt that will be sent")} <span class="fp-n"></span></summary><div class="fp-body" aria-live="polite"></div>`;
  anchor.before(box);
  let own=null,base="",last=null,t=null,seq=0,force=false;
  const body=box.querySelector(".fp-body"),count=box.querySelector(".fp-n");
  const draw=()=>{if(own!=null)return;const j=last;
   if(!j){body.innerHTML=`<div class="hint">${esc(opt.empty||"Write a prompt to see it here.")}</div>`;count.textContent="";return;}
   if(j.hidden){body.innerHTML=`<div class="hint">Prompts are hidden on this box (Models &amp; Settings).</div>`;count.textContent="";return;}
   if(j.error){body.innerHTML=`<div class="fp-bad">${esc(j.error)}</div>`;count.textContent="";return;}
   const add=(j.parts||[]).filter(p=>p.by==="omt");count.textContent=add.length?`· ${add.length} added by OMT`:"· only your words";
   body.innerHTML=`<div class="fp-text">${(j.parts||[]).map(p=>p.by==="omt"?`<mark title="${esc(p.why)}">${esc(p.text)}</mark>`:esc(p.text)).join("")}</div>
    ${add.length?`<ul class="fp-why">${add.map(p=>`<li><mark>${esc(p.text.trim().length>48?p.text.trim().slice(0,46)+"…":p.text.trim())}</mark> ${esc(p.why)} ${off(p.switch)}</li>`).join("")}</ul>`:""}
    ${j.negative&&j.negative.trim()?`<div class="hint">Negative prompt: ${esc(j.negative)}${j.negative_why?` <em>(${esc(j.negative_why)})</em> ${/^LTX/.test(j.negative_why)?off("video_negative"):""}`:""}</div>`:""}
    ${j.rewrite?`<div class="hint">${esc(j.rewrite)} ${off("pan2_rewrite")}</div>`:""}
    ${(j.off||[]).map(o=>`<div class="hint">Turned off: ${esc(o.what)} ${sw(o.switch,true)}</div>`).join("")}
    ${opt.note?`<div class="hint">${esc(opt.note)}</div>`:""}
    ${j.refused?`<div class="fp-bad" role="alert">${esc(j.refused)}</div>`:""}
    ${opt.edit===false?"":`<button type="button" class="ghost fp-edit">Edit before sending</button>`}`;
   body.querySelectorAll("[data-sw]").forEach(b=>b.onclick=async()=>{b.disabled=true;let r;
    try{r=await(await fetch("/api/writer-settings",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({[b.dataset.sw]:b.dataset.to==="1"})})).json();}catch(e){r={error:"lost connection"};}
    if(!r.ok){b.disabled=false;b.insertAdjacentHTML("afterend",` <span class="fp-bad">Could not save the switch: ${esc(r.error||"refused")}</span>`);return;}
    panels.forEach(p=>p.box.isConnected&&p.refresh(true));});
   const e=body.querySelector(".fp-edit");if(e)e.onclick=()=>edit(j.prompt);};
  const edit=text=>{own=text;count.textContent="· edited by you";
   body.innerHTML=`<textarea class="fp-own" rows="5" aria-label="Exact prompt, sent as written"></textarea><div class="hint">Sent exactly as written here; OMT adds nothing.${opt.editNote?" "+esc(opt.editNote):""}</div><button type="button" class="ghost fp-back">Back to automatic</button>`;
   const a=body.querySelector("textarea");a.value=text;a.focus();a.addEventListener("input",ev=>{ev.stopPropagation();own=a.value;});
   body.querySelector(".fp-back").onclick=()=>{own=null;draw();refresh();};};
  async function load(){if(!box.open&&own==null)return;let q=null;try{q=await get();}catch(e){last={error:e.message};return draw();}
   const key=JSON.stringify(q);
   if(own!=null&&key!==base){own=null;}   // the boxes changed after an edit: the edit was of another prompt
   if(key===base&&last&&!last.error&&own==null&&!force)return;
   force=false;
   base=key;if(!q){last=null;return draw();}
   const n=++seq;let j;try{j=await(await fetch("/api/prompt/final",{method:"POST",headers:{"Content-Type":"application/json"},body:key})).json();}catch(e){j={error:"Could not read the exact prompt: lost connection."};}
   if(n!==seq)return;last=j.ok?j:{error:j.error||"Could not read the exact prompt."};draw();}
  const refresh=again=>{if(again===true)force=true;clearTimeout(t);t=setTimeout(load,250);};
  const P={refresh,override:()=>own!=null&&own.trim()?own:null,box};
  box.addEventListener("toggle",()=>{if(box.open)refresh();});
  const card=opt.scope||anchor.closest(".card")||anchor.parentElement;
  ["input","change","click"].forEach(k=>card.addEventListener(k,e=>{if(!box.contains(e.target))refresh();}));
  for(const p of[...panels])if(!p.box.isConnected)panels.delete(p);
  panels.add(P);refresh();return P;}
 // a switch in Models & Settings, or the hide switch, changes every panel
 addEventListener("omt:priv",()=>panels.forEach(p=>p.box.isConnected&&p.refresh(true)));
 // body(o, panel): the request with the edited text in place of everything OMT would have sent
 const apply=(o,panel)=>{const t=panel&&panel.override();if(t==null)return o;const b={...o,prompt:t,no_auto_trigger:true,_final:true};delete b.prompt_ref;return b;};
 window.OMTFinal={attach,apply};
})();
