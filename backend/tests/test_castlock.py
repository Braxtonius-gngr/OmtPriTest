import os
import pytest
from backend import castlock as cl, filmrun as fr


@pytest.fixture(autouse=True)
def no_out_dir(monkeypatch):
    monkeypatch.setattr(fr, "OUT_DIR", None)   # a recorded file counts as present


def raw_plan():
    """Ethan (0): clothed in beats 0-1, pants_down_erect in 2-3, nude_erect only in 4.
    Max (1): clothed only in 1, nude_erect only in 2."""
    return dict(
        characters=[dict(cast_index=0, name="Ethan", states=[dict(id="clothed", desc="grey t-shirt and denim shorts"),
                                                             dict(id="pants_down_erect", desc="denim shorts; grey t-shirt still on"),
                                                             dict(id="nude_erect")]),
                    dict(cast_index=1, name="Max", states=[dict(id="clothed", desc="black jeans"), dict(id="nude_erect")])],
        beats=[dict(beat=0, features=[0], uses=[dict(cast_index=0, state="clothed")]),
               dict(beat=1, features=[0, 1], uses=[dict(cast_index=0, state="clothed"), dict(cast_index=1, state="clothed")]),
               dict(beat=2, features=[0, 1], uses=[dict(cast_index=0, state="pants_down_erect"), dict(cast_index=1, state="nude_erect")]),
               dict(beat=3, features=[0], uses=[dict(cast_index=0, state="pants_down_erect")]),
               dict(beat=4, features=[0], uses=[dict(cast_index=0, state="nude_erect")])])


TEXTS = ["Ethan walks in", "Ethan meets Max", "Ethan takes Max from behind", "Ethan alone", "Ethan rests"]
NAMES = ["Ethan", "Max"]


def plan():
    return cl.assign_kinds(cl.normalise(raw_plan(), 5))


def one_person(states, uses_by_beat):
    """A one-person plan: states = [id or (id, desc)], uses_by_beat = [state id per beat]."""
    sts = [dict(id=x) if isinstance(x, str) else dict(id=x[0], desc=x[1]) for x in states]
    r = dict(characters=[dict(cast_index=0, name="E", states=sts)],
             beats=[dict(beat=i, uses=[dict(cast_index=0, state=u)]) for i, u in enumerate(uses_by_beat)])
    return cl.assign_kinds(cl.normalise(r, len(uses_by_beat)))


# ---- vocabulary ----
def test_state_ids_follow_the_vocabulary():
    assert cl.parse_state("nude_erect") == ("nude", "erect")
    assert cl.parse_state("pants_down_semi_erect") == ("pants_down", "semi_erect")
    assert cl.parse_state("clothed_2") == ("clothed_2", None)
    for bad in ("naked", "clothed_erect", "underwear_flaccid", "nude_hard", "clothed_7", ""):
        assert cl.parse_state(bad) is None, bad
    assert cl.state_label("nude_semi_erect") == "nude, semi-erect"   # v4 caption term


def test_labels_come_from_the_vocabulary_not_the_writer():
    r = raw_plan(); r["characters"][0]["states"][1]["label"] = "pants_down_erect"
    assert cl.normalise(r, 5)["characters"][0]["states"][1]["label"] == "pants down, erect"


# ---- validator ----
def test_valid_plan_passes():
    assert cl.validate(plan(), 5, 2, TEXTS, NAMES) == []


def test_empty_plan_fails():
    for raw in ({}, {"characters": [], "beats": []}, {"characters": [{"cast_index": 0, "states": []}], "beats": []}):
        errs = cl.validate(cl.normalise(raw, 2), 2, 1, ["Ethan walks", "Ethan sits"], ["Ethan"])
        assert errs and "empty" in errs[0], raw


def test_a_character_the_writer_left_out_fails():
    """'Ethan kisses Max' with no Max anywhere in the plan must fail (Max would get no reference)."""
    r = dict(characters=[dict(cast_index=0, name="Ethan", states=[dict(id="clothed")])],
             beats=[dict(beat=0, uses=[dict(cast_index=0, state="clothed")])])
    errs = cl.validate(cl.normalise(r, 1), 1, 2, ["Ethan kisses Max"], NAMES)
    assert any("beat 0 features cast_index 1 (Max) but gives no state" in e for e in errs)
    assert cl.validate(cl.normalise(r, 1), 1, 2, ["Ethan kisses Max"]) == []   # without the cast names it cannot know


def test_unknown_state_id_is_rejected():
    r = raw_plan(); r["characters"][0]["states"][0]["id"] = "naked"
    assert any("unknown state id 'naked'" in e for e in cl.validate(cl.normalise(r, 5), 5, 2))


def test_every_featured_character_needs_a_state():
    r = raw_plan(); r["beats"][1]["uses"] = [dict(cast_index=0, state="clothed")]
    r["characters"][1]["states"][0]["id"] = "clothed"; r["beats"][2]["uses"].append(dict(cast_index=1, state="clothed"))
    assert any("beat 1 features cast_index 1" in e for e in cl.validate(cl.normalise(r, 5), 5, 2))


def test_a_character_named_in_the_beat_text_counts_as_featured():
    r = raw_plan(); r["beats"][1].update(features=[0], uses=[dict(cast_index=0, state="clothed")])
    p = cl.normalise(r, 5)
    assert not any("beat 1 features" in e for e in cl.validate(p, 5, 2))
    assert any("beat 1 features cast_index 1" in e for e in cl.validate(p, 5, 2, TEXTS))


def test_every_state_must_be_used():
    r = raw_plan(); r["characters"][0]["states"].append(dict(id="underwear"))
    assert any("'underwear' of Ethan is never used" in e for e in cl.validate(cl.normalise(r, 5), 5, 2))


def test_at_most_six_states_per_person():
    ids = ["clothed", "clothed_2", "underwear", "shirt_off", "pants_down", "nude", "nude_erect"]
    r = dict(characters=[dict(cast_index=0, name="E", states=[dict(id=x) for x in ids])],
             beats=[dict(beat=i, uses=[dict(cast_index=0, state=x)]) for i, x in enumerate(ids)])
    assert any("7 states; at most 6" in e for e in cl.validate(cl.normalise(r, 7), 7, 1))


def test_cast_index_out_of_range_non_integer_and_unknown_use():
    r = raw_plan(); r["characters"][1]["cast_index"] = 3
    assert any("cast_index 3 is not in the cast" in e for e in cl.validate(cl.normalise(r, 5), 5, 2))
    r = raw_plan(); r["characters"][1]["cast_index"] = "1"
    assert any("cast_index '1' is not an integer" in e for e in cl.validate(cl.normalise(r, 5), 5, 2))
    r = raw_plan(); r["beats"][0]["uses"] = [dict(cast_index=0.0, state="clothed")]
    assert any("not an integer" in e for e in cl.validate(cl.normalise(r, 5), 5, 2))
    r = raw_plan(); r["beats"][0]["uses"] = [dict(cast_index=0, state="nude")]
    assert any("unknown state 'nude'" in e for e in cl.validate(cl.normalise(r, 5), 5, 2))


def test_beats_outside_the_film_and_duplicate_beats_are_reported():
    r = raw_plan(); r["beats"].append(dict(beat=9, uses=[]))
    assert any("beats [9] do not exist" in e for e in cl.validate(cl.normalise(r, 5), 5, 2))
    r = raw_plan(); r["beats"].append(dict(beat=1, uses=[dict(cast_index=0, state="nude_erect")]))
    p = cl.normalise(r, 5)
    assert any("beats [1] are listed more than once" in e for e in cl.validate(p, 5, 2))
    assert p["beats"][1]["uses"][0]["state"] == "clothed"   # the first entry wins


def test_two_states_with_the_same_look_are_rejected():
    r = raw_plan(); r["characters"][0]["states"].append(dict(id="clothed_2", desc="Grey t-shirt and denim shorts"))
    r["beats"][3]["uses"] = [dict(cast_index=0, state="clothed_2")]
    assert any("'clothed' and 'clothed_2' are the same look" in e for e in cl.validate(cl.normalise(r, 5), 5, 2))


def test_normalise_reserves_the_verifier_fields():
    p = plan()
    b = p["beats"][0]; s = p["characters"][0]["states"][0]
    assert b["checks"] == [] and b["retries"] == 0 and b["must_show"] == "" and b["needs_attention"] is False
    assert s["checks"] == [] and s["retries"] == 0 and s["needs_attention"] is False


# ---- planner rule: one term only, nearest base ----
def kinds(p): return {(c["cast_index"], s["id"]): (s["kind"], s["base_state"], s["change"], s["beats"]) for c in p["characters"] for s in c["states"]}


def test_lone_state_one_clothing_term_away_becomes_a_patch():
    k = kinds(plan())
    assert k[(0, "clothed")][0] == "turnaround" and k[(0, "pants_down_erect")][0] == "turnaround"
    assert k[(0, "nude_erect")] == ("patch", "pants_down_erect", "fully nude", [4])   # dress-only, same body
    assert k[(1, "clothed")][0] == "turnaround"      # lone, but nothing to patch from
    assert k[(1, "nude_erect")][0] == "turnaround"   # clothed -> nude, erect is two terms


def test_body_only_patch_wording():
    k = kinds(one_person(["nude_flaccid", "nude_semi_erect"], ["nude_flaccid", "nude_flaccid", "nude_semi_erect"]))
    assert k[(0, "nude_semi_erect")][:3] == ("patch", "nude_flaccid", "his penis is now semi-erect")


def test_nearest_base_wins_body_only_over_dress_only():
    k = kinds(one_person(["pants_down_erect", "nude_flaccid", "nude_erect"],
                         ["pants_down_erect", "pants_down_erect", "nude_flaccid", "nude_flaccid", "nude_erect"]))
    assert k[(0, "nude_erect")][:3] == ("patch", "nude_flaccid", "his penis is now erect")


def test_body_added_to_the_same_clothing_is_a_patch_of_last_resort():
    k = kinds(one_person(["nude", "nude_erect"], ["nude", "nude", "nude_erect"]))
    assert k[(0, "nude_erect")][:2] == ("patch", "nude")


def test_two_term_jumps_and_outfit_changes_from_clothed_stay_turnarounds():
    assert kinds(one_person(["clothed", "nude_flaccid"], ["clothed", "clothed", "nude_flaccid"]))[(0, "nude_flaccid")][0] == "turnaround"
    assert kinds(one_person(["clothed", "pants_down_flaccid"], ["clothed", "clothed", "pants_down_flaccid"]))[(0, "pants_down_flaccid")][0] == "turnaround"
    assert kinds(one_person(["clothed", "underwear"], ["clothed", "clothed", "underwear"]))[(0, "underwear")][0] == "turnaround"
    assert kinds(one_person(["pants_down_erect", "nude_flaccid"], ["pants_down_erect", "pants_down_erect", "nude_flaccid"]))[(0, "nude_flaccid")][0] == "turnaround"


def test_a_state_that_needs_side_views_is_never_a_patch():
    r = raw_plan(); r["characters"][0]["states"][2]["needs_views"] = True
    assert kinds(cl.assign_kinds(cl.normalise(r, 5)))[(0, "nude_erect")][0] == "turnaround"


# ---- wording ----
def test_pants_down_wording_keeps_the_garment_on_the_legs():
    st = dict(id="pants_down_flaccid", label="pants down, flaccid", desc="blue shorts; white t-shirt still on")
    assert cl.state_phrase(st) == ("still wearing white t-shirt, but his blue shorts are pulled down to mid-thigh and still on his legs, "
                                   "waistband stretched across his thighs, not removed; penis exposed, flaccid")
    assert cl.dress_change("pants_down", "", None).startswith("his pants are pulled down to mid-thigh")


def test_shirt_off_wording():
    assert cl.dress_change("shirt_off", "blue jeans", None) == "shirtless, wearing only blue jeans"
    assert cl.dress_change("shirt_off", "", None) == "shirtless"


def test_patch_prompt_names_the_base_outfit_and_what_stays():
    assert cl.patch_prompt("his penis is now erect", "blue shorts; white t-shirt still on") == (
        "mzqv, same man, same face, same body and proportions, same skin, same blue shorts and white t-shirt. "
        "Change only: his penis is now erect. Keep the pose, shoes, background and everything else exactly as in the picture.")
    # a change to nude drops the base outfit and the shoes, and uses the v4.1 caption order (state word second)
    for base in (None, "jeans", "grey t-shirt removed, wearing jeans"):
        p = cl.patch_prompt("fully nude", base)
        assert p.startswith("mzqv, nude, same man, same face")
        assert "jeans" not in p and "shoes" not in p and "bare feet" in p and "flaccid" not in p   # no body facts nobody gave


def test_turnaround_prompt_labels_the_references_and_keeps_the_trigger_first():
    st = dict(id="pants_down_erect", label="pants down, erect", desc="denim shorts; grey t-shirt still on")
    p1 = cl.turnaround_prompt("Ethan", st, "front")
    assert p1.startswith("mzqv, Image 1 is Ethan. Full-body photo of the man from image 1, still wearing grey t-shirt, but his denim shorts "
                         "are pulled down to mid-thigh and still on his legs")
    assert "Image 2" not in p1
    p2 = cl.turnaround_prompt("Ethan", st, "back", first_file="a.png")
    assert p2.startswith("mzqv, Image 1 is Ethan. Image 2 is Ethan, pants down, erect (front view).")
    assert "Back view" in p2 and "exactly as in image 2" in p2 and "(front)" not in p2


# ---- estimator ----
def test_estimate_counts_3_per_turnaround_and_1_per_patch():
    e = cl.estimate(plan(), render_s=60)
    assert (e["turnarounds"], e["patches"], e["renders"]) == (4, 1, 13) and e["seconds"] == 780
    assert "4 full turnarounds + 1 patch, about 13 renders" in e["text"]
    assert cl.estimate(plan(), full_views=True, render_s=60)["renders"] == 17


def test_estimate_skips_looks_already_made():
    e = cl.estimate(plan(), render_s=60, have=lambda ci, sid: (ci, sid) == (0, "clothed"))
    assert e["renders"] == 10 and e["reused"] == 1


def test_measured_render_seconds_from_jobs_and_fallback():
    job = lambda dt, model=cl.MODEL, size="1024x1024", steps=30: dict(kind="image", status="done", model=model, size=size, steps=steps, started=0, finished=dt)
    jobs = [job(40), job(44), job(50), job(8, steps=12), job(500, size="512x512"), job(30, model="zimage")]
    assert cl.measured_render_seconds(jobs) == 44
    assert cl.measured_render_seconds(jobs[:2]) == 120.0
    assert cl.measured_render_seconds([]) == 120.0


# ---- the lock run on the film run store ----
@pytest.fixture
def store(tmp_path):
    return fr.RunStore(str(tmp_path / "film_runs.json"))


def lock_run(store, cast=("e.png", "m.png")):
    p = plan(); looks = cl.looks_from_plan(p, list(cast))
    return store.create_lock(looks, cl.public_plan(p), list(cast), seed=7)


def test_looks_put_turnarounds_before_patches():
    looks = cl.looks_from_plan(plan(), ["e.png", "m.png"])
    assert [(l["cast_index"], l["state"], l["kind"]) for l in looks] == [
        (0, "clothed", "turnaround"), (0, "pants_down_erect", "turnaround"), (1, "clothed", "turnaround"),
        (1, "nude_erect", "turnaround"), (0, "nude_erect", "patch")]
    assert looks[0]["views"] == ["front", "three_quarter", "back"] and looks[4]["views"] == ["patch"]
    assert looks[4]["base_desc"] == "denim shorts; grey t-shirt still on"


def test_lock_run_plans_one_step_per_render_and_conditions_views(store):
    r = lock_run(store)
    assert r["kind"] == "lock" and len(fr.plan(r)) == 13
    q = cl.look_request(r, 0)
    assert q["view"] == "front" and q["refs"] == ["e.png"] and q["size"] == cl.TURN_SIZE
    r = store.step_ok(r["id"], ("look", 0), "f.png", q["prompt"])
    assert r["beats"][0]["files"] == {"front": "f.png"} and r["beats"][0]["status"] == "pending"
    assert r["lock"]["characters"][0]["states"][0]["files"] == {"front": "f.png"}
    q = cl.look_request(r, 0)
    assert q["view"] == "three_quarter" and q["refs"] == ["e.png", "f.png"]
    assert "Image 2 is Ethan, clothed (front view)." in q["prompt"]
    assert q["seed"] == 7 + 1 and fr.step_label(r, ("look", 0)).startswith("Cast lock: look 1/5 Ethan clothed")


def test_patch_waits_for_its_base_and_is_one_edit_from_it(store):
    r = lock_run(store)
    assert ("look", 4) in fr.plan(r)
    for f in ("a.png", "b.png", "c.png"):
        r = store.step_ok(r["id"], ("look", 1), f)
    q = cl.look_request(r, 4)
    assert q["refs"] == ["a.png"] and q["size"] is None
    assert q["prompt"] == cl.patch_prompt("fully nude") and "denim" not in q["prompt"]   # nude keeps nothing of the base outfit
    r = store.step_failed(r["id"], ("look", 1), "boom")
    assert ("look", 4) not in fr.plan(r)


def test_lock_run_finishes_done_and_resume_keeps_made_views(store):
    r = lock_run(store)
    r = store.start(r["id"])
    for _ in range(2): r = store.step_ok(r["id"], ("look", 0), f"v{_}.png")
    store.beat_running(r["id"], 0, ("look", 0))
    assert store.resume_all() == [r["id"]]
    r = store.get(r["id"])
    assert r["beats"][0]["files"] == {"front": "v0.png", "three_quarter": "v1.png"} and r["beats"][0]["interrupts"] == 1
    assert cl.next_view(r["beats"][0]) == "back"
    while fr.plan(r):
        st = fr.plan(r)[0]; r = store.step_ok(r["id"], st, f"x{r['done_steps']}.png")
    r = store.finish(r["id"])
    assert r["status"] == "done" and fr.public(r)["looks_done"] == 5 and fr.public(r)["renders_done"] == 13


def test_lock_run_retry_and_cancel_like_film_runs(store):
    r = lock_run(store); store.start(r["id"])
    r = store.step_failed(r["id"], ("look", 2), "oom")
    r, was = store.request_cancel(r["id"]); assert was
    r = store.finish(r["id"]); assert r["status"] == "cancelled"
    r = store.retry(r["id"])
    assert r["status"] == "queued" and r["beats"][2]["status"] == "pending"


def _finish(store, r):
    while fr.plan(r):
        st = fr.plan(r)[0]; r = store.step_ok(r["id"], st, f"x{r['done_steps']}.png")
    return r


def test_relock_reuses_unchanged_looks(store):
    r = _finish(store, lock_run(store))
    looks = cl.looks_from_plan(plan(), ["e.png", "m2.png"])   # Max's picture changed
    reused = cl.reuse_from(r, looks)
    assert sorted(looks[i]["state"] for i in reused) == ["clothed", "nude_erect", "pants_down_erect"]
    assert all(looks[i]["cast_index"] == 0 for i in reused)


def test_a_patch_is_not_reused_when_its_base_outfit_changed(store):
    r = _finish(store, lock_run(store))
    rp = raw_plan(); rp["characters"][0]["states"][1]["desc"] = "black jeans; red shirt still on"
    looks = cl.looks_from_plan(cl.assign_kinds(cl.normalise(rp, 5)), ["e.png", "m.png"])
    reused = {(looks[i]["cast_index"], looks[i]["state"]) for i in cl.reuse_from(r, looks)}
    assert (0, "pants_down_erect") not in reused and (0, "nude_erect") not in reused and (0, "clothed") in reused


def test_an_all_reused_relock_is_done_at_once(store):
    looks = cl.looks_from_plan(plan(), ["e.png", "m.png"])
    for lk in looks: lk.update(files={v: f"{v}.png" for v in lk["views"]}, status="done")
    r = store.create_lock(looks, cl.public_plan(plan()), ["e.png", "m.png"])
    assert r["status"] == "done" and fr.plan(r) == []


# ---- staleness ----
def test_staleness_hash_and_what_changed():
    beats = [dict(prompt=t) for t in TEXTS]
    lock = cl.public_plan(plan()); lock["fingerprint"] = cl.fingerprint(["e.png", "m.png"], beats, "idea", lock)
    s = cl.staleness(lock, ["e.png", "m.png"], beats, "idea")
    assert s["stale"] is False and s["hash"] == lock["fingerprint"]["hash"]
    s = cl.staleness(lock, ["e.png", "m9.png"], beats, "idea")
    assert s["stale"] and s["changed"]["cast"] == [1] and not s["reanalyse"]
    assert s["redo"] == [dict(cast_index=1, state="clothed"), dict(cast_index=1, state="nude_erect")]
    b2 = [dict(b) for b in beats]; b2[3]["prompt"] = "Ethan alone, now nude"
    s = cl.staleness(lock, ["e.png", "m.png"], b2, "idea")
    assert s["stale"] and s["changed"]["beats"] == [3] and s["reanalyse"] and s["redo"] == []
    assert cl.staleness(lock, ["e.png", "m.png"], beats, "another idea")["changed"]["idea"]
    swapped = [b["uses"] for b in lock["beats"]]; swapped[0] = [dict(cast_index=0, state="pants_down_erect")]
    assert cl.staleness(lock, ["e.png", "m.png"], beats, "idea", uses=swapped)["changed"]["uses"]
    assert not cl.staleness(lock, ["e.png", "m.png"], beats, "idea", uses=[b["uses"] for b in lock["beats"]])["stale"]


def test_adding_a_person_needs_a_new_analysis():
    beats = [dict(prompt=t) for t in TEXTS]
    lock = cl.public_plan(plan()); lock["fingerprint"] = cl.fingerprint(["e.png", "m.png"], beats, "idea", lock)
    s = cl.staleness(lock, ["e.png", "m.png", "z.png"], beats, "idea")
    assert s["stale"] and s["reanalyse"] and s["changed"]["cast_count"] and s["changed"]["new_people"] == [2]
    assert dict(cast_index=2, state=None) in s["redo"]


# ---- applying the lock to film beats (label_refs) and the uses fallback ----
def made_lock():
    p = cl.public_plan(plan())
    for c in p["characters"]:
        for s in c["states"]:
            s["files"] = {"patch": f"{c['cast_index']}_{s['id']}.png"} if s["kind"] == "patch" else {v: f"{c['cast_index']}_{s['id']}_{v}.png" for v in cl.VIEWS}
    return cl.film_lock(p)


def test_beat_refs_give_state_files_and_the_labelled_legend():
    lk = made_lock()
    files, roles = cl.beat_refs(lk, 2, ["e.png", "m.png"])
    assert files == ["0_pants_down_erect_front.png", "1_nude_erect_front.png"]
    assert roles == ["Ethan, pants down, erect (front view)", "Max, nude, erect (front view)"]
    out = fr.label_refs("mzqv, he takes him from behind", roles, "qwen-edit")
    assert out == "mzqv, Image 1 is Ethan, pants down, erect (front view). Image 2 is Max, nude, erect (front view). he takes him from behind"
    assert cl.beat_refs(lk, 4, ["e.png"]) == (["0_nude_erect.png"], ["Ethan, nude, erect"])   # a patch: no view words, never "(patch)"
    vroles = fr.ref_roles({"kind": "i2v", "refs": True, "comfy": {"graph": "h3ref"}}, len(files), "video", roles)
    assert fr.label_refs("they move", vroles, "video-ref").startswith("Reference 1 is the first frame. Reference 2 is Ethan, pants down")


def test_beats_without_uses_fall_back_to_the_cast():
    lk = made_lock(); lk["beats"][0]["uses"] = []
    assert cl.beat_refs(lk, 0, ["e.png", "m.png"]) is None
    assert cl.beat_refs(None, 0, ["e.png"]) is None
    assert cl.beat_refs(lk, 99, ["e.png"]) is None


def test_a_missing_state_file_warns_and_never_falls_back_to_another_picture(monkeypatch, tmp_path):
    lk = made_lock()
    (tmp_path / "0_pants_down_erect_front.png").write_bytes(b"x")
    monkeypatch.setattr(fr, "OUT_DIR", str(tmp_path))   # Max's nude look is not there
    warn = []
    files, roles = cl.beat_refs(lk, 2, ["e.png", "m.png"], warnings=warn)
    assert files == ["0_pants_down_erect_front.png"] and "m.png" not in files
    assert warn == ["Max, nude, erect: the look's picture is missing, so no reference was sent for him"]
    assert cl.beat_refs(lk, 4, ["e.png"], warnings=[]) == ([], [])   # uses but no file: empty, not the cast fallback


def test_lock_errors_for_unknown_uses_and_unfinished_looks():
    lk = made_lock()
    assert cl.lock_errors(lk) == []
    lk["beats"][0]["uses"] = [dict(cast_index=0, state="underwear")]
    lk["beats"][1]["uses"] = [dict(cast_index=3, state="clothed")]
    lk["characters"][1]["states"][1]["files"] = {}
    errs = cl.lock_errors(lk)
    assert any("'underwear', which Ethan does not have" in e for e in errs)
    assert any("cast_index 3" in e for e in errs)
    assert any("Max 'nude_erect' has no picture yet" in e for e in errs)


def test_proper_names_get_no_article_but_roles_do():
    assert fr.legend(["lead", "Ethan, nude (front view)"], "qwen-edit") == "Image 1 is the lead. Image 2 is Ethan, nude (front view)."


def test_fallback_plan_is_one_clothed_state_per_person_and_valid():
    p = cl.fallback_plan(3, ["Ethan", "Max"], ["Ethan walks", "the room", "Max sits"])
    assert [b["uses"] for b in p["beats"]] == [[dict(cast_index=0, state="clothed")],
                                               [dict(cast_index=0, state="clothed"), dict(cast_index=1, state="clothed")],
                                               [dict(cast_index=1, state="clothed")]]
    assert p["characters"][0]["states"][0]["desc"] == "the clothes he wears in image 1"
    assert cl.validate(p, 3, 2, ["Ethan walks", "the room", "Max sits"], ["Ethan", "Max"]) == []


# ---- review flags ----
def test_flags_and_decisions():
    p = plan()
    fl = cl.flags(p, ["e.png", "m.png"], TEXTS)
    by = {(f["kind"], f.get("state"), f.get("cast_index")) for f in fl}
    assert ("lone_state_patch", "nude_erect", 0) in by
    assert ("lone_state", "clothed", 1) in by and ("lone_state", "nude_erect", 1) in by
    assert any(f["kind"] == "two_body_lone_state" and f["beat"] == 2 for f in fl)
    patch = next(f for f in fl if f["kind"] == "lone_state_patch")
    assert patch["default"] is True and "1 render" in patch["suggest"]["label"]
    applied = cl.apply_decisions(p, fl, {patch["id"]: False})
    assert next(f for f in applied if f["id"] == patch["id"])["accepted"] is False
    assert kinds(p)[(0, "nude_erect")][0] == "turnaround"
    assert cl.estimate(p, render_s=60)["renders"] == 15
    fl2 = cl.flags(cl.assign_kinds(cl.normalise(raw_plan(), 5)), ["e.png"], TEXTS)
    assert any(f["kind"] == "missing_ref" and f["cast_index"] == 1 for f in fl2)


def test_pants_down_bottoms_do_not_repeat_pulled_down():
    assert cl.dress_change("pants_down", "blue shorts pulled down; white t-shirt still on", "flaccid").startswith(
        "still wearing white t-shirt, but his blue shorts are pulled down to mid-thigh")


# ---- app-side rules kept pure here (empty cast slots, unfinished locks, hidden cast) ----
def test_an_empty_cast_slot_is_refused_and_positions_are_kept():
    assert cl.cast_slots(["/out/a.png", "b.png?x=1"]) == ["a.png", "b.png"]
    with pytest.raises(ValueError, match="cast slot 1 is empty"):
        cl.cast_slots(["", "b.png"])
    lock = cl.public_plan(plan()); lock["fingerprint"] = cl.fingerprint(cl.cast_slots(["/out/e.png", "m.png"]), [], "i", lock)
    assert cl.staleness(lock, cl.cast_slots(["e.png", "/out/m.png"]), [], "i")["stale"] is False   # /check and run agree


def test_only_a_finished_lock_can_be_used():
    assert cl.lock_refusal({"kind": "lock", "status": "done"}) is None
    for st in ("queued", "running", "error", "cancelled"):
        assert "not finished (" + st + ")" in cl.lock_refusal({"kind": "lock", "status": st})
    assert cl.lock_refusal({"status": "done"}) == "no such cast lock"
    assert cl.lock_refusal(None) == "no such cast lock"


def test_a_hidden_cast_hides_the_analyse_job():
    hid = {"secret.png": {"s9"}}
    look = lambda f: hid.get(f, set())
    assert cl.analyse_job_stack(None, ["a.png", "secret.png"], look) == ("s9", True)
    assert cl.analyse_job_stack("s1", ["a.png"], look) == ("s1", False)
    assert cl.analyse_job_stack(None, ["a.png"], look) == (None, False)


# ---- Task 5: split flags follow the visible setting; the estimate counts split beats ----
from backend import writerprompts as _wp5


def test_split_flag_default_follows_setting():
    _wp5.set_settings(split_two_person=False)
    fl = cl.flags(plan(), ["e.png", "m.png"], TEXTS)
    sp = [f for f in fl if f["kind"] == "two_body_lone_state"]
    assert sp and all(f["default"] is False and f["suggest"]["action"] == "split" for f in sp)
    _wp5.set_settings(split_two_person=True)
    sp = [f for f in cl.flags(plan(), ["e.png", "m.png"], TEXTS) if f["kind"] == "two_body_lone_state"]
    assert sp and all(f["default"] is True for f in sp)
    applied = cl.apply_decisions(plan(), cl.flags(plan(), ["e.png", "m.png"], TEXTS), {})
    assert fr.accepted_splits(applied) == sorted({f["beat"] for f in sp})


def test_two_body_flag_for_contact_between_two_people():
    r = raw_plan()   # two more beats where both people wear their shared clothed look (no lone look there)
    r["beats"].append(dict(beat=5, features=[0, 1], uses=[dict(cast_index=0, state="clothed"), dict(cast_index=1, state="clothed")]))
    r["beats"].append(dict(beat=6, features=[0, 1], uses=[dict(cast_index=0, state="clothed"), dict(cast_index=1, state="clothed")]))
    p = cl.assign_kinds(cl.normalise(r, 7))
    texts = TEXTS + ["Ethan hugs Max tightly", "Ethan and Max stand apart and talk"]
    fl = cl.flags(p, ["e.png", "m.png"], texts, split_default=True)
    tb = [f for f in fl if f["kind"] == "two_body"]
    assert [f["beat"] for f in tb] == [5]                       # contact named; beat 6 names none
    assert tb[0]["suggest"]["action"] == "split" and tb[0]["default"] is True
    assert not any(f["kind"] == "two_body" and f["beat"] in (1, 2) for f in fl)   # already flagged as two_body_lone_state


def test_estimate_counts_anchor_stills_and_clips_for_split_beats():
    p = plan()
    base = cl.estimate(p, render_s=60)
    assert base["split_beats"] == 0 and base["film_stills"] == 5 and base["film_clips"] == 5
    fl = [{"beat": 2, "suggest": {"action": "split"}, "accepted": True}, {"beat": 1, "suggest": {"action": "split"}, "accepted": False}]
    e = cl.estimate(p, render_s=60, flags=fl)
    assert e["split_beats"] == 1 and e["film_stills"] == 5 - 1 + 3 and e["film_clips"] == 5 - 1 + 2
    assert e["renders"] == base["renders"] and "1 split beat" in e["text"]
