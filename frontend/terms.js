// ---- mzqv v4 term picker: tap the trained caption terms to build the prompt's opening ----
// The v4 LoRA was trained on "mzqv, <one term per field, in order>, <extras>". Picking terms here writes
// that exact opening at the start of the prompt box and keeps the rest of your text after it.
(()=>{
 const BOXES={im_prompt:"image",rx_what:"remix"};
 const KEY="omt_terms_";
 let T=null;const load=()=>T?Promise.resolve(T):fetch("/static/terms.json",{cache:"no-store"}).then(r=>r.json()).then(j=>T=j);
 const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/"/g,"&quot;");
 const phrase=sel=>{const parts=[T.trigger||"mzqv"];
  T.fields.forEach(f=>{if(sel.f[f.name])parts.push(sel.f[f.name]);});(sel.x||[]).forEach(x=>parts.push(x));return parts.join(", ");};
 const pairs=(sel,changed)=>{(T.pairs||[]).forEach(p=>{if(sel.f[p.when[0]]===p.when[1]&&p.when[0]===changed)sel.f[p.must[0]]=p.must[1];});
  // picking "uncut" clears a forced "no foreskin"
  if(changed==="cut"&&sel.f.cut==="uncut"&&sel.f.foreskin==="no foreskin")delete sel.f.foreskin;};
 const apply=(ta,sel)=>{const prev=ta.dataset.termsPhrase||"";let rest=ta.value;
  if(prev&&rest.startsWith(prev))rest=rest.slice(prev.length);
  else{const m=rest.match(/^\s*mzqv\s*,?/i);if(m&&!Object.keys(sel.f).length&&!(sel.x||[]).length){}}
  rest=rest.replace(/^\s*,?\s*/,"");if(/^mzqv\b/i.test(rest))rest=rest.replace(/^mzqv\s*,?\s*/i,"");
  const ph=(Object.keys(sel.f).length||(sel.x||[]).length)?phrase(sel):"";
  ta.value=ph?(ph+(rest?", "+rest:"")):rest;ta.dataset.termsPhrase=ph;
  ta.dispatchEvent(new Event("input",{bubbles:true}));};
 function attach(ta){if(ta.dataset.termsOn)return;ta.dataset.termsOn=1;
  const id=ta.id,sel=JSON.parse(localStorage.getItem(KEY+id)||'{"f":{},"x":[]}');
  const box=document.createElement("details");box.className="tp";box.innerHTML=`<summary>🏷 mzqv v4 terms <span class="tp-n"></span></summary><div class="tp-b">loading…</div>`;
  ta.insertAdjacentElement("afterend",box);
  const save=()=>localStorage.setItem(KEY+id,JSON.stringify(sel));
  const draw=()=>{const n=Object.keys(sel.f).length+(sel.x||[]).length;box.querySelector(".tp-n").textContent=n?`· ${n} picked`:"";
   box.querySelector(".tp-b").innerHTML=`<div class="tp-hint">Tap one term per row; tap again to clear. Writes <b>mzqv, …</b> in trained order at the start of the prompt and keeps the rest of your text.</div>`+
    T.fields.map(f=>`<div class="tp-row"><span class="tp-k">${esc(f.name)}</span>${f.terms.map(t=>`<button type="button" class="tp-c${sel.f[f.name]===t?" on":""}" data-f="${esc(f.name)}" data-t="${esc(t)}">${esc(t)}</button>`).join("")}</div>`).join("")+
    `<div class="tp-row"><span class="tp-k">extras</span>${(T.extras||[]).map(t=>`<button type="button" class="tp-c${(sel.x||[]).includes(t)?" on":""}" data-x="${esc(t)}">${esc(t)}</button>`).join("")}</div>`+
    `<div class="tp-row"><button type="button" class="ghost tp-a" data-a="rand">🎲 Random</button><button type="button" class="ghost tp-a" data-a="clear">Clear</button></div>`;};
  box.addEventListener("toggle",()=>{if(box.open)load().then(draw);});
  box.addEventListener("click",e=>{const b=e.target.closest("button");if(!b||!T)return;
   if(b.dataset.f){const f=b.dataset.f;if(sel.f[f]===b.dataset.t)delete sel.f[f];else{sel.f[f]=b.dataset.t;pairs(sel,f);}}
   else if(b.dataset.x){const x=b.dataset.x;sel.x=(sel.x||[]).includes(x)?sel.x.filter(y=>y!==x):[...(sel.x||[]),x];}
   else if(b.dataset.a==="clear"){sel.f={};sel.x=[];}
   else if(b.dataset.a==="rand"){sel.f={};T.fields.forEach(f=>{sel.f[f.name]=f.terms[Math.floor(Math.random()*f.terms.length)];});
    (T.pairs||[]).forEach(p=>{if(sel.f[p.when[0]]===p.when[1])sel.f[p.must[0]]=p.must[1];});
    if(sel.f.cut==="uncut"&&sel.f.foreskin==="no foreskin")sel.f.foreskin="covering";sel.x=[];}
   save();apply(ta,sel);draw();});
  load().then(()=>{if(ta.value.startsWith(phrase(sel)))ta.dataset.termsPhrase=phrase(sel);const n=Object.keys(sel.f).length+(sel.x||[]).length;box.querySelector(".tp-n").textContent=n?`· ${n} picked`:"";});}
 const scan=()=>Object.keys(BOXES).forEach(id=>{const ta=document.getElementById(id);if(ta)attach(ta);});
 new MutationObserver(scan).observe(document.querySelector("main")||document.body,{childList:true,subtree:true});scan();
})();
