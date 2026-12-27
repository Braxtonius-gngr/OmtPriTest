"""Film runs: a whole film (stills -> clips -> optional sound -> stitch) rendered on the server, step by step.

Torch-free on purpose so it can be unit-tested fast. This module owns the run store (data/film_runs.json,
written atomically), the status transitions, the step planning that makes resume and retry work, the order
runs execute in, and the reference-picture legend (label_refs). app.py owns the thin glue that calls the
existing image / video / audio / stitch handlers for each step.

Run statuses: queued -> running -> done | error | cancelled.  Beat statuses: pending, running, done, error.
A beat counts as having a still / clip only while that file exists in OUT_DIR, so records pointing at deleted
files are rendered again.
"""
import copy, json, math, os, re, secrets, shutil, statistics, tempfile, threading, time, traceback

STATUSES = ("queued", "running", "done", "error", "cancelled")
ACTIVE = ("queued", "running")
ONLY = ("images", "videos", "all")
BEATS_MAX = 40
OUT_DIR = None   # set by app.py: a beat's still / clip counts as done only while its file exists there
INTERRUPTS_MAX = 2   # a beat whose step was cut short by this many server stops is marked error, not retried again


def _have(f):
    """True when a recorded output file is really there (always True for a name when OUT_DIR is not set)."""
    if not f: return False
    return OUT_DIR is None or os.path.isfile(os.path.join(OUT_DIR, os.path.basename(str(f))))


# ---- acting for the user inside a run ------------------------------------------------------------------------
class RunCaller:
    """Stands in for the browser request during ONE step. Built fresh for every step: the unlock cookie it
    carries is minted now (stacks.make_cookie sets a 30-minute expiry), and only for the stacks the user had
    unlocked when the run was made whose PIN has not changed since (a PIN change revokes the run's access)."""
    def __init__(self, run):
        from . import stacks
        ids = {sid for sid, ver in (run.get("unlocked") or {}).items()
               if stacks.STORE is not None and stacks.STORE.pin_ver(sid) == ver}
        self.cookies = {stacks.COOKIE: stacks.make_cookie(ids)} if ids else {}


def step_caller(run):
    return RunCaller(run)

# ---- reference-picture legend ----------------------------------------------------------------------------
# How each kind of model names the pictures it is given. One dict, so the convention is easy to change.
# Qwen-edit: "image N" (the turnaround / Frankenstein prompts already say "reference image(s) 1 to N").
# Video models that take reference pictures (ref_images): "reference N".
REF_STYLE = {
    "qwen-edit": "Image {n}",
    "video-ref": "Reference {n}",
}
LEAD_TRIGGER = re.compile(r"^\s*(mzqv|jx1|nsfwsks)\b[,:]?\s*", re.I)   # LoRA trigger words that must stay first
CAST_ROLES = ("lead", "second person")   # cast[0], cast[1]; the rest are "reference N" (N = cast position)


def ref_kind(spec):
    """The REF_STYLE key for a model entry (models.py dict), or None when its pictures are not numbered."""
    spec = spec or {}
    if spec.get("kind") == "t2i" and spec.get("ref_mode") == "edit" and "qwen" in str(spec.get("repo_id", "")).lower():
        return "qwen-edit"
    if spec.get("kind") == "i2v" and spec.get("refs"):
        return "video-ref"
    return None


def cast_roles(n, names=None):
    """Roles for n cast pictures, in cast order: 'lead', 'second person', then 'reference N'.
    A name the beat gives for a position (names[i]) wins."""
    out = []
    for i in range(max(0, int(n or 0))):
        nm = str(names[i] or "").strip() if names and i < len(names) else ""
        out.append(nm or (CAST_ROLES[i] if i < len(CAST_ROLES) else f"reference {i + 1}"))
    return out


def ref_roles(spec, n_cast, what, names=None):
    """The roles of the pictures a render of `what` ("image" | "video") gets, in the order the model sees them."""
    k = ref_kind(spec)
    if not k or not n_cast: return []
    if what == "video":
        first = ["first frame"] if ((spec or {}).get("comfy") or {}).get("graph") == "h3ref" else []   # the opening still is Picture 1
        return first + cast_roles(n_cast, names)
    return cast_roles(n_cast, names)


def _phrase(role):
    r = str(role).strip()
    if re.match(r"^(the|a|an|reference)\b", r, re.I) or r[:1].isupper(): return r   # "the lead", but "Ethan, nude"
    return "the " + r


def legend(refs, model_kind):
    """'Image 1 is the lead. Image 2 is the second person.' or '' (no refs, or a model without numbered pictures)."""
    style = REF_STYLE.get(model_kind or "")
    if not style or not refs: return ""
    return " ".join(f"{style.format(n=i + 1)} is {_phrase(r)}." for i, r in enumerate(refs))


def label_refs(prompt, refs, model_kind):
    """The beat prompt with a short legend of the reference pictures in front of it, in the model's own naming.
    Unchanged when there are no references, the model kind has no convention, or the legend is already there."""
    p = prompt or ""
    lg = legend(refs, model_kind)
    if not lg or lg in p: return p
    m = LEAD_TRIGGER.match(p)   # a LoRA trigger word stays first ("mzqv, Image 1 is ... scene")
    if m: return m.group(0) + lg + (" " + p[m.end():] if p[m.end():].strip() else "")
    return (lg + " " + p).strip() if p.strip() else lg


# ---- the Film page's numbers (mirrors frontend/app.js stillDims / filmFrames) ------------------------------
def _jsround(x): return int(math.floor(x + 0.5))


def still_dims(vw, vh):
    """Stills are rendered at the clip's aspect ratio, long side 1024, multiples of 16 (min 256)."""
    w, h = (vw or 1024), (vh or 576)
    k = 1024 / max(w, h)
    r16 = lambda x: max(256, _jsround(x * k / 16) * 16)
    return r16(w), r16(h)


def film_frames(mid, sec, fps, frame_rule):
    n = max(1, _jsround(sec * fps))
    rule = (frame_rule or {}).get(mid or "") or ("4k+1" if str(mid or "").startswith("wan") else "any")
    m = re.match(r"^(\d+)k\+?(\d*)$", rule)
    if m:
        a, b = int(m[1]), int(m[2] or 0)
        n = a * max(1, _jsround((n - b) / a)) + b
    return n


# ---- planning: what is left to do, derived from the outputs a run has so far --------------------------------
def needs_image(run, b):
    if run["only"] == "all": return not _have(b.get("image")) and not _have(b.get("video"))   # Make the movie: a beat with a clip needs no still
    return run["only"] == "images" and not _have(b.get("image"))


def needs_still(run, b):
    """Animate all: a beat that should be animated but has no still on the server (its still is only on the
    device, or its file is gone). It is reported, never skipped silently."""
    return (run["only"] == "videos" and b.get("status") != "error" and not _have(b.get("video"))
            and not _have(b.get("image")) and bool(b.get("image") or b.get("image_local")))


def missing_stills(run): return [i for i, b in enumerate(run["beats"]) if needs_still(run, b)]


# ---- beat splitting with anchor stills (Task 5, design 9a) ------------------------------------------------------------
# A beat in run["splits"] (accepted split flags of the cast lock) is rendered as: ("split", i) asks the writer for 2-3
# parts, ("anchor", i, k) renders anchor still k (k = 0..N), ("part", i, k) renders part k from anchor k to anchor k+1,
# ("join", i) stitches the parts into the beat's clip. Stills phase: split + anchors; clips phase: parts + join. Each step
# is derived from the outputs that exist, so a resumed run starts at the first missing anchor / part.
# Text (blank for hidden stacks): beats[i].parts[k].prompt/.motion/.must_show/.sent_video, beats[i].anchors[k].prompt/.sent_image.
SPLIT_KINDS = ("split", "anchor", "part", "join")
ANCHOR_MUST_SKIP = "anchor stills have no must-show sentence of their own (each part's clip is checked against its own)"


def split_active(run, i):
    """Beat i renders as parts: its split flag was accepted, the run makes clips from its own stills (Make the movie),
    and the writer's split has not fallen back to keeping the beat whole."""
    b = run["beats"][i]
    return run.get("only") == "all" and i in (run.get("splits") or []) and b.get("split_state") != "whole"


def _split_n(b):
    from . import splitter
    return len(b.get("parts") or []) or splitter.N_DEFAULT


def _item(lst, k):
    return lst[k] if isinstance(lst, list) and 0 <= k < len(lst) and isinstance(lst[k], dict) else {}


def split_steps(run, i, phase):
    b = run["beats"][i]
    if _have(b.get("video")): return []
    n = _split_n(b)
    if phase == "split":   # every split is asked for before the run's first render, while no render model is loaded
        return [] if b.get("parts") else [("split", i)]
    if phase == "images":
        return [("anchor", i, k) for k in range(n + 1) if not _have(_item(b.get("anchors"), k).get("image"))]
    return [("part", i, k) for k in range(n) if not _have(_item(b.get("parts"), k).get("video"))] + [("join", i)]


def accepted_splits(flags):
    """Beat indexes of the split flags that were accepted (a flag without a decision counts as its default)."""
    out = set()
    for f in flags or []:
        if not isinstance(f, dict) or (f.get("suggest") or {}).get("action") != "split": continue
        b = f.get("beat")
        if isinstance(b, int) and not isinstance(b, bool) and (f["accepted"] if "accepted" in f else f.get("default")): out.add(b)
    return sorted(out)


def splits_from(lock, lock_run=None, explicit=None):
    """(beats to split, note or None) for a new film run. explicit: the page's own list. lock_run: the Cast Lock run (by
    id, or the lock_id sent with a swapped-looks record): its accepted split flags. A lock record without its lock run
    or flags cannot say which beats to split: none are, and the note says so."""
    if explicit is not None: return [b for b in explicit if isinstance(b, int) and not isinstance(b, bool)], None
    if lock_run is not None: return accepted_splits(lock_run.get("flags")), None
    if isinstance(lock, dict):
        if isinstance(lock.get("flags"), list): return accepted_splits(lock["flags"]), None
        return [], "the cast lock came without its lock run, so its split flags are unknown: no beat is split"
    return [], None


def split_skips(run):
    """Run events for every stored split that will not be applied (never skipped silently)."""
    out = []
    for i in run.get("splits") or []:
        if not 0 <= i < len(run["beats"]): continue
        if run.get("only") != "all": out.append(f"beat {i + 1}: split skipped: only Make the movie splits beats")
        elif _have(run["beats"][i].get("video")) and not run["beats"][i].get("parts"):
            out.append(f"beat {i + 1}: split skipped: the beat already has a clip")
    return out


def part_request(run, i, k):
    """What part k of beat i is rendered from: its start still (anchor k), its end still (anchor k+1), its prompt."""
    b = run["beats"][i]; p = _item(b.get("parts"), k)
    return dict(image=_item(b.get("anchors"), k).get("image"), end_image=_item(b.get("anchors"), k + 1).get("image") or None,
                prompt=p.get("motion") or p.get("prompt") or "", seconds=p.get("seconds"))


def anchor_prompt(run, i, k): return _item(run["beats"][i].get("anchors"), k).get("prompt") or ""


def split_names(run, i):
    who = check_people(run, i)
    if who: return [n for n, _ in who[0]]
    return [x for x in (run["beats"][i].get("names") or []) if x]


def split_beat(run, i, ask, log=None, system=None, default_s=5):
    """(split, errors) for beat i: ask(messages) -> the writer's JSON object. One retry carrying the validation errors,
    then splitter.fallback (the beat is kept whole and rendered as an ordinary beat). Never raises."""
    from . import splitter
    def say(m):
        if log:
            try: log(f"beat {i + 1}: {m}", "warn")
            except Exception: pass
    b = run["beats"][i]
    sec = splitter.beat_seconds(b, default_s)
    if not splitter.can_split(sec):
        why = f"it lasts {sec:g} s, too short for two parts of {splitter.PART_S_MIN:g} s"
        say(f"split failed: kept the beat whole ({why})")
        return dict(splitter.fallback(b), why=why), []   # why: shown on the beat and an adjustment's entry (Task F)
    msgs = splitter.messages(b, must_show(run, i), split_names(run, i), system=system, seconds=sec)
    errors = []
    for attempt in range(2):
        m = msgs if not errors else splitter.with_errors(msgs, errors[-1])
        try: obj = ask(m)
        except Exception as e: errors.append([f"the writer failed: {_why(e)}"]); continue
        errs = splitter.validate(obj, sec)
        if not errs: return splitter.clean(obj), errors
        errors.append(errs)
    last = (errors[-1] or [""])[0] if errors else ""
    say("split failed: kept the beat whole" + (f" ({last})" if str(last).startswith("the writer failed") else ""))
    why = str(last) if str(last).startswith("the writer failed") else "the beat splitter's answer failed the checks twice"
    return dict(splitter.fallback(b), why=_txt(why, 300)), errors


def check_label(what):
    """'still', 'clip', 'anchor 2', 'part 1' for a checks key."""
    m = re.match(r"^(anchor|part)(\d+)$", str(what))
    if m: return f"{m[1]} {int(m[2]) + 1}"
    return {"image": "still", "video": "clip"}.get(what, str(what))


def plan(run):
    """The remaining steps, in order: [("img", i)..., ("vid", i), ("sfx", i)..., ("stitch", None)]; a split beat
    gives ("split", i), ("anchor", i, k)... among the stills and ("part", i, k)..., ("join", i) among the clips.
    Beats marked error are skipped (retry clears them). Nothing here looks at the browser."""
    if run.get("kind") == "lock":
        from . import castlock
        return castlock.lock_plan(run)
    if run.get("kind") == "adjust": return _adjust_plan(run)   # Task 7: one beat of its parent, then the re-stitch
    beats = run["beats"]; only = run["only"]; steps = []
    if only in ("images", "all"):
        for i, b in enumerate(beats):
            if b.get("status") != "error" and split_active(run, i): steps += split_steps(run, i, "split")
        for i, b in enumerate(beats):
            if b.get("status") == "error": continue
            if split_active(run, i): steps += split_steps(run, i, "images")
            elif needs_image(run, b): steps.append(("img", i))
    if only in ("videos", "all"):
        will_img = {s[1] for s in steps if s[0] == "img"}
        for i, b in enumerate(beats):
            if b.get("status") == "error": continue
            if split_active(run, i): steps += split_steps(run, i, "videos")
            elif not _have(b.get("video")) and (_have(b.get("image")) or i in will_img): steps.append(("vid", i))
            if run.get("sound") and not b.get("sfx_done") and (_have(b.get("video")) or ("vid", i) in steps or ("join", i) in steps):
                steps.append(("sfx", i))
    if run.get("make_movie") and not run.get("movie") and not run.get("stitch_error"):
        failed = any(b.get("status") == "error" for b in beats)
        if not failed or run.get("stitch_partial"): steps.append(("stitch", None))
    return steps


def stitch_inputs(run):
    """(files, trims) for the stitch: every beat's clip in beat order. Raises ValueError when a beat has none
    (unless stitch_partial, which stitches the clips that exist)."""
    files, trims = [], []
    for i, b in enumerate(run["beats"]):
        if not _have(b.get("video")):
            if run.get("stitch_partial"): continue
            raise ValueError(f"beat {i + 1} has no clip")
        files.append(b["video"]); trims.append(b.get("trim") or None)
    if not files: raise ValueError("no clips to stitch")
    return files, trims


def step_label(run, step):
    kind, i = step[0], step[1]
    if run.get("kind") == "adjust":   # "Film: Try again: beat 2/6 stills"
        if kind == "patchlook":
            p = run.get("patch") or {}; rest = f"Beat {i + 1}: patch look ({p.get('name') or ''}, {p.get('label') or ''})"
        else: rest = step_label({**run, "kind": "film"}, step)[6:]
        return f"Film: {ADJUST_LABEL.get(run.get('action'), 'Adjust')}: {rest}"
    n = len(run["beats"])
    if kind in SPLIT_KINDS:
        sn = _split_n(run["beats"][i])
        what = {"split": "splitting into parts", "join": "joining the parts",
                "anchor": f"anchor {step[2] + 1 if len(step) > 2 else 1}/{sn + 1}",
                "part": f"part {step[2] + 1 if len(step) > 2 else 1}/{sn}"}[kind]
        return f"Film: Beat {i + 1}: {what}"
    if kind == "look":
        from . import castlock
        return castlock.lock_step_label(run, step)
    if kind == "stitch": return "Film: stitching the movie"
    return f"Film: beat {i + 1}/{n} " + {"img": "stills", "vid": "clips", "sfx": "sound"}[kind]


def failed_beats(run): return [i for i, b in enumerate(run["beats"]) if b.get("status") == "error"]


def final_status(run):
    """(status, error) once the plan is empty."""
    if run.get("kind") == "lock":
        from . import castlock
        return castlock.lock_final_status(run)
    if run.get("kind") == "adjust":   # only its own beat (and the re-stitch) count
        if run.get("adjust_error"): return "error", run["adjust_error"]
        i = run["beat"]; b = run["beats"][i]
        if b.get("status") == "error": return "error", f"beat {i + 1}: " + (b.get("error") or "failed")
        if needs_still(run, b): return "error", f"beat {i + 1} needs a still on the server first"
        if run.get("restitch") and not run.get("movie"): return "error", run.get("stitch_error") or "the movie was not re-stitched"
        return "done", None
    bad = failed_beats(run)
    if bad: return "error", "failed beat" + ("s " if len(bad) > 1 else " ") + ", ".join(str(i + 1) for i in bad)
    ns = missing_stills(run)
    if ns: return "error", "beat" + ("s " if len(ns) > 1 else " ") + ", ".join(str(i + 1) for i in ns) + " need" + ("" if len(ns) > 1 else "s") + " a still on the server first"
    if run.get("make_movie") and not run.get("movie"): return "error", run.get("stitch_error") or "the movie was not made"
    return "done", None


# ---- the store ---------------------------------------------------------------------------------------------
def _clean_beat(b, force_img=False, force_vid=False):
    b = b if isinstance(b, dict) else {}
    f = lambda v: os.path.basename(str(v).split("?")[0]) if v else None
    out = dict(prompt=str(b.get("prompt") or ""), motion=str(b.get("motion") or ""), title=str(b.get("title") or ""),
               seconds=float(b["seconds"]) if isinstance(b.get("seconds"), (int, float)) and b["seconds"] > 0 else None,
               image=None if force_img else f(b.get("image")), video=None if (force_img or force_vid) else f(b.get("video")),
               trim=float(b["trim"]) if isinstance(b.get("trim"), (int, float)) and b["trim"] > 0 else None,
               names=[str(x) for x in b["names"]][:8] if isinstance(b.get("names"), list) else None,
               image_local=bool(b.get("image_local")) and not force_img,
               status="pending", error=None, made_image=None, made_video=None, sent_image=None, sent_video=None, sfx_done=False,
               attempts=0, interrupts=0,
               checks={}, checked={}, retries=0, needs_attention=False, retry_hint=None, retry_what=None)   # adherence checks (Task 4)
    return out


class RunStore:
    """data/film_runs.json: {"seq": n, "runs": [...]} written atomically (tmp + fsync + rename)."""
    KEEP = 60   # finished runs kept; active runs are never dropped

    def __init__(self, path):
        self.path = path
        self._lock = threading.RLock()
        self.cond = threading.Condition(self._lock)
        self._seq = 0; self._runs = []; self._broken = None
        self.on_adjust = None  # app.py: (parent or None, adjust run, message, level) once an adjust run has ended (Task 7)
        self.on_chain = None   # app.py: (lock_run, film_run or None, message, level, notes) after a chain was started or skipped
        try:
            with open(path) as f: d = json.load(f)
            self._runs = list(d["runs"]); self._seq = int(d.get("seq") or 0)
        except FileNotFoundError: pass
        except (ValueError, KeyError, TypeError) as e:
            bak = f"{path}.corrupt-{int(time.time())}"
            try: os.replace(path, bak)
            except OSError: pass
            self._broken = f"{path} was unreadable ({e!r}); moved to {bak}"

    def _save(self):
        done = [r for r in self._runs if r["status"] not in ACTIVE]
        drop = {id(r) for r in done[:-self.KEEP]} if len(done) > self.KEEP else set()
        self._runs = [r for r in self._runs if id(r) not in drop]
        tmp = f"{self.path}.tmp{os.getpid()}"
        try:
            with open(tmp, "w") as f:
                json.dump({"seq": self._seq, "runs": self._runs}, f)
                f.flush(); os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try: os.unlink(tmp)
            except OSError: pass
            raise

    def _find(self, rid):
        for r in self._runs:
            if r["id"] == rid: return r
        raise KeyError(rid)

    def create(self, beats, route, cast, only="all", make_movie=False, stack=None, title="", stitch_partial=False,
               force=False, sound=False, unlocked=None, lock=None, splits=None, lock_id=None, flags=None, _defer_save=False):
        if only not in ONLY: raise ValueError("only must be images, videos or all")
        if not isinstance(beats, list) or not beats: raise ValueError("no beats")
        if len(beats) > BEATS_MAX: raise ValueError(f"a film run holds at most {BEATS_MAX} beats")
        with self._lock:
            self._seq += 1
            rid = secrets.token_hex(4)
            fi = force and only == "images"; fv = force and only == "videos"
            run = dict(id=rid, seq=self._seq, job="film-" + rid, status="queued", created=time.time(), started=None, finished=None,
                       updated=time.time(), title=str(title or "")[:200], stack=stack or None, only=only, make_movie=bool(make_movie),
                       stitch_partial=bool(stitch_partial), sound=bool(sound), route=route or {}, cast=list(cast or []),
                       unlocked=dict(unlocked or {}), beats=[_clean_beat(b, fi, fv) for b in beats],
                       movie=None, error=None, failed=[], cancel=False, done_steps=0, current=None, lock=lock or None,
                       lock_id=lock_id or None, splits=sorted({b for b in (splits or []) if isinstance(b, int) and not isinstance(b, bool) and 0 <= b < len(beats)}),
                       flags=flag_list(flags))   # Task 8: the lock's review flags with their decisions
            if lock: stale_before_lock(run)
            self._runs.append(run)
            if not _defer_save: self._save(); self.cond.notify_all()
            return copy.deepcopy(run)

    def create_lock(self, looks, lock, cast, stack=None, title="Cast lock", unlocked=None, seed=None, **fields):
        """A Cast Lock run: kind "lock", its "beats" are the looks (one per character state). It shares the queue,
        the order, resume, cancel and retry with film runs. `fields` (flags, finalized_at, full_views, ...) are stored as is."""
        if not looks: raise ValueError("nothing to lock: the plan has no looks")
        with self._lock:
            self._seq += 1
            rid = secrets.token_hex(4)
            run = dict(id=rid, seq=self._seq, job="film-" + rid, kind="lock", status="queued", created=time.time(), started=None,
                       finished=None, updated=time.time(), title=str(title or "Cast lock")[:200], stack=stack or None, only="images",
                       make_movie=False, stitch_partial=False, sound=False, route={"image": {"model_id": "qwen-mzqv-v41"}},
                       cast=list(cast or []), unlocked=dict(unlocked or {}), beats=copy.deepcopy(looks), lock=copy.deepcopy(lock),
                       seed=int(seed if seed is not None else secrets.randbelow(2**31)), movie=None, error=None, failed=[],
                       cancel=False, done_steps=0, current=None, **fields)
            if all(b.get("status") == "done" for b in run["beats"]):   # a re-lock where every look was reused
                run.update(status="done", started=time.time(), finished=time.time())
            self._runs.append(run); self._save(); self.cond.notify_all()
            if run["status"] == "done": self.chain_then(rid)
            return self.get(rid)

    def get(self, rid):
        with self._lock:
            try: return copy.deepcopy(self._find(rid))
            except KeyError: return None

    def all(self):
        with self._lock: return copy.deepcopy(self._runs)

    def update(self, rid, fn):
        """fn(run) mutates the live record under the lock; saved atomically. Returns a copy."""
        with self._lock:
            r = self._find(rid); fn(r); r["updated"] = time.time(); self._save(); self.cond.notify_all()
            return copy.deepcopy(r)

    def next_runnable(self):
        """The oldest active run (by creation order): runs never overtake each other. None when idle."""
        with self._lock:
            act = sorted((r for r in self._runs if r["status"] in ACTIVE), key=lambda r: r["seq"])
            return copy.deepcopy(act[0]) if act else None

    def wait_runnable(self, timeout=None):
        with self.cond:
            r = self.next_runnable()
            if r is None: self.cond.wait(timeout); r = self.next_runnable()
            return r

    def queued_ahead(self, rid):
        """Active runs created before this one."""
        with self._lock:
            me = self._find(rid)
            return [r["id"] for r in self._runs if r["status"] in ACTIVE and r["seq"] < me["seq"]]

    # ---- transitions ----
    def start(self, rid):
        def f(r):
            if r.get("kind") == "adjust" and r["status"] in ACTIVE: self._sync_adjust(r)
            if r["status"] == "queued" or r["status"] == "running":
                r["status"] = "running"; r["started"] = r["started"] or time.time()
            for b in r["beats"]:
                if b["status"] == "running": b["status"] = "pending"   # a step cut short by a restart is simply redone
        return self.update(rid, f)

    def resume_all(self):
        """On server start: every run left running or queued goes back in the queue; finished beats are kept."""
        with self._lock:
            out = []
            for r in self._runs:
                if r["status"] in ACTIVE:
                    r["status"] = "queued" if r["status"] == "queued" else "running"
                    for b in r["beats"]:
                        if b["status"] == "running":   # the server stopped during this beat's step
                            b["interrupts"] = int(b.get("interrupts") or 0) + 1
                            if b["interrupts"] >= INTERRUPTS_MAX:
                                b.update(status="error", error="interrupted twice: the server stopped while rendering this beat, twice")
                            else: b["status"] = "pending"
                    cur = r.get("current") or {}
                    if cur.get("kind") == "stitch":
                        r["stitch_interrupts"] = int(r.get("stitch_interrupts") or 0) + 1
                        if r["stitch_interrupts"] >= INTERRUPTS_MAX: r["stitch_error"] = "stitch: interrupted twice by a server stop"
                    r["current"] = None; out.append(r["id"])
            if out: self._save(); self.cond.notify_all()
            for rid in [r["id"] for r in self._runs if r.get("kind") == "lock"]: self.chain_then(rid)   # a lock that ended without its movie being started or skipped
            for rid in [r["id"] for r in self._runs if self._adjust_unreported(r)]: self._adjusted(rid)   # Task F: ended, never applied / reported
            return out

    def _adjust_unreported(self, a):
        """An adjust run that ended but whose _adjusted() never ran (the server stopped between finish() and it). Runs from
        before the `reported` flag count as reported when they were applied or their parent's entry already has their status."""
        if a.get("kind") != "adjust" or a["status"] in ACTIVE or a.get("reported") or a.get("applied"): return False
        if a["status"] == "done": return True
        try: p = self._find(a.get("parent"))
        except KeyError: return False
        e = next((x for x in p.get("adjustments") or [] if x.get("id") == a["id"]), None)
        return e is not None and e.get("status") != a["status"]

    def beat_running(self, rid, i, step):
        def f(r):
            r["current"] = dict(kind=step[0], beat=i, t=time.time(), **({"sub": step[2]} if len(step) > 2 else {}))   # t: for eta_s
            if i is not None:
                b = r["beats"][i]; b["status"] = "running"; b["attempts"] = int(b.get("attempts") or 0) + 1
        return self.update(rid, f)

    def step_ok(self, rid, step, file, sent=None, checks=None, split=None, job=None):
        """checks = (what, results, seconds) from step_checks: recorded in the same atomic save as the output, so a
        restart never leaves an output whose checks are lost or run twice. A failure to record never fails the step.
        split = the split step's result (splitter.clean / splitter.fallback)."""
        kind, i = step[0], step[1]; k = step[2] if len(step) > 2 else None
        outcome = [None]
        def f(r):
            r["done_steps"] += 1; _step_time(r); r["current"] = None
            if kind == "stitch": r["movie"] = file; r["stitch_interrupts"] = 0; return
            b = r["beats"][i]; _put_job(r, b, step, job)   # Task 8: the step's job, for "What was sent"
            if kind == "look":
                from . import castlock
                b["status"] = castlock.record_view(r, i, file, sent); b["interrupts"] = 0
                return
            if kind == "patchlook":   # Task 7: Patch this beat's new look, before the beat is rendered again with it
                record_patch(r, file, sent); b["interrupts"] = 0
                b["status"] = "pending" if plan_has_beat(r, i) else "done"
                return
            if kind == "img":
                b["image"] = b["made_image"] = file; b["video"] = None; b["made_video"] = None; b["sfx_done"] = False
                if sent is not None: b["sent_image"] = sent
            elif kind == "vid":
                b["video"] = b["made_video"] = file; b["sfx_done"] = False
                if sent is not None: b["sent_video"] = sent
            elif kind == "sfx":
                b["video"] = b["made_video"] = file; b["sfx_done"] = True
            elif kind == "split":
                sp = split if isinstance(split, dict) else {}
                if sp.get("whole") or not sp.get("parts"):
                    why = _txt(sp.get("why") or "the beat splitter gave no parts", 300)
                    b.update(split_state="whole", parts=None, anchors=None, split_why=why)
                    if r.get("kind") == "adjust":   # Task F: a Split beat that fell back says so on the parent's entry too
                        note = f"split failed: beat {i + 1} was kept whole and rendered again as one shot ({why})"
                        r["adjust_notes"] = list(r.get("adjust_notes") or []) + [note]
                        self._adjust_entry(r, notes=list(r["adjust_notes"]), split_whole=why)
                else:
                    b.update(split_state="split", parts=copy.deepcopy(sp["parts"]), anchors=copy.deepcopy(sp["anchors"]), split_why=None)
                    b["own_image"] = b.get("image")   # a still the beat had before: not used by the parts (noted on anchor 1's job)
            elif kind == "anchor":
                a = b["anchors"][k]; a["image"] = file; a["retry"] = False   # a retry render is done
                if sent is not None: a["sent_image"] = sent
                if k == 0: b["image"] = b["made_image"] = file   # the beat's still is its first anchor
            elif kind == "part":
                p = b["parts"][k]; p.update(video=file, status="done", retry=False)
                if sent is not None: p["sent_video"] = sent
            elif kind == "join":
                b["video"] = b["made_video"] = file; b["sfx_done"] = False
            what = CHECK_WHAT.get(kind)
            if what and b.get("retry_what") == what: b["retry_what"] = None   # the retry render is done
            if what and checks and checks[0] == what:
                try: outcome[0] = record_checks(r, i, what, checks[1], file)
                except Exception:
                    import traceback; traceback.print_exc(); outcome[0] = None
            if kind in ("anchor", "part") and checks and checks[0] == f"{kind}{k}":
                try: outcome[0] = record_sub_checks(r, i, kind, k, checks[1], file)
                except Exception:
                    import traceback; traceback.print_exc(); outcome[0] = None
            b["interrupts"] = 0   # the step finished: an earlier interruption no longer counts
            b["status"] = "pending" if plan_has_beat(r, i) else "done"
        out = self.update(rid, f)
        out["check_outcome"] = outcome[0]
        return out

    def step_failed(self, rid, step, error, job=None):
        kind, i = step[0], step[1]
        def f(r):
            r["done_steps"] += 1; _step_time(r); r["current"] = None
            if kind == "stitch": r["stitch_error"] = "stitch: " + str(error)[:400]; r["movie"] = None; return
            r["beats"][i].update(status="error", error=str(error)[:400]); _put_job(r, r["beats"][i], step, job)
            if kind == "part" and len(step) > 2 and _item(r["beats"][i].get("parts"), step[2]): r["beats"][i]["parts"][step[2]]["status"] = "error"
        return self.update(rid, f)

    def step_cancelled(self, rid, step):
        kind, i = step[0], step[1]
        def f(r):
            r["current"] = None
            if i is not None and r["beats"][i]["status"] == "running": r["beats"][i]["status"] = "pending"
        return self.update(rid, f)

    def request_cancel(self, rid):
        """A queued run is cancelled at once; a running one stops after its current step. Outputs are kept.
        Returns (run, was_running)."""
        was = [False]
        def f(r):
            if r["status"] == "queued":
                r.update(status="cancelled", finished=time.time(), error="cancelled by you")
            elif r["status"] == "running":
                r["cancel"] = True; was[0] = True
        out = self.update(rid, f)
        if out.get("kind") == "lock" and out["status"] == "cancelled": self.chain_then(rid); out = self.get(rid) or out   # says why no movie follows
        if out.get("kind") == "adjust" and out["status"] == "cancelled": self._adjusted(rid); out = self.get(rid) or out   # the parent's entry says so
        return out, was[0]

    def finish(self, rid, cancelled=False, error=None):
        """Close the run: cancelled, or done / error from what it made. `error` forces error (an unexpected crash)."""
        def f(r):
            r["current"] = None
            for b in r["beats"]:
                if b["status"] == "running": b["status"] = "pending"
            if error:
                r.update(status="error", error=str(error)[:400])
            elif cancelled or r.get("cancel"):
                r.update(status="cancelled", error="cancelled by you")
            else:
                st, err = final_status(r)
                r.update(status=st, error=err)
            r["failed"] = failed_beats(r); r["cancel"] = False; r["finished"] = time.time()
        out = self.update(rid, f)
        if out.get("kind") == "lock": self.chain_then(rid); out = self.get(rid) or out   # the movie follows a finished lock
        if out.get("kind") == "adjust": self._adjusted(rid); out = self.get(rid) or out   # Task 7: applied to the parent when done
        return out

    def retry(self, rid):
        """Re-run only failed or missing beats: errors are cleared, finished beats are kept."""
        def f(r):
            if r["status"] in ACTIVE: raise ValueError("this run is still going")
            if any(x.get("kind") == "adjust" and x.get("parent") == r["id"] and x["status"] in ACTIVE for x in self._runs):
                raise ValueError("an adjustment of this film run is still queued or running: wait for it to finish, or cancel it first")
            for b in r["beats"]:
                if b["status"] == "error": b.update(status="pending", error=None, interrupts=0)
            if r.get("stitch_partial") and r.get("failed"): r["movie"] = None   # a partial movie is remade from all the clips
            r.update(status="queued", error=None, failed=[], cancel=False, finished=None, stitch_error=None, stitch_interrupts=0)
            if r.get("kind") == "lock": r["then_skipped"] = None   # the movie is asked again when the retried lock finishes
            if r.get("kind") == "adjust": self._adjust_entry(r, status="queued", error=None); r["reported"] = None   # reported again when it ends
        return self.update(rid, f)

    # ---- beat adjustments (Task 7) ----
    def create_adjust(self, parent_id, beat, action, state=None, patch=None, estimate=None, unlocked=None, seed=None):
        """A run with kind "adjust" for one beat of a film run, queued by seq like any run (so it waits behind its parent).
        The parent only gets an adjustments[] entry: its beats, route, splits and plan are not touched."""
        with self._lock:
            p = self._find(parent_id)
            err = adjust_refusal(p, beat, action)
            if err: raise ValueError(err)
            self._seq += 1; rid = secrets.token_hex(4); now = time.time()
            f = _adjust_fields(p, beat, action, patch, seed)
            un = dict(p.get("unlocked") or {}); un.update(unlocked or {})
            run = dict(id=rid, seq=self._seq, job="film-" + rid, status="queued", created=now, started=None, finished=None, updated=now,
                       title=f"{p.get('title') or 'Film'}: {ADJUST_LABEL[action]}, beat {beat + 1}"[:200], unlocked=un, error=None,
                       failed=[], cancel=False, done_steps=0, current=None, state=state, estimate=copy.deepcopy(estimate), **f)
            run["adjust_notes"] = adjust_summary(run)
            p.setdefault("adjustments", []).append(dict(id=rid, beat=beat, action=action, state=state,
                                                        estimated_s=(estimate or {}).get("seconds"), actual_s=None, created=now,
                                                        status="queued", notes=list(run["adjust_notes"])))
            p["updated"] = now
            self._runs.append(run); self._save(); self.cond.notify_all()
            return copy.deepcopy(run)

    def _adjust_entry(self, r, **kw):
        """Update the parent's adjustments[] entry of adjust run r (call under the lock)."""
        try: p = self._find(r.get("parent"))
        except KeyError: return
        for e in p.get("adjustments") or []:
            if e.get("id") == r["id"]: e.update(kw); p["updated"] = time.time()

    def _sync_adjust(self, r):
        """The first start of an adjust run: its copy of the parent is taken again (the parent has finished by now,
        runs go in seq order), so it re-stitches the parent's movie as it is. Done once: a resumed run keeps its work."""
        if r.get("synced"): return
        r["synced"] = True; r["synced_at"] = time.time()
        try: p = self._find(r["parent"])
        except KeyError: r["adjust_error"] = "the film run this adjusts is no longer kept"; return
        if r.get("action") == "patch" and r.get("patch"):   # the lock may have changed since it was asked (an earlier adjustment)
            old = r["patch"]
            try: new = patch_spec(p, r["beat"], old.get("state"), old.get("cast_index"))
            except ValueError as e:   # never overwrite another patch look: the run ends with an error, the reason stays on the run
                old["stale"] = _why(e)
                r["adjust_error"] = "the patch no longer applies: the film run's cast lock changed since it was asked (the reason is on the run)"
                self._adjust_entry(r, status="running", stale=old["stale"]); return   # Task F: the reason shows in the drawer too
            if (new["base_state"], new["base_file"]) != (old.get("base_state"), old.get("base_file")): r["patch"] = new
            else: old["was_state"] = new["was_state"]
        f = _adjust_fields(p, r["beat"], r["action"], r.get("patch"), route=r["route"])
        r.update(beats=f["beats"], lock=f["lock"], splits=f["splits"], stitch_partial=f["stitch_partial"], sound=f["sound"],
                 restitch=_have(p.get("movie")))
        r["adjust_notes"] = adjust_summary(r)
        self._adjust_entry(r, status="running", notes=list(r["adjust_notes"]))

    def _adjusted(self, rid):
        """An adjust run has ended: applied to its parent when done (once), else the parent's entry says why nothing
        changed. The on_adjust hook gets the message for the event log. Never raises."""
        with self._lock:
            try: a = self._find(rid)
            except KeyError: return
            if a.get("kind") != "adjust" or a["status"] in ACTIVE or a.get("applied") or a.get("reported"): return
            try: p = self._find(a["parent"])
            except KeyError: p = None
            lbl = f"adjustment {rid} ({ADJUST_LABEL.get(a.get('action'), 'Adjust')}, beat {a['beat'] + 1})"
            if p is None: msg, level = f"{lbl} ended {a['status']}: its film run is no longer kept, so nothing was applied", "warn"
            elif a["status"] == "done":
                try:
                    was_active, was_err = p["status"] in ACTIVE, p.get("error")
                    q = copy.deepcopy(p); apply_adjustment(q, a); p.clear(); p.update(q)
                    a["applied"] = p["updated"] = time.time()
                    msg, level = (f"{lbl}: the new beat replaced beat {a['beat'] + 1} of film run {p['id']} (the old outputs are kept in "
                                  "the beat's history)"), "info"
                    if was_active and a.get("movie"): msg += "; the film run is going again, so it stitches its movie again (the adjustment's movie was not used)"
                    else: msg += "; the movie was re-stitched" if a.get("movie") else "; no movie to re-stitch"
                    if p.get("fixed_by") == rid and p["status"] == "done" and was_err: msg += f"; film run {p['id']} is now done (it was: {was_err})"
                    elif p["status"] == "error" and p.get("error") != was_err: msg += f"; film run {p['id']} still has an error: {p.get('error')}"
                except Exception as e:
                    traceback.print_exc()
                    msg, level = f"{lbl}: applying it FAILED ({_why(e)}): film run {p['id']} is unchanged", "error"
            else:
                self._adjust_entry(a, status=a["status"], error=a.get("error"))
                msg, level = (f"{lbl} ended {a['status']}" + (f" ({a['error']})" if a.get("error") else "")
                              + f": film run {p['id']} is unchanged"), "warn"
            a["reported"] = a["updated"] = time.time(); self._save(); self.cond.notify_all()   # reported: done once (resume_all)
            if self.on_adjust:
                try: self.on_adjust(copy.deepcopy(p) if p else None, copy.deepcopy(a), msg, level)
                except Exception: traceback.print_exc()

    # ---- lock -> movie as one server chain (Task 6) ----
    def set_then(self, rid, then):
        """Ask a lock run that is still going to start this film run (the normalised body) when it finishes."""
        def f(r):
            if r.get("kind") != "lock": raise ValueError("that is not a cast lock")
            if r["status"] not in ACTIVE: raise ValueError("the cast lock is not going any more: start the movie directly")
            if r.get("then"): raise ValueError("a movie is already queued behind this cast lock")   # never replaced silently
            if r.get("then_run"): raise ValueError("the movie was already started")
            r["then"] = then; r["then_skipped"] = None
        return self.update(rid, f)

    def chain_then(self, rid):
        """Once a lock run has ended: start its film run (lock = this lock, its accepted split flags, its stack and
        pinned unlocks) or record why not. Done once: `then_run` / `then_skipped` close it. Returns the new film run (a
        copy) or None. Nothing here can raise into the caller: a problem becomes `then_skipped`."""
        with self._lock:
            try: r = self._find(rid)
            except KeyError: return None
            t = r.get("then")
            if r.get("kind") != "lock" or not isinstance(t, dict) or r.get("then_run") or r.get("then_skipped") or r["status"] in ACTIVE: return None
            film, why, notes = None, None, list(t.get("notes") or [])   # notes: what the page's body had that the chain ignored
            if r["status"] != "done":
                why = ("the movie was not started: the cast lock was cancelled" if r["status"] == "cancelled" else
                       "the movie was not started: the cast lock stopped with an error" + (f" ({r['error']})" if r.get("error") else ""))
            else:
                from . import castlock
                lk = keep_must_show(castlock.film_lock(r.get("lock")), r.get("lock"))
                errs = castlock.lock_errors(lk)
                refused = castlock.lock_refusal(r)   # as film_run does for a lock id (a done lock always passes)
                stale = then_staleness(r.get("lock"), t)   # Task F: beats / idea / cast edited after the lock was planned
                if refused: why = "the movie was not started: " + refused
                elif stale: why = "the movie was not started: " + stale
                elif errs: why = "the movie was not started: the cast lock does not fit this film: " + "; ".join(errs[:4])
                else:
                    try:
                        splits, snote = splits_from(lk, r, t.get("splits"))   # the lock run's accepted flags unless the page chose
                        if snote: notes.append(snote)
                        film = self.create(t["beats"], t.get("route") or {}, t.get("cast") or [], only=t.get("only") or "all",
                                           make_movie=t.get("make_movie"), stack=r.get("stack"), title=t.get("title") or "",
                                           stitch_partial=t.get("stitch_partial"), force=t.get("force"), sound=t.get("sound"),
                                           unlocked=r.get("unlocked"), lock=lk, splits=splits, lock_id=rid, flags=r.get("flags"),
                                           _defer_save=True)
                    except (ValueError, KeyError, TypeError) as e: why = f"the movie was not started: {_why(e)}"
            if film: r["then_run"] = film["id"]; r["then_skipped"] = None
            else: r["then_skipped"] = why
            r["updated"] = time.time(); self._save(); self.cond.notify_all()
            msg = (f"film run {film['id']} started after cast lock {rid} finished (the movie follows on its own)" if film else f"cast lock {rid}: {why}")
            if self.on_chain:
                try: self.on_chain(copy.deepcopy(r), copy.deepcopy(film) if film else None, msg, "info" if film else "warn", notes)
                except Exception: traceback.print_exc()
            return copy.deepcopy(film) if film else None

    # ---- hidden stacks (Task 8) ----
    def hidden_jobs(self, un, only=None):
        """The umbrella job ids ("film-<id>") of the runs a caller with unlocked stacks `un` may not see (run_visible).
        only: check just these umbrella job ids. Their step jobs ("film-<id>.<n>") are hidden with them (job_hidden)."""
        hid = hidden_files(un)
        with self._lock:
            return {r["job"] for r in self._runs if (only is None or r["job"] in only) and not run_visible(r, un, hid)}


STALE_THEN = "the film changed since the cast lock was planned: re-lock, then Make the movie"


def then_staleness(lock, t):
    """Why the movie body `t` (kept with a lock run) no longer fits the lock's plan, or None. Compares the body's beats,
    its `idea` and its `lock_cast` (the cast as the lock got it; else the film's cast) with the fingerprint the plan was
    made from (castlock.staleness). A lock without a fingerprint, or one planned without beats, cannot be compared:
    only what it recorded is checked; a body without `idea` (an older page) does not compare the idea."""
    from . import castlock
    fp = (lock or {}).get("fingerprint") or {}
    t = t if isinstance(t, dict) else {}
    n_plan = len((lock or {}).get("beats") or []) or len(fp.get("beats") or [])
    beats = list(t.get("beats") or [])
    if n_plan and len(beats) != n_plan:
        return f"{STALE_THEN} (the cast lock was planned for {n_plan} beats, the movie has {len(beats)})"
    if not fp: return None
    cast = t.get("lock_cast") if isinstance(t.get("lock_cast"), list) else (t.get("cast") or [])
    st = castlock.staleness(lock, cast, beats, t.get("idea") or "")
    ch = st.get("changed") or {}
    what = []
    if "idea" in t and t.get("idea") is not None and ch.get("idea"): what.append("the idea")
    if ch.get("cast"): what.append("cast picture " + ", ".join(str(i + 1) for i in ch["cast"]))
    if fp.get("beats"):
        if ch.get("beat_count"): what.append("the number of beats")
        elif ch.get("beats"): what.append(("beat " if len(ch["beats"]) == 1 else "beats ") + ", ".join(str(i + 1) for i in ch["beats"]))
    return f"{STALE_THEN} (changed: {'; '.join(what)})" if what else None


def then_body(raw, stack, parse, inputs, cast_files, lock=None):
    """(the film body a lock run keeps for its chain, None) or (None, the refusal to return); app._then_body passes the real
    parse (FilmRunReq), inputs (_film_inputs) and cast_files (_lock_cast_files). The film run takes the lock's stack and
    looks: whatever the body says about `stack`, `lock`, `lock_id` is ignored and said in `notes`. `idea` and `lock_cast`
    (the cast as the lock got it) are kept for then_staleness. lock: the lock record when the body is queued behind a
    running lock (/then): a body whose beats no longer fit the lock's plan is refused at once."""
    raw = raw if isinstance(raw, dict) else {}
    notes = []
    if raw.get("lock") or raw.get("lock_id"): notes.append("the movie's own lock / lock_id were ignored: it uses this cast lock")
    if raw.get("stack") and raw.get("stack") != stack: notes.append("the movie's own stack was ignored: it uses the cast lock's stack")
    try: fr_ = parse({**{k: v for k, v in raw.items() if k not in ("lock", "lock_id", "stack", "idea", "lock_cast")}, "stack": stack})
    except Exception as e: return None, {"ok": False, "error": "the movie to start after the lock is not valid: " + str(e).splitlines()[0][:200]}
    chk = inputs(fr_)
    if not isinstance(chk, tuple): return None, chk
    cast, rt, sound = chk
    lock_cast = None
    if raw.get("lock_cast") is not None:
        try: lock_cast = list(cast_files(raw.get("lock_cast")))
        except Exception as e: return None, {"ok": False, "error": "the movie's cast lock cast is not valid: " + _why(e)}
    idea = raw.get("idea")
    out = dict(beats=fr_.beats, route=rt, cast=cast, title=fr_.title, make_movie=bool(fr_.make_movie), only=fr_.only,
               stitch_partial=bool(fr_.stitch_partial), force=bool(fr_.force), sound=sound, splits=fr_.splits, notes=notes,
               idea=None if idea is None else str(idea)[:20000], lock_cast=lock_cast)
    if lock is not None:
        stale = then_staleness(lock, out)
        if stale: return None, {"ok": False, "error": stale}
    return out, None


def plan_has_beat(run, i):
    return any(s[1] == i for s in plan(run))


def public(run, secs=None):
    """The run as the API shows it (no unlock record). secs: what each kind of step takes, for eta_s."""
    r = {k: v for k, v in run.items() if k not in ("unlocked", "then")}   # `then` holds the film body (prompts) of a waiting chain
    ns = set(missing_stills(run))
    lock_run = run.get("kind") == "lock"
    r["beats"] = [{**b, "needs_still": i in ns} if lock_run else
                  {**b, "needs_still": i in ns, "must_show": must_show(run, i) or None, "job_ids": dict(b.get("job_ids") or {})}
                  for i, b in enumerate(run["beats"])]
    r["needs_still"] = sorted(ns)
    steps = plan(run)
    r["remaining"] = len(steps) if run["status"] in ACTIVE else 0
    r["total_steps"] = run.get("done_steps", 0) + r["remaining"]
    # Task 8: what the Production view reads (it computes nothing itself)
    r.update(stages=stages(run, steps), counts=counts(run), eta_s=eta_s(run, steps, secs), lock_summary=lock_summary(run))
    if lock_run:
        from . import castlock
        r.update(castlock.public_extra(run))
        r["then_pending"] = bool(run.get("then")) and not run.get("then_run") and not run.get("then_skipped")
    else:
        r["flags"] = list(run.get("flags") or []); r["adjustments"] = list(run.get("adjustments") or [])
        try: r["auto_retry"] = bool(_setting("auto_retry_checks"))   # Task F: the view words "missed: needs you" from it
        except Exception: r["auto_retry"] = None
    return r


# ---- what the Production view reads (Task 8) ---------------------------------------------------------------------------
# stages: [{id, label, state}] in strip order, stages that do not apply left out; counts: check outcomes over beats;
# eta_s: what the steps left take, each kind by itself; lock_summary: who is in which look in which beats; flags: the lock's
# review flags copied at creation; per beat must_show and job_ids ({"image", "video", "sound"}: the step jobs, for
# "What was sent"; anchors and parts keep theirs as item["job"], the patch look as patch["job"]).
STAGES = (("cast", "Cast"), ("looks", "Looks"), ("script", "Script"), ("sculpt", "Sculpt"), ("timeline", "Timeline"),
          ("checks", "Checks"), ("movie", "Movie"))
STAGE_OF = {"look": "looks", "patchlook": "looks", "split": "sculpt", "anchor": "sculpt", "img": "timeline", "vid": "timeline",
            "part": "timeline", "join": "timeline", "sfx": "timeline", "stitch": "movie"}
STEP_S_KEEP = 200   # step times kept per run for eta_s
HIDDEN = "(hidden)"


def _step_time(r):
    """Record how long the step that just ended took and what kind it was (current is set by beat_running). Call inside update."""
    c = r.get("current") or {}; t = c.get("t")
    if isinstance(t, (int, float)) and not isinstance(t, bool):
        r["step_s"] = (list(r.get("step_s") or []) + [round(max(0.0, time.time() - t), 1)])[-STEP_S_KEEP:]
        r["step_k"] = (list(r.get("step_k") or []) + [c.get("kind")])[-STEP_S_KEEP:]


def _put_job(r, b, step, job):
    """Keep the step's job id where the Production view looks for it. Call inside update."""
    if not job: return
    kind = step[0]; k = step[2] if len(step) > 2 else None
    if kind in ("anchor", "part"):
        it = _item(b.get("anchors" if kind == "anchor" else "parts"), k)
        if it: it["job"] = job
    elif kind == "patchlook":
        if isinstance(r.get("patch"), dict): r["patch"]["job"] = job
    else:
        key = {"img": "image", "look": "image", "vid": "video", "join": "video", "sfx": "sound"}.get(kind)
        if key:
            if not isinstance(b.get("job_ids"), dict): b["job_ids"] = {}
            b["job_ids"][key] = job


def _lock_has_uses(run):
    lk = run.get("lock") if isinstance(run.get("lock"), dict) else {}
    return any(isinstance(b, dict) and b.get("uses") for b in lk.get("beats") or [])


def stages(run, steps=None, setting=None):
    """The stage strip: [{"id", "label", "state": "done" | "active" | "todo"}]. A stage is unfinished while the plan still
    has steps of it (or, for the timeline, a beat failed or misses its still); the first unfinished stage is "active"
    while the run is running, the rest "todo". Cast and Looks only with a cast lock, Sculpt only with split beats,
    Checks only when checks are on and the lock features someone, Movie only when a movie is asked for."""
    st = setting or _setting
    if steps is None:
        try: steps = plan(run)
        except Exception: steps = []
    # a finished run's stages stay done when its outputs are deleted later (plan() would ask for them again)
    left = {STAGE_OF.get(s[0]) for s in steps} if run.get("status") != "done" else set()
    lk = run.get("lock") if isinstance(run.get("lock"), dict) else {}
    beats = run.get("beats") or []
    if run.get("kind") == "lock":   # a lock run makes the looks; the film's stages follow in its film run
        ids = ["cast", "looks", "script"]
    else:
        ids = (["cast", "looks"] if lk.get("characters") else []) + ["script"]
        if any(isinstance(b, dict) and b.get("split_state") == "split" for b in beats) or \
                (run.get("only") == "all" and any(isinstance(i, int) and 0 <= i < len(beats) for i in run.get("splits") or [])):
            ids.append("sculpt")
        ids.append("timeline")
        try: on = bool(st("check_beats"))
        except Exception: on = True
        had = any((b.get("checks") or {}) for b in beats if isinstance(b, dict))
        if _lock_has_uses(run) and (on or had): ids.append("checks")
        if run.get("make_movie") or run.get("restitch") or run.get("movie"): ids.append("movie")
    mine = {run["beat"]} if run.get("kind") == "adjust" and isinstance(run.get("beat"), int) else set(range(len(beats)))
    stuck = False   # the timeline cannot finish: a beat of this run failed, or misses its still on the server
    if run.get("kind") != "lock":
        stuck = any(beats[i].get("status") == "error" for i in mine if 0 <= i < len(beats)) or \
            any(i in mine for i in missing_stills(run))
    def unfinished(sid):
        if sid in ("timeline", "checks"): return "timeline" in left or stuck
        if sid == "movie": return not run.get("movie")
        if sid == "looks" and run.get("kind") == "lock": return "looks" in left or any(b.get("status") == "error" for b in beats)
        return sid in left
    going = run.get("status") == "running"; active = False; out = []
    labels = dict(STAGES)
    for sid, _ in STAGES:
        if sid not in ids: continue
        if not unfinished(sid): state = "done"
        elif going and not active: state = "active"; active = True
        else: state = "todo"
        out.append(dict(id=sid, label=labels[sid], state=state))
    return out


def counts(run):
    """{"passed", "retried", "attention", "failed"} over beats: failed = the beat's render failed; attention = a check
    still misses (needs you); retried = a miss, then a pass after the automatic retry (a part or anchor counts for its
    beat); passed = checked with at least one pass and no miss. Beats not checked (yet), or whose checks were all
    unavailable or skipped, are not counted."""
    c = dict(passed=0, retried=0, attention=0, failed=0)
    for b in run.get("beats") or []:
        if not isinstance(b, dict): continue
        items = [x for x in (b.get("anchors") or []) + (b.get("parts") or []) if isinstance(x, dict)]
        res = [x for v in (b.get("checks") or {}).values() if isinstance(v, list) for x in v if isinstance(x, dict)]
        res += [x for it in items for x in (it.get("checks") or []) if isinstance(x, dict)]
        if b.get("status") == "error": c["failed"] += 1
        elif b.get("needs_attention") or any(it.get("needs_attention") for it in items): c["attention"] += 1
        elif int(b.get("retries") or 0) > 0 or any(int(it.get("retries") or 0) > 0 for it in items): c["retried"] += 1
        elif any(x.get("status") == "pass" for x in res): c["passed"] += 1
    return c


def _again(run, steps):
    """The renders that the checks will likely ask for on top of `steps`: ([kinds], how likely). What misses a check is made once
    more while auto_retry_checks is on; this run's own stills and clips tell how often that is."""
    bs = run.get("beats") or []; its = [x for b in bs for x in ((b.get("anchors") or []) + (b.get("parts") or []) or [b])]
    had = [bool(x.get("retries")) for x in its if x.get("checks") or x.get("retries")]
    if not any(had) or not _setting("auto_retry_checks"): return [], 0
    open_ = {}   # what can still be tried again, once each: a still or part of a split beat, else the whole beat
    for s in steps:
        if s[0] in ("anchor", "part"): x = _item(bs[s[1]].get(s[0] + "s"), s[2]); key = s
        elif s[0] in ("img", "vid"): x = bs[s[1]]; key = s[1]
        else: continue
        if not x.get("retries"): open_.setdefault(key, s[0])
    return list(open_.values()), sum(had) / len(had)


def eta_s(run, steps=None, secs=None):
    """Seconds left: every step left at what its own kind takes (a still takes seconds, a clip minutes), less what the step
    being made has already run, plus the second tries that are to be expected. What a kind takes: the median of this run's
    own, else `secs` ({kind: seconds}, known from before), else the median of all its steps. None until 2 steps have
    finished, and once the run is no longer going."""
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0
    xs = [float(x) for x in run.get("step_s") or [] if num(x)]
    if run.get("status") not in ACTIVE or len(xs) < 2: return None
    if steps is None: steps = plan(run)
    own = {}
    for k, x in zip(reversed(run.get("step_k") or []), reversed(run.get("step_s") or [])):   # from the end: an older run knows only its last kinds
        if num(x): own.setdefault(k, []).append(float(x))
    takes = lambda k: statistics.median(own[k]) if k in own else float((secs or {}).get(k) or statistics.median(xs))
    c = run.get("current") or {}; been = min(max(0.0, time.time() - c["t"]), takes(c.get("kind"))) if steps and num(c.get("t")) else 0
    more, often = _again(run, steps)
    return int(round(sum(takes(s[0]) for s in steps) - been + often * sum(takes(k) for k in more)))


def lock_summary(run):
    """{"characters": [{"cast_index", "name", "cast_file", "states": [{"id", "label", "file", "beats"}]}]} from the run's
    lock (file: the patch picture, else the front view; beats: the beat indexes that use the look), or None."""
    lk = run.get("lock")
    if not isinstance(lk, dict) or not lk.get("characters"): return None
    cast = run.get("cast") or []
    used = {}
    for b in lk.get("beats") or []:
        if not isinstance(b, dict) or not isinstance(b.get("beat"), int): continue
        for u in b.get("uses") or []:
            if isinstance(u, dict): used.setdefault((u.get("cast_index"), u.get("state")), set()).add(b["beat"])
    chars = []
    for c in lk["characters"]:
        if not isinstance(c, dict): continue
        ci = c.get("cast_index"); sts = []
        for s in c.get("states") or []:
            if not isinstance(s, dict): continue
            fs = s.get("files") if isinstance(s.get("files"), dict) else {}
            f = fs.get("patch") or fs.get("front") or next((v for v in fs.values() if v), None)
            sts.append(dict(id=s.get("id"), label=s.get("label") or s.get("id"), file=f, beats=sorted(used.get((ci, s.get("id")), ()))))
        ok = isinstance(ci, int) and not isinstance(ci, bool)
        chars.append(dict(cast_index=ci, name=c.get("name") or (f"person {ci + 1}" if ok else "the person"),
                          cast_file=cast[ci] if ok and 0 <= ci < len(cast) else None, states=sts))
    return {"characters": chars}


def flag_list(flags):
    """The lock's review flags as a film run keeps them: [{"beat", "kind", "reason", "action", "accepted"}] (a flag without
    a decision counts as its default, as for the split flags)."""
    out = []
    for f in flags or []:
        if not isinstance(f, dict): continue
        b = f.get("beat")
        out.append(dict(beat=b if isinstance(b, int) and not isinstance(b, bool) else None, kind=_txt(f.get("kind"), 40) or None,
                        reason=_txt(f.get("reason"), 400), action=_txt((f.get("suggest") or {}).get("action"), 40) or None,
                        accepted=bool(f["accepted"] if "accepted" in f else f.get("default"))))
    return out


# ---- hidden stacks (Task 8): the rule /api/film/runs/{id} (404) and /api/jobs (blanked) apply --------------------------
BEAT_FILE_KEYS = ("image", "video", "made_image", "made_video", "own_image", "movie")


def _beat_files(b):
    """Every file a beat (or a history entry of one) names: outputs, rejected and checked outputs, look files, anchors, parts."""
    if not isinstance(b, dict): return []
    out = [b.get(k) for k in BEAT_FILE_KEYS]
    for k in ("rejected", "checked", "files"):
        v = b.get(k)
        out += list(v.values()) if isinstance(v, dict) else [v]
    for k, media in (("anchors", "image"), ("parts", "video")):
        out += [f for x in (b.get(k) or []) if isinstance(x, dict) for f in (x.get(media), x.get("rejected"))]
    return out


def run_files(run):
    """Every file name a run refers to (cast, movie, lock looks, beats and their history, the patch look and its base)."""
    from . import castlock
    files = list(run.get("cast") or []) + [run.get("movie")] + castlock.lock_files(run.get("lock"))
    for b in run.get("beats") or []:
        if not isinstance(b, dict): continue
        files += _beat_files(b) + [f for h in (b.get("history") or []) for f in _beat_files(h)]
    files += [(run.get("patch") or {}).get(k) for k in ("file", "base_file")]
    return [f for f in files if f and isinstance(f, str)]


def hidden_files(un):
    """The file names hidden from a caller with unlocked stacks `un` (stacks.is_hidden for all files at once)."""
    from . import stacks
    if stacks.STORE is None: return set()
    un = set(un or ()); pinned = [s for s in stacks.STORE.all() if s.get("pin")]
    return ({f for s in pinned if s["id"] not in un for f in s.get("items") or []}
            - {f for s in pinned if s["id"] in un for f in s.get("items") or []})


def run_visible(run, un, hidden=None):
    """May a caller with unlocked stacks `un` see this run? Not when its stack is hidden (or gone) and not unlocked, nor
    when any file it refers to sits in a hidden stack. hidden: hidden_files(un), when already known."""
    from . import stacks
    un = set(un or ())
    sid = run.get("stack")
    if sid:
        st = stacks.STORE.get(sid) if stacks.STORE is not None else None
        if st is None or (st.get("pin") and sid not in un): return False
    hid = hidden_files(un) if hidden is None else hidden
    return not any(os.path.basename(f) in hid for f in run_files(run))


def job_run(jid):
    """The umbrella job id ("film-<run id>") of a film run's own job or of one of its step jobs ("film-<run id>.<n>")."""
    s = str(jid or "")
    return s.split(".", 1)[0] if s.startswith("film-") else None


def job_hidden(j, un, film_hidden=()):
    """The /api/jobs rule (app._job_hidden): a job whose output sits in a hidden stack, that was made for a hidden (or
    dropped) stack, or that belongs to a film run the caller may not see (film_hidden = RunStore.hidden_jobs(un))."""
    from . import stacks
    f = j.get("file")
    if f and stacks.is_hidden(os.path.basename(str(f)), un): return True
    sid = j.get("stack")
    if sid:
        st = stacks.STORE.get(sid)
        if st is None or (st["pin"] and sid not in un): return True   # a dropped stack: stay quiet
    return bool(film_hidden) and job_run(j.get("id")) in film_hidden


def blank_job(j):
    """A hidden job as /api/jobs shows it: no file, prompt or sent record (check reasons, part prompts and adjustment
    notes live there), and no error text; a film job's phase (it can name a person) says (hidden)."""
    j.update(file=None, prompt="", hidden=True, sent=None, req=None)   # req: the saved request (prompt, negative, stack) leaves too
    if j.get("error"): j["error"] = HIDDEN
    if j.get("phase") and job_run(j.get("id")): j["phase"] = HIDDEN
    return j


# ---- hiding model-fed text (omt-show Task 2) -----------------------------------------------------------------------------
# Pure functions, applied at the API exits AFTER the stack blanking (blank_job / job_hidden), so the Troubleshooting
# unlock can never reopen a stack-hidden job: they only clear fields, never fill them. All return a deep copy with
# prompts_hidden=True on the top-level object. "Cleared" = a string becomes "", anything else (dict/list: sent, req,
# draft, then ...) becomes None; the key stays so the pages do not break on a missing key. A key that is absent stays absent.
# Kept: title, line, file names, states, scores, check labels.
REDACT_KEYS = frozenset(("prompt", "negative", "negative_prompt", "motion", "sent", "sent_image", "sent_video", "req", "draft",
                         "then", "adjust_notes", "must_show", "retry_hint"))   # cleared at any depth (beats, anchors, parts, history[], patch.sent ...)
PATCH_TEXT_FIELDS = ("prompt", "change", "sent")   # a patch beat's run["patch"]
# A cast-lock run (kind "lock", castlock.public_extra's run; the same fields are blanked inside run["lock"] of any run kind): its "beats" are the looks; these hold the model-fed text
# of a look: desc (the state's description), base_desc (the base state's, for a patch) and change (the patch's change).
# A look's "sent" ({view: what was sent}) and the run's "draft"/"then" are in REDACT_KEYS.
LOCK_TEXT_FIELDS = ("desc", "base_desc", "change")


def _blanked(v): return "" if isinstance(v, str) else None


# A failure's text can quote the prompt (writer exceptions, refusals): redaction replaces any "error" string, at any depth
# (run, beats, anchors, parts, history), with HIDDEN_ERROR, except these known-neutral ones (prefix match).
NEUTRAL_ERRORS = ("cancelled by you", "the server stopped while this was running")
HIDDEN_ERROR = "failed (details hidden: unlock Troubleshooting)"   # same text as privacy.HIDDEN_ERROR (a test pins it)


def _redact_walk(o, extra=()):
    if isinstance(o, dict):
        if o.get("check") == "must_show":   # a must-show check result quotes the must-show sentence: keep ok/status/score/label
            for k in ("reason", "detail"):
                if k in o: o[k] = _blanked(o[k])
        for k in list(o):
            if k in REDACT_KEYS or k in extra: o[k] = _blanked(o[k])
            elif k == "error" and isinstance(o[k], str) and o[k] and o[k] != HIDDEN and not o[k].startswith(NEUTRAL_ERRORS): o[k] = HIDDEN_ERROR
            else: _redact_walk(o[k], extra)
    elif isinstance(o, list):
        for x in o: _redact_walk(x, extra)


def redact_job(j):
    """A job record as /api/jobs shows it: prompt, negative, sent, sent_image, sent_video, req (and the other REDACT_KEYS) cleared."""
    r = copy.deepcopy(j); _redact_walk(r); r["prompts_hidden"] = True
    return r


def redact_run(run):
    """A run as public(run) shows it (film, adjust or lock), REDACT_KEYS cleared at any depth (beats, anchors[], parts[],
    history[], patch.sent), plus run["patch"].prompt/change/sent, adjustments[].notes, and for a lock run the looks' LOCK_TEXT_FIELDS."""
    r = copy.deepcopy(run)
    extra = LOCK_TEXT_FIELDS if r.get("kind") == "lock" else ()
    _redact_walk(r, extra)
    if isinstance(r.get("lock"), dict):   # film and adjust runs carry the lock plan (characters[].states[].desc/.change)
        _redact_walk(r["lock"], LOCK_TEXT_FIELDS)
    for f in r.get("flags") or []:   # a lock flag's reason is built with the state's desc
        if isinstance(f, dict) and "reason" in f: f["reason"] = _blanked(f["reason"])
    if isinstance(r.get("patch"), dict):
        for k in PATCH_TEXT_FIELDS:
            if k in r["patch"]: r["patch"][k] = _blanked(r["patch"][k])
    for a in r.get("adjustments") or []:
        if isinstance(a, dict) and "notes" in a: a["notes"] = _blanked(a["notes"])
    r["prompts_hidden"] = True
    return r


def redact_event(e):
    """An event: its msg becomes "rewrote the prompt" when the event carries quotes_prompt (set where the event is written)."""
    r = copy.deepcopy(e)
    if r.get("quotes_prompt"): r["msg"] = "rewrote the prompt"
    r["prompts_hidden"] = True
    return r


def redact_lock_out(out):
    """A cast-lock reply (app._lock_out, or lock/run's {run, lock, estimate}): redact_run over the whole reply (lock plan, flags,
    draft/then) and over its "run" (a lock run's looks carry their own desc/change)."""
    r = redact_run(out)
    if isinstance(out.get("run"), dict): r["run"] = redact_run(out["run"])
    return r


def redact_lib(e):
    """A library entry: its prompt (and any sent/req) cleared."""
    r = copy.deepcopy(e); _redact_walk(r); r["prompts_hidden"] = True
    return r


# ---- adherence checks after each still / clip (Task 4) --------------------------------------------------------------
# Torch-free orchestration: the detectors (face, pose, frames) and the must-show writer are passed in, so tests use
# stubs and app.py passes the real ones. Nothing here may fail, stall or mark a step: every problem becomes an
# "unavailable" result (checks.py), and only a "miss" can mark a beat or trigger the one automatic retry.
# Where results live: beat["checks"] = {"image": [Result], "video": [Result]} (Result reasons can name characters and
# quote the must-show sentence: blank them for hidden stacks), beat["checked"] = {what: the output file checked},
# beat["retries"], beat["needs_attention"], beat["retry_hint"] (the must-show reason), beat["retry_what"], beat["rejected"].
CHECK_WHAT = {"img": "image", "vid": "video"}
WRITER_TIMEOUT_FLOOR = 5   # seconds: the must-show writer call gets what is left of check_budget_s, at least this


def _mtime(f):
    try: return os.path.getmtime(os.path.join(OUT_DIR, os.path.basename(str(f)))) if OUT_DIR and f else None
    except OSError: return None


def stale_before_lock(run, setting=None):
    """A film run with a cast lock: a beat still made before the lock's newest look was drawn from other references,
    so it (and its clip, which starts from it) is rendered again, with a note on the beat. A re-lock that reused every
    look leaves stills made after those looks alone. Switch: rerender_before_lock (Models & Settings). Returns the
    indexes cleared."""
    st = setting or _setting
    if not run.get("lock") or not st("rerender_before_lock"): return []
    from . import castlock
    looks = [t for t in (_mtime(f) for f in castlock.lock_files(run["lock"])) if t is not None]
    if not looks: return []
    newest, out = max(looks), []
    for i, b in enumerate(run["beats"]):
        t = _mtime(b.get("image")) if b.get("image") and not b.get("image_local") else None
        if t is not None and t < newest:
            b.update(image=None, video=None, stale_note="its still was made before the cast lock's looks: rendered again from the lock")
            out.append(i)
    return out


def _setting(name):
    from . import writerprompts
    return writerprompts.setting(name)


def _txt(v, n=240): return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _why(e): return str(e).strip() or type(e).__name__


def _lock_beat(run, i):
    for b in ((run.get("lock") or {}).get("beats") or []):
        if isinstance(b, dict) and b.get("beat") == i: return b
    return None


def keep_must_show(lk, src):
    """castlock.film_lock keeps only each beat's uses; copy the analyser's one-sentence must_show onto it too."""
    src_beats = {b.get("beat"): b for b in ((src or {}).get("beats") or []) if isinstance(b, dict)}
    for b in (lk or {}).get("beats") or []:
        ms = _txt((src_beats.get(b.get("beat")) or {}).get("must_show"))
        if ms: b["must_show"] = ms
    return lk


def must_show(run, i): return _txt((_lock_beat(run, i) or {}).get("must_show"))


def check_people(run, i):
    """([(name, reference picture path or None)], expected person count) for beat i, or None when the beat has no lock
    uses (no lock, or the analyser gave the beat nobody): then nothing is checked."""
    b = _lock_beat(run, i)
    if not b or not b.get("uses"): return None
    chars = {c.get("cast_index"): c for c in (run.get("lock") or {}).get("characters") or [] if isinstance(c, dict)}
    people, seen = [], set()
    for u in sorted(b["uses"], key=lambda u: (u.get("cast_index") if isinstance(u.get("cast_index"), int) else 99)):
        ci = u.get("cast_index")
        if ci in seen: continue
        seen.add(ci); c = chars.get(ci) or {}
        s = next((x for x in c.get("states") or [] if x.get("id") == u.get("state")), None)
        fs = (s or {}).get("files") or {}
        f = fs.get("patch") or fs.get("front")
        ref = (os.path.join(OUT_DIR, os.path.basename(f)) if OUT_DIR else f) if _have(f) else None
        people.append((c.get("name") or (f"person {ci + 1}" if isinstance(ci, int) else "the person"), ref))
    return people, len(people)


def clip_seconds(path, default=None):
    """A clip's length from ffprobe; `default` when it cannot be read."""
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        v = float(out)
        if v > 0 and math.isfinite(v): return v
    except Exception: pass
    return default


def run_checks(run, i, what, output_path, det, ask_must_show, setting=None, must_text=None, must_skip=None):
    """The adherence checks for beat i's still ("image") or clip ("video"), as switched on in Models & Settings.
    [] when check_beats is off, every check is off, or the beat has no lock uses. det: an object with face_similarity,
    pose_people, extract_frames (backend.detectors or a stub). ask_must_show(must_show, [(label, frame path)]) ->
    {"shows": bool, "reason": str}. must_text: check against this sentence instead of the beat's (a split part);
    must_skip: record the must-show check as skipped with this reason (an anchor still). Never raises."""
    from . import checks
    st = setting or _setting
    if not st("check_beats"): return []
    who = check_people(run, i)
    if who is None: return []
    people, expected = who
    do = [k for k in ("face", "pose", "must_show") if st("check_" + k)]
    if not do: return []
    b = (run.get("beats") or [{}])[i] if i < len(run.get("beats") or []) else {}
    t0 = time.time(); budget = float(st("check_budget_s") or 20)
    tmp = None
    try:
        if what == "video":
            labels = checks.frame_times(clip_seconds(output_path, default=b.get("seconds") or 5))
            tmp = tempfile.mkdtemp(prefix="omt_checks_")
            try: frames = list(det.extract_frames(output_path, labels, tmp))
            except Exception as e:
                why = "could not read the clip's frames: " + _why(e)
                return [_stamp(checks._result(k, "unavailable", why), labels, 0) for k in do]
        else:
            labels, frames = ["still"], [output_path]
        out = []
        for k in do:
            t = time.time()
            if k == "face": r = _face(checks, det, frames, people, st("face_min"), st("face_match_floor"))
            elif k == "pose": r = _pose(checks, det, frames, labels, expected,
                                        dict(kp_conf=st("pose_kp_conf"), merge_px=st("pose_merge_px"), merge_shared=st("pose_merge_shared")))
            elif must_skip:
                r = checks._result("must_show", "skipped", str(must_skip))
            else:
                left = max(WRITER_TIMEOUT_FLOOR, budget - (time.time() - t0))   # the writer gets what is left of the budget
                text = must_show(run, i) if must_text is None else _txt(must_text)
                r = _must(checks, ask_must_show, text, frames, labels, left)
            out.append(_stamp(r, labels, time.time() - t))
            mm = float(r.get("evicted_s") or 0) + float(r.get("load_s") or 0)
            if mm: r["ms_model"] = int(round(mm * 1000))   # model unload / load time: not counted against check_budget_s
        return out
    finally:
        if tmp: shutil.rmtree(tmp, ignore_errors=True)


def _stamp(r, labels, secs):
    r["frames"] = list(labels); r["ms"] = int(round(secs * 1000)); return r


def _face(checks, det, frames, people, threshold, floor=None):
    try:
        for name, ref in people:
            if not ref: return checks.judge_face({}, threshold, error=f"no look picture for {name} on the server")
        refs = [ref for _, ref in people]
        per = {name: [] for name, _ in people}
        for f in frames:   # every face in the frame; each person is matched to their own face (detectors.face_matches)
            m = det.face_matches(f, refs, floor=floor) or {}
            for name, ref in people:
                v = checks._finite(m.get(ref))
                if v is not None: per[name].append(v)
        sims = {name: (statistics.median(v) if v else None) for name, v in per.items()}   # one turned head is not a miss
        r = checks.judge_face(sims, threshold, floor=0.2 if floor is None else floor)   # below the floor: "it is not <name>"
        if len(frames) > 1 and r["status"] in ("pass", "miss"): r["reason"] += f" (median of {len(frames)} frames)"
        return r
    except Exception as e:
        return checks.judge_face({}, threshold, error=_why(e))


def _pose(checks, det, frames, labels, expected, opts=None):
    try:
        res = [checks.judge_pose(det.pose_people(f, **(opts or {})), expected) for f in frames]   # opts: the pose_* settings
        bad = next((r for r in res if r["status"] == "unavailable"), None)
        if bad: return bad
        miss = [(lb, r) for lb, r in zip(labels, res) if r["status"] == "miss"]
        if not miss: return res[-1]
        lb, r = miss[0]
        if isinstance(lb, (int, float)):
            r["reason"] = f"at {lb:.1f} s: " + r["reason"] + (f" ({len(miss)} of {len(res)} frames)" if len(res) > 1 else "")
        return r
    except Exception as e:
        return checks.judge_pose(None, expected, error=_why(e))


def _must(checks, ask, text, frames, labels, timeout_s=None):
    if not text: return checks._result("must_show", "skipped", "this beat has no must-show sentence")
    try:
        if ask is None: raise RuntimeError("no vision writer")
        reply = ask(text, list(zip(labels, frames)), timeout_s=timeout_s)
        r = checks.judge_must_show(reply, None)
        ev = reply.get("_evicted_s") if isinstance(reply, dict) else None
        if ev: r["evicted_s"] = float(ev)   # the render model was unloaded for the writer (setting check_writer_may_evict)
        ld = reply.get("_load_s") if isinstance(reply, dict) else None
        if ld: r["load_s"] = float(ld)      # the vision writer was loaded first, on its own time (Task F)
        return r
    except Exception as e:
        return checks.judge_must_show(None, _why(e))


def step_checks(run, step, file, run_checks_fn, log=None):
    """Run the checks for a still / clip a step just made: (what, results, seconds), or None for other steps and for an
    output already checked (a resumed run never checks the same file twice). Never raises: a check runner that blows up
    gives no results, so the step still succeeds and the beat is not marked."""
    kind, i = step[0], step[1]
    kw = {}
    if kind in ("anchor", "part") and len(step) > 2 and i is not None:
        what, media = f"{kind}{step[2]}", ("image" if kind == "anchor" else "video")
        if kind == "anchor": kw = {"must_skip": ANCHOR_MUST_SKIP}
        else:
            ms = _txt(_item(run["beats"][i].get("parts"), step[2]).get("must_show"))
            kw = {"must_text": ms} if ms else {"must_skip": "this part has no must-show sentence"}
    else:
        what = media = CHECK_WHAT.get(kind)
    if what is None or i is None or not file: return None
    b = run["beats"][i]
    if (b.get("checked") or {}).get(what) == file: return None
    t = time.time()
    try: res = [r for r in (run_checks_fn(run, i, media, file, **kw) or []) if isinstance(r, dict)]
    except Exception as e:
        res = []
        if log:
            try: log(f"checks could not run on beat {i + 1}'s {check_label(what)}: {type(e).__name__}: {e}", "warn")
            except Exception: pass
    return what, res, time.time() - t


def record_checks(run, i, what, results, output, auto_retry=None):
    """Record a check outcome on beat i: "pass" | "retry" | "attention". Mutates `run` (call it inside RunStore.update).
    retry: that output is cleared (so plan() renders it again), retries += 1, retry_hint = the must-show reason.
    attention: needs_attention, output kept. No results (checks off / no uses) records nothing."""
    from . import checks
    if not results: return "pass"
    b = run["beats"][i]
    if auto_retry is None: auto_retry = bool(_setting("auto_retry_checks"))
    b.setdefault("checks", {})[what] = list(results)
    b.setdefault("checked", {})[what] = output
    if b.get("retry_what") == what: b["retry_what"] = None   # this output was the retry
    out = checks.outcome(results, int(b.get("retries") or 0), auto_retry)
    if out == "retry":
        ms = next((r for r in results if r.get("check") == "must_show" and r.get("status") == "miss"), None)
        b["retries"] = int(b.get("retries") or 0) + 1
        b["retry_hint"] = _txt(ms.get("reason"), 400) if ms else None
        b["retry_what"] = what
        b.setdefault("rejected", {})[what] = output
        b[what] = None; b["made_" + what] = None
        if what == "image": b["video"] = None; b["made_video"] = None
    elif out == "attention":
        b["needs_attention"] = True
    return out


def retry_addition(run, i, what):
    """' Must show: <must_show>. Last attempt: <reason>.' for the render that retries a must-show miss, else ''."""
    b = run["beats"][i]
    if b.get("retry_what") != what or not b.get("retry_hint"): return ""
    ms = must_show(run, i)
    if not ms: return ""
    return f" Must show: {ms.rstrip('.')}. Last attempt: {str(b['retry_hint']).rstrip('.')}."


def retry_seed(seed, b, what):
    """A retry renders with a new seed (the same seed would give the same picture)."""
    if b.get("retry_what") != what: return seed
    return (int(seed) + 7919 * max(1, int(b.get("retries") or 1))) % 2**31


def record_sub_checks(run, i, kind, k, results, output, auto_retry=None):
    """record_checks for anchor k / part k of a split beat: results on the item (item["checks"]), the checked file in
    beat["checked"]["anchor<k>" | "part<k>"], one automatic retry per item. A retried anchor also clears the parts
    that start or end on it. Mutates `run` (call it inside RunStore.update)."""
    from . import checks
    if not results: return "pass"
    b = run["beats"][i]; key = f"{kind}{k}"
    item = b["anchors"][k] if kind == "anchor" else b["parts"][k]
    if auto_retry is None: auto_retry = bool(_setting("auto_retry_checks"))
    item["checks"] = list(results)
    b.setdefault("checked", {})[key] = output
    out = checks.outcome(results, int(item.get("retries") or 0), auto_retry)
    if out == "retry":
        ms = next((r for r in results if r.get("check") == "must_show" and r.get("status") == "miss"), None)
        item["retries"] = int(item.get("retries") or 0) + 1
        item["retry_hint"] = _txt(ms.get("reason"), 400) if ms else None
        item["retry"] = True; item["rejected"] = output
        if kind == "anchor":
            item["image"] = None
            if b.get("image") == output: b["image"] = b["made_image"] = None
            for pk in (k - 1, k):
                if _item(b.get("parts"), pk): b["parts"][pk].update(video=None, status="pending")
        else:
            item.update(video=None, status="pending")
        if b.get("video"): b["video"] = b["made_video"] = None   # the joined clip no longer holds this part
    elif out == "attention":
        b["needs_attention"] = True; item["needs_attention"] = True
    return out


def sub_retry_addition(run, i, kind, k):
    """' Must show: <part's must_show>. Last attempt: <reason>.' for the render that retries a part's must-show miss."""
    item = _item(run["beats"][i].get("anchors" if kind == "anchor" else "parts"), k)
    ms = _txt(item.get("must_show"))
    if not item.get("retry") or not item.get("retry_hint") or not ms: return ""
    return f" Must show: {ms.rstrip('.')}. Last attempt: {str(item['retry_hint']).rstrip('.')}."


def sub_retry_seed(seed, item):
    if not (item or {}).get("retry"): return seed
    return (int(seed) + 7919 * max(1, int(item.get("retries") or 1))) % 2**31


# ---- beat adjustments: Try again / Split beat / Patch this beat (Task 7, design section 8) ----------------------------
# POST /api/film/runs/{rid}/adjust makes a run with kind "adjust" (parent, beat, action). It is queued by seq like any
# run, so it always waits behind its parent, and it never edits the parent while it renders: it works on its own copy
# of the parent's beats (taken again when it starts, so it sees the finished parent) and only its beat has steps.
# When it ends "done", apply_adjustment copies the beat's new outputs and checks into the parent beat (the old ones go
# to beat["history"]) and, when the parent had a movie, the adjust run's own ("stitch", None) step has re-stitched it.
# Text that Task 8 must blank for hidden stacks: the adjust run's "patch" (prompt, change, sent, name, label), its
# "adjust_notes", the parent's adjustments[].notes, beats[].history[] (sent_image, sent_video, retry_hint, checks,
# parts, anchors) and, as on any run, the adjust run's copied beats (prompts).
ADJUST_ACTIONS = ("retry", "split", "patch")
ADJUST_LABEL = {"retry": "Try again", "split": "Split beat", "patch": "Patch this beat"}
ADJUST_SECONDS = {"img": 60, "anchor": 60, "vid": 300, "part": 240, "sfx": 60, "join": 15, "stitch": 20, "split": 30,
                  "patchlook": 120}   # per step when nothing was measured yet (the route passes measured ones)
BEAT_OUT_KEYS = ("image", "video", "made_image", "made_video", "sent_image", "sent_video", "sfx_done", "checks", "checked",
                 "retries", "needs_attention", "retry_hint", "retry_what", "rejected", "parts", "anchors", "split_state",
                 "split_why", "own_image", "lock_warning", "status", "error", "job_ids")
RENDER_KINDS = ("img", "anchor", "vid", "part", "sfx", "patchlook")


def _fresh_items(lst, media):
    out = []
    for x in lst or []:
        if not isinstance(x, dict): continue
        y = dict(x); y.update({media: None, ("sent_" + media): None, "checks": None, "retries": 0, "retry": False,
                               "retry_hint": None, "rejected": None, "needs_attention": False, "job": None})
        if media == "video": y["status"] = "pending"
        out.append(y)
    return out


def _reset_beat(b, only, action):
    """The parent's beat as the adjustment starts it: outputs, checks and errors cleared; prompts kept. (beat, keeps a split)."""
    out = copy.deepcopy(b); out.pop("history", None)
    keep_split = action == "retry" and out.get("split_state") == "split" and bool(out.get("parts"))
    out.update(status="pending", error=None, attempts=0, interrupts=0, checks={}, checked={}, retries=0, needs_attention=False,
               retry_hint=None, retry_what=None, rejected=None, sfx_done=False, lock_warning=None, job_ids={})
    if only in ("images", "all"): out.update(image=None, made_image=None, sent_image=None)
    if only in ("videos", "all"): out.update(video=None, made_video=None, sent_video=None)
    if keep_split: out.update(anchors=_fresh_items(out.get("anchors"), "image"), parts=_fresh_items(out.get("parts"), "video"))
    else: out.update(parts=None, anchors=None, split_state=None, own_image=None)
    return out, keep_split


def _adjust_fields(parent, i, action, patch=None, seed=None, route=None):
    """The adjust run's working copy of its parent (nothing of the parent is changed)."""
    was = {}
    if route is None:
        route = copy.deepcopy(parent.get("route") or {})
        if action == "retry":   # Try again = a new seed for the still and the clip
            s = int(seed if seed is not None else secrets.randbelow(2**31))
            for k, off in (("image", 0), ("video", 1)):
                d = route.get(k)
                if isinstance(d, dict):
                    was[k] = d.get("seed") if d.get("seed") not in (None, "") else 101
                    d["seed"] = (s + off) % 2**31
                    if d["seed"] == was[k]: d["seed"] = (d["seed"] + 1) % 2**31
    bs = copy.deepcopy(parent["beats"])
    for b in bs: b.pop("history", None)
    bs[i], keep_split = _reset_beat(parent["beats"][i], parent["only"], action)
    return dict(kind="adjust", parent=parent["id"], beat=i, action=action, route=route, beats=bs,
                splits=[i] if (action == "split" or keep_split) else [], lock=copy.deepcopy(parent.get("lock")),
                only=parent["only"], sound=bool(parent.get("sound")), stitch_partial=bool(parent.get("stitch_partial")),
                cast=list(parent.get("cast") or []), stack=parent.get("stack") or None, make_movie=False,
                restitch=_have(parent.get("movie")) or (parent.get("status") in ACTIVE and bool(parent.get("make_movie"))),
                patch=copy.deepcopy(patch) if patch else None, was_seed=was, synced=False, movie=None, stitch_error=None,
                lock_id=parent.get("lock_id"))


def adjust_refusal(parent, beat, action):
    """Why this adjustment cannot be made (a sentence), or None."""
    if parent.get("kind") == "lock": return "a cast lock has no film beats to adjust"
    if parent.get("kind") == "adjust": return f"this is an adjustment: adjust film run {parent.get('parent')} itself"
    n = len(parent.get("beats") or [])
    if not isinstance(beat, int) or isinstance(beat, bool) or not 0 <= beat < n: return f"beat must be a beat number from 0 to {n - 1}"
    if action not in ADJUST_ACTIONS: return "action must be retry, split or patch"
    if action == "split" and parent.get("only") != "all": return "only a Make the movie run can split a beat"
    return None


def patch_spec(run, i, state, person=None, descs=None):
    """The patch look for beat i (castlock patch rules): the person in the beat who changes to `state`, made from the
    closest look of that person that is ONE change away (body-only, then dress-only, then body added). Raises ValueError."""
    from . import castlock
    state = _txt(state, 40)
    if not castlock.parse_state(state): raise ValueError(f"{state!r} is not a state (for example nude_erect or underwear)")
    lb = _lock_beat(run, i)
    if not lb or not lb.get("uses"): raise ValueError("Patch needs a cast lock that features someone in this beat")
    chars = {c.get("cast_index"): c for c in (run.get("lock") or {}).get("characters") or [] if isinstance(c, dict)}
    uses = [u for u in lb["uses"] if person is None or u.get("cast_index") == person]
    if not uses: raise ValueError(f"cast {person} is not in beat {i + 1}")
    specs, errs = [], []
    for u in uses:
        ci = u.get("cast_index"); c = chars.get(ci) or {}
        name = c.get("name") or (f"person {ci + 1}" if isinstance(ci, int) else "the person")
        label = castlock.state_label(state)
        if u.get("state") == state: errs.append(f"{name} is already {label} in this beat: use Try again"); continue
        have = [s for s in c.get("states") or [] if _have((s.get("files") or {}).get("patch") or (s.get("files") or {}).get("front"))]
        if any(s.get("id") == state for s in have):
            errs.append(f"{name} already has a look for {label}: lock the beat to it instead of patching"); continue
        cands = [(d, k, s) for k, s in enumerate(have) for d in [castlock._one_term_apart(state, s.get("id"))] if d]
        if not cands: errs.append(f"no look of {name} is one change away from {label} (a patch changes one thing): re-lock instead"); continue
        (dist, how), _, base = min(cands, key=lambda x: (x[0][0], x[1]))
        dress, body = castlock.parse_state(state)
        desc = (descs or {}).get((ci, state)); base_desc = (descs or {}).get((ci, base.get("id")))
        change = f"his penis is now {castlock.BODY_TERM[body]}" if how == "body" else castlock.dress_change(dress, desc, None)
        fs = base.get("files") or {}
        specs.append(dict(cast_index=ci, name=name, state=state, label=label, base_state=base.get("id"), base_file=fs.get("patch") or fs.get("front"),
                          was_state=u.get("state"), change=change, prompt=castlock.patch_prompt(change, base_desc), file=None, sent=None))
    if len(specs) == 1: return specs[0]
    if not specs: raise ValueError("; ".join(errs))
    raise ValueError("more than one person in this beat could change to that state: say which one (person = cast index)")


def patch_request(run):
    """What the ("patchlook", i) step renders: {refs, prompt, seed}."""
    p = run.get("patch") or {}
    if not _have(p.get("base_file")): raise ValueError(f"the base look ({p.get('base_state')}) has no picture on the server")
    seed = (int((((run.get("route") or {}).get("image") or {}).get("seed") or 101)) + 7) % 2**31
    return dict(refs=[p["base_file"]], prompt=p.get("prompt") or "", seed=seed)


def record_patch(run, file, sent=None):
    """step_ok for ("patchlook", i): the new look goes to run["patch"] and into the adjust run's lock (the person's state
    and this beat's use), so the beat's still and clip are rendered with it. Mutates `run`."""
    p = run["patch"]; p["file"] = file
    if sent is not None: p["sent"] = sent
    if not isinstance(run.get("lock"), dict): run["lock"] = {}
    _lock_put_patch(run["lock"], run["beat"], p)


def _lock_put_patch(lock, i, p):
    for c in lock.setdefault("characters", []):
        if c.get("cast_index") != p["cast_index"]: continue
        s = next((x for x in c.setdefault("states", []) if x.get("id") == p["state"]), None)
        if s is None: s = dict(id=p["state"], label=p.get("label") or p["state"], kind="patch", files={}); c["states"].append(s)
        s["kind"] = "patch"; s["files"] = {"patch": p["file"]}
    for b in lock.setdefault("beats", []):
        if b.get("beat") != i: continue
        for u in b.get("uses") or []:
            if u.get("cast_index") == p["cast_index"]: u["state"] = p["state"]


def _adjust_plan(run):
    i = run["beat"]; b = run["beats"][i]
    if run.get("adjust_error") or b.get("status") == "error": return []
    steps = [s for s in plan({**run, "kind": "film"}) if s[1] == i]   # only this beat; the rest of the film is the parent's
    p = run.get("patch")
    if p and not _have(p.get("file")): steps = [("patchlook", i)] + steps
    if run.get("restitch") and not run.get("movie") and not run.get("stitch_error"): steps.append(("stitch", None))
    return steps


def adjust_estimate(parent, i, action, patch=None, secs=None):
    """{"renders", "seconds", "text", "steps", "waits"} from the adjust run's own plan (so it counts what will run)."""
    run = dict(_adjust_fields(parent, i, action, patch, seed=0), id="estimate", status="queued")
    steps = _adjust_plan(run)
    n = {}
    for s in steps: n[s[0]] = n.get(s[0], 0) + 1
    sec = dict(ADJUST_SECONDS); sec.update({k: float(v) for k, v in (secs or {}).items() if v})
    seconds = int(round(sum(sec.get(k, 0) * c for k, c in n.items())))
    renders = sum(c for k, c in n.items() if k in RENDER_KINDS)
    stills, clips = n.get("img", 0) + n.get("anchor", 0), n.get("vid", 0) + n.get("part", 0)
    what = ([f"1 patch look"] if n.get("patchlook") else []) + ([f"{stills} still{'s' if stills != 1 else ''}"] if stills else []) \
        + ([f"{clips} clip{'s' if clips != 1 else ''}"] if clips else []) + (["sound"] if n.get("sfx") else [])
    waits = parent.get("status") in ACTIVE
    text = (f"{ADJUST_LABEL[action]}, beat {i + 1}: " + (" + ".join(what) or "nothing to render")
            + f", about {max(1, round(seconds / 60))} min"
            + ("; the movie is re-stitched with it" if n.get("stitch") else "; no movie to re-stitch")
            + ("; it waits until the film run finishes" if waits else ""))
    return dict(renders=renders, seconds=seconds, text=text, steps=n, waits=waits)


def adjust_summary(adj):
    """What the adjustment changes, as sentences (recorded on the parent's adjustments[] entry and as run events)."""
    i = adj["beat"]; out = []
    if adj["action"] == "retry":
        ws = adj.get("was_seed") or {}; rt = adj.get("route") or {}
        out += [f"new seed {rt[k]['seed']} for the {'still' if k == 'image' else 'clip'} (the film run used {ws[k]})" for k in ws]
        if adj.get("splits"): out.append("the beat stays split: its anchor stills and parts are rendered again")
    elif adj["action"] == "split":
        out.append(f"beat {i + 1} is split into parts by the beat splitter, with anchor stills (kept whole if the split fails)")
    elif adj.get("patch"):
        p = adj["patch"]
        out.append(f"{p['name']}: a new patch look '{p['label']}' made from '{p['base_state']}' ({p['change']}); "
                   f"beat {i + 1} is rendered again with it instead of '{p['was_state']}'")
    out.append("the movie is re-stitched with the new beat" if adj.get("restitch") else "the film run has no movie: nothing is re-stitched")
    return out


def adjust_notes(run, step):
    """Lines for a step job's sent.notes when the step belongs to an adjust run."""
    if run.get("kind") != "adjust": return []
    kind = step[0]; i = run["beat"]
    out = [f"adjustment {run['id']}: {ADJUST_LABEL[run['action']]} of film run {run['parent']}, beat {i + 1}"]
    if run["action"] == "retry" and kind in ("img", "anchor", "vid", "part"):
        k = "image" if kind in ("img", "anchor") else "video"
        if k in (run.get("was_seed") or {}): out.append(f"Try again: new seed {run['route'][k]['seed']} (the film run used {run['was_seed'][k]})")
    p = run.get("patch") or {}
    if p and kind == "patchlook":
        out.append(f"Patch: patch look for {p['name']}, {p['label']}, made from the '{p['base_state']}' look (one change: {p['change']})")
    if p and kind in ("img", "vid", "anchor", "part") and p.get("file"):
        out.append(f"Patch: {p['name']}'s reference is the new patch look '{p['label']}' instead of '{p['was_state']}'")
    if kind == "stitch": out.append(f"re-stitched film run {run['parent']}'s movie with the adjusted beat {i + 1}")
    return out


def apply_adjustment(parent, adj):
    """On adjust done: the beat's new outputs and checks replace the parent beat's (the old ones go to beat["history"]),
    a patch look joins the parent's lock, a re-stitched movie replaces the parent's, and the adjustments[] entry gets
    actual_s. Mutates `parent` (call it inside the store lock). The parent's status is left as it was."""
    i = adj["beat"]; pb = parent["beats"][i]; ab = adj["beats"][i]; now = time.time()
    old = {k: copy.deepcopy(pb.get(k)) for k in BEAT_OUT_KEYS}
    old.update(adjustment=adj["id"], action=adj["action"], replaced=now)
    lb = _lock_beat(parent, i)
    if adj.get("patch") and adj["patch"].get("file"): old["lock_use"] = copy.deepcopy((lb or {}).get("uses"))
    restitched = bool(adj.get("movie"))
    if restitched: old["movie"] = parent.get("movie")
    hist = list(pb.get("history") or []) + [old]
    for k in BEAT_OUT_KEYS: pb[k] = copy.deepcopy(ab.get(k))
    pb.update(history=hist, interrupts=0)
    if pb.get("status") != "error": pb.update(status="done", error=None)
    if adj.get("patch") and adj["patch"].get("file") and isinstance(parent.get("lock"), dict): _lock_put_patch(parent["lock"], i, adj["patch"])
    sp = set(parent.get("splits") or [])
    if ab.get("split_state") == "split" and ab.get("parts"): sp.add(i)
    else: sp.discard(i)
    parent["splits"] = sorted(sp)
    active = parent.get("status") in ACTIVE
    if restitched and active: parent["movie"] = None; restitched = False   # the parent re-renders: it stitches its own movie again
    elif restitched: parent.update(movie=adj["movie"], stitch_error=None, stitch_interrupts=0)
    parent["failed"] = failed_beats(parent)
    if parent.get("status") == "error" and not active:   # the public record must not contradict itself
        was = parent.get("error"); st, err = final_status(parent)
        if st == "done": parent.update(status="done", error=None, fixed_by=adj["id"], was_error=was)
        elif err != was: parent.update(error=err, was_error=was)
    e = next((x for x in parent.get("adjustments") or [] if x.get("id") == adj["id"]), None)
    if e is not None:
        st, fi = adj.get("started"), adj.get("finished")
        e.update(status="done", error=None, applied=now, restitched=restitched,
                 actual_s=int(round(fi - st)) if isinstance(st, (int, float)) and isinstance(fi, (int, float)) else None)
    return None


def adjust_request(store, rid, body, visible, unlocked=None, secs=None, descs=None):
    """The adjust route without FastAPI: (http status, payload, new adjust run or None). visible(run) is the caller's
    hidden-stack rule: a parent hidden from the caller gets exactly the 404 a missing run gets."""
    p = store.get(rid)
    if not p or not visible(p): return 404, {"ok": False, "error": "no such run"}, None
    body = body or {}
    beat, action, state = body.get("beat"), body.get("action"), body.get("state")
    err = adjust_refusal(p, beat, action)
    if err: return 200, {"ok": False, "error": err}, None
    patch = None
    if action == "patch":
        try: patch = patch_spec(p, beat, state, body.get("person"), (descs(p) if callable(descs) else descs))
        except ValueError as e: return 200, {"ok": False, "error": str(e)}, None
    est = adjust_estimate(p, beat, action, patch, secs)
    if not body.get("confirm"): return 200, {"ok": True, "estimate": est}, None
    try: run = store.create_adjust(rid, beat, action, state=state if action == "patch" else None, patch=patch, estimate=est, unlocked=unlocked)
    except (ValueError, KeyError) as e: return 200, {"ok": False, "error": _why(e)}, None
    return 200, {"ok": True, "run": run, "estimate": est, "ahead": len(store.queued_ahead(run["id"]))}, run


def measured_seconds(jobs, kind, model_id, n_min=3):
    """Median seconds of finished jobs of this kind and model, or None (fewer than n_min)."""
    xs = []
    for j in jobs or []:
        try:
            if j.get("kind") != kind or j.get("status") != "done" or not model_id or str(j.get("model") or "") != str(model_id): continue
            dt = float(j["finished"]) - float(j["started"])
            if 0 < dt < 3600: xs.append(dt)
        except (TypeError, ValueError, KeyError): continue
    return round(statistics.median(xs), 1) if len(xs) >= n_min else None
