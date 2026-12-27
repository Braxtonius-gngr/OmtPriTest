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


PIC = dict(repo_id="x/y", model_id="zimage-turbo", prompt="a red fox", width=64, height=64, steps=2, guidance=0)      # what the pictures of a batch share


def test_a_whole_batch_in_one_request(omt):
    """Four pictures are one request, and each has its place in line, in the order given, when the answer comes."""
    ids = [f"one-req-{n}" for n in range(4)]
    status, r = omt.post("/api/batch", {"shared": PIC, "each": [{"job": i, "seed": 500 + n} for n, i in enumerate(ids)]})
    assert status == 200 and r["ok"] and [(j["ok"], j["job"], j["background"]) for j in r["jobs"]] == [(True, i, True) for i in ids]
    done = [omt.done(i) for i in ids]
    assert [j["seed"] for j in done] == [500, 501, 502, 503] and [j["finished"] for j in done] == sorted(j["finished"] for j in done)


def test_a_page_that_closes_right_after_the_tap_loses_nothing(omt):
    """The phone is locked or the page closed before the answer: every picture of the batch is made all the same."""
    import json, socket
    ids = [f"closed-{n}" for n in range(4)]; body = json.dumps({"shared": PIC, "each": [{"job": i, "seed": 600 + n} for n, i in enumerate(ids)]}).encode()
    host, port = omt.base.split("//")[1].split(":")
    with socket.create_connection((host, int(port))) as s: s.sendall(f"POST /api/batch HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
    for i in ids: omt.wait(lambda: omt.job(i)); assert omt.done(i)["status"] == "done", i


def test_the_first_picture_refused_ends_the_batch(omt):
    status, r = omt.post("/api/batch", {"shared": {**PIC, "seed": 1}, "each": [{"job": "ref-1"}, {"job": "ref-2", "prompt": "a 12 year old"}, {"job": "ref-3"}]})
    assert status == 200 and r["ok"] is False and [j["ok"] for j in r["jobs"]] == [True, False] and "underage" in r["jobs"][1]["error"]
    assert omt.done("ref-1")["status"] == "done" and omt.job("ref-3") is None
    r = omt.post("/api/batch", {"shared": PIC, "each": [{"job": "ref-4", "seed": "abc"}]})[1]      # a field nobody can read says which one it is
    assert r["ok"] is False and r["jobs"][0]["ok"] is False and r["jobs"][0]["error"].startswith("seed: ") and omt.job("ref-4") is None


def test_expired_words_in_a_batch_are_answered_like_in_one_picture(omt):
    """410 is what tells the page to take the reference out of the box; one picture alone gets it too."""
    gone = {**PIC, "prompt": "", "prompt_ref": "pr_0123456789abcdef"}; assert omt.post("/api/image", {**gone, "background": True})[0] == 410
    status, r = omt.post("/api/batch", {"shared": gone, "each": [{"job": "exp-1"}, {"job": "exp-2"}]})
    assert status == 410 and r["ok"] is False and [j["ok"] for j in r["jobs"]] == [False] and "expired" in r["jobs"][0]["error"] and omt.job("exp-1") is None


def test_a_batch_never_breaks_half_way(omt):
    """Something in the request nobody can make sense of: what was accepted before it is still told."""
    for n, odd in enumerate(({"sheet": [{}]}, {"sheet": [["a"]]})):
        status, r = omt.post("/api/batch", {"shared": PIC, "each": [{"job": f"odd-{n}"}, {"job": f"odd-{n}b", **odd}, {"job": f"odd-{n}c"}]})
        assert status == 200 and r["ok"] is False and [j["ok"] for j in r["jobs"]] == [True, False] and r["jobs"][1]["error"], (odd, status, r)
        assert omt.done(f"odd-{n}")["status"] == "done" and omt.job(f"odd-{n}c") is None


def test_a_batch_can_follow_its_own_first_picture(omt):
    """Angles: a later picture follows the first one of the same batch, and the last one lays the sheet, also when an id was taken already."""
    omt.image(job="taken-1", background=True); omt.done("taken-1")
    ids = ["taken-1", "turn-2", "turn-3"]; each = [{"job": i, "seed": 700 + n} for n, i in enumerate(ids)]
    each[1] |= {"reference_images": ["job:taken-1"], "ref_mode": "edit"}; each[2]["sheet"] = ids[:2]
    r = omt.post("/api/batch", {"shared": PIC, "each": each})[1]; got = [j["job"] for j in r["jobs"]]
    assert r["ok"] and got[0] != "taken-1" and got[1:] == ids[1:]      # the job that had the id keeps it
    assert [omt.done(i)["status"] for i in got] == ["done"] * 3
    s = omt.wait(lambda: [x for x in _sheets(omt) if x["job"] == "turn-3"])[0]; assert s["w"] == 3 * 64 + 4 * 16
    assert omt.job("turn-2")["sent"]["refs"] == 1


def test_background_refusal_answers_directly(omt):
    status, r = omt.image(prompt="a 12 year old", background=True)
    assert status == 400 and r["ok"] is False and "underage" in r["error"]


def test_background_failure_is_on_the_job(omt):
    r = omt.image(job="bg-broken", prompt="break the card", background=True)[1]; assert r["background"]
    j = omt.done("bg-broken"); assert j["status"] == "error" and "the pretend card broke" in j["error"]


def test_a_render_over_at_once_is_answered_like_any_other():
    """The answer says whether the job got its place in line, however fast it ended after that; a refusal comes back as it is."""
    import functools, threading, types
    src = (fake_app.ROOT / "backend" / "app.py").read_text(encoding="utf-8")
    ns = dict(functools=functools, _BG=types.SimpleNamespace(), _err=lambda e, prog=True: {"ok": False, "error": str(e)},
              threading=types.SimpleNamespace(Event=threading.Event, Thread=lambda target, daemon: types.SimpleNamespace(start=target)))      # over before anyone looks
    exec(src[src.index("def _detached(w):"):src.index("_SYS = {")], ns); r = types.SimpleNamespace(background=True, job="j1")
    def breaks(r): ns["_BG"].ev.set(); raise RuntimeError("the card broke")
    assert ns["_detached"](breaks)(r) == {"ok": True, "job": "j1", "background": True}
    assert ns["_detached"](lambda r: {"ok": False, "error": "no such picture"})(r) == {"ok": False, "error": "no such picture"}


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


# ---- a render for a PIN stack that waits longer than the PIN stays entered ----
def _pin_stack(omt, items=()):
    st = omt.post("/api/stacks", {"name": "s", "type": "model", "items": list(items)})[1]["stack"]
    assert omt.post(f"/api/stacks/{st['id']}/pin", {"pin": "2468"})[1]["ok"]; return st["id"]


def _enter(omt, sid):
    code, body, head = omt.raw(f"/api/stacks/{sid}/unlock", {"pin": "2468"}); assert code == 200, body
    return {"Cookie": next(v for k, v in head.items() if k.lower() == "set-cookie").split(";")[0]}


def _items(omt, sid, who): return next(s for s in omt.get("/api/stacks", headers=who)[1]["stacks"] if s["id"] == sid)["items"]


def test_a_render_reaches_its_pin_stack_after_the_pin_ran_out(tmp_path):
    with fake_app.running(tmp_path / "app", FAKE_UNLOCK_MIN=.034) as omt:      # two seconds
        sid = _pin_stack(omt); who = _enter(omt, sid); _busy(omt, "hold-2", steps=70)
        body = dict(repo_id="x/y", model_id="zimage-turbo", prompt="a red fox", width=64, height=64, steps=2, guidance=0, seed=5, stack=sid, background=True)
        assert omt.post("/api/image", dict(body, job="late-1"), headers=who)[1]["background"]
        omt.done("hold-2", 15); omt.wait(lambda: not omt.get("/api/jobs")[1]["running"]); f = omt.wait(lambda: [x.name for x in omt.out.glob("img_*_5.png")])
        assert "locked" in str(omt.get("/api/stacks", headers=who)[1]) and not [i for i in omt.get("/api/library")[1]["items"] if i["file"] in f and i["job"] == "late-1"]      # the PIN has run out: nobody sees it
        kept = _items(omt, sid, _enter(omt, sid)); assert len(kept) == 1 and kept[0] in f


def test_a_stack_nobody_opened_gets_nothing(omt):
    sid = _pin_stack(omt); status, r = omt.image(job="no-1", stack=sid, background=True); assert status == 404 and r["error"] == "no such stack"
    assert _items(omt, sid, _enter(omt, sid)) == []


def test_a_fastpan2_clip_gets_the_card_to_itself(omt):
    """FastPAN2 draws in a program of its own. With the picture models still on the only card, a clip right after a picture failed for want of memory."""
    (omt.folder / "backend" / "pan2" / "backends.py").write_text(f"""import json, sys, urllib.request
warm = json.load(urllib.request.urlopen('{omt.base}/api/timings'))['warm']; j = json.load(open(sys.argv[2]))[0]; open(j['out'], 'wb').write(b'a clip')
json.dump({{'rows': [{{'ok': warm is None, 'error': 'no room: %s is still on the card' % warm}}]}}, open(sys.argv[3], 'w'))""")
    pic = "/out/" + omt.image(seed=83)[1]["file"]; assert omt.get("/api/timings")[1]["warm"] == "zimage-turbo"      # ready to draw the next picture at once
    status, r = omt.post("/api/video", dict(repo_id="x/y", model_id="fastpan2", prompt="she walks", image=pic, width=64, height=64, num_frames=24, fps=24, steps=8, seed=4, sound=False))
    assert status == 200 and r["ok"], r


@pytest.mark.parametrize("on_card, free_gb, dropped", [(30.4, 5, False), (20.5, 50, True), (None, 20, True), (None, 60, False), ("server down", 5, False)])
def test_the_writer_gets_the_whole_card_before_a_clip(on_card, free_gb, dropped):
    """The writer that prepares a FastPAN2 prompt crawls when only half of it fits on the card: what is in its way goes first, and only then."""
    import ast, types
    from pathlib import Path
    did = []; writer = dict(name="big", size=30.4e9, size_vram=on_card)
    def ollama(path):
        if on_card == "server down": raise OSError("refused")
        return {"models": [dict(writer, size_vram=on_card * 1e9)] if on_card else []}
    ns = dict(_cache={"picture model": 1}, _evict=lambda: did.append("pictures"), _event=lambda *a: None, _ollama=ollama, WRITER_MODEL="big", WRITER_NEED_GB=34.0, time=types.SimpleNamespace(sleep=lambda s: None),
              torch=types.SimpleNamespace(cuda=types.SimpleNamespace(mem_get_info=lambda: (free_gb * 2**30, 80 * 2**30))), _writer_unload=lambda: did.append("writer"), comfy_h3=types.SimpleNamespace(free=lambda: did.append("engine")))
    tree = ast.parse((Path(fake_app.ROOT) / "backend" / "app.py").read_text(encoding="utf-8")); exec(compile(ast.Module([n for n in tree.body if getattr(n, "name", "") == "_writer_room"], []), "app", "exec"), ns)
    ns["_writer_room"]("job"); assert did == ["pictures"] + (["writer", "engine"] if dropped else [])


def test_stop_ends_a_fastpan2_clip(omt):
    """FastPAN2 runs in a program of its own, four minutes long: Stop ends that program whatever it is doing, and the card is free."""
    (omt.folder / "backend" / "pan2" / "backends.py").write_text("import json, sys, time\nj = json.load(open(sys.argv[2]))[0]\ntime.sleep(float(j['prompt'].split()[0]))\nopen(j['out'], 'wb').write(b'a clip')\njson.dump({'rows': [{'ok': True}]}, open(sys.argv[3], 'w'))\n")
    pic = "/out/" + omt.image(seed=81)[1]["file"]; ask = lambda jid, secs: omt.post("/api/video", dict(repo_id="x/y", model_id="fastpan2", prompt=f"{secs} seconds of walking", image=pic, width=64, height=64, num_frames=24, fps=24, steps=8, seed=9, job=jid, sound=False, background=True))[1]
    assert ask("pan-1", 6)["background"]; omt.wait(lambda: (omt.job("pan-1") or {}).get("phase") == "rendering (FastPAN2)"); time.sleep(.3)
    t0 = time.time(); assert omt.post("/api/jobs/pan-1/cancel")[1]["ok"]
    j = omt.done("pan-1", 9); assert j["status"] == "cancelled" and j["file"] is None and time.time() - t0 < 2
    assert not list(omt.out.glob("vid_*_9.mp4"))
    assert ask("pan-2", 0)["background"]; j = omt.done("pan-2"); assert j["status"] == "done" and (omt.out / j["file"]).read_bytes()[:6] == b"a clip"      # the next one is made as before
