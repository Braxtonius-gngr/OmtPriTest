// For the pages at /old, which do not say so themselves: somebody is here. It keeps the box awake (backend/idle.py) and the phone
// quiet (backend/ping.py). app.py puts it into those pages; the pages of today say it in activity.js.
(()=>{let at=-6e4;
 const say=()=>{const now=performance.now();if(document.visibilityState==="hidden"||now-at<6e4)return;at=now;fetch("/api/jobs?preview=0&idle=0",{cache:"no-store"}).catch(()=>{});};
 ["pointerdown","keydown","input","wheel","visibilitychange"].forEach(e=>document.addEventListener(e,say,{passive:true,capture:true}));say();
})();
