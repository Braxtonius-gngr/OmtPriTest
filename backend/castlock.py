"""Cast Lock: per-state looks (turnarounds and beat patches) for the cast of a film, and wiring each beat to them.

Torch-free on purpose so it can be unit-tested fast. app.py owns the writer call, the HTTP endpoints and the render
of each look through the existing image handler; this module owns:
  - the state vocabulary and the lock data shape,
  - the deterministic validator (the writer's plan is never trusted as is),
  - the planner rule: beat patch (1 render) or turnaround (3 or 4 renders),
  - the estimator,
  - the instruction builders for turnaround views and patches,
  - per-beat reference selection (state files + the labelled legend through filmrun.label_refs),
  - the staleness fingerprint,
  - the review-window flags,
  - the lock run's steps on the filmrun store (a run with kind "lock" whose "beats" are the looks).

State ids: "<dress>" or "<dress>_<body>".
  dress: clothed (clothed_2..clothed_6 for a second outfit), underwear, shirt_off, pants_down, nude
  body:  flaccid, semi_erect, erect   (the v4 caption `state` terms; only with pants_down or nude)
"""
import copy, hashlib, json, os, re, statistics

from . import filmrun

VERSION = 1
STATES_MAX = 6            # per person
CAST_MAX = 4
MODEL = "qwen-mzqv-v41"   # stills / looks
SUBJECT = "man"           # mzqv is a man; the patch wording is fixed by the spec ("same man")

DRESS = ("clothed", "underwear", "shirt_off", "pants_down", "nude")
BODY = ("flaccid", "semi_erect", "erect")
BODY_OK_WITH = ("pants_down", "nude")       # a body state is only visible (and only allowed) with these
BODY_TERM = {"flaccid": "flaccid", "semi_erect": "semi-erect", "erect": "erect"}   # v4 caption-terms.json `state`
DRESS_LABEL = {"clothed": "clothed", "underwear": "in underwear", "shirt_off": "shirt off", "pants_down": "pants down", "nude": "nude"}
STATE_RE = re.compile(r"^(clothed(?:_[2-6])?|underwear|shirt_off|pants_down|nude)(?:_(flaccid|semi_erect|erect))?$")

VIEWS = ("front", "three_quarter", "back")              # default: 3 renders per turnaround
VIEWS_FULL = ("front", "three_quarter", "side", "back")  # the "full 4-angle" toggle
VIEW_LABEL = {"front": "front", "three_quarter": "three-quarter", "side": "side", "back": "back", "patch": "patch"}
VIEW_ROLE = {"front": " (front view)", "three_quarter": " (three-quarter view)", "side": " (side view)", "back": " (back view)", "patch": ""}
VIEW_TEXT = {   # the turnaround wording (Image page TR_POS), told as a pose; v4 angle terms where the vocabulary has one
    "front": "Front view: he stands facing the camera straight on, arms relaxed at his sides.",
    "three_quarter": "Three-quarter view: he is turned about 45 degrees to his left, one shoulder nearer the camera, his face seen at a three-quarter angle.",
    "side": "Side view: he is turned 90 degrees to his left and seen in profile, arms relaxed.",
    "back": "Back view: he is turned 180 degrees so we see his back, the back of his head and the backs of his legs; his face is not visible.",
}
RENDER_S_FALLBACK = 120.0
TURN_SIZE = (896, 1152)   # portrait, about 1 MP: whole body head to feet (same as the Image page turnaround)


# ---- vocabulary -----------------------------------------------------------------------------------------------
def parse_state(sid):
    """'nude_erect' -> ('nude', 'erect'); 'clothed_2' -> ('clothed_2', None). None for an id outside the vocabulary."""
    m = STATE_RE.match(str(sid or ""))
    if not m: return None
    dress, body = m.group(1), m.group(2)
    if body and dress not in BODY_OK_WITH: return None
    return dress, body


def dress_base(dress): return "clothed" if str(dress).startswith("clothed") else dress


def state_label(sid):
    p = parse_state(sid)
    if not p: return str(sid)
    dress, body = p
    lab = DRESS_LABEL[dress_base(dress)] + (" " + dress.rsplit("_", 1)[1] if dress != dress_base(dress) else "")
    return lab + (", " + BODY_TERM[body] if body else "")


def vocabulary_text():
    """The vocabulary as the writer sees it."""
    return ("State ids are built ONLY from these parts. Clothing part: clothed (the outfit; clothed_2 .. clothed_6 for a "
            "different outfit later in the story), underwear, shirt_off, pants_down, nude. Body part, only after pants_down "
            "or nude, and only when the story shows it: _flaccid, _semi_erect, _erect. Examples: clothed, pants_down_erect, "
            "nude_flaccid, nude_erect. No other words, no new categories.")


# ---- normalising the writer's plan -----------------------------------------------------------------------------
def _txt(v, n=160): return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _reserved_state():
    return dict(checks=[], retries=0, needs_attention=False)


def _reserved_beat():
    return dict(must_show="", checks=[], retries=0, needs_attention=False)


def normalise(raw, n_beats, cast_names=None):
    """The writer's JSON -> the lock plan shape (unknown keys dropped, reserved verifier fields added). Never raises:
    anything malformed is left for validate() to report."""
    raw = raw if isinstance(raw, dict) else {}
    chars = []
    for c in raw.get("characters") or []:
        if not isinstance(c, dict): continue
        ci = c.get("cast_index")   # kept as given: a non-integer is reported by validate(), never coerced
        states = []
        for s in c.get("states") or []:
            if not isinstance(s, dict): continue
            sid = _txt(s.get("id"), 40).lower()
            lab = state_label(sid) if parse_state(sid) else (_txt(s.get("label"), 60) or sid)   # the vocabulary's words, never the writer's
            states.append(dict(id=sid, label=lab, desc=_txt(s.get("desc"), 160),
                               needs_views=bool(s.get("needs_views")), kind="turnaround", base_state=None, change=None,
                               beats=[], files={}, **_reserved_state()))
        name = _txt(c.get("name"), 40)
        if not name and cast_names and _isint(ci) and 0 <= ci < len(cast_names): name = _txt(cast_names[ci], 40)
        chars.append(dict(cast_index=ci, name=name, states=states))
    beats = []
    by = {}; dups = []; bad = []
    for b in raw.get("beats") or []:
        if not isinstance(b, dict): continue
        bi = b.get("beat")
        if not _isint(bi): bad.append(bi); continue
        if bi in by: dups.append(bi); continue   # the first entry for a beat wins; the repeat is reported
        uses = []
        for u in b.get("uses") or []:
            if not isinstance(u, dict): continue
            uses.append(dict(cast_index=u.get("cast_index"), state=_txt(u.get("state"), 40).lower()))
        feat = [x for x in b.get("features") or [] if _isint(x)]
        by[bi] = dict(beat=bi, uses=uses, features=sorted(set(feat)), must_show=_txt(b.get("must_show"), 240),
                      checks=[], retries=0, needs_attention=False)
    for i in range(n_beats):
        beats.append(by.get(i) or dict(beat=i, uses=[], features=[], **_reserved_beat()))
    extra = sorted(k for k in by if not (0 <= k < n_beats))
    return dict(version=VERSION, characters=chars, beats=beats, stale=False, _extra_beats=extra,
                _dup_beats=sorted(set(dups)), _bad_beats=bad, _empty=not raw.get("characters"))


def _isint(v): return isinstance(v, int) and not isinstance(v, bool)


# ---- who is in a beat ----------------------------------------------------------------------------------------
def _named_in(name, text):
    name = str(name or "").strip()
    if len(name) < 2: return False
    return re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", str(text or ""), re.I) is not None


def featured(plan, i, beat_texts=None, cast_names=None):
    """Cast indices a beat features: what the writer said (features + uses), plus every cast member named in the beat
    text. Names come from the cast (cast_names, by position) AND from the plan's characters, so a person the writer
    left out entirely is still found."""
    b = plan["beats"][i]
    out = {x for x in b.get("features") or [] if _isint(x)} | {u["cast_index"] for u in b.get("uses") or [] if _isint(u.get("cast_index"))}
    if beat_texts and i < len(beat_texts):
        names = {ci: [nm] for ci, nm in enumerate(cast_names or [])}
        for c in plan["characters"]:
            if _isint(c.get("cast_index")): names.setdefault(c["cast_index"], []).append(c.get("name"))
        for ci, nms in names.items():
            if any(_named_in(nm, beat_texts[i]) for nm in nms): out.add(ci)
    return out


# ---- validator --------------------------------------------------------------------------------------------------
def validate(plan, n_beats, n_cast, beat_texts=None, cast_names=None):
    """Deterministic checks. Returns a list of error strings ([] = valid). cast_names (by cast position) lets it find
    a person the writer left out: anyone named in a beat must have a state in that beat."""
    errs = []
    if not isinstance(plan, dict): return ["the plan is not an object"]
    chars = plan.get("characters") or []
    if plan.get("_empty") or not chars or not any(c.get("states") for c in chars if isinstance(c, dict)):
        return ["the plan is empty: every person in the beats needs at least one state"]
    if plan.get("_extra_beats"): errs.append(f"beats {plan['_extra_beats']} do not exist (there are {n_beats} beats, numbered from 0)")
    if plan.get("_dup_beats"): errs.append(f"beats {plan['_dup_beats']} are listed more than once")
    if plan.get("_bad_beats"): errs.append(f"beat numbers {plan['_bad_beats']!r} are not integers")
    seen_ci = set(); states_of = {}
    for c in chars:
        ci = c.get("cast_index")
        if not _isint(ci): errs.append(f"cast_index {ci!r} is not an integer"); continue
        if not (0 <= ci < n_cast): errs.append(f"cast_index {ci!r} is not in the cast (0..{n_cast - 1})"); continue
        if ci in seen_ci: errs.append(f"cast_index {ci} is listed twice"); continue
        seen_ci.add(ci)
        ids = [s["id"] for s in c.get("states") or []]
        if len(ids) > STATES_MAX: errs.append(f"{c.get('name') or ci} has {len(ids)} states; at most {STATES_MAX}")
        for sid in ids:
            if parse_state(sid) is None: errs.append(f"unknown state id {sid!r} for {c.get('name') or ci}")
        dup = sorted({x for x in ids if ids.count(x) > 1})
        if dup: errs.append(f"{c.get('name') or ci} has duplicate states {dup}")
        looks = {}
        for s in c.get("states") or []:   # two ids that would render the same look (same outfit words, same body)
            p = parse_state(s["id"])
            if not p or not s.get("desc"): continue
            k = (dress_base(p[0]), p[1], s["desc"].strip().lower())
            if k in looks and looks[k] != s["id"]: errs.append(f"{c.get('name') or ci}: states {looks[k]!r} and {s['id']!r} are the same look ({s['desc']!r})")
            looks.setdefault(k, s["id"])
        states_of[ci] = set(ids)
    used = set()
    for i in range(n_beats):
        b = plan["beats"][i] if i < len(plan.get("beats") or []) else {"uses": []}
        seen = set()
        for u in b.get("uses") or []:
            ci, sid = u.get("cast_index"), u.get("state")
            if not _isint(ci): errs.append(f"beat {i} uses cast_index {ci!r}, which is not an integer"); continue
            if ci not in states_of: errs.append(f"beat {i} uses cast_index {ci!r}, which has no states"); continue
            if ci in seen: errs.append(f"beat {i} gives cast_index {ci} two states"); continue
            seen.add(ci)
            if sid not in states_of[ci]: errs.append(f"beat {i} uses unknown state {sid!r} for cast_index {ci}"); continue
            used.add((ci, sid))
        if i < len(plan.get("beats") or []):
            for ci in sorted(featured(plan, i, beat_texts, cast_names) - seen):
                if 0 <= ci < n_cast:
                    nm = (cast_names[ci] if cast_names and ci < len(cast_names) and cast_names[ci] else "")
                    errs.append(f"beat {i} features cast_index {ci}" + (f" ({nm})" if nm else "") + " but gives no state for them")
    for c in chars:
        ci = c.get("cast_index")
        if ci not in states_of: continue
        for s in c.get("states") or []:
            if (ci, s["id"]) not in used: errs.append(f"state {s['id']!r} of {c.get('name') or ci} is never used by a beat")
    return errs


# ---- planner rule: patch or turnaround ------------------------------------------------------------------------
def _one_term_apart(a, b):
    """(distance, how) when state a can be made from existing state b by changing exactly ONE term, else None.
      1 body-only:   same clothing, one body term for another (nude_flaccid -> nude_erect)
      2 dress-only:  one clothing term for another, same body (pants_down_erect -> nude_erect); never from a clothed
                     state (an outfit change from clothed is a full turnaround by default)
      3 body added:  same clothing, the base shows no body term (nude -> nude_erect)
    Two-term jumps (clothing AND body, e.g. clothed -> nude_flaccid) are never patches."""
    pa, pb = parse_state(a), parse_state(b)
    if not pa or not pb or a == b: return None
    (da, ba), (db, bb) = pa, pb
    if da == db and ba and bb and ba != bb: return (1, "body")
    if da != db and ba == bb and dress_base(db) != "clothed": return (2, "dress")
    if da == db and ba and not bb: return (3, "body")
    return None


def _pants_down_parts(desc):
    """'blue shorts; white t-shirt still on' -> ('blue shorts', 'white t-shirt'). Without ';' the desc is what is still worn."""
    d = _txt(desc, 160)
    if ";" in d:
        bottoms, top = (x.strip(" ,.") for x in d.split(";", 1))
        bottoms = re.sub(r"\s*\b(pulled|pushed|tugged|dropped)\b.*$", "", bottoms, flags=re.I).strip(" ,.")   # "blue shorts pulled down"
        top = re.sub(r"\s*\b(still (on|worn)|on top)\b\s*$", "", top, flags=re.I).strip(" ,.")
        return bottoms or "pants", top or None
    return "pants", d or None


def dress_change(dress, desc, body):
    d = dress_base(dress); bt = BODY_TERM[body] if body else None
    if d == "pants_down":
        bottoms, top = _pants_down_parts(desc)
        return ((f"still wearing {top}, but " if top else "") + f"his {bottoms} are pulled down to mid-thigh and still on his legs, "
                "waistband stretched across his thighs, not removed; penis exposed" + (f", {bt}" if bt else ""))
    txt = {"clothed": "wearing " + (desc or "his clothes"), "underwear": "wearing only " + (desc or "his underwear"),
           "shirt_off": "shirtless" + (", wearing only " + desc if desc else ""), "nude": "fully nude"}[d]
    return txt + (", " + bt if bt else "")


def desc_phrase(desc):
    """A state's outfit words as a noun phrase for 'same ...' ('blue shorts; white t-shirt still on' -> 'blue shorts and white t-shirt')."""
    d = _txt(desc, 160)
    if ";" in d:
        a, b = _pants_down_parts(d); d = a + (" and " + b if b else "")
    return d


def assign_kinds(plan):
    """Fills each state's beats, kind, base_state and change (in place; also returns the plan).
    A state used by exactly one beat that differs from an already-planned turnaround of the same person by one
    body-state or outfit term becomes kind "patch" (1 render). Everything else is kind "turnaround"."""
    for c in plan["characters"]:
        for s in c["states"]: s["beats"] = []
    idx = {(c["cast_index"], s["id"]): s for c in plan["characters"] for s in c["states"]}
    for b in plan["beats"]:
        for u in b.get("uses") or []:
            s = idx.get((u["cast_index"], u["state"]))
            if s is not None and b["beat"] not in s["beats"]: s["beats"].append(b["beat"])
    for c in plan["characters"]:
        turn = []
        for s in c["states"]:   # pass 1: every state on 2+ beats (or needing side/back views) is a turnaround
            s.update(kind="turnaround", base_state=None, change=None)
            if len(s["beats"]) != 1 or s.get("needs_views"): turn.append(s)
        for s in c["states"]:   # pass 2: lone states in order; a later lone state may patch from an earlier one
            if s in turn: continue
            cands = [(d[0], c["states"].index(t), t, d[1]) for t in turn for d in [_one_term_apart(s["id"], t["id"])] if d]
            if not cands: turn.append(s); continue
            _, _, t, how = min(cands, key=lambda x: (x[0], x[1]))   # the nearest base: body-only, then dress-only, then body added
            dress, body = parse_state(s["id"])
            s.update(kind="patch", base_state=t["id"],
                     change=f"his penis is now {BODY_TERM[body]}" if how == "body" else dress_change(dress, s.get("desc"), None))
    return plan


def views_for(state, full_views=False):
    if state.get("kind") == "patch": return ["patch"]
    return list(VIEWS_FULL if full_views else VIEWS)


# ---- estimator ---------------------------------------------------------------------------------------------------
def measured_render_seconds(jobs, model_prefix=MODEL, mp_lo=0.8, mp_hi=1.6, fallback=RENDER_S_FALLBACK):
    """Median seconds of finished image jobs of the looks model at about 1 MP with real guidance (>= 20 steps).
    `jobs` is the jobs.json list. Falls back to 120 s when there are fewer than 3 such jobs."""
    xs = []
    for j in jobs or []:
        try:
            if j.get("kind") != "image" or j.get("status") != "done" or not str(j.get("model") or "").startswith(model_prefix): continue
            w, h = (int(v) for v in str(j.get("size") or "0x0").split("x"))
            if not (mp_lo <= w * h / 1e6 <= mp_hi) or int(j.get("steps") or 0) < 20: continue
            dt = float(j["finished"]) - float(j["started"])
            if 3 < dt < 900: xs.append(dt)
        except (TypeError, ValueError, KeyError): continue
    return round(statistics.median(xs), 1) if len(xs) >= 3 else float(fallback)


def estimate(plan, full_views=False, render_s=None, have=None, flags=None, n_parts=None):
    """Renders and minutes. have(cast_index, state_id) -> True skips a state whose files are already made (re-lock).
    flags: the review flags (accepted, or their defaults): each split beat is counted in the film as n_parts + 1 anchor
    stills and n_parts clips instead of 1 still and 1 clip (n_parts = splitter.N_DEFAULT until the writer has split it)."""
    rs = float(render_s or RENDER_S_FALLBACK)
    n_turn = n_patch = renders = reused = 0
    for c in plan["characters"]:
        for s in c["states"]:
            if have and have(c["cast_index"], s["id"]): reused += 1; continue
            if s.get("kind") == "patch": n_patch += 1; renders += 1
            else: n_turn += 1; renders += len(VIEWS_FULL if full_views else VIEWS)
    secs = renders * rs
    looks = n_turn + n_patch
    text = (f"{looks} look{'s' if looks != 1 else ''}: {n_turn} full turnaround{'s' if n_turn != 1 else ''}"
            + (f" + {n_patch} patch{'es' if n_patch != 1 else ''}" if n_patch else "")
            + f", about {renders} render{'s' if renders != 1 else ''}, about {max(1, round(secs / 60))} min"
            + (f" ({reused} already made)" if reused else ""))
    from . import splitter
    n = int(n_parts or splitter.N_DEFAULT); nb = len(plan.get("beats") or [])
    sb = len([b for b in filmrun.accepted_splits(flags) if 0 <= b < nb])
    stills, clips = nb + sb * n, nb + sb * (n - 1)
    if sb: text += (f"; the film: {stills} stills and {clips} clips ({sb} split beat{'s' if sb != 1 else ''}: "
                    f"{n + 1} anchor stills and {n} clips each)")
    return dict(turnarounds=n_turn, patches=n_patch, looks=looks, renders=renders, reused=reused,
                render_s=rs, seconds=round(secs), minutes=round(secs / 60, 1), full_views=bool(full_views), text=text,
                split_beats=sb, film_stills=stills, film_clips=clips)


# ---- instruction builders ----------------------------------------------------------------------------------------
def state_phrase(state):
    dress, body = parse_state(state["id"])
    return dress_change(dress, state.get("desc"), body)


def role(name, state, view):
    """'Ethan, pants down (front view)'; a patch has no view words."""
    return f"{name}, {state.get('label') or state_label(state['id'])}" + VIEW_ROLE.get(view, "")


def turnaround_prompt(name, state, view, first_file=None):
    """The edit instruction for one turnaround view. Image 1 is always the cast picture (identity); later views
    also get Image 2, this state's first render (state consistency). The legend comes from filmrun.label_refs."""
    roles = [name or "the person"] + ([role(name or "the person", state, "front")] if first_file else [])
    keep = ("Keep the face, hair, skin, build and proportions of image 1"
            + ("; keep the clothing and body state exactly as in image 2." if first_file else "."))
    body = (f"mzqv, Full-body photo of the {SUBJECT} from image 1, {state_phrase(state)}. {VIEW_TEXT[view]} {keep} "
            "Plain white background, even soft studio light, whole body in frame head to feet.")
    return filmrun.label_refs(body, roles, "qwen-edit")


NUDE_CHANGE = re.compile(r"\b(fully nude|nude|naked|undressed|no clothes)\b", re.I)


def patch_prompt(change, base_desc=None):
    """The single-reference patch (no legend: one picture needs no numbering).
    A change to nude keeps nothing of the base outfit (not even shoes) and uses the mzqv v4.1 caption order (state word
    second) and its anatomy terms: "same jeans" or "keep the shoes" beside "fully nude" gave half-dressed or doll-like looks."""
    if NUDE_CHANGE.search(str(change or "")):
        return (f"mzqv, nude, same {SUBJECT}, same face, same hair, same body and proportions, exactly the same skin colour and tone. "
                f"Change only: {change}: every piece of clothing and footwear is removed, bare feet, his "
                "anatomy fully visible. Keep the pose, background and light exactly as in the picture.")
    same = desc_phrase(base_desc)
    return (f"mzqv, same {SUBJECT}, same face, same body and proportions, same skin" + (f", same {same}" if same else "")
            + f". Change only: {change}. Keep the pose, shoes, background and everything else exactly as in the picture.")


# ---- the lock run (a filmrun run with kind "lock"; its "beats" are the looks) ------------------------------------
def looks_from_plan(plan, cast, full_views=False):
    """One look per (character, state): turnarounds first (in character order), then patches, so a patch's base is made first."""
    looks = []
    for kind in ("turnaround", "patch"):
        for c in plan["characters"]:
            ci = c["cast_index"]
            for k, s in enumerate(c["states"]):
                if s.get("kind", "turnaround") != kind: continue
                base = next((x for x in c["states"] if x["id"] == s.get("base_state")), None) if kind == "patch" else None
                looks.append(dict(base_desc=(base or {}).get("desc") or "",cast_index=ci, name=c.get("name") or "", state=s["id"], k=k, label=s.get("label") or state_label(s["id"]),
                                  kind=kind, base_state=s.get("base_state"), change=s.get("change"), desc=s.get("desc") or "",
                                  cast_file=cast[ci] if 0 <= ci < len(cast) else None, views=views_for(s, full_views),
                                  files={}, sent={}, status="pending", error=None, attempts=0, interrupts=0, **_reserved_state()))
    return looks


def look_prompts(plan, cast, full_views=False):
    """[{name, state, view, prompt}]: the exact instruction of every picture this plan renders, for the review card."""
    out = []
    for lk in looks_from_plan(plan, cast, full_views):
        st = dict(id=lk["state"], label=lk["label"], desc=lk["desc"])
        for v in lk["views"]:
            p = patch_prompt(lk["change"], lk["base_desc"]) if lk["kind"] == "patch" else turnaround_prompt(lk["name"], st, v, "front" if v != "front" else None)
            out.append(dict(name=lk["name"], state=lk["label"], view=v, prompt=p))
    return out


def _look_have(look, view): return filmrun._have((look.get("files") or {}).get(view))


def next_view(look):
    for v in look["views"]:
        if not _look_have(look, v): return v
    return None


def _main_file(look):
    """The look's main picture: the patch, else the front view."""
    f = look.get("files") or {}
    return f.get("patch") or f.get("front")


def _base_look(run, look):
    for j, x in enumerate(run["beats"]):
        if x["cast_index"] == look["cast_index"] and x["state"] == look.get("base_state"): return j, x
    return None, None


def lock_plan(run):
    """The remaining steps of a lock run: ("look", i) once per missing view, turnarounds before patches.
    A patch waits for its base look's main picture; looks in error are skipped (retry clears them)."""
    steps = []
    for i, lk in enumerate(run["beats"]):
        if lk.get("status") == "error": continue
        if lk["kind"] == "patch":
            j, base = _base_look(run, lk)
            if base is None or base.get("status") == "error" or not (filmrun._have(_main_file(base)) or any(s[1] == j for s in steps)): continue
        steps += [("look", i)] * sum(1 for v in lk["views"] if not _look_have(lk, v))
    return steps


def look_request(run, i):
    """What the step renders now: {view, refs (file names), prompt, seed, size (w, h) or None (= the base's shape)}."""
    lk = run["beats"][i]; view = next_view(lk)
    if view is None: raise ValueError("this look is already complete")
    seed = (int(run.get("seed") or 101) + 10 * i + lk["views"].index(view)) % 2**31
    if lk["kind"] == "patch":
        _, base = _base_look(run, lk)
        bf = _main_file(base or {})
        if not filmrun._have(bf): raise ValueError(f"the base look ({lk.get('base_state')}) has no picture yet")
        return dict(view=view, refs=[bf], prompt=patch_prompt(lk["change"], lk.get("base_desc")), seed=seed, size=None)
    if not lk.get("cast_file"): raise ValueError(f"no cast picture for {lk.get('name') or 'cast ' + str(lk['cast_index'] + 1)}")
    first = (lk.get("files") or {}).get("front") if view != "front" else None
    if view != "front" and not filmrun._have(first): raise ValueError("the front view is missing")
    st = dict(id=lk["state"], label=lk["label"], desc=lk.get("desc"))
    refs = [lk["cast_file"]] + ([first] if first else [])
    return dict(view=view, refs=refs, prompt=turnaround_prompt(lk.get("name"), st, view, first), seed=seed, size=TURN_SIZE)


def record_view(run, i, file, sent=None):
    """step_ok for a look: the file goes to the look and to the lock record's state. Returns the look's new status."""
    lk = run["beats"][i]; view = next_view(lk)
    if view is None: return "done"
    lk.setdefault("files", {})[view] = file
    if sent is not None: lk.setdefault("sent", {})[view] = sent
    for c in (run.get("lock") or {}).get("characters") or []:
        if c.get("cast_index") != lk["cast_index"]: continue
        for s in c.get("states") or []:
            if s.get("id") == lk["state"]: s.setdefault("files", {})[view] = file
    return "pending" if next_view(lk) else "done"


def sync_lock_files(run):
    """Write every look's files into the lock record's states (after a re-lock reused some looks)."""
    for lk in run.get("beats") or []:
        for c in (run.get("lock") or {}).get("characters") or []:
            if c.get("cast_index") != lk.get("cast_index"): continue
            for s in c.get("states") or []:
                if s.get("id") == lk.get("state"): s["files"] = dict(lk.get("files") or {})
    return run


def lock_step_label(run, step):
    _, i = step; n = len(run["beats"]); lk = run["beats"][i]
    v = next_view(lk) or ""
    return f"Cast lock: look {i + 1}/{n} {lk.get('name') or ''} {lk['label']}".replace("  ", " ") + (f" ({VIEW_LABEL.get(v, v)})" if v else "")


def lock_final_status(run):
    bad = [i for i, lk in enumerate(run["beats"]) if lk.get("status") == "error"]
    if bad: return "error", "failed look" + ("s " if len(bad) > 1 else " ") + ", ".join(str(i + 1) for i in bad)
    miss = [i for i, lk in enumerate(run["beats"]) if next_view(lk)]
    if miss: return "error", "look" + ("s " if len(miss) > 1 else " ") + ", ".join(str(i + 1) for i in miss) + " could not start (base look missing)"
    return "done", None


def lock_record(run):
    """The lock as a film run uses it: {version, characters:[{cast_index, name, states:[{id,label,kind,files,...}]}], beats, ...}."""
    return copy.deepcopy(run.get("lock") or {})


def lock_files(lock):
    """Every file a lock refers to (for the hidden-file checks)."""
    out = []
    for c in (lock or {}).get("characters") or []:
        for s in c.get("states") or []: out += [f for f in (s.get("files") or {}).values() if f]
    return out


def public_extra(run):
    looks = run["beats"]
    return dict(looks_done=sum(1 for lk in looks if not next_view(lk)), looks_total=len(looks),
                renders_done=sum(1 for lk in looks for v in lk["views"] if _look_have(lk, v)),
                renders_total=sum(len(lk["views"]) for lk in looks))


# ---- applying a lock to a film beat -------------------------------------------------------------------------------
def lock_errors(lock):
    """Problems with a lock a film run would use: a use naming a person or state the lock does not have, or a look
    without its picture."""
    errs = []
    chars = {c.get("cast_index"): c for c in (lock or {}).get("characters") or []}
    for b in (lock or {}).get("beats") or []:
        for u in b.get("uses") or []:
            c = chars.get(u.get("cast_index"))
            s = next((x for x in (c or {}).get("states") or [] if x.get("id") == u.get("state")), None)
            if not c: errs.append(f"beat {b.get('beat')} uses cast_index {u.get('cast_index')!r}, which the lock has no looks for")
            elif not s: errs.append(f"beat {b.get('beat')} uses state {u.get('state')!r}, which {c.get('name') or 'that person'} does not have in the lock")
            elif not [f for f in (s.get("files") or {}).values() if f]:
                errs.append(f"beat {b.get('beat')}: the look {c.get('name') or ''} {u.get('state')!r} has no picture yet")
    return errs


def beat_refs(lock, i, cast, cast_names=None, max_refs=CAST_MAX, warnings=None):
    """(files, roles) for beat i of a film run that has a lock, or None (no lock / the beat has no `uses`: the caller
    keeps the plain cast pictures, as before). One reference per character the beat uses: the state's front view
    (a patch: its one picture). A state whose file is missing is NEVER replaced by another picture (that would be a
    different state): the person gets no reference and a warning goes to `warnings`. A beat with uses but no usable
    file returns ([], []), never None, so the caller does not fall back to the cast pictures either."""
    if not lock: return None
    beats = lock.get("beats") or []
    b = next((x for x in beats if x.get("beat") == i), None)
    if not b or not b.get("uses"): return None
    chars = {c.get("cast_index"): c for c in lock.get("characters") or []}
    files, roles = [], []
    for u in sorted(b["uses"], key=lambda u: (u.get("cast_index") if isinstance(u.get("cast_index"), int) else 99)):
        ci = u.get("cast_index"); c = chars.get(ci) or {}
        s = next((x for x in c.get("states") or [] if x.get("id") == u.get("state")), None)
        name = c.get("name") or (cast_names[ci] if cast_names and isinstance(ci, int) and ci < len(cast_names) and cast_names[ci] else None) \
            or (filmrun.cast_roles(ci + 1)[ci] if isinstance(ci, int) and ci >= 0 else "the person")
        fs = (s or {}).get("files") or {}
        f = fs.get("patch") or fs.get("front")
        if s and filmrun._have(f):
            files.append(f); roles.append(role(name, s, "patch" if fs.get("patch") else "front"))
        elif warnings is not None:
            warnings.append(f"{name}, {(s or {}).get('label') or state_label(u.get('state'))}: "
                            + ("the look's picture is missing" if s else "this state is not in the lock") + ", so no reference was sent for him")
    return files[:max_refs], roles[:max_refs]


def film_lock(lock):
    """A lock as stored on a film run: only what the beats need (uses + state files), sanitised."""
    lock = lock if isinstance(lock, dict) else {}
    f = lambda v: os.path.basename(str(v).split("?")[0]) if v else None
    chars = []
    for c in lock.get("characters") or []:
        if not isinstance(c, dict) or not isinstance(c.get("cast_index"), int): continue
        sts = [dict(id=_txt(s.get("id"), 40), label=_txt(s.get("label"), 60) or state_label(s.get("id")), kind=s.get("kind") or "turnaround",
                    files={str(k): f(v) for k, v in (s.get("files") or {}).items() if k in VIEW_LABEL and v})
               for s in c.get("states") or [] if isinstance(s, dict)]
        chars.append(dict(cast_index=c["cast_index"], name=_txt(c.get("name"), 40), states=sts))
    beats = []
    for b in lock.get("beats") or []:
        if not isinstance(b, dict) or not isinstance(b.get("beat"), int): continue
        beats.append(dict(beat=b["beat"], uses=[dict(cast_index=u.get("cast_index"), state=_txt(u.get("state"), 40))
                                                for u in b.get("uses") or [] if isinstance(u, dict)]))
    return dict(version=VERSION, characters=chars, beats=beats)


# ---- staleness -------------------------------------------------------------------------------------------------------
def _h(x): return hashlib.sha1(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _beat_text(b): return (b.get("prompt") or "") if isinstance(b, dict) else str(b or "")


def fingerprint(cast, beats, idea, plan=None):
    """What a lock was made from: the cast files, each beat's prompt and uses, the idea. `hash` covers all of it."""
    uses = [sorted((u.get("cast_index"), u.get("state")) for u in (b.get("uses") or [])) for b in (plan or {}).get("beats") or []]
    fp = dict(idea=_h(_txt(idea, 4000)), cast=[str(x or "") for x in cast], beats=[_h(_beat_text(b).strip()) for b in beats or []], uses=_h(uses))
    fp["hash"] = _h([fp["idea"], fp["cast"], fp["beats"], fp["uses"]])
    return fp


def staleness(lock, cast, beats, idea, uses=None):
    """{stale, changed:{idea, cast:[i], beats:[i], beat_count, uses}, redo:[{cast_index,state}], reanalyse}.
    `uses` = the beats' current uses (the UI's state chips) if the user swapped any; None = unchanged.
    Only the states of a person whose cast picture changed must be rendered again; a changed idea or beat text needs a
    new analysis (which then reuses every look whose inputs are the same)."""
    old = (lock or {}).get("fingerprint") or {}
    now = fingerprint(cast, beats, idea)
    oc, nc = old.get("cast") or [], now["cast"]
    cast_ch = [i for i in range(max(len(oc), len(nc))) if (oc[i] if i < len(oc) else None) != (nc[i] if i < len(nc) else None)]
    ob, nb = old.get("beats") or [], now["beats"]
    beat_ch = [i for i in range(max(len(ob), len(nb))) if (ob[i] if i < len(ob) else None) != (nb[i] if i < len(nb) else None)]
    uses_ch = False; uses_h = old.get("uses")
    if uses is not None:
        cur = [sorted((u.get("cast_index"), u.get("state")) for u in (x or [])) for x in uses]
        uses_h = _h(cur); uses_ch = uses_h != old.get("uses")
    now["uses"] = uses_h; now["hash"] = _h([now["idea"], now["cast"], now["beats"], now["uses"]])
    changed = dict(idea=now["idea"] != old.get("idea"), cast=cast_ch, beats=beat_ch, beat_count=len(ob) != len(nb), uses=uses_ch)
    chars = {c.get("cast_index"): c for c in (lock or {}).get("characters") or []}
    redo = [dict(cast_index=c.get("cast_index"), state=s.get("id")) for c in chars.values()
            if c.get("cast_index") in cast_ch for s in c.get("states") or []]
    new_people = [i for i in range(len(nc)) if nc[i] and i in cast_ch and not (chars.get(i) or {}).get("states")]
    redo += [dict(cast_index=i, state=None) for i in new_people]   # a person with no looks yet: plan and make them
    changed["new_people"] = new_people
    changed["cast_count"] = len(oc) != len(nc)
    stale = bool(changed["idea"] or cast_ch or beat_ch or changed["beat_count"] or uses_ch)
    reanalyse = bool(changed["idea"] or beat_ch or changed["beat_count"] or changed["cast_count"] or new_people)
    return dict(stale=stale, changed=changed, redo=redo, reanalyse=reanalyse,
                hash=now["hash"], locked_hash=old.get("hash"))


def state_key(cast_file, state, full_views=False):
    """Two looks with the same key are the same render job: a re-lock copies the files instead of rendering again."""
    return _h([str(cast_file or ""), state.get("id"), _txt(state.get("desc"), 160), state.get("kind"), state.get("base_state"),
               state.get("change"), list(views_for(state, full_views))])


def look_key(looks, lk, _depth=0):
    """A look's reuse key; a patch's key includes its base look's key, so a changed base outfit is never reused."""
    st = dict(id=lk.get("state"), desc=lk.get("desc"), kind=lk.get("kind"), base_state=lk.get("base_state"), change=lk.get("change"))
    base = None
    if lk.get("kind") == "patch" and _depth < 4:
        b = next((x for x in looks if x.get("cast_index") == lk.get("cast_index") and x.get("state") == lk.get("base_state")), None)
        base = look_key(looks, b, _depth + 1) if b else "missing"
    return _h([state_key(lk.get("cast_file"), st), lk.get("views"), base])


def reuse_from(prev_run, looks, full_views=False):
    """Copy the files of every finished look of an earlier lock run whose inputs are unchanged. Returns the reused indices."""
    if not prev_run: return []
    done = {}
    pl = prev_run.get("beats") or []
    for lk in pl:
        if lk.get("views") and all(_look_have(lk, v) for v in lk["views"]):
            done[look_key(pl, lk)] = lk
    out = []
    for i, lk in enumerate(looks):
        old = done.get(look_key(looks, lk))
        if old: lk["files"] = dict(old["files"]); lk["status"] = "done"; lk["reused"] = True; out.append(i)
    return out


# ---- review-window flags ------------------------------------------------------------------------------------------------
def _state_of(chars, use):
    c = chars.get(use.get("cast_index")) or {}
    return next((s for s in c.get("states") or [] if s.get("id") == use.get("state")), None) or {}


# Words that name contact between two people (a two_body flag needs one of these in the beat text).
CONTACT = re.compile(r"\b(touch\w*|hold(s|ing)?|held|hug\w*|kiss\w*|embrac\w*|grab\w*|grip\w*|caress\w*|strok\w*|rub\w*|"
                     r"massag\w*|cuddl\w*|carr(y|ies|ied|ying)|lift(s|ed|ing)?|pull(s|ed|ing)?|push(es|ed|ing)?|"
                     r"lean(s|ed|ing)? (on|against|into)|hands? on|arms? (around|round)|shak\w* hands|straddl\w*|"
                     r"rid(e|es|ing)|on top of|from behind|lap|wrestl\w*|spoon\w*|thrust\w*|penetrat\w*|fuck\w*|suck\w*|"
                     r"lick\w*|blow ?jobs?|jerk\w*|grind\w*|press\w* against|tackl\w*|slap\w*|spank\w*|tickl\w*|"
                     r"undress\w* (him|her|each other)|in (his|her) arms)\b", re.I)
SPLIT_LABEL = "Split this beat into 2-3 short sub-beats, one contact or motion change each"


def split_default_setting():
    """The visible switch "Split two-person beats automatically" (Models & Settings)."""
    from . import writerprompts
    return bool(writerprompts.setting("split_two_person"))


def flags(plan, cast, beat_texts=None, have_file=None, split_default=None):
    """Deterministic review-window flags: [{id, beat, kind, reason, suggest:{action,label}, default, cast_index, state}].
    have_file(f) -> bool says whether a cast picture is usable (missing reference). Split flags (two_body_lone_state,
    two_body) default to the split_two_person setting unless split_default is given."""
    sd = split_default_setting() if split_default is None else bool(split_default)
    out = []
    add = lambda **k: out.append(dict(id=f"f{len(out) + 1}", **k))
    chars = {c["cast_index"]: c for c in plan["characters"] if isinstance(c.get("cast_index"), int)}
    nm = lambda ci: (chars.get(ci) or {}).get("name") or f"cast {ci + 1}"
    for c in plan["characters"]:
        ci = c["cast_index"]
        f = cast[ci] if isinstance(ci, int) and 0 <= ci < len(cast) else None
        if not f or (have_file and not have_file(f)):
            bs = sorted({b for s in c["states"] for b in s.get("beats") or []})
            add(beat=bs[0] if bs else None, kind="missing_ref", reason=f"{nm(ci)} has no usable cast picture, so their looks cannot be made",
                suggest=dict(action="add_cast_picture", label=f"Add a picture of {nm(ci)} to the cast"), default=False,
                cast_index=ci, state=None)
    for c in plan["characters"]:
        ci = c["cast_index"]
        for s in c["states"]:
            if len(s.get("beats") or []) != 1: continue
            bi = s["beats"][0]
            if s.get("kind") == "patch":
                add(beat=bi, kind="lone_state_patch", reason=f"{nm(ci)}, {s['label']} appears only in beat {bi + 1}",
                    suggest=dict(action="patch", label="Use a beat patch (1 render) instead of a full turnaround (3 renders)"),
                    default=True, cast_index=ci, state=s["id"])
            else:
                add(beat=bi, kind="lone_state", reason=f"{nm(ci)}, {s['label']} appears only in beat {bi + 1} and no other look is one change away",
                    suggest=dict(action="keep", label="Keep the full turnaround"), default=True, cast_index=ci, state=s["id"])
    for b in plan["beats"]:
        uses = b.get("uses") or []
        people = featured(plan, b["beat"], beat_texts)
        if len(people) < 2: continue
        lone = [u for u in uses if len(_state_of(chars, u).get("beats") or []) == 1]
        if lone:
            add(beat=b["beat"], kind="two_body_lone_state",
                reason=f"beat {b['beat'] + 1} has {len(people)} people and a look used only here ({', '.join(nm(u['cast_index']) + ' ' + state_label(u['state']) for u in lone)}): contact is easy to get wrong",
                suggest=dict(action="split", label=SPLIT_LABEL), default=sd, cast_index=None, state=None)
    lone_beats = {f["beat"] for f in out if f["kind"] == "two_body_lone_state"}
    for b in plan["beats"]:
        if b["beat"] in lone_beats: continue
        people = sorted({u.get("cast_index") for u in b.get("uses") or [] if _isint(u.get("cast_index"))})
        text = beat_texts[b["beat"]] if beat_texts and 0 <= b["beat"] < len(beat_texts) else ""
        m = CONTACT.search(str(text or "")) if len(people) >= 2 else None
        if m:
            add(beat=b["beat"], kind="two_body",
                reason=f"beat {b['beat'] + 1} has {len(people)} people in contact: bodies easily warp when one clip holds it all",
                suggest=dict(action="split", label=SPLIT_LABEL), default=sd, cast_index=None, state=None)
    return out


def apply_decisions(plan, flag_list, decisions):
    """decisions: {flag id: True (accept) | False (decline)}; a flag without a decision takes its default.
    Declining a lone-state patch makes it a full turnaround. Returns the flags with `accepted` set."""
    out = []
    for f in flag_list or []:
        acc = decisions.get(f["id"]) if isinstance(decisions, dict) and f["id"] in decisions else f.get("default", False)
        f = dict(f, accepted=bool(acc)); out.append(f)
        if f["kind"] == "lone_state_patch" and not f["accepted"]:
            for c in plan["characters"]:
                if c["cast_index"] != f["cast_index"]: continue
                for s in c["states"]:
                    if s["id"] == f["state"]: s.update(kind="turnaround", base_state=None, change=None, needs_views=True)
    return out


# ---- the fallback plan --------------------------------------------------------------------------------------------------
def fallback_plan(n_beats, cast_names, beat_texts=None):
    """One state per person ("clothed", as shown in the cast picture). A beat uses everyone it names, or everyone when it
    names nobody. People no beat uses get no state."""
    n = len(cast_names)
    uses_by_beat = []
    for i in range(n_beats):
        named = [ci for ci in range(n) if beat_texts and i < len(beat_texts) and _named_in(cast_names[ci], beat_texts[i])]
        uses_by_beat.append(named or list(range(n)))
    used = {ci for u in uses_by_beat for ci in u}
    raw = dict(characters=[dict(cast_index=ci, name=cast_names[ci] or "", states=[dict(id="clothed", label="as shown", desc="the clothes he wears in image 1")] if ci in used else [])
                           for ci in range(n)],
               beats=[dict(beat=i, uses=[dict(cast_index=ci, state="clothed") for ci in u], features=u) for i, u in enumerate(uses_by_beat)])
    return assign_kinds(normalise(raw, n_beats, cast_names))


def cast_slots(files):
    """Cast files by slot (cast_index = position). An empty slot is refused: dropping it would shift every later index."""
    for k, f in enumerate(files):
        if not str(f or "").strip(): raise ValueError(f"cast slot {k + 1} is empty: add a picture there or remove the slot")
    return [os.path.basename(str(f).split("?")[0]) for f in files]


def lock_refusal(run):
    """Why a film run may not use this lock run, or None. Only a finished lock can be used."""
    if not run or run.get("kind") != "lock": return "no such cast lock"
    if run.get("status") != "done":
        return f"the cast lock is not finished ({run.get('status')}): wait for it, retry its failed looks, or lock the cast again"
    return None


def analyse_job_stack(stack, files, hidden_ids_for):
    """(stack to put on the analyse job, blank its prompt?). A cast file in a hidden stack hides the job like that stack."""
    hidden = sorted(set().union(*(hidden_ids_for(f) for f in files))) if files else []
    return (stack or (hidden[0] if hidden else None)), bool(hidden)


def public_plan(plan):
    return {k: v for k, v in plan.items() if not k.startswith("_")}
