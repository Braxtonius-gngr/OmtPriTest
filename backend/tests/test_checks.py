from backend import checks

KEYS = {"check", "status", "score", "reason", "frames", "ms"}


def test_frame_times(): assert checks.frame_times(4.0) == [0.0, 2.0, 3.95]
def test_frame_times_short_never_negative():
    assert min(checks.frame_times(0.02)) >= 0.0 and min(checks.frame_times(0)) >= 0.0
def test_face_pass(): assert checks.judge_face({"Ethan": 0.61, "Marc": 0.52}, 0.40)["status"] == "pass"
def test_face_miss_names_who():
    r = checks.judge_face({"Ethan": 0.61, "Marc": 0.21}, 0.40)
    assert r["status"] == "miss" and "Marc" in r["reason"] and "Ethan" not in r["reason"]
def test_face_no_face_is_skipped():
    r = checks.judge_face({"Ethan": None}, 0.40)
    assert r["status"] == "skipped" and "no face" in r["reason"]
def test_face_no_face_never_retries():
    r = checks.judge_face({"Ethan": None, "Marc": None}, 0.40)
    assert r["status"] == "skipped" and "no face found" in r["reason"]
    assert checks.outcome([r], 0, True) == "pass"
def test_face_one_missing_face_does_not_hide_a_real_miss():
    r = checks.judge_face({"Ethan": None, "Marc": 0.1}, 0.40)
    assert r["status"] == "miss" and "Marc" in r["reason"]
def test_face_one_missing_face_other_passes():
    r = checks.judge_face({"Ethan": None, "Marc": 0.7}, 0.40)
    assert r["status"] == "pass" and "Ethan" in r["reason"]
def test_face_nobody_to_check_is_skipped():
    assert checks.judge_face({}, 0.40)["status"] == "skipped"
def test_face_detector_unavailable():
    r = checks.judge_face({}, 0.40, error="weights missing")
    assert r["status"] == "unavailable" and "weights missing" in r["reason"]
    assert checks.outcome([r], 0, True) == "pass"
def test_pose_ok():
    assert checks.judge_pose([{"arms": 2, "legs": 2, "merged": False}] * 2, 2)["status"] == "pass"
def test_pose_extra_arm_misses(): assert checks.judge_pose([{"arms": 3, "legs": 2, "merged": False}, {"arms": 2, "legs": 2, "merged": False}], 2)["status"] == "miss"
def test_pose_extra_leg_misses(): assert checks.judge_pose([{"arms": 2, "legs": 3, "merged": False}], 1)["status"] == "miss"
def test_pose_fewer_visible_limbs_is_fine(): assert checks.judge_pose([{"arms": 1, "legs": 0, "merged": False}], 1)["status"] == "pass"
def test_pose_wrong_count_misses(): assert "1 person" in checks.judge_pose([{"arms": 2, "legs": 2, "merged": False}], 2)["reason"]
def test_pose_merged_misses(): assert checks.judge_pose([{"arms": 4, "legs": 4, "merged": True}], 2)["status"] == "miss"
def test_pose_detector_unavailable():
    r = checks.judge_pose(None, 2, error="onnx load error")
    assert r["status"] == "unavailable" and "onnx load error" in r["reason"]
def test_must_show_refusal_unavailable(): assert checks.judge_must_show(None, "refused")["status"] == "unavailable"
def test_must_show_unreachable_keeps_reason():
    r = checks.judge_must_show(None, "writer unreachable")
    assert r["status"] == "unavailable" and "writer unreachable" in r["reason"]
def test_must_show_non_json_unavailable():
    assert checks.judge_must_show(None, None)["status"] == "unavailable"
    assert checks.judge_must_show({"nope": 1}, None)["status"] == "unavailable"
    assert checks.judge_must_show("text", None)["status"] == "unavailable"
def test_must_show_yes(): assert checks.judge_must_show({"shows": True, "reason": "ok"}, None)["status"] == "pass"
def test_must_show_no_keeps_reason(): r = checks.judge_must_show({"shows": False, "reason": "hand at his side"}, None); assert r["status"] == "miss" and r["reason"] == "hand at his side"
def test_result_shape():
    for r in (checks.judge_face({"A": 0.9}, 0.4), checks.judge_pose([], 0), checks.judge_must_show(None, "x")):
        assert set(r) == KEYS and isinstance(r["frames"], list) and isinstance(r["ms"], int)
    assert checks.judge_face({"A": 0.9}, 0.4)["check"] == "face"
    assert checks.judge_must_show(None, "x")["check"] == "must_show"
def test_outcome_retry_only_when_switch_on(): miss = [{"status": "miss"}]; assert checks.outcome(miss, 0, False) == "attention" and checks.outcome(miss, 0, True) == "retry" and checks.outcome(miss, 1, True) == "attention"
def test_outcome_skipped_and_unavailable_pass(): assert checks.outcome([{"status": "skipped"}, {"status": "unavailable"}], 0, True) == "pass"
def test_outcome_pass_and_empty():
    assert checks.outcome([{"status": "pass"}], 0, True) == "pass" and checks.outcome([], 0, True) == "pass"
def test_over_budget(): assert checks.over_budget([{"ms": 15000}, {"ms": 6000}], 20)
def test_not_over_budget():
    assert not checks.over_budget([{"ms": 15000}, {"ms": 5000}], 20) and not checks.over_budget([], 20)



# ---- Task 4: minors carried from Task 2's review ----
def test_pose_tolerates_none_limb_counts():
    r = checks.judge_pose([{"arms": None, "legs": None, "merged": False}], 1)
    assert r["status"] == "pass"


def test_pose_non_list_people_is_unavailable():
    for bad in ("two people", 2, {"arms": 2}):
        r = checks.judge_pose(bad, 1)
        assert r["status"] == "unavailable" and checks.outcome([r], 0, True) == "pass"


def test_pose_non_dict_person_is_unavailable():
    assert checks.judge_pose([None], 1)["status"] == "unavailable"


def test_face_nan_similarity_counts_as_no_face():
    nan = float("nan")
    r = checks.judge_face({"Ethan": nan}, 0.40)
    assert r["status"] == "skipped" and "no face found" in r["reason"]
    r = checks.judge_face({"Ethan": nan, "Marc": 0.7}, 0.40)
    assert r["status"] == "pass" and "Ethan" in r["reason"]
    assert checks.judge_face({"Ethan": float("inf")}, 0.40)["status"] == "skipped"


def test_test_module_does_not_import_pytest():
    import pathlib
    assert not any(l.strip() == "import pytest" for l in pathlib.Path(__file__).read_text().splitlines())


# ---- Task F: an identity swap is a miss that says so ----
def test_face_identity_swap_is_a_miss_naming_who():
    r = checks.judge_face({"Marc": 0.12}, 0.40, floor=0.2)
    assert r["status"] == "miss" and r["reason"] == "a face was found but it is not Marc: 0.12"
    assert checks.outcome([r], 0, False) == "attention"


def test_face_weak_match_keeps_the_threshold_wording():
    r = checks.judge_face({"Marc": 0.31, "Anna": 0.05}, 0.40, floor=0.2)
    assert r["status"] == "miss" and "it is not Anna: 0.05" in r["reason"] and "does not match Marc 0.31 (needs 0.40)" in r["reason"]


def test_face_no_faces_is_still_skipped_with_a_floor():
    r = checks.judge_face({"Marc": None}, 0.40, floor=0.2)
    assert r["status"] == "skipped" and r["reason"] == "no face found"
