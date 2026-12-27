// ---- Extend a picture (outpainting): window.OMTExtend (loaded before app.js, which mounts it on the Make page) -----------------
// The picture in the viewfinder gets a new shape; the server fills the new space and puts the real picture back. make.js asks
// for the drawing of the new frame, the words on the buttons and the request.
(()=>{
 const INSTR="Outpaint the image: replace the solid gray areas with a seamless continuation of the scene, keeping the existing picture unchanged.";
 const MODEL="qwen-extend";   // backend/extend.py SPEC
 const MIN_AREA=1024*1024,MAX_AREA=1536*1536,rnd=x=>Math.floor(x+0.5);
 // the same sums as backend/extend.py plan(): the preview must show the size the server makes (test_extend.py compares them)
 function axis(photo,before,after){const add=before+after;if(add<=0)return[photo,0];
  let full=rnd((photo+add)/32)*32;if(full-photo<16)full+=32;return[full,rnd((full-photo)*before/add)];}
 function plan(w,h,s){let[l,r,t,b]=s.map(v=>Math.max(0,+v||0));
  if([l,r,t,b].some(v=>!isFinite(v)||v>400))return{error:"Each side can grow by at most 400%."};
  if(l+r+t+b<=0)return{error:"Nothing to add yet: choose a shape, or type how much to add."};
  l=w*l/100;r=w*r/100;t=h*t/100;b=h*b/100;const area=(w+l+r)*(h+t+b);
  const k=area>MAX_AREA*1.01?Math.sqrt(MAX_AREA/area):area<MIN_AREA?Math.sqrt(MIN_AREA/area):1;
  const pw=Math.max(16,rnd(w*k)),ph=Math.max(16,rnd(h*k)),[W,x]=axis(pw,l*k,r*k),[H,y]=axis(ph,t*k,b*k),kept=pw*ph/(W*H);
  if(kept<1/6)return{error:"That is too much new space for one go. Extend it part of the way, then extend the result."};
  return{width:W,height:H,x,y,pw,ph,scale:k,kept};}
 // a target shape (width / height) and a place (0 start, .5 middle, 1 end) -> % to add on [left,right,top,bottom]
 function sides(w,h,ratio,at){const f=v=>Math.round(v*100)/100;
  if(w/h<ratio){const add=(h*ratio-w)/w*100;return[f(add*at),f(add*(1-at)),0,0];}
  const add=(w/ratio-h)/h*100;return[0,0,f(add*at),f(add*(1-at))];}
 const SHAPES=[["wide","Wide",16/9,"16 : 9, for a screen"],["tall","Tall",9/16,"9 : 16, for a phone"],["square","Square",1,"1 : 1"],["all","All round",null,"A bit more on every side"]];
 const LICENCE="For private use: this add-on's licence bans commercial use.",STEPS=6;
 let card=null,sel=null,dim=null,shape="wide",panel=null;
 const q=s=>card.querySelector(s),IN=["#ex_l","#ex_r","#ex_t","#ex_b"],vals=()=>IN.map(i=>+q(i).value||0),named=()=>SHAPES.find(x=>x[0]===shape);
 function fill(){const s=dim&&named();if(!s)return;const v=s[2]?sides(dim.w,dim.h,s[2],+q("#ex_at").value):[25,25,25,25];IN.forEach((i,k)=>q(i).value=v[k]);}
 // the picture in the viewfinder; another one starts from the shape it does not have yet
 function item(){const it=OMTMake.base();if(!it){sel=dim=null;return null;}
  if(sel!==it.id){sel=it.id;dim=it.w>0&&it.h>0?{w:it.w,h:it.h}:null;if(dim){shape=dim.w>dim.h?"tall":"wide";fill();}
   else imgDims(it.b64).then(d=>{it.w=d.w;it.h=d.h;if(sel===it.id){sel=null;OMTMake.redraw();}});}
  return it;}
 // what will be made: plan()'s numbers, or {error}
 function look(){const it=item();if(!it)return{error:"Choose a picture to extend first."};if(!dim)return{error:"Reading the picture…"};const p=plan(dim.w,dim.h,vals());
  return p.error&&named()&&!vals().some(v=>v>0)?{same:1,error:"This picture already has that shape. Choose another, or type how much to add."}:p;}
 const said=p=>p.error||`Makes ${p.width} × ${p.height}. The striped part, ${Math.round((1-p.kept)*100)}% of the new picture, is made up by the AI.`
  +(p.scale<0.995?` Your picture is shrunk to ${Math.round(p.scale*100)}% to fit the size this model can make.`:p.scale>1.005?` Your picture is enlarged to ${Math.round(p.scale*100)}%: this model needs at least 1 megapixel.`:"");
 const across=()=>{const s=named();return!!(dim&&s&&s[2]&&dim.w/dim.h<s[2]);},PLACE=[["0.5","Middle"],["0","Left","Top"],["1","Right","Bottom"]];
 const where=()=>!shape?"Your own":shape==="all"?"Middle":PLACE.find(p=>p[0]===q("#ex_at").value)[across()?1:2]||"Middle";
 // the frame over the viewfinder: the new shape, striped where the AI fills in
 function canvas(c,it){const p=look(),of=p.error?dim?{width:dim.w,height:dim.h,x:0,y:0,pw:dim.w,ph:dim.h}:null:p,pc=(a,b)=>(a/b*100).toFixed(3)+"%";
  const h=of?`<div class="frame" style="--ar:${(of.width/of.height).toFixed(4)}"><span class="hatch"></span><img src="${UI.esc(it.server?it.thumb+"?big=1":it.b64)}" alt="Your picture inside the new shape" draggable="false" style="left:${pc(of.x,of.width)};top:${pc(of.y,of.height)};width:${pc(of.pw,of.width)};height:${pc(of.ph,of.height)}"></div>`:"";
  if(c._h!==h){c._h=h;c.innerHTML=h;}}
 function draw(){if(!card)return;const p=look(),i=q(".ex-info");i.textContent=said(p);i.classList.toggle("bad",!!p.error);
  q(".ex-shapes").innerHTML=SHAPES.map(s=>UI.optRow({attr:`data-shape="${s[0]}"`,name:s[1],note:s[3]},s[0]===shape)).join("");}
 // the words sent: the add-on's instruction, then the user's description when there is one
 const parts=()=>{const t=q("#ex_scene"),ref=OMTPriv.ref(t),s=t.value.trim();return ref?[INSTR," Scene: ",{ref}]:s?[INSTR," Scene: ",s]:[INSTR];};
 async function send(o,show){
  const mini=!!window.OMTShow,jid=mini?OMTShow.newJobId("extend"):"ext-"+Date.now(),mk=show.mk;
  const resubmit=nid=>post("/api/extend",{...o,seed:freshSeed(o.seed),job:nid,background:true});
  if(mini)try{OMTShow.open({mode:'mini',jobId:jid,kind:"extend",title:"Extend picture",...show,resubmit});}catch(e){console.warn("mini show:",e);}
  OMTMake.add(mk,jid);
  try{const r=await post("/api/extend",{...o,job:jid,background:true});if(mini)safeShow(()=>OMTShow.settle(jid,r));if(!r.ok){OMTMake.drop(jid);throw new Error(r.error||"the server refused");}return await ending(r,jid,mini,show);}
  catch(e){if(mini&&!(e instanceof TypeError))safeShow(()=>OMTShow.settle(jid,{ok:false,error:e instanceof SyntaxError?"the server answered with an error":(e.message||"failed")}));
   throw e instanceof TypeError?new Error(LOST):e;}}
 async function run(){const btn=q("#ex_go"),bad=t=>OMTMake.say("extend",t,1),it=item(),p=look();bad("");if(p.error)return bad(p.error);if(OMTMake.badSeed("extend","#ex_seed"))return;
  const [left,right,top,bottom]=vals(),own=panel.override(),mk="ex-"+Date.now();let lost=false;
  const words=own!=null?{prompt:own,exact:true}:OMTPriv.field(q("#ex_scene"));
  btn.disabled=true;OMTMake.batch(mk,"extend",{w:p.width,h:p.height,n:1,sec:OMTMake.secs({model:MODEL,w:p.width,h:p.height,steps:STEPS})});
  try{await send({image:it.b64,left,right,top,bottom,...words,seed:OMTMake.seeds(q("#ex_seed").value,"",1)[0],device:state.settings.device,dtype:state.settings.dtype},
    {size:[p.width,p.height],refs:[it.thumb||it.b64],from:btn,mk,later:true});}
  catch(e){lost=e.message===LOST;bad("Not sent: "+e.message);}
  finally{btn.disabled=false;OMTMake.sent(mk,lost);}}
 function mount(el){sel=null;dim=null;shape="wide";
  el.innerHTML=OMTMake.panelHTML("extend",{words:"ex_words",fine:"ex_fine",busy:"ex_busy",cells:[["Model"],["New shape","ex_shapes"],["Sits at"]],
   go:`<button type="button" id="ex_go" class="shutter" data-shutter></button>`,
   sheets:UI.sheetHTML("ex_words","The whole scene",`<textarea id="ex_scene" rows="4" aria-label="Describe the whole scene, if you like" placeholder="Describe the whole scene, if you like" autofocus></textarea>
     <div class="btns"><button type="button" class="chip" data-clear="ex_scene">Clear</button></div><p class="guide">For example: a man on a beach at sunset, cliffs behind him. Without words it goes by the picture alone.</p><div class="sent"><i id="ex_exact"></i></div>`,"inl")
    +UI.sheetHTML("ex_shapes","New shape",`<div class="ex-shapes"></div><p class="hint ex-info" aria-live="polite"></p>
     <div class="flds">${[["l","left"],["r","right"],["t","top"],["b","bottom"]].map(([k,n])=>`<label class="fld">More on the ${n}, in %<input id="ex_${k}" type="number" min="0" max="400" step="5" value="0" inputmode="decimal"></label>`).join("")}
      <label class="fld all">Where your picture sits<select id="ex_at"><option value="0.5">In the middle</option><option value="0">At the left or top</option><option value="1">At the right or bottom</option></select></label></div>`)
    +UI.sheetHTML("ex_fine","Fine tune",`<div class="flds"><label class="fld">Seed<input id="ex_seed" type="number" inputmode="numeric" placeholder="Random"></label></div><p class="hint">${LICENCE}</p>`,"inl fine")});
  card=el;const at=q("#ex_at"),redo=()=>{draw();OMTMake.redraw();};
  q(".ex-shapes").onclick=e=>{const b=e.target.closest("[data-shape]");if(b){shape=b.dataset.shape;fill();redo();}};
  at.onchange=()=>{if(!shape)shape=dim&&dim.w>dim.h?"tall":"wide";fill();redo();};
  IN.forEach(i=>q(i).addEventListener("input",()=>{shape=null;redo();}));
  q("#ex_shapes").addEventListener("sheet:open",draw);q("#ex_go").onclick=run;
  panel=OMTFinal.attach(q("#ex_exact"),async()=>({...await OMTPriv.compose(parts()),fixed:[[INSTR+(parts().length>1?" Scene: ":""),"the instruction this add-on was trained on: it needs it to know what to fill"]],what:"image",model_id:null}),{open:false,title:"What gets sent"});
  OMTMake.panel("extend",{words:"#ex_scene",canvas,cap:()=>{const p=look();return p.same?"It has that shape already":p.error?"That is too much new space":`Makes ${p.width} × ${p.height}, ${Math.round((1-p.kept)*100)}% of it new`;},cells:()=>[OMTMake.short(MODEL),shape?named()[1]:"Your own",where()],
   tap:[()=>UI.sheet({title:OMTMake.short(MODEL),body:`<p>Keeps your picture as it is and makes up the space around it.</p><p class="sub">${LICENCE}</p>`}),null,
    ()=>{if(shape==="all")return UI.toast("Room on every side keeps it in the middle.");UI.choose(at,(at.selectedIndex+1)%3);}],
   go:()=>"Extend it",steps:()=>STEPS,cost:()=>{const p=look();return p.error?null:{model:MODEL,w:p.width,h:p.height,steps:STEPS};},tuned:()=>!!q("#ex_seed").value.trim(),onBase:()=>{if(panel)panel.refresh();}});}
 window.OMTExtend={mount,plan,sides,INSTR};
})();
