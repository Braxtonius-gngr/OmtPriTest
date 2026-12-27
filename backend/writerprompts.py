"""Writer prompts registry (torch-free): the system prompts of OMT's local-LLM writers, editable from Models & Settings.

A writer registers its built-in prompt once; its feature code asks for the active prompt through get() / system().
The active prompt is, in this order: the user's saved override, then the preset the user picked, then the registered
default. Overrides and picked presets live in DATA_PATH (never under out/, which is served), written atomically.

The safety line (SAFETY) is not part of any editable prompt. It is added after the active prompt only when the
"safety_line" setting is on (off by default); floor() returns it or "".

Placeholders: a prompt may contain {n}, {k}, ... ; get(id, n=3) fills only the names it is given and leaves any other
braces alone (JSON examples stay intact)."""
import json
import os
import re
import tempfile
import threading
from collections import OrderedDict
from contextlib import contextmanager

from . import writerprompts_presets as _P

CANON = ("CANON RULE (this overrides any instruction above to improve, strengthen or decide the story): the user's idea, draft, "
         "notes, earlier beats and reference pictures are canon. Stay strictly inside them. Write only the events, characters, "
         "objects, places and order the user gave; never add new events, twists, characters, props, locations, backstory or "
         "dialogue they did not ask for. When a detail is missing, pick the plainest option that fits what is already stated and "
         "describe it visually instead of inventing story. Keep the user's order: you may split one stated event into several "
         "shots, but never add a new one. Improving means a clearer, more concrete visual description of the same thing, "
         "never a different thing. ")
# The user's words are the user's: a made-up age or body trait contradicts what they asked for (ownwords.keep_ages checks the reply too).
OWN = ("Never state anyone's age or age group unless the user gave it; an age the user gave stays exactly as written. Never give a "
       "person a body type, body hair, facial hair, skin or anatomy detail that the user did not write and no reference picture shows. ")
SAFETY = "Never include anyone underage or of ambiguous age, non-consent, or any real or named public figure. "
# The film writer (/api/write, /api/direct): each beat also gets a plain "line" the page shows while the beat's prompt stays
# on the server (hidden prompts). A beat without one falls back to its title.
BEAT_LINE = ('Give every beat (shot) a "line": one plain sentence, under 15 words, saying what happens in it, for the '
             "person reading the film plan: no camera, lens, lighting or style words. ")
DATA_PATH = os.environ.get("OMT_WRITER_PROMPTS", "/mnt/models/omt/data/writer_prompts.json")
MAX_LEN = 8000                     # characters in one saved prompt
AREAS = ("Rewrite", "Film", "Library", "Prompt Lab")
DEFAULT_PRESET = "pro"             # the registered default; never stored

_RSI_ENV = os.environ.get("RSI_WRITER_RULES", "0") not in ("", "0")   # the start value of story_rules; a saved switch wins
SETTINGS_DEFAULTS = {"safety_line": False, "canon_line": True, "story_rules": _RSI_ENV, "push_in": True, "auto_trigger": True, "ref_legend": True, "video_negative": True,
                     "rw_model_notes": True, "rw_keep_subject": True, "rw_mzqv_rule": False, "rw_budget": False,
                     "edit_new_seed": True, "blank_negative": True, "edit_refs_keep_shape": True, "rerender_before_lock": True,
                     "check_beats": True, "check_face": True, "check_pose": True, "check_must_show": True,
                     "quick_check": True,              # look at every finished clip for a cut, freeze, flash or black frame (clipcheck.py)
                     "auto_retry_checks": False, "split_two_person": True, "face_min": 0.40, "check_budget_s": 20,
                     "check_writer_may_evict": False,   # must-show check may unload the render model so the vision writer fits
                     "split_writer_may_evict": True,    # the beat splitter may unload the render model so the writer fits
                     "face_match_floor": 0.2,           # with extras in the frame, below this similarity a face is not that person
                     "pose_kp_conf": 0.3,               # pose: a limb counts when its keypoints have at least this confidence
                     "pose_merge_px": 8,                # pose: two skeletons share a keypoint within this many pixels
                     "pose_merge_shared": 3,           # pose: two skeletons are merged when they share this many keypoints
                     "pan2_rewrite": True,             # PAN2 video: an AI writer expands the motion prompt into its trained caption form
                     "own_ages": True,                 # AI writers add no age or body trait the user did not give
                     "hide_prompts": False}            # on: keep model prompts on the server unless Troubleshooting is unlocked
_NUM = {"face_min": (0.0, 1.0, float), "check_budget_s": (5, 120, int), "face_match_floor": (0.0, 1.0, float),
        "pose_kp_conf": (0.05, 0.95, float), "pose_merge_px": (1, 64, int), "pose_merge_shared": (1, 17, int)}   # name -> (low, high, type)
_N_WORD = ("one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen")
_MINOR = re.compile(r"\b(under[- ]?aged?|pre[- ]?teens?|child(?:ren)?|kids?|toddlers?|infants?|bab(?:y|ies) (?:boy|girl)s?|"
                    r"teen(?:s|ager|agers|aged?)?|tweens?|adolescents?|juveniles?|minors|jail ?bait|lolis?|lolicon|shotas?|shotacon|"
                    r"(?:young|little|small) (?:boy|girl)s?|school ?(?:boy|girl)s?|(?:high|middle|grade|elementary|junior high)[- ]?school(?:ers?|[- ]?(?:boy|girl|student|kid)s?)|"
                    r"(?:[1-9]|1[0-7])[- ]?(?:yo|y/o|years?[- ]old)|" + "".join(f"(?<!{t}[- ])" for t in ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")) +   # "thirty-two-year-old" is not two
                    r"(?:" + _N_WORD + r")[- ]years?[- ]old|"
                    r"(?:aged?|age of|age:|turned|turning) ?(?:[1-9]|1[0-7]|" + _N_WORD + r")\b(?! (?:years? in|months? in|%)))\b", re.I)


def setting(name):
    """A switch from Models & Settings (stored next to the prompts). Unset means its default."""
    v = (load().get("settings") or {}).get(name)
    d = SETTINGS_DEFAULTS.get(name)
    if name in _NUM:
        return _clamp(name, v) if _num_ok(v) else d
    return v if isinstance(v, bool) else d


def _num_ok(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def _clamp(name, v):
    lo, hi, t = _NUM[name]
    return t(min(hi, max(lo, v)))


def settings():
    return {k: setting(k) for k in SETTINGS_DEFAULTS}


def set_settings(**kw):
    with _LOCK:
        data = load()
        s = dict(data.get("settings") or {})
        for k, v in kw.items():
            if k in _NUM:
                if _num_ok(v):
                    s[k] = _clamp(k, v)
            elif k in SETTINGS_DEFAULTS and isinstance(v, bool):
                s[k] = v
        data["settings"] = s
        _save(data)
    return settings()


def fresh_seed(seed, taken):
    """Edits that reuse a reference picture's own seed just redraw that picture (no change, over-sharpened).
    Step past every seed in `taken` (the reference pictures' seeds). Used only when the edit_new_seed switch is on."""
    t = set()
    for x in taken or ():
        try: t.add(int(x))
        except (TypeError, ValueError): pass
    s = int(seed) % 2**31
    while s in t: s = (s + 1) % 2**31
    return s


def floor():
    """The canon line, the own-words line and the safety line, each when switched on."""
    return (CANON if setting("canon_line") else "") + (OWN if setting("own_ages") else "") + (SAFETY if setting("safety_line") else "")


def minor_terms(text):
    """The first clearly-underage term in text, or None. Used to refuse a request; never edits the prompt."""
    m = _MINOR.search(str(text or ""))
    return m.group(0) if m else None


class Refused(ValueError):
    """Text that reads as underage. Always on: no switch, override or preset turns this off."""


def refuse_minor(*texts):
    """Raise Refused on the first underage term in any text (lists and dicts are searched too). Every writer call and every
    rewritten caption goes through this; /api/image and /api/video check their own prompt as well."""
    for t in texts:
        if isinstance(t, dict): refuse_minor(*t.values())
        elif isinstance(t, (list, tuple)): refuse_minor(*t)
        elif isinstance(t, str) and minor_terms(t):
            raise Refused(f"Refused: \"{minor_terms(t)}\" reads as underage. Your text was not changed.")


_REG = OrderedDict()               # id -> {id, label, where_used, default, notes, family, area, sample, sample_hint}
_LOCK = threading.RLock()
_CACHE = {"key": None, "data": None}
_TL = threading.local()            # per-request trial prompts for "Try it": {id: text}
_UNSET = object()


def register(id, label, where_used, default, notes="", family=None, area=None, sample="", sample_hint=""):
    """Register (or re-register) a writer. id is a stable string such as 'rewrite.image' or 'describe'.
    family picks the preset set (defaults to id); area groups it in the UI (Rewrite, Film, Library, Prompt Lab)."""
    if not id or not isinstance(id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", id):
        raise ValueError(f"bad writer id: {id!r}")
    with _LOCK:
        _REG[id] = dict(id=id, label=str(label), where_used=str(where_used), default=str(default or ""), notes=str(notes or ""),
                        family=family or id, area=area if area in AREAS else (area or "Rewrite"),
                        sample=str(sample or ""), sample_hint=str(sample_hint or ""))
    return id


def registered(id):
    return id in _REG


def ids():
    return list(_REG)


def info(id):
    return dict(_REG[id]) if id in _REG else None


# ---- presets ----
def presets_for(id):
    """[{id, name, when, text}] for a writer; the 'pro' entry's text is the registered default."""
    w = _REG.get(id)
    if not w:
        return []
    out = []
    for p in _P.PRESETS.get(w["family"], []):
        out.append(dict(id=p["id"], name=p["name"], when=p["when"], text=w["default"] if p.get("text") is None else p["text"]))
    if not any(p["id"] == DEFAULT_PRESET for p in out):
        out.insert(0, dict(id=DEFAULT_PRESET, name="Pro Concise (default)", when="The built-in prompt.", text=w["default"]))
    return out


def preset_text(id, pid):
    for p in presets_for(id):
        if p["id"] == pid:
            return p["text"]
    return None


# ---- storage ----
def _empty():
    return {"version": 1, "writers": {}}


def load():
    """The saved state {version, writers: {id: {override?, preset?}}}; tolerant of a missing or broken file."""
    with _LOCK:
        try:
            st = os.stat(DATA_PATH)
            key = (DATA_PATH, st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            return _empty()
        if _CACHE["key"] == key:
            return json.loads(json.dumps(_CACHE["data"]))
        try:
            with open(DATA_PATH, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or not isinstance(data.get("writers"), dict):
                raise ValueError("not a writer prompts file")
        except Exception as e:
            print("[writerprompts] unreadable file, using defaults:", e)
            data = _empty()
        _CACHE.update(key=key, data=data)
        return json.loads(json.dumps(data))


def _save(data):
    """Atomic write: temp file in the same folder, fsync, then rename over the old file."""
    d = os.path.dirname(DATA_PATH) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".writer_prompts.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, DATA_PATH)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    _CACHE.update(key=None, data=None)


def state(id):
    """{'override': str|None, 'preset': str|None} as saved for this writer (unknown presets are ignored)."""
    s = load()["writers"].get(id) or {}
    ov = s.get("override")
    ov = ov if isinstance(ov, str) and ov.strip() else None
    pr = s.get("preset")
    pr = pr if isinstance(pr, str) and pr != DEFAULT_PRESET and preset_text(id, pr) is not None else None
    return {"override": ov, "preset": pr}


def _norm(t):
    return re.sub(r"[ \t]+\n", "\n", str(t or "").replace("\r\n", "\n").replace("\r", "\n")).strip()


def save(id, prompt=_UNSET, preset=_UNSET):
    """Save the override and/or the picked preset of a writer. prompt=None or blank clears the override; a prompt equal
    to the picked preset's text (or to the default) is not stored as an override. preset=None picks the default."""
    if id not in _REG:
        raise KeyError(id)
    with _LOCK:
        data = load()
        cur = dict(data["writers"].get(id) or {})
        if preset is not _UNSET:
            if preset in (None, "", DEFAULT_PRESET):
                cur.pop("preset", None)
            elif preset_text(id, preset) is None:
                raise ValueError(f"unknown preset for {id}: {preset}")
            else:
                cur["preset"] = preset
        if prompt is not _UNSET:
            p = _norm(prompt) if prompt is not None else ""
            if len(p) > MAX_LEN:
                raise ValueError(f"the prompt is too long (at most {MAX_LEN} characters)")
            base = preset_text(id, cur.get("preset") or DEFAULT_PRESET)
            if not p or p == _norm(base):
                cur.pop("override", None)
            else:
                cur["override"] = p
        if cur:
            data["writers"][id] = cur
        else:
            data["writers"].pop(id, None)
        _save(data)
    return state(id)


def reset(id):
    """Back to the registered default (override and preset cleared)."""
    if id not in _REG:
        raise KeyError(id)
    with _LOCK:
        data = load()
        if data["writers"].pop(id, None) is not None:
            _save(data)
    return state(id)


# ---- reading the active prompt ----
@contextmanager
def trial(id, text):
    """Within this block (same thread) the writer uses `text` instead of its saved prompt ("Try it" on unsaved edits)."""
    cur = getattr(_TL, "trial", None)
    _TL.trial = dict(cur or {}, **{id: _norm(text)})
    try:
        yield
    finally:
        _TL.trial = cur


def _fill(text, vars):
    for k, v in vars.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def raw(id, default=None):
    """The active prompt text before placeholders are filled: trial, then override, then preset, then default."""
    tr = getattr(_TL, "trial", None)
    if tr and id in tr and tr[id]:
        return tr[id]
    if id not in _REG:
        return default if default is not None else ""
    st = state(id)
    if st["override"]:
        return st["override"]
    if st["preset"]:
        return preset_text(id, st["preset"])
    return _REG[id]["default"] or (default or "")


def get(id, default=None, **vars):
    """The active prompt of a writer (override > selected preset > registered default), placeholders filled.
    An unknown id returns `default` (so a hook works before its writer is registered). Never includes the floor."""
    return _fill(raw(id, default), vars)


def system(id, default=None, tail="", **vars):
    """The full system prompt for a writer call: the active prompt, then the locked safety floor, then the
    feature's fixed tail (its JSON reply contract). The safety line is added only when switched on."""
    return get(id, default, **vars).rstrip() + "\n" + floor() + (tail or "")


def listing():
    """For GET /api/writers."""
    out = []
    for id, w in _REG.items():
        st = state(id)
        ps = presets_for(id)
        out.append(dict(id=id, label=w["label"], where_used=w["where_used"], area=w["area"], notes=w["notes"],
                        default=w["default"], active=raw(id), preset=st["preset"] or DEFAULT_PRESET,
                        override=st["override"], customised=bool(st["override"] or st["preset"]),
                        presets=[p["id"] for p in ps], preset_info=ps,
                        sample=w["sample"], sample_hint=w["sample_hint"]))
    return out
