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
