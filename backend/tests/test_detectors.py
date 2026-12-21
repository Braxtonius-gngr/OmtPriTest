"""Detector tests. They need the insightface/DWPose weights and a real sample picture; without them they skip."""
import os
import shutil
import subprocess
import time

import pytest

from backend import detectors

SAMPLE_SRC = "/mnt/models/omt/out/img_1797138038_1948283518.png"   # one existing turnaround; only ever COPIED


def _needs_weights():
    missing = detectors.missing_weights()
    if missing:
        pytest.skip("detector weights absent: " + ", ".join(missing))
    if not os.path.exists(SAMPLE_SRC):
        pytest.skip("sample turnaround not on this machine: " + SAMPLE_SRC)


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    _needs_weights()
    d = tmp_path_factory.mktemp("det")
    p = str(d / "sample.png")
    shutil.copyfile(SAMPLE_SRC, p)
    return p


@pytest.fixture(scope="module")
def blank(tmp_path_factory):
    _needs_weights()
    from PIL import Image
    p = str(tmp_path_factory.mktemp("blank") / "blank.png")
    Image.new("RGB", (768, 1024), (128, 128, 128)).save(p)
    return p


@pytest.fixture(scope="module", autouse=True)
def _unload_after():
    yield
    detectors.unload()


def test_same_picture_matches_itself(sample): assert detectors.face_similarity(sample, sample) > 0.95
def test_blank_has_no_face(sample, blank):
    assert detectors.face_similarity(blank, sample) is None            # picture without a face: skipped
    with pytest.raises(detectors.DetectorError, match="reference has no face"):   # reference without a face: unavailable
        detectors.face_similarity(sample, blank)
def test_pose_on_blank_is_empty(blank): assert detectors.pose_people(blank) == []
def test_pose_on_sample_finds_one_person(sample):
    people = detectors.pose_people(sample)
    assert len(people) == 1 and set(people[0]) == {"arms", "legs", "merged"}
    assert 0 <= people[0]["arms"] <= 2 and 0 <= people[0]["legs"] <= 2 and people[0]["merged"] is False
def test_timing_warm(sample):
    detectors.face_similarity(sample, sample); detectors.pose_people(sample)   # warm
    t = time.time(); detectors.face_similarity(sample, sample); detectors.pose_people(sample)
    assert time.time() - t < 3
def test_unload_then_reload(sample):
    detectors.unload(); detectors.unload()
    assert detectors.face_similarity(sample, sample) > 0.95
def test_missing_image_raises_detector_error(tmp_path):
    with pytest.raises(detectors.DetectorError): detectors.face_similarity(str(tmp_path / "nope.png"), str(tmp_path / "nope.png"))
    with pytest.raises(detectors.DetectorError): detectors.pose_people(str(tmp_path / "nope.png"))


def test_extract_frames_one_png_per_time(tmp_path):
    vid = str(tmp_path / "v.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=128x96:rate=16:duration=2", "-pix_fmt", "yuv420p", vid], check=True)
    out = detectors.extract_frames(vid, [0.0, 1.0, 1.95], str(tmp_path / "frames"))
    assert len(out) == 3 and all(os.path.getsize(p) > 0 and p.endswith(".png") for p in out)
def test_extract_frames_bad_video_raises(tmp_path):
    with pytest.raises(detectors.DetectorError): detectors.extract_frames(str(tmp_path / "none.mp4"), [0.0], str(tmp_path / "f"))
def test_missing_weights_reported_not_crashing(monkeypatch, tmp_path):
    monkeypatch.setattr(detectors, "WEIGHTS_DIR", str(tmp_path / "empty"))
    assert detectors.missing_weights()
    detectors.unload()
    with pytest.raises(detectors.DetectorError): detectors.face_similarity("a.png", "b.png")


def test_session_load_error_raises_detector_error(tmp_path):
    bad = tmp_path / "bad.onnx"; bad.write_bytes(b"not an onnx model")
    with pytest.raises(detectors.DetectorError, match="could not load bad.onnx"): detectors._make_session(str(bad))
def test_cuda_failure_falls_back_to_cpu(monkeypatch):
    _needs_weights()
    path = os.path.join(detectors.FACE_ROOT(), "models", "buffalo_l", "w600k_r50.onnx")
    monkeypatch.setattr(detectors, "_provider_sets", lambda: [[("CUDAExecutionProvider", {"device_id": 99})], ["CPUExecutionProvider"]])
    s = detectors._make_session(path)                                   # CUDA cannot load here or on a bad device: CPU instead
    assert s.get_providers()[0] == "CPUExecutionProvider" and detectors.device() == "cpu"
def test_face_loads_when_cuda_cannot(monkeypatch, sample):
    detectors.unload()
    monkeypatch.setattr(detectors, "_provider_sets", lambda: [[("CUDAExecutionProvider", {"device_id": 99})], ["CPUExecutionProvider"]])
    assert detectors.face_similarity(sample, sample) > 0.95


# ---- Task 4 fix round 1: face_matches gives each reference its own face (stub embeddings, no weights needed) ----
import numpy as np


def _unit(*v):
    a = np.asarray(v, dtype=np.float32); return a / np.linalg.norm(a)


def _stub_faces(monkeypatch, refs, faces):
    """refs: {path: embedding or None}; faces: {path: [(area, embedding)]} as _face_embeddings returns them."""
    monkeypatch.setattr(detectors, "_face_embedding", lambda p: refs[p])
    monkeypatch.setattr(detectors, "_face_embeddings", lambda p: faces[p])


def test_face_matches_two_faces_in_swapped_order(monkeypatch):
    A, B = _unit(1, 0, 0), _unit(0, 1, 0)
    _stub_faces(monkeypatch, {"a.png": A, "b.png": B},
                {"img.png": [(900.0, _unit(0.1, 1, 0)), (400.0, _unit(1, 0.1, 0))]})   # B's face first and larger
    m = detectors.face_matches("img.png", ["a.png", "b.png"])
    assert m["a.png"] > 0.9 and m["b.png"] > 0.9


def test_face_matches_ignores_a_larger_background_face(monkeypatch):
    A = _unit(1, 0, 0)
    _stub_faces(monkeypatch, {"a.png": A},
                {"img.png": [(5000.0, _unit(0, 0, 1)), (300.0, _unit(1, 0.05, 0))]})   # a stranger's face is the largest
    assert detectors.face_matches("img.png", ["a.png"])["a.png"] > 0.9


def test_face_matches_each_face_used_once(monkeypatch):
    A, B = _unit(1, 0, 0), _unit(0.9, 0.1, 0)
    _stub_faces(monkeypatch, {"a.png": A, "b.png": B}, {"img.png": [(100.0, _unit(1, 0.05, 0))]})
    m = detectors.face_matches("img.png", ["a.png", "b.png"])
    assert sorted(v is None for v in m.values()) == [False, True]   # one face can only be one person


def test_face_matches_no_face_in_picture(monkeypatch):
    _stub_faces(monkeypatch, {"a.png": _unit(1, 0, 0)}, {"img.png": []})
    assert detectors.face_matches("img.png", ["a.png"]) == {"a.png": None}


def test_face_matches_reference_without_face_raises(monkeypatch):
    _stub_faces(monkeypatch, {"a.png": None}, {"img.png": [(1.0, _unit(1, 0, 0))]})
    with pytest.raises(detectors.DetectorError, match="reference has no face"):
        detectors.face_matches("img.png", ["a.png"])


def test_face_matches_real_sample_matches_itself(sample):
    assert detectors.face_matches(sample, [sample])[sample] > 0.95


# ---- Task 5 (carried from Task 4's review): an extra's face is never given to an absent cast member ----
def test_face_matches_floor_leaves_an_absent_person_unmatched(monkeypatch):
    # Task F: the floor applies only with extras (more faces than people). A + two strangers for a 2-person beat:
    A, B = _unit(1, 0, 0), _unit(0, 1, 0)
    extra, extra2 = _unit(0.15, 0, 0.99), _unit(0.1, 0.05, 0.99)   # strangers: similarity to B about 0.0-0.05
    _stub_faces(monkeypatch, {"a.png": A, "b.png": B},
                {"img.png": [(400.0, _unit(1, 0.02, 0)), (300.0, extra), (200.0, extra2)]})
    m = detectors.face_matches("img.png", ["a.png", "b.png"])
    assert m["a.png"] > 0.9 and m["b.png"] is None          # B is not in the shot: None (skipped), never a miss


def test_face_matches_floor_keeps_a_low_but_real_match(monkeypatch):
    A = _unit(1, 0, 0)
    _stub_faces(monkeypatch, {"a.png": A}, {"img.png": [(300.0, _unit(0.3, 0.95, 0))]})
    v = detectors.face_matches("img.png", ["a.png"])["a.png"]
    assert v is not None and 0.2 <= v < 0.4                 # at or above the floor it is still judged (a miss at face_min)
    _stub_faces(monkeypatch, {"a.png": A}, {"img.png": [(300.0, _unit(0.1, 0.99, 0))]})
    v = detectors.face_matches("img.png", ["a.png"])["a.png"]
    assert v is not None and v < 0.2                        # Task F: no extras, so a face under the floor is still judged
    assert detectors.MATCH_FLOOR == 0.2


def test_face_matches_floor_is_a_parameter(monkeypatch):
    A = _unit(1, 0, 0)
    stranger = (100.0, _unit(0, 0, 1))                      # a second face: extras are in the shot, so the floor applies
    _stub_faces(monkeypatch, {"a.png": A}, {"img.png": [(300.0, _unit(0.15, 0.99, 0)), stranger]})
    assert detectors.face_matches("img.png", ["a.png"])["a.png"] is None            # default floor 0.2
    assert detectors.face_matches("img.png", ["a.png"], floor=0.0)["a.png"] > 0.1   # the setting at 0 keeps every pair
    _stub_faces(monkeypatch, {"a.png": A}, {"img.png": [(300.0, _unit(0.5, 0.87, 0)), stranger]})
    assert detectors.face_matches("img.png", ["a.png"], floor=0.6)["a.png"] is None


# ---- Task F: an identity swap is a miss, not "no face found" ----
def test_face_matches_identity_swap_is_reported(monkeypatch):
    A, B = _unit(1, 0, 0), _unit(0, 1, 0)
    # both people replaced by strangers: every similarity is far under the floor, but nobody else is in the shot
    _stub_faces(monkeypatch, {"a.png": A, "b.png": B},
                {"img.png": [(400.0, _unit(0.1, 0, 0.99)), (300.0, _unit(0, 0.12, 0.99))]})
    m = detectors.face_matches("img.png", ["a.png", "b.png"])
    assert m["a.png"] is not None and m["b.png"] is not None and max(m.values()) < 0.2


def test_face_matches_extra_face_with_absent_cast_member_is_none(monkeypatch):
    A = _unit(1, 0, 0)
    _stub_faces(monkeypatch, {"a.png": A, "b.png": _unit(0, 1, 0)},
                {"img.png": [(400.0, _unit(1, 0, 0)), (300.0, _unit(0, 0, 1)), (200.0, _unit(0.05, 0, 1))]})
    assert detectors.face_matches("img.png", ["a.png", "b.png"])["b.png"] is None


def test_face_matches_no_faces_left_is_none(monkeypatch):
    _stub_faces(monkeypatch, {"a.png": _unit(1, 0, 0), "b.png": _unit(0, 1, 0)}, {"img.png": [(300.0, _unit(0, 0, 1))]})
    m = detectors.face_matches("img.png", ["a.png", "b.png"])
    assert sorted(v is None for v in m.values()) == [False, True]   # the one face goes to someone; the other has none left
