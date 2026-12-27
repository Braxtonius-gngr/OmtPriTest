// ---- More: a search over every switch and tool, the pages that are not needed for every picture, the switches in their groups,
// and where everything of the old pages went. The switches themselves live in writers.js (window.OMTSwitches). -------------------
(()=>{
 const {$,$$,esc,ic}=UI;
 /* find */
 // [name, what it is or where it sits, address, other words people may type]. An address can name a part of a page (route() in app.js).
 const PLACES=[["Prompt Lab","Vote on small pictures until the prompt is right","#/optimize","optimizer evolve generations winners population"],
  ["Captions","Label training pictures, check them, then build and train","#/captions","lora training dataset labels"],
  ["Writer prompts","What each AI writer is told, word for word","#/settings/writers","system prompt instructions preset"],
  ["Models","Where each one is loaded from","#/settings/models","hugging face repo folder"],
  ["Prompt helpers","Your auto-prefix, and words a prompt must or must not have","#/settings/helpers","rules check required banned words prefix"],
  ["Runtime","Device and precision","#/settings/runtime","cuda cpu bf16 fp16 dtype"],
  ["Troubleshooting","The PIN that shows hidden prompts on this device","#/settings/pin","unlock lock remember forget hide prompts"]];
 const TOOLS=[...PLACES,
  ["Picture","In Make: words to pictures","#/make/picture","image generate new text prompt batch"],
  ["Edit","In Make: change a picture with words","#/make/edit","remix nude zoom hide face"],
  ["Extend","In Make: more scene around a picture","#/make/extend","outpaint wider taller border"],
  ["Clip","In Make: a clip that starts from a picture","#/make/clip","video image to video animate motion sound end picture last frame"],
  ["Angles","In Make: front, three-quarter, back and a T-pose of one person","#/make/angles","turnaround sheet mesh 3d character"],
  ["Camera moves","In Make, Edit, Camera","#/make/camera","orbit height distance centre pov shot angle"],
  ["Fine tune","In Make: steps, guidance, seed, LoRA, what to leave out","#/make/fine","negative prompt strength batch seeds"],
  ["What gets sent","In Make, under your words","#/make/words","exact prompt preview final"],
  ["Saved prompts","In Make, Picture, under your words","#/make/words","presets"],
  ["Upload","In Library: bring in pictures of your own","#/library","add import file"],
  ["Needs a look","In Library: clips the quick check found something in","#/library/look","review faults bad good mark cut freeze flash"],
  ["Select","In Library: pick it, then use it with others","#/library","pick it in the library tag several many"],
  ["Stacks","In Library: albums, with a PIN if you like","#/library/stacks","add to a stack folder hide lock arrange notes cover"],
  ["Arrange","In Library, in a stack: put clips and notes in order for a film","#/library/stacks","order board movie"],
  ["Join","In Library: several clips into one","#/library","stitch merge clips"],
  ["Meld","In Library: blend 2 to 4 pictures into one","#/library","blend mix"],
  ["Frankenstein","In Library: one figure from parts of 2 to 4 pictures","#/library","parts figure"],
  ["Stir","In Library: mix parts at random","#/library","random mix"],
  ["Recursify","In Library: one small change per picture","#/library","variations"],
  ["Fester","In Library: keep one part exactly, change all the rest","#/library","variations keep"],
  ["Fable","In Library: a story, film beats or pictures from up to 8","#/library","story write"],
  ["Describe","In Library: turn pictures into words for a prompt","#/library","caption words use its words"],
  ["Add sound","In Library or Film: sound that fits a clip","#/library","audio mmaudio"],
  ["Details","In Library: the prompt, model, seed, date and file of one picture","#/library","info metadata size"],
  ["Delete","In Library: moves it to the trash on the box","#/library","trash remove"],
  ["Film idea","In Film: the idea, the style, the route and the length","#/film/idea","story writer beats create fast best robust"],
  ["Cast","In Film: the people in it, up to 4","#/film/cast","characters add to the cast use in a film"],
  ["Cast lock","In Film, Cast: one look per outfit for every beat","#/film/cast","same person turnaround"],
  ["Beats","In Film: one at a time, with its still and its clip","#/film/beats","shots scenes still motion seconds"],
  ["Make the movie","In Film: missing stills, missing clips, then joined with sound","#/film/beats","render all stitch"],
  ["What is being made","In Activity: progress, what waits, cancel","#/activity","running jobs queue stop"],
  ["Finished","In Activity: results, failures and what was sent","#/activity","recent jobs history errors"],
  ["Log","In Activity: errors and warnings, or everything","#/activity","events"],
  ["Sleep by itself","In Activity, The box: turns the machine off when it is idle","#/activity","hibernate auto awake keep billing"],
  ["Ping my phone","In Activity, The box: one line when a film or a clip is done","#/activity","notification notify message alert ntfy discord finished"],
  ["Box tools","In Activity: free the picture memory, restart, update, server log","#/activity/box","restart server update gpu memory ram disk"]];
 // the nine pages there used to be
 const WENT=[["Image","Make: Picture, Edit, Extend and Angles","#/make/picture"],["Image→Video","Make: Clip","#/make/clip"],["Library","Library","#/library"],["Film","Film","#/film"],
  ["Prompt Lab","More: Prompt Lab","#/optimize"],["Models & Settings","More: the switches here, the rest one tap away","#/settings"],["Captions","More: Captions","#/captions"],
  ["Running","Activity","#/activity"],["Box","Activity: The box, Box tools","#/activity/box"]];
 const plain=t=>String(t||"").toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g," ").trim();
 // every word typed must be there, whole or in part, in any order. What has them in its name comes first. null: nothing typed
 const find=(q,sw)=>{const w=plain(q).split(" ").filter(Boolean);if(!w.length)return null;
  const rank=(name,more)=>{const n=plain(name),all=n+" "+plain(more);return!w.every(x=>all.includes(x))?0:!w.every(x=>n.includes(x))?1:n.startsWith(w[0])?3:2;};
  const pick=(l,f)=>l.map((x,i)=>[rank(...f(x)),i,x]).filter(r=>r[0]).sort((a,b)=>b[0]-a[0]||a[1]-b[1]).map(r=>r[2]);
  return{tools:pick(TOOLS,t=>[t[0],t[1]+" "+(t[3]||"")]),switches:pick(sw,s=>[s.name,s.group+" "+s.note])};};
 /* end find */

 let q="";const SW=()=>window.OMTSwitches;
 const place=([name,note,href])=>`<a class="place" href="${href}"><span><b>${esc(name)}</b><small>${esc(note)}</small></span>${ic("go")}</a>`;
 const group=g=>`<button type="button" class="place" data-group="${esc(g)}"><span><b>${esc(g)}</b><small data-tally="${esc(g)}"></small></span>${ic("go")}</button>`;
 function draw(){const h=$("#view-more .hits");if(!h)return;const r=find(q,SW().all()),said=$("#view-more [role=status]");
  if(!r){h.innerHTML=`<div class="list">${PLACES.map(place).join("")}</div><h2>Settings</h2><div class="list">${SW().groups().map(group).join("")}${SW().rows("This device")}</div>
   <h2>Where everything went</h2><dl class="went">${WENT.map(([a,b,href])=>`<dt>${esc(a)}</dt><dd><a href="${href}">${esc(b)}</a></dd>`).join("")}</dl>`;said.textContent="";}
  else{const n=r.tools.length+r.switches.length;said.textContent=n?`${n} found`:"Nothing found";
   h.innerHTML=n?`${r.tools.length?`<div class="list">${r.tools.map(place).join("")}</div>`:""}${r.switches.map(s=>SW().row(s,{group:true})).join("")}`
    :`<p class="none">No switch or tool has “${esc(q.trim())}” in it. Try “check”, “trigger” or “seed”.</p>`;}
  SW().paint();}
 render.more=()=>{const v=$("#view-more");
  if(!v.firstElementChild){v.innerHTML=`<header class="top"><h1 class="sr">More</h1><label class="find">${ic("search")}<input id="mq" type="search" placeholder="Find any switch or tool" aria-label="Find any switch or tool" autocomplete="off" autocapitalize="off" enterkeyhint="search"></label></header><p class="sr" role="status"></p><div class="hits"></div>`;
   $("#mq").oninput=e=>{q=e.target.value;draw();};
   v.addEventListener("click",e=>{const b=e.target.closest("[data-group]");if(b)sheet(b.dataset.group);});}
  draw();SW().load().then(()=>{if($("#p-more").classList.contains("on"))draw();});};
 function sheet(g){if(!SW().ready()){SW().load().then(()=>SW().ready()?sheet(g):UI.toast("Can't reach the server, so the switches can't be read."));return;}
  UI.sheet({title:g,body:SW().rows(g)});SW().paint();}
 addEventListener("omt:priv",()=>{if($("#p-more").classList.contains("on"))SW().paint();});
})();
