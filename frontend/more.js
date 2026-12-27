// ---- More: everything that is not needed for every picture, one tap deeper -----------------------------------------------------
(()=>{
 const {$,esc,ic}=UI;
 // [address, name, what it is for]
 const PLACES=[["#/optimize","Prompt Lab","grow prompts from an idea and vote on the results"],
  ["#/captions","Captions","label the training pictures, then build and train"],
  ["#/settings","Models and settings","switches, model folders, writer prompts, the Troubleshooting PIN"]];
 const row=([href,name,note])=>`<a class="place" href="${href}"><span><b>${esc(name)}</b><small>${esc(note)}</small></span>${ic("go")}</a>`;
 render.more=()=>{$("#view-more").innerHTML=`<header class="top"><h1>More</h1></header><div class="list">${PLACES.map(row).join("")}</div>`;};
})();
