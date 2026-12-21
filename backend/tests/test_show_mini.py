"""Task 13: mini mode on every generation (Image, Remix, Library makers, Image->Video) — what Python can pin by reading the
files, plus the pure helper behind Again's client job id."""
import re
from pathlib import Path

from backend import again

ROOT = Path(__file__).resolve().parents[2]
FRONT = ROOT / "frontend"


def _read(name):
    return (FRONT / name).read_text(encoding="utf-8")


def _section(js, name):
    m = re.search(r"/\* " + name + r" \*/(.*?)/\* end " + name + r" \*/", js, re.S)
    assert m, f"no {name} section"
    return m.group(1)


def _fn(js, name):
    """the text of `function name(...){...}` (brace-matched)"""
    i = js.index("function " + name + "(")
    j = js.index("{", js.index(")", i))
    d, k = 1, j + 1
    while d:
        d += {"{": 1, "}": -1}.get(js[k], 0)
        k += 1
    return js[i:k]


def _strip_css(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _blocks(css, media=()):
    css = _strip_css(css)
    i, n = 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            break
        head = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        body = css[j + 1:k - 1]
        if head.startswith("@media") or head.startswith("@supports"):
            yield from _blocks(body, media + (head,))
        else:
            yield head, body, media
        i = k


OPEN_MINI = re.compile(r"OMTShow\.open\(\{mode:[\"']mini[\"']")
FN_START = re.compile(r"async function \w+\(|(?<![\w.])function \w+\(|\b\w+=async\s*\([^)]*\)\s*=>\s*\{")
GEN_POST = re.compile(r"post\(\s*\"/api/(?:image|video|lib/)")


def test_every_generation_opens_mini():
    """each /api/image, /api/video and /api/lib/ post in app.js / library.js is preceded, inside its own function, by
    OMTShow.open({mode:'mini', …}). /api/lib/order is the writer ordering a film (text only, no picture): not a generation."""
    seen = 0
    for name in ("app.js", "library.js"):
        js = _read(name)
        for m in GEN_POST.finditer(js):
            if js.startswith('post("/api/lib/order"', m.start()):
                continue
            starts = [f.start() for f in FN_START.finditer(js, 0, m.start())]
            assert starts, f"{name}: no function around {js[m.start():m.start() + 40]!r}"
            body = js[starts[-1]:m.start()]
            assert OPEN_MINI.search(body), f"{name}: {js[m.start():m.start() + 40]!r} is not preceded by OMTShow.open({{mode:'mini'"
            seen += 1
    assert seen >= 4, seen   # genImage, genVideo, the makers, join


def test_new_job_id_and_call_sites_pass_it():
    js = _read("show.js")
    assert re.search(r"newJobId\(kind\)", js)
    nid = _fn(js, "newJobId")
    assert "slice(0,3)" in nid and "%1e9" in nid
    app = _read("app.js")
    for f in ("genImage", "genVideo"):
        body = _fn(app, f)
        assert "OMTShow.newJobId(" in body and "jobId:" in body
        assert re.search(r"post\(\"/api/(image|video)\",\{[^}]*job:jid", body), f
        assert "OMTShow.settle(jid," in body and "safeShow(()=>OMTShow.settle(jid," in body, f"{f} hands the response to the show"
        assert "resubmit" in body, f"{f} gives the show a resubmit()"
    lib = _read("library.js")
    i = lib.index("const run=async()=>{")
    run = lib[i:lib.index("back.addEventListener(\"click\"", i)]
    assert re.search(r"jobId:job", run) and "safeShow(()=>OMTShow.settle(job," in run and "resubmit" in run
    assert "!spec.writer" in run, "writer-only steps (describe, story, meld instruction) make no picture: no mini"


def test_mini_sections_and_renderer_reads_only_the_model():
    js = _read("show.js")
    ren = _section(js, "mini renderer")
    for bad in ["fetch(", "/api/", "XMLHttpRequest", "omtJobs", ".req"]:
        assert bad not in ren, f"mini renderer touches {bad!r}"
    src = _section(js, "mini source")
    assert '"/api/jobs?preview=1"' in src
    adp = _section(js, "adapter")
    assert "function omtMini(" in adp
    for w in ["Queued", "Loading model", "Rendering", "Checks", "Done"]:
        assert w in adp, w


def test_mini_layout_constants():
    css = _read("show.css")
    flat = re.sub(r"\s+", "", _strip_css(css))
    assert "width:min(960px" in flat and "height:min(640px" in flat
    assert "grid-template-rows:52pxminmax(0,1fr)" in flat
    assert "grid-template-columns:96pxminmax(0,1fr)" in flat
    # no reference: no reference column
    assert any(".shm-noref" in s.replace(" ", "") and "grid-template-columns:minmax(0,1fr)" in b.replace(" ", "")
               for s, b, _ in _blocks(css))
    # a phone: full screen
    phone = [b.replace(" ", "") for s, b, ms in _blocks(css)
             if ".shm-panel" in s and any(re.search(r"max-width:\s*600px", m) for m in ms)]
    assert any("width:100%" in b and "height:100%" in b for b in phone)
    assert "infinite" not in _strip_css(css)


def test_mini_is_not_blocking_and_does_not_hide_the_page():
    js = _read("show.js")
    ren = _section(js, "mini renderer")
    assert 'aria-modal="false"' in ren
    assert "hidePage(" not in ren and "show()" not in ren, "the mini panel never hides the page (film mode does)"
    # clicking the dimmed page or Minimise sends it to the activity pill
    assert re.search(r"shm-dim[^;]*pointerdown|pointerdown[^;]*shm-dim", ren) or "closest(\".shm-dim\")" in ren
    assert 'data-m="min"' in ren


def test_one_panel_at_a_time_and_the_pill():
    js = _read("show.js")
    src = _section(js, "mini source")
    op = _fn(js, "miniOpen")
    assert "mPark(" in op, "a new generation parks the shown one on the pill"
    assert "canMiniBuild(" in op, "the build-up plays only when the panel was closed"
    assert "reopenMini" in js
    act = _read("activity.js")
    i = act.index('pill.addEventListener("click"')
    click = act[i:act.index("dr.hidden?openDrawer()", i) + 30]
    assert "OMTShow.reopenMini(" in click
    assert click.index("OMTShow.reopenMini(") < click.index("openDrawer()")
    # a film opening parks the mini; a mini opening minimises the film
    assert "mPark(" in js[js.index("window.OMTShow={"):]


def test_again_server_first_then_the_page():
    js = _read("show.js")
    src = _section(js, "mini source")
    assert '"/api/jobs/"+enc(' in src and '"/again?job="' in src
    ag = _fn(js, "miniAgain")
    assert '/again?job="+enc(nid)' in ag.replace(" ", "")
    assert "409" in ag and "404" in ag and "resubmit" in ag
    assert "repeatable" in ag


def test_mini_buildup_reuses_the_film_timings_and_reduced_motion():
    js = _read("show.js")
    ren = _section(js, "mini renderer")
    for k in ("BT.gather", "rise(", "BT.fly", "BT.stagger", "BT.panels"):
        assert k in ren, k
    gate = _fn(js, "canMiniBuild")
    assert "RM()" in gate and "DBG.reduce" in gate and "onScreen(" in gate and "visibilityState" in gate


def test_mini_unlocked_tools_are_gated():
    js = _read("show.js")
    blocks = re.findall(r"/\* unlocked-only \*/(.*?)/\* end unlocked-only \*/", js, re.S)
    # the mini panel's "What was sent" lives in the same gated block as the film's (one place to audit)
    assert any("function miniTools(" in b for b in blocks)
    assert "function miniTools(" not in re.sub(r"/\* unlocked-only \*/.*?/\* end unlocked-only \*/", "", js, flags=re.S)


def test_maker_viewer_waits_for_the_mini():
    lib = _read("library.js")
    i = lib.index("const showFiles=")
    sf = lib[i:lib.index("\n", lib.index("openViewer(list,0", i))]
    assert "OMTShow.miniShowing" in sf


def test_index_versions_bumped():
    html = _read("index.html")
    v = lambda f: int(re.search(re.escape(f) + r"\?v=(\d+)", html).group(1))
    assert v("show.js") >= 14 and v("show.css") >= 9 and v("app.js") >= 11 and v("library.js") >= 5 and v("activity.js") >= 11


# ---- Again by job id with the page's own job id (so the mini panel can follow the new job from its first step) ----
def test_client_job_id():
    assert again.client_job("ima-123456789", set()) == "ima-123456789"
    assert again.client_job("mkrec-abc1.2", set()) == "mkrec-abc1.2"
    assert again.client_job("ima-1", {"ima-1"}) is None          # never reuse a job id that exists
    for bad in (None, "", 5, "a b", "../x", "x" * 65, "-lead"):
        assert again.client_job(bad, set()) is None, bad


def test_again_route_takes_the_client_job():
    src = (ROOT / "backend" / "app.py").read_text(encoding="utf-8")
    i = src.index("def jobs_again(")
    body = src[i:src.index("\n_jobs_load()", i)]
    assert "again.client_job(" in body
    assert re.search(r"body\[\"job\"\]\s*=\s*cj", body)
    assert "job: str|None = None" in body[:body.index(")")], "the page's id arrives as ?job="


# ---- fix round 1 ----------------------------------------------------------------------------------------------------
def test_pill_falls_back_to_the_drawer():
    """with nothing running the pill reopens a mini only for the job its flash names, or for a panel still going / whose
    end was never on screen; "Can't reach the server" and other flashes open the drawer as before"""
    act = _read("activity.js")
    ids = act[act.index("const miniIds=()=>"):act.index('pill.addEventListener("click"')]
    assert "if(fails>=3||!last)return null;" in ids
    assert "flash?(flash.ids||[])" in ids
    assert re.search(r"setFlash\(\{err:true,ids:\[err\.id\]", act)
    assert re.search(r"setFlash\(\{n,ids:\[", act)
    i = act.index('pill.addEventListener("click"')
    click = act[i:act.index("dr.hidden?openDrawer()", i)]
    assert "mi&&(mi.length||!flash)&&" in click and "OMTShow.reopenMini(mi)" in click
    ro = _fn(_read("show.js"), "reopenMini")
    assert "m.active||!x.seenEnd" in ro, "no ids: only a panel still going or never seen ending"
    assert "pageJobs()" in ro, "statuses are read fresh (the page's own poller), not from a parked panel's last poll"
    assert "MS.jobs=pageJobs();" in _fn(_read("show.js"), "mShowCur")
    assert "s.seenEnd=true" in _fn(_read("show.js"), "mPush")


def test_lost_job_is_said_and_closes():
    js = _read("show.js")
    assert re.search(r"LOST_MS=20000", js)
    assert 'LOST_TEXT="Lost track of this job. See the Running tab."' in js
    assert "mLost(s);" in _fn(js, "mPoll")
    lost = _fn(js, "mLost")
    assert "s.seen[id]" in lost and "Math.max(s.firstOk,s.added[id]||0)" in lost and "lost:true" in lost
    assert "it turned up after all" in lost
    push = _fn(js, "mPush")
    assert "s.lost){ui.note=LOST_TEXT" in push and "ui.canAgain=false" in push
    # a failed (ended) panel offers Close
    assert '`<button type="button" class="sh-btn sh-sm sh-ghost" data-m="close">Close</button>`' in js


def test_failures_other_than_a_dropped_connection_end_the_panel():
    app = _read("app.js")
    for f in ("genImage", "genVideo"):
        body = _fn(app, f)
        assert 'if(mini&&!(e instanceof TypeError))safeShow(()=>OMTShow.settle(jid,{ok:false' in body, f
    lib = _read("library.js")
    assert "lost=e instanceof TypeError;" in lib
    # a job record that still says running wins over a failed answer to the page
    po = _fn(_read("show.js"), "picOf")
    assert po.index('j.status==="running"') < po.index("set.ok===false")
    # the server may answer with another id (the page's was taken): the panel follows it
    assert "r.job!==jid&&s.jobs.includes(jid)" in _fn(_read("show.js"), "settle")


def test_show_errors_never_block_a_render():
    for name in ("app.js", "library.js"):
        js = _read(name)
        for m in OPEN_MINI.finditer(js):
            assert js[max(0, m.start() - 12):m.start()].rstrip().endswith("try{"), f"{name}: unguarded {js[m.start():m.start()+50]!r}"


def test_film_open_parks_the_mini_only_after_its_early_returns():
    js = _read("show.js")
    i = js.index("window.OMTShow={")
    body = js[js.index("open(opts)", i):js.index("minimise()", i)]
    assert body.index("return false;", body.index("opts.follow")) < body.index("mPark(MS.cur)")
    assert body.index("if(!id)return false;") < body.index("mPark(MS.cur)")


def test_again_route_refuses_a_taken_id():
    src = (ROOT / "backend" / "app.py").read_text(encoding="utf-8")
    i = src.index("def jobs_again(")
    body = src[i:src.index("\n_jobs_load()", i)]
    assert 'if not cj: return JSONResponse({"ok": False, "error": "that job id can\'t be used"}, status_code=409)' in body


def test_no_bare_show_calls_outside_the_guard():
    """A throw in the show must never turn a good render into an error: every settle / endBatch goes through safeShow."""
    for name in ("app.js", "library.js"):
        js = _read(name)
        if name == "app.js": assert "const safeShow=" in js   # one helper; library.js (loaded after) uses the same global
        else: assert "safeShow=" not in js and "function safeShow" not in js
        stripped = re.sub(r"(const|function)\s+safeShow[^\n]*\n?", "", js, count=1)
        bare = re.findall(r"(?<!safeShow\(\(\)=>)OMTShow\.(?:settle|endBatch)\(", stripped)
        assert not bare, f"{name}: bare OMTShow.settle/endBatch call(s): {len(bare)}"
    app = _read("app.js")
    assert app.count("safeShow(()=>OMTShow.endBatch(bk))") == 3
