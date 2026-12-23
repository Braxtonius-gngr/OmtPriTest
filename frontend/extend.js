// ---- Extend a picture (outpainting): window.OMTExtend (loaded before app.js, mounted by the Image page) -------------------
// Pick a picture, a new shape and where the picture sits; the server fills the new space and puts the real picture back.
(()=>{
 const INSTR="Outpaint the image: replace the solid gray areas with a seamless continuation of the scene, keeping the existing picture unchanged.";
 const MIN_AREA=1024*1024,MAX_AREA=1536*1536,rnd=x=>Math.floor(x+0.5);
 // the same sums as backend/extend.py plan(): the preview must show the size the server makes (test_extend.py compares them)
 function axis(photo,before,after){const add=before+after;if(add<=0)return[photo,0];
  let full=rnd((photo+add)/32)*32;if(full-photo<16)full+=32;return[full,rnd((full-photo)*before/add)];}
 function plan(w,h,s){let[l,r,t,b]=s.map(v=>Math.max(0,+v||0));
  if([l,r,t,b].some(v=>!isFinite(v)||v>400))return{error:"Each side can grow by at most 400%."};
  if(l+r+t+b<=0)return{error:"Nothing to add yet: pick a shape, or type how much to add."};
  l=w*l/100;r=w*r/100;t=h*t/100;b=h*b/100;const area=(w+l+r)*(h+t+b);
  const k=area>MAX_AREA*1.01?Math.sqrt(MAX_AREA/area):area<MIN_AREA?Math.sqrt(MIN_AREA/area):1;
  const pw=Math.max(16,rnd(w*k)),ph=Math.max(16,rnd(h*k)),[W,x]=axis(pw,l*k,r*k),[H,y]=axis(ph,t*k,b*k),kept=pw*ph/(W*H);
  if(kept<1/6)return{error:"That is too much new space for one go. Extend it part of the way, then extend the result."};
  return{width:W,height:H,x,y,pw,ph,scale:k,kept};}
 // a target shape (width / height) and a place (0 start, .5 middle, 1 end) -> % to add on [left,right,top,bottom]
 function sides(w,h,ratio,at){const f=v=>Math.round(v*100)/100;
  if(w/h<ratio){const add=(h*ratio-w)/w*100;return[f(add*at),f(add*(1-at)),0,0];}
  const add=(w/ratio-h)/h*100;return[0,0,f(add*at),f(add*(1-at))];}
 const SHAPES=[["wide","Widescreen 16:9",16/9],["tall","Tall 9:16",9/16],["square","Square",1],["all","A bit on every side",null]];
 let card=null,sel=null,dim=null,shape="wide",panel=null,seq=0;
 const q=s=>card.querySelector(s),IN=["#ex_l","#ex_r","#ex_t","#ex_b"],vals=()=>IN.map(i=>+q(i).value||0);
 const item=()=>state.library.find(i=>i.id===sel);
 function fill(){if(!dim||!shape)return;const s=SHAPES.find(x=>x[0]===shape),v=s[2]?sides(dim.w,dim.h,s[2],+q("#ex_at").value):[25,25,25,25];
  IN.forEach((i,k)=>q(i).value=v[k]);}
 function preview(){const pv=q(".ex-pv"),info=q(".ex-info"),it=item();
  card.querySelectorAll("[data-shape]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.shape===shape)));
  q("#ex_at").disabled=shape==="all"||!shape;
  const say=(t,bad)=>{info.textContent=t;info.classList.toggle("ex-bad",!!bad);};
  if(!it||!dim){pv.hidden=true;say("Pick a picture to see how it will be extended.");return null;}
  const p=plan(dim.w,dim.h,vals());
  if(p.error){pv.hidden=true;const same=shape&&shape!=="all"&&!vals().some(v=>v>0);say(same?"This picture already has that shape. Pick another shape, or type how much to add.":p.error,!same);return null;}
  pv.hidden=false;pv.style.aspectRatio=p.width+" / "+p.height;pv.style.width=`min(100%, ${Math.round(320*p.width/p.height)}px)`;
  const im=pv.querySelector("img");if(im.dataset.id!==String(it.id)){im.dataset.id=it.id;im.src=it.thumb||it.b64;}
  Object.assign(im.style,{left:p.x/p.width*100+"%",top:p.y/p.height*100+"%",width:p.pw/p.width*100+"%",height:p.ph/p.height*100+"%"});
  say(`Makes ${p.width} × ${p.height}. The striped part, ${Math.round((1-p.kept)*100)}% of the new picture, is made up by the AI.`
   +(p.scale<0.995?` Your picture is shrunk to ${Math.round(p.scale*100)}% to fit the size this model can make.`:p.scale>1.005?` Your picture is enlarged to ${Math.round(p.scale*100)}%: this model needs at least 1 megapixel.`:""));
  return p;}
 async function choose(id,src){const n=++seq;sel=id;dim=null;if(!q("#ex_go").disabled)q("#ex_busy").textContent="";draw();if(id==null)return;
  const it=item(),d=await imgDims(it?it.b64:src);if(n!==seq)return;dim=d;fill();preview();panel&&panel.refresh();}
 function draw(){if(!card||!card.isConnected)return;const box=q(".ex-pick"),top=box.scrollTop;
  box.innerHTML=state.library.filter(i=>i.kind==="image").map(i=>`<img class="thumb${sel===i.id?" sel":""}" data-xid="${i.id}" src="${i.thumb||i.b64}" loading="lazy" alt="">`).join("")+uploadBtn("Upload");
  box.scrollTop=top;
  box.querySelectorAll(".thumb").forEach(t=>t.onclick=()=>{const id=lid(t.dataset.xid);choose(sel===id?null:id);});
  wireUploads(box,ids=>{if(ids.length)choose(ids[0]);else draw();});
  preview();}
 // the words sent: the add-on's instruction, then the user's description when there is one
 const parts=()=>{const t=q("#ex_scene"),ref=OMTPriv.ref(t),s=t.value.trim();return ref?[INSTR," Scene: ",{ref}]:s?[INSTR," Scene: ",s]:[INSTR];};
 async function send(o,busy,show){
  const mini=!!window.OMTShow,jid=mini?OMTShow.newJobId("extend"):null;
  const resubmit=nid=>post("/api/extend",{...o,seed:freshSeed(o.seed),job:nid});
  if(mini)try{OMTShow.open({mode:'mini',jobId:jid,kind:"extend",title:"Extend picture",...show,resubmit});}catch(e){console.warn("mini show:",e);}
  const L=live(busy,"extending",jid);
  try{const r=await post("/api/extend",{...o,job:jid||L.job});if(mini)safeShow(()=>OMTShow.settle(jid,r));if(!r.ok)throw new Error(r.error||"the server refused");return r;}
  catch(e){if(mini&&!(e instanceof TypeError))safeShow(()=>OMTShow.settle(jid,{ok:false,error:e instanceof SyntaxError?"the server answered with an error":(e.message||"failed")}));
   throw e instanceof TypeError?new Error("lost connection to the server. The job may still be running: see the Running tab"):e;}
  finally{L.stop();}}
 async function run(){const busy=q("#ex_busy"),btn=q("#ex_go"),it=item();
  if(!it||!dim){busy.textContent="Pick a picture first.";return;}
  const p=preview();if(!p){busy.textContent=q(".ex-info").textContent;return;}
  const [left,right,top,bottom]=vals(),sv=q("#ex_seed").value.trim(),own=panel.override();
  const words=own!=null?{prompt:own,exact:true}:OMTPriv.field(q("#ex_scene"));
  btn.disabled=true;busy.textContent="working…";
  try{const r=await send({image:it.b64,left,right,top,bottom,...words,seed:sv===""?Math.floor(Math.random()*2**31):+sv,device:state.settings.device,dtype:state.settings.dtype},
    busy,{size:[p.width,p.height],refs:[it.thumb||it.b64],refEls:[q(".ex-pick .thumb.sel")].filter(Boolean),from:btn});
   addRes(q("#ex_res"),r.image,"image");busy.textContent="done: the new picture is below and in your Library";}
  catch(e){busy.textContent="error: "+e.message;}
  finally{btn.disabled=false;refreshLib().then(draw);}}
 function mount(el){card=el;sel=null;dim=null;shape="wide";seq++;
  card.innerHTML=`<h2>Extend a picture</h2>
  <div class="hint">Make a picture wider or taller. Your picture stays as it is and the AI fills in the new space around it. For private use: this add-on's licence bans commercial use.</div>
  <label>Picture to extend</label><div class="ex-pick"></div>
  <label>New shape</label><div class="ex-shapes">${SHAPES.map(s=>`<button type="button" class="ghost" data-shape="${s[0]}">${s[1]}</button>`).join("")}</div>
  <div class="ex-pv" hidden><img alt="Your picture inside the new shape"></div>
  <div class="ex-info hint" aria-live="polite"></div>
  <div class="row"><div><label for="ex_at">Where your picture sits</label><select id="ex_at"><option value="0.5">in the middle</option><option value="0">at the left / top</option><option value="1">at the right / bottom</option></select></div>
   <div><label for="ex_seed">Seed (blank=random)</label><input id="ex_seed" type="number"></div></div>
  <div class="row ex-sides">${[["l","left"],["r","right"],["t","top"],["b","bottom"]].map(([k,n])=>`<div><label for="ex_${k}">Add on the ${n} (%)</label><input id="ex_${k}" type="number" min="0" max="400" step="5" value="0" inputmode="decimal"></div>`).join("")}</div>
  <label for="ex_scene">Describe the whole scene (optional)</label><textarea id="ex_scene" placeholder="e.g. a man on a beach at sunset, cliffs behind him"></textarea>
  <button id="ex_go">Extend picture</button> <span class="hint" id="ex_busy"></span>
  <div id="ex_res" class="grid"></div>`;
  card.querySelectorAll("[data-shape]").forEach(b=>b.onclick=()=>{shape=b.dataset.shape;fill();preview();});
  q("#ex_at").onchange=()=>{fill();preview();};
  IN.forEach(i=>q(i).addEventListener("input",()=>{shape=null;preview();}));
  q("#ex_go").onclick=run;
  panel=OMTFinal.attach(q("#ex_go"),async()=>({...await OMTPriv.compose(parts()),fixed:[[INSTR+(parts().length>1?" Scene: ":""),"the instruction this add-on was trained on: it needs it to know what to fill"]],what:"image",model_id:null}),{open:false});
  draw();}
 function pick(id,src){choose(id,src).then(()=>card.scrollIntoView({block:"start"}));}
 window.OMTExtend={mount,draw,pick,plan,sides,INSTR};
})();
