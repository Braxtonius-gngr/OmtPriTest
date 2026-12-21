"""Prompt references: text the server writes for the model (the rewrite, film writer beats, Prompt Lab prompts, Cast Lock
plan descriptions) reaches the page only as a reference id while prompts are hidden; the page sends the reference back
and the server puts the text in again. Text the user typed stays theirs and is sent as text.

Store: data/prompt_refs.json {"v": 1, "refs": {id: {"t": text, "at": epoch}}}, oldest first; entries are kept 30 days,
at most 5000 (the oldest go first). Written atomically (tmp + os.replace) under a lock. Ids are "pr_" + 16 hex
(secrets.token_hex(8)): not secret capabilities, but not guessable either."""
import copy
import json
import os
import secrets
import threading
import time

TTL_S = 30 * 86400
MAX = 5000
EXPIRED = "prompt reference expired: make it again"
FIELDS = ("prompt", "motion", "negative_prompt")
PLAN_STATE_FIELDS = ("desc", "change")   # a Cast Lock plan: characters[].states[] text fields that feed the look prompts
PLAN_BEAT_FIELDS = ("must_show",)        # plan beats[]: the one-sentence must-show the check writer reads

_PATH = None
_LOCK = threading.RLock()
_D = None            # in-memory copy of the store (loaded on first use)
_now = time.time     # the clock (tests inject their own through init)


def init(path, clock=None):
    global _PATH, _D, _now
    with _LOCK:
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        _PATH = path; _D = None; _now = clock or time.time


def _load():
    global _D
    if _D is not None: return _D
    try:
        with open(_PATH) as f: raw = json.load(f)
        refs = raw.get("refs") if isinstance(raw, dict) else None
        _D = {k: v for k, v in (refs or {}).items() if isinstance(v, dict) and isinstance(v.get("t"), str)}
    except (FileNotFoundError, ValueError, TypeError, AttributeError):
        _D = {}
    return _D


def _prune(d):
    cut = _now() - TTL_S
    for k in [k for k, v in d.items() if float(v.get("at") or 0) < cut]: d.pop(k)
    while len(d) > MAX: d.pop(next(iter(d)))


def _save(d):
    if not _PATH: raise RuntimeError("promptrefs.init was not called")
    tmp = _PATH + ".tmp"
    with open(tmp, "w") as f: json.dump({"v": 1, "refs": d}, f)
    os.replace(tmp, _PATH)


def put_many(texts):
    """Store each text; one file write for all. Returns the ids in the same order."""
    with _LOCK:
        d = _load(); ids = []
        for t in texts:
            rid = "pr_" + secrets.token_hex(8)
            while rid in d: rid = "pr_" + secrets.token_hex(8)
            d[rid] = {"t": str(t if t is not None else ""), "at": _now()}; ids.append(rid)
        _prune(d); _save(d)
        return ids


def put(text):
    return put_many([text])[0]


def get(ref):
    """The text behind a reference, or None (unknown or expired)."""
    if not isinstance(ref, str) or not ref: return None
    with _LOCK:
        e = _load().get(ref)
        if not e or float(e.get("at") or 0) < _now() - TTL_S: return None
        return e["t"]


def _need(ref):
    t = get(ref)
    if t is None: raise KeyError(EXPIRED)
    return t


def why(e):
    """The message of a KeyError raised here (str(KeyError) would add quotes)."""
    return e.args[0] if isinstance(e, KeyError) and e.args else EXPIRED


def resolve_obj(obj, fields=FIELDS):
    """For each f, if obj has f + "_ref", set obj[f] from the store, then clear the reference (dicts: the _ref key is
    removed; other objects, such as a pydantic request, get f set and f_ref set to None), so a stored request replays from
    its text, never from a reference that may have expired. Raises KeyError(EXPIRED) for an unknown reference: a job must
    never render with an empty prompt. Returns the fields filled from a reference."""
    done = []
    if isinstance(obj, dict):
        for f in fields:
            ref = obj.get(f + "_ref")
            if ref: obj[f] = _need(ref); done.append(f)
            obj.pop(f + "_ref", None)
        return done
    if obj is None: return done
    for f in fields:
        if not hasattr(obj, f + "_ref"): continue
        ref = getattr(obj, f + "_ref", None)
        if ref and hasattr(obj, f): setattr(obj, f, _need(ref)); done.append(f)   # a request without that text field has nothing to fill
        if ref is not None: setattr(obj, f + "_ref", None)
    return done


def resolve_beats(beats, fields=FIELDS):
    """Film / lock / writer-draft beats, in place: a beat with plain text passes unchanged; one with prompt_ref / motion_ref
    gets the text. Raises KeyError(EXPIRED)."""
    for b in beats or []:
        if isinstance(b, dict): resolve_obj(b, fields)
    return beats


def texts(items):
    """Prompt Lab votes: each item a plain string (as today) or {"prompt_ref": id} / {"prompt": text}. Returns strings."""
    out = []
    for x in items or []:
        if isinstance(x, dict):
            if x.get("prompt_ref"): out.append(_need(x["prompt_ref"]))
            else: out.append(str(x.get("prompt") or ""))
        else: out.append(x)
    return out


COMPOSE_MAX_PARTS = 40
COMPOSE_MAX_LEN = 20000


def compose(parts, sep=""):
    """One text from page parts: each a plain string (the user's words, a fixed phrase) or {"ref": id} (text held here).
    Parts that are empty or only spaces are dropped, the rest joined with sep (the Image page's Auto-prefix, Remix's
    instruction around a rewritten box, Prompt Lab's prompt + style). Raises KeyError(EXPIRED) for an unknown ref,
    ValueError for too many parts or too long a result."""
    parts = list(parts or [])
    if len(parts) > COMPOSE_MAX_PARTS: raise ValueError(f"at most {COMPOSE_MAX_PARTS} parts")
    out = []
    for p in parts:
        t = _need(p.get("ref")) if isinstance(p, dict) else ("" if p is None else str(p))
        if t.strip(): out.append(t)
    s = str(sep or "").join(out)
    if len(s) > COMPOSE_MAX_LEN: raise ValueError("the prompt is too long")
    return s


def hold(text, hiding):
    return {"prompt_ref": put(text)} if hiding else {"prompt": text}


def hold_list(items, hiding):
    """Prompt Lab candidates: {"prompts": [...]} as today, or {"prompt_refs": [...]} while hiding."""
    return {"prompt_refs": put_many(items)} if hiding else {"prompts": list(items)}


def hold_beats(beats, hiding, text_key="prompt", extra=()):
    """Writer beats as they go to the page. Not hiding: unchanged (copies). Hiding: text_key (the still's prompt; "scene"
    for the director) and "motion" become prompt_ref / motion_ref, and each field in extra (the fable's "camera") becomes
    <field>_ref; title, line, seconds and the rest stay."""
    beats = [dict(b) for b in beats or []]
    if not hiding: return beats
    keys = [(text_key, "prompt_ref"), ("motion", "motion_ref")] + [(f, f + "_ref") for f in extra]
    vals = [b.get(k) or "" for b in beats for k, _ in keys]
    ids = iter(put_many(vals))
    for b in beats:
        for k, rk in keys: b.pop(k, None); b[rk] = next(ids)
    return beats


def rewrite_out(results, hiding, line):
    """The rewrite reply. Not hiding: {ok, text, texts} as today. Hiding: {ok, ref, refs, line}, line = the user's own words."""
    results = list(results)
    if not hiding: return {"ok": True, "text": results[0], "texts": results}
    ids = put_many(results)
    return {"ok": True, "ref": ids[0], "refs": ids, "line": line}


def hold_plan(plan, hiding):
    """A Cast Lock plan as /api/film/lock/analyse returns it. Hiding: each state's desc / change and each beat's must_show
    become desc_ref / change_ref / must_show_ref (a field that is empty or None is dropped); id, name, label and every
    other key stay. Not hiding: unchanged."""
    if not hiding or not isinstance(plan, dict): return plan
    p = copy.deepcopy(plan); slots = []
    for c in p.get("characters") or []:
        for s in (c.get("states") or []) if isinstance(c, dict) else []:
            if isinstance(s, dict): slots += [(s, f) for f in PLAN_STATE_FIELDS if f in s]
    for b in p.get("beats") or []:
        if isinstance(b, dict): slots += [(b, f) for f in PLAN_BEAT_FIELDS if f in b]
    keep = [(o, f) for o, f in slots if isinstance(o.get(f), str) and o.get(f)]
    ids = put_many([o[f] for o, f in keep])
    for o, f in slots: o.pop(f, None)
    for (o, f), rid in zip(keep, ids): o[f + "_ref"] = rid
    return p


def resolve_plan(plan):
    """The plan the page sends back to /api/film/lock/run: desc_ref / change_ref / must_show_ref -> text, in place.
    A plan with plain text passes unchanged. Raises KeyError(EXPIRED)."""
    if not isinstance(plan, dict): return plan
    for c in plan.get("characters") or []:
        for s in (c.get("states") or []) if isinstance(c, dict) else []:
            if isinstance(s, dict): resolve_obj(s, PLAN_STATE_FIELDS)
    for b in plan.get("beats") or []:
        if isinstance(b, dict): resolve_obj(b, PLAN_BEAT_FIELDS)
    return plan


def plan_errors(errors):
    """Cast Lock plan rejections as the page sees them while prompts are hidden: castlock.validate's messages can quote a
    state's desc, so each attempt becomes one neutral line with only the count."""
    out = []
    for errs in errors or []:
        k = len(errs or [])
        out.append([f"the writer's plan was rejected ({k} problem{'s' if k != 1 else ''})"])
    return out
