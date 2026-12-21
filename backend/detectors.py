"""GPU/CPU detectors for the adherence checks: face similarity (ArcFace buffalo_l), pose people (DWPose), frame extraction.

Everything loads lazily on first use and stays loaded until unload(). onnxruntime uses CUDA when it really
loads (the box GPU is often busy), otherwise CPUExecutionProvider. OMT_DETECTORS_DEVICE=cpu|cuda forces one.
Any problem (weights missing, load error, unreadable image, ffmpeg failure) raises DetectorError so checks.py
can record "unavailable" with the reason; nothing here ever decides pass/miss.
"""
import gc
import os
import subprocess
import threading

import numpy as np

WEIGHTS_DIR = os.environ.get("OMT_DETECTORS_DIR", "/mnt/models/detectors")
FACE_ROOT = lambda: os.path.join(WEIGHTS_DIR, "insightface")          # insightface looks in <root>/models/buffalo_l
DW_YOLOX = lambda: os.path.join(WEIGHTS_DIR, "dwpose", "yolox_l.onnx")
DW_POSE = lambda: os.path.join(WEIGHTS_DIR, "dwpose", "dw-ll_ucoco_384.onnx")
FACE_FILES = ("det_10g.onnx", "w600k_r50.onnx")

# defaults of the settings pose_kp_conf / pose_merge_px / pose_merge_shared (Models & Settings); pose_people takes the values
KP_CONF = 0.3          # a limb counts when its keypoints have confidence >= this
MERGE_PX = 8           # two skeletons "share" a keypoint when both have it and it is within this many pixels
MERGE_SHARED = 3       # merged when they share at least this many keypoints
# COCO body keypoints (first 17 of DWPose's 133): arms = shoulder-elbow-wrist, legs = hip-knee-ankle
ARMS = ((5, 7, 9), (6, 8, 10))
LEGS = ((11, 13, 15), (12, 14, 16))


class DetectorError(RuntimeError):
    """A detector could not run (weights, load, unreadable input). The check records 'unavailable'."""


_LOCK = threading.RLock()
_STATE = {"face": None, "yolox": None, "pose": None, "device": None, "emb": {}, "embs": {}, "cuda_bad": False}


def missing_weights():
    """Names of weight files that are not on disk (empty list = ready to load)."""
    out = []
    for f in FACE_FILES:
        p = os.path.join(FACE_ROOT(), "models", "buffalo_l", f)
        if not os.path.isfile(p): out.append(p)
    for p in (DW_YOLOX(), DW_POSE()):
        if not os.path.isfile(p): out.append(p)
    return out


def _need_weights():
    m = missing_weights()
    if m: raise DetectorError("detector weights missing: " + ", ".join(m))


def _ort():
    try:
        import onnxruntime as ort
        ort.set_default_logger_severity(4)      # a CUDA library that will not load is expected on some boxes; we fall back quietly
        return ort
    except Exception as e:
        raise DetectorError(f"onnxruntime is not installed ({e})")


def _provider_sets():
    """Provider lists to try, best first. CPU is always the last resort."""
    want = os.environ.get("OMT_DETECTORS_DEVICE", "").lower()
    avail = _ort().get_available_providers()
    sets = []
    if want != "cpu" and "CUDAExecutionProvider" in avail and not (_STATE["cuda_bad"] and want != "cuda"):
        sets.append([("CUDAExecutionProvider", {"arena_extend_strategy": "kSameAsRequested"}), "CPUExecutionProvider"])
    if want != "cuda" or not sets:
        sets.append(["CPUExecutionProvider"])
    return sets


def _make_session(path):
    ort = _ort()
    last = None
    for provs in _provider_sets():
        try:
            so = ort.SessionOptions(); so.log_severity_level = 3
            s = ort.InferenceSession(path, sess_options=so, providers=provs)
            if provs[0] != "CPUExecutionProvider" and s.get_providers()[0] != provs[0][0]:
                last = "CUDA provider did not load"; _STATE["cuda_bad"] = True; continue   # silently fell back: use the plain CPU set
            _STATE["device"] = "cuda" if s.get_providers()[0] == "CUDAExecutionProvider" else "cpu"
            return s
        except Exception as e:                                      # e.g. out of GPU memory: fall back to CPU
            last = e
            if provs[0] != "CPUExecutionProvider": _STATE["cuda_bad"] = True
    raise DetectorError(f"could not load {os.path.basename(path)}: {last}")


def device():
    """'cuda', 'cpu', or None when nothing is loaded."""
    return _STATE["device"]


def _read(path):
    import cv2
    try:
        data = np.fromfile(path, dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    except Exception as e:
        raise DetectorError(f"cannot read image {path}: {e}")
    if img is None: raise DetectorError(f"cannot read image {path}")
    return img


# ------------------------------------------------------------------ face
def _face():
    with _LOCK:
        if _STATE["face"] is None:
            _need_weights()
            try:
                from insightface.app import FaceAnalysis
                app = FaceAnalysis(name="buffalo_l", root=FACE_ROOT(), allowed_modules=["detection", "recognition"],
                                   providers=["CPUExecutionProvider"])   # plain CPU build; sessions are swapped below
            except Exception as e:
                raise DetectorError(f"face model failed to load: {e}")
            # swap in sessions from _make_session (CUDA when it really loads); any failure keeps the CPU session
            try:
                _STATE["device"] = "cpu"
                for name, m in list(app.models.items()):
                    try: m.session = _make_session(m.model_file)
                    except DetectorError: _STATE["device"] = "cpu"
                app.prepare(ctx_id=0 if _STATE["device"] == "cuda" else -1, det_size=(640, 640))
            except Exception as e:
                raise DetectorError(f"face model failed to load: {e}")
            _STATE["face"] = app
        return _STATE["face"]


def _face_embedding(path):
    """Normed ArcFace embedding of the largest face, or None when there is no face."""
    key = None
    try:
        st = os.stat(path); key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    except OSError:
        pass
    with _LOCK:
        if key and key in _STATE["emb"]: return _STATE["emb"][key]
        img = _read(path)
        try:
            faces = _face().get(img)
        except DetectorError:
            raise
        except Exception as e:
            raise DetectorError(f"face detection failed: {e}")
        emb = None
        if faces:
            f = max(faces, key=lambda f: float((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])))
            emb = np.asarray(f.normed_embedding, dtype=np.float32)
        if key:
            if len(_STATE["emb"]) > 256: _STATE["emb"].clear()
            _STATE["emb"][key] = emb
        return emb


def face_similarity(img_path, ref_path):
    """Cosine similarity of the largest face in each picture (ArcFace buffalo_l).
    None when the PICTURE has no face (the check is skipped). A reference with no face is not the picture's fault:
    it raises DetectorError("reference has no face") so the check records 'unavailable'."""
    b = _face_embedding(ref_path)
    if b is None: raise DetectorError("reference has no face")
    a = _face_embedding(img_path)
    if a is None: return None
    return float(np.dot(a, b))


def _face_embeddings(path):
    """[(box area, normed ArcFace embedding)] for EVERY face in the picture (empty when there is none). Cached like
    _face_embedding, by (path, mtime, size)."""
    key = None
    try:
        st = os.stat(path); key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    except OSError:
        pass
    with _LOCK:
        if key and key in _STATE["embs"]: return _STATE["embs"][key]
        img = _read(path)
        try:
            faces = _face().get(img)
        except DetectorError:
            raise
        except Exception as e:
            raise DetectorError(f"face detection failed: {e}")
        out = [(float((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])), np.asarray(f.normed_embedding, dtype=np.float32))
               for f in faces or []]
        if key:
            if len(_STATE["embs"]) > 256: _STATE["embs"].clear()
            _STATE["embs"][key] = out
        return out


MATCH_FLOOR = 0.2   # default of the setting face_match_floor: with extras in the frame, a face this unlike a reference is not that person


def face_matches(img_path, ref_paths, floor=None):
    """{reference path: similarity of the face in the picture that is that person's, or None}. Every face in the picture
    is embedded and each reference gets its OWN face: pairs are taken greedily by highest similarity, one face per
    reference (fine for the 2-3 people of a beat), so a larger background face or a second person never stands in.
    The floor (the setting face_match_floor, MATCH_FLOOR when None) applies ONLY when the picture has more faces than
    references (extras are in the shot): then a pair below it is dropped, so an extra's face is never given to a cast
    member who is not in the shot. With no extras every face left is given to a reference, however unlike: a complete
    identity swap gives a low similarity (a miss), never "not found". None: no face left for that reference (or, with
    extras, only faces below the floor). A reference with no face raises DetectorError."""
    floor = MATCH_FLOOR if floor is None else float(floor)
    refs = list(dict.fromkeys(ref_paths or []))
    remb = {}
    for r in refs:
        e = _face_embedding(r)
        if e is None: raise DetectorError("reference has no face")
        remb[r] = e
    faces = [e for _, e in _face_embeddings(img_path)]
    extras = len(faces) > len(refs)
    out = {r: None for r in refs}
    pairs = sorted(((float(np.dot(remb[r], f)), r, k) for r in refs for k, f in enumerate(faces)), key=lambda x: -x[0])
    used = set()
    for sim, r, k in pairs:
        if extras and sim < floor: break   # sorted: every pair left is below the floor
        if out[r] is None and k not in used:
            out[r] = sim; used.add(k)
    return out


# ------------------------------------------------------------------ pose (DWPose: YOLOX person boxes -> dw-ll_ucoco_384 SimCC)
def _dw():
    with _LOCK:
        if _STATE["pose"] is None:
            _need_weights()
            y = _make_session(DW_YOLOX())
            p = _make_session(DW_POSE())
            _STATE["yolox"], _STATE["pose"] = y, p
        return _STATE["yolox"], _STATE["pose"]


def _yolox_boxes(sess, img, score_thr=0.3, nms_thr=0.45):
    """Person boxes [x1,y1,x2,y2,score] in image pixels."""
    import cv2
    size = (640, 640)
    h, w = img.shape[:2]
    r = min(size[0] / h, size[1] / w)
    pad = np.full((size[0], size[1], 3), 114, dtype=np.uint8)
    pad[:int(h * r), :int(w * r)] = cv2.resize(img, (int(w * r), int(h * r)), interpolation=cv2.INTER_LINEAR)
    x = pad.transpose(2, 0, 1)[None].astype(np.float32)
    out = sess.run(None, {sess.get_inputs()[0].name: x})[0]
    strides = [8, 16, 32]
    grids, exp = [], []
    for s in strides:
        hs, ws = size[0] // s, size[1] // s
        xv, yv = np.meshgrid(np.arange(ws), np.arange(hs))
        g = np.stack((xv, yv), 2).reshape(1, -1, 2)
        grids.append(g); exp.append(np.full((1, g.shape[1], 1), s))
    grids = np.concatenate(grids, 1); exp = np.concatenate(exp, 1)
    out[..., :2] = (out[..., :2] + grids) * exp
    out[..., 2:4] = np.exp(out[..., 2:4]) * exp
    pred = out[0]
    boxes = pred[:, :4]
    scores = pred[:, 4:5] * pred[:, 5:]
    xyxy = np.stack([boxes[:, 0] - boxes[:, 2] / 2, boxes[:, 1] - boxes[:, 3] / 2,
                     boxes[:, 0] + boxes[:, 2] / 2, boxes[:, 1] + boxes[:, 3] / 2], 1) / r
    cls = scores.argmax(1)
    cs = scores[np.arange(len(cls)), cls]
    keep = (cs > 0.1) & (cls == 0)                     # class 0 = person
    xyxy, cs = xyxy[keep], cs[keep]
    order = cs.argsort()[::-1]
    picked = []
    while order.size:
        i = order[0]; picked.append(i)
        if order.size == 1: break
        rest = order[1:]
        xx1 = np.maximum(xyxy[i, 0], xyxy[rest, 0]); yy1 = np.maximum(xyxy[i, 1], xyxy[rest, 1])
        xx2 = np.minimum(xyxy[i, 2], xyxy[rest, 2]); yy2 = np.minimum(xyxy[i, 3], xyxy[rest, 3])
        inter = np.maximum(0, xx2 - xx1 + 1) * np.maximum(0, yy2 - yy1 + 1)
        a_i = (xyxy[i, 2] - xyxy[i, 0] + 1) * (xyxy[i, 3] - xyxy[i, 1] + 1)
        a_r = (xyxy[rest, 2] - xyxy[rest, 0] + 1) * (xyxy[rest, 3] - xyxy[rest, 1] + 1)
        order = rest[inter / (a_i + a_r - inter) <= nms_thr]
    return [list(map(float, xyxy[i])) + [float(cs[i])] for i in picked if cs[i] > score_thr]


def _pose_keypoints(sess, img, box):
    """133 keypoints (x, y in image px) and confidences for one person box."""
    import cv2
    iw, ih = 288, 384                                   # model input (w, h)
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    sw, sh = (box[2] - box[0]) * 1.25, (box[3] - box[1]) * 1.25
    aspect = iw / ih
    if sw > sh * aspect: sh = sw / aspect
    else: sw = sh * aspect
    m = np.array([[iw / sw, 0, iw * (0.5 - cx / sw)], [0, ih / sh, ih * (0.5 - cy / sh)]], dtype=np.float32)
    crop = cv2.warpAffine(img, m, (iw, ih), flags=cv2.INTER_LINEAR)
    crop = (crop.astype(np.float32) - np.array([123.675, 116.28, 103.53], np.float32)) / np.array([58.395, 57.12, 57.375], np.float32)
    x = crop.transpose(2, 0, 1)[None].astype(np.float32)
    sx, sy = sess.run(None, {sess.get_inputs()[0].name: x})
    lx, ly = sx[0].argmax(-1), sy[0].argmax(-1)
    vx, vy = sx[0].max(-1), sy[0].max(-1)
    conf = np.minimum(vx, vy)          # mmpose SimCC reference: a keypoint is only as sure as its less sure axis
    pts = np.stack([lx, ly], -1).astype(np.float32) / 2.0
    pts[conf <= 0] = -1
    pts = pts / np.array([iw, ih], np.float32) * np.array([sw, sh], np.float32) + np.array([cx, cy], np.float32) - np.array([sw, sh], np.float32) / 2
    return pts, conf


def _limbs(conf, groups, kp_conf=KP_CONF):
    return sum(1 for g in groups if all(conf[i] >= kp_conf for i in g))


def _merged(people, kp_conf=KP_CONF, merge_px=MERGE_PX, merge_shared=MERGE_SHARED):
    """Index set of skeletons that share >= merge_shared confident body keypoints within merge_px of another."""
    bad = set()
    for i in range(len(people)):
        for j in range(i + 1, len(people)):
            (pa, ca), (pb, cb) = people[i], people[j]
            both = (ca[:17] >= kp_conf) & (cb[:17] >= kp_conf)
            near = np.linalg.norm(pa[:17] - pb[:17], axis=1) <= merge_px
            if int((both & near).sum()) >= merge_shared: bad.update((i, j))
    return bad


def pose_people(img_path, kp_conf=None, merge_px=None, merge_shared=None):
    """[{"arms": int, "legs": int, "merged": bool}] one per person DWPose finds (limb = all three keypoints >= kp_conf).
    kp_conf / merge_px / merge_shared: the settings pose_kp_conf / pose_merge_px / pose_merge_shared (defaults when None)."""
    kp_conf = KP_CONF if kp_conf is None else float(kp_conf)
    merge_px = MERGE_PX if merge_px is None else float(merge_px)
    merge_shared = MERGE_SHARED if merge_shared is None else int(merge_shared)
    img = _read(img_path)
    yolox, pose = _dw()
    try:
        boxes = _yolox_boxes(yolox, img)
        people = [_pose_keypoints(pose, img, b) for b in boxes]
    except DetectorError:
        raise
    except Exception as e:
        raise DetectorError(f"pose detection failed: {e}")
    bad = _merged(people, kp_conf, merge_px, merge_shared)
    return [{"arms": _limbs(c, ARMS, kp_conf), "legs": _limbs(c, LEGS, kp_conf), "merged": i in bad} for i, (p, c) in enumerate(people)]


# ------------------------------------------------------------------ frames
def extract_frames(video_path, times, out_dir):
    """One PNG per time (seconds) via ffmpeg; returns the paths in order. A time past the end gives the last frame."""
    if not os.path.isfile(video_path): raise DetectorError(f"video not found: {video_path}")
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(video_path))[0]
    out = []
    for i, t in enumerate(times):
        p = os.path.join(out_dir, f"{stem}_f{i}_{int(round(max(0.0, float(t)) * 1000))}.png")
        for pre in (["-ss", f"{max(0.0, float(t)):.3f}"], ["-sseof", "-0.1"]):     # second try = the last frame
            try:
                if os.path.exists(p): os.remove(p)
                subprocess.run(["ffmpeg", "-v", "error", "-y", *pre, "-i", video_path, "-frames:v", "1", p],
                               check=True, capture_output=True, timeout=60)
            except (subprocess.SubprocessError, OSError) as e:
                err = getattr(e, "stderr", b"") or b""
                raise DetectorError(f"ffmpeg failed at {t}s: {err.decode('utf-8', 'replace').strip()[:200] or e}")
            if os.path.exists(p) and os.path.getsize(p) > 0: break
        else:
            raise DetectorError(f"no frame at {t}s in {video_path}")
        out.append(p)
    return out


def unload():
    """Drop every loaded model (frees GPU memory). Safe to call twice; the next use loads again."""
    with _LOCK:
        _STATE.update(face=None, yolox=None, pose=None, device=None, emb={}, embs={}, cuda_bad=False)
    gc.collect()
