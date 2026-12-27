"""The new pages (2026-12-27): nothing that could be done before is gone, and the look keeps to its own rules.
These read the page's source; how it behaves in a browser was walked by hand (see the design document)."""
import json, re, shutil, subprocess
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[2] / "frontend"
read = lambda name: (FRONT / name).read_text(encoding="utf-8")
PAGES = [p for p in sorted(FRONT.glob("*.js")) if p.name not in ("production.js",)]
CODE = "\n".join(p.read_text(encoding="utf-8") for p in PAGES)

# every field and button of the pages before this change (7df4440); a name ending in _* is made for each of p, i or k
OLD = """
im_model im_cust im_refs im_i2s im_prompt im_neg im_w im_h im_steps im_cfg im_seed im_batch im_lora im_loras im_pfx im_rules im_go
tr_ref tr_model tr_seed tr_sheet tr_mesh tr_go
rx_base rx_src rx_what rx_presets rx_orbit rx_elev rx_frame rx_focus rx_face rx_move rx_shots rx_angles rx_keep rx_model rx_seed rx_go
ex_at ex_seed ex_scene ex_go
vd_src vd_go
fm_routes fm_img fm_isteps fm_vid fm_vsteps fm_vcfg fm_vw fm_vh fm_vfps fm_seed fm_lora fm_loras fm_chain fm_cast fm_cast_clr fm_idea fm_style
fm_total fm_clip fm_beats fm_deep fm_create fm_upgrade fm_lock fm_add fm_allimg fm_allvid fm_movie fm_run_cx fm_run_pv fm_run_retry
op_model op_n op_seed op_q op_level op_desc op_avoid op_style op_start op_evolve op_export op_cont
cp_auto cp_redo cp_build cp_train cp_off cp_load cp_file cp_f cp_t cp_show cp_mo
ah_on ah_min ah_keep rn_err bx_ref bx_free bx_rst bx_upd
st_dev st_dt st_pfxon st_pfx st_rules st_req st_ban st_save
tb_setpin tb_unlock tb_remember tb_lock wp_text wp_save wp_reset wp_preset wp_sample wp_try wp_undo
""".split()
CLIP = "model cust prompt neg w h nf fps steps cfg seed lora loras vls vlf".split()


def test_every_old_control_is_still_there():
    gone = [i for i in OLD if f'id="{i}"' not in CODE]
    assert not gone, f"these controls are not on any page any more: {gone}"
    assert 'vidForm("vd"' in CODE and not [k for k in CLIP if f'id="${{p}}_{k}"' not in CODE]
    assert 'id="fm_t${i}"' in CODE and 'id="fm_l${i}"' in CODE and 'id="ex_${k}"' in CODE


def test_the_quick_edit_buttons_keep_their_words():
    """The owner's own one-tap edits and camera shots: same buttons, same words sent."""
    app = read("app.js")
    for k in ("nude", "zoomout", "zoomin", "hideface", "showface", "flaccid", "erect", "genitals2", "clear"): assert f'data-rp="{k}"' in app, k
    for k in ("oyster", "pov", "longup"): assert f'data-shot="{k}"' in app, k
    import hashlib
    words = app[app.index("const RX_PRESETS={"):app.index("$$(\"#rx_presets [data-rp]\")")] + app[app.index("const CAM={orbit:"):app.index("const camParts=")] + app[app.index("const SHOTS={"):app.index("$$(\"#rx_shots [data-shot]\")")]
    assert hashlib.sha256(re.sub(r"\s+", "", words).encode()).hexdigest() == "3164c66eebc69c3387ce2c1c261c95efff0e904c4468ed66a97f6bdbb01dbb50"


def test_old_links_still_open_something():
    app = read("app.js"); m = re.search(r"const PAGE=\{([^}]*)\}", app); assert m, "app.js has one table of addresses"
    table = dict(re.findall(r'(\w+):"(\w+)"', m.group(1))); html = read("index.html")
    for old in ("image", "video", "library", "film", "optimize", "settings", "captions", "running", "box"): assert f'id="p-{table[old]}"' in html, old
    for new in ("make", "library", "film", "activity", "more"): assert table[new] == new
    assert re.search(r'id="view-running"', html) and re.search(r'id="view-image"', html)      # what the old code draws into


def test_fonts_are_shipped():
    css = read("omt.css"); urls = re.findall(r"url\(([^)]+)\)", css); assert len(urls) >= 5
    for u in urls:
        u = u.strip("'\""); assert not re.match(r"(https?:)?//", u), f"{u} is fetched from somewhere else"
        assert u.startswith("data:") or (FRONT / u).is_file(), u
    assert (FRONT / "fonts" / "OFL.txt").is_file()
    assert "://" not in re.sub(r"<!doctype[^>]*>", "", read("index.html"), flags=re.I)


def test_omt_css_is_last():
    html = read("index.html"); sheets = re.findall(r'href="/static/([\w.-]+\.css)', html); assert sheets[-1] == "omt.css"
    body = [m.start() for m in re.finditer(r"<script ", html)]; assert body and html.index("/static/ui.js") < html.index("/static/app.js")


def test_no_small_type():
    css = re.sub(r"/\*.*?\*/", "", read("omt.css") + read("library.css"), flags=re.S)
    small = [m.group(0) for m in re.finditer(r"font(?:-size)?:[^;}]*?(\d+(?:\.\d+)?)px", css) if float(m.group(1)) < 13]
    assert not small, small


def test_motion_can_be_switched_off():
    assert re.search(r"@media \(prefers-reduced-motion:\s*reduce\)", read("omt.css"))


# ---- Make ----
def _fn(js, name):
    """the text of `function name(...){...}` (brace-matched)"""
    i = js.index("function " + name + "("); j = js.index("{", js.index(")", i)); d, k = 1, j + 1
    while d: d += {"{": 1, "}": -1}.get(js[k], 0); k += 1
    return js[i:k]


def _node(code):
    if not shutil.which("node"): pytest.skip("needs node")
    js = read("make.js"); sums = js[js.index("/* sums */"):js.index("/* end sums */")]
    r = subprocess.run(["node", "-e", sums + ";console.log(JSON.stringify(" + code + "))"], capture_output=True, text=True); assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_shutter_is_the_old_button():
    for k in ("im_go", "rx_go", "ex_go", "tr_go", "vd_go"):
        tag = re.search(rf'<button[^>]*\bid="{k}"[^>]*>', CODE); assert tag and " data-shutter" in tag.group(0), k


def test_renders_are_sent_in_the_background():
    """A phone that locks drops the page's requests: every render is only handed in, then followed by its job id."""
    for name, f, path in (("app.js", "genImage", "image"), ("app.js", "genVideo", "video"), ("app.js", "addSound", "audio"), ("extend.js", "send", "extend")):
        posts = re.findall(rf'post\("/api/{path}",\{{[^}}]*\}}', _fn(read(name), f)); assert posts and all("background:true" in p for p in posts), (f, posts)


def test_caption_hides_prompts():
    lines = [l for l in read("make.js").splitlines() if re.search(r"\.prompt\b", l)]; assert lines
    for l in lines: assert "OMTPriv.unlocked||!OMTPriv.hiding" in l, l.strip()[:160]


def test_quiet_panel_is_the_default():
    op = _fn(read("show.js"), "miniOpen"); assert "omt_bigshow" in op and op.index("omt_bigshow") < op.index("mShowCur(")


def test_a_running_batch_is_found_again():
    """What the developing frame shows comes from /api/jobs and the ids this device sent: the page can be reloaded mid-batch."""
    sent = [{"id": "b1", "mode": "picture", "jobs": ["a", "b", "c"], "w": 832, "h": 1216}]
    d = {"now": 100, "running": [{"id": "film-1.2", "kind": "image", "phase": "denoising"}, {"id": "w", "kind": "write", "phase": "writing (LLM)"}, {"id": "b", "kind": "image", "phase": "denoising", "step": 3, "total": 8, "size": "832x1216"}, {"id": "c", "kind": "image", "phase": "queued: waiting for the GPU"}],
         "recent": [{"id": "a", "kind": "image", "status": "done", "file": "a.png"}]}
    d["running"] = [{**j, "status": "running"} for j in d["running"]]
    g = _node(f"group({json.dumps(d)},{json.dumps(sent)})"); assert g["id"] == "b1" and g["lead"] == "b" and [(c["id"], c["state"], c["file"]) for c in g["cells"]] == [("a", "done", "a.png"), ("b", "run", None), ("c", "wait", None)]
    other = _node(f"group({json.dumps(d)},[])"); assert other["id"] == "b" and len(other["cells"]) == 1 and other["ar"] == round(832 / 1216, 4)   # sent from another device
    assert _node(f"group({json.dumps({**d, 'running': d['running'][:2]})},[])") is None                                                     # a film run and the writer have their own places


def test_how_long_it_takes():
    t = {"warm": "m", "models": {"m": {"per": .5, "load": 30}, "n": {"per": .5, "load": 30}}}; o = {"model": "m", "w": 1000, "h": 1000, "steps": 8}
    assert _node(f"secs({json.dumps(t)},{json.dumps(o)},4)") == 16 and _node(f"secs({json.dumps(t)},{json.dumps({**o, 'model': 'n'})},1)") == 34 and _node(f"secs({json.dumps(t)},{json.dumps({**o, 'model': 'x'})},1)") is None
    j = {"model": "m", "size": "1000x1000", "steps": 8, "step": 2, "total": 8, "phase": "denoising", "began": 90}
    assert _node(f"left({json.dumps(t)},{json.dumps(j)},100)") == 3 and _node(f"left({json.dumps(t)},{json.dumps({**j, 'step': 0, 'phase': 'loading', 'began': 99, 'model': 'n'})},100)") == 33
    assert _node(f"left(null,{json.dumps({**j, 'step': 4})},100)") == 10 and _node(f"left(null,{json.dumps({**j, 'step': 0})},100)") is None      # never timed: by its own steps, or no number at all


def test_seeds():
    s = lambda *a: _node(f"seeds({','.join(json.dumps(x) for x in a)},()=>7)")
    assert s("", "", 3) == [7, 7, 7] and s("40", "", 3) == [40, 41, 42] and s("40", "5, 9", 3) == [5, 9] and s("", "", 1) == [7]


def test_a_seed_is_a_whole_number():
    """Letters in a Seed box: the page says what is wrong with them before anything is sent."""
    f = lambda t: _node(f"seedFault({json.dumps(t)})")
    assert [f(t) for t in ("", "  ", "101", " 7 , 9 ,", None)] == [""] * 5
    assert f("abc") == "abc" and f("5, x9, y") == "x9" and f("1.5") == "1.5" and f("-1") == "-1" and f("9" * 20) == "9" * 20      # (longer than a number can be kept exactly)
    app, ext = read("app.js"), read("extend.js")
    for start, end, box in (('$("#im_go").onclick', "OMTMake.batch(", '"#im_seed","#im_batch"'), ('$("#tr_go").onclick', "OMTMake.batch(", '"#tr_seed"'), ('$("#vd_go").onclick', "OMTMake.batch(", '"#vd_seed"'), ("const ready=cam=>", "const begin=", '"#rx_seed"')):
        part = app[app.index(start):]; assert f"badSeed(" in part[:part.index(end)] and box in part[:part.index(end)], start
    run = _fn(ext, "run"); assert 0 < run.index("badSeed(") < run.index("OMTMake.batch(")


# ---- handing in ----
def _hand(script):
    """run app.js's own handing in (between its two comments) against a pretend server. reply: what it answers, down: no line at all"""
    js = read("app.js"); block = js[js.index("/* hand in */"):js.index("/* end hand in */")]
    return _run("""const calls=[],did=[];let reply=u=>({ok:true}),down=false,lastId=0;
const fetch=async(u,o)=>{calls.push([u,JSON.parse(o.body),!!o.keepalive]);if(down)throw new TypeError("Failed to fetch");const r=reply(u,JSON.parse(o.body));return{json:async()=>{if(r==="oops")throw new SyntaxError("not json");return r;}};};
const state={settings:{prefixOn:false,rulesOn:false}},OMTPriv={compose:async p=>({prompt_ref:"held"})},UI={toast:t=>did.push(["tell",t])};
const window={OMTShow:1},OMTShow={newJobId:k=>k.slice(0,3)+"-"+(++lastId),open:o=>did.push(["open",o.jobId,o.batch||null]),settle:(j,r)=>{did.push(["settle",j,!!r.ok,r.error||null]);return true;}},OMTMake={add:(b,j)=>did.push(["add",b,j]),swap:(a,z)=>did.push(["swap",a,z]),drop:j=>did.push(["drop",j])};
const safeShow=f=>f(),addEventListener=()=>{},removeEventListener=()=>{},omtJobsKick=()=>{};
""" + block + ";(async()=>{const out=await(async()=>{" + script + "})();console.log(JSON.stringify(out))})()")


FOUR = "const four=[5,6,7,8].map(seed=>({repo_id:'r',prompt:'a red fox',width:64,height:64,seed})),bg=(u,b)=>({ok:true,jobs:b.each.map(e=>({ok:true,job:e.job,background:true}))});reply=bg;"


def test_a_batch_is_one_request():
    """Four pictures leave the phone together, and the browser finishes sending them when the page is closed: on a slow line one after another took a second and more."""
    calls, did, r = _hand(FOUR + "const r=await genImages(four,{mk:'b1',batch:'b1'});return[calls,did,r]")
    assert [c[0] for c in calls] == ["/api/batch"] and calls[0][2] is True
    assert calls[0][1] == {"shared": {"repo_id": "r", "prompt": "a red fox", "width": 64, "height": 64}, "each": [{"seed": 5 + n, "job": f"ima-{n + 1}"} for n in range(4)], "background": True}
    assert r == {"jobs": ["ima-1", "ima-2", "ima-3", "ima-4"], "error": "", "lost": False}
    assert [d[2] for d in did if d[0] == "add"] == r["jobs"] and [d[1] for d in did if d[0] == "open"] == r["jobs"]
    big = _hand(FOUR + "four.forEach(p=>{p.init_image='data:'+'x'.repeat(40000);});await genImages(four,{mk:'b1'});return calls.map(c=>[c[0],c[2],JSON.stringify(c[1]).split('data:').length-1])")
    assert big == [["/api/batch", False, 1]]      # a photo from this phone goes once, not four times; browsers finish only small requests by themselves


def test_a_batch_that_is_cut_short_says_so():
    s = FOUR + "reply=(u,b)=>({ok:false,jobs:[{ok:true,job:'ima-9'},{ok:false,error:'Refused: x'}]});const r=await genImages(four,{mk:'b1'});return[did,r]"
    did, r = _hand(s); assert r == {"jobs": ["ima-9"], "error": "Refused: x", "lost": False}
    assert ["swap", "ima-1", "ima-9"] in did and [d[1] for d in did if d[0] == "drop"] == ["ima-2", "ima-3", "ima-4"]      # its first id was taken: followed under the new one
    assert [d[1:] for d in did if d[0] == "settle" and not d[2]] == [[f"ima-{n}", False, "Refused: x"] for n in (2, 3, 4)]
    did, r = _hand(FOUR + "down=true;const r=await genImages(four,{mk:'b1'});return[did,r]")
    assert r["jobs"] == [] and r["lost"] and "Lost connection" in r["error"] and not [d for d in did if d[0] in ("drop", "settle")]      # it may have arrived: it is still looked for
    r = _hand(FOUR + "reply=()=>'oops';return genImages(four,{mk:'b1'})"); assert r["jobs"] == [] and not r["lost"] and r["error"] == "the server answered with an error"


def test_the_words_of_a_batch_are_put_together_once():
    s = FOUR + "state.settings={prefixOn:true,autoPrefix:'p',autoPrefixRef:'k',autoPrefixRefFor:'p',rulesOn:true,required:'',banned:''};let n=0;OMTPriv.compose=async p=>{n++;return{prompt_ref:'joined'};};reply=(u,b)=>u==='/api/check'?{ok:%s,issues:['no hats']}:bg(u,b);const r=await genImages(four,{mk:'b1'});return[n,calls.map(c=>c[0]),r.jobs.length,did.filter(d=>d[0]==='tell').length,(calls[1]||[0,{shared:{}}])[1].shared.prompt_ref]"
    assert _hand(s % "true") == [1, ["/api/check", "/api/batch"], 4, 0, "joined"]
    assert _hand(s % "false") == [1, ["/api/check"], 0, 1, None]      # your own rules stop it: said once, nothing sent


def test_a_refused_request_always_has_a_reason():
    """The server's own answer to a field it cannot read has no "error": it said "Not sent:" and nothing more."""
    r = _hand("reply=()=>({detail:[{loc:['body','seed'],msg:'Input should be a valid integer',type:'int_type'}]});return post('/api/image',{seed:null})")
    assert r["ok"] is False and r["error"] == "seed: Input should be a valid integer"
    assert _hand("reply=()=>({detail:'Not Found'});return post('/api/x',{})") == {"ok": False, "error": "Not Found"}
    assert _hand("reply=()=>({ok:true,detail:'x'});return post('/api/x',{})") == {"ok": True, "detail": "x"}


def test_what_never_reached_the_server():
    """The page was closed, or the line went, while a batch was handed in: once the server's list can tell, the page says what is missing."""
    b = {"id": "b1", "mode": "picture", "n": 4, "jobs": ["a", "b", "c", "d"], "t": 1_000_000}; old = {"id": "z", "started": 900}
    a = lambda d, lib=(), now=1_020_000: _node(f"arrived({json.dumps(b)},{json.dumps({'now': 1020, 'running': [], **d})},{json.dumps(list(lib))},{now})")
    assert a({"recent": [old]}) == [] and a({"recent": [old], "running": [{"id": "a"}, {"id": "b"}]}) == ["a", "b"] and a({"recent": [old]}, [{"job": "c"}]) == ["c"]
    full = [{"id": f"x{n}", "started": 2000 + n} for n in range(40)]; assert a({"recent": full}) is None and a({"recent": full[:39] + [old]}) == []      # 40 newer jobs: nobody knows any more
    assert a({"now": 5020, "recent": full[:39] + [{"id": "z", "started": 4999}]}) == []      # a phone whose clock is an hour behind the server's
    line = lambda *x: _node(f"cutLine({','.join(json.dumps(v) for v in x)})")
    assert line(4, 4, False) == "Your 4 pictures did not reach the server. Try again." and line(1, 1, False) == "Your picture did not reach the server. Try again."
    assert line(1, 1, True) == "Your clip did not reach the server. Try again." and line(1, 4, False) == "1 of 4 pictures did not reach the server." and line(3, 4, False) == "3 of 4 pictures did not reach the server."


def _batches(script):
    """Make's own list of what was handed in (batch, sent, check). S.d: what the server's list of jobs says"""
    js = read("make.js"); sums = js[js.index("/* sums */"):js.index("/* end sums */")]
    return _run(sums + """;let SENT=[],clock=1e6;const Date={now:()=>clock},saveS=()=>{},handing=new Set(),S={up:true,d:{now:1000,running:[],recent:[{id:'old',started:1}]},at:0},told=[],say=(m,t)=>told.push([m,t]),state={library:[]},UI={toast(){}},jobsOn=()=>S.d.running,reel=()=>{},plural=(n,w)=>n+' '+w;
const hand=(id,m,...jobs)=>{batch(id,m,{w:1,h:1,n:jobs.length});SENT.find(b=>b.id===id).jobs.push(...jobs);},on=ms=>{clock+=ms;S.d.now+=ms/1000;S.at=clock;check();},there=(...l)=>S.d.running.push(...l.map(id=>({id})));
""" + "".join(_fn(js, n) + ";" for n in ("batch", "sent", "check")) + "(async()=>{const out=await(async()=>{" + script + "})();console.log(JSON.stringify(out))})()")


def test_a_lost_batch_is_told_even_when_another_was_made_since():
    """The page was closed, or the line went, before the server had the batch. You open it again and tap Make at once: you are still told about the first one."""
    old = "SENT=[{id:'b1',mode:'picture',jobs:['a','b','c','d'],n:4,t:clock-9000,going:1}];"
    assert _batches(old + "hand('b2','picture','e');there('e');sent('b2');on(9000);return[told,SENT.map(b=>b.id)]") == [[["picture", "Your earlier 4 pictures did not reach the server."]], ["b2"]]
    assert _batches(old + "hand('b2','picture','e');there('a','e');sent('b2');on(9000);return[told,SENT.map(b=>b.jobs)]") == [[["picture", "3 of your earlier 4 pictures did not reach the server."]], [["a"], ["e"]]]
    assert _batches("hand('b1','clip','a');sent('b1',true);clock+=3000;hand('b2','clip','b');there('b');sent('b2');on(9000);return told") == [["clip", "Your earlier clip did not reach the server."]]
    assert _batches(old + "on(0);on(9000);return told") == [["picture", "Your 4 pictures did not reach the server. Try again."]]      # none since: said once, and what to do
    assert _batches("hand('b1','picture','a');there('a');sent('b1');hand('b2','picture','b');there('b');sent('b2');on(9000);return told") == []


def test_clip_sizes():
    """A clip in the shape of its picture, at the model's own number of pixels; sizes every model's own sums divide by."""
    z = lambda ar, how, w=1024, h=576: _node(f"clipSize({{width:{w},height:{h}}},{ar},{json.dumps(how)})")
    assert z(1, "wide") == [1024, 576] and z(1, "tall") == [576, 1024] and z(1, "square") == [768, 768] and z(16 / 9, "like") == [1024, 576] and z(9 / 16, "like") == [576, 1024]
    for ar in (.3, .684, .8, 1, 1.25, 1.5, 4):
        w, h = z(ar, "like"); assert w % 64 == h % 64 == 0 and .8 <= w * h / (1024 * 576) <= 1.1 and abs(w / h - min(16 / 9, max(9 / 16, ar))) < .12, (ar, w, h)


def test_fault_words():
    """Everything the quick check can find is said in words, never as the name it has in the code."""
    from backend import clipcheck
    js = read("library.js"); m = re.search(r"const FAULTS=\{(.*?)\};", js, re.S); assert m, "library.js has one table of fault words"
    words = dict(re.findall(r'(\w+):"([^"]+)"', m.group(1))); assert set(words) == set(clipcheck.KINDS)
    assert all(len(w) > 9 and w[0].isupper() for w in words.values())


# ---- Library ----
def _marks(script):
    """run the page's own mark-making (between its two comments in library.js) against a pretend server"""
    if not shutil.which("node"): pytest.skip("needs node")
    js = read("library.js"); block = js[js.index("/* marks */"):js.index("/* end marks */")]
    r = subprocess.run(["node", "-e", "const sent=[];let reply={ok:true},gate=null;const post=async(u,b)=>{sent.push([u,b]);if(gate)await gate;if(reply instanceof Error)throw reply;return reply;};"
                        + block + ";(async()=>{const out=await(async()=>{" + script + "})();console.log(JSON.stringify(out))})()"], capture_output=True, text=True); assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_marks_are_posted_once_per_tap():
    """One tap, one request, however many are picked; a second tap while the first is on its way sends nothing."""
    three = "const its=['a.mp4','b.mp4','c.png'].map(f=>({file:f,server:true,mark:null}));"
    assert _marks(three + "const r=await setMarks(its,'good');return[r.ok,sent,its.map(i=>i.mark)]") == [True, [["/api/marks", {"files": ["a.mp4", "b.mp4", "c.png"], "mark": "good"}]], ["good"] * 3]
    assert _marks(three + "let go;gate=new Promise(r=>go=r);const a=setMarks([its[0]],'bad'),b=setMarks([its[0]],'bad');go();return[(await a).ok,(await b).ok,sent.length]") == [True, False, 1]
    # what the server refuses, or never hears, is not shown as marked; an item saved only on this device is not sent
    assert _marks(three + "reply={ok:false,error:'no such file'};const r=await setMarks(its,'good');return[r.ok,r.error,its.map(i=>i.mark)]") == [False, "no such file", [None] * 3]
    assert _marks(three + "reply=new TypeError('x');const r=await setMarks(its,'good');return[r.ok,!!r.error,its[0].mark]") == [False, True, None]
    assert _marks("const l=[{file:'a.mp4',server:true},{id:7,b64:'data:'}];const r=await setMarks(l,'bad');return[r.ok,sent.map(x=>x[1].files)]") == [True, [["a.mp4"]]]
    for name in ("make.js", "library.js"): assert read(name).count("/api/marks") == (name == "library.js"), "one place sends marks"


def test_the_wall_shows_clips_as_small_pictures():
    """64 clips on a page meant 64 video players: a wall of small pictures instead, the clip itself only where it is opened."""
    js = read("library.js"); i = js.index("function tileFor("); tile = js[i:js.index("\nfunction ", i + 10)]
    assert "<video" not in tile and "thumb" in tile


def test_every_library_action_is_still_there():
    """what the viewer, the select bar and a stack could do before"""
    js = read("library.js")
    for a in ("tag", "remix", "extend", "recursify", "fester", "describe", "send-image", "send-film", "delete", "prev", "next", "info", "close"): assert f'a==="{a}"' in js, "viewer: " + a
    for a in ("join", "delete", "stack", "cast", "describe", "fable", "meld", "frankenstein", "stir", "recursify", "fester", "unstack", "cover"): assert re.search(rf'act:"{a}"|"{a}"', js), "select: " + a
    for a in ("back", "rename", "cover", "nocover", "adjust", "lock", "hide", "smoke", "color", "rip", "lockall", "drop", "arrange", "addnote", "create"): assert re.search(rf'data-sa="{a}"|\["{a}",', js), "stack: " + a


# ---- More ----
def _find(script):
    """the search of More with the page's own list of switches (between the comments in writers.js and more.js)"""
    if not shutil.which("node"): pytest.skip("needs node")
    cut = lambda name, k: (lambda js: js[js.index(f"/* {k} */"):js.index(f"/* end {k} */")])(read(name))
    r = subprocess.run(["node", "-e", "const S={data:{floor:'',canon:'',ltx_negative:''}};" + cut("writers.js", "switches") + cut("more.js", "find")
                        + ";console.log(JSON.stringify((()=>{" + script + "})()))"], capture_output=True, text=True); assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_search_covers_every_switch():
    """Every switch can be found by its own name, by one long word of it, and it says which group it is in."""
    from backend import writerprompts as wp
    l = _find("return switches().map(s=>[s.key,s.name,s.group])"); assert len({k for k, _, _ in l}) == len(l)
    assert {k for k, _, _ in l} == {k for k, v in wp.SETTINGS_DEFAULTS.items() if isinstance(v, bool)} | {"omt_bigshow"}
    assert all(name and group for _, name, group in l)
    qs = [[k, name, max(re.findall(r"[A-Za-z]+", name), key=len)] for k, name, _ in l]
    miss = _find("return " + json.dumps(qs) + ".flatMap(([k,...q])=>q.filter(x=>!find(x,switches()).switches.some(s=>s.key===k)).map(x=>[k,x]))"); assert not miss, miss
    for q, k in (("trigger", "auto_trigger"), ("SAFETY", "safety_line"), ("zoom", "push_in"), ("face match", "check_face"), ("match face", "check_face"), ("hide prompts", "hide_prompts")):
        assert k in _find(f"return find({json.dumps(q)},switches()).switches.map(s=>s.key)"), q
    assert _find("return [find('  ',switches()),find('zebra',switches())]") == [None, {"tools": [], "switches": []}]


def test_search_covers_every_tool():
    """Everything the pages can do is found by the name it has on the page, and the hit opens it."""
    lib, make = read("library.js"), read("make.js")
    names = re.findall(r'\br\("[\w-]+","([A-Z][^"]+)"', lib) + re.findall(r'\["([A-Z][a-z]+)","[^"]+"\]', re.search(r"const MK_INFO=\{(.*?)\};", lib, re.S).group(1))
    names += [t for _, t in re.findall(r'\["(\w+)","(\w+)"\]', re.search(r"const MODES=\[(.*?)\];", make).group(1))]
    names += ["Join", "Upload", "Arrange", "Needs a look", "Prompt Lab", "Captions", "Writer prompts", "Models", "Runtime", "Cast lock", "Make the movie", "Box tools", "Log", "Troubleshooting", "PIN", "LoRA", "Seed", "Restart", "Sleep", "Negative prompt"]
    assert len(names) > 35
    miss = _find("return " + json.dumps(sorted(set(names))) + ".filter(n=>!find(n,switches()).tools.length)"); assert not miss, miss
    app = read("app.js"); table = dict(re.findall(r'(\w+):"(\w+)"', re.search(r"const PAGE=\{([^}]*)\}", app).group(1)))
    for href in _find("return TOOLS.map(t=>t[2])"): m = re.fullmatch(r"#/(\w+)(?:/[\w-]+)?", href); assert m and m.group(1) in table, href


def test_every_place_is_listed():
    """Where everything went: one line for each of the nine pages there used to be."""
    l = _find("return WENT"); assert [x[0] for x in l] == ["Image", "Image→Video", "Library", "Film", "Prompt Lab", "Models & Settings", "Captions", "Running", "Box"]
    app = read("app.js"); table = dict(re.findall(r'(\w+):"(\w+)"', re.search(r"const PAGE=\{([^}]*)\}", app).group(1)))
    for old, now, href in l: assert now and table[re.match(r"#/(\w+)", href).group(1)], old


# ---- Film ----
def _film(code):
    if not shutil.which("node"): pytest.skip("needs node")
    js = read("app.js"); block = js[js.index("/* beats */"):js.index("/* end beats */")]
    r = subprocess.run(["node", "-e", block + ";console.log(JSON.stringify(" + code + "))"], capture_output=True, text=True); assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# as much of a page as goOn() asks for: elements with classes and data-*, in a tree
DOM = """class E{constructor(cls,data){this.cls=cls.split(' ');this.dataset=data||{};this.kids=[];this.up=null;this.id='';this.disabled=false;this.classList={contains:c=>this.cls.includes(c)};}
add(...l){l.forEach(e=>{e.up=this;this.kids.push(e);});return this;}out(){if(this.up){this.up.kids=this.up.kids.filter(e=>e!==this);this.up=null;}}
get nextElementSibling(){const k=this.up?this.up.kids:[];return k[k.indexOf(this)+1]||null;}
replaceWith(n){n.out();const u=this.up;u.kids[u.kids.indexOf(this)]=n;n.up=u;this.up=null;}after(n){n.out();const k=this.up.kids;k.splice(k.indexOf(this)+1,0,n);n.up=this.up;}
is(q){const m=/^(?:\\.(\\w+))?(?:\\[data-(\\w+)(?:="(.*?)")?\\])?$/.exec(q);return(!m[1]||this.cls.includes(m[1]))&&(!m[2]||m[2] in this.dataset&&(m[3]==null||this.dataset[m[2]]===m[3]));}
querySelectorAll(q){return this.kids.flatMap(e=>[...(e.is(q)?[e]:[]),...e.querySelectorAll(q)]);}querySelector(q){return this.querySelectorAll(q)[0]||null;}}
const page=(...keys)=>new E('').add(...keys.map((k,i)=>{const fb=new E('fb');fb.id='fm_busy'+i;return new E('shot',{b:k}).add(new E('screen').add(fb),...['img','vid','del'].map(act=>new E('chip',{act})));}));
const line=(p,k)=>{const f=p.querySelector(`.shot[data-b="${k}"]`).querySelector('.fb'),n=f.nextElementSibling;return[f.id,f.textContent||'',n?n.cls[0]:''];},off=(p,k)=>p.querySelector(`.shot[data-b="${k}"]`).querySelectorAll('[data-act]').filter(b=>b.disabled).map(b=>b.dataset.act).join();
"""


def test_what_is_being_made_stays_when_the_beats_are_drawn_again():
    """Another beat's still gets ready, a beat is added, the page is left and opened again: the beats are drawn anew. The one that goes on keeps its line, its picture and its Cancel."""
    if not shutil.which("node"): pytest.skip("needs node")
    js = read("app.js"); block = js[js.index("/* beats */"):js.index("/* end beats */")]
    start = "let p=page('a','b');const l=p.querySelectorAll('.fb')[1];l.textContent='Step 3 of 8';l.after(new E('live'));GOING.set('b',{line:l,on:true});goOn(p);"
    run = lambda s: _run(DOM + block + ";console.log(JSON.stringify((()=>{" + start + s + "})()))")
    assert run("return[line(p,'b'),off(p,'b'),off(p,'a')]") == [["fm_busy1", "Step 3 of 8", "live"], "img,vid", ""]      # its own buttons wait, Remove does not
    assert run("p=page('n','a','b');goOn(p);return[line(p,'b'),off(p,'b'),line(p,'a'),off(p,'a')]") == [["fm_busy2", "Step 3 of 8", "live"], "img,vid", ["fm_busy1", "", ""], ""]
    assert run("goOn(page('a'));p=page('b','a');goOn(p);return line(p,'b')") == ["fm_busy0", "Step 3 of 8", "live"]      # removed, then brought back with Undo
    assert run("l.nextElementSibling.out();l.textContent='no card';GOING.set('b',{line:l,on:false});p=page('a','b');goOn(p);return[line(p,'b'),off(p,'b')]") == [["fm_busy1", "no card", ""], ""]      # it failed: that stays too, and can be tried again
    assert run("GOING.delete('b');p=page('a','b');goOn(p);return[line(p,'b'),off(p,'b')]") == [["fm_busy1", "", ""], ""]


def test_a_still_that_failed_says_so_when_its_beat_comes_back():
    """Removed while its still was being made, brought back with Undo after that failed: the line says what went wrong, not "Making the still"."""
    if not shutil.which("node"): pytest.skip("needs node")
    js = read("app.js"); block = js[js.index("/* beats */"):js.index("/* end beats */")]; run = js[js.index("const runBeat=async("):js.index(" const runAll=async")]; say = next(l for l in js.splitlines() if l.startswith(" const beatSay="))
    got = _run(DOM + block + """;E.prototype.setAttribute=E.prototype.removeAttribute=()=>{};const nop=()=>{},tick=()=>new Promise(r=>setTimeout(r,5));let p,fail,undo;const state={shots:[{_k:'a',prompt:'x'},{_k:'b',prompt:'y'}],settings:{}},F={},window={},all=e=>[e,...e.kids.flatMap(all)];
const drawShots=()=>{p=page(...state.shots.map(x=>x._k));all(p).forEach(e=>{if(e.classList)e.classList.toggle=nop;e.setAttribute=e.removeAttribute=nop;});goOn(p);},shotsEl={querySelector:q=>p.querySelector(q)},$=q=>all(p).find(e=>e.id&&'#'+e.id===q)||null;
window.FILM_API={drawShots,fresh:nop};const fmSyncRefs=nop,save=nop,titled=nop,UI={toast:(t,o)=>{undo=o.run}},iSel=0,selModel=()=>({id:'m'}),stillBody=()=>({prompt:'x',model_id:'m'}),stk=()=>({}),refLabel=async()=>({}),fmPf=()=>({}),cast=()=>[],genImage=(b,l)=>{l.textContent='Making the still';return new Promise((_,no)=>fail=no);};
""" + say + ";" + run + """;(async()=>{const say=async e=>{drawShots();const r=runBeat(0,'img');await tick();await runBeat(0,'del');fail(new Error(e));await r;undo();return[line(p,'a').slice(0,2),off(p,'a')];};
console.log(JSON.stringify([await say('The card ran out of memory.'),await say('stopped')]));})()""")
    assert got == [[["fm_busy0", "The card ran out of memory."], ""], [["fm_busy0", ""], ""]]      # cancelled: nothing to say


def test_each_beat_says_what_it_is():
    s = lambda x, it=None: _film(f"beatState({json.dumps(x)},{json.dumps(it)})")
    assert s({}) == ["none", "Not started"] and s({"image": "/out/a.png"}) == ["still", "Still ready"] and s({"image": "a", "video": "/out/a.mp4"}) == ["clip", "Clip ready"]
    clip = {"image": "a", "video": "/out/a.mp4"}
    assert s(clip, {"faults": [["freeze", 1.2]], "mark": None}) == ["look", "Needs a look"] and s(clip, {"faults": []}) == ["clip", "Clip ready"]
    assert s(clip, {"faults": [["cut", 1]], "mark": "good"}) == ["clip", "Clip ready"] and s(clip, {"faults": [], "mark": "bad"}) == ["look", "Marked bad"]


def test_what_the_movie_button_says():
    """Counts what is there, and says how long the rest takes only when this box has timed both models."""
    s = lambda *a: _film(f"movieLine({','.join(json.dumps(x) for x in a)})")
    none, still, clip = {}, {"image": "a"}, {"image": "a", "video": "b"}
    assert s([none], 6, 200) == "0 of 1 clip ready, about 3 minutes to go" and s([clip, clip, still, none, none], 6, 200) == "2 of 5 clips ready, about 10 minutes to go"
    assert s([clip, none], None, 200) == "1 of 2 clips ready" and s([clip, still], None, 200) == "1 of 2 clips ready, about 3 minutes to go"
    assert s([clip, clip], 6, 200) == "Every clip is ready: this joins them" and s([], 6, 200) == "Write or add a beat first"


# ---- the words on every page ----
def _shown(p):
    """a page script without its comments"""
    return re.sub(r"(?m)(^\s*|\s)//.*$", "", re.sub(r"/\*.*?\*/", "", p.read_text(encoding="utf-8"), flags=re.S))


def test_no_question_boxes_anywhere():
    """alert(), confirm() and prompt() stop a phone's page and hide what they talk about: the pages say it, or ask it, in place"""
    found = [f"{p.name}: {m.group(0)}" for p in PAGES for m in re.finditer(r"(?<![\w.$])(?:alert|confirm|prompt)\([^)]{0,50}", _shown(p))]
    assert not found, found


def test_icons_are_drawn():
    """no emoji, arrows or tick marks as icons: they look different on every device and a screen reader reads their names out"""
    icon = re.compile("[\u2190-\u21ff\u2700-\u27bf\u2900-\u297f\u2b00-\u2bff\U0001f000-\U0001ffff]")
    found = []
    for p in PAGES:
        if p.name in ("show.js", "show-build.js", "priv.js"): continue      # the film show has its own look; test_privacy.py pins the mark on held words
        found += [f"{p.name}: {t[max(0, m.start() - 30):m.end() + 20]}" for t in [_shown(p).replace("Image\u2192Video", "")] for m in icon.finditer(t)]
    assert not found, found


# ---- Prompt Lab and Captions ----
def _block(name, code):
    if not shutil.which("node"): pytest.skip("needs node")
    js = read("app.js"); block = js[js.index(f"/* {name} */"):js.index(f"/* end {name} */")]
    r = subprocess.run(["node", "-e", block + ";console.log(JSON.stringify(" + code + "))"], capture_output=True, text=True); assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_prompt_lab_picture_survives_a_reload():
    """each prompt remembers the job of its picture: what was finished while the phone was locked is found in the library again"""
    pop = [{"job": "i1"}, {"job": "i2", "file": "small.png", "jobFull": True}, {"file": "c.png"}, {"job": "i4"}, {}]
    lib = [{"job": "i1", "file": "a.png"}, {"job": "i2", "file": "large.png"}, {"job": None, "file": "z.png"}, {"file": "y.png"}]
    n, got = _block("lab", f"(()=>{{const p={json.dumps(pop)},n=labFill(p,{json.dumps(lib)});return[n,p]}})()")
    assert n == 2 and got == [{"file": "a.png", "full": False}, {"file": "large.png", "full": True}, {"file": "c.png"}, {"job": "i4"}, {}]


def test_captions_say_what_each_picture_still_needs():
    f = [{"name": "state"}, {"name": "size"}]; full = {"state": "a", "size": "b"}
    s = lambda it: _block("captions", f"capState({json.dumps(it)},{json.dumps(f)})")
    assert s({"labels": {}}) == ["none", "No labels yet"] and s({"labels": {"state": "a"}, "reviewed": True}) == ["look", "Missing: size"]
    assert s({"labels": full}) == ["draft", "Not reviewed"] and s({"labels": full, "reviewed": True}) == ["ok", "Reviewed"]


def test_a_quick_picture_takes_no_more_steps_than_the_model_needs():
    """Prompt Lab's quick pictures took 12 steps with every model: a Turbo one is done after 8, and gets no better after that."""
    assert _block("lab", "[{steps:8},{steps:9},{steps:4},{steps:35},{},undefined].map(quickSteps)") == [8, 9, 4, 12, 12, 12]
    js = read("app.js"); assert "steps:full?(d.steps||30):quickSteps(d)" in js and "take 12 steps" not in js      # and the page says the number it uses


def test_captions_go_on_to_the_next_one_to_review():
    items = [{"file": x, "reviewed": x in "bd"} for x in "abcde"]; s = lambda at: _block("captions", f"capNext({json.dumps(items)},{json.dumps(at)})")
    assert [s(x) for x in (None, "a", "b", "c", "e")] == ["a", "c", "c", "e", "a"]
    assert _block("captions", 'capNext([{file:"a",reviewed:true}],"a")') is None and _block("captions", 'capNext([{file:"a"}],"a")') is None


def test_beats_can_be_tapped_on_a_phone_held_sideways():
    """There the big panel is a hand high. Its list used to squeeze the rows to 18 px and cut off beats 7 and 8: now it scrolls, beside the details when it is open."""
    css = re.sub(r"/\*.*?\*/", "", read("show.css"), flags=re.S); at = css.index("@media (max-height:560px) and (min-width:601px){"); short = css[at:css.index("\n}", at)]
    rules, f = {}, ".show.sh-film "
    for sel, v in re.findall(r"([^{}]+)\{([^{}]*)\}", short[short.index("{") + 1:]):
        for k in sel.split(","): rules[k.strip()] = rules.get(k.strip(), "") + ";" + v
    for sel in (".sh-list", ".sh-bp.wide .sh-list", ".sh-bp.wide .sh-list.grid"): assert "overflow:auto" in rules[f + sel] and "display:flex" in rules[f + sel], sel
    for sel in (".sh-brow", ".sh-bp.wide .sh-list .sh-brow", ".sh-bp.wide .sh-list.grid .sh-brow"): assert int(re.search(r"min-height:(\d+)px", rules[f + sel]).group(1)) >= 44 and "flex:none" in rules[f + sel], sel
    assert "grid-template-columns" in rules[f + ".sh-bp.wide .sh-in"]


def test_the_chosen_beat_is_in_view():
    """The list that scrolls follows the beat being made, and stays where it is while the chosen one can be seen (so it does not move under your finger)."""
    js = read("show.js"); a = js.index("function keepSeen("); fn = js[a:js.index("\n", js.index("list.scrollTop", a))]
    s = "const box=(t,h)=>({getBoundingClientRect:()=>({top:t,bottom:t+h})}),list=(at,h=200)=>({...box(100,h),clientHeight:h,scrollTop:at});const t=(l,r)=>{const ok=keepSeen(l,r);return[ok,l.scrollTop];};"
    assert _run(fn + s + "console.log(JSON.stringify([t(list(0),box(150,44)),t(list(0),box(400,44)),t(list(300),box(20,44)),t(list(0,0),box(0,0)),t(list(10),undefined)]))") == [[True, 0], [True, 144], [True, 220], [False, 0], [False, 10]]
    assert "keepSeen(list,list.children[V.sel])" in js
    # the phone is turned: the rows lie elsewhere now, so it looks for the chosen one again. A bar of the browser that comes or goes only changes the height
    a = js.index('let rz=null,'); line = js[a:js.index("},120);});", a) + 10]; assert "V.open" in line
    got = _run("let innerWidth=390,on;const drawn=[],V={open:true,model:1,ui:0,sel:8,seen:8,sigs:{},moreOn:false},hidePop=()=>{},clearTimeout=()=>{},setTimeout=f=>f(),render=()=>{drawn.push(V.seen);V.seen=V.sel;},addEventListener=(k,f)=>{on=f;};" + line + ";on();innerWidth=844;on();on();innerWidth=390;on();V.open=false;innerWidth=844;on();console.log(JSON.stringify([drawn,V.seen]))")
    assert got == [[8, None, 8, None], None]      # also while it is minimised


# ---- Activity ----
def _activity(): js = read("app.js"); return js[js.index("/* activity */"):js.index("/* end activity */")]


def _act(code):
    if not shutil.which("node"): pytest.skip("needs node")
    r = subprocess.run(["node", "-e", _activity() + ";console.log(JSON.stringify(" + code + "))"], capture_output=True, text=True); assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_every_kind_of_job_has_words():
    src = "".join((FRONT.parent / "backend" / f).read_text(encoding="utf-8") for f in ("app.py",))
    kinds = set(re.findall(r'_tracked\("([\w-]+)"\)', src)) | set(re.findall(r'_job_open\("([\w-]+)"', src)); assert len(kinds) > 18
    words = _act("Object.fromEntries(" + json.dumps(sorted(kinds)) + ".map(k=>[k,jobWords({kind:k,id:'x'})]))")
    for k, (now, was) in words.items(): assert now[0].isupper() and was[0].isupper() and " " in now and k not in (now, was) and "-" not in now + was, (k, now, was)
    assert _act("jobWords({kind:'something-new',id:'x'})") == ["Working: something new", "Something new"]
    assert _act("jobWords({kind:'image',id:'film-ab12.3'})") == ["Making a still for the film", "Film still"] and _act("jobWords({kind:'video',id:'film-ab12.4'})") == ["Making a clip for the film", "Film clip"]


def test_what_a_job_is_doing_in_words():
    d = lambda j: _act(f"jobDoing({json.dumps(j)})")
    assert d({"phase": "queued: waiting for the GPU"}) == "Waiting for the card" and d({"phase": "queued: waiting for the film run ahead"}) == "Waiting for the film ahead of it"
    assert d({"phase": "loading"}) == "Loading the model" and d({"phase": "denoising", "step": 3, "total": 8}) == "Step 3 of 8" and d({"phase": "decoding"}) == "Finishing the picture"
    assert d({"phase": "writing (LLM)"}) == "Writing" and d({"phase": "Film: beat 2/6 clips", "kind": "film"}) == "Beat 2/6 clips" and d({}) == "Starting"


def test_waiting_rows_can_be_told_apart():
    """Which one goes next, and which one is which: its first words where they may be seen, else when it was handed in."""
    q, words = "queued: waiting for the GPU", "globalThis.OMTPriv={unlocked:%s,hiding:true};globalThis.OMTMake={short:m=>m||'',words:it=>it.prompt.split(',')[0]};"
    l = [{"id": "a", "kind": "image", "phase": "denoising", "prompt": "a tram"}, {"id": "b", "kind": "image", "phase": q, "prompt": "a tram in the rain, dusk", "model": "Turbo", "size": "832x1216", "started": 7},
         {"id": "film-1", "kind": "film", "phase": "queued: waiting for the film run ahead", "prompt": "", "started": 8}, {"id": "c", "kind": "video", "phase": q, "prompt": "a tram in the rain, dusk", "model": "Wan", "frames": 81, "started": 9},
         {"id": "d", "kind": "image", "phase": q, "prompt": "secret, words", "hidden": True, "started": 10}]
    rows = lambda seen: _run(words % seen + _activity() + f";console.log(JSON.stringify([...waitRows({json.dumps(l)},t=>'14:0'+t)]))")
    size = "832\u00a0×\u00a01216"
    assert rows("true") == [["b", ["a tram in the rain", f"Next in line. Picture, Turbo, {size}"]], ["film-1", ["Film", "Waiting for the film ahead of it. Handed in 14:08"]],
                            ["c", ["a tram in the rain", "2nd in line. Clip, Wan, 81 pictures"]], ["d", ["Picture", "3rd in line. In a hidden stack. Handed in 14:010"]]]
    assert rows("false")[0] == ["b", ["Picture", f"Next in line. Turbo, {size}. Handed in 14:07"]] and "tram" not in json.dumps(rows("false"))
    assert _act("[1,2,3,4,11,12,13,21,22,23,101,111].map(nth)") == ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd", "101st", "111th"]


def test_the_log_shows_only_real_errors_in_red():
    ev = [["error", "image FAILED after 1s: no card"], ["error", "image CANCELLED after 3s: cancelled by you"], ["warning", "disk almost full"], ["info", "image finished after 9s"]]
    assert _act(json.dumps(ev) + ".map(([level,msg])=>realError({level,msg}))") == [True, False, False, False]


def test_a_writer_is_named_in_short():
    names = ["writer: huihui_ai/qwen3.5-abliterated:27b-q8_0", "writer: gemma", "qwen-mzqv-v41-t8", None]
    assert _act("(globalThis.OMTMake={short:m=>m?'['+m+']':''}," + json.dumps(names) + ".map(jobModel))") == ["qwen3.5-abliterated", "gemma", "[qwen-mzqv-v41-t8]", ""]


def test_how_long_the_machine_is_on():
    assert _act("[59,60,3599,3600,15120,90000,180000].map(upFor)") == ["less than a minute", "1 min", "59 min", "1 h", "4 h 12 min", "1 day 1 h", "2 days 2 h"]


# ---- presets saved in the Prompt Lab ----
def _presets(script, ps=None):
    """the page's own savedPresets() and priv.js, with three presets: one saved with its words under the name the dialog offers, one with a name of your own, one held on the server"""
    ps = ps or [{"name": "a man on the pier at dawn with his old d", "prompt": "a man on the pier at dawn with his old dog, mist", "t": 7}, {"name": "My fox", "prompt": "a fox in the snow"}, {"name": "Prompt Lab", "prompt": "", "prompt_ref": "pr_1111111111111111"}]
    return _priv(_fn(read("app.js"), "savedPresets") + ";const ps=" + json.dumps(ps) + """,ta=box(''),sel={value:'',names(){return[...this.innerHTML.matchAll(/>([^<]+)</g)].map(m=>m[1]).slice(1)}},$=q=>q==='#im_saved'?sel:ta;
globalThis.localStorage.getItem=k=>k==='omt_presets'?JSON.stringify(ps):null;globalThis.Event=globalThis.Event||class{};globalThis.UI={esc:t=>t,day:t=>'Day '+t};const choose=async i=>{sel.value=String(i);sel.onchange();await tick();};
const lock=async()=>{P.unlocked=false;P.minutes_left=0;await OMTPriv.refresh();await tick();};savedPresets();""" + script)


def test_a_preset_does_not_show_its_words_while_prompts_are_hidden():
    held = {"prompt": "", "prompt_ref": "pr_0123456789abcdef"}
    assert _presets("await lock();await choose(1);return[ta.value,ta._a.placeholder,OMTPriv.field(ta),sent]") == ["", "Preset: My fox", held, [["/api/prompt_ref/compose", {"parts": ["a fox in the snow"], "sep": ""}]]]
    assert _presets("await choose(1);const read=ta.value;await lock();return[read,ta.value,OMTPriv.field(ta)]") == ["a fox in the snow", "", held]      # chosen while they could be read: put away when you lock
    assert _presets("await choose(1);ta.value='my own words';await lock();return ta.value") == "my own words"
    assert _presets("await lock();await choose(2);return[ta.value,OMTPriv.field(ta).prompt_ref,sent.length]") == ["", "pr_1111111111111111", 0]


def test_the_name_of_a_preset_does_not_give_its_words_away():
    """The dialog offers the first words as the name. While prompts are hidden such a preset goes by its day; a name of your own stays."""
    names = _presets("const open=sel.names();await lock();savedPresets();return[open,sel.names()]")
    assert names[0] == ["a man on the pier at dawn with his old d", "My fox", "Prompt Lab"] and names[1][1:] == names[0][1:] and names[1][0].startswith("Day 7") and "pier" not in names[1][0]
    assert _presets("await lock();savedPresets();await choose(0);return ta._a.placeholder").startswith("Preset: Day 7")
    assert re.search(r'addEventListener\("omt:priv",\(\)=>\{if\(\$\("#im_saved"\)\)savedPresets\(\);', read("app.js"))      # the list is made again when you lock or unlock
    # an earlier build kept the space at the end; the cut-off last word is often deleted by hand; a few words from the middle say as much. One word is a name of your own
    p = "A fisherman waits on the quay at dawn, by the old boats, blue light"; own = lambda *l: [{"name": n, "prompt": p, "t": 7} for n in l]
    names = _presets("await lock();savedPresets();return sel.names()", own("A fisherman waits on the quay at dawn, by ", "A fisherman waits on the quay", "a Fisherman  waits", "waits on the quay at dawn", "boats", "My quay"))
    assert [n.startswith("Day 7") for n in names] == [True, True, True, True, False, False], names


def test_the_preset_chosen_last_is_the_one_in_the_box():
    """Prompts are hidden and the line is slow: the words of one preset are still on their way to the server when another is chosen, Clear is pressed, or something is typed."""
    slow = "await lock();let go;gate=new Promise(r=>go=r);sel.value='1';sel.onchange();const end=async()=>{gate=null;go();await tick();return[ta.value,OMTPriv.field(ta).prompt_ref||null,ta._a.placeholder]};"
    assert _presets(slow + "sel.value='2';sel.onchange();return end()") == ["", "pr_1111111111111111", "Preset: Prompt Lab"]
    assert _presets(slow + "gate=null;await choose(0);return end()")[2].startswith("Preset: Day 7")
    assert _presets(slow + "OMTPriv.clearRef(ta);return end()") == ["", None, "What do you want to see?"]
    assert _presets(slow + "ta.value='my own words';return end()") == ["my own words", None, "What do you want to see?"]
    assert _presets(slow + "return end()") == ["", "pr_0123456789abcdef", "Preset: My fox"]      # nothing in between: it arrives


def test_text_you_can_read_everywhere():
    """the rule of test_no_small_type for the sheets of the older parts, and for sizes written into the pages"""
    small = []
    for f in ("omt.css", "library.css", "extend.css", "castlock.css", "writers.css", "activity.css", "rewrite.css", "terms.css", "pages.css", "show.css"):
        css = re.sub(r"/\*.*?\*/", "", read(f), flags=re.S)
        small += [f + ": " + m.group(0) for m in re.finditer(r"font(?:-size)?:[^;}]*?(\d+(?:\.\d+)?)px", css) if float(m.group(1)) < 13]
        small += [f + ": " + m.group(0) for m in re.finditer(r"font(?:-size)?:[^;}]*?(0?\.\d+)(?:r?em)", css) if float(m.group(1)) * 16 < 13]
    for p in PAGES:
        small += [p.name + ": " + m.group(0) for m in re.finditer(r"font-size:(\d+)px", p.read_text(encoding="utf-8")) if int(m.group(1)) < 13]
    assert not small, small


def test_a_failure_is_told_once():
    """Make tells how pictures and clips ended; the pill tells the rest: a film (its steps belong to it), a tool of the Library."""
    jobs = '[["image","a"],["video","b"],["extend","c"],["image","film-9.1"],["film","film-9"],["stir","d"]]'
    assert _node(jobs + ".map(([kind,id])=>follows({kind,id}))") == [True, True, True, False, False, False]
    line = next(l for l in read("activity.js").splitlines() if "const err=ended.find(" in l); assert "!(window.OMTMake&&OMTMake.follows(j))" in line


def test_errors_are_shown_without_python_names():
    if not shutil.which("node"): pytest.skip("needs node")
    line = re.search(r"^ const plain=.*$", read("ui.js"), re.M); assert line
    say = ["RuntimeError: writer: chat machine is asleep", "film: ValueError: the picture is gone", "torch.cuda.OutOfMemoryError: CUDA out of memory", "", None, "Error 503"]
    r = subprocess.run(["node", "-e", line.group(0) + ";console.log(JSON.stringify(" + json.dumps(say) + ".map(plain)))"], capture_output=True, text=True); assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == ["Writer: chat machine is asleep", "Film: the picture is gone", "CUDA out of memory", "", "", "Error 503"]


def test_a_library_link_opens_its_filter():
    """More links to #/library/look and #/library/stacks: the second half of the address is a filter of the Library."""
    keys = set(re.findall(r'\["(\w+)","[^"]+"\]', re.search(r"const FILTERS=(\[.*?\]\]);", read("library.js")).group(1)))
    links = set(re.findall(r"#/library/(\w+)", "".join(p.read_text(encoding="utf-8") for p in PAGES))); assert links and links <= keys, links - keys
    body = read("library.js").split("render.library=async part=>{", 1)[1][:1200]; assert "FILTERS.some(([k])=>k===part)" in body and "LB.filter=part" in body


def test_writers_say_where_they_are_used_today():
    """The list of writer prompts names the pages as they are now, and so do the notes under the switches."""
    from backend import rewrite_util as ru
    text = {"rewrite." + k: w[1] for k, w in ru.REWRITE_WRITERS.items()} | {"rewrite": ru._RW_NOTES}
    for f in (FRONT.parent / "backend").glob("*.py"):
        text |= {k: where for k, where in re.findall(r'_wp\.register\(\s*"([\w.]+)",\s*"[^"]*",\s*"([^"]*)"', f.read_text(encoding="utf-8"))}
    assert {"describe", "lab.seed", "film.split"} <= set(text)
    text |= {k: n for k, n in _find("return switches().map(s=>[s.key,s.name+' '+s.note])")}
    old = {k: t for k, t in text.items() if re.search(r"\btabs?\b|Remix|Image to Video|Image page|Models & Settings|on this page|generation|Library makers|Running", t)}
    assert not old, old


def test_a_message_leaves_the_last_button_free():
    """A message lies over the end of a page for seconds: the page gets room to scroll what is under it, and the big panel stays on top."""
    css = re.sub(r"/\*.*?\*/", "", read("omt.css"), flags=re.S)
    room = {k: int(v) for k, v in re.findall(r"(body:has\(#toast\.on\)[^{]*)\{padding-bottom:(\d+)px\}", css)}; assert room and min(room.values()) >= 76, room
    assert any("data-page=film" in k and ".ft" in k and ".lab" in k for k in room), "Film and Prompt Lab need the room above their own bar, or the bar moves"
    under = re.search(r"body:has\(\.show:not\(\[hidden\]\)\) #toast\{z-index:(\d+)\}", css); assert under
    panel = [int(z) for z in re.findall(r"z-index:(\d+)", read("show.css")) if int(z) > 900]; assert panel and int(under.group(1)) < min(panel), panel


def test_the_idea_of_a_film_is_kept_while_it_is_typed():
    """A phone may close the page before the box is left, and the cast lock reads the kept idea to see that it is out of date."""
    line = next((l for l in read("app.js").splitlines() if '"#fm_idea"' in l and '"input"' in l), ""); assert '"#fm_style"' in line and "persist()" in line


def test_lab_words_open_with_the_keyboard():
    tile = read("app.js").split(" function tile(x)", 1)[1][:3000]; assert re.search(r'<button type="button" class="w"[^>]*aria-expanded="false"', tile) and 'setAttribute("aria-expanded"' in tile


def test_captions_go_on_with_the_arrow_keys():
    one = read("app.js").split(" function openOne(file)", 1)[1][:5200]; assert 'ArrowLeft:"-1"' in one and 'ArrowRight:"1"' in one


def test_no_message_names_a_page_that_is_gone():
    """The big panel's own words are pinned by its test; what it shows says "Activity". The button that sets a first PIN opens the PIN page."""
    line = next(l for l in read("show.js").splitlines() if 'const note=Q(".sh-note")' in l); assert '.replace("the Running tab","Activity")' in line
    left = [p.name + ": " + m.group(0) for p in PAGES if p.name != "show.js" for m in re.finditer(r"[^`'\"\n]{0,30}\b(?:Running|Box|Image|Image→Video) (?:tab|page)\b", _shown(p))]; assert not left, left
    assert 'location.hash="#/settings/pin"' in read("final.js")


def test_a_phone_does_not_zoom_in_on_a_field():
    """iPhones zoom in on a field with type under 16 px and stay there."""
    small = []
    for f in sorted(p.name for p in FRONT.glob("*.css") if p.name != "production.css"):
        css = re.sub(r"/\*.*?\*/", "", read(f), flags=re.S)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if not re.search(r"\b(?:input|textarea|select)\b(?!\[type=(?:checkbox|radio|range|file))|#wp_text", sel): continue
            small += [f"{f}: {sel.strip()[-70:]} {m.group(1)}px" for m in re.finditer(r"font(?:-size)?:[^;}]*?(\d+(?:\.\d+)?)px", body) if float(m.group(1)) < 16]
    assert not small, small


def test_the_bar_does_not_cover_what_has_the_focus():
    """Tab, and every jump to a part of a page, stop above the bar at the bottom, and above the bar of Film and Prompt Lab too."""
    css = re.sub(r"/\*.*?\*/", "", read("omt.css"), flags=re.S)
    assert re.search(r"(?:^|\})\s*html\{[^}]*scroll-padding:[^;}]*var\(--tabs\)", css) and re.search(r"html:has\(body:is\(\[data-page=film\],\[data-page=optimize\]\)\)\{scroll-padding-bottom:", css)


def test_a_finished_lock_is_said_once_and_goes():
    """"The cast is locked" is news, not a state: left on the bar it stood next to "The film changed since"."""
    line = next(l for l in read("castlock.js").splitlines() if "The cast is locked: every beat now has its own looks." in l); assert "UI.toast(" in line and 'say("")' in line


def test_a_beats_words_are_never_cut():
    """`field-sizing` is new: on an older iPhone a box of words would stay two lines high. The page then sizes it itself."""
    ui, app = read("ui.js"), read("app.js")
    assert 'CSS.supports("field-sizing","content")' in ui and "ResizeObserver" in ui
    draw = re.split(r"\n const ", app.split(" const drawShots=()=>{", 1)[1], maxsplit=1)[0]; assert "UI.grow(shotsEl)" in draw


def test_a_size_stays_on_one_line():
    line = next(l for l in read("app.js").splitlines() if l.startswith("const jobSize=")); assert "\\u00a0\u00d7\\u00a0" in line or "\u00a0\u00d7\u00a0" in line


# ---- what the page knows of the library ----
def _run(code):
    if not shutil.which("node"): pytest.skip("needs node")
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True); assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _lib(script):
    """run app.js's own library list (between its two comments) against a pretend server: db is what it has, hid what it keeps from this page"""
    js = read("app.js"); block = js[js.index("/* library */"):js.index("/* end library */")]
    return _run("""const state={library:[],castIds:[],counts:null},UI={tabs(){}},lid=v=>/^\\d+$/.test(String(v))?+v:v,asked=[],heard={},document={dispatchEvent(){},addEventListener(k,f){heard[k]=f}},marked=(files,mark)=>heard["omt:marked"]&&heard["omt:marked"]({detail:{files,mark}});class CustomEvent{};
let db=[],hid=new Set(),off=false,own=async()=>[],gates=[],rev="r1";const stacksFetch=async()=>{},idbAll=()=>own();
const fetch=async u=>{asked.push(u);if(off)throw new TypeError("offline");const q=new URL(u,"http://x").searchParams,w=q.get("files"),o=+q.get("offset")||0,l=db.filter(e=>!hid.has(e.file)&&(!w||w.split("|").includes(e.file)));
 const items=l.slice(o,o+(+q.get("limit")||300)),total=l.length;if(gates.length)await gates.shift();const lib=rev;return{ok:true,json:async()=>({total,items,counts:{look:0},lib})};};
const pics=n=>Array.from({length:n},(_,i)=>({file:`p${i}.png`,kind:"image",t:9000-i,w:832,h:1216,prompt:"words"})),ids=()=>state.library.map(i=>i.id);
""" + block + ";(async()=>{const out=await(async()=>{" + script + "})();console.log(JSON.stringify(out))})()")


def test_a_deleted_or_hidden_picture_is_gone_everywhere():
    """Make keeps the picture it works with, however old; the server says with every list whether this page may still see it."""
    s = "db=pics(3);await refreshLib();libKeep(libItem('s:p1.png'));const was=!!libItem('s:p1.png');"
    assert _lib(s + "db=db.filter(e=>e.file!=='p1.png');await refreshLib();return[was,libItem('s:p1.png'),!!libItem('s:p2.png')]") == [True, None, True]      # deleted, here or on another device
    assert _lib(s + "hid.add('p1.png');await refreshLib();return[was,libItem('s:p1.png')]") == [True, None]                                             # its stack went behind the PIN
    assert _lib(s + "off=true;await refreshLib();return!!libItem('s:p1.png')") is True                                                                # no answer is not a no


def test_an_older_picture_keeps_its_size():
    """The list holds the newest 400. One picked further down is asked for by name, so its shape and words stay known."""
    s = "db=pics(450);await refreshLib();await libMore();libKeep(libItem('s:p430.png'));libKeep(libItem('s:p2.png'));asked.length=0;await refreshLib();const x=libItem('s:p430.png');"
    assert _lib(s + "return[state.library.length,x.w,x.h,x.prompt]") == [400, 832, 1216, "words"]
    assert _lib(s + "return asked.filter(u=>u.includes('files=')).map(u=>new URL(u,'http://x').searchParams.get('files'))") == ["p430.png"]
    assert _lib("db=pics(450);state.castIds=['s:p440.png','s:p1.png'];await refreshLib();return[castItem('s:p440.png').w,castItem('s:p1.png').w]") == [832, 832]      # a picture of the cast
    assert _lib("db=pics(3);libKeep(libGuess('p1.png'));libKeep(libGuess('gone.png'));const w=libItem('s:p1.png').w||0;await refreshLib();return[w,libItem('s:p1.png').w,libItem('s:gone.png')]") == [0, 832, None]      # sent here before the list was in


def test_a_late_answer_does_not_bring_back_what_is_hidden():
    assert _lib("db=pics(2);let go;gates=[new Promise(r=>go=r)];const first=refreshLib();hid.add('p0.png');await refreshLib();go();await first;return ids()") == ["s:p1.png"]


def test_the_library_opens_without_the_browsers_own_store():
    """Only uploads made without a server are in it: a phone that blocks or loses it still shows everything on the box."""
    assert _lib("db=pics(2);own=async()=>{throw new Error('blocked')};await refreshLib();return ids()") == ["s:p0.png", "s:p1.png"]


def test_a_lost_store_is_opened_again():
    js = read("app.js"); block = js[js.index("let _db;"):js.index("const idbAll=")]
    fake = """let n=0,blocked=false;const indexedDB={open(){const q={};n++;const me=n;setTimeout(()=>{if(blocked){q.error=new Error("blocked");return q.onerror();}const d={transaction(){if(d.dead)throw new Error("the connection is closing");
 const t={objectStore:()=>({getAll:()=>({result:me})})};setTimeout(()=>t.oncomplete(),0);return t;}};q.result=d;last=d;q.onsuccess();},0);return q;}};let last=null;const all=()=>idbTx("readonly",s=>s.getAll());"""
    assert _run(fake + block + ";(async()=>{const a=await all();last.dead=true;const b=await all();console.log(JSON.stringify([a,b]))})()") == [1, 2]                              # a phone that slept
    assert _run(fake + block + ";(async()=>{blocked=true;const a=await all().catch(()=>'no');blocked=false;console.log(JSON.stringify([a,await all()]))})()") == ["no", 2]


# ---- words that are only lent to this page ----
def _priv(script):
    """the page's own priv.js with a pretend server: P is what /api/debug/state answers"""
    return _run("""const bus=new EventTarget();globalThis.window=globalThis;globalThis.localStorage={getItem:()=>null,setItem(){}};globalThis.addEventListener=bus.addEventListener.bind(bus);globalThis.dispatchEvent=bus.dispatchEvent.bind(bus);
let gate=null;const tagEl=()=>({setAttribute(){},remove(){}}),sent=[],P={ok:true,has_pin:true,unlocked:true,hide_prompts:true,minutes_left:20};globalThis.document={addEventListener(){},visibilityState:"hidden",createElement:tagEl};
globalThis.fetch=async(u,o)=>{if(!u.includes("debug/state")){sent.push([u,JSON.parse(o.body)]);if(gate)await gate;}return{status:200,ok:true,json:async()=>u.includes("debug/state")?P:{ok:true,prompt_ref:"pr_0123456789abcdef"}};};
const box=v=>({value:v,dataset:{},isConnected:true,_a:{placeholder:"What do you want to see?"},getAttribute(k){return this._a[k]},setAttribute(k,x){this._a[k]=x},closest:()=>null,after(){},dispatchEvent(){}}),tick=()=>new Promise(r=>setTimeout(r,5));
""" + read("priv.js") + ";(async()=>{await OMTPriv.refresh();const out=await(async()=>{" + script + "})();console.log(JSON.stringify(out))})()")


def test_words_from_an_item_are_put_away_when_prompts_are_hidden_again():
    """Taken from a picture while Troubleshooting was open: after locking (or 30 minutes) the box holds them for the server, unread."""
    lend = "const b=box('a man on the pier');OMTPriv.lend(b,'Prompt from a Library item, sent as it was made','Prompt from a Library item');"
    lock = "P.unlocked=false;P.minutes_left=0;await OMTPriv.refresh();await tick();"
    assert _priv(lend + lock + "return[b.value,b._a.placeholder,OMTPriv.field(b),sent]") == ["", "Prompt from a Library item", {"prompt": "", "prompt_ref": "pr_0123456789abcdef"}, [["/api/prompt_ref/compose", {"parts": ["a man on the pier"], "sep": ""}]]]
    assert _priv(lend + "b.value='my own words';" + lock + "return[b.value,sent.length]") == ["my own words", 0]      # changed since: they are the person's own now
    assert _priv(lend + "P.minutes_left=12;await OMTPriv.refresh();await tick();return[b.value,sent.length]") == ["a man on the pier", 0]      # still unlocked
    assert _priv("const b=box('typed here');" + lock + "return b.value") == "typed here"
    assert "OMTPriv.lend(" in _fn(read("app.js"), "handOff")


LATE = """const waits=[],did=[];let clock=1e6;const Date={now:()=>clock},setTimeout=(f,ms)=>waits.push([f,ms]),refreshLib=()=>{did.push("lib")};
const pic=(kind,on)=>({dataset:{},isConnected:true,localName:kind,parentElement:{classList:{contains:()=>on}},get src(){return kind},set src(v){did.push("again")},load(){did.push("load")},play(){did.push("play");return Promise.resolve()}});
const round=p=>{did.length=0;late(p);const w=waits.pop();if(w)w[0]();return[did.slice(),p.dataset.late||0,w?w[1]:0]};
"""


def test_a_picture_that_did_not_arrive_is_asked_for_again():
    """One lost answer on a phone must not take a picture out of the reel: the library is asked once whether it is still there, and the picture again, later each time."""
    js = LATE + _fn(read("make.js"), "late")
    got = _run(js + ";const a=pic('img');const l=[];for(let i=0;i<8;i++)l.push(round(a));console.log(JSON.stringify(l))")
    assert got[0] == [["lib", "again"], 1, 1500] and got[1] == [["again"], 2, 3000] and got[5] == [["again"], 6, 48000]
    assert got[6] == got[7] == [[], "over", 0]      # a minute and a half later it says so; the server's return, or the next visit, asks again
    gone = _run(js + ";const a=pic('img'),b=pic('img');late(a);late(b);const n=did.length;clock+=5000;late(pic('img'));b.isConnected=false;did.push('-');waits[1][0]();console.log(JSON.stringify([n,did]))")
    assert gone == [1, ["lib", "lib", "-"]]      # twenty lost together ask the library once


def test_a_clip_that_did_not_arrive_is_asked_for_again():
    """A clip is only fetched when it plays: the one in the middle is started again, one at the side goes back to its picture."""
    js = LATE + _fn(read("make.js"), "late")
    assert _run(js + ";console.log(JSON.stringify([round(pic('video',true)),round(pic('video',false))]))") == [[["lib", "load", "play"], 1, 1500], [["load"], 0, 1500]]
    assert '"loadeddata"' in _fn(read("make.js"), "build")      # a clip has no load event


def test_what_became_of_a_picture_you_cannot_see():
    said = "[unseen([{hidden:true}],false),unseen([{}],true),unseen([{}],false),unseen([{},{hidden:true}],false)]"
    assert _node(said) == [" It went into a hidden stack.", " It is safe in the Library.", "", " It went into a hidden stack."]


def test_two_quick_taps_make_one_batch():
    """A finger that bounces, or a double tap: the second press within a moment is dropped, a later one makes the next batch."""
    js = _fn(read("make.js"), "oneTap")
    got = _run("""let f=null,cap=null;const c={addEventListener(k,g,o){f=g;cap=[k,o]}};""" + js + """;oneTap(c);const out=[];
const tap=(t,on=true)=>{let gone=false;f({timeStamp:t,target:{closest:()=>on?{}:null},stopImmediatePropagation(){gone=true},preventDefault(){}});out.push(gone)};
tap(1000);tap(1170);tap(1500);tap(1650,false);tap(2400);tap(2500);console.log(JSON.stringify([cap,out]))""")
    assert got == [["click", True], [False, True, True, False, False, True]]
    assert "oneTap(" in _fn(read("make.js"), "panel")


def test_stop_is_said_when_it_has_stopped():
    """The server's yes only means it was told: the page says Stopped when the job has ended, and what was ready by then."""
    assert _node("[stopLine([{ok:true},{ok:true}]),stopLine([{ok:false,error:'that job is not running'}]),stopLine([{ok:true},{ok:false,error:'that job is not running'}])]") == ["", "It had just finished.", ""]
    say = lambda *l: _node("(globalThis.UI={plain:e=>e?e[0].toUpperCase()+e.slice(1):''},stopLine(" + json.dumps(l) + "))")
    assert say({"ok": True}, {"ok": False, "error": "no disk"}) == "No disk" and say({"ok": False}) == "Could not stop it." and "OMTMake.stopLine([r])" in read("app.js")
    assert _node("[stopped(0,4),stopped(1,4),stopped(2,4),stopped(4,4),stopped(1,1)]") == ["Stopped.", "Stopped. 1 of 4 was ready.", "Stopped. 2 of 4 were ready.", "It had just finished.", "It had just finished."]


def test_a_film_still_is_named_after_its_scene():
    """What OMT puts in front of a prompt (the trigger word, who is on which picture) is not its name."""
    js = read("make.js"); two = js[js.index(" const OWN="):js.index(" function cap(")]
    name = lambda p: _run("const OMTPriv={unlocked:true,hiding:false},short=m=>'model '+m;" + two + ";console.log(JSON.stringify(words(" + json.dumps({"prompt": p, "model": "m"}) + ")))")
    assert name("mzqv, Image 1 is the lead. Image 2 is the second person. A man walks along the harbour wall, dusk") == "A man walks along the harbour wall"
    assert name("Reference 1 is the first frame. Reference 2 is Ethan, in a coat. He turns to the sea") == "He turns to the sea"
    assert name("mzqv, a red fox in the snow, dusk") == "a red fox in the snow" and name("Image 1 is the lead.") == "Image 1 is the lead"


# ---- marks, beats and other devices ----
def test_undo_before_the_answer_is_the_last_word():
    """In the review Undo can be tapped before the server has answered Bad: it goes out right after, so the clip does not stay bad."""
    s = "const it={file:'a.mp4',server:true,mark:null},other={file:'b.mp4',server:true,mark:null};let go;gate=new Promise(r=>go=r);const wait=()=>new Promise(r=>setTimeout(r,5)),l=()=>sent.map(x=>[x[1].files[0],x[1].mark]);"
    first, after, m = _marks(s + "const a=setMarks([it],'bad'),b=setMarks([it],null),c=setMarks([other],'good');await wait();const first=l();go();await Promise.all([a,b,c]);return[first,l(),it.mark]")
    assert first == [["a.mp4", "bad"], ["b.mp4", "good"]] and after == first + [["a.mp4", None]] and m is None      # another clip does not wait for it
    assert _marks(s + "const a=[setMarks([it],'bad'),setMarks([it],null),setMarks([it],'bad')];await wait();go();await Promise.all(a);return[l().map(x=>x[1]),it.mark]") == [["bad", None, "bad"], "bad"]
    assert _marks(s + "reply=new TypeError('x');const a=setMarks([it],'bad');await wait();const b=setMarks([it],null);go();await a;reply={ok:true};const r=await b;return[r.ok,l().length,it.mark]") == [True, 2, None]      # it goes out also when the first one did not arrive


def _review(script):
    """the review's own Bad, Good and Undo, with the page's mark-making and a pretend server. heard: what every list is told"""
    js = read("library.js"); block = js[js.index("/* marks */"):js.index("/* end marks */")] + "".join(_fn(js, n) for n in ("judge", "decide", "undo") if f"function {n}(" in js)
    return _run("""const sent=[],told=[],heard=[];let replies=[],gate=null;const post=async(u,b)=>{sent.push(b.mark);const r=replies.shift()||{ok:true};if(gate)await gate;if(r==='lost')throw new TypeError('x');return r;};
const it={file:'a.mp4',server:true,mark:null},RV={i:0,list:[it],at:0},card=()=>{RV.at=0},UI={toast:t=>told.push(t)},refreshLib=()=>{},document={dispatchEvent:e=>heard.push(e.detail.mark)};class CustomEvent{constructor(k,o){this.detail=o.detail}}const wait=()=>new Promise(r=>setTimeout(r,5));
""" + block + ";(async()=>{const out=await(async()=>{" + script + "})();console.log(JSON.stringify(out))})()")


def test_a_mark_that_was_never_saved_is_not_remembered_by_undo():
    """Bad and Undo while the line is gone: neither arrived, so the clip still needs a look. What the server has counts, not what was tapped."""
    go = "let go;gate=new Promise(r=>go=r);const end=async()=>{go();await wait();await wait();return[it.mark||null,heard.includes('bad'),heard.at(-1)||null,told.length>0]};"
    assert _review(go + "replies=['lost','lost'];decide('bad');undo();return end()") == [None, False, None, True]
    assert _review(go + "replies=[{ok:true},'lost'];decide('bad');undo();return end()") == ["bad", True, "bad", True]      # Bad was saved and Undo was not: the clip is bad, and that is said
    assert _review(go + "decide('bad');undo();return end()")[::2] == [None, None]
    assert _review(go + "replies=['lost','lost','lost'];decide('bad');undo();decide('good');return end()")[::2] == [None, None]
    assert _review(go + "decide('bad');undo();decide('good');return end()")[::2] == ["good", "good"]
    assert _review("replies=['lost'];decide('bad');await wait();return[it.mark||null,told.length]") == [None, 1]


def _wall(script):
    """run the open Library's own upkeep (between its two comments in library.js): state.library is what the server just sent, named() what it knows by name"""
    js = read("library.js"); block = js[js.index("/* wall */"):js.index("/* end wall */")]
    return _run("""const drawn=[],asked=[];let have=()=>[],page="library",top=0;const state={library:[],libFrom:-Infinity,libOff:false,counts:{}},TG={on:false},LB={filter:"all",gen:1,items:[],ids:new Set(),local:[],off:0,total:0,done:true,loading:false,err:"",tiles:new Map()};
const FITS={all:()=>true,good:i=>i.mark==="good"},lbq=()=>({}),curRoute=()=>page,draw=()=>drawn.push(LB.items.map(i=>i.id).join("")),early=()=>state.library.filter(FITS[LB.filter]),libNamed=async f=>{asked.push(f);return have(f);};
const scrollY=0,it=(id,ts,mark=null)=>({id,file:id,ts,mark,faults:null,w:1,h:1,s:null,server:true}),wall=(l,total)=>{LB.items=l;LB.ids=new Set(l.map(i=>i.id));LB.off=l.length;LB.total=total??l.length;l.forEach(i=>LB.tiles.set(i.id,{}));},now=(l,from)=>{state.library=l;state.libFrom=from??-Infinity;};
""" + block + ";(async()=>{const out=await(async()=>{" + script + "})();console.log(JSON.stringify(out))})()")


def test_a_picture_deleted_elsewhere_leaves_the_open_wall():
    abc = "wall([it('a',9),it('b',8),it('c',7)]);"; show = "return[LB.items.map(i=>i.id).join(''),LB.off,LB.total,LB.tiles.size,asked.length,drawn.length]"
    assert _wall(abc + "now([it('a',9),it('c',7)]);state.counts={all:2};await wallSync();" + show) == ["ac", 2, 2, 2, 0, 1]
    assert _wall(abc + "now([it('d',10),it('a',9),it('c',7)]);state.counts={all:3};await wallSync();" + show) == ["dac", 3, 3, 2, 0, 1]      # and what was made meanwhile goes on top
    assert _wall(abc + "now([it('a',9),it('b',8),it('c',7)]);state.counts={all:3};await wallSync();" + show) == ["abc", 3, 3, 3, 0, 0]      # nothing changed: nothing is drawn again
    assert _wall(abc + "now([it('a',9)]);state.libOff=true;await wallSync();" + show)[0] == "abc"      # no answer is no news
    assert _wall(abc + "now([it('a',9)]);TG.on=true;await wallSync();const picking=LB.items.length;TG.on=false;state.counts={all:1};await wallSync();return[picking,LB.items.length]") == [3, 1]      # tiles do not jump away while you pick


def test_older_pictures_are_asked_for_by_name():
    """The list a page gets holds the newest 400. When the counts say that something older is gone, the wall asks for what it shows of those."""
    s = "wall([it('a',9),it('b',8),it('c',7),it('d',6)],6);now([it('a',9),it('b',8)],8);have=f=>[it('d',6,'good')];state.counts={all:%d};await wallSync();return[LB.items.map(i=>i.id).join(''),LB.items.at(-1).mark,LB.off,LB.total,asked]"
    assert _wall(s % 5) == ["abd", "good", 3, 5, [["c", "d"]]]
    assert _wall(s % 6) == ["abcd", None, 4, 6, []]      # the counts add up: nothing is asked


def test_what_was_deleted_while_you_scroll_leaves_too():
    """Then the next page of the wall comes from a list that has changed already: its total agrees with the counts, and it has moved up, so one picture would never show."""
    js = read("library.js"); more = js[js.index("async function more()"):js.index("const fresh0=")]
    s = """let srv='abcdefghi'.split('').map((c,n)=>it(c,90-n));const WANT={},pageSize=()=>3,foot=()=>{},near=()=>false,refreshLib=()=>{},libPage=async(off,n)=>({items:srv.slice(off,off+n),total:srv.length});
""" + more + """;Object.assign(LB,{total:null,done:false});await more();await more();const see=()=>LB.items.map(i=>i.id).sort().join('');have=f=>srv.filter(i=>f.includes(i.file));
const elsewhere=async(...gone)=>{srv=srv.filter(i=>!gone.includes(i.id));await more();const before=see();now([],1e9);state.counts={all:srv.length};await wallSync();return[before,see(),LB.total,asked.length]};"""
    assert _wall(s + "return elsewhere('b')") == ["abcdefghi", "acdefghi", 8, 1]
    assert _wall(s + "return elsewhere('b','c','d')") == ["abcdefghi", "aefghi", 6, 1]
    assert _wall(s + "const l=await elsewhere('b');now([],1e9);await wallSync();return[l[1],asked.length]") == ["acdefghi", 1]      # settled: it is not asked again and again
    assert _wall(s + "return elsewhere()") == ["abcdefghi", "abcdefghi", 9, 0]
    assert _wall(s + "have=()=>{throw new TypeError('offline')};await elsewhere('b');have=f=>srv.filter(i=>f.includes(i.file));await wallSync();return[see(),asked.length]") == ["acdefghi", 2]      # no answer is no news


def test_a_mark_is_newer_than_an_answer_that_was_asked_for_before_it():
    """Items are asked for by name when a stack opens. On a slow line you mark one before the answer is here: the older answer must not take the mark away."""
    s = "db=pics(3);let go;gates.push(new Promise(r=>go=r));const q=libNamed(['p0.png','p1.png','p2.png']);marked(['p1.png'],'good');go();const l=await q;"
    assert _lib(s + "return l.map(i=>i.mark)") == [None, "good", None]
    assert _lib(s + "db[1].mark='bad';return(await libNamed(['p1.png'])).map(i=>i.mark)") == ["bad"]      # asked for after it: the server knows best


def test_the_page_asks_again_when_the_library_changed():
    """The number that comes with /api/jobs is another one than the list was read at: one answer is waited out (what this page did itself is read again at once), then the list is asked for."""
    s = "state.libRev='a';const t=[];for(const [v,at] of %s)t.push(libNews(v,at));return t"
    assert _lib(s % json.dumps([["a", 10000], ["b", 16000], ["b", 22000]])) == [False, False, True]
    assert _lib(s % json.dumps([["b", 10000], ["a", 16000], ["c", 22000], ["d", 23000]])) == [False, False, False, True]      # this page's own change, then somebody else's
    assert _lib(s % json.dumps([["b", 10000], ["c", 11000], ["d", 12000], ["e", 18000], ["f", 19500]])) == [False, True, False, False, True]      # a batch is being made: not more often than every 8 seconds
    assert _lib("return[libNews('b',1),libNews('b',9e9)]") == [False, False]      # no list yet
    s = "db=pics(2);rev='r7';await refreshLib();const a=[state.libRev,state.libFrom];db=pics(500);rev='r8';await refreshLib();const b=[state.libRev,state.libFrom];off=true;rev='r9';await refreshLib();return[a,b,state.libRev]"
    assert _lib(s) == [["r7", None], ["r8", (9000 - 399) * 1000], "r8"]      # (null: -Infinity, the list is complete)


# ---- stacks ----
def _stack(script):
    """run the stack page's own list (between its two comments in library.js)"""
    js = read("library.js"); block = js[js.index("/* stack items */"):js.index("/* end stack items */")]
    return _run("""const drawn=[],asked=[];let have=f=>f.map(n=>row(n)),stack={id:"s1",items:[]};const row=(file,o={})=>({id:"s:"+file,file,kind:/mp4$/.test(file)?"video":"image",b64:"/out/"+file,ts:5000,mark:"good",s:4.2,server:true,...o});
const later=[],setTimeout=(f,ms)=>later.push(f),lbq=()=>({}),state={library:[],notes:{}},noteItem=f=>String(f).startsWith("note:"),SEEN=new Map(),ST={open:"s1",items:[]},curStack=()=>ST.open===stack.id?stack:null,draw=()=>drawn.push(ST.items.map(i=>i.mark||"-").join("")),libMap=e=>({...e,id:"s:"+e.file,ts:0,mark:null,server:true}),libNamed=async f=>{asked.push(f);return have(f);};
""" + block + ";(async()=>{const out=await(async()=>{" + script + "})();console.log(JSON.stringify(out))})()")


def test_old_items_in_a_stack_show_their_marks():
    """A stack's items are only file names. What is older than the newest 400 is asked for by name, so it has its mark, its flag and its length too."""
    s = "stack.items=['new.png','old.mp4','note:1','gone.png'];state.library=[row('new.png',{mark:'bad'})];have=f=>f.filter(n=>n!=='gone.png').map(n=>row(n));ST.items=stackItems(stack);const before=ST.items.map(i=>i.mark||null);await fillStack(true);"
    assert _stack(s + "return[before,ST.items.map(i=>i.mark||null),ST.items[1].s,asked,drawn.length]") == [["bad", None, None, None], ["bad", "good", None, None], 4.2, [["old.mp4", "gone.png"]], 1]
    assert _stack(s + "ST.items=stackItems(stack);await fillStack();return[ST.items[1].mark,asked.length]") == ["good", 1]      # the stack is read again: known by now, and the missing one is not asked for each time
    assert _stack(s + "have=f=>f.map(n=>row(n,{mark:'bad'}));await fillStack(true);return[ST.items[1].mark,asked.length]") == ["bad", 2]      # opened again: marks may have changed on another device
    assert _stack("stack.items=['old.mp4'];ST.items=stackItems(stack);const p=fillStack(true);ST.open=null;ST.items=[];await p;return[ST.items.length,drawn.length]") == [0, 0]      # left before the answer
    assert _stack("stack.items=['old.mp4'];ST.items=stackItems(stack);have=()=>{throw new TypeError('offline');};await fillStack(true);return[ST.items.length,drawn.length]") == [1, 0]
    # no answer: they are asked for again a little later, as long as the stack is open
    lost = "stack.items=['old.mp4'];ST.items=stackItems(stack);have=()=>{throw new TypeError('offline');};await fillStack(true);have=f=>f.map(n=>row(n));const again=async()=>{for(const f of later.splice(0))await f();};"
    assert _stack(lost + "await again();return[ST.items[0].mark||null,asked.length,later.length]") == ["good", 2, 0]
    assert _stack(lost + "ST.open=null;ST.items=[];await again();return asked.length") == 1


def test_a_mark_made_elsewhere_moves_it_off_a_filtered_wall():
    assert _wall("LB.filter='good';wall([it('a',9,'good'),it('b',8,'good')]);now([it('a',9,'bad'),it('b',8,'good')]);state.counts={good:1};await wallSync();return[LB.items.map(i=>i.id),LB.total]") == [["b"], 1]


def test_marking_several_when_one_is_gone():
    """One of them was deleted on another device: the others are marked, and the line says how many are not there, not which file."""
    three = "const its=['a.mp4','b.mp4','c.png'].map(f=>({file:f,server:true,mark:null}));"
    assert _marks(three + "reply={ok:true,files:['a.mp4','c.png'],mark:'good',gone:1};const r=await setMarks(its,'good');return[r.ok,r.gone,its.map(i=>i.mark)]") == [True, 1, ["good", None, "good"]]
    line = lambda *a: _marks(f"return markedLine({','.join(json.dumps(x) for x in a)})")
    assert line(3, "good") == "3 marked good." and line(2, "bad", 1) == "2 marked bad. 1 is not there any more." and line(1, "good", 2) == "1 marked good. 2 are not there any more."


def test_undo_gives_every_mark_back():
    """Undo after marking several: each one gets the mark it had, not none."""
    s = "const its=['a.png','b.png','c.png','d.png'].map((f,i)=>({file:f,server:true,mark:['good','bad',null,'good'][i]})),was=its.map(i=>i.mark);await setMarks(its,'bad');sent.length=0;const ok=await marksBack(its,was,setMarks);"
    assert _marks(s + "return[ok,sent.map(x=>x[1]),its.map(i=>i.mark)]") == [True, [{"files": ["a.png", "d.png"], "mark": "good"}, {"files": ["b.png"], "mark": "bad"}, {"files": ["c.png"], "mark": None}], ["good", "bad", None, "good"]]
    assert "marksBack(" in _fn(read("library.js"), "onBar") and "mark(l,null)" not in _fn(read("library.js"), "onBar")


def test_a_clip_goes_to_the_film_as_a_clip():
    assert _film("[beatFrom({kind:'video',src:'/out/v.mp4',s:5.04},8),beatFrom({kind:'video',src:'/out/v.mp4',s:0},8),beatFrom({kind:'image',src:'/out/a.png'},8)]") == [
        {"seconds": 5, "image": None, "video": "/out/v.mp4"}, {"seconds": 8, "image": None, "video": "/out/v.mp4"}, {"seconds": 8, "image": "/out/a.png", "video": None}]
    lib = read("library.js"); k = lib.index('if(a==="send-film")'); assert "...beatFrom(it," in lib[k:k + 900]


def test_undo_puts_one_beat_back():
    """A beat added after another was removed stays when the removal is undone."""
    assert _film("beatBack(['a','c','new'],'b',1)") == ["a", "b", "c", "new"] and _film("beatBack([],'b',3)") == ["b"] and "beatBack(state.shots,x,i)" in read("app.js")


def test_what_another_device_made_is_noticed():
    """A picture takes six seconds, an idle page asks every six: a job nobody saw running still counts, and so do those that ended while this page was away."""
    js = _fn(read("activity.js"), "finished")
    got = _run("""let prevRun=new Map(),known=null,cancelling={},flash=null,fired=[],flashed=0;const LLM=/^(write)$/,window={},hidden=()=>false,UI={plain:x=>x},label=x=>x,say=()=>{},setFlash=()=>{flashed++},dispatchEvent=e=>fired.push(e.detail.map(j=>j.id)),CustomEvent=function(t,o){this.detail=o.detail};
""" + js + """;const j=(id,status="done")=>({id,status,kind:"image",started:1,finished:9}),go=(running,recent)=>{fired=[];flashed=0;finished({now:1,running:running.map(i=>j(i,"running")),recent:recent.map(i=>j(i))});return[fired,flashed]};
console.log(JSON.stringify([go([],["a"]),go([],["a"]),go([],["b","a"]),go(["c"],["b","a"]),go([],["d","c","b","a"]),go([],["d","c","b","a"])]))""")
    assert got == [[[], 0], [[], 0], [[["b"]], 0], [[], 0], [[["c", "d"]], 1], [[], 0]]


def test_when_a_pin_runs_out_the_pictures_go():
    """An entered PIN lasts 30 minutes on the server. The page asks once a minute while one is open, and then takes away what it showed."""
    lib = read("library.js"); block = lib[lib.index("let pins=0"):lib.index("// ---- stack actions ----")]
    got = _run("""let on=null,every=null,did=[];const state={stacks:[]},V={el:1},document={hidden:false,addEventListener(k,f){on=f}},setInterval=(f,ms)=>{every=[f,ms]},closeViewer=()=>did.push("viewer"),refreshLib=()=>did.push("list"),reloadLib=()=>did.push("wall"),stacksFetch=()=>did.push("ask");
""" + block + """;const st=(...l)=>{did=[];state.stacks=l.map(o=>({hidden:true,locked_out:!o}));on();return did},tick=()=>{did=[];every[0]();return did};
console.log(JSON.stringify([every[1],st(false),tick(),st(true),tick(),st(true),st(false),tick()]))""")
    gone = ["viewer", "list", "wall"]; assert got == [60000, [], [], [], ["ask"], [], gone, []]


def test_the_first_page_waits_for_every_script():
    """More, Library and the others are drawn by scripts that come after app.js. On a slow line the list of models can be here before them."""
    js = read("app.js"); boot = js[js.index("// ---- boot ----"):]
    got = _run("""let did=[],on={};const state={},load=()=>did.push("load"),castMigrate=async()=>{},route=()=>did.push("route"),refreshLib=()=>did.push("lib"),fetch=async()=>({json:async()=>[]}),
document={readyState:"loading",addEventListener:(k,f)=>{on[k]=f}},addEventListener=document.addEventListener;
""" + boot + """;setTimeout(()=>{const early=[...did];document.readyState="interactive";(on.DOMContentLoaded||(()=>{}))();setTimeout(()=>console.log(JSON.stringify([early,did])),20)},20)""")
    assert got == [["load"], ["load", "route", "lib"]]
    later = [n for n in re.findall(r'<script src="/static/([\w.]+)', read("index.html").split("/static/app.js")[1])]
    assert "more.js" in later and not re.search(r"<script[^>]+(async|defer|module)", read("index.html"))


def test_a_beat_list_that_failed_reads_as_a_sentence():
    line = re.search(r"^ const plain=.*$", read("ui.js"), re.M).group(0)
    said = _run(line + """;console.log(JSON.stringify(["director: ValueError: the writer's answer broke off","Failed: a picture","writer: TimeoutError: timed out"].map(plain)))""")
    assert said == ["The writer's answer broke off", "Failed: a picture", "Writer: timed out"]
    assert "Nothing changed: ${UI.plain(e.message)}" in read("app.js")


# ---- how long a film still takes, and the ping (27 December, later) ----
def test_a_film_says_the_time_the_server_worked_out():
    """Its steps are of very different lengths (stills in seconds, clips in minutes): the page never guesses from them."""
    film = {"id": "film-ab", "kind": "film", "step": 39, "total": 51, "started": 1000, "left_s": 1620}; blind = {k: v for k, v in film.items() if k != "left_s"}
    assert _node(f"[left({{models:{{}}}},{json.dumps(film)},2000),left({{models:{{}}}},{json.dumps(blind)},2000),left({{models:{{}}}},{json.dumps({**blind, 'kind': 'image', 'id': 'a'})},2000)]") == [1620, None, pytest.approx(1000 * 12 / 39)]
    act = read("activity.js"); eta = act[act.index("const eta="):act.index("const sample=")]
    say = lambda j: _run(f"const samples={{'film-ab':[{{s:30,t:0}},{{s:39,t:80}}]}},etaHeld={{}},dur=s=>s+' s';{eta};console.log(JSON.stringify(eta({json.dumps(j)})))")
    assert say(film) == "~1620 s left" and say(blind) == "" and say({**blind, "kind": "image"}) != ""
    assert _act("[leftSaid(1620),leftSaid(0),leftSaid(null)]".replace("[", "(globalThis.UI={about:s=>'about '+s},[").replace("]", "])")) == ["about 1620 left", "", ""]


def test_a_picture_goes_in_between_two_steps_of_a_film():
    """A film never holds the card, the step it is at does, and what waits goes before its next step (FILM_STEP_GAP): Make counts down to the end of that step."""
    film, step, mine = {"id": "film-ab", "kind": "film", "left_s": 600}, {"id": "film-ab.3", "kind": "video", "left": 90}, {"id": "p1", "kind": "image", "left": 6}
    q, js = {"id": "p2", "kind": "image", "phase": "queued: waiting for the GPU"}, read("make.js"); on = next(l for l in js.splitlines() if "const jobsOn=" in l)
    wait = lambda *l: _run("const S={d:{running:" + json.dumps(l) + "}},waits=j=>/^queued/.test(j.phase||''),SENT=[{jobs:['p2'],sec:6}],left=(t,j)=>j.left??null,nowS=()=>0;" + on + _fn(js, "wait") + "console.log(JSON.stringify([jobsOn().length,wait()]))")
    assert wait(film, step) == [1, 90] and wait(film, step, q) == [2, 96] and wait(mine) == [1, 6]
    assert wait(film) == wait() == [0, 0]      # between two steps, or while it joins its clips, the card is free
    assert wait(film, {**step, "left": None}) == [1, None]


def test_the_page_says_since_when_nobody_touched_it():
    """So the phone is told only when nobody is looking: a page left open on another screen is nobody."""
    act = read("activity.js"); url = lambda on: _run(f"const runningOn=()=>{on},watching=()=>false,touched=1000;Date.now=()=>8400;" + _fn(act, "jobsUrl") + "console.log(JSON.stringify(jobsUrl()))")
    assert url("true") == "/api/jobs?idle=7" and url("false") == "/api/jobs?preview=0&idle=7" and act.count("fetch(jobsUrl()") == 1
    for e in ("pointerdown", "pointermove", "keydown", "input", "wheel"): assert re.search(rf'\[[^\]]*"{e}"[^\]]*\]\.forEach\(\w=>addEventListener\(\w,touch,', act), e
    line = next(l for l in act.splitlines() if "let touched=" in l); mouse = lambda x: json.dumps({"type": "pointermove", "screenX": x, "screenY": 5})
    seen = _run("let now=0;Date.now=()=>now;const addEventListener=()=>{};" + line + f"const out=[];for(const [t,e] of [[1,{mouse(3)}],[2,{mouse(3)}],[3,{mouse(4)}],[4,{{type:'keydown'}}],[5]]){{now=t;touch(e);out.push(touched);}}console.log(JSON.stringify(out))")
    assert seen == [1, 1, 3, 4, 5]      # a page that moves under a mouse at rest is not a person
    assert 'touch();poll();' in act      # it has just been opened again


def test_the_ping_has_a_switch_a_test_and_plain_words():
    app = read("app.js"); assert 'id="pg_on"' in app and 'id="pg_test"' in app and app.count('post("/api/ping"') == 2
    on, off, none = _act("[{on:true,set:true,to:'ntfy'},{on:false,set:true,to:'ntfy'},{on:true,set:false,to:''}].map(pingSaid)")
    assert "ntfy" in on and "not looking at OMT" in on and off.startswith("Off.") and "data/ping_url" in none
    assert _find("return find('ping',switches()).tools.map(t=>t[2])") == ["#/activity"] and _find("return find('phone notification',switches()).tools.length") == 1


def test_the_switch_for_sleeping_says_what_the_clock_does():
    s, base = dict(ready=True, enabled=True, minutes=30, busy=False, used="", idle_s=720, sleeps_in_s=1080), "After 30 minutes without a tap or a render. "
    say = lambda until="", **k: _act(f"sleepSaid({json.dumps({**s, **k})},{json.dumps(until)})")
    assert say() == base + "Idle for 12 min, asleep in 18 min."
    assert say(idle_s=20, sleeps_in_s=1780) == base + "In use right now."
    assert say(busy=True, sleeps_in_s=None) == base + "Something is being made, so the clock stands still."
    assert say(used="a terminal", idle_s=0) == base + "Still in use: a terminal."
    assert say("21:40") == base + "Kept awake until 21:40."
    assert say(enabled=False, sleeps_in_s=None) == "Off. The box stays on, and costs money, until you turn it off."
    alone = say(ready=False, sleeps_in_s=None); assert "isn\u2019t running" in alone and "yourself" in alone and "Hyperstack" not in read("app.js")
    app = read("app.js"); assert "on.disabled=!ah.ready" in app and "esc(sleepSaid(ah," in app      # the words from the box go in as text
    assert 'post("/api/autohib",{enabled:want})' in app      # the switch leaves the owner's number of minutes alone
