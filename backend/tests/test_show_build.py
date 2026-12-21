"""Task 12: the build-up, its gating, and the show replacing the Production view — what Python can pin by reading files."""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[2] / "frontend"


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


def _open_body(js):
    i = js.index("window.OMTShow={")
    i = js.index("open(opts)", i)
    j = js.index("minimise()", i)
    return js[i:j]


def test_production_retired():
    html = _read("index.html")
    assert "production.js" not in html and "production.css" not in html
    # the files stay on disk (backed up), only the tags go
    assert (FRONT / "production.js").exists() and (FRONT / "production.css").exists()
    assert "OMTShow.open(" in _read("app.js")
    assert "OMTShow.open(" in _read("castlock.js")
    cl = _read("castlock.js")
    assert "window.openProduction" not in cl, "castlock.js still calls or defines the placeholder openProduction"
    # the old hook name now opens the show, straight to built
    js = _read("show.js")
    assert re.search(r'window\.openProduction\s*=\s*runId\s*=>\s*window\.OMTShow\.open\(\{mode:"film",runId\}\)', js)


def test_buildup_timings_from_the_mockup():
    bu = _section(_read("show.js"), "buildup")
    for k, v in {"gather": 560, "rise": 1000, "fly": 800, "stagger": 140, "panels": 650}.items():
        assert re.search(r"\b" + k + r":" + str(v) + r"\b", bu), k
    # the four phases, in order
    a, b, c, d = (bu.index(s) for s in ("await gather(", "await rise(", "slot?fly(c,to)", '"sh-b-panels"'))
    assert a < b < c < d
    # the cast flies as a FLIP clone
    assert "sh-flyer" in bu and "translate(${dx}px,${dy}px) scale(${k})" in bu


def test_reduced_motion_goes_straight_to_built():
    js = _read("show.js")
    gate = _fn(js, "canBuild")
    assert "RM()" in gate and "DBG.reduce" in gate          # prefers-reduced-motion, plus the _reduce debug switch
    assert "!V.open" in gate                                # reopen / already showing: built at once
    assert "visibilityState" in gate and "onScreen(from)" in gate
    assert re.search(r"set _reduce\(", js) and re.search(r"set _speed\(", js)


def test_from_gates_the_buildup():
    js = _read("show.js")
    body = _open_body(js)
    assert re.search(r"if\(opts\.from\)startBuild\(opts\)", body)
    # the run is polled whatever the build-up does: it never waits for it
    assert "poll()" in body and "await" not in body
    assert "buildUp(" in _fn(js, "startBuild") and "canBuild(opts.from)" in _fn(js, "startBuild")
    # Generate on the film page passes `from`; the reopen button and the pill do not
    app = _read("app.js")
    assert re.search(r'OMTShow\.open\(\{mode:"film",runId:r\.run\.id,\.\.\.showFrom\(\)\}\)', app)
    assert re.search(r'\$\("#fm_run_pv"\)\.onclick=\(\)=>\{if\(window\.OMTShow\)OMTShow\.open\(\{mode:"film",runId:id\}\);\}', app)
    assert re.search(r'from:\$\("#view-film"\)', app)
    act = _read("activity.js")
    pill = next(l for l in act.splitlines() if "window.openProduction(" in l and "pill.addEventListener" not in l and "fr" in l)
    assert "window.openProduction(fr);" in pill and "from" not in pill.split("window.openProduction(")[1].split(")")[0]
    # lock-then-film passes `from` only for the chained (pro) lock; the chained film's follow never pops a minimised show
    cl = _read("castlock.js")
    assert re.search(r"openShow\(run\.id,pro&&then&&", cl)
    assert "if(opts.follow&&!(V.open&&(SRC.id===id||(opts.lockRun!=null&&SRC.id===String(opts.lockRun)))))return false;" in body
    assert re.search(r"openShow\(lk\.thenRun,\{follow:true,lockRun:lk\.id\}\)", cl)


def test_click_and_esc_jump_to_built_minimise_still_works():
    js = _read("show.js")
    hook = _fn(js, "hookBuild")
    assert '"Escape"' in hook and "finish()" in hook
    assert 'addEventListener("click"' in hook and '[data-sh="min"],[data-sh="cancel"]' in hook
    # Minimise during the build-up stops it and restores the page
    m = re.search(r"minimise\(\)\{(.*?)\},", js, re.S)
    assert m and "stopBuild()" in m.group(1)
    assert "stopBuild()" in _fn(js, "hide")
    stop = _fn(js, "stopBuild")
    assert ".cancel()" in stop and "flyers" in stop and "clearTimeout" in stop


def test_page_hidden_only_after_the_gather():
    js = _read("show.js")
    assert "if(!V.keepPage)hidePage();" in _fn(js, "show")
    assert "V.keepPage=true;show();V.keepPage=false;" in _fn(js, "startBuild")
    bu = _fn(js, "buildSteps")
    assert bu.index("await gather(") < bu.index("hidePage()")
    assert "hidePage()" in _fn(js, "finish")


def test_buildup_css():
    css = re.sub(r"/\*.*?\*/", "", _read("show.css"), flags=re.S)
    assert ".show.sh-film.sh-bu>.sh-bar" in css and "visibility:hidden" in css
    assert ".show.sh-film.sh-bu.sh-b-panels>.sh-pv" in css
    assert ".show.sh-film>.sh-flyer" in css and ".show.sh-film>.sh-veil" in css
    assert "infinite" not in css


def test_index_versions_bumped():
    html = _read("index.html")
    assert re.search(r"show\.js\?v=(\d+)", html) and int(re.search(r"show\.js\?v=(\d+)", html).group(1)) >= 11
    assert int(re.search(r"show\.css\?v=(\d+)", html).group(1)) >= 8


# ---- fix round 1 ----------------------------------------------------------------------------------------------------
def test_make_movie_during_a_running_lock_opens_the_show():
    cl = _read("castlock.js")
    i = cl.index("async function makeMovie(")
    j = cl.index("openModal();analyse(", i)
    branch = cl[cl.index("/then", i):j]
    ok = branch.index("if(!r.data.ok)")
    op = branch.index("openShow(lk.id,f2&&f2.showFrom?f2.showFrom():{})")
    assert ok < op < branch.index("return say(")


def test_buildup_throw_jumps_to_built():
    js = _read("show.js")
    assert re.search(r"async function buildUp\(from,castEls\)\{try\{await buildSteps\(from,castEls\);\}catch\(e\)\{finish\(\);\}\}", js)


def test_no_stale_production_view_comments():
    assert "(production.js)" not in _read("show.js") and "(production.js)" not in _read("app.js")
