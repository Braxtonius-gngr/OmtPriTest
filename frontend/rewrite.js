// ---- OMT AI rewrite on every prose box: a ✨ corner button (tap: rewrite; ▾, Shift+click or long-press: 3 options;
// Alt+R / Alt+Shift+R on the focused box), an Undo chip for 20 s, cancel while loading. Spec section B.
// attachRewrite(el, goal, {model, context, keepPrefix, refs}) — each option is a function read at call time.
// Hidden prompts (omt-show Task 8): the server keeps the rewrite and answers {ref, refs, line}; the box keeps the user's own
// words and holds the ref (OMTPriv.setRef: el.dataset.promptRef + a "✨ rewritten — sent as written" tag); submits send it.
(()=>{
 const esc=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
 const $=s=>document.querySelector(s),val=s=>{const e=$(s);return e?e.value.trim():"";};
 const md=s=>{const e=$(s);return e&&typeof selModel==="function"?selModel(e):null;};
 const ASLEEP="Writer is asleep: try again in a moment";
 const termsPrefix=el=>{const p=el.dataset.termsPhrase||"";return p&&el.value.startsWith(p)?p:"";};
 const lines=(...a)=>a.filter(([,v])=>v&&String(v).trim()).map(([k,v])=>`${k}: ${String(v).trim()}`).join("\n");
 const shots=()=>(typeof state!=="undefined"&&state.shots)||[];
 // reference pictures the box's render will attach, as short role labels in picture order (the server numbers them per model family)
 const nSel=s=>document.querySelectorAll(s+" .thumb.sel").length;
 const castN=()=>typeof state==="undefined"||!state.castIds?0:typeof castItem==="function"?state.castIds.map(castItem).filter(Boolean).length:state.castIds.length;
 const castRoles=()=>Array.from({length:castN()},(_,k)=>k===0?"lead":k===1?"second person":`reference ${k+1}`);   // = filmrun.cast_roles
 const imRefs=()=>{const m=md("#im_model"),n=nSel("#im_refs");   // edit-mode models get the picked refs as reference_images, first pick first
  return m&&m.ref_mode==="edit"&&n?Array.from({length:n},(_,k)=>k?`reference ${k+1}`:"the main reference"):null;};
 const rxRefs=()=>nSel("#rx_base")&&nSel("#rx_src")?["the picture to edit","the source picture"]:null;   // one picture: no labels
 const fmImgRefs=()=>{const m=md("#fm_img");return m&&m.ref_mode==="edit"&&castN()?castRoles():null;};
 const fmVidRefs=()=>{const m=md("#fm_vid");return m&&m.refs&&castN()?["first frame",...castRoles()]:null;};   // h3ref: the still is picture 1

 // where rewrite goes (approved plan's table); data-rw-goal boxes are picked up generically
 const BOXES=[
  ["#im_prompt","image",{model:()=>md("#im_model"),keepPrefix:termsPrefix,refs:imRefs}],
  ["#im_neg","negative",{context:()=>lines(["Image prompt",val("#im_prompt")])}],
  ["#rx_what","edit",{model:()=>md("#rx_model"),keepPrefix:termsPrefix,refs:rxRefs}],
  ["#rx_move","camera",{context:()=>lines(["Edit instruction",val("#rx_what")])}],
  ["#vd_prompt","motion",{model:()=>md("#vd_model")}],
  ["#fm_idea","story",{context:()=>lines(["Director notes / style",val("#fm_style")])}],
  ["#fm_style","style",{context:()=>lines(["Film idea",val("#fm_idea")])}],
  ['#fm_shots textarea[data-f="prompt"]',"image",{model:()=>md("#fm_img"),refs:fmImgRefs,context:el=>{const i=+el.dataset.i;
    return lines(["Film idea",val("#fm_idea")],["Style",val("#fm_style")],
     ["Earlier beats (keep the same cast and look)",shots().slice(0,i).map((x,k)=>`Beat ${k+1}: ${x.prompt||""}`).join("\n")]);}}],
  ['#fm_shots textarea[data-f="motion"]',"motion",{model:()=>md("#fm_vid"),refs:fmVidRefs,context:el=>{const x=shots()[+el.dataset.i]||{};
    return lines(["Film idea",val("#fm_idea")],["Style",val("#fm_style")],["This beat's opening still",x.prompt]);}}],
  ["#op_desc","idea",{model:()=>md("#op_model")}],
  ["#op_style","style",{context:()=>lines(["Idea",val("#op_desc")])}],
  ["#op_avoid","negative",{context:()=>lines(["Idea",val("#op_desc")])}],
  ["#st_pfx","prefix",{}],
 ];

 const ST=new WeakMap();
 function boxLabel(el){const l=el.closest("label");if(l)return l.firstChild&&l.firstChild.textContent||"";
  let p=el.previousElementSibling;while(p&&p.tagName!=="LABEL")p=p.previousElementSibling;return p?p.textContent:"";}

 function attachRewrite(el,goal,opts={}){
  if(!el||ST.has(el)||el.readOnly&&!el.dataset.rwOn)return;
  const wrap=document.createElement("span");wrap.className="rw-wrap"+(el.tagName==="INPUT"?" rw-in":"");
  el.parentNode.insertBefore(wrap,el);wrap.appendChild(el);el.dataset.rwOn=1;
  wrap.insertAdjacentHTML("beforeend",`<span class="rw-btns"><button type="button" class="rw-b" aria-label="AI rewrite">✨</button><button type="button" class="rw-m" aria-label="Show 3 rewrite options" aria-haspopup="listbox">▾</button></span><div class="rw-msg" aria-live="polite"></div>`);
  const st={el,goal,opts,wrap,b:wrap.querySelector(".rw-b"),m:wrap.querySelector(".rw-m"),msg:wrap.querySelector(".rw-msg"),ctrl:null,lastEdit:0};
  ST.set(el,st);
  const sync=()=>{const empty=!el.value.trim();wrap.classList.toggle("rw-has",!empty);
   if(!st.ctrl)st.b.title=empty?"Suggest (AI)":"AI rewrite (Alt+R) · Shift+click or ▾ for 3 options";};
  el.addEventListener("input",()=>{st.lastEdit=Date.now();sync();});sync();
  let lp=null,lpFired=false;
  st.b.addEventListener("pointerdown",()=>{lpFired=false;clearTimeout(lp);lp=setTimeout(()=>{lpFired=true;run(st,3);},500);});
  ["pointerup","pointerleave","pointercancel"].forEach(t=>st.b.addEventListener(t,()=>clearTimeout(lp)));
  st.b.addEventListener("contextmenu",e=>{if(lpFired)e.preventDefault();});
  st.b.addEventListener("click",e=>{clearTimeout(lp);if(lpFired){lpFired=false;return;}run(st,e.shiftKey&&!st.ctrl?3:1);});
  st.m.addEventListener("click",()=>run(st,3));
  return st;}

 function say(st,t,err){st.msg.textContent=t;st.msg.className="rw-msg"+(err?" err":"");clearTimeout(st.msgT);st.msgT=setTimeout(()=>{if(st.msg.textContent===t)st.msg.textContent="";},6000);}

 async function run(st,n){
  if(st.ctrl){st.ctrl.abort();return;}            // tap the spinner: cancel
  closePop(st);clearUndo(st);const el=st.el,prev=el.value,caret=[el.selectionStart,el.selectionEnd],held=window.OMTPriv?OMTPriv.ref(el):null;
  const kp=st.opts.keepPrefix?st.opts.keepPrefix(el):"";
  let ctx=(st.opts.context?st.opts.context(el):"")||el.dataset.rwContext||"";
  if(!prev.trim()&&!ctx.trim())ctx=`Box: ${boxLabel(el).trim()||st.goal}`;
  const m=st.opts.model?st.opts.model(el):null,refs=st.opts.refs?st.opts.refs(el):null;
  st.ctrl=new AbortController();el.readOnly=true;st.wrap.classList.add("rw-busy");st.b.classList.add("spin");
  st.b.textContent="";st.b.title="Cancel rewrite";st.b.setAttribute("aria-label","Cancel rewrite");st.msg.textContent="";
  const t0=Date.now();
  try{
   const res=await fetch("/api/rewrite",{method:"POST",headers:{"Content-Type":"application/json"},signal:st.ctrl.signal,
    body:JSON.stringify({text:prev,goal:st.goal,n,model_label:(m&&m.label)||null,guidance:(m&&m.guidance)||null,context:ctx||null,keep_prefix:kp||null,refs:refs&&refs.length?refs:null,text_ref:held||null})});
   let r;try{r=await res.json();}catch(_){r={ok:false,error:"HTTP "+res.status};}
   if(res.status===503||(!r.ok&&/asleep|unreachable/i.test(r.error||"")))throw new Error(ASLEEP);
   if(!r.ok)throw new Error(r.error||"rewrite failed");
   if(r.ref||r.refs){   // prompts hidden: the rewrite stays on the server, the box keeps the user's words and holds the ref
    const ids=(r.refs&&r.refs.length?r.refs:[r.ref]).filter(Boolean);if(!ids.length)throw new Error("the writer returned nothing");
    done(st);
    if(el.value!==prev||(st.lastEdit>t0&&Date.now()-st.lastEdit<300)){say(st,"Your edits were kept");return;}
    if(n>1)openPop(st,ids.map((_,k)=>`Version ${k+1} (kept on the server: unlock Troubleshooting to read it)`),prev,caret,kp,ids,held);else applyRef(st,ids[0],held);
    return;}
   const fix=t=>{t=String(t||"").trim();if(kp&&!t.startsWith(kp))t=kp+", "+t.replace(/^mzqv\b\s*,?\s*/i,"");else if(kp)t=kp+", "+t.slice(kp.length).replace(/^[\s,.;]+/,"");return t.replace(/,\s*$/,"");};
   const texts=(r.texts&&r.texts.length?r.texts:[r.text]).map(fix).filter(Boolean);
   if(!texts.length)throw new Error("the writer returned nothing");
   done(st);
   if(el.value!==prev||(st.lastEdit>t0&&Date.now()-st.lastEdit<300)){say(st,"Your edits were kept");return;}
   if(n>1)openPop(st,texts,prev,caret,kp);else apply(st,texts[0],prev,caret);
  }catch(e){done(st);if(e.name==="AbortError"){say(st,"Rewrite cancelled");return;}
   say(st,e instanceof TypeError?ASLEEP:(e.message||ASLEEP),true);}
 }
 function done(st){st.ctrl=null;st.el.readOnly=false;st.wrap.classList.remove("rw-busy");st.b.classList.remove("spin");st.b.setAttribute("aria-label","AI rewrite");st.b.textContent="✨";
  const empty=!st.el.value.trim();st.b.title=empty?"Suggest (AI)":"AI rewrite (Alt+R) · Shift+click or ▾ for 3 options";}

 function setVal(el,v){el.value=v;el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));}
 function applyRef(st,ref,held){OMTPriv.setRef(st.el,ref);
  st.b.textContent="✓";setTimeout(()=>{if(!st.ctrl)st.b.textContent="✨";},600);
  showUndo(st,null,null,()=>{if(held&&st.el.value===st.el.dataset.promptRefFor)OMTPriv.setRef(st.el,held);else OMTPriv.clearRef(st.el);});}
 function apply(st,text,prev,caret){const el=st.el;el.classList.add("rw-fade");
  setTimeout(()=>{setVal(el,text);el.classList.remove("rw-fade");},matchMedia("(prefers-reduced-motion: reduce)").matches?0:150);
  st.b.textContent="✓";setTimeout(()=>{if(!st.ctrl)st.b.textContent="✨";},600);showUndo(st,prev,caret);}

 // ---- Undo chip (20 s, countdown ring) ----
 function clearUndo(st){if(st.undo){st.undo.remove();st.undo=null;clearTimeout(st.undoT);}}
 function showUndo(st,prev,caret,undo){clearUndo(st);const c=document.createElement("button");c.type="button";c.className="rw-undo";
  c.innerHTML=`<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8"/></svg>↶ Undo`;
  c.onclick=()=>{if(undo){undo();st.el.focus();clearUndo(st);return;}   // a held rewrite: back to the previous reference (or none)
   setVal(st.el,prev);st.el.focus();try{st.el.setSelectionRange(caret[0],caret[1]);}catch(_){}clearUndo(st);};
  st.msg.before(c);st.undo=c;st.undoT=setTimeout(()=>clearUndo(st),20000);}

 // ---- 3 options popover ----
 function closePop(st){if(st.pop){st.pop.remove();st.pop=null;st.m.classList.remove("on");document.removeEventListener("pointerdown",st.popOut,true);}}
 function openPop(st,texts,prev,caret,kp,ids,held){closePop(st);const p=document.createElement("div");p.className="rw-pop";p.setAttribute("role","listbox");p.setAttribute("aria-label","Rewrite options");
  p.innerHTML=texts.map((t,k)=>`<div class="rw-opt" role="option" tabindex="-1" data-k="${k}"><div class="rw-ot">${(v=>esc(v.length>240?v.slice(0,237)+"…":v))(kp&&t.startsWith(kp)?"… "+t.slice(kp.length).replace(/^[\s,]+/,""):t)}</div><button type="button" class="rw-use" tabindex="-1">Use</button></div>`).join("")
   +`<button type="button" class="rw-pc" aria-label="Close options">✕</button>`;
  st.msg.before(p);st.pop=p;st.m.classList.add("on");
  const opts=[...p.querySelectorAll(".rw-opt")];let i=0;const focus=k=>{i=(k+opts.length)%opts.length;opts.forEach((o,j)=>o.setAttribute("aria-selected",j===i));opts[i].focus();};
  const use=k=>{closePop(st);if(ids)applyRef(st,ids[k],held);else apply(st,texts[k],prev,caret);st.el.focus();};
  p.addEventListener("click",e=>{if(e.target.closest(".rw-pc")){closePop(st);st.el.focus();return;}const o=e.target.closest(".rw-opt");if(o)use(+o.dataset.k);});
  p.addEventListener("keydown",e=>{if(e.key==="ArrowDown"||e.key==="ArrowRight"){e.preventDefault();focus(i+1);}else if(e.key==="ArrowUp"||e.key==="ArrowLeft"){e.preventDefault();focus(i-1);}
   else if(e.key==="Enter"){e.preventDefault();use(i);}else if(e.key==="Escape"){e.preventDefault();closePop(st);st.el.focus();}});
  st.popOut=e=>{if(!p.contains(e.target)&&!st.wrap.querySelector(".rw-btns").contains(e.target))closePop(st);};
  document.addEventListener("pointerdown",st.popOut,true);focus(0);}

 // ---- keyboard: Alt+R / Alt+Shift+R on the focused box ----
 document.addEventListener("keydown",e=>{if(!e.altKey||e.ctrlKey||e.metaKey||e.code!=="KeyR")return;const st=ST.get(document.activeElement);if(!st)return;
  e.preventDefault();run(st,e.shiftKey?3:1);});

 const scan=()=>{BOXES.forEach(([sel,goal,o])=>document.querySelectorAll(sel).forEach(el=>attachRewrite(el,goal,o)));
  document.querySelectorAll("textarea[data-rw-goal],input[data-rw-goal]").forEach(el=>attachRewrite(el,el.dataset.rwGoal,{keepPrefix:termsPrefix}));};
 window.attachRewrite=attachRewrite;
 let q=false;new MutationObserver(()=>{if(q)return;q=true;requestAnimationFrame(()=>{q=false;scan();});}).observe(document.body,{childList:true,subtree:true});scan();
})();
