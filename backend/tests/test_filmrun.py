import copy, json, os
import pytest
from backend import filmrun as fr


def beats(n, **kw):
    return [dict(prompt=f"scene {i}", motion=f"move {i}", seconds=3, **kw) for i in range(n)]


@pytest.fixture
def store(tmp_path):
    return fr.RunStore(str(tmp_path / "film_runs.json"))


# ---- store: atomic write ----
def test_atomic_write_leaves_no_tmp_and_valid_json(store, tmp_path):
    store.create(beats(2), {}, [], only="all", make_movie=True)
    files = os.listdir(tmp_path)
    assert files == ["film_runs.json"]
    d = json.load(open(tmp_path / "film_runs.json"))
    assert d["seq"] == 1 and len(d["runs"]) == 1 and d["runs"][0]["status"] == "queued"


def test_failed_write_keeps_old_file(store, tmp_path, monkeypatch):
    r = store.create(beats(1), {}, [])
    before = open(tmp_path / "film_runs.json").read()
    def boom(*a, **k): raise OSError("disk full")
    monkeypatch.setattr(fr.os, "replace", boom)
    with pytest.raises(OSError): store.update(r["id"], lambda x: x.update(title="changed"))
    assert open(tmp_path / "film_runs.json").read() == before


def test_reload_from_disk(store, tmp_path):
    r = store.create(beats(2), {"clip": 3}, ["a.png"], stack="s1", title="T")
    again = fr.RunStore(str(tmp_path / "film_runs.json"))
    assert again.get(r["id"])["title"] == "T" and again.get(r["id"])["cast"] == ["a.png"]


def test_corrupt_store_is_moved_aside(tmp_path):
    p = tmp_path / "film_runs.json"; p.write_text("{nope")
    s = fr.RunStore(str(p))
    assert s.all() == [] and any(f.startswith("film_runs.json.corrupt-") for f in os.listdir(tmp_path))


# ---- planning / resume ----
def test_plan_movie_order(store):
    r = store.create(beats(3), {}, [], only="all", make_movie=True)
    assert fr.plan(r) == [("img", 0), ("img", 1), ("img", 2), ("vid", 0), ("vid", 1), ("vid", 2), ("stitch", None)]


def test_plan_skips_beats_with_clips_and_stills(store):
    b = beats(3); b[0].update(image="/out/a.png"); b[1].update(video="/out/v.mp4")
    r = store.create(b, {}, [], only="all", make_movie=True)
    assert fr.plan(r) == [("img", 2), ("vid", 0), ("vid", 2), ("stitch", None)]
    assert r["beats"][0]["image"] == "a.png"   # /out/ refs are stored as file names


def test_resume_picks_first_beat_without_output(store, tmp_path):
    r = store.create(beats(3), {}, [], only="all", make_movie=True)
    store.start(r["id"])
    store.step_ok(r["id"], ("img", 0), "s0.png")
    store.beat_running(r["id"], 1, ("img", 1))          # the server dies here
    again = fr.RunStore(str(tmp_path / "film_runs.json"))
    assert again.resume_all() == [r["id"]]
    run = again.get(r["id"])
    assert run["status"] == "running" and run["beats"][1]["status"] == "pending"
    assert fr.plan(run)[0] == ("img", 1)                # not beat 0: its still is kept
    assert ("img", 0) not in fr.plan(run)


def test_resume_ignores_finished_runs(store, tmp_path):
    r = store.create(beats(1), {}, [], only="images")
    store.start(r["id"]); store.step_ok(r["id"], ("img", 0), "s.png"); store.finish(r["id"])
    assert fr.RunStore(str(tmp_path / "film_runs.json")).resume_all() == []


# ---- ordering ----
def test_runs_execute_in_creation_order(store):
    a = store.create(beats(1), {}, [], only="images")
    b = store.create(beats(1), {}, [], only="images")
    assert store.next_runnable()["id"] == a["id"]
    assert store.queued_ahead(b["id"]) == [a["id"]]
    store.start(a["id"]); store.step_ok(a["id"], ("img", 0), "x.png"); store.finish(a["id"])
    assert store.next_runnable()["id"] == b["id"]
    store.start(b["id"]); store.finish(b["id"])
    assert store.next_runnable() is None


def test_second_run_cannot_overtake_even_when_first_is_running(store):
    a = store.create(beats(2), {}, [], only="images")
    store.start(a["id"])
    store.create(beats(1), {}, [], only="images")
    assert store.next_runnable()["id"] == a["id"]


# ---- failures and retry ----
def test_failure_continues_then_errors_without_stitch(store):
    r = store.create(beats(3), {}, [], only="all", make_movie=True)
    rid = r["id"]; store.start(rid)
    store.step_ok(rid, ("img", 0), "s0.png")
    store.step_failed(rid, ("img", 1), "boom")
    store.step_ok(rid, ("img", 2), "s2.png")
    assert fr.plan(store.get(rid)) == [("vid", 0), ("vid", 2)]   # no stitch of a partial film
    store.step_ok(rid, ("vid", 0), "v0.mp4"); store.step_ok(rid, ("vid", 2), "v2.mp4")
    run = store.finish(rid)
    assert run["status"] == "error" and run["failed"] == [1] and "2" in run["error"]
    assert run["beats"][1]["error"] == "boom"


def test_stitch_partial_stitches_what_exists(store):
    r = store.create(beats(2), {}, [], only="all", make_movie=True, stitch_partial=True)
    rid = r["id"]; store.start(rid)
    store.step_failed(rid, ("img", 0), "boom"); store.step_ok(rid, ("img", 1), "s1.png"); store.step_ok(rid, ("vid", 1), "v1.mp4")
    run = store.get(rid)
    assert fr.plan(run) == [("stitch", None)]
    assert fr.stitch_inputs(run) == (["v1.mp4"], [None])


def test_retry_reruns_only_failed_beats(store):
    r = store.create(beats(3), {}, [], only="images")
    rid = r["id"]; store.start(rid)
    store.step_ok(rid, ("img", 0), "s0.png"); store.step_failed(rid, ("img", 1), "boom"); store.step_ok(rid, ("img", 2), "s2.png")
    assert store.finish(rid)["status"] == "error"
    run = store.retry(rid)
    assert run["status"] == "queued" and fr.plan(run) == [("img", 1)]
    assert run["beats"][0]["image"] == "s0.png" and run["beats"][2]["image"] == "s2.png"


def test_retry_refused_while_active(store):
    r = store.create(beats(1), {}, [])
    with pytest.raises(ValueError): store.retry(r["id"])


def test_stitch_failure_does_not_loop(store):
    r = store.create(beats(1, video="/out/v.mp4"), {}, [], only="all", make_movie=True)
    rid = r["id"]; store.start(rid)
    store.step_failed(rid, ("stitch", None), "ffmpeg died")
    assert fr.plan(store.get(rid)) == []
    run = store.finish(rid)
    assert run["status"] == "error" and "ffmpeg died" in run["error"]


# ---- cancel ----
def test_cancel_keeps_outputs(store):
    r = store.create(beats(3), {}, [], only="all", make_movie=True)
    rid = r["id"]; store.start(rid)
    store.step_ok(rid, ("img", 0), "s0.png")
    store.beat_running(rid, 1, ("img", 1))
    run, was_running = store.request_cancel(rid)
    assert was_running and run["status"] == "running" and run["cancel"]
    store.step_cancelled(rid, ("img", 1))
    run = store.finish(rid, cancelled=True)
    assert run["status"] == "cancelled" and run["beats"][0]["image"] == "s0.png"
    assert run["beats"][1]["status"] == "pending"


def test_cancel_queued_run_is_immediate(store):
    store.create(beats(1), {}, [])
    b = store.create(beats(1), {}, [])
    run, was_running = store.request_cancel(b["id"])
    assert not was_running and run["status"] == "cancelled"


def test_cancelled_run_can_resume_through_retry(store):
    r = store.create(beats(2), {}, [], only="images")
    rid = r["id"]; store.start(rid); store.step_ok(rid, ("img", 0), "a.png")
    store.request_cancel(rid); store.finish(rid, cancelled=True)
    assert fr.plan(store.retry(rid)) == [("img", 1)]


def test_force_images_clears_outputs(store):
    r = store.create(beats(2, image="/out/a.png", video="/out/v.mp4"), {}, [], only="images", force=True)
    assert fr.plan(r) == [("img", 0), ("img", 1)]


def test_public_hides_unlock_record(store):
    r = store.create(beats(1), {}, [], only="images", unlocked={"abc": 2})
    p = fr.public(r)
    assert "unlocked" not in p and p["total_steps"] == 1


# ---- the Film page's numbers ----
def test_still_dims_and_frames_match_the_film_page():
    assert fr.still_dims(832, 480) == (1024, 592)
    assert fr.still_dims(1024, 576) == (1024, 576)
    assert fr.film_frames("h3-fast", 3, 24, {"h3-fast": "17k+5"}) == 73
    assert fr.film_frames("wan22-rapid", 5, 16, {}) == 81


# ---- reference legend ----
QWEN = dict(kind="t2i", ref_mode="edit", repo_id="Qwen/Qwen-Image-2.1")
PIKA = dict(kind="i2v", refs=True, comfy=dict(graph="h3ref"))


def test_label_refs_no_refs_returns_prompt_unchanged():
    assert fr.label_refs("a man walks", [], "qwen-edit") == "a man walks"
    assert fr.label_refs("a man walks", None, "video-ref") == "a man walks"


def test_label_refs_numbers_three_refs_in_order():
    out = fr.label_refs("they meet", ["lead", "second person", "reference 3"], "qwen-edit")
    assert out == "Image 1 is the lead. Image 2 is the second person. Image 3 is reference 3. they meet"
    assert out.index("Image 1") < out.index("Image 2") < out.index("Image 3")


def test_label_refs_does_not_double_add():
    once = fr.label_refs("they meet", ["lead", "second person", "reference 3"], "qwen-edit")
    assert fr.label_refs(once, ["lead", "second person", "reference 3"], "qwen-edit") == once


def test_label_refs_unknown_kind_is_unchanged():
    assert fr.label_refs("x", ["lead"], None) == "x"


def test_roles_from_cast_order_and_beat_names():
    assert fr.cast_roles(3) == ["lead", "second person", "reference 3"]
    assert fr.cast_roles(2, ["Anna"]) == ["Anna", "second person"]
    assert fr.ref_roles(QWEN, 2, "image") == ["lead", "second person"]
    assert fr.ref_roles(PIKA, 1, "video") == ["first frame", "lead"]
    assert fr.ref_roles(dict(kind="i2v"), 2, "video") == []
    assert fr.label_refs("walks", fr.ref_roles(PIKA, 1, "video"), fr.ref_kind(PIKA)) == \
        "Reference 1 is the first frame. Reference 2 is the lead. walks"


def test_label_refs_keeps_a_lora_trigger_first():
    out = fr.label_refs("mzqv, a man by a window", ["lead"], "qwen-edit")
    assert out == "mzqv, Image 1 is the lead. a man by a window"
    assert fr.label_refs(out, ["lead"], "qwen-edit") == out


# ---- fix round 1 ----
from types import SimpleNamespace
from backend import stacks


@pytest.fixture
def hidden_stack(tmp_path):
    (tmp_path / "out").mkdir(); (tmp_path / "data").mkdir()
    stacks.init(str(tmp_path / "out"), str(tmp_path / "data"))
    st = stacks.STORE.create("Secret", "rend", ["a.png"])
    stacks.STORE.set_pin(st["id"], "1234")
    return st["id"]


def test_step_caller_mints_a_fresh_cookie_each_step_past_30_minutes(hidden_stack, monkeypatch):
    sid = hidden_stack
    run = {"unlocked": {sid: stacks.STORE.pin_ver(sid)}}
    t0 = 2_000_000_000.0; clock = [t0]
    monkeypatch.setattr(stacks.time, "time", lambda: clock[0])
    first = fr.step_caller(run)
    assert stacks.unlocked(first) == {sid}
    clock[0] = t0 + 31 * 60                        # a long film: the first step's cookie has expired ...
    assert stacks.unlocked(first) == set()
    assert stacks.unlocked(fr.step_caller(run)) == {sid}   # ... but the next step gets a fresh one


def test_step_caller_drops_a_stack_whose_pin_changed(hidden_stack):
    sid = hidden_stack
    run = {"unlocked": {sid: stacks.STORE.pin_ver(sid)}}
    assert stacks.unlocked(fr.step_caller(run)) == {sid}
    stacks.STORE.set_pin(sid, "9999")
    assert stacks.unlocked(fr.step_caller(run)) == set()
    assert fr.step_caller({"unlocked": {}}).cookies == {}


def test_resume_marks_a_beat_interrupted_twice_as_error(store, tmp_path):
    r = store.create(beats(2), {}, [], only="images")
    rid = r["id"]; store.start(rid)
    store.beat_running(rid, 0, ("img", 0))                 # server dies (1)
    s2 = fr.RunStore(str(tmp_path / "film_runs.json")); s2.resume_all()
    assert s2.get(rid)["beats"][0]["status"] == "pending" and fr.plan(s2.get(rid))[0] == ("img", 0)
    s2.start(rid); s2.beat_running(rid, 0, ("img", 0))      # dies again on the same beat (2)
    s3 = fr.RunStore(str(tmp_path / "film_runs.json")); s3.resume_all()
    run = s3.get(rid)
    assert run["beats"][0]["status"] == "error" and "interrupted twice" in run["beats"][0]["error"]
    assert fr.plan(run) == [("img", 1)]                      # it moves on instead of looping
    assert run["beats"][0]["attempts"] == 2


def test_a_finished_step_resets_the_interrupt_count(store, tmp_path):
    r = store.create(beats(1), {}, [], only="all")
    rid = r["id"]; store.start(rid); store.beat_running(rid, 0, ("img", 0))
    s2 = fr.RunStore(str(tmp_path / "film_runs.json")); s2.resume_all(); s2.start(rid)
    s2.beat_running(rid, 0, ("img", 0)); s2.step_ok(rid, ("img", 0), "s.png")
    s2.beat_running(rid, 0, ("vid", 0))                      # interrupted once more, in a different step
    s3 = fr.RunStore(str(tmp_path / "film_runs.json")); s3.resume_all()
    assert s3.get(rid)["beats"][0]["status"] == "pending"


def test_stitch_interrupted_twice_stops(store, tmp_path):
    r = store.create(beats(1, video="/out/v.mp4"), {}, [], only="all", make_movie=True)
    rid = r["id"]
    for _ in range(2):
        st = fr.RunStore(str(tmp_path / "film_runs.json")); st.start(rid); st.beat_running(rid, None, ("stitch", None))
        st = fr.RunStore(str(tmp_path / "film_runs.json")); st.resume_all()
    run = st.get(rid)
    assert fr.plan(run) == [] and "interrupted twice" in fr.final_status(run)[1]


def test_failed_save_removes_tmp_file(store, tmp_path, monkeypatch):
    r = store.create(beats(1), {}, [])
    monkeypatch.setattr(fr.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError): store.update(r["id"], lambda x: x.update(title="t"))
    assert sorted(os.listdir(tmp_path)) == ["film_runs.json"]


def test_plan_renders_again_when_the_file_is_gone(store, tmp_path, monkeypatch):
    out = tmp_path / "out"; out.mkdir(); (out / "s0.png").write_bytes(b"x")
    monkeypatch.setattr(fr, "OUT_DIR", str(out))
    b = beats(2); b[0].update(image="/out/s0.png"); b[1].update(image="/out/deleted.png", video="/out/deleted.mp4")
    r = store.create(b, {}, [], only="all", make_movie=True)
    assert fr.plan(r) == [("img", 1), ("vid", 0), ("vid", 1), ("stitch", None)]


def test_videos_only_reports_a_still_only_on_the_device(store):
    b = beats(3); b[0].update(image="/out/s0.png"); b[1].update(image_local=True)   # beat 3: no still at all
    r = store.create(b, {}, [], only="videos")
    assert fr.plan(r) == [("vid", 0)]
    assert fr.missing_stills(r) == [1]
    p = fr.public(r)
    assert p["needs_still"] == [1] and p["beats"][1]["needs_still"] and not p["beats"][2]["needs_still"]
    rid = r["id"]; store.start(rid); store.step_ok(rid, ("vid", 0), "v0.mp4")
    run = store.finish(rid)
    assert run["status"] == "error" and "beat 2 needs a still" in run["error"]


# ---- Task 4: adherence checks inside film steps (no GPU: detectors, frames and the vision writer are stubs) ----
from backend import writerprompts as _wp

MISS = {"check": "must_show", "status": "miss", "score": None, "reason": "his hand is at his side", "frames": [], "ms": 5}
FACE_MISS = {"check": "face", "status": "miss", "score": 0.1, "reason": "face does not match Ethan 0.10", "frames": [], "ms": 5}
PASS = {"check": "pose", "status": "pass", "score": 1.0, "reason": "people and limbs look right", "frames": [], "ms": 5}
UNAV = [{"check": c, "status": "unavailable", "score": None, "reason": "detector weights missing", "frames": [], "ms": 1}
        for c in ("face", "pose", "must_show")]

LOCK = {"version": 1,
        "characters": [{"cast_index": 0, "name": "Ethan", "states": [{"id": "clothed", "label": "Clothed", "kind": "turnaround",
                                                                       "files": {"front": "ethan_front.png"}}]},
                       {"cast_index": 1, "name": "Marc", "states": [{"id": "clothed", "label": "Clothed", "kind": "turnaround",
                                                                      "files": {"front": "marc_front.png"}}]}],
        "beats": [{"beat": 0, "uses": [{"cast_index": 0, "state": "clothed"}], "must_show": "Ethan raises his hand"},
                  {"beat": 1, "uses": [{"cast_index": 0, "state": "clothed"}, {"cast_index": 1, "state": "clothed"}],
                   "must_show": "Ethan and Marc shake hands"},
                  {"beat": 2, "uses": []}]}


def _done_run(store, what="video", n=1, **kw):
    b = beats(n)
    for x in b: x.update(image="/out/s.png", video="/out/v.mp4" if what == "video" else None)
    return store.create(b, {}, [], only="all", make_movie=False, lock=kw.get("lock"))


def test_record_checks_attention_when_auto_retry_off(store):
    run = _done_run(store)
    assert fr.record_checks(run, 0, "video", [MISS, PASS], "v.mp4", auto_retry=False) == "attention"
    b = run["beats"][0]
    assert b["needs_attention"] is True and b["video"] == "v.mp4" and b["retries"] == 0
    assert b["checks"]["video"] == [MISS, PASS] and b["checked"]["video"] == "v.mp4"


def test_record_checks_reads_the_switch_when_not_given(store):
    run = _done_run(store)
    _wp.set_settings(auto_retry_checks=False)
    assert fr.record_checks(run, 0, "video", [MISS], "v.mp4") == "attention"


def test_record_checks_retry_clears_output_once(store):
    run = _done_run(store)
    assert fr.record_checks(run, 0, "video", [MISS], "v.mp4", auto_retry=True) == "retry"
    b = run["beats"][0]
    assert b["video"] is None and b["retries"] == 1 and b["needs_attention"] is False
    assert b["retry_hint"] == "his hand is at his side" and b["retry_what"] == "video"
    assert b["rejected"]["video"] == "v.mp4"          # the rejected clip is not forgotten
    assert ("vid", 0) in fr.plan(run)


def test_retry_hint_and_seed_for_the_next_render(store):
    run = _done_run(store, lock=LOCK)
    fr.record_checks(run, 0, "video", [MISS], "v.mp4", auto_retry=True)
    assert fr.retry_addition(run, 0, "video") == " Must show: Ethan raises his hand. Last attempt: his hand is at his side."
    assert fr.retry_addition(run, 0, "image") == ""     # the retry is for the clip, not the still
    assert fr.retry_seed(101, run["beats"][0], "video") != 101
    assert fr.retry_seed(101, run["beats"][0], "image") == 101


def test_face_miss_retry_has_no_hint_but_a_new_seed(store):
    run = _done_run(store, lock=LOCK)
    assert fr.record_checks(run, 0, "video", [FACE_MISS], "v.mp4", auto_retry=True) == "retry"
    assert run["beats"][0]["retry_hint"] is None and fr.retry_addition(run, 0, "video") == ""
    assert fr.retry_seed(101, run["beats"][0], "video") != 101


def test_second_miss_is_attention_not_retry(store):
    run = _done_run(store)
    fr.record_checks(run, 0, "video", [MISS], "v.mp4", auto_retry=True)
    run["beats"][0]["video"] = "v2.mp4"
    assert fr.record_checks(run, 0, "video", [MISS], "v2.mp4", auto_retry=True) == "attention"
    b = run["beats"][0]
    assert b["video"] == "v2.mp4" and b["retries"] == 1 and b["needs_attention"] is True and b["retry_what"] is None


def test_unavailable_never_marks_beat(store):
    run = _done_run(store)
    assert fr.record_checks(run, 0, "video", UNAV, "v.mp4", auto_retry=True) == "pass"
    b = run["beats"][0]
    assert b["needs_attention"] is False and b["video"] == "v.mp4" and b["retries"] == 0


def test_resume_does_not_recheck(store):
    run = _done_run(store)
    fr.record_checks(run, 0, "video", [PASS], "v.mp4", auto_retry=True)
    calls = []
    assert fr.step_checks(run, ("vid", 0), "v.mp4", lambda *a: calls.append(a) or [PASS]) is None
    assert calls == []
    assert fr.step_checks(run, ("vid", 0), "v9.mp4", lambda *a: calls.append(a) or [PASS])[:2] == ("video", [PASS])
    assert len(calls) == 1
    assert fr.step_checks(run, ("stitch", None), "m.mp4", lambda *a: calls.append(a) or [PASS]) is None


def test_checks_off_records_nothing(store, tmp_path):
    run = _done_run(store, lock=LOCK)
    _wp.set_settings(check_beats=False)
    det = _StubDet()
    assert fr.run_checks(run, 0, "image", str(tmp_path / "s.png"), det, lambda *a, **k: {"shows": True, "reason": ""}) == []
    assert det.calls == []
    assert fr.record_checks(run, 0, "image", [], "s.png", auto_retry=True) == "pass"
    assert run["beats"][0]["checks"] == {} and run["beats"][0]["checked"] == {}


def test_no_lock_uses_means_no_checks(store, tmp_path):
    det = _StubDet()
    assert fr.run_checks(_done_run(store), 0, "image", str(tmp_path / "s.png"), det, None) == []        # no lock
    assert fr.run_checks(_done_run(store, n=3, lock=LOCK), 2, "image", str(tmp_path / "s.png"), det, None) == []   # beat without uses
    assert det.calls == []


class _StubDet:
    class DetectorError(RuntimeError): pass

    def __init__(self, sim=0.7, people=None, raise_face=None, raise_pose=None, raise_frames=None):
        self.sim, self.people, self.calls, self.floors = sim, people, [], []
        self.raise_face, self.raise_pose, self.raise_frames = raise_face, raise_pose, raise_frames

    def face_matches(self, img, refs, floor=None):
        self.floors.append(floor)
        self.calls.append(("face", os.path.basename(img), tuple(os.path.basename(r) for r in refs)))
        if self.raise_face: raise self.raise_face
        return {r: (self.sim(img, r) if callable(self.sim) else self.sim) for r in refs}

    def pose_people(self, img, **kw):
        self.calls.append(("pose", os.path.basename(img))); self.pose_opts = kw
        if self.raise_pose: raise self.raise_pose
        return self.people if self.people is not None else [{"arms": 2, "legs": 2, "merged": False}]

    def extract_frames(self, video, times, out_dir):
        self.calls.append(("frames", tuple(times)))
        if self.raise_frames: raise self.raise_frames
        return [os.path.join(out_dir, f"f{k}.png") for k in range(len(times))]


def test_run_checks_on_a_still(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path))
    for f in ("ethan_front.png", "s.png"): (tmp_path / f).write_bytes(b"x")
    run = _done_run(store, lock=LOCK)
    det = _StubDet(sim=0.2); asked = []
    res = fr.run_checks(run, 0, "image", str(tmp_path / "s.png"), det,
                        lambda must, frames, **k: asked.append((must, frames, k)) or {"shows": False, "reason": "hand down"})
    by = {r["check"]: r for r in res}
    assert by["face"]["status"] == "miss" and "Ethan" in by["face"]["reason"]
    assert by["pose"]["status"] == "pass" and by["must_show"]["status"] == "miss" and by["must_show"]["reason"] == "hand down"
    assert asked[0][0] == "Ethan raises his hand" and len(asked[0][1]) == 1
    assert ("face", "s.png", ("ethan_front.png",)) in det.calls
    assert all(isinstance(r["ms"], int) for r in res) and by["face"]["frames"] == ["still"]


def test_run_checks_switches_pick_the_checks(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path)); (tmp_path / "ethan_front.png").write_bytes(b"x")
    _wp.set_settings(check_face=False, check_must_show=False)
    res = fr.run_checks(_done_run(store, lock=LOCK), 0, "image", str(tmp_path / "s.png"), _StubDet(), lambda *a, **k: 1 / 0)
    assert [r["check"] for r in res] == ["pose"]


def test_run_checks_on_a_clip_uses_first_middle_last_frames(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path)); (tmp_path / "ethan_front.png").write_bytes(b"x")
    monkeypatch.setattr(fr, "clip_seconds", lambda p, default=None: 4.0)
    det = _StubDet(sim=lambda img, ref: {"f0.png": 0.9, "f1.png": 0.1, "f2.png": 0.8}[os.path.basename(img)])
    res = fr.run_checks(_done_run(store, lock=LOCK), 0, "video", str(tmp_path / "v.mp4"), det, lambda m, f, **k: {"shows": True, "reason": "yes"})
    assert ("frames", (0.0, 2.0, 3.95)) in det.calls
    by = {r["check"]: r for r in res}
    assert by["face"]["status"] == "pass" and by["face"]["score"] == 0.8      # median over the frames: one bad frame is not a miss
    assert by["face"]["frames"] == [0.0, 2.0, 3.95] and "(median of 3 frames)" in by["face"]["reason"]
    assert sum(1 for c in det.calls if c[0] == "pose") == 3


def test_run_checks_pose_miss_names_the_frame(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path)); (tmp_path / "ethan_front.png").write_bytes(b"x")
    monkeypatch.setattr(fr, "clip_seconds", lambda p, default=None: 4.0)
    _wp.set_settings(check_face=False, check_must_show=False)
    det = _StubDet(people=[{"arms": 3, "legs": 2, "merged": False}])
    res = fr.run_checks(_done_run(store, lock=LOCK), 0, "video", str(tmp_path / "v.mp4"), det, None)
    assert res[0]["status"] == "miss" and "3 arms" in res[0]["reason"] and "0.0 s" in res[0]["reason"]


def test_two_person_beat_face_check_matches_each_person(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path))
    for f in ("ethan_front.png", "marc_front.png"): (tmp_path / f).write_bytes(b"x")
    _wp.set_settings(check_pose=False, check_must_show=False)
    det = _StubDet(sim=lambda img, ref: 0.7 if "ethan" in ref else 0.1)
    res = fr.run_checks(_done_run(store, n=2, lock=LOCK), 1, "image", str(tmp_path / "s.png"), det, None)
    assert res[0]["check"] == "face" and res[0]["status"] == "miss"
    assert "Marc" in res[0]["reason"] and "Ethan" not in res[0]["reason"]
    assert ("face", "s.png", ("ethan_front.png", "marc_front.png")) in det.calls


def test_two_person_beat_expects_two_people(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path))
    _wp.set_settings(check_face=False, check_must_show=False)
    res = fr.run_checks(_done_run(store, n=2, lock=LOCK), 1, "image", str(tmp_path / "s.png"), _StubDet(), None)
    assert res[0]["status"] == "miss" and "expected 2" in res[0]["reason"]


def test_a_check_exception_never_fails_or_marks_the_beat(store, tmp_path, monkeypatch):
    """Review Focus 2: detectors that raise (any exception), a writer that raises, frames that cannot be read."""
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path)); (tmp_path / "ethan_front.png").write_bytes(b"x")
    for f in ("s.png", "v.mp4"): (tmp_path / f).write_bytes(b"x")
    monkeypatch.setattr(fr, "clip_seconds", lambda p, default=None: 4.0)
    run = _done_run(store, lock=LOCK)
    det = _StubDet(raise_face=_StubDet.DetectorError("detector weights missing"), raise_pose=ValueError("onnx load error"))
    def writer(*a, **k): raise ConnectionError("writer unreachable")
    res = fr.run_checks(run, 0, "image", str(tmp_path / "s.png"), det, writer)
    assert [r["status"] for r in res] == ["unavailable"] * 3
    assert "detector weights missing" in res[0]["reason"] and "onnx load error" in res[1]["reason"] and "writer unreachable" in res[2]["reason"]
    res = fr.run_checks(run, 0, "video", str(tmp_path / "v.mp4"), _StubDet(raise_frames=OSError("ffmpeg died")), writer)
    assert res and all(r["status"] == "unavailable" for r in res) and "ffmpeg died" in res[0]["reason"]
    # the whole check runner blowing up: the step still succeeds, the beat is done and not marked
    store.start(run["id"]); store.beat_running(run["id"], 0, ("vid", 0))
    def boom(*a): raise RuntimeError("checks exploded")
    logged = []
    chk = fr.step_checks(store.get(run["id"]), ("vid", 0), "v.mp4", boom, log=lambda m, lvl="warn": logged.append(m))
    assert chk[0] == "video" and chk[1] == []
    r = store.step_ok(run["id"], ("vid", 0), "v.mp4", "move 0", checks=chk)
    b = r["beats"][0]
    assert b["status"] == "done" and b["needs_attention"] is False and b["video"] == "v.mp4" and b["checks"] == {}
    assert logged and "checks exploded" in logged[0]


def test_a_bad_record_never_fails_step_ok(store, monkeypatch):
    run = _done_run(store); store.start(run["id"]); store.beat_running(run["id"], 0, ("vid", 0))
    monkeypatch.setattr(fr, "record_checks", lambda *a, **k: 1 / 0)
    r = store.step_ok(run["id"], ("vid", 0), "v.mp4", "m", checks=("video", [MISS], 0.1))
    assert r["beats"][0]["status"] == "done" and r["beats"][0]["video"] == "v.mp4"


def test_step_ok_with_a_retry_puts_the_render_back_in_the_plan(store):
    _wp.set_settings(auto_retry_checks=True)
    run = _done_run(store, what="image"); store.start(run["id"]); store.beat_running(run["id"], 0, ("img", 0))
    r = store.step_ok(run["id"], ("img", 0), "s2.png", "scene 0", checks=("image", [MISS], 0.2))
    b = r["beats"][0]
    assert r["check_outcome"] == "retry" and b["image"] is None and b["status"] == "pending" and fr.plan(r)[0] == ("img", 0)
    r = store.step_ok(run["id"], ("img", 0), "s3.png", "scene 0 hint", checks=("image", [MISS], 0.2))
    b = r["beats"][0]
    assert r["check_outcome"] == "attention" and b["image"] == "s3.png" and b["needs_attention"] is True


def test_new_beats_start_with_empty_check_fields(store):
    b = store.create(beats(1), {}, [])["beats"][0]
    assert b["checks"] == {} and b["checked"] == {} and b["retries"] == 0 and b["needs_attention"] is False
    assert b["retry_hint"] is None and b["retry_what"] is None


def test_film_lock_keeps_each_beats_must_show():
    from backend import castlock
    lk = castlock.film_lock(LOCK)
    assert "must_show" not in lk["beats"][0]
    fr.keep_must_show(lk, LOCK)
    assert lk["beats"][0]["must_show"] == "Ethan raises his hand" and lk["beats"][2].get("must_show", "") == ""
    assert fr.must_show(store_less_run(lk), 1) == "Ethan and Marc shake hands"


def store_less_run(lk): return {"lock": lk, "beats": [{}, {}, {}]}


def test_must_show_gets_the_rest_of_the_check_budget(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path)); (tmp_path / "ethan_front.png").write_bytes(b"x")
    _wp.set_settings(check_budget_s=20)
    got = []
    fr.run_checks(_done_run(store, lock=LOCK), 0, "image", str(tmp_path / "s.png"), _StubDet(),
                  lambda m, f, **k: got.append(k) or {"shows": True, "reason": ""})
    assert 15 < got[0]["timeout_s"] <= 20
    run = _done_run(store, lock=LOCK)
    clock = iter([0.0] + [100.0] * 50)                      # the face and pose checks used the whole budget
    monkeypatch.setattr(fr.time, "time", lambda: next(clock))
    got.clear()
    fr.run_checks(run, 0, "image", str(tmp_path / "s.png"), _StubDet(),
                  lambda m, f, **k: got.append(k) or {"shows": True, "reason": ""})
    assert got[0]["timeout_s"] == fr.WRITER_TIMEOUT_FLOOR


def test_must_show_unload_time_is_kept_on_the_result(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path)); (tmp_path / "ethan_front.png").write_bytes(b"x")
    _wp.set_settings(check_face=False, check_pose=False)
    res = fr.run_checks(_done_run(store, lock=LOCK), 0, "image", str(tmp_path / "s.png"), _StubDet(),
                        lambda m, f, **k: {"shows": True, "reason": "ok", "_evicted_s": 7.5})
    assert res[0]["status"] == "pass" and res[0]["evicted_s"] == 7.5


# ---- Task 5: beat splitting with anchor stills ----
from backend import splitter as _sp
from backend import writerprompts as _wp5

SPLIT = {"parts": [{"prompt": "Ethan steps to Marc", "motion": "Ethan steps closer", "seconds": 3, "must_show": "Ethan is next to Marc"},
                   {"prompt": "Ethan hugs Marc", "motion": "Ethan puts his arms around Marc", "seconds": 3, "must_show": "Ethan hugs Marc"}],
         "anchors": [{"prompt": "a0"}, {"prompt": "a1"}, {"prompt": "a2"}]}


def _split_run(store, n=1, at=0, **kw):
    return store.create(beats(n), {}, [], only="all", make_movie=True, splits=[at], **kw)


def _split_done(store, run, i=0):
    """The split step has run for beat i: parts and anchors stored."""
    return store.step_ok(run["id"], ("split", i), "split", None, split=_sp.clean(SPLIT))


def test_plan_order_for_split_beat(store):
    run_with_split = _split_run(store)
    assert [s[0] for s in fr.plan(run_with_split)][:6] == ["split", "anchor", "anchor", "anchor", "part", "part"]
    assert fr.plan(run_with_split) == [("split", 0), ("anchor", 0, 0), ("anchor", 0, 1), ("anchor", 0, 2),
                                       ("part", 0, 0), ("part", 0, 1), ("join", 0), ("stitch", None)]


def test_split_beats_keep_the_stills_first_order(store):
    r = store.create(beats(2), {}, [], only="all", make_movie=True, splits=[1])
    assert fr.plan(r) == [("split", 1), ("img", 0), ("anchor", 1, 0), ("anchor", 1, 1), ("anchor", 1, 2),
                          ("vid", 0), ("part", 1, 0), ("part", 1, 1), ("join", 1), ("stitch", None)]


def test_splits_only_apply_to_make_the_movie_runs_and_valid_beats(store):
    assert store.create(beats(2), {}, [], only="images", splits=[0])["splits"] == [0]
    assert fr.plan(store.create(beats(1), {}, [], only="images", splits=[0])) == [("img", 0)]
    assert store.create(beats(2), {}, [], splits=[0, 5, -1, "x", True])["splits"] == [0]


def test_accepted_splits_from_lock_flags():
    fl = [{"beat": 2, "suggest": {"action": "split"}, "accepted": True},
          {"beat": 3, "suggest": {"action": "split"}, "accepted": False},
          {"beat": 4, "suggest": {"action": "split"}, "default": True},             # no decision recorded: its default
          {"beat": 1, "suggest": {"action": "patch"}, "accepted": True}]
    assert fr.accepted_splits(fl) == [2, 4] and fr.accepted_splits(None) == []


def test_split_step_stores_parts_and_anchors(store):
    run = _split_done(store, _split_run(store))
    b = run["beats"][0]
    assert b["split_state"] == "split" and len(b["parts"]) == 2 and len(b["anchors"]) == 3
    assert fr.plan(run)[0] == ("anchor", 0, 0) and ("split", 0) not in fr.plan(run)


def test_anchor_and_part_outputs_and_join(store):
    run = _split_done(store, _split_run(store)); rid = run["id"]
    for k in range(3): run = store.step_ok(rid, ("anchor", 0, k), f"a{k}.png", f"sent a{k}")
    b = run["beats"][0]
    assert [a["image"] for a in b["anchors"]] == ["a0.png", "a1.png", "a2.png"] and b["anchors"][1]["sent_image"] == "sent a1"
    assert b["image"] == "a0.png"                     # the beat's still is the first anchor (the timeline cell shows it)
    run = store.step_ok(rid, ("part", 0, 0), "p0.mp4", "sent p0")
    assert run["beats"][0]["parts"][0]["video"] == "p0.mp4" and run["beats"][0]["parts"][0]["status"] == "done"
    assert fr.plan(run)[0] == ("part", 0, 1) and run["beats"][0]["status"] == "pending"
    run = store.step_ok(rid, ("part", 0, 1), "p1.mp4", "sent p1")
    run = store.step_ok(rid, ("join", 0), "joined.mp4")
    assert run["beats"][0]["video"] == "joined.mp4" and fr.plan(run) == [("stitch", None)]
    assert fr.stitch_inputs(run)[0] == ["joined.mp4"]


def test_resume_mid_split_skips_finished_parts(store, tmp_path):
    """Review Focus 3: the server stops while part 2 renders. Resume starts at ("part", i, 1): no anchor and no
    finished part is rendered again, and no output is checked twice."""
    run = _split_done(store, _split_run(store)); rid = run["id"]
    store.start(rid)
    for k in range(3):
        store.step_ok(rid, ("anchor", 0, k), f"a{k}.png", None, checks=(f"anchor{k}", [PASS], 0.1))
    store.step_ok(rid, ("part", 0, 0), "p0.mp4", None, checks=("part0", [PASS], 0.1))
    store.beat_running(rid, 0, ("part", 0, 1))                    # the server dies here
    again = fr.RunStore(str(tmp_path / "film_runs.json"))
    assert again.resume_all() == [rid]
    run = again.get(rid)
    assert fr.plan(run)[0] == ("part", 0, 1)
    assert fr.plan(run) == [("part", 0, 1), ("join", 0), ("stitch", None)]
    assert run["beats"][0]["status"] == "pending" and run["beats"][0]["interrupts"] == 1
    calls = []
    for step, f in ((("anchor", 0, 0), "a0.png"), (("anchor", 0, 2), "a2.png"), (("part", 0, 0), "p0.mp4")):
        assert fr.step_checks(run, step, f, lambda *a, **k: calls.append(a) or [PASS]) is None
    assert calls == []
    assert fr.step_checks(run, ("part", 0, 1), "p1.mp4", lambda *a, **k: calls.append((a, k)) or [PASS])[:2] == ("part1", [PASS])
    assert calls[0][0][2] == "video" and calls[0][1] == {"must_text": "Ethan hugs Marc"}


def test_resume_before_the_split_answer_redoes_only_the_split(store, tmp_path):
    run = _split_run(store); rid = run["id"]
    store.start(rid); store.beat_running(rid, 0, ("split", 0))
    again = fr.RunStore(str(tmp_path / "film_runs.json")); again.resume_all()
    assert fr.plan(again.get(rid))[0] == ("split", 0)


def test_part_k_gets_anchor_k_and_k_plus_1(store):
    run = _split_done(store, _split_run(store)); rid = run["id"]
    for k in range(3): run = store.step_ok(rid, ("anchor", 0, k), f"a{k}.png")
    for k in (0, 1):
        q = fr.part_request(run, 0, k)
        assert q["image"] == f"a{k}.png" and q["end_image"] == f"a{k + 1}.png"
        assert q["prompt"] == SPLIT["parts"][k]["motion"] and q["seconds"] == 3.0
    assert fr.anchor_prompt(run, 0, 1) == "a1"


def test_split_beat_asks_the_writer_and_keeps_a_valid_split(store):
    run = _split_run(store, lock=LOCK); run["beats"][0]["seconds"] = 6
    asked = []
    res, errors = fr.split_beat(run, 0, lambda m: asked.append(m) or SPLIT)
    assert res["whole"] is False and len(res["parts"]) == 2 and errors == [] and len(asked) == 1
    assert "Ethan" in asked[0][1]["content"] and "Ethan raises his hand" in asked[0][1]["content"]   # names + must-show


def test_split_failure_falls_back(store):
    run = _split_run(store); run["beats"][0]["seconds"] = 6
    asked, logged = [], []
    bad = {"parts": [SPLIT["parts"][0]], "anchors": SPLIT["anchors"][:2]}
    res, errors = fr.split_beat(run, 0, lambda m: asked.append(m) or bad, log=lambda msg, lvl="warn": logged.append(msg))
    assert len(asked) == 2 and "rejected" in asked[1][1]["content"] and "2 or 3 parts" in asked[1][1]["content"]
    assert {k: v for k, v in res.items() if k != "why"} == _sp.fallback(run["beats"][0]) and res["whole"] is True and len(errors) == 2
    assert res["why"] == "the beat splitter's answer failed the checks twice"   # Task F: the reason is kept
    assert any("split failed: kept the beat whole" in m for m in logged)
    # stored: the beat runs unsplit (an ordinary still and clip)
    done = store.step_ok(run["id"], ("split", 0), "split", None, split=res)
    assert done["beats"][0]["split_state"] == "whole"
    assert fr.plan(done) == [("img", 0), ("vid", 0), ("stitch", None)]


def test_split_writer_down_or_short_beat_falls_back(store):
    run = _split_run(store); run["beats"][0]["seconds"] = 6
    logged = []
    res, _ = fr.split_beat(run, 0, lambda m: 1 / 0, log=lambda msg, lvl="warn": logged.append(msg))
    assert res["whole"] is True and logged
    run["beats"][0]["seconds"] = 4; asked = []
    res, _ = fr.split_beat(run, 0, lambda m: asked.append(m) or SPLIT, log=lambda msg, lvl="warn": logged.append(msg))
    assert res["whole"] is True and asked == [] and "too short" in logged[-1]


def test_step_labels_for_split_steps(store):
    run = _split_done(store, _split_run(store, n=4, at=3), i=3)
    assert fr.step_label(run, ("part", 3, 1)) == "Film: Beat 4: part 2/2"
    assert fr.step_label(run, ("anchor", 3, 0)) == "Film: Beat 4: anchor 1/3"
    assert fr.step_label(run, ("split", 3)).startswith("Film: Beat 4: ") and fr.step_label(run, ("join", 3)).startswith("Film: Beat 4: ")


def test_anchor_and_part_checks_record_on_the_item(store):
    run = _split_done(store, _split_run(store)); rid = run["id"]
    for k in range(3): run = store.step_ok(rid, ("anchor", 0, k), f"a{k}.png")
    MISS_P = dict(MISS, reason="no hug")
    assert fr.record_sub_checks(run, 0, "part", 0, [MISS_P], "p0.mp4", auto_retry=True) == "retry"
    p = run["beats"][0]["parts"][0]
    assert p["video"] is None and p["retries"] == 1 and p["checks"] == [MISS_P] and run["beats"][0]["checked"]["part0"] == "p0.mp4"
    assert fr.sub_retry_addition(run, 0, "part", 0) == " Must show: Ethan is next to Marc. Last attempt: no hug."
    assert fr.sub_retry_seed(101, p) != 101
    assert fr.record_sub_checks(run, 0, "anchor", 1, [FACE_MISS], "a1.png", auto_retry=False) == "attention"
    assert run["beats"][0]["needs_attention"] is True and run["beats"][0]["anchors"][1]["image"] == "a1.png"


def test_an_anchor_retry_renders_the_anchor_and_its_parts_again(store):
    _wp5.set_settings(auto_retry_checks=True)
    run = _split_done(store, _split_run(store)); rid = run["id"]
    for k in range(3): store.step_ok(rid, ("anchor", 0, k), f"a{k}.png")
    run = store.step_ok(rid, ("anchor", 0, 0), "a0.png", None, checks=("anchor0", [FACE_MISS], 0.1))
    assert run["beats"][0]["anchors"][0]["image"] is None and run["beats"][0]["image"] is None
    assert fr.plan(run)[0] == ("anchor", 0, 0) and fr.sub_retry_seed(101, run["beats"][0]["anchors"][0]) != 101
    run = store.step_ok(rid, ("anchor", 0, 0), "a0b.png")   # the retry render is done: no new seed for later renders
    assert run["beats"][0]["image"] == "a0b.png" and fr.sub_retry_seed(101, run["beats"][0]["anchors"][0]) == 101


def test_anchor_checks_skip_must_show_and_parts_use_their_own(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path))
    for f in ("ethan_front.png", "marc_front.png", "a1.png"): (tmp_path / f).write_bytes(b"x")
    run = _split_done(store, store.create(beats(2), {}, [], only="all", splits=[1], lock=LOCK), i=1)
    asked = []
    ask = lambda must, frames, **k: asked.append(must) or {"shows": True, "reason": ""}
    res = fr.run_checks(run, 1, "image", str(tmp_path / "a1.png"), _StubDet(), ask, must_skip=fr.ANCHOR_MUST_SKIP)
    ms = next(r for r in res if r["check"] == "must_show")
    assert ms["status"] == "skipped" and asked == []
    fr.run_checks(run, 1, "image", str(tmp_path / "a1.png"), _StubDet(), ask, must_text="Ethan hugs Marc")
    assert asked == ["Ethan hugs Marc"]


def test_check_labels():
    assert [fr.check_label(w) for w in ("image", "video", "anchor0", "part1")] == ["still", "clip", "anchor 1", "part 2"]


# ---- Task 5 fix round 1 ----
def test_every_split_step_comes_before_the_first_render(store):
    r = store.create(beats(3), {}, [], only="all", make_movie=True, splits=[1, 2])
    p = fr.plan(r)
    assert p[:3] == [("split", 1), ("split", 2), ("img", 0)]
    assert [s[0] for s in p].count("split") == 2


def test_splits_from_lock_run_record_or_request():
    flags = [{"beat": 1, "suggest": {"action": "split"}, "accepted": True}]
    assert fr.splits_from("lockid", {"flags": flags}) == ([1], None)
    assert fr.splits_from({"beats": []}, {"flags": flags}) == ([1], None)        # swapped looks: record + lock_id's run
    assert fr.splits_from({"beats": [], "flags": flags}) == ([1], None)
    sp, note = fr.splits_from({"beats": []})                                     # a record without its lock run: said, not silent
    assert sp == [] and "no beat is split" in note
    assert fr.splits_from({"beats": []}, None, [0, 2]) == ([0, 2], None)          # the page chose
    assert fr.splits_from(None) == ([], None)


def test_split_skips_are_reported_for_images_and_videos_runs(store):
    for only in ("images", "videos"):
        r = store.create(beats(3), {}, [], only=only, splits=[0, 2])
        assert fr.split_skips(r) == ["beat 1: split skipped: only Make the movie splits beats",
                                     "beat 3: split skipped: only Make the movie splits beats"]
    b = beats(2); b[1]["video"] = "/out/v.mp4"
    r = store.create(b, {}, [], only="all", splits=[0, 1])
    assert fr.split_skips(r) == ["beat 2: split skipped: the beat already has a clip"]


def test_split_writer_that_would_evict_keeps_the_beat_whole_and_says_why(store):
    run = _split_run(store); run["beats"][0]["seconds"] = 6
    logged = []
    def ask(m): raise RuntimeError("the writer would unload the render model (switch off: Beat splitter may unload the render model)")
    res, errors = fr.split_beat(run, 0, ask, log=lambda msg, lvl="warn": logged.append(msg))
    assert res["whole"] is True
    assert "split failed: kept the beat whole" in logged[-1] and "would unload the render model" in logged[-1]


def test_face_check_passes_the_match_floor_setting(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path))
    for f in ("ethan_front.png", "s.png"): (tmp_path / f).write_bytes(b"x")
    _wp5.set_settings(face_match_floor=0.35, check_pose=False, check_must_show=False)
    det = _StubDet()
    fr.run_checks(_done_run(store, lock=LOCK), 0, "image", str(tmp_path / "s.png"), det, None)
    assert det.floors == [0.35]


# ---- Task 6: lock -> movie as one server chain ----------------------------------------------------------------
from backend import castlock as _cl6
from backend.tests import test_castlock as _tc6

THEN = dict(beats=[dict(prompt=f"scene {i}", motion=f"m{i}", seconds=3) for i in range(5)],
            route={"image": {"model_id": "qwen"}, "video": {"model_id": "h3"}}, cast=["e.png", "m.png"], only="all",
            make_movie=True, title="The film", stitch_partial=False, force=False, sound=False, splits=None)
SPLIT_FLAG = {"id": "f1", "beat": 1, "suggest": {"action": "split"}, "default": True}


def _lock6(store, then=THEN, flags=(SPLIT_FLAG,), stack=None):
    p = _tc6.plan(); looks = _cl6.looks_from_plan(p, ["e.png", "m.png"])
    return store.create_lock(looks, _cl6.public_plan(p), ["e.png", "m.png"], seed=7, stack=stack, unlocked={"s1": 3},
                             flags=list(flags), then=json.loads(json.dumps(then)) if then else None)


def _looks_done(store, rid, bad=False):
    def f(r):
        for k, lk in enumerate(r["beats"]):
            lk.update(files={v: f"{lk['state']}_{v}.png" for v in lk["views"]}, status="error" if (bad and k == 0) else "done")
            if bad and k == 0: lk["error"] = "the render failed"
        _cl6.sync_lock_files(r)
    store.update(rid, f)


class _Hook:
    def __init__(self, store): self.calls = []; self.notes = []; store.on_chain = lambda lock, film, msg, level="info", notes=(): (self.calls.append((lock["id"], film and film["id"], msg, level)), self.notes.extend(notes))


def test_then_starts_film_after_lock_done(store):
    hook = _Hook(store); lk = _lock6(store)
    assert lk["then"]["title"] == "The film" and not lk.get("then_run")
    store.start(lk["id"]); _looks_done(store, lk["id"])
    done = store.finish(lk["id"])
    assert done["status"] == "done" and done["then_run"]
    film = store.get(done["then_run"])
    assert film.get("kind") != "lock" and film["status"] == "queued" and film["title"] == "The film" and film["make_movie"] is True
    assert film["lock_id"] == lk["id"]                                   # the chained run carries the lock id
    assert film["splits"] == [1]                                         # from the lock run's accepted flags (splits_from)
    assert film["lock"]["characters"] and any(s["files"] for c in film["lock"]["characters"] for s in c["states"])   # looks filled in
    assert film["unlocked"] == {"s1": 3} and film["cast"] == ["e.png", "m.png"] and len(film["beats"]) == 5
    assert [c[:2] for c in hook.calls] == [(lk["id"], film["id"])]       # one event naming both runs
    assert film["id"] in hook.calls[0][2] and lk["id"] in hook.calls[0][2]
    # idempotent: finishing / chaining again never makes a second film run
    store.chain_then(lk["id"]); store.finish(lk["id"])
    assert len([r for r in store.all() if r.get("kind") != "lock"]) == 1 and len(hook.calls) == 1


def test_then_split_flags_declined_and_explicit_splits(store):
    lk = _lock6(store, flags=({**SPLIT_FLAG, "accepted": False},)); store.start(lk["id"]); _looks_done(store, lk["id"])
    assert store.get(store.finish(lk["id"])["then_run"])["splits"] == []
    lk = _lock6(store, then={**THEN, "splits": [3]}); store.start(lk["id"]); _looks_done(store, lk["id"])
    assert store.get(store.finish(lk["id"])["then_run"])["splits"] == [3]   # the page's own list wins, as in film_run


def test_then_skipped_on_lock_error(store):
    hook = _Hook(store); lk = _lock6(store)
    store.start(lk["id"]); _looks_done(store, lk["id"], bad=True)
    done = store.finish(lk["id"])
    assert done["status"] == "error" and not done.get("then_run")
    assert "not started" in done["then_skipped"] and "error" in done["then_skipped"]
    assert [r for r in store.all() if r.get("kind") != "lock"] == []
    assert hook.calls[0][1] is None and hook.calls[0][3] == "warn" and "not started" in hook.calls[0][2]
    store.chain_then(lk["id"]); assert len(hook.calls) == 1               # said once


def test_then_skipped_on_lock_cancelled_running_and_queued(store):
    lk = _lock6(store); store.start(lk["id"]); store.request_cancel(lk["id"])
    d = store.finish(lk["id"], cancelled=True)
    assert d["status"] == "cancelled" and "cancelled" in d["then_skipped"] and not d.get("then_run")
    q = _lock6(store); r, was = store.request_cancel(q["id"])               # a queued lock is cancelled at once, never finished
    assert not was and r["status"] == "cancelled" and "cancelled" in r["then_skipped"]


def test_then_survives_restart(store, tmp_path):
    lk = _lock6(store); store.start(lk["id"]); _looks_done(store, lk["id"])
    store.update(lk["id"], lambda r: r.update(status="done", finished=1.0))   # the server died right after the last look
    again = fr.RunStore(str(tmp_path / "film_runs.json")); hook = _Hook(again)
    assert not again.get(lk["id"]).get("then_run")
    again.resume_all()
    t = again.get(lk["id"])["then_run"]
    assert t and again.get(t)["lock_id"] == lk["id"] and len(hook.calls) == 1
    again.resume_all(); fr.RunStore(str(tmp_path / "film_runs.json")).resume_all()
    assert len([r for r in again.all() if r.get("kind") != "lock"]) == 1 and len(hook.calls) == 1   # once


def test_then_skip_is_recorded_on_resume_for_a_lock_that_ended_in_error(store, tmp_path):
    lk = _lock6(store); store.start(lk["id"]); _looks_done(store, lk["id"], bad=True)
    store.update(lk["id"], lambda r: r.update(status="error", error="a look failed", finished=1.0))
    again = fr.RunStore(str(tmp_path / "film_runs.json")); again.resume_all()
    assert "not started" in again.get(lk["id"])["then_skipped"] and not again.get(lk["id"]).get("then_run")


def test_a_retried_lock_that_then_finishes_starts_the_film(store):
    lk = _lock6(store); store.start(lk["id"]); _looks_done(store, lk["id"], bad=True)
    assert store.finish(lk["id"])["then_skipped"]
    store.retry(lk["id"]); assert not store.get(lk["id"]).get("then_skipped")
    store.start(lk["id"]); _looks_done(store, lk["id"])
    d = store.finish(lk["id"])
    assert d["status"] == "done" and d["then_run"] and not d.get("then_skipped")


def test_all_reused_relock_chains_at_once(store):
    looks = _cl6.looks_from_plan(_tc6.plan(), ["e.png", "m.png"])
    for l in looks: l.update(files={v: f"{v}.png" for v in l["views"]}, status="done")
    p = _tc6.plan(); lock = _cl6.public_plan(p); _cl6.sync_lock_files({"beats": looks, "lock": lock})
    r = store.create_lock(looks, lock, ["e.png", "m.png"], flags=[], then=dict(THEN))
    assert r["status"] == "done" and r["then_run"]


def test_a_lock_that_does_not_fit_the_film_is_said_not_started(store):
    hook = _Hook(store); lk = _lock6(store); store.start(lk["id"]); _looks_done(store, lk["id"])
    def bad(r): r["lock"]["characters"][0]["states"][0]["files"] = {}
    store.update(lk["id"], bad)
    d = store.finish(lk["id"])
    assert d["status"] == "done" and not d.get("then_run") and "does not fit" in d["then_skipped"] and hook.calls[0][3] == "warn"


def test_a_film_run_the_store_refuses_is_said_not_started(store):
    lk = _lock6(store, then={**THEN, "only": "nonsense"}); store.start(lk["id"]); _looks_done(store, lk["id"])
    d = store.finish(lk["id"])
    assert not d.get("then_run") and "only must be" in d["then_skipped"]


def test_a_hook_that_raises_never_breaks_finish(store):
    store.on_chain = lambda *a, **k: 1 / 0
    lk = _lock6(store); store.start(lk["id"]); _looks_done(store, lk["id"])
    assert store.finish(lk["id"])["then_run"]


def test_no_then_changes_nothing(store):
    lk = _lock6(store, then=None); store.start(lk["id"]); _looks_done(store, lk["id"])
    d = store.finish(lk["id"])
    assert d["status"] == "done" and not d.get("then_run") and not d.get("then_skipped") and [r for r in store.all() if r.get("kind") != "lock"] == []


def test_set_then_only_while_the_lock_is_going(store):
    lk = _lock6(store, then=None)
    assert store.set_then(lk["id"], dict(THEN))["then"]["title"] == "The film"
    store.start(lk["id"]); _looks_done(store, lk["id"]); d = store.finish(lk["id"])
    assert d["then_run"]
    with pytest.raises(ValueError): store.set_then(lk["id"], dict(THEN))
    f = store.create(beats(1), {}, [])
    with pytest.raises(ValueError): store.set_then(f["id"], dict(THEN))


def test_public_hides_the_stored_film_body_but_says_it_is_waiting(store):
    lk = _lock6(store); p = fr.public(lk)
    assert "then" not in p and p["then_pending"] is True
    store.start(lk["id"]); _looks_done(store, lk["id"]); d = fr.public(store.finish(lk["id"]))
    assert "then" not in d and d["then_pending"] is False and d["then_run"]


def test_chain_carries_notes_to_the_hook(store, monkeypatch):
    hook = _Hook(store)
    monkeypatch.setattr(fr, "splits_from", lambda *a, **k: ([], "no split flags known"))
    lk = _lock6(store, then={**THEN, "notes": ["the movie's own stack was ignored: it uses the cast lock's stack"]})
    store.start(lk["id"]); _looks_done(store, lk["id"]); assert store.finish(lk["id"])["then_run"]
    assert hook.notes == ["the movie's own stack was ignored: it uses the cast lock's stack", "no split flags known"]


def test_set_then_never_replaces_an_existing_then(store):
    lk = _lock6(store)   # already has a then
    with pytest.raises(ValueError, match="already queued"): store.set_then(lk["id"], {**THEN, "title": "other"})
    assert store.get(lk["id"])["then"]["title"] == "The film"


# ---- Task 7: beat adjustments (Try again / Split beat / Patch this beat) --------------------------------------------
import copy as _copy7
from backend import castlock as _cl7

ROUTE7 = {"image": {"model_id": "qwen", "seed": 5}, "video": {"model_id": "h3", "seed": 9}}
LOCK7 = {"version": 1,
         "characters": [{"cast_index": 0, "name": "Ethan", "states": [
             {"id": "nude_flaccid", "label": "nude, flaccid", "kind": "turnaround", "files": {"front": "e_nf_front.png"}},
             {"id": "clothed", "label": "clothed", "kind": "turnaround", "files": {"front": "e_cl_front.png"}}]}],
         "beats": [{"beat": 0, "uses": [{"cast_index": 0, "state": "nude_flaccid"}], "must_show": "Ethan stands nude"},
                   {"beat": 1, "uses": [{"cast_index": 0, "state": "clothed"}], "must_show": "Ethan stands clothed"},
                   {"beat": 2, "uses": [{"cast_index": 0, "state": "clothed"}]}]}
EVERYONE = lambda run: True


def _fname(rid, st):
    if st[0] == "stitch": return f"{rid}-movie.mp4"
    ext = "png" if st[0] in ("img", "anchor", "patchlook") else "mp4"
    return f"{rid}-{st[0]}-{st[1]}" + (f"-{st[2]}" if len(st) > 2 else "") + "." + ext


def _drive(store, rid, fail=None, finish=True):
    """Run a run's plan to the end with stub renders (no GPU). fail: a step kind that fails."""
    store.start(rid)
    for _ in range(200):
        run = store.get(rid); steps = fr.plan(run)
        if not steps: break
        st = steps[0]; store.beat_running(rid, st[1], st)
        if fail and st[0] == fail: store.step_failed(rid, st, "boom"); continue
        store.step_ok(rid, st, "split" if st[0] == "split" else _fname(rid, st), "sent text",
                      checks=("image" if st[0] == "img" else "video", [{"check": "face", "status": "pass", "reason": "ok"}], 1.0)
                      if st[0] in ("img", "vid") else None,
                      split=_sp.clean(SPLIT) if st[0] == "split" else None)
    return store.finish(rid) if finish else store.get(rid)


def _parent(store, n=3, movie=True, **kw):
    r = store.create(beats(n), _copy7.deepcopy(ROUTE7), ["e.png"], only="all", make_movie=movie, **kw)
    return _drive(store, r["id"])


def _ask(store, rid, beat, action, confirm, state=None, visible=EVERYONE, **kw):
    return fr.adjust_request(store, rid, dict(beat=beat, action=action, state=state, confirm=confirm, **kw), visible)


def test_adjust_estimate_queues_nothing(store):
    p = _parent(store)
    before = store.all()
    code, out, run = _ask(store, p["id"], 1, "retry", False)
    assert code == 200 and out["ok"] and run is None
    est = out["estimate"]
    assert est["renders"] == 2 and est["seconds"] > 0 and "re-stitched" in est["text"]
    assert store.all() == before and not store.get(p["id"]).get("adjustments")


def test_adjust_estimate_counts_split_and_refusals(store):
    p = _parent(store)
    est = _ask(store, p["id"], 0, "split", False)[1]["estimate"]
    assert est["steps"] == {"split": 1, "anchor": 3, "part": 2, "join": 1, "stitch": 1} and est["renders"] == 5
    assert "beat must be" in _ask(store, p["id"], 7, "retry", False)[1]["error"]
    assert "action must be" in _ask(store, p["id"], 0, "explode", False)[1]["error"]
    img = _drive(store, store.create(beats(2), {}, [], only="images")["id"])
    assert "Make the movie" in _ask(store, img["id"], 0, "split", False)[1]["error"]
    adj = _ask(store, p["id"], 0, "retry", True)[2]
    assert "adjust film run" in _ask(store, adj["id"], 0, "retry", False)[1]["error"]


def test_adjust_waits_behind_running_parent(store):
    r = store.create(beats(3), _copy7.deepcopy(ROUTE7), [], only="all", make_movie=True)
    store.start(r["id"]); store.step_ok(r["id"], ("img", 0), "s0.png")
    code, out, adj = _ask(store, r["id"], 0, "retry", True)
    assert out["ok"] and adj["kind"] == "adjust" and adj["parent"] == r["id"] and adj["beat"] == 0 and adj["action"] == "retry"
    assert out["ahead"] == 1 and "waits" in out["estimate"]["text"]
    assert store.next_runnable()["id"] == r["id"]          # the adjustment never overtakes its parent
    _drive(store, r["id"], finish=False)
    assert store.next_runnable()["id"] == r["id"]          # still running: still first
    store.finish(r["id"])
    assert store.next_runnable()["id"] == adj["id"]
    e = store.get(r["id"])["adjustments"]
    assert e == [dict(id=adj["id"], beat=0, action="retry", state=None, estimated_s=out["estimate"]["seconds"], actual_s=None,
                      created=adj["created"], status="queued", notes=e[0]["notes"])]


def test_adjust_never_edits_running_plan(store):
    r = store.create(beats(3), _copy7.deepcopy(ROUTE7), [], only="all", make_movie=True)
    store.start(r["id"]); store.step_ok(r["id"], ("img", 0), "s0.png")
    before = store.get(r["id"])
    for action in ("retry", "split"):
        assert _ask(store, r["id"], 0, action, True)[1]["ok"]
    after = store.get(r["id"])
    assert fr.plan(after) == fr.plan(before)
    assert after["beats"] == before["beats"] and after["route"] == before["route"] and after["splits"] == before["splits"]
    assert [a["action"] for a in after["adjustments"]] == ["retry", "split"]


def test_apply_adjustment_keeps_history_and_restitches(store):
    p = _parent(store); old = p["beats"][1]; old_movie = p["movie"]
    code, out, adj = _ask(store, p["id"], 1, "retry", True)
    assert adj["route"]["image"]["seed"] != 5 and adj["route"]["video"]["seed"] != 9     # a new seed
    assert fr.plan(adj) == [("img", 1), ("vid", 1), ("stitch", None)]
    notes = fr.adjust_notes(store.get(adj["id"]), ("img", 1))
    assert any("new seed" in n for n in notes)
    done = _drive(store, adj["id"])
    assert done["status"] == "done" and done["movie"] == f"{adj['id']}-movie.mp4"
    q = store.get(p["id"]); b = q["beats"][1]
    assert b["image"] == f"{adj['id']}-img-1.png" and b["video"] == f"{adj['id']}-vid-1.mp4"
    assert b["checks"]["image"][0]["status"] == "pass" and b["checked"]["image"] == b["image"]
    h = b["history"][0]
    assert h["image"] == old["image"] and h["video"] == old["video"] and h["checks"] == old["checks"]
    assert h["adjustment"] == adj["id"] and h["action"] == "retry" and h["movie"] == old_movie
    assert q["movie"] == done["movie"] and q["beats"][0] == p["beats"][0]          # other beats untouched
    e = q["adjustments"][0]
    assert e["status"] == "done" and e["actual_s"] is not None and e["actual_s"] >= 0
    assert fr.plan(q) == []


def test_apply_adjustment_direct(store):
    p = _parent(store); adj = _ask(store, p["id"], 2, "retry", True)[2]
    a = _drive(store, adj["id"], finish=False)
    a.update(status="done", started=100.0, finished=160.0)
    parent = store.get(p["id"])
    assert fr.apply_adjustment(parent, a) is None
    assert parent["beats"][2]["video"] == a["beats"][2]["video"] and len(parent["beats"][2]["history"]) == 1
    assert parent["adjustments"][0]["actual_s"] == 60 and parent["movie"] == a["movie"]


def test_adjust_on_cancelled_parent_without_movie_no_stitch(store):
    r = store.create(beats(3), _copy7.deepcopy(ROUTE7), [], only="all", make_movie=True)
    store.start(r["id"]); store.step_ok(r["id"], ("img", 0), "s0.png"); store.step_ok(r["id"], ("img", 1), "s1.png")
    store.request_cancel(r["id"]); store.finish(r["id"], cancelled=True)
    assert store.get(r["id"])["status"] == "cancelled" and not store.get(r["id"])["movie"]
    est = _ask(store, r["id"], 0, "retry", False)[1]["estimate"]
    assert "stitch" not in est["steps"]
    adj = _ask(store, r["id"], 0, "retry", True)[2]
    assert fr.plan(adj) == [("img", 0), ("vid", 0)]                 # beats 1 and 2 are not touched
    done = _drive(store, adj["id"])
    assert done["status"] == "done" and not done["movie"]
    q = store.get(r["id"])
    assert q["status"] == "cancelled" and not q["movie"] and q["beats"][0]["video"] == f"{adj['id']}-vid-0.mp4"
    assert q["beats"][1]["image"] == "s1.png" and q["adjustments"][0]["status"] == "done"


def test_adjust_on_error_parent_with_partial_movie_restitches(store):
    r = store.create(beats(3), _copy7.deepcopy(ROUTE7), [], only="all", make_movie=True, stitch_partial=True)
    store.start(r["id"])
    for _ in range(50):
        steps = fr.plan(store.get(r["id"]))
        if not steps: break
        st = steps[0]
        if st == ("vid", 2): store.step_failed(r["id"], st, "boom"); continue
        store.step_ok(r["id"], st, _fname(r["id"], st))
    p = store.finish(r["id"])
    assert p["status"] == "error" and p["movie"] and p["failed"] == [2]
    adj = _ask(store, r["id"], 2, "retry", True)[2]
    assert fr.plan(adj) == [("img", 2), ("vid", 2), ("stitch", None)]
    done = _drive(store, adj["id"])
    q = store.get(r["id"])
    assert q["movie"] == done["movie"] != p["movie"] and q["beats"][2]["status"] == "done" and q["failed"] == []
    assert q["beats"][2]["history"][0]["status"] == "error"


def test_adjust_on_error_parent_without_movie_runs_without_stitch(store):
    r = store.create(beats(2), _copy7.deepcopy(ROUTE7), [], only="all", make_movie=True)
    p = _drive(store, r["id"], fail="vid")
    assert p["status"] == "error" and not p["movie"]
    adj = _ask(store, r["id"], 1, "retry", True)[2]
    assert ("stitch", None) not in fr.plan(adj)
    assert _drive(store, adj["id"])["status"] == "done"


def test_adjust_hidden_parent_404(store, hidden_stack):
    sid = hidden_stack
    p = _parent(store, stack=sid)
    def visible_to(caller): return lambda run: not run.get("stack") or run["stack"] in stacks.unlocked(caller)
    stranger = SimpleNamespace(cookies={})
    for confirm in (False, True):
        code, out, run = _ask(store, p["id"], 0, "retry", confirm, visible=visible_to(stranger))
        assert code == 404 and out == {"ok": False, "error": "no such run"} and run is None
    assert len(store.all()) == 1 and not store.get(p["id"]).get("adjustments")
    owner = fr.step_caller({"unlocked": {sid: stacks.STORE.pin_ver(sid)}})
    code, out, run = _ask(store, p["id"], 0, "retry", True, visible=visible_to(owner))
    assert code == 200 and out["ok"] and run["stack"] == sid          # an adjustment inherits the parent's stack
    assert fr.public(store.get(run["id"]))["stack"] == sid and len(store.get(p["id"])["adjustments"]) == 1
    assert _ask(store, "nope", 0, "retry", False)[0] == 404


def test_adjust_split_renders_the_beat_as_parts(store):
    p = _parent(store)
    adj = _ask(store, p["id"], 0, "split", True)[2]
    assert adj["splits"] == [0] and fr.plan(adj)[0] == ("split", 0) and fr.plan(adj)[-1] == ("stitch", None)
    done = _drive(store, adj["id"])
    b = store.get(p["id"])["beats"][0]
    assert done["status"] == "done" and b["split_state"] == "split" and len(b["parts"]) == 2 and b["video"].endswith("-join-0.mp4")
    assert 0 in store.get(p["id"])["splits"] and b["history"][0]["parts"] is None


def test_adjust_retry_of_a_split_beat_rerenders_its_parts(store):
    p = _parent(store, splits=[0])
    assert p["beats"][0]["split_state"] == "split"
    adj = _ask(store, p["id"], 0, "retry", True)[2]
    assert fr.plan(adj) == [("anchor", 0, 0), ("anchor", 0, 1), ("anchor", 0, 2), ("part", 0, 0), ("part", 0, 1), ("join", 0), ("stitch", None)]


def test_adjust_patch_renders_a_patch_look_then_the_beat(store):
    p = _parent(store, lock=_copy7.deepcopy(LOCK7))
    code, out, _ = _ask(store, p["id"], 0, "patch", False, state="nude_erect")
    assert out["ok"] and out["estimate"]["steps"]["patchlook"] == 1
    adj = _ask(store, p["id"], 0, "patch", True, state="nude_erect")[2]
    pt = adj["patch"]
    assert pt["base_state"] == "nude_flaccid" and pt["base_file"] == "e_nf_front.png" and pt["was_state"] == "nude_flaccid"
    assert "erect" in pt["change"] and pt["prompt"].startswith("mzqv, same man")
    assert fr.plan(adj) == [("patchlook", 0), ("img", 0), ("vid", 0), ("stitch", None)]
    assert fr.patch_request(adj)["refs"] == ["e_nf_front.png"]
    a = store.get(adj["id"]); store.start(adj["id"])
    a = store.step_ok(adj["id"], ("patchlook", 0), "patch.png", "patch sent")
    assert a["patch"]["file"] == "patch.png" and fr.plan(a)[0] == ("img", 0)
    assert _cl7.beat_refs(a["lock"], 0, ["e.png"])[0] == ["patch.png"]           # the beat now uses the patch look
    assert any("patch look" in n for n in fr.adjust_notes(a, ("img", 0)))
    _drive(store, adj["id"])
    q = store.get(p["id"])
    assert _cl7.beat_refs(q["lock"], 0, ["e.png"])[0] == ["patch.png"]
    assert q["beats"][0]["history"][0]["lock_use"] == [{"cast_index": 0, "state": "nude_flaccid"}]
    st = next(s for s in q["lock"]["characters"][0]["states"] if s["id"] == "nude_erect")
    assert st["files"] == {"patch": "patch.png"} and st["kind"] == "patch"


def test_adjust_patch_refusals(store):
    p = _parent(store, lock=_copy7.deepcopy(LOCK7))
    assert "one change" in _ask(store, p["id"], 1, "patch", False, state="underwear")[1]["error"]   # from clothed: an outfit change is a turnaround
    assert "already has a look" in _ask(store, p["id"], 1, "patch", False, state="nude_flaccid")[1]["error"]
    assert "already" in _ask(store, p["id"], 0, "patch", False, state="nude_flaccid")[1]["error"]
    assert "not a state" in _ask(store, p["id"], 0, "patch", False, state="purple")[1]["error"]
    q = _parent(store)
    assert "cast lock" in _ask(store, q["id"], 0, "patch", False, state="nude_erect")[1]["error"]


def test_adjust_resume_does_not_resync_or_rerender(store, tmp_path):
    p = _parent(store); adj = _ask(store, p["id"], 1, "retry", True)[2]
    store.start(adj["id"]); store.step_ok(adj["id"], ("img", 1), "new.png")
    store.beat_running(adj["id"], 1, ("vid", 1))                         # the server stops here
    again = fr.RunStore(str(tmp_path / "film_runs.json"))
    assert adj["id"] in again.resume_all()
    run = again.start(adj["id"])
    assert run["beats"][1]["image"] == "new.png" and fr.plan(run) == [("vid", 1), ("stitch", None)]


def test_cancelled_queued_adjust_changes_nothing(store):
    p = _parent(store); adj = _ask(store, p["id"], 1, "retry", True)[2]
    store.request_cancel(adj["id"])
    q = store.get(p["id"])
    assert q["beats"] == p["beats"] and q["movie"] == p["movie"] and q["adjustments"][0]["status"] == "cancelled"


def test_failed_adjust_changes_nothing_and_says_so(store):
    p = _parent(store); adj = _ask(store, p["id"], 1, "retry", True)[2]
    seen = []
    store.on_adjust = lambda parent, a, msg, level: seen.append((msg, level))
    done = _drive(store, adj["id"], fail="vid")
    q = store.get(p["id"])
    assert done["status"] == "error" and q["beats"] == p["beats"] and q["adjustments"][0]["status"] == "error"
    assert seen and seen[0][1] == "warn" and "unchanged" in seen[0][0]


def test_adjust_step_labels_and_public(store):
    p = _parent(store); adj = _ask(store, p["id"], 1, "retry", True)[2]
    assert fr.step_label(adj, ("img", 1)).startswith("Film: Try again: ")
    assert fr.step_label(adj, ("stitch", None)) == "Film: Try again: stitching the movie"
    pub = fr.public(store.get(adj["id"]))
    assert pub["kind"] == "adjust" and pub["remaining"] == 3 and "unlocked" not in pub


# ---- Task 7 fix round 1 ----
def _error_parent(store, fail_beats=(2,), partial=True):
    r = store.create(beats(3), _copy7.deepcopy(ROUTE7), [], only="all", make_movie=True, stitch_partial=partial)
    store.start(r["id"])
    for _ in range(50):
        steps = fr.plan(store.get(r["id"]))
        if not steps: break
        st = steps[0]
        if st[0] == "vid" and st[1] in fail_beats: store.step_failed(r["id"], st, "boom"); continue
        store.step_ok(r["id"], st, _fname(r["id"], st))
    return store.finish(r["id"])


def test_fixed_error_parent_becomes_done_and_says_so(store):
    p = _error_parent(store)
    assert p["status"] == "error" and p["error"] == "failed beat 3"
    seen = []; store.on_adjust = lambda parent, a, msg, level: seen.append(msg)
    adj = _ask(store, p["id"], 2, "retry", True)[2]; _drive(store, adj["id"])
    q = store.get(p["id"])
    assert q["status"] == "done" and q["error"] is None and q["fixed_by"] == adj["id"] and q["was_error"] == "failed beat 3"
    assert "is now done" in seen[0]


def test_partly_fixed_error_parent_names_the_beats_still_failed(store):
    p = _error_parent(store, fail_beats=(1, 2))
    assert p["error"] == "failed beats 2, 3"
    seen = []; store.on_adjust = lambda parent, a, msg, level: seen.append(msg)
    adj = _ask(store, p["id"], 2, "retry", True)[2]; _drive(store, adj["id"])
    q = store.get(p["id"])
    assert q["status"] == "error" and q["error"] == "failed beat 2" and q["was_error"] == "failed beats 2, 3" and not q.get("fixed_by")
    assert q["failed"] == [1] and "still has an error: failed beat 2" in seen[0]


def test_parent_retry_refused_while_its_adjustment_is_active(store):
    p = _error_parent(store, fail_beats=(1, 2))
    adj = _ask(store, p["id"], 2, "retry", True)[2]
    with pytest.raises(ValueError, match="adjustment of this film run is still queued or running"): store.retry(p["id"])
    store.start(adj["id"])                                                 # running: still refused
    with pytest.raises(ValueError, match="still queued or running"): store.retry(p["id"])
    _drive(store, adj["id"])
    assert store.retry(p["id"])["status"] == "queued"                      # once it ended, retry works again


def test_adjustment_applied_to_an_active_parent_drops_the_movie(store):
    p = _error_parent(store, fail_beats=(1, 2))
    adj = _ask(store, p["id"], 2, "retry", True)[2]
    a = _drive(store, adj["id"], finish=False)
    assert a["movie"]
    store.update(p["id"], lambda r: r.update(status="queued"))            # defence: the parent went back in the queue anyway
    seen = []; store.on_adjust = lambda parent, x, msg, level: seen.append(msg)
    store.finish(adj["id"])
    q = store.get(p["id"])
    assert q["beats"][2]["video"] == a["beats"][2]["video"] and q["movie"] is None and q["status"] == "queued"
    assert q["adjustments"][0]["restitched"] is False and q["beats"][2]["history"][0]["movie"] == p["movie"]
    assert ("stitch", None) in fr.plan(q) and "stitches its movie again" in seen[0]


def test_patch_that_no_longer_applies_ends_with_an_error(store):
    p = _parent(store, lock=_copy7.deepcopy(LOCK7))
    a1 = _ask(store, p["id"], 0, "patch", True, state="nude_erect")[2]
    a2 = _ask(store, p["id"], 0, "patch", True, state="nude_erect")[2]
    _drive(store, a1["id"])
    first = store.get(p["id"])
    seen = []; store.on_adjust = lambda parent, x, msg, level: seen.append((msg, level))
    done = _drive(store, a2["id"])
    assert done["status"] == "error" and "no longer applies" in done["error"] and "already" in done["patch"]["stale"]
    assert "Ethan" not in done["error"]                                     # the event line carries no names
    q = store.get(p["id"])
    assert q["lock"] == first["lock"] and q["beats"] == first["beats"] and q["adjustments"][1]["status"] == "error"
    assert seen[0][1] == "warn" and "no longer applies" in seen[0][0]


# ---- Task 8: what the Production view reads (stages, counts, eta, lock summary, flags, job ids, hidden stacks) ---------
import copy as _copy8

FLAG8 = {"id": "f1", "beat": 1, "kind": "two_body", "reason": "beat 2 has 2 people in contact",
         "suggest": {"action": "split", "label": "Split this beat"}, "default": True, "cast_index": None, "state": None}
LABELS8 = {"cast": "Cast", "looks": "Looks", "script": "Script", "sculpt": "Sculpt", "timeline": "Timeline", "checks": "Checks",
           "movie": "Movie"}


def _ids8(run): return [s["id"] for s in fr.stages(run)]


def _states8(run): return {s["id"]: s["state"] for s in fr.stages(run)}


def _step8(store, rid, n=1):
    """Run the next n steps of a run's plan with stub outputs (no GPU)."""
    for _ in range(n):
        run = store.get(rid); st = fr.plan(run)[0]; store.beat_running(rid, st[1], st)
        store.step_ok(rid, st, "split" if st[0] == "split" else _fname(rid, st), "sent text",
                      split=_sp.clean(SPLIT) if st[0] == "split" else None)
    return store.get(rid)


def test_stages_without_lock_omit_cast_and_looks(store):
    r = store.create(beats(2), {}, [], only="all", make_movie=True)
    assert _ids8(r) == ["script", "timeline", "movie"]                 # no lock: no cast, looks or checks; no split: no sculpt
    lk = store.create(beats(3), {}, ["e.png", "m.png"], only="all", make_movie=True, lock=_copy8.deepcopy(LOCK), splits=[1])
    st = fr.stages(lk)
    assert [s["id"] for s in st] == ["cast", "looks", "script", "sculpt", "timeline", "checks", "movie"]
    assert all(set(s) == {"id", "label", "state"} and s["label"] == LABELS8[s["id"]] for s in st)
    assert _ids8(store.create(beats(1), {}, [], only="images")) == ["script", "timeline"]        # no movie asked
    assert "sculpt" not in _ids8(store.create(beats(2), {}, [], only="images", splits=[0]))       # a split only applies to Make the movie
    _wp5.set_settings(check_beats=False)
    assert "checks" not in _ids8(lk)                                    # checks off: no checks stage
    assert fr.public(lk)["stages"] == fr.stages(lk)


def test_stages_active_is_first_unfinished(store):
    r = store.create(beats(2), {}, ["e.png", "m.png"], only="all", make_movie=True, lock=_copy8.deepcopy(LOCK), splits=[1])
    rid = r["id"]
    assert _states8(r) == {"cast": "done", "looks": "done", "script": "done", "sculpt": "todo", "timeline": "todo",
                           "checks": "todo", "movie": "todo"}           # queued: nothing is going yet
    store.start(rid)
    assert _states8(store.get(rid))["sculpt"] == "active"
    run = _step8(store, rid, 2)                                         # the split, the still of beat 1
    assert fr.plan(run)[0][0] == "anchor" and _states8(run)["sculpt"] == "active" and _states8(run)["timeline"] == "todo"
    run = _step8(store, rid, 3)                                         # the three anchor stills
    s = _states8(run)
    assert s["sculpt"] == "done" and s["timeline"] == "active" and s["checks"] == "todo" and s["movie"] == "todo"
    run = _step8(store, rid, 4)                                         # clip of beat 1, two parts, the join
    s = _states8(run)
    assert fr.plan(run) == [("stitch", None)] and s["timeline"] == "done" and s["checks"] == "done" and s["movie"] == "active"
    assert [x["state"] for x in fr.stages(run)].count("active") == 1
    run = _step8(store, rid, 1); done = store.finish(rid)
    assert done["status"] == "done" and set(_states8(done).values()) == {"done"}
    e = store.create(beats(2), {}, [], only="all", make_movie=True); store.start(e["id"])   # a run that ended in error
    _step8(store, e["id"], 2); st = fr.plan(store.get(e["id"]))[0]; store.step_failed(e["id"], st, "boom")
    _step8(store, e["id"], 1); err = store.finish(e["id"])
    assert err["status"] == "error" and _states8(err) == {"script": "done", "timeline": "todo", "movie": "todo"}


def test_counts_classify_retried_vs_attention(store):
    run = _done_run(store, n=7, lock=LOCK)
    fr.record_checks(run, 0, "video", [PASS], "v.mp4", auto_retry=True)                      # passed
    fr.record_checks(run, 1, "video", [MISS, PASS], "v.mp4", auto_retry=True)                # a miss ...
    fr.record_checks(run, 1, "video", [PASS], "v2.mp4", auto_retry=True)                     # ... then a pass: retried
    fr.record_checks(run, 2, "video", [MISS], "v.mp4", auto_retry=True)
    fr.record_checks(run, 2, "video", [MISS], "v2.mp4", auto_retry=True)                     # missed after the retry: attention
    fr.record_checks(run, 3, "image", [MISS], "s.png", auto_retry=False)                     # auto retry off: attention
    run["beats"][4].update(status="error", error="boom")                                      # failed
    fr.record_checks(run, 5, "video", UNAV, "v.mp4", auto_retry=True)                        # nothing could be checked: not counted
    assert fr.counts(run) == {"passed": 1, "retried": 1, "attention": 2, "failed": 1}         # beat 7: no checks yet
    sp = _split_done(store, _split_run(store, at=0))                                           # a split beat: a part retried then passed
    fr.record_sub_checks(sp, 0, "part", 0, [MISS], "p.mp4", auto_retry=True)
    fr.record_sub_checks(sp, 0, "part", 0, [PASS], "p2.mp4", auto_retry=True)
    assert fr.counts(sp) == {"passed": 0, "retried": 1, "attention": 0, "failed": 0}
    assert fr.public(run)["counts"] == fr.counts(run)


def test_eta_none_before_two_steps(store, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(fr.time, "time", lambda: clock[0])
    rid = store.create(beats(3), {}, [], only="all", make_movie=True)["id"]
    store.start(rid)
    def step(secs):
        st = fr.plan(store.get(rid))[0]; store.beat_running(rid, st[1], st); clock[0] += secs
        store.step_ok(rid, st, _fname(rid, st))
    assert fr.eta_s(store.get(rid)) is None
    step(10)
    assert fr.eta_s(store.get(rid)) is None                             # one step measured: no guess yet
    step(30)
    run = store.get(rid)
    assert run["step_s"] == [10.0, 30.0] and len(fr.plan(run)) == 5
    assert fr.eta_s(run) == 100 and fr.public(run)["eta_s"] == 100      # 5 steps left x median 20 s
    st = fr.plan(run)[0]; store.beat_running(rid, st[1], st); clock[0] += 50; store.step_failed(rid, st, "boom")
    assert store.get(rid)["step_s"] == [10.0, 30.0, 50.0]              # a failed step took time too
    assert fr.eta_s(store.finish(rid)) is None                          # nothing left to wait for


def test_eta_counts_every_kind_of_step_by_itself(store, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(fr.time, "time", lambda: clock[0])
    rid = store.create(beats(3), {}, [], only="all", make_movie=True)["id"]
    store.start(rid)
    def step(secs):
        st = fr.plan(store.get(rid))[0]; store.beat_running(rid, st[1], st); clock[0] += secs
        store.step_ok(rid, st, _fname(rid, st))
    step(10); step(30)
    run = store.get(rid); secs = {"img": 99, "vid": 180, "stitch": 25}                      # what these steps took on this box before
    assert run["step_s"] == [10.0, 30.0] and run["step_k"] == ["img", "img"] and len(fr.plan(run)) == 5
    assert fr.eta_s(run, secs=secs) == 20 + 3 * 180 + 25 == fr.public(run, secs=secs)["eta_s"]      # its own stills count, and two quick stills say nothing about three clips
    step(50); step(200)
    run = store.get(rid); assert fr.eta_s(run, secs=secs) == 2 * 200 + 25                    # its own clip, once there is one
    st = fr.plan(run)[0]; store.beat_running(rid, st[1], st); clock[0] += 50
    assert fr.eta_s(store.get(rid), secs=secs) == 2 * 200 + 25 - 50                          # the time runs down while a clip is being made
    clock[0] += 500; assert fr.eta_s(store.get(rid), secs=secs) == 200 + 25                  # a slow one never takes time off the others
    store.step_failed(rid, st, "boom"); assert store.get(rid)["step_s"][-1] == 550.0 and store.get(rid)["step_k"][-1] == "vid"      # a failed step took time too
    assert fr.eta_s(store.finish(rid), secs=secs) is None                                    # nothing left to wait for


def test_a_film_of_split_beats_does_not_promise_two_minutes():
    """27 December: 35 quick steps and two clips were done and nine clips were to come. The page said "about 2 minutes left"."""
    quick = [38, 29, 26, 25, 29, 29, 26] + [9] * 27; run = dict(status="running", current=None, step_s=[*quick, 187, 171], step_k=["split"] * 6 + ["anchor"] * 28 + ["part"] * 2)
    steps = [("part", 0, 1), ("join", 0), ("part", 1, 0), ("part", 1, 1), ("join", 1), ("vid", 2), ("vid", 3), ("part", 4, 0), ("part", 4, 1), ("join", 4), ("part", 5, 0), ("part", 5, 1), ("join", 5), ("stitch", None)]
    assert 26 * 60 < fr.eta_s(run, steps, {"vid": 170, "part": 170}) < 30 * 60


def test_eta_expects_as_many_second_tries_as_there_were(monkeypatch):
    """A still or clip that misses a check is made once more (auto_retry_checks). When every one of them misses, a film takes nearly twice its steps."""
    on = [True]; monkeypatch.setattr(fr, "_setting", lambda name: {"auto_retry_checks": on[0]}[name])
    beats = [{"anchors": [{"retries": 1, "checks": [MISS]}, {"checks": [PASS]}, {"retries": 1, "checks": [MISS]}], "parts": [{"retries": 1, "checks": [MISS]}, {}]}, {"checks": {}}]
    run = dict(status="running", current=None, step_s=[12, 12, 100], step_k=["anchor", "img", "part"], beats=beats); secs = {"vid": 100, "join": 1, "stitch": 5}
    steps = [("part", 0, 0), ("part", 0, 1), ("join", 0), ("img", 1), ("vid", 1), ("stitch", None)]
    # 3 of 4 were made again. Left: a second try, a part that may need one, joining, a beat that may need one (once: its still or its clip), the movie
    assert fr.eta_s(run, steps, secs) == 100 + 175 + 1 + 21 + 100 + 5
    on[0] = False; assert fr.eta_s(run, steps, secs) == 100 + 100 + 1 + 12 + 100 + 5
    on[0] = True; run["beats"] = [{}, {}]; assert fr.eta_s(run, steps, secs) == 100 + 100 + 1 + 12 + 100 + 5      # nothing was checked yet


def test_lock_summary_from_the_runs_lock(store):
    assert fr.lock_summary(store.create(beats(1), {}, [])) is None
    lk = _copy8.deepcopy(LOCK7)
    lk["characters"][0]["states"].append({"id": "nude_erect", "label": "nude, erect", "kind": "patch", "files": {"patch": "e_ne_patch.png"}})
    lk["beats"][2]["uses"] = [{"cast_index": 0, "state": "nude_erect"}]
    r = store.create(beats(3), {}, ["e.png"], lock=lk)
    assert fr.lock_summary(r) == {"characters": [{"cast_index": 0, "name": "Ethan", "cast_file": "e.png", "states": [
        {"id": "nude_flaccid", "label": "nude, flaccid", "file": "e_nf_front.png", "beats": [0]},
        {"id": "clothed", "label": "clothed", "file": "e_cl_front.png", "beats": [1]},
        {"id": "nude_erect", "label": "nude, erect", "file": "e_ne_patch.png", "beats": [2]}]}]}
    assert fr.public(r)["lock_summary"] == fr.lock_summary(r)


def test_flags_are_copied_from_the_lock_at_creation(store):
    declined = {**FLAG8, "id": "f2", "beat": 0, "kind": "lone_state", "reason": "Ethan, nude appears only in beat 1",
                "suggest": {"action": "keep"}, "accepted": False}
    r = store.create(beats(2), {}, [], flags=[FLAG8, declined, "junk"])
    assert r["flags"] == [{"beat": 1, "kind": "two_body", "reason": "beat 2 has 2 people in contact", "action": "split", "accepted": True},
                          {"beat": 0, "kind": "lone_state", "reason": "Ethan, nude appears only in beat 1", "action": "keep", "accepted": False}]
    assert fr.public(r)["flags"] == r["flags"] and fr.public(store.create(beats(1), {}, []))["flags"] == []
    lk = _lock6(store); store.start(lk["id"]); _looks_done(store, lk["id"])                    # the lock -> movie chain copies them too
    film = store.get(store.finish(lk["id"])["then_run"])
    assert [(f["beat"], f["action"], f["accepted"]) for f in film["flags"]] == [(1, "split", True)]


def test_step_jobs_are_kept_on_beats_anchors_parts_and_the_patch(store):
    r = store.create(beats(2), {}, [], only="all", make_movie=True, splits=[1]); rid = r["id"]
    store.start(rid)
    for _ in range(20):
        run = store.get(rid); steps = fr.plan(run)
        if not steps: break
        st = steps[0]; store.beat_running(rid, st[1], st)
        job = f"{run['job']}.{st[0]}{st[1]}{st[2] if len(st) > 2 else ''}"
        if st == ("vid", 0): store.step_failed(rid, st, "boom", job=job); continue
        store.step_ok(rid, st, "split" if st[0] == "split" else _fname(rid, st), None, job=job,
                      split=_sp.clean(SPLIT) if st[0] == "split" else None)
    run = store.get(rid); j = run["job"]
    assert run["beats"][0]["job_ids"] == {"image": j + ".img0", "video": j + ".vid0"}   # a failed step's job is kept too
    b = run["beats"][1]
    assert [a["job"] for a in b["anchors"]] == [j + ".anchor10", j + ".anchor11", j + ".anchor12"]
    assert [p["job"] for p in b["parts"]] == [j + ".part10", j + ".part11"] and b["job_ids"] == {"video": j + ".join1"}
    pub = fr.public(run)
    assert pub["beats"][1]["job_ids"] == {"video": j + ".join1"} and fr.public(store.create(beats(1), {}, []))["beats"][0]["job_ids"] == {}
    p = _parent(store, lock=_copy7.deepcopy(LOCK7))
    adj = _ask(store, p["id"], 0, "patch", True, state="nude_erect")[2]
    store.start(adj["id"]); store.beat_running(adj["id"], 0, ("patchlook", 0))
    store.step_ok(adj["id"], ("patchlook", 0), "patch.png", "sent", job="film-x.9")
    assert store.get(adj["id"])["patch"]["job"] == "film-x.9"


def test_public_beats_carry_must_show(store):
    r = store.create(beats(3), {}, ["e.png", "m.png"], lock=_copy8.deepcopy(LOCK))
    assert [b["must_show"] for b in fr.public(r)["beats"]] == ["Ethan raises his hand", "Ethan and Marc shake hands", None]
    assert fr.public(r)["adjustments"] == []


def test_an_adjustment_moves_the_old_job_ids_to_history(store):
    p = store.create(beats(2), _copy7.deepcopy(ROUTE7), [], only="all", make_movie=True); store.start(p["id"])
    for _ in range(10):
        steps = fr.plan(store.get(p["id"]))
        if not steps: break
        st = steps[0]; store.beat_running(p["id"], st[1], st); store.step_ok(p["id"], st, _fname(p["id"], st), None, job="old." + st[0])
    store.finish(p["id"])
    adj = _ask(store, p["id"], 0, "retry", True)[2]
    assert adj["beats"][0]["job_ids"] == {}                                     # the adjustment starts the beat afresh
    store.start(adj["id"])
    for _ in range(10):
        steps = fr.plan(store.get(adj["id"]))
        if not steps: break
        st = steps[0]; store.beat_running(adj["id"], st[1], st); store.step_ok(adj["id"], st, _fname(adj["id"], st), None, job="new." + st[0])
    store.finish(adj["id"])
    b = store.get(p["id"])["beats"][0]
    assert b["job_ids"] == {"image": "new.img", "video": "new.vid"} and b["history"][0]["job_ids"] == {"image": "old.img", "video": "old.vid"}


# Review Focus 4: a caller without the cookie never sees check reasons, part prompts or adjustment notes. Every field the
# Task 4-7 reports listed (and Task 8's own) gets a secret; the run must 404 for a stranger (run_visible is the rule
# /api/film/runs/{id} applies) while the owner sees the field, and /api/jobs must blank the run's umbrella and step jobs.
S8 = "zq-secret-Ethan-zq"
F8 = S8 + ".png"
TEXT8 = [   # (which run, path, value)
    # Task 4: checks
    ("film", "beats.0.checks.image", [{"check": "face", "status": "miss", "reason": S8}]),
    ("film", "beats.0.checks.video", [{"check": "must_show", "status": "miss", "reason": S8}]),
    ("film", "beats.0.retry_hint", S8), ("film", "beats.0.rejected.image", F8), ("film", "beats.0.checked.image", F8),
    ("film", "lock.beats.0.must_show", S8), ("film", "beats.0.sent_image", S8), ("film", "beats.0.sent_video", S8),
    # Task 5: parts and anchors
    ("film", "beats.1.parts.0.prompt", S8), ("film", "beats.1.parts.0.motion", S8), ("film", "beats.1.parts.0.must_show", S8),
    ("film", "beats.1.parts.0.sent_video", S8), ("film", "beats.1.parts.0.retry_hint", S8),
    ("film", "beats.1.parts.0.checks", [{"check": "must_show", "status": "miss", "reason": S8}]), ("film", "beats.1.parts.0.rejected", F8),
    ("film", "beats.1.anchors.0.prompt", S8), ("film", "beats.1.anchors.0.sent_image", S8), ("film", "beats.1.anchors.0.retry_hint", S8),
    ("film", "beats.1.anchors.0.checks", [{"check": "face", "status": "miss", "reason": S8}]), ("film", "beats.1.anchors.0.rejected", F8),
    ("film", "beats.1.own_image", F8), ("film", "beats.1.checked.part0", F8), ("film", "beats.1.checked.anchor0", F8),
    # Task 6: the lock -> movie chain
    ("lock", "then_skipped", S8), ("lock", "then.notes", [S8]), ("lock", "flags.0.reason", S8),
    # Task 7: adjustments
    ("adjust", "patch.prompt", S8), ("adjust", "patch.change", S8), ("adjust", "patch.sent", S8), ("adjust", "patch.name", S8),
    ("adjust", "patch.label", S8), ("adjust", "patch.file", F8), ("adjust", "patch.base_file", F8), ("adjust", "patch.state", S8),
    ("adjust", "patch.base_state", S8), ("adjust", "patch.was_state", S8), ("adjust", "patch.stale", S8),
    ("adjust", "adjust_notes", [S8]), ("adjust", "state", S8), ("adjust", "beats.0.prompt", S8), ("adjust", "beats.0.motion", S8),
    ("film", "adjustments.0.notes", [S8]), ("film", "adjustments.0.state", S8), ("film", "was_error", S8),
    ("film", "beats.0.history.0.sent_image", S8), ("film", "beats.0.history.0.sent_video", S8), ("film", "beats.0.history.0.retry_hint", S8),
    ("film", "beats.0.history.0.checks", {"image": [{"check": "face", "status": "miss", "reason": S8}]}),
    ("film", "beats.0.history.0.parts", [{"prompt": S8}]), ("film", "beats.0.history.0.anchors", [{"prompt": S8}]),
    ("film", "beats.0.history.0.lock_warning", S8), ("film", "beats.0.history.0.error", S8),
    ("film", "beats.0.history.0.image", F8), ("film", "beats.0.history.0.video", F8), ("film", "beats.0.history.0.made_image", F8),
    ("film", "beats.0.history.0.made_video", F8), ("film", "beats.0.history.0.movie", F8), ("film", "beats.0.history.0.own_image", F8),
    # Task 8: what the Production view adds (flags, lock summary, must_show per beat) and the beat's own prompts
    ("film", "flags.0.reason", S8), ("film", "lock.characters.0.name", S8), ("film", "lock.characters.0.states.0.label", S8),
    ("film", "beats.0.prompt", S8), ("film", "beats.0.motion", S8), ("film", "title", S8),
]
FILES8 = [   # (which run, path) of every file a run refers to: a run without a stack is hidden by any one of them
    ("film", "cast.0"), ("film", "movie"), ("film", "beats.0.image"), ("film", "beats.0.video"), ("film", "beats.0.made_image"),
    ("film", "beats.0.made_video"), ("film", "beats.0.rejected.image"), ("film", "beats.0.checked.image"),
    ("film", "lock.characters.0.states.0.files.front"), ("film", "beats.1.anchors.0.image"), ("film", "beats.1.anchors.0.rejected"),
    ("film", "beats.1.parts.0.video"), ("film", "beats.1.parts.0.rejected"), ("film", "beats.1.own_image"),
    ("film", "beats.1.checked.part0"), ("film", "beats.0.history.0.image"), ("film", "beats.0.history.0.video"),
    ("film", "beats.0.history.0.made_image"), ("film", "beats.0.history.0.made_video"), ("film", "beats.0.history.0.movie"),
    ("film", "beats.0.history.0.own_image"), ("film", "beats.0.history.0.rejected.image"),
    ("film", "beats.0.history.0.anchors.0.image"), ("film", "beats.0.history.0.parts.0.video"),
    ("adjust", "patch.file"), ("adjust", "patch.base_file"), ("lock", "beats.0.files.front"),
]


def _put8(obj, path, val):
    keys = [int(k) if k.isdigit() else k for k in path.split(".")]
    for k in keys[:-1]:
        if isinstance(obj, dict) and not isinstance(obj.get(k), (dict, list)): obj[k] = {}
        obj = obj[k]
    obj[keys[-1]] = val


def _runs8(store, stack=None):
    """A finished film run with every structure filled (lock, split beat, flags, history, an adjustment), its patch
    adjustment and a lock run with a waiting movie, all in `stack`."""
    p = store.create(beats(3), _copy7.deepcopy(ROUTE7), ["e.png"], only="all", make_movie=True, lock=_copy7.deepcopy(LOCK7),
                     splits=[1], stack=stack, flags=[FLAG8])
    _drive(store, p["id"])
    _drive(store, _ask(store, p["id"], 0, "retry", True)[2]["id"])                       # beat 0 gets a history entry
    adj = _ask(store, p["id"], 0, "patch", True, state="nude_erect")[2]
    lk = _lock6(store, stack=stack)
    store.update(lk["id"], lambda r: r["beats"][0].setdefault("files", {}).update(front="look.png"))
    p = store.get(p["id"])
    p["beats"][0]["history"][0].update(parts=[{"prompt": "x", "video": "h.mp4"}], anchors=[{"prompt": "y", "image": "h.png"}])
    store.update(p["id"], lambda r: r.update(p))
    return {"film": store.get(p["id"]), "adjust": store.get(adj["id"]), "lock": store.get(lk["id"])}


def _jobs8(run, text):
    """The umbrella job and one step job of a run, as _job_open / _job_note / _film_job_set leave them."""
    return [dict(id=run["job"], kind="film", prompt=text, phase=text, error=text, file=None, stack=run.get("stack"), status="running"),
            dict(id=run["job"] + ".1234", kind="video", prompt=text, file="out1.mp4", error=text, stack=run.get("stack"), status="error",
                 sent={"prompt": text, "refs": [text], "notes": ["check retry: added the must-show hint", text]})]


def _store8(store, run):
    store.update(run["id"], lambda r: (r.clear(), r.update(_copy8.deepcopy(run))))


@pytest.mark.parametrize("which,path,value", TEXT8, ids=[f"{w}:{p}" for w, p, _ in TEXT8])
def test_hidden_stack_text_never_reaches_a_stranger(store, hidden_stack, which, path, value):
    sid = hidden_stack
    run = _runs8(store, stack=sid)[which]
    _put8(run, path, value); _store8(store, run)
    assert not fr.run_visible(run, set())                       # /api/film/runs/{id} and /runs: 404 / left out for a stranger
    assert fr.run_visible(run, {sid})                           # the owner sees the run ...
    assert (S8 in json.dumps(fr.public(run))) == (path != "then.notes")   # ... with the field in it (`then` is never public)
    for j in _jobs8(run, S8):                                   # /api/jobs: the run's umbrella and step jobs
        assert fr.job_hidden(j, set(), store.hidden_jobs(set()))
        assert S8 not in json.dumps(fr.blank_job(dict(j)))
        assert not fr.job_hidden(j, {sid}, store.hidden_jobs({sid}))


@pytest.mark.parametrize("which,path", FILES8, ids=[f"{w}:{p}" for w, p in FILES8])
def test_a_run_with_only_a_hidden_file_is_hidden_with_its_jobs(store, hidden_stack, which, path):
    sid = hidden_stack                                           # the run has no stack: only "a.png" sits in the hidden stack
    runs = _runs8(store)
    assert all(fr.run_visible(r, set()) for r in runs.values())
    run = runs[which]; _put8(run, path, "a.png"); _store8(store, run)
    assert not fr.run_visible(run, set()) and fr.run_visible(run, {sid})
    assert all(fr.run_visible(r, set()) for k, r in runs.items() if k != which)
    for j in _jobs8(run, S8):
        assert j["stack"] is None and fr.job_hidden(j, set(), store.hidden_jobs(set()))
        assert S8 not in json.dumps(fr.blank_job(dict(j)))
        assert not fr.job_hidden(j, {sid}, store.hidden_jobs({sid}))


def test_jobs_hidden_blanks_check_reasons(store, hidden_stack):
    sid = hidden_stack
    reason = "his hand is at his side (Ethan)"
    in_stack = store.create(beats(1), {}, [], stack=sid)
    by_file = store.create(beats(1), {}, ["a.png"])                       # no stack: its cast picture is hidden
    seen = store.create(beats(1), {}, ["b.png"])
    for r in (in_stack, by_file):
        for j in _jobs8(r, reason):
            v = fr.blank_job(dict(j)) if fr.job_hidden(j, set(), store.hidden_jobs(set())) else j
            assert v["hidden"] is True and v["sent"] is None and v["prompt"] == "" and v["file"] is None
            assert reason not in json.dumps(v) and v["error"] == "(hidden)"
            assert v.get("phase") == "(hidden)" or j["kind"] != "film"
    for j in _jobs8(seen, reason):                                        # a run the stranger may see keeps its text
        assert not fr.job_hidden(j, set(), store.hidden_jobs(set()))
    plain = dict(id="img-123", kind="image", prompt=reason, file="z.png", stack=None)
    assert not fr.job_hidden(plain, set(), store.hidden_jobs(set()))      # not a film job
    assert fr.job_run(in_stack["job"] + ".55") == in_stack["job"] and fr.job_run(in_stack["job"]) == in_stack["job"]
    assert fr.job_run("img-123") is None and fr.job_run(None) is None
    assert store.hidden_jobs(set()) == {in_stack["job"], by_file["job"]} and store.hidden_jobs({sid}) == set()
    assert store.hidden_jobs(set(), only={seen["job"]}) == set() and store.hidden_jobs(set(), only={by_file["job"]}) == {by_file["job"]}


def test_stages_of_a_done_run_stay_done_when_its_files_are_deleted(store, tmp_path, monkeypatch):
    r = store.create(beats(2), {}, [], only="all", make_movie=True)
    done = _drive(store, r["id"])
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path))                  # the stills and clips were deleted since
    assert done["status"] == "done" and fr.plan(done) and set(_states8(done).values()) == {"done"}


# ---- Task F: final-review fixes -----------------------------------------------------------------------------------
from types import SimpleNamespace as _NSF


def test_identity_swap_is_a_face_miss_not_skipped(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path)); (tmp_path / "ethan_front.png").write_bytes(b"x")
    _wp.set_settings(check_pose=False, check_must_show=False)
    res = fr.run_checks(_done_run(store, lock=LOCK), 0, "image", str(tmp_path / "s.png"), _StubDet(sim=0.12), None)
    assert res[0]["status"] == "miss" and res[0]["reason"] == "a face was found but it is not Ethan: 0.12"


def test_no_face_at_all_is_still_skipped(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path)); (tmp_path / "ethan_front.png").write_bytes(b"x")
    _wp.set_settings(check_pose=False, check_must_show=False)
    res = fr.run_checks(_done_run(store, lock=LOCK), 0, "image", str(tmp_path / "s.png"), _StubDet(sim=None), None)
    assert res[0]["status"] == "skipped" and res[0]["reason"] == "no face found"


def test_pose_settings_reach_the_detector(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path))
    _wp.set_settings(check_face=False, check_must_show=False, pose_kp_conf=0.5, pose_merge_px=12, pose_merge_shared=4)
    det = _StubDet()
    fr.run_checks(_done_run(store, lock=LOCK), 0, "image", str(tmp_path / "s.png"), det, None)
    assert det.pose_opts == {"kp_conf": 0.5, "merge_px": 12, "merge_shared": 4}


def test_model_load_time_is_not_counted_against_the_budget(store, tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path)); (tmp_path / "ethan_front.png").write_bytes(b"x")
    _wp.set_settings(check_face=False, check_pose=False)
    res = fr.run_checks(_done_run(store, lock=LOCK), 0, "image", str(tmp_path / "s.png"), _StubDet(),
                        lambda m, f, **k: {"shows": True, "reason": "ok", "_load_s": 30.0, "_evicted_s": 2.0})
    r = res[0]
    assert r["load_s"] == 30.0 and r["evicted_s"] == 2.0 and r["ms_model"] == 32000
    from backend import checks as _ck
    assert not _ck.over_budget([{"ms": 40000, "ms_model": 32000}], 20) and _ck.over_budget([{"ms": 40000}], 20)


def test_public_says_whether_auto_retry_is_on(store):
    _wp.set_settings(auto_retry_checks=False); r = store.create(beats(1), {}, [])
    assert fr.public(r)["auto_retry"] is False
    _wp.set_settings(auto_retry_checks=True); assert fr.public(r)["auto_retry"] is True


# lock -> movie chain: staleness
def _fp_lock(store, then, idea="the idea", cast=("e.png", "m.png")):
    p = _tc6.plan(); p["fingerprint"] = _cl6.fingerprint(list(cast), THEN["beats"], idea, p)
    looks = _cl6.looks_from_plan(p, ["e.png", "m.png"])
    lk = store.create_lock(looks, _cl6.public_plan(p), ["e.png", "m.png"], seed=7, flags=[], then=json.loads(json.dumps(then)))
    store.start(lk["id"]); _looks_done(store, lk["id"]); return lk


def test_chain_starts_when_the_film_is_unchanged(store):
    lk = _fp_lock(store, {**THEN, "idea": "the idea", "lock_cast": ["e.png", "m.png"]})
    d = store.finish(lk["id"]); assert d["then_run"] and not d.get("then_skipped")


def test_chain_skips_a_movie_whose_beats_changed_after_the_lock(store):
    hook = _Hook(store)
    bs = json.loads(json.dumps(THEN["beats"])); bs[1]["prompt"] = "a different scene"
    lk = _fp_lock(store, {**THEN, "beats": bs, "idea": "the idea"})
    d = store.finish(lk["id"])
    assert not d.get("then_run") and fr.STALE_THEN in d["then_skipped"] and "beat 2" in d["then_skipped"]
    assert [r for r in store.all() if r.get("kind") != "lock"] == [] and hook.calls[0][3] == "warn"


def test_chain_skips_on_changed_idea_or_cast_and_ignores_idea_from_old_pages(store):
    d = store.finish(_fp_lock(store, {**THEN, "idea": "another idea"})["id"])
    assert "the idea" in d["then_skipped"]
    d = store.finish(_fp_lock(store, {**THEN, "idea": "the idea", "lock_cast": ["e.png", "x.png"]})["id"])
    assert "cast picture 2" in d["then_skipped"]
    d = store.finish(_fp_lock(store, dict(THEN))["id"])   # no idea in the body (an older page): only beats / cast compared
    assert d["then_run"]


def test_then_staleness_beat_count_and_no_fingerprint():
    p = _cl6.public_plan(_tc6.plan())   # 5 beats, no fingerprint
    assert fr.then_staleness(p, {"beats": THEN["beats"][:3]}).startswith(fr.STALE_THEN)
    assert fr.then_staleness(p, {"beats": THEN["beats"]}) is None


def _then_parse(d):
    return _NSF(beats=d["beats"], title=d.get("title", ""), make_movie=d.get("make_movie", False), only=d.get("only", "all"),
                stitch_partial=False, force=False, splits=d.get("splits"), stack=d.get("stack"))


def test_then_body_direct():
    seen = {}
    inputs = lambda f: (seen.setdefault("stack", f.stack), (["e.png"], {"image": {}}, False))[1]
    body = {**THEN, "stack": "other", "lock": "abc", "idea": "the idea", "lock_cast": [{"label": "", "file": "e.png"}]}
    out, bad = fr.then_body(body, "s1", _then_parse, inputs, lambda c: [x["file"] for x in c])
    assert bad is None and seen["stack"] == "s1" and out["idea"] == "the idea" and out["lock_cast"] == ["e.png"]
    assert out["cast"] == ["e.png"] and len(out["beats"]) == 5 and len(out["notes"]) == 2
    # queued behind a running lock (/then): a body whose beat count differs from the plan is refused
    lock = _cl6.public_plan(_tc6.plan())
    out, bad = fr.then_body({**THEN, "beats": THEN["beats"][:4]}, None, _then_parse, inputs, lambda c: c, lock=lock)
    assert out is None and fr.STALE_THEN in bad["error"] and "5 beats" in bad["error"]
    out, bad = fr.then_body(dict(THEN), None, _then_parse, inputs, lambda c: c, lock=lock)
    assert bad is None and out["idea"] is None and out["lock_cast"] is None
    # refusals from parse / inputs / the cast pass through
    assert fr.then_body(THEN, None, lambda d: 1 / 0, inputs, lambda c: c)[1]["ok"] is False
    assert fr.then_body(THEN, None, _then_parse, lambda f: {"ok": False, "error": "pick a video generator"}, lambda c: c)[1]["error"] == "pick a video generator"
    assert "cast" in fr.then_body({**THEN, "lock_cast": [1]}, None, _then_parse, inputs, lambda c: 1 / 0)[1]["error"]


# Split beat that falls back to whole: said on the parent's entry and on the beat
def test_adjust_split_that_falls_back_says_so_on_the_parent(store):
    p = _parent(store); adj = _ask(store, p["id"], 0, "split", True)[2]
    store.start(adj["id"])
    for _ in range(50):
        steps = fr.plan(store.get(adj["id"]))
        if not steps: break
        st = steps[0]; store.beat_running(adj["id"], st[1], st)
        if st[0] == "split":
            b = store.get(adj["id"])["beats"][0]
            store.step_ok(adj["id"], st, "split", None, split=dict(_sp.fallback(b), why="it lasts 3 s, too short"))
        else: store.step_ok(adj["id"], st, _fname(adj["id"], st), "sent")
    store.finish(adj["id"])
    q = store.get(p["id"]); e = q["adjustments"][0]
    assert e["split_whole"] == "it lasts 3 s, too short" and any("kept whole" in n for n in e["notes"])
    assert q["beats"][0]["split_state"] == "whole" and q["beats"][0]["split_why"] == "it lasts 3 s, too short"


def test_patch_stale_reason_reaches_the_parent_entry(store):
    p = _parent(store); adj = _ask(store, p["id"], 0, "retry", True)[2]
    store.update(adj["id"], lambda r: r.update(action="patch", patch={"state": "nope", "cast_index": 0}))
    store.start(adj["id"])
    e = store.get(p["id"])["adjustments"][0]
    assert e.get("stale") and store.get(adj["id"])["patch"]["stale"] == e["stale"]


# Adjust runs: a crash between finish() and _adjusted() is applied once on resume
def test_adjust_applied_once_after_a_crash_before_it_was_applied(store, tmp_path):
    p = _parent(store); adj = _ask(store, p["id"], 1, "retry", True)[2]
    store._adjusted, real = (lambda rid: None), store._adjusted   # the server dies right after finish()
    _drive(store, adj["id"])
    assert store.get(adj["id"])["status"] == "done" and not store.get(adj["id"]).get("applied")
    again = fr.RunStore(str(tmp_path / "film_runs.json")); seen = []
    again.on_adjust = lambda parent, a, msg, level: seen.append(msg)
    again.resume_all()
    q = again.get(p["id"]); a = again.get(adj["id"])
    assert a["applied"] and a["reported"] and len(q["beats"][1]["history"]) == 1 and len(seen) == 1
    again.resume_all(); fr.RunStore(str(tmp_path / "film_runs.json")).resume_all()
    assert len(again.get(p["id"])["beats"][1]["history"]) == 1 and len(seen) == 1   # once


def test_adjust_error_reported_once_on_resume(store, tmp_path):
    p = _parent(store); adj = _ask(store, p["id"], 1, "retry", True)[2]
    store._adjusted = lambda rid: None
    _drive(store, adj["id"], fail="vid")
    again = fr.RunStore(str(tmp_path / "film_runs.json")); seen = []
    again.on_adjust = lambda parent, a, msg, level: seen.append(level)
    again.resume_all(); again.resume_all()
    assert seen == ["warn"] and again.get(p["id"])["adjustments"][0]["status"] == "error"


def test_stills_older_than_the_lock_looks_are_rendered_again(store, tmp_path, monkeypatch):
    import os, time as _t
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path))
    for n in ("old.png", "old.mp4", "look.png", "new.png"): (tmp_path / n).write_bytes(b"x")
    now = _t.time()
    os.utime(tmp_path / "old.png", (now - 100, now - 100)); os.utime(tmp_path / "look.png", (now - 50, now - 50))
    os.utime(tmp_path / "new.png", (now - 10, now - 10))
    lk = {"characters": [{"cast_index": 0, "name": "A", "states": [{"id": "clothed", "files": {"front": "look.png"}}]}], "beats": []}
    beats = [dict(prompt="a", image="old.png", video="old.mp4"), dict(prompt="b", image="new.png")]
    _wp.set_settings(rerender_before_lock=True)
    r = store.create(beats, {}, ["c.png"], make_movie=True, lock=lk)
    assert r["beats"][0]["image"] is None and r["beats"][0]["video"] is None and "before the cast lock" in r["beats"][0]["stale_note"]
    assert r["beats"][1]["image"] == "new.png"
    _wp.set_settings(rerender_before_lock=False)
    r = store.create(beats, {}, ["c.png"], make_movie=True, lock=lk)
    assert r["beats"][0]["image"] == "old.png"
    _wp.set_settings(rerender_before_lock=True)


# ---- Task 2 (omt-show): pure redaction functions ----
def _full_item(tag):
    return dict(prompt=f"P{tag}", negative=f"N{tag}", negative_prompt=f"NP{tag}", motion=f"M{tag}", sent=dict(p=f"S{tag}"),
                sent_image=dict(p=f"SI{tag}"), sent_video=dict(p=f"SV{tag}"), req=dict(p=f"R{tag}"), draft=dict(p=f"D{tag}"),
                then=dict(p=f"T{tag}"), must_show=f"MS{tag}", retry_hint=f"RH{tag}", file=f"f{tag}.png", title=f"title{tag}",
                line=f"line{tag}", checks=[dict(label="face", ok=False)])


def _fixture_run():
    b = _full_item("b"); b["adjust_notes"] = "AN"
    b["anchors"] = [_full_item("a")]; b["parts"] = [_full_item("p")]
    h = _full_item("h"); h["anchors"] = [_full_item("ha")]; h["parts"] = [_full_item("hp")]
    b["history"] = [h]
    return dict(id="r1", kind="adjust", adjust_notes="note", then=dict(x="BODY"), draft=dict(x="D"),
                patch=dict(prompt="pp", change="cc", sent=dict(a="ss"), name="n", label="l", job="j1"),
                adjustments=[dict(beat=0, notes="why", status="done")], beats=[b], title="T", flags=["x"])


def _all_text(o):
    return json.dumps(o)


def test_redact_job_clears_prompt_sent_req():
    j = dict(id="j", prompt="secret", sent=dict(a="secret"), req=dict(a="secret"), negative="secret", file="a.png", status="done", model="m")
    r = fr.redact_job(j)
    assert r["prompt"] == "" and r["negative"] == "" and r["sent"] is None and r["req"] is None
    assert r["file"] == "a.png" and r["model"] == "m" and r["prompts_hidden"] is True
    assert "secret" not in json.dumps(r)


def test_redact_run_beats_anchors_parts_history_patch():
    r = fr.redact_run(_fixture_run())
    txt = _all_text(r)
    for tag in ("P", "N", "NP", "M", "S", "SI", "SV", "R", "D", "T", "MS", "RH"):
        for t in "bahp":
            assert f'"{tag}{t}"' not in txt and f'"{tag}h{t}"' not in txt
    assert "BODY" not in txt and '"pp"' not in txt and '"cc"' not in txt and '"ss"' not in txt and '"why"' not in txt and '"note"' not in txt
    b = r["beats"][0]
    assert b["prompt"] == "" and b["must_show"] == "" and b["sent_image"] is None and b["draft"] is None and b["then"] is None
    assert b["anchors"][0]["prompt"] == "" and b["anchors"][0]["sent_image"] is None
    assert b["parts"][0]["motion"] == "" and b["parts"][0]["sent_video"] is None
    assert b["history"][0]["parts"][0]["prompt"] == "" and b["history"][0]["anchors"][0]["sent_image"] is None
    assert r["adjust_notes"] == "" and r["then"] is None and r["draft"] is None
    assert r["patch"]["prompt"] == "" and r["patch"]["change"] == "" and r["patch"]["sent"] is None
    assert r["patch"]["name"] == "n" and r["patch"]["label"] == "l" and r["patch"]["job"] == "j1"
    assert r["adjustments"][0]["notes"] == "" and r["adjustments"][0]["status"] == "done"
    assert r["title"] == "T" and r["flags"] == ["x"] and r["prompts_hidden"] is True
    assert b["title"] == "titleb" and b["line"] == "lineb" and b["file"] == "fb.png" and b["checks"] == [dict(label="face", ok=False)]
    assert b["anchors"][0]["file"] == "fa.png"


def test_redact_lock_run_drafts():
    looks = [dict(cast_index=0, name="Ann", state="clothed", label="Clothed", kind="turnaround", desc="DESC", base_desc="BASE",
                  change="CHG", sent=dict(front="SENTTEXT"), files=dict(front="f.png"), status="done", views=["front"])]
    run = dict(id="L", kind="lock", beats=looks, draft=dict(a="DRAFT"), then=dict(b="THEN"), looks_done=1)
    r = fr.redact_run(run)
    txt = _all_text(r)
    for s in ("DESC", "BASE", "CHG", "SENTTEXT", "DRAFT", "THEN"): assert s not in txt
    lk = r["beats"][0]
    assert lk["desc"] == "" and lk["base_desc"] == "" and lk["change"] == "" and lk["sent"] is None
    assert lk["name"] == "Ann" and lk["label"] == "Clothed" and lk["files"] == dict(front="f.png") and lk["status"] == "done"
    assert r["prompts_hidden"] is True and r["looks_done"] == 1
    assert "desc" in fr.LOCK_TEXT_FIELDS


def test_redact_event_flagged_only():
    e = dict(t=1, msg="beat 2: prompt was \"quoted text\"", quotes_prompt=True, level="info")
    r = fr.redact_event(e)
    assert r["msg"] == "rewrote the prompt" and r["prompts_hidden"] is True and r["level"] == "info"
    plain = dict(t=1, msg="started", level="info")
    assert fr.redact_event(plain)["msg"] == "started"
    assert fr.redact_event(dict(plain, quotes_prompt=False))["msg"] == "started"


def test_redact_lib_clears_prompt():
    r = fr.redact_lib(dict(file="a.png", prompt="secret", model="m", stack=None))
    assert r["prompt"] == "" and r["file"] == "a.png" and r["model"] == "m" and r["prompts_hidden"] is True


def test_redact_does_not_mutate_input():
    run = _fixture_run(); before = copy.deepcopy(run)
    fr.redact_run(run); assert run == before
    j = dict(prompt="x", sent=dict(a=1)); jb = copy.deepcopy(j)
    out = fr.redact_job(j); assert j == jb and out is not j
    e = dict(msg="m", quotes_prompt=True); eb = copy.deepcopy(e)
    fr.redact_event(e); assert e == eb
    l = dict(prompt="x"); fr.redact_lib(l); assert l == dict(prompt="x")


def test_debug_unlock_does_not_open_stacks():
    # the stack blanking comes first; redaction after it must leave the blanked job exactly as it was (never restore text)
    j = dict(id="film-x.1", file="a.png", prompt="secret", sent=dict(a="secret"), error="boom", phase="Ann", status="running")
    blanked = fr.blank_job(dict(j))
    after = fr.redact_job(blanked)
    assert {k: v for k, v in after.items() if k != "prompts_hidden"} == blanked
    assert "secret" not in json.dumps(after) and after["hidden"] is True and after["file"] is None


def test_redact_lock_plan_inside_film_and_adjust_runs():
    lk = {"characters": [{"name": "Ann", "states": [{"id": "clothed", "desc": "XDESC", "change": "YCHG", "label": "Clothed"}]}], "beats": [{"beat": 0, "uses": []}]}
    for run in (dict(id="f", kind="film", lock=lk, beats=[]), dict(id="a", kind="adjust", lock=lk, patch=dict(prompt="pp", change="c2"), beats=[])):
        r = fr.redact_run(run); t = json.dumps(r)
        assert "XDESC" not in t and "YCHG" not in t and "c2" not in t
        st = r["lock"]["characters"][0]["states"][0]
        assert st["desc"] == "" and st["change"] == "" and st["label"] == "Clothed" and r["lock"]["characters"][0]["name"] == "Ann"


def test_redact_flags_reason_cleared():
    flags = [dict(kind="split", beat=1, reason="Ann in DESCTEXT", decision="accept")]
    for kind in ("lock", "film"):
        r = fr.redact_run(dict(id="x", kind=kind, flags=flags, beats=[]))
        assert r["flags"][0]["reason"] == "" and r["flags"][0]["kind"] == "split" and r["flags"][0]["beat"] == 1 and r["flags"][0]["decision"] == "accept"
        assert "DESCTEXT" not in json.dumps(r)
    assert flags[0]["reason"] == "Ann in DESCTEXT"


def test_redact_must_show_check_reason_only():
    ms = {"check": "must_show", "status": "miss", "score": None, "reason": "no SENTENCE shown", "detail": "SENTENCE", "frames": [], "ms": 0}
    fc = {"check": "face", "status": "miss", "score": 0.4, "reason": "face differs", "frames": [], "ms": 0}
    run = dict(id="r", kind="film", beats=[dict(title="t", checks={"image": [ms, fc], "video": []}, history=[dict(checks={"image": [dict(ms)]})])])
    r = fr.redact_run(run); t = json.dumps(r)
    assert "SENTENCE" not in t
    c = r["beats"][0]["checks"]["image"]
    assert c[0]["reason"] == "" and c[0]["detail"] == "" and c[0]["status"] == "miss" and c[0]["check"] == "must_show"
    assert c[1]["reason"] == "face differs" and c[1]["score"] == 0.4
