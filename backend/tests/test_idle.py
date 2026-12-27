"""Since when nobody uses OMT. The box is turned off on this clock, so both mistakes cost: somebody who is there loses the box, and
a page left open somewhere keeps it on for nothing."""
import ast, json, re, shutil, subprocess, threading, time, types
from pathlib import Path
import pytest
from backend import idle
from backend.tests import fake_app

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def c():
    class T: now = 10_000.0
    t = T(); t.last = [9_000.0]; t.clock = idle.Clock(t.last, now=lambda: t.now); t.idle = lambda: t.now - t.last[0]; return t


def test_the_pages_say_when_they_were_touched(c):
    c.clock.used(300); assert c.idle() == 300                          # five minutes ago, on a page that is still open
    c.clock.used(4000); assert c.idle() == 300                         # another one, left alone for longer: changes nothing
    c.clock.used(-50); assert c.idle() == 0                            # a phone whose own clock was set back


# ---- the service on the box that turns it off ----
def test_it_says_that_it_is_there(c):
    start = c.now; assert c.clock.there(start)                         # OMT has only just started: give it a moment to call
    c.now += 119; assert c.clock.there(start); c.now += 2; assert not c.clock.there(start)
    c.clock.report(); assert c.clock.there(start) and c.idle() > 0; c.now += 121; assert not c.clock.there(start)


def test_work_that_omt_cannot_see_counts(c):
    c.clock.report("a terminal"); assert c.idle() == 0 and c.clock.outside == "a terminal"
    c.now += 30; c.clock.report(); assert c.idle() == 30 and c.clock.outside == ""
    c.clock.report("x" * 500); assert len(c.clock.outside) == 40


# ---- in the app ----
@pytest.fixture(scope="module")
def omt(tmp_path_factory):
    with fake_app.running(tmp_path_factory.mktemp("omt") / "app", FAKE_STEP=.2, FAKE_OLD=1) as c: yield c


def _state(omt, **k): s, r = omt.post("/api/autohib", {"watch": True, **k}); assert s == 200, r; return r


def _asks(omt, path, body=None, **k):
    """The same, asked by a page on another device: the web server in front of OMT hands its address on."""
    assert omt.raw(path, body, headers={"X-Forwarded-For": "9.9.9.9"}, **k)[0] == 200, path


def test_the_service_gets_the_clock_and_the_choice(omt):
    s = _state(omt); assert {k: s[k] for k in ("enabled", "minutes", "busy", "ready", "used", "keep_until")} == dict(enabled=True, minutes=30, busy=False, ready=True, used="", keep_until=0)
    assert s["has_key"] is True                                         # what the pages before this one call it (/old)
    assert 1700 < s["sleeps_in_s"] <= 1800 and omt.get("/api/jobs")[1]["autohib"].keys() == s.keys()


def test_what_a_page_asks_for_by_itself_is_nobody_and_a_touch_is_somebody(omt):
    """Also when it sends something: with a PIN entered, "What gets sent" on an open page asks again every minute, all night."""
    _asks(omt, "/api/jobs?idle=0"); time.sleep(2.2)
    for p, b in (("/", None), ("/old", None), ("/api/events?since=0", None), ("/api/timings", None), ("/api/library?limit=3", None), ("/api/prompt/final", {"prompt": "a red fox"}), ("/api/jobs?idle=900", None)): _asks(omt, p, b)
    assert _state(omt)["idle_s"] >= 2
    _asks(omt, "/api/jobs?preview=0&idle=0"); assert _state(omt)["idle_s"] == 0


def test_a_render_stops_the_clock(omt):
    assert omt.image(job="long", steps=8, background=True)[0] == 200
    omt.wait(lambda: (omt.job("long") or {}).get("step")); s = _state(omt); assert s["busy"] is True and s["sleeps_in_s"] is None
    omt.done("long"); s = _state(omt); assert s["busy"] is False and s["idle_s"] <= 1 and s["sleeps_in_s"] > 1700


def test_the_owner_decides(omt):
    kept = omt.folder / "out" / "sleep.json"
    assert omt.post("/api/autohib", {"enabled": False, "minutes": 45})[1]["sleeps_in_s"] is None and json.loads(kept.read_text()) == {"enabled": False, "minutes": 45, "keep_until": 0}
    assert omt.post("/api/autohib", {"enabled": True, "minutes": 1})[1]["minutes"] == 5                       # nobody wants it gone during a cup of tea
    s = omt.post("/api/autohib", {"keep_minutes": 60})[1]; assert 3590 < s["sleeps_in_s"] <= 3600 and s["keep_until"] > time.time() + 3590
    omt.post("/api/autohib", {"keep_minutes": 0, "minutes": 30})


def test_the_service_is_not_in_the_log_and_changes_nothing(omt):
    kept = omt.folder / "out" / "sleep.json"; was = kept.read_text(); kept.unlink(); n = len(omt.get("/api/events?since=0")[1]["events"])
    for _ in range(3): _state(omt, used="a terminal")
    assert len(omt.get("/api/events?since=0")[1]["events"]) == n and not kept.exists() and omt.get("/api/jobs")[1]["autohib"]["used"] == "a terminal"
    _state(omt); kept.write_text(was)


def test_what_an_older_version_saved_is_nobodys_choice(tmp_path):
    """There the switch was off and could not be turned on, and every call saved that."""
    (tmp_path / "autohib.json").write_text('{"enabled": false, "minutes": 30, "keep_until": 0.0}')
    with fake_app.running(tmp_path / "app", FAKE_OUT=tmp_path / "autohib.json") as c: assert (c.folder / "out" / "autohib.json").exists() and _state(c)["enabled"] is True


# ---- the pages at /old, which do not say when they are touched ----
def test_the_old_pages_get_a_script_that_says_it(omt):
    """In the page itself: they load nothing from the folder of the new ones."""
    say = (ROOT / "frontend" / "touch.js").read_text(encoding="utf-8"); s, html, _ = omt.raw("/old"); html = html.decode()
    assert s == 200 and html.count(say) == 1 and "</script></body>" in html and html.rstrip().endswith("</html>") and "</script" not in say and say not in omt.raw("/")[1].decode()


def test_that_script_speaks_up_once_a_minute_at_most():
    if not shutil.which("node"): pytest.skip("needs node")
    code = """let now=5,seen=[],on={};const performance={now:()=>now},document={visibilityState:"visible",addEventListener:(k,f,o)=>{on[k]=f;if(!o.passive||!o.capture)throw k;}},fetch=u=>{seen.push([now,u]);return Promise.reject(new Error("no line"));};
""" + (ROOT / "frontend" / "touch.js").read_text() + """
for(const [t,k] of [[2000,"keydown"],[59000,"pointerdown"],[61000,"input"],[62000,"wheel"],[200000,"visibilitychange"]]){now=t;on[k]({});}
document.visibilityState="hidden";now=900000;on.visibilitychange({});on.keydown({});setTimeout(()=>console.log(JSON.stringify([seen,Object.keys(on).sort()])),5);"""
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True); assert r.returncode == 0, r.stderr
    seen, on = json.loads(r.stdout); assert [t for t, _ in seen] == [5, 61000, 200000] and {u for _, u in seen} == {"/api/jobs?preview=0&idle=0"}
    assert on == ["input", "keydown", "pointerdown", "visibilitychange", "wheel"]


# ---- a job that never ends keeps the box on ----
@pytest.mark.parametrize("breaks, says", [("start", "the training did not start: FileNotFoundError: "), ("later", "lost track of the training: MemoryError: ")])
def test_a_training_run_that_breaks_is_closed(breaks, says):
    src = (ROOT / "backend" / "app.py").read_text(encoding="utf-8"); fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "_train_watch")
    closed, no = [], lambda *a, **k: None; card = threading.Lock(); train = {"running": False}; looks = []

    def state():
        looks.append(1)
        if breaks == "later" and len(looks) == 1: raise MemoryError("full")
        return {"run": "r", "step": 0, "total": 0, "checkpoints": []}
    ns = dict(_gpu=card, comfy_h3=types.SimpleNamespace(free=no), _evict=no, _writer_unload=no, AIT="/nowhere/at/all", V4_LOG="log", _sp=types.SimpleNamespace(run=lambda *a, **k: types.SimpleNamespace(returncode=0)), _TRAIN=train, _prog={}, _CANCEL=set(), time=time, os=__import__("os"),
              _train_state=state, _train_run=lambda: ("/x/the.log", "r"), _job_close=lambda *a: closed.append(a))
    exec(ast.get_source_segment(src, fn), ns); ns["_train_watch"]("j", breaks == "start")
    assert len(closed) == 1 and closed[0][:2] == ("j", False) and closed[0][2].startswith(says) and not card.locked() and train == {"running": False}
