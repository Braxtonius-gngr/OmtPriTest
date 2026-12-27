"""Since when nobody uses OMT. The box is turned off on this clock, so both mistakes cost: somebody who is there loses the box, and
a page left open somewhere keeps it on for nothing."""
import json, time
import pytest
from backend import idle
from backend.tests import fake_app

ME, TABLET = "9.9.9.9", "8.8.8.8"


@pytest.fixture
def c():
    class T: now = 10_000.0
    t = T(); t.last = [9_000.0]; t.clock = idle.Clock(t.last, now=lambda: t.now); t.idle = lambda: t.now - t.last[0]
    def ask(host, method, path): t.clock.request(host, method, path); return t.idle() == 0
    t.ask = ask; return t


# ---- who is somebody ----
def test_a_page_left_open_is_nobody(c):
    by_itself = [("GET", "/api/jobs"), ("GET", "/api/events"), ("GET", "/api/stacks"), ("GET", "/out/clip.mp4"), ("GET", "/api/box/status"), ("HEAD", "/out/clip.mp4")]
    for m, p in by_itself: c.ask(TABLET, m, p)
    c.now += 1500
    assert not any(c.ask(TABLET, m, p) for m, p in by_itself) and c.idle() == 1500


@pytest.mark.parametrize("method,path", [("POST", "/api/image"), ("POST", "/api/marks"), ("DELETE", "/api/x"), ("GET", "/"), ("GET", "/old"), ("GET", "/api/thumb/new.png")])
def test_somebody_is_there(c, method, path):
    for p in ("/", "/old", "/api/jobs"): c.ask(ME, "GET", p)
    c.now += 1500; assert c.ask(ME, method, path)


def test_the_same_thing_asked_for_from_another_device_is_somebody(c):
    c.ask(ME, "GET", "/api/thumb/a.png"); c.now += 60; assert c.ask(TABLET, "GET", "/api/thumb/a.png")


def test_what_the_box_asks_itself_is_nobody(c):
    c.now += 60; assert not any(c.ask(h, m, p) for h in ("127.0.0.1", "::1") for m, p in (("POST", "/api/autohib"), ("GET", "/"), ("POST", "/api/image")))


def test_the_pages_say_when_they_were_touched(c):
    c.clock.used(300); assert c.idle() == 300                          # five minutes ago, on a page that is still open
    c.clock.used(4000); assert c.idle() == 300                         # another one, left alone for longer: changes nothing
    c.clock.used(-50); assert c.idle() == 0                            # a phone whose own clock was set back


def test_it_does_not_grow_for_ever(c):
    for n in range(45_000): c.ask(ME, "GET", f"/api/thumb/{n}.png")
    assert len(c.clock.asked) <= 20_001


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
    with fake_app.running(tmp_path_factory.mktemp("omt") / "app", FAKE_STEP=.2) as c: yield c


def _state(omt, **k): s, r = omt.post("/api/autohib", {"watch": True, **k}); assert s == 200, r; return r


def _as(omt, host, path, body=None):
    """The same, asked by a page on that device: the web server in front of OMT hands its address on."""
    assert omt.raw(path, body, headers={"X-Forwarded-For": host})[0] == 200


def test_the_service_gets_the_clock_and_the_choice(omt):
    s = _state(omt); assert {k: s[k] for k in ("enabled", "minutes", "busy", "ready", "used", "keep_until")} == dict(enabled=True, minutes=30, busy=False, ready=True, used="", keep_until=0)
    assert s["has_key"] is True                                         # what the pages before this one call it (/old)
    assert 1700 < s["sleeps_in_s"] <= 1800 and omt.get("/api/jobs")[1]["autohib"].keys() == s.keys()


def test_an_open_page_does_not_keep_the_box_awake_and_a_tap_does(omt):
    _as(omt, TABLET, "/"); _as(omt, TABLET, "/api/jobs?idle=0"); _as(omt, TABLET, "/api/events?since=0"); time.sleep(2.2)
    for n in range(3): _as(omt, TABLET, f"/api/jobs?idle={n + 2}"); _as(omt, TABLET, f"/api/events?since={n}")
    assert _state(omt)["idle_s"] >= 2
    _as(omt, ME, "/api/jobs?preview=0&idle=0"); assert _state(omt)["idle_s"] == 0
    time.sleep(1.6); assert _state(omt)["idle_s"] >= 1; _as(omt, ME, "/api/ping", {"on": True}); assert _state(omt)["idle_s"] == 0


def test_a_render_stops_the_clock(omt):
    assert omt.image(job="long", steps=8, background=True)[0] == 200
    omt.wait(lambda: (omt.job("long") or {}).get("step")); s = _state(omt); assert s["busy"] is True and s["sleeps_in_s"] is None
    omt.done("long"); s = _state(omt); assert s["busy"] is False and s["idle_s"] <= 1 and s["sleeps_in_s"] > 1700


def test_the_owner_decides(omt):
    kept = omt.folder / "out" / "autohib.json"
    assert omt.post("/api/autohib", {"enabled": False, "minutes": 45})[1]["sleeps_in_s"] is None and json.loads(kept.read_text()) == {"enabled": False, "minutes": 45, "keep_until": 0}
    assert omt.post("/api/autohib", {"enabled": True, "minutes": 1})[1]["minutes"] == 5                       # nobody wants it gone during a cup of tea
    s = omt.post("/api/autohib", {"keep_minutes": 60})[1]; assert 3590 < s["sleeps_in_s"] <= 3600 and s["keep_until"] > time.time() + 3590
    omt.post("/api/autohib", {"keep_minutes": 0, "minutes": 30})


def test_the_service_is_not_in_the_log_and_changes_nothing(omt):
    kept = omt.folder / "out" / "autohib.json"; was = kept.read_text(); kept.unlink(); n = len(omt.get("/api/events?since=0")[1]["events"])
    for _ in range(3): _state(omt, used="a terminal")
    assert len(omt.get("/api/events?since=0")[1]["events"]) == n and not kept.exists() and omt.get("/api/jobs")[1]["autohib"]["used"] == "a terminal"
    _state(omt); kept.write_text(was)
