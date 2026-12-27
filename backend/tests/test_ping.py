"""One line to the phone when a film or a clip is done and nobody is looking at OMT: what it says, when it stays quiet, and that
it never carries a word of a prompt, a title or a file name."""
import http.server, json, threading, time, urllib.error
import pytest
from backend import ping
from backend.tests import fake_app


@pytest.fixture
def box(tmp_path):
    """A pinger whose clock and timers are moved by hand."""
    (tmp_path / "ping_url").write_text("https://ntfy.sh/made-up\n")
    class B: now = 1000.0; busy = False; takes = True
    b = B(); b.sent, b.said, b.due, b.folder = [], [], [], tmp_path
    b.p = ping.Pinger(str(tmp_path), send=lambda url, text, **k: b.sent.append((url, text)) or b.takes, say=lambda text, level: b.said.append((text, level)), busy=lambda: b.busy,
                      later=lambda s, f: b.due.append((b.now + s, f)))
    def go(secs):
        b.now += secs
        for d in [d for d in b.due if d[0] <= b.now]: b.due.remove(d); d[1]()
    b.go = go; b.lines = lambda: [t for _, t in b.sent]
    return b


# ---- when ----
def test_who_left_the_page_hears_of_it(box):
    box.p.looked(0); box.now += 300; box.p.finished("film", True, 1860, beats=6); assert not box.sent      # a page may still ask in a moment
    box.go(20); assert box.sent == [("https://ntfy.sh/made-up", "Your film is done: 6 beats in 31 minutes.")]
    box.go(9999); assert len(box.sent) == 1


def test_who_left_a_second_before_the_end_hears_of_it_too(box):
    box.p.looked(0); box.now += 1; box.p.finished("clip", True, 200); box.go(20); assert box.lines() == ["Your clip is done, after 3 minutes."]


def test_who_is_on_the_page_sees_it_there(box):
    box.p.looked(5); box.p.finished("film", True, 1860, beats=6); box.now += 3; box.p.looked(8); box.go(20); box.go(9999); assert not box.sent


def test_a_page_left_open_on_another_screen_is_nobody(box):
    box.p.finished("film", True, 1860, beats=6); box.now += 3; box.p.looked(700); box.go(20); assert len(box.sent) == 1


def test_clips_in_a_row_are_told_in_one_line(box):
    box.busy = True
    for ok in (True, True): box.p.finished("clip", ok, 200); box.go(20)
    assert not box.sent
    box.busy = False; box.p.finished("clip", False, 4); box.go(20); assert box.lines() == ["2 clips are done, 1 stopped with an error."]


def test_the_last_of_them_was_cancelled(box):
    box.busy = True; box.p.finished("clip", True, 200); box.go(20); box.busy = False; box.p.check(); box.go(20)
    assert box.lines() == ["Your clip is done, after 3 minutes."]
    box.p.check(); box.go(20); assert len(box.sent) == 1                                                    # nothing left to tell


def test_what_was_seen_on_the_page_is_not_told_again(box):
    box.busy = True; box.p.finished("clip", True, 200); box.go(20); box.p.looked(3); box.now += 600; box.busy = False
    box.p.finished("clip", True, 200); box.go(20); assert box.lines() == ["Your clip is done, after 3 minutes."]      # the first one was looked at in between


def test_a_film_does_not_wait_for_the_clips_behind_it(box):
    box.busy = True; box.p.finished("clip", True, 200); box.go(20); box.p.finished("film", True, 600, beats=2); box.go(20)
    assert box.lines() == ["Your film is done: 2 beats in 10 minutes. Your clip is done, after 3 minutes."]


def test_switched_off_or_without_an_address_nothing_goes_out(box):
    assert box.p.state() == {"on": True, "set": True, "to": "ntfy"}
    box.p.switch(False); box.p.finished("clip", True, 200); box.go(20); assert not box.sent and ping.Pinger(str(box.folder)).state()["on"] is False      # it is kept
    box.p.switch(True); box.go(9999); assert not box.sent                                                   # and nothing from the time it was off
    (box.folder / "ping_url").unlink(); box.p.finished("clip", True, 200); box.go(20); assert not box.sent and box.p.state() == {"on": True, "set": False, "to": ""}
    for bad in ("", "\n", "not an address", "file:///etc/passwd"): (box.folder / "ping_url").write_text(bad); assert box.p.state()["set"] is False


def test_a_ping_that_did_not_get_out_is_in_the_log(box):
    box.p.finished("clip", True, 200); box.go(20); box.takes = False; box.p.finished("clip", True, 200); box.go(20)
    assert box.said == [("Told your phone: Your clip is done, after 3 minutes.", "info"), ("A ping to your phone did not get out: check the address, or the line.", "warn")]


# ---- what ----
@pytest.mark.parametrize("done,says", [
    ([("stills", True, 40, 6, 0)], "The stills of your film are done: 6 beats in 40 seconds."),
    ([("clips", True, 3000, 6, 0)], "The clips of your film are done: 6 beats in 50 minutes."),
    ([("film", True, 4200, 1, 0)], "Your film is done: 1 beat in 1 h 10 min."),
    ([("looks", True, 240, 3, 0)], "The looks for your film are done, after 4 minutes."),
    ([("beat", True, 240, 6, 0)], "The beat you changed is done, after 4 minutes."),
    ([("film", False, 900, 6, 2)], "Your film is not finished: 2 of 6 beats failed."),
    ([("clips", False, 900, 1, 1)], "The clips of your film are not finished: 1 of 1 beat failed."),
    ([("film", False, 900, 6, 0)], "Your film stopped with an error."),
    ([("clip", False, 9, 0, 0)], "Your clip stopped with an error."),
    ([("clip", False, 9, 0, 0)] * 2, "2 clips stopped with an error."),
    ([("clip", True, 9, 0, 0)] * 3, "3 clips are done."),
    ([("clip", True, 9, 0, 0), ("clip", False, 9, 0, 0)], "1 clip is done, 1 stopped with an error."),
    ([("no film", True, 240, 3, 0)], "The looks for your film are done, but the film did not start. OMT says why."),
    ([("film", True, 3580, 2, 0)], "Your film is done: 2 beats in 1 h."),
])
def test_what_it_says(done, says):
    assert ping.line([dict(kind=k, ok=ok, secs=s, beats=b, failed=f) for k, ok, s, b, f in done]) == says


def test_ntfy_and_discord():
    r = ping.request("https://ntfy.sh/abc", "Done."); assert (r.full_url, r.data, r.get_header("Title")) == ("https://ntfy.sh/abc", b"Done.", "OMT")
    r = ping.request("https://discord.com/api/webhooks/1/x", "Done."); assert json.loads(r.data) == {"content": "**OMT**: Done."} and r.get_header("Content-type") == "application/json"


def test_it_tries_three_times_and_never_raises():
    class Fine:
        def __enter__(s): return s
        def __exit__(s, *a): return False
    def after(n):
        left = [n]
        def opener(req, timeout):
            left[0] -= 1
            if left[0] >= 0: raise urllib.error.URLError("no line")
            return Fine()
        return opener
    waits = []; go = lambda n, url="https://ntfy.sh/a": ping.send(url, "x", opener=after(n), sleep=waits.append)
    assert go(0) is True and go(2) is True and go(3) is False and waits and go(0, "nonsense") is False


def _run(**k): return {**dict(kind="film", only="all", make_movie=True, beats=[{}] * 6, failed=[], started=100.0, finished=1960.0), **k}


@pytest.mark.parametrize("run,is_", [
    (_run(), ("film", True, 1860, 6, 0)),
    (_run(only="images", make_movie=False), ("stills", True, 1860, 6, 0)),
    (_run(only="videos", make_movie=False), ("clips", True, 1860, 6, 0)),
    (_run(failed=[1, 4]), ("film", False, 1860, 6, 2)),
    (_run(kind="adjust"), ("beat", True, 1860, 6, 0)),
    (_run(kind="lock", make_movie=None), ("looks", True, 1860, 6, 0)),
    (_run(kind="lock", then={"beats": []}, then_run="f2"), None),                                           # its film follows by itself, and tells
    (_run(kind="lock", then={"beats": []}, then_skipped="the beats were changed"), ("no film", True, 1860, 6, 0)),
])
def test_which_run_is_told_as_what(run, is_):
    ok = not run["failed"]; assert ping.of_run(run, ok, 90.0) == (is_ and dict(zip(("kind", "ok", "secs", "beats", "failed"), is_)))
    if is_: assert ping.of_run(run, ok, 1900.0)["secs"] == 60                                               # tried again later: only this time counts


# ---- in the app ----
@pytest.fixture(scope="module")
def omt(tmp_path_factory):
    got = []
    class Phone(http.server.BaseHTTPRequestHandler):
        def do_POST(s): got.append((s.headers.get("Title"), s.rfile.read(int(s.headers["Content-Length"])).decode())); s.send_response(200); s.end_headers()
        def log_message(s, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Phone); threading.Thread(target=srv.serve_forever, daemon=True).start()
    with fake_app.running(tmp_path_factory.mktemp("omt") / "app", FAKE_PING=.5) as c:
        (c.folder / "data" / "ping_url").write_text(f"http://127.0.0.1:{srv.server_port}/made-up-topic"); c.got = got; yield c
    srv.shutdown()


def _film(omt, **k):
    beats = [{"title": f"Harbour {n}", "prompt": f"a quiet harbour with a blue boat, view {n}", "motion": "", "seconds": 3} for n in (1, 2, 3)]
    s, r = omt.post("/api/film/run", {**dict(beats=beats, title="The blue boat", only="images", route={"image": {"model_id": "zimage-turbo", "steps": 3}, "video": {"width": 128, "height": 64}}), **k})
    assert s == 200 and r["ok"], r; return r["run"]["id"]


def test_a_film_that_is_done_reaches_the_phone_without_its_words(omt):
    omt.got.clear(); rid = _film(omt); omt.wait(lambda: omt.got, 20); time.sleep(.8)
    assert len(omt.got) == 1 and omt.got[0][0] == "OMT" and omt.got[0][1].startswith("The stills of your film are done: 3 beats in ")
    assert omt.get(f"/api/film/runs/{rid}")[1]["run"]["status"] == "done" and not any(w in omt.got[0][1].lower() for w in ("harbour", "boat", "blue", ".png", rid))


def test_a_page_that_is_being_used_keeps_the_phone_quiet(omt):
    omt.got.clear(); rid = _film(omt); done = None
    while done is None or time.time() < done + 1.5:
        d = omt.get("/api/jobs?preview=0&idle=2")[1]
        if done is None and not any(j["id"] == "film-" + rid for j in d["running"]): done = time.time()
        time.sleep(.05)
    assert not omt.got
    rid = _film(omt); omt.wait(lambda: not omt.get("/api/jobs?preview=0&idle=900")[1]["running"], 20); omt.get("/api/jobs?preview=0&idle=900")
    omt.wait(lambda: omt.got, 5)                                                                            # open, but not touched for a quarter of an hour


def test_a_cancelled_film_says_nothing(omt):
    omt.got.clear(); rid, behind = _film(omt), _film(omt); omt.wait(lambda: (omt.job("film-" + rid) or {}).get("step"))
    for r in (behind, rid): assert omt.post(f"/api/film/runs/{r}/cancel")[1]["ok"]                           # one that still waits in line, and the one being made
    assert [omt.done("film-" + r)["status"] for r in (behind, rid)] == ["cancelled"] * 2; time.sleep(1); assert not omt.got


def test_a_picture_says_nothing_and_a_clip_that_failed_does(omt):
    omt.got.clear(); f = omt.image(job="pic-1")[1]["file"]; time.sleep(.8); assert not omt.got
    s, r = omt.post("/api/video", {"repo_id": "x/y", "model_id": "ltx25-distilled", "prompt": "the blue boat leaves", "image": "/out/" + f, "job": "clip-1", "num_frames": 9, "width": 64, "height": 64, "steps": 1})
    assert r["ok"] is False and omt.done("clip-1")["status"] == "error"; omt.wait(lambda: omt.got, 5); assert omt.got == [("OMT", "Your clip stopped with an error.")]


def test_the_switch_the_test_ping_and_the_address_that_stays_here(omt):
    assert omt.get("/api/jobs")[1]["ping"] == {"on": True, "set": True, "to": "your address"}
    omt.got.clear(); assert omt.post("/api/ping", {"test": True})[1]["ok"] and omt.got == [("OMT", "This is a test. Your films and clips will be told here.")]
    omt.got.clear(); assert omt.post("/api/ping", {"on": False})[1]["on"] is False; _film(omt); omt.wait(lambda: not omt.get("/api/jobs?preview=0")[1]["running"], 20); time.sleep(1); assert not omt.got
    assert omt.post("/api/ping", {"on": True})[1] == {"ok": True, "on": True, "set": True, "to": "your address"}
    for p in ("/api/jobs", "/api/events?since=0", "/api/models"): assert "made-up-topic" not in omt.raw(p)[1].decode(), p
    keep = omt.folder / "data" / "ping_url"; url = keep.read_text(); keep.unlink()
    assert omt.get("/api/jobs")[1]["ping"]["set"] is False and omt.post("/api/ping", {"test": True})[1]["ok"] is False; keep.write_text(url)
