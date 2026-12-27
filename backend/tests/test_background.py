"""Renders that carry on without the page, and a line for the card that a cancelled job leaves at once (the whole app runs here)."""
import time
import pytest
from backend.tests import fake_app


@pytest.fixture(scope="module")
def omt(tmp_path_factory):
    with fake_app.running(tmp_path_factory.mktemp("omt") / "app") as c: yield c


def _busy(omt, jid, steps=40):
    """A render that holds the card for about two seconds, started from another thread."""
    import threading
    th = threading.Thread(target=lambda: omt.image(job=jid, steps=steps), daemon=True); th.start()
    omt.wait(lambda: (omt.job(jid) or {}).get("phase") == "denoising"); return th


def test_cancel_while_waiting(omt):
    import threading
    th = _busy(omt, "hold-1"); got = {}
    w = threading.Thread(target=lambda: got.update(r=omt.image(job="wait-1")), daemon=True); w.start()
    omt.wait(lambda: (omt.job("wait-1") or {}).get("status") == "running")
    t0 = time.time(); assert omt.post("/api/jobs/wait-1/cancel")[1]["ok"]
    assert omt.done("wait-1", 2)["status"] == "cancelled" and time.time() - t0 < 1.5
    w.join(2); status, body = got["r"]
    assert status == 500 and body["ok"] is False and "cancelled by you before it started" in body["error"] and body["job"] == "wait-1"
    assert omt.job("hold-1")["status"] == "running"      # the render on the card never noticed
    th.join(10); assert omt.job("hold-1")["status"] == "done"


def test_background_answers_before_the_render_ends(omt):
    t0 = time.time(); status, r = omt.image(job="bg-1", steps=20, background=True)
    assert status == 200 and r == {"ok": True, "job": "bg-1", "background": True} and time.time() - t0 < .8
    assert omt.job("bg-1")["status"] == "running"
    j = omt.done("bg-1"); assert j["status"] == "done" and (omt.out / j["file"]).is_file()
    assert omt.get("/api/library?limit=1")[1]["items"][0]["file"] == j["file"]      # filed like any other render


def test_a_batch_sent_at_once_comes_out_in_order(omt):
    ids = [f"batch-{n}" for n in range(4)]
    for n, i in enumerate(ids): assert omt.image(job=i, seed=100 + n, background=True)[1]["background"]
    done = [omt.done(i) for i in ids]
    assert [j["status"] for j in done] == ["done"] * 4 and [j["finished"] for j in done] == sorted(j["finished"] for j in done)
    assert len({j["file"] for j in done}) == 4      # started within a second of each other, still four files


def test_background_refusal_answers_directly(omt):
    status, r = omt.image(prompt="a 12 year old", background=True)
    assert status == 400 and r["ok"] is False and "underage" in r["error"]


def test_background_failure_is_on_the_job(omt):
    r = omt.image(job="bg-broken", prompt="break the card", background=True)[1]; assert r["background"]
    j = omt.done("bg-broken"); assert j["status"] == "error" and "the pretend card broke" in j["error"]


def test_without_background_nothing_changes(omt):
    status, r = omt.image(job="plain-1")
    assert status == 200 and set(r) == {"ok", "image", "file", "seed", "job"} and r["image"].startswith("data:image/png;base64,") and r["seed"] == 5


def test_again_in_background(omt):
    omt.image(job="first-1")
    status, r = omt.post("/api/jobs/first-1/again?job=second-1&background=1")
    assert status == 200 and r == {"ok": True, "job": "second-1", "background": True}
    assert omt.done("second-1")["status"] == "done"
    r = omt.post("/api/jobs/second-1/again?job=third-1")[1]      # asked without it: waits for the picture, as today
    assert r["file"] and "background" not in r


def test_every_slow_render_can_run_without_the_page():
    import ast, inspect
    from pathlib import Path
    tree = ast.parse((Path(__file__).parents[1] / "app.py").read_text(encoding="utf-8"))
    cls = {n.name: {a.target.id for a in n.body if isinstance(a, ast.AnnAssign)} for n in tree.body if isinstance(n, ast.ClassDef)}
    fns = {n.name: [ast.unparse(d) for d in n.decorator_list] for n in tree.body if isinstance(n, ast.FunctionDef)}
    for c, f in (("ImgReq", "image"), ("VidReq", "video"), ("ExtendReq", "extend"), ("AudioReq", "audio")):
        assert "background" in cls[c] and fns[f][1] == "_detached" and fns[f][2].startswith("_tracked("), f


# ---- four angles sent at once: the sheet and the "match the front view" picture come from jobs, not from the page ----
def _sheets(omt): return [x for x in omt.get("/api/library?limit=30")[1]["items"] if x.get("source") == "sheet"]


def test_a_batch_makes_its_own_sheet(omt):
    ids = [f"ang-{n}" for n in range(4)]
    for n, i in enumerate(ids): assert omt.image(job=i, seed=300 + n, background=True, **({"sheet": ids[:3]} if n == 3 else {}))[1]["background"]
    assert all(omt.done(i)["status"] == "done" for i in ids)
    s = omt.wait(lambda: _sheets(omt))[0]
    assert s["job"] == "ang-3" and (s["w"], s["h"]) == (4 * 64 + 5 * 16, 64 + 2 * 16) and (omt.out / s["file"]).is_file()
    assert omt.get("/api/library?limit=1")[1]["items"][0]["file"] == s["file"]      # the sheet is the newest item


def test_no_sheet_when_an_angle_is_missing(omt):
    n = len(_sheets(omt)); omt.image(job="gone-1", prompt="break the card", background=True); omt.image(job="gone-2", sheet=["gone-1"], background=True)
    assert omt.done("gone-2")["status"] == "done"
    omt.wait(lambda: any("no combined sheet" in e["msg"] for e in omt.get("/api/events?since=0")[1]["events"])); assert len(_sheets(omt)) == n


def test_a_picture_can_follow_one_that_is_not_made_yet(omt):
    omt.image(job="front-1", steps=10, background=True); omt.image(job="side-1", reference_images=["job:front-1"], ref_mode="edit", background=True)
    j = omt.done("side-1"); assert j["status"] == "done" and j["sent"]["refs"] == 1
    omt.image(job="front-2", prompt="break the card", background=True); omt.image(job="side-2", reference_images=["job:front-2"], ref_mode="edit", background=True)
    j = omt.done("side-2"); assert j["status"] == "error" and "it was to follow did not finish" in j["error"]


def test_unknown_jobs_are_refused(omt):
    for k in ({"sheet": ["never"]}, {"reference_images": ["job:never"], "ref_mode": "edit"}):
        status, r = omt.image(background=True, **k); assert status == 404 and r["error"] == "no such job: never"


def test_again_makes_one_picture_not_another_sheet(omt):
    omt.image(job="one-1", background=True); omt.image(job="one-2", sheet=["one-1"], background=True); omt.done("one-2"); n = len(omt.wait(lambda: _sheets(omt)))
    omt.wait(lambda: len([x for x in _sheets(omt) if x["job"] == "one-2"]) == 1); n = len(_sheets(omt))
    assert omt.post("/api/jobs/one-2/again?job=one-3&background=1")[1]["ok"]; assert omt.done("one-3")["status"] == "done"
    time.sleep(.3); assert len(_sheets(omt)) == n
