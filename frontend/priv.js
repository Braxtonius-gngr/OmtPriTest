// ---- OMT privacy on the page: window.OMTPriv (loaded before app.js). The prompt fed to a model stays on the server unless
// Troubleshooting is unlocked (or the "Hide prompts" switch is off). Pages render prompt text and "what was sent" only when
// OMTPriv.unlocked (or hiding is off). A box holding an AI rewrite keeps the user's own words and carries the rewrite as a
// reference (el.dataset.promptRef); every submit that reads the box sends <field>_ref. Typing in the box drops the reference.
(()=>{
 // start from the last state the server answered (display only: the server stays the authority); hide until one is known
 let C=null;try{C=JSON.parse(localStorage.getItem("omt_priv")||"null");}catch(_){}
 const P=window.OMTPriv=C&&typeof C==="object"?{unlocked:!!C.unlocked,hiding:!!C.hiding,hidePrompts:!!C.hidePrompts,hasPin:!!C.hasPin,minutesLeft:0,remembered:false,ready:false}
  :{unlocked:false,hiding:true,hidePrompts:true,hasPin:false,minutesLeft:0,remembered:false,ready:false};
 const TAG="✨ rewritten — sent as written";
 const sig=()=>[P.ready,P.unlocked,P.hiding,P.hasPin,P.minutesLeft,P.remembered].join();
 let timer=null,inflight=null;
 // GET /api/debug/state -> {ok, has_pin, unlocked, hide_prompts, minutes_left}; fires "omt:priv" when anything changed
 P.refresh=()=>{if(inflight)return inflight;const was=sig();
  inflight=fetch("/api/debug/state",{cache:"no-store"}).then(r=>r.json()).then(j=>{if(!j||!j.ok)return P;
    P.unlocked=!!j.unlocked;P.hidePrompts=!!j.hide_prompts;P.hiding=P.hidePrompts&&!P.unlocked;P.hasPin=!!j.has_pin;
    P.minutesLeft=Math.max(0,+j.minutes_left||0);P.remembered=!!j.remembered&&P.unlocked;P.ready=true;
    try{localStorage.setItem("omt_priv",JSON.stringify({unlocked:P.unlocked,hiding:P.hiding,hidePrompts:P.hidePrompts,hasPin:P.hasPin}));}catch(_){}
    return P;})
   .catch(()=>P)
   .finally(()=>{inflight=null;if(sig()!==was)dispatchEvent(new CustomEvent("omt:priv",{detail:P}));
    clearTimeout(timer);if(document.visibilityState!=="hidden")timer=setTimeout(P.refresh,P.unlocked?30000:120000);});
  return inflight;};
 document.addEventListener("visibilitychange",()=>{if(document.visibilityState==="visible")P.refresh();else clearTimeout(timer);});

 // ---- references held by boxes ----
 const tracked=new Set();
 function tag(el,text,cls){let t=el._privTag;
  if(!t){t=document.createElement("span");t.className="rw-tag";t.setAttribute("role","status");(el.closest(".rw-wrap")||el).after(t);el._privTag=t;}
  t.className="rw-tag"+(cls?" "+cls:"");t.textContent=text;}
 function untag(el){if(el._privTag){el._privTag.remove();el._privTag=null;}}
 // setRef(el, ref, tagText?, placeholder?): the box keeps its words (or stays empty with a placeholder) and sends the ref
 // moving: the words of a box that are on their way to the server. Another choice, or Clear, takes the box over: what arrives then is dropped
 const moving=new WeakMap();
 P.setRef=(el,ref,text,ph)=>{if(!el||!ref)return;moving.delete(el);el.dataset.promptRef=ref;el.dataset.promptRefFor=el.value;tracked.add(el);
  if(ph!=null){if(el.dataset.privPh==null)el.dataset.privPh=el.getAttribute("placeholder")||"";el.setAttribute("placeholder",ph);}
  tag(el,text||TAG);};
 P.clearRef=el=>{if(!el)return;moving.delete(el);delete el.dataset.promptRef;delete el.dataset.promptRefFor;tracked.delete(el);untag(el);
  if(el.dataset.privPh!=null){el.setAttribute("placeholder",el.dataset.privPh);delete el.dataset.privPh;}};
 // the box's reference, or null; a box whose text changed since (typing, a preset, a page filling it) has none
 P.ref=el=>{if(!el||!el.dataset||!el.dataset.promptRef)return null;if(el.value!==el.dataset.promptRefFor){P.clearRef(el);return null;}return el.dataset.promptRef;};
 // a request field from a box: {prompt: words} or {prompt: words, prompt_ref: id} (the server puts the held text in)
 P.field=(el,name="prompt")=>{const o={[name]:el?el.value:""},r=P.ref(el);if(r)o[name+"_ref"]=r;return o;};
 // a part for compose(): the held text's {ref}, else the box's words
 P.part=el=>{const r=P.ref(el);return r?{ref:r}:(el?el.value:"");};
 P.isRef=p=>!!p&&typeof p==="object";
 // compose(parts, sep): parts are strings and {ref}; empty parts dropped, the rest joined with sep. No ref: the text is
 // joined here, {prompt}. Any ref: the server joins them and keeps the result, {prompt_ref}. Throws with the server's message.
 P.compose=async(parts,sep="")=>{parts=(parts||[]).filter(p=>P.isRef(p)||String(p??"").trim());
  if(!parts.some(P.isRef))return{prompt:parts.map(String).join(sep)};
  const res=await fetch("/api/prompt_ref/compose",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({parts,sep})});
  let j;try{j=await res.json();}catch(_){j={ok:false,error:"HTTP "+res.status};}
  if(!j.ok)throw new Error(j.error||"could not make the prompt");return{prompt:"",prompt_ref:j.prompt_ref};};
 // a library item's stored prompt as a reference (Library "Send to Image / Film" while prompts are hidden)
 const postJ=async(u,b)=>{const res=await fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)});
  try{return await res.json();}catch(_){return{ok:false,error:"HTTP "+res.status};}};
 P.libRef=async file=>{const j=await postJ("/api/library/prompt_ref",{file});if(!j.ok)throw new Error(j.error||"no prompt for that item");return j.prompt_ref;};
 P.libRefs=async files=>{if(!files.length)return{};const j=await postJ("/api/library/prompt_ref",{files});if(!j.ok)throw new Error(j.error||"could not get the prompts");return j.prompt_refs||{};};

 // words that are only lent to a box (taken from a Library item, a preset or the Prompt Lab). While prompts are hidden, or once they are hidden
 // again (you lock, or the 30 minutes are over), the box holds them as a reference: still sent, not read. Words changed since are the person's own.
 const lent=new Map();
 const putAway=(el,l)=>{if(!el.isConnected||!l.words||el.value!==l.words)return;el.value="";el.dispatchEvent(new Event("input",{bubbles:true}));tag(el,"One moment…");moving.set(el,l);
  const mine=()=>moving.get(el)===l&&moving.delete(el),no=why=>{untag(el);if(window.UI&&!el.value)UI.toast(`${why}, so the box is empty. Take the words again.`,{ms:9000});};
  postJ("/api/prompt_ref/compose",{parts:[l.words],sep:""}).then(j=>{if(!mine())return;if(!j.ok)return no("The server did not take the words"+(j.error?` (${j.error})`:""));if(el.value)return untag(el);   // you wrote something meanwhile
   P.setRef(el,j.prompt_ref,l.text,l.ph);el.dispatchEvent(new Event("change",{bubbles:true}));}).catch(()=>{if(mine())no("The words did not reach the server");});};
 P.lend=(el,text,ph)=>{if(!el)return;const l={words:el.value,text,ph};lent.delete(el);moving.delete(el);if(P.hiding)putAway(el,l);else lent.set(el,l);};
 addEventListener("omt:priv",()=>{if(P.hiding)for(const [el,l] of [...lent]){lent.delete(el);putAway(el,l);}});

 // typing in a box drops its reference (and the tag): from then on the box's words are sent
 document.addEventListener("input",e=>{const el=e.target;if(el&&el.dataset&&el.dataset.promptRef&&el.value!==el.dataset.promptRefFor)P.clearRef(el);},true);
 // an expired reference (410 "prompt reference expired: make it again"): drop it from every box that sent it; the page
 // shows the server's message through its usual error path
 const _f=window.fetch.bind(window);
 window.fetch=(u,o)=>{const p=_f(u,o);
  try{const b=o&&typeof o.body==="string"?o.body:"";
   if(b.includes("pr_"))p.then(res=>{if(res.status!==410)return;const ids=new Set(b.match(/pr_[0-9a-f]{16}/g)||[]);
    for(const el of [...tracked]){if(!el.isConnected){tracked.delete(el);continue;}
     if(ids.has(el.dataset.promptRef)){P.clearRef(el);tag(el,"That rewrite expired: ✨ again, or your words are sent","rw-tag-err");
      const t=el._privTag;setTimeout(()=>{if(el._privTag===t)untag(el);},10000);}}
    dispatchEvent(new CustomEvent("omt:ref-expired",{detail:{ids:[...ids]}}));}).catch(()=>{});}catch(_){}
  return p;};
 P.refresh();
})();
