"""Writer prompts: built-in prompts of the Library / Film / Prompt Lab writers, and the /api/writers endpoints.

The rewrite goals register themselves in rewrite_util.py. Any other module can register its writer the same way:
    from . import writerprompts as _wp
    _wp.register("castlock.analyse", "Cast Lock analyser", "Film: Cast Lock", BUILTIN_TEXT, area="Film")
    sys_prompt = _wp.system("castlock.analyse", tail=JSON_CONTRACT)      # active prompt + contract
Try it works for any registered writer that has a runner in TRY below (others answer "no sample runner yet")."""
import json
import os
import re
import sys
import types

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import writerprompts as _wp
from . import rewrite_util as _rw   # noqa: F401  (registers the rewrite.* writers)

router = APIRouter()

# ---- built-in prompts (moved verbatim from app.py; the JSON reply contract and the safety floor stay at the call site) ----
_FIXED = ("After this prompt the server adds the safety line (only if switched on) and the reply format (a JSON object); "
          "placeholders like {n} are filled in when the writer runs.")
_wp.register(
    "describe", "Describe", "Library: Describe (one prompt per picked picture)",
    "You write prompt-ready descriptions of pictures for the Qwen-Image model with the mzqv LoRA. "
    "You are shown {k} picture{s}. For each one, in order, write one rich natural-language prompt that would "
    "recreate it: the man (build, skin, hair, face, body; never state an age), pose and action, clothing or nudity, setting, light, colour, "
    "framing and camera. Begin every prompt with the trigger word mzqv. ",
    notes=_FIXED + " {k} is the number of pictures and {s} is 's' when there are several. With several pictures the server "
    "also asks for one combined prompt.", area="Library",
    sample="", sample_hint="Library file names (blank: your newest picture)")
_wp.register(
    "meld", "Meld instruction", "Library: Meld (the instruction preview and render)",
    "You combine several photos of men into one new man. Look at the pictures and find the natural attachment points: whose "
    "face suits whose build, which skin, hair and body parts match, and how light and setting can be made consistent. Then write "
    "ONE consistent image-edit instruction that builds one man from the reference pictures, naming which picture each part comes "
    "from (Picture 1, Picture 2, ...), and the setting and light. One paragraph, under 90 words. Do not start with mzqv. ",
    notes=" The server puts 'mzqv, ' in front of the result.", area="Library",
    sample="", sample_hint="2 to 4 library file names (blank: your 2 newest pictures)")
_wp.register(
    "order", "Auto order", "Library and Film: Auto order for a film",
    "You are a film editor. You get the pieces of a short film in the order they were collected: clips, pictures and prompt notes "
    "(a note is an idea or a scene description with no picture yet). Put ALL of them in the order that tells the best story, "
    "with a clear opening, a build, and an ending; keep related shots together and let shots flow into each other by subject, "
    "setting, light and motion. Judge the clips and pictures by the images you are shown as well as by their prompts. ",
    notes=" Each reply item is the original item's number plus one short reason.", area="Film",
    sample="he wakes up alone in a hotel room\nthe two men say goodbye at the station\nthey meet at a rainy bus stop\n"
           "they share a taxi through the neon city",
    sample_hint="One prompt note per line (text-only items)")
_wp.register(
    "fable.story", "Fable story", "Library: Fable (the story)",
    "You are a storyteller for an adult image and film studio. Look at the pictures and write one short story (150 to 300 words) "
    "that the people and places in them could live, with a clear opening, a build and an ending. Plain readable prose. ",             area="Film",
    sample="", sample_hint="An idea to follow (optional); uses your newest picture")
_wp.register(
    "fable.beats", "Fable beats", "Library: Fable (story to film beats, and Fable pictures)",
    "You are a film director. Turn the story into film beats: short shots that tell it in order. For each beat give a "
    "prompt-ready description of the still image (begin it with the trigger word mzqv; the man, pose, setting, light, framing), "
    "the camera (shot size and movement) and the motion (what moves during the clip). Keep the people looking like the pictures. ",
    notes="Each beat has the keys prompt, camera and motion.", area="Film",
    sample="A man checks into a seaside hotel after a long drive. He meets a stranger on the balcony at sunset. "
           "They talk until the lights of the town come on, and at dawn he leaves a note on the stranger's door.",
    sample_hint="A short story; uses your newest picture for the look")
_wp.register(
    "lab.seed", "Seed prompts", "Prompt Lab: the first generation",
    "You are an expert text-to-image prompt engineer running the first generation of an "
    "evolutionary prompt search. Given the user's idea, write "
    "{n} DIVERSE, concrete, complete image prompts that each realize the idea a different way "
    "- vary composition, setting, lighting, camera angle, mood and style across them. "
    "Each prompt stands alone and is richly descriptive. "
    "Do not include a negative prompt or style suffix; those are handled separately. ",
    notes="{n} is how many prompts. The target model's prompting advice is added after.", area="Prompt Lab",
    sample="a man reading on a sunny balcony", sample_hint="The idea")
_wp.register(
    "lab.evolve", "Evolve prompts", "Prompt Lab: next generation from your likes and dislikes",
    "You are running selection in an evolutionary text-to-image prompt search. "
    "The user LIKED some prompts (their images worked well) and DISLIKED others. "
    "Produce {n} NEW prompts for the next generation: keep and recombine what made the liked "
    "prompts work, push a little further in those directions, and avoid the qualities of the "
    "disliked ones. Keep every prompt faithful to the core idea, concrete and complete, and keep "
    "the set diverse with no near-duplicates. Do not include a negative prompt or style suffix. ",
    notes="{n} is how many prompts.", area="Prompt Lab",
    sample="a man reading on a sunny balcony\n+ a man reading on a sunny balcony, warm afternoon light, medium shot\n"
           "- a man on a balcony, harsh flash, wide shot",
    sample_hint="Line 1: the idea. Then '+ prompt' for liked, '- prompt' for disliked")
_wp.register(
    "lab.probe", "Probe variants", "Prompt Lab: Control-Probing (one change per variant)",
    "You are running a controlled experiment in a text-to-image prompt search. Start from the BEST prompt (the first "
    "liked one). Write {n} variants of it. Each variant changes EXACTLY ONE aspect - for example lighting, pose, camera "
    "angle, framing, setting, expression, body detail, wardrobe, colour or mood - and keeps every other word the same. "
    "Use a different aspect for each variant, favouring aspects the liked pictures suggest matter. ",
    notes="{n} is how many variants; each reply item also names what changed.", area="Prompt Lab",
    sample="a man reading on a sunny balcony\n+ a man reading on a sunny balcony, warm afternoon light, medium shot",
    sample_hint="Line 1: the idea. Then '+ prompt' for the best (liked) prompt")


# ---- endpoints ----
def _bad(msg, code=400):
    return JSONResponse({"ok": False, "error": msg}, status_code=code)


@router.get("/api/writers")
def writers_list():
    return {"ok": True, "floor": _wp.SAFETY.strip(), "canon": _wp.CANON.strip(), "settings": _wp.settings(), "ltx_negative": _LTX_NEG, "areas": list(_wp.AREAS), "writers": _wp.listing(),
            "tryable": sorted(i for i in _wp.ids() if _runner(i))}


try:
    from .comfy_h3 import LTX_NEG as _LTX_NEG
except Exception:
    _LTX_NEG = ""


class WriterSettingsReq(BaseModel):
    safety_line: bool | None = None
    canon_line: bool | None = None
    story_rules: bool | None = None
    push_in: bool | None = None
    rerender_before_lock: bool | None = None
    edit_refs_keep_shape: bool | None = None
    auto_trigger: bool | None = None
    ref_legend: bool | None = None
    video_negative: bool | None = None
    rw_model_notes: bool | None = None
    rw_keep_subject: bool | None = None
    rw_mzqv_rule: bool | None = None
    rw_budget: bool | None = None
    edit_new_seed: bool | None = None
    blank_negative: bool | None = None
    check_beats: bool | None = None
    check_face: bool | None = None
    check_pose: bool | None = None
    check_must_show: bool | None = None
    quick_check: bool | None = None
    auto_retry_checks: bool | None = None
    split_two_person: bool | None = None
    face_min: float | None = None
    check_budget_s: int | None = None
    check_writer_may_evict: bool | None = None
    split_writer_may_evict: bool | None = None
    face_match_floor: float | None = None
    pose_kp_conf: float | None = None
    pose_merge_px: int | None = None
    pose_merge_shared: int | None = None
    own_ages: bool | None = None
    pan2_rewrite: bool | None = None
    hide_prompts: bool | None = None


@router.get("/api/writer-settings")
def writer_settings_get():
    return {"ok": True, "settings": _wp.settings(), "floor": _wp.SAFETY.strip(), "canon": _wp.CANON.strip(), "ltx_negative": _LTX_NEG}


@router.post("/api/writer-settings")
def writer_settings_set(r: WriterSettingsReq, request: Request):
    kw = {k: v for k, v in r.model_dump().items() if v is not None}
    from . import privacy
    denied = privacy.guard_settings(kw, request)
    if denied is not None: return denied
    return {"ok": True, "settings": _wp.set_settings(**kw)}


class WriterSaveReq(BaseModel):
    prompt: str | None = None
    preset: str | None = None


@router.post("/api/writers/{wid}")
def writers_save(wid: str, r: WriterSaveReq):
    if not _wp.registered(wid):
        return _bad(f"unknown writer: {wid}", 404)
    try:
        st = _wp.save(wid, prompt=r.prompt, preset=r.preset)
    except ValueError as e:
        return _bad(str(e))
    return {"ok": True, "id": wid, **st, "active": _wp.raw(wid)}


@router.post("/api/writers/{wid}/reset")
def writers_reset(wid: str):
    if not _wp.registered(wid):
        return _bad(f"unknown writer: {wid}", 404)
    st = _wp.reset(wid)
    return {"ok": True, "id": wid, **st, "active": _wp.raw(wid)}


class WriterTryReq(BaseModel):
    sample: str = ""
    prompt: str | None = None      # unsaved text from the editor; None = the saved active prompt
    model_label: str | None = None  # rewrite only: write for this target model


@router.post("/api/writers/{wid}/try")
def writers_try(wid: str, r: WriterTryReq, request: Request):
    if not _wp.registered(wid):
        return _bad(f"unknown writer: {wid}", 404)
    run = _runner(wid)
    if not run:
        return _bad(f"{wid} has no sample runner yet")
    kind, fn = run
    if r.prompt is not None and len(r.prompt) > _wp.MAX_LEN:
        return _bad(f"the prompt is too long (at most {_wp.MAX_LEN} characters)")
    A = sys.modules[__package__ + ".app"]
    text = r.prompt if (r.prompt or "").strip() else None
    sample = (r.sample or "").strip()[:3000]

    def body(rq):   # one tracked writer call, through the same helper the feature uses
        try:
            with _wp.trial(wid, text) if text else _nullctx():
                out = fn(A, sample, request, r)
            return {"ok": True, "output": out}
        except Exception as e:
            msg = str(e) or type(e).__name__
            if "asleep" in msg or "unreachable" in msg or type(e).__name__ == "URLError":
                return {"ok": False, "error": "the writer (chat machine) is asleep or unreachable"}
            return {"ok": False, "error": f"{type(e).__name__}: {msg}"[:400]}

    rq = types.SimpleNamespace(prompt=f"try {wid}: {sample[:200]}", job=None)
    res = A._tracked(kind)(body)(rq)
    res.update(id=wid, used="unsaved edit" if text else "saved prompt")
    return res


class _nullctx:
    def __enter__(self): return self
    def __exit__(self, *a): return False


# ---- Try it runners: each calls the feature's own (untracked) function, so the prompt is assembled exactly as in use ----
def _ok(res):
    if hasattr(res, "body"):
        try:
            res = json.loads(res.body)
        except Exception:
            res = {"ok": False, "error": "unreadable reply"}
    if not isinstance(res, dict) or not res.get("ok"):
        raise RuntimeError((res or {}).get("error") if isinstance(res, dict) else "failed")
    return res


def _files(A, sample, request, n, lo=1):
    """Library file names from the sample text, or the caller's newest visible pictures."""
    names = [os.path.basename(x.split("?")[0]) for x in re.split(r"[\s,]+", sample or "") if x]
    names = [x for x in names if x.lower().endswith(A._JOIN_IMG + A._JOIN_VID)]
    if names:
        return A._lib_check(names[:8], request, clips=True)
    got = []
    try:
        cand = sorted((f for f in os.listdir(A.OUT_DIR) if f.lower().endswith(A._JOIN_IMG)),
                      key=lambda f: os.path.getmtime(os.path.join(A.OUT_DIR, f)), reverse=True)[:200]
    except OSError:
        cand = []
    for f in cand:
        try:
            got += A._lib_check([f], request)
        except Exception:
            continue
        if len(got) >= n:
            break
    if len(got) < lo:
        raise RuntimeError(f"needs at least {lo} picture{'s' if lo > 1 else ''} in the library")
    return got


def _votes(sample):
    lines = [x.strip() for x in (sample or "").splitlines() if x.strip()]
    idea = lines[0] if lines else "a man reading on a sunny balcony"
    liked = [x[1:].strip() for x in lines[1:] if x.startswith("+")]
    disliked = [x[1:].strip() for x in lines[1:] if x.startswith("-")]
    return idea, liked or [idea], disliked


def _rewrite_runner(goal):
    def run(A, sample, request, r):
        res = _ok(A.rewrite.__wrapped__(A.RewriteReq(text=sample or "a man on a rooftop at night", goal=goal,
                                                     model_label=r.model_label or None)))
        return res["text"]
    return run


def _describe(A, sample, request, r):
    names = _files(A, sample, request, 1)
    res = _ok(A.lib_describe.__wrapped__(A.LibDescribeReq(files=names), request))
    out = "\n\n".join(f"{n}: {t}" for n, t in zip(names, res["each"]))
    return out + (f"\n\ncombined: {res['combined']}" if len(names) > 1 else "")


def _meld(A, sample, request, r):
    names = _files(A, sample, request, 2, lo=2)
    refs, _ = A._lib_refs(names)
    return _ok(A._meld_preview.__wrapped__(r=A.LibMeldReq(files=refs, preview=True), request=request, refs=refs, note=None))["instruction"]


def _order(A, sample, request, r):
    notes = [x.strip() for x in (sample or "").splitlines() if x.strip()][:12]
    if len(notes) < 2:
        raise RuntimeError("give at least 2 notes, one per line")
    res = _ok(A.lib_order.__wrapped__(A.LibOrderReq(items=[A.LibOrderItem(note=x, prompt=x) for x in notes]), request))
    if res.get("fallback"):
        return "(the writer's order was not usable: " + str(res.get("note") or "") + ")"
    return "\n".join(f"{i + 1}. {notes[k]}  -  {w}" for i, (k, w) in enumerate(zip(res["order"], res["why"])))


def _fable_story(A, sample, request, r):
    names = _files(A, sample if re.search(r"\.(png|jpe?g|webp|mp4|webm|mov)\b", sample or "", re.I) else "", request, 1)
    idea = "" if re.search(r"\.(png|jpe?g|webp)\b", sample or "", re.I) else sample
    return A._fable_story(A.LibFableReq(files=names, idea=idea, out="story"), names)


def _fable_beats(A, sample, request, r):
    names = _files(A, "", request, 1)
    beats = A._fable_beats(A.LibFableReq(files=names, out="beats"), names, sample or "A man waits for someone at a station.", 4)
    return "\n\n".join(f"Beat {i + 1}: {b['prompt']}\n  camera: {b['camera']}\n  motion: {b['motion']}" for i, b in enumerate(beats))


def _seed(A, sample, request, r):
    res = _ok(A.evolve_seed.__wrapped__(A.EvolveSeedReq(describe=sample or "a man reading on a sunny balcony", n=3)))
    return "\n\n".join(f"{i + 1}. {p}" for i, p in enumerate(res["prompts"]))


def _evolve(probe):
    def run(A, sample, request, r):
        idea, liked, disliked = _votes(sample)
        res = _ok(A.evolve_next.__wrapped__(A.EvolveNextReq(describe=idea, liked=liked, disliked=[] if probe else disliked,
                                                            probe=probe, n=3), request))
        ch = res.get("changed") or []
        return "\n\n".join(f"{i + 1}. {p}" + (f"  (changed: {ch[i]})" if i < len(ch) and ch[i] else "")
                           for i, p in enumerate(res["prompts"]))
    return run


TRY = {"describe": ("describe", _describe), "meld": ("meld-write", _meld), "order": ("order", _order),
       "fable.story": ("fable", _fable_story), "fable.beats": ("fable", _fable_beats),
       "lab.seed": ("evolve", _seed), "lab.evolve": ("evolve", _evolve(False)), "lab.probe": ("evolve", _evolve(True))}


def _runner(wid):
    if wid in TRY:
        return TRY[wid]
    if wid.startswith("rewrite.") and wid[8:] in _rw.GOALS:
        return ("rewrite", _rewrite_runner(wid[8:]))
    return None
