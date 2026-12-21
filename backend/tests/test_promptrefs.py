"""omt-show Task 4: server-side prompt references (backend/promptrefs.py) and where app.py uses them.
app.py imports torch, so it is never imported here: its text is parsed with ast, and _tracked / _resolve_req run exec'd with stubs."""
import ast
import functools
import json
import os
import re
import types

import pytest
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend import promptrefs
from backend import writerprompts as _wp


class Clock:
    def __init__(self, t=1_000_000.0): self.t = t
    def __call__(self): return self.t


@pytest.fixture
def store(tmp_path):
    clk = Clock()
    promptrefs.init(str(tmp_path / "data" / "prompt_refs.json"), clock=clk)
    return clk


def test_put_get_roundtrip(store, tmp_path):
    rid = promptrefs.put("a man on a pier at dusk, 85mm")
    assert re.fullmatch(r"pr_[0-9a-f]{16}", rid)
    assert promptrefs.get(rid) == "a man on a pier at dusk, 85mm"
    assert promptrefs.put("x") != promptrefs.put("x")   # never one id for two puts
    # on disk, written atomically (no .tmp left), and read back after a fresh init
    p = tmp_path / "data" / "prompt_refs.json"
    assert p.exists() and not (tmp_path / "data" / "prompt_refs.json.tmp").exists()
    assert rid in json.loads(p.read_text())["refs"]
    promptrefs.init(str(p), clock=store)
    assert promptrefs.get(rid) == "a man on a pier at dusk, 85mm"


def test_unknown_ref_refuses(store):
    with pytest.raises(KeyError) as e:
        promptrefs.resolve_obj({"prompt_ref": "pr_x"})
    assert promptrefs.why(e.value) == "prompt reference expired: make it again"
    assert e.value.args[0] == "prompt reference expired: make it again"
    assert promptrefs.get("pr_x") is None and promptrefs.get(None) is None


def test_refs_expire_after_30_days(store):
    rid = promptrefs.put("old text")
    store.t += 30 * 86400 - 5
    assert promptrefs.get(rid) == "old text"
    store.t += 10
    assert promptrefs.get(rid) is None
    with pytest.raises(KeyError): promptrefs.resolve_obj({"prompt_ref": rid})
    promptrefs.put("new")   # the next write drops expired entries from the file
    assert rid not in promptrefs._load()


def test_store_caps_at_5000(store, monkeypatch):
    monkeypatch.setattr(promptrefs, "MAX", 5)
    ids = promptrefs.put_many([f"t{i}" for i in range(4)])
    more = [promptrefs.put("t4"), promptrefs.put("t5"), promptrefs.put("t6")]
    assert len(promptrefs._load()) == 5
    assert promptrefs.get(ids[0]) is None and promptrefs.get(ids[1]) is None   # the oldest go first
    assert promptrefs.get(ids[2]) == "t2" and promptrefs.get(more[-1]) == "t6"
    assert promptrefs.MAX == 5 and promptrefs.TTL_S == 30 * 86400


def test_store_default_limits():
    import importlib
    m = importlib.reload(promptrefs)
    assert m.MAX == 5000 and m.TTL_S == 30 * 86400


def test_film_beats_accept_text_or_ref(store):
    pr, mr = promptrefs.put("WRITTEN STILL PROMPT"), promptrefs.put("WRITTEN MOTION")
    beats = [{"title": "Arrive", "prompt": "my own words", "motion": "he walks", "seconds": 4},
             {"title": "Look", "line": "He looks back.", "prompt_ref": pr, "motion_ref": mr, "seconds": 5}]
    promptrefs.resolve_beats(beats)
    assert beats[0] == {"title": "Arrive", "prompt": "my own words", "motion": "he walks", "seconds": 4}
    assert beats[1] == {"title": "Look", "line": "He looks back.", "prompt": "WRITTEN STILL PROMPT", "motion": "WRITTEN MOTION", "seconds": 5}
    with pytest.raises(KeyError):
        promptrefs.resolve_beats([{"prompt": "fine"}, {"prompt_ref": "pr_0000000000000000"}])


def test_resolve_obj_on_request_objects(store):
    class R(BaseModel):
        prompt: str = ""
        prompt_ref: str | None = None
        negative_prompt: str = ""
        negative_prompt_ref: str | None = None
    r = R(prompt_ref=promptrefs.put("REAL"), negative_prompt="mine")
    promptrefs.resolve_obj(r)
    assert r.prompt == "REAL" and r.negative_prompt == "mine"
    plain = R(prompt="typed")
    promptrefs.resolve_obj(plain)
    assert plain.prompt == "typed"


def test_hold_by_switch(store):
    assert promptrefs.hold("text", False) == {"prompt": "text"}
    h = promptrefs.hold("text", True)
    assert set(h) == {"prompt_ref"} and promptrefs.get(h["prompt_ref"]) == "text"
    assert promptrefs.hold_list(["a", "b"], False) == {"prompts": ["a", "b"]}
    hl = promptrefs.hold_list(["a", "b"], True)
    assert set(hl) == {"prompt_refs"} and [promptrefs.get(x) for x in hl["prompt_refs"]] == ["a", "b"]


def test_writer_beats_shape_by_switch(store):
    beats = [{"title": "Arrive", "line": "He arrives.", "scene": "SCENE TEXT", "motion": "MOTION TEXT", "seconds": 4.0}]
    assert promptrefs.hold_beats(beats, False, "scene") == beats
    out = promptrefs.hold_beats(beats, True, "scene")[0]
    assert set(out) == {"title", "line", "seconds", "prompt_ref", "motion_ref"}
    assert "SCENE TEXT" not in json.dumps(out) and "MOTION TEXT" not in json.dumps(out)
    back = [dict(out)]; promptrefs.resolve_beats(back)
    assert back[0]["prompt"] == "SCENE TEXT" and back[0]["motion"] == "MOTION TEXT"
    assert beats[0]["scene"] == "SCENE TEXT"   # the caller's list is not changed


def test_rewrite_keeps_users_words(store):
    assert promptrefs.rewrite_out(["NEW1", "NEW2"], False, "my words") == {"ok": True, "text": "NEW1", "texts": ["NEW1", "NEW2"]}
    out = promptrefs.rewrite_out(["NEW1", "NEW2"], True, "my words")
    assert out["ok"] and out["line"] == "my words" and out["refs"][0] == out["ref"]
    assert "NEW1" not in json.dumps(out) and promptrefs.get(out["refs"][1]) == "NEW2"


def test_lab_votes_take_text_or_ref(store):
    rid = promptrefs.put("EVOLVED PROMPT")
    assert promptrefs.texts(["typed", {"prompt_ref": rid}, {"prompt": "plain"}]) == ["typed", "EVOLVED PROMPT", "plain"]
    with pytest.raises(KeyError): promptrefs.texts([{"prompt_ref": "pr_nope"}])


def _plan():
    return {"version": 1, "characters": [{"cast_index": 0, "name": "Ben", "states": [
        {"id": "clothed", "label": "clothed", "desc": "GREY TEE AND SHORTS", "kind": "turnaround", "change": None, "beats": [0]},
        {"id": "nude", "label": "nude", "desc": "", "kind": "patch", "base_state": "clothed", "change": "TAKES OFF HIS TEE", "beats": [1]}]}],
        "beats": [{"beat": 0, "uses": [{"cast_index": 0, "state": "clothed"}], "features": [0], "must_show": "BEN WAVES"},
                  {"beat": 1, "uses": [{"cast_index": 0, "state": "nude"}], "features": [0], "must_show": ""}]}


def test_lock_plan_refs_both_ways(store):
    plan = _plan()
    assert promptrefs.hold_plan(plan, False) is plan
    held = promptrefs.hold_plan(plan, True)
    s = json.dumps(held)
    for secret in ("GREY TEE", "TAKES OFF", "BEN WAVES"): assert secret not in s
    st0, st1 = held["characters"][0]["states"]
    assert st0["id"] == "clothed" and st0["label"] == "clothed" and held["characters"][0]["name"] == "Ben"
    assert "desc_ref" in st0 and "desc" not in st0 and "change" not in st0 and "change_ref" not in st0
    assert "desc" not in st1 and "desc_ref" not in st1 and "change_ref" in st1
    assert "must_show_ref" in held["beats"][0] and "must_show" not in held["beats"][1]
    assert plan["characters"][0]["states"][0]["desc"] == "GREY TEE AND SHORTS"   # the original is untouched
    back = promptrefs.resolve_plan(json.loads(s))
    st0, st1 = back["characters"][0]["states"]
    assert st0["desc"] == "GREY TEE AND SHORTS" and st1["change"] == "TAKES OFF HIS TEE" and back["beats"][0]["must_show"] == "BEN WAVES"
    assert "desc_ref" not in st0
    assert promptrefs.resolve_plan(_plan()) == _plan()   # plain text passes unchanged
    bad = json.loads(s); bad["characters"][0]["states"][0]["desc_ref"] = "pr_gone"
    with pytest.raises(KeyError): promptrefs.resolve_plan(bad)


def test_writer_asks_for_line():
    t = _wp.BEAT_LINE
    assert '"line"' in t and "one" in t.lower() and "sentence" in t.lower()


# ---- app.py (parsed, never imported) ---------------------------------------------------------------------------------
_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = open(os.path.join(_BACKEND, "app.py"), encoding="utf-8").read()
_TREE = ast.parse(_SRC)
_FUNCS = {n.name: n for n in ast.walk(_TREE) if isinstance(n, ast.FunctionDef)}
_CLASSES = {n.name: n for n in ast.walk(_TREE) if isinstance(n, ast.ClassDef)}


def _seg(name): return ast.get_source_segment(_SRC, _FUNCS[name])


def _fields(cls): return {n.target.id for n in _CLASSES[cls].body if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}


def test_app_inits_store_next_to_privacy():
    line = next(l for l in _SRC.splitlines() if "privacy.init(" in l and "import privacy" in l)
    i = _SRC.splitlines().index(line)
    near = "\n".join(_SRC.splitlines()[i - 2:i + 3])
    assert "promptrefs.init(" in near and "prompt_refs.json" in near


def test_requests_take_refs():
    for cls in ("ImgReq", "VidReq", "AudioReq"):
        assert {"prompt_ref", "negative_prompt_ref"} <= _fields(cls), cls
    assert "prompt_ref" in _fields("LibMakeReq") and "text_ref" in _fields("RewriteReq") and "prompt_ref" in _fields("FilmLabelReq")
    for cls in ("ImgReq", "VidReq"):   # a page holding only a reference sends no prompt text: prompt must not be required
        ann = next(n for n in _CLASSES[cls].body if isinstance(n, ast.AnnAssign) and n.target.id == "prompt")
        assert ann.value is not None, f"{cls}.prompt is still required"


def _exec(*names, **extra):
    import __future__
    ns = dict(functools=functools, json=json, JSONResponse=JSONResponse, BaseModel=BaseModel, promptrefs=promptrefs,
              NO_PROMPT="no prompt: write one, or make it again", _NEEDS_PROMPT=("image", "video"))
    ns.update(extra)
    for nm in names:   # annotations are not evaluated (the request classes live in app.py)
        node = _FUNCS[nm]; node.decorator_list = []
        exec(compile(ast.fix_missing_locations(ast.Module([node], [])), "app.py", "exec", flags=__future__.annotations.compiler_flag, dont_inherit=True), ns)
    return ns


def test_tracked_resolves_before_job_open(store):
    opened, closed, lib = [], [], []
    def _job_open(kind, r): opened.append((kind, r.prompt)); return "img-1"
    def _job_close(jid, ok, error=None, file=None): closed.append((jid, ok))
    def _lib_add(**e): lib.append(e)
    ns = _exec("_resolve_req", "_tracked", _job_open=_job_open, _job_close=_job_close, _lib_add=_lib_add)

    class Req(BaseModel):
        prompt: str = ""
        prompt_ref: str | None = None
        negative_prompt: str = ""
        negative_prompt_ref: str | None = None
        job: str | None = None
        beats: list = []
    seen = []
    def endpoint(r: Req, request=None): seen.append((r.prompt, r.negative_prompt, r.beats)); return {"ok": True, "file": "img_1.png"}
    ep = ns["_tracked"]("image")(endpoint)

    rid, nid, bid = promptrefs.put("THE REAL PROMPT"), promptrefs.put("THE NEGATIVE"), promptrefs.put("BEAT TEXT")
    out = ep(r=Req(prompt_ref=rid, negative_prompt_ref=nid, beats=[{"prompt_ref": bid}, {"prompt": "typed"}]))
    assert out == {"ok": True, "file": "img_1.png", "job": "img-1"}   # the response names the job id used (omt-show Task 13)
    assert opened == [("image", "THE REAL PROMPT")]                       # the job record holds the real text
    assert seen == [("THE REAL PROMPT", "THE NEGATIVE", [{"prompt": "BEAT TEXT"}, {"prompt": "typed"}])]
    assert lib and lib[0]["prompt"] == "THE REAL PROMPT"                   # and so does the library entry

    ep(r=Req(prompt="typed text"))                                         # plain text: as today
    assert opened[-1] == ("image", "typed text")

    n = len(opened)
    res = ep(r=Req(prompt_ref="pr_0123456789abcdef"))                       # unknown: 410, no job, nothing rendered
    assert isinstance(res, JSONResponse) and res.status_code == 410
    assert json.loads(res.body) == {"ok": False, "error": "prompt reference expired: make it again"}
    assert len(opened) == n and len(seen) == 2


def test_tracked_turns_lab_votes_into_text(store):
    ns = _exec("_resolve_req", "_tracked", _job_open=lambda k, r: "evo-1", _job_close=lambda *a, **k: None, _lib_add=lambda **e: None)

    class EvReq(BaseModel):
        describe: str
        liked: list = []
        disliked: list = []
    got = []
    ep = ns["_tracked"]("evolve")(lambda r, request=None: got.append((r.liked, r.disliked)) or {"ok": True})
    rid = promptrefs.put("EVOLVED")
    ep(r=EvReq(describe="x", liked=["typed", {"prompt_ref": rid}], disliked=[{"prompt": "plain"}]))
    assert got == [(["typed", "EVOLVED"], ["plain"])]


def test_tracked_resolves_first():
    seg = _seg("_tracked")
    assert seg.index("_resolve_req(r, kind)") < seg.index("_job_open(kind, r)")
    assert "status_code=410" in seg


def test_writer_routes_hold_refs_when_hiding():
    for name, helper in (("rewrite", "promptrefs.rewrite_out("), ("write", "promptrefs.hold_beats("), ("direct", "promptrefs.hold_beats("),
                         ("evolve_seed", "promptrefs.hold_list("), ("evolve_next", "promptrefs.hold_list("),
                         ("film_lock_analyse", "promptrefs.hold_plan("), ("film_label", "promptrefs.hold(")):
        seg = _seg(name)
        assert helper in seg, f"{name} does not hand out references"
        assert "privacy.hiding(request)" in seg, f"{name} does not check the switch"
        assert any(a.arg == "request" for a in _FUNCS[name].args.args), name


def test_writer_routes_ask_for_line_and_fall_back_to_title():
    for name in ("write", "direct"):
        seg = _seg(name)
        assert "_wp.BEAT_LINE" in seg, f"{name}: the writer is not asked for a line"
        assert re.search(r"line=.*\.get\(\"line\"", seg), f"{name}: no line in the parsed beats"


def test_film_routes_resolve_refs():
    for name, call in (("film_run", "promptrefs.resolve_beats(r.beats)"), ("film_lock_run", "promptrefs.resolve_plan("),
                       ("film_lock_run", "promptrefs.resolve_beats(r.beats)"), ("film_lock_then", "_resolve_then("),
                       ("film_lock_run", "_resolve_then("), ("film_lock_check", "promptrefs.resolve_beats(r.beats)"),
                       ("film_label", "promptrefs.resolve_obj(r")):
        seg = _seg(name)
        assert call in seg, f"{name} does not resolve references ({call})"
        assert "410" in seg, f"{name}: an unknown reference must refuse with 410"


def test_resolve_then_body(store):
    ns = _exec("_resolve_then")
    rid = promptrefs.put("STILL")
    body = {"beats": [{"prompt_ref": rid}, {"prompt": "mine"}], "title": "t"}
    ns["_resolve_then"](body)
    assert body["beats"] == [{"prompt": "STILL"}, {"prompt": "mine"}]
    ns["_resolve_then"](None)   # no body: nothing to do
    with pytest.raises(KeyError): ns["_resolve_then"]({"beats": [{"motion_ref": "pr_nope"}]})



# ==== fix round 1 ======================================================================================================
from backend import castlock, privacy

SECRET = "SECRET-WRITTEN-TEXT"


@pytest.fixture
def hide(tmp_path, store):
    """(locked request, unlocked request) with hide_prompts on and a Troubleshooting PIN set in a tmp data dir."""
    from backend import stacks
    (tmp_path / "pout").mkdir(); stacks.init(str(tmp_path / "pout"), str(tmp_path / "pdata"))
    privacy.init(str(tmp_path / "pdata"))
    _wp.set_settings(hide_prompts=True); privacy.set_pin("1234")
    mk = lambda c=None: types.SimpleNamespace(cookies={privacy.COOKIE: c} if c else {})
    return mk(), mk(privacy.make_cookie())


# 4. resolve_obj clears the references it used
def test_resolve_clears_refs(store):
    class R(BaseModel):
        prompt: str = ""
        prompt_ref: str | None = None
        negative_prompt: str = ""
        negative_prompt_ref: str | None = None
    r = R(prompt_ref=promptrefs.put("REAL"))
    assert promptrefs.resolve_obj(r) == ["prompt"]
    assert r.prompt == "REAL" and r.prompt_ref is None and r.negative_prompt_ref is None
    assert "pr_" not in json.dumps(r.model_dump())                  # a stored request replays from text
    d = {"prompt_ref": promptrefs.put("T"), "motion_ref": None}
    assert promptrefs.resolve_obj(d) == ["prompt"] and d == {"prompt": "T"}


# 3. image / video never render with an empty prompt from a reference path
def _img_model():
    class ImgLike(BaseModel):
        repo_id: str = "x"
        prompt: str = ""
        prompt_ref: str | None = None
        negative_prompt: str = ""
        negative_prompt_ref: str | None = None
        job: str | None = None
    return ImgLike


def test_image_video_refuse_empty_prompt(store):
    opened = []
    ns = _exec("_resolve_req", "_tracked", _job_open=lambda k, r: opened.append(k) or "j", _job_close=lambda *a, **k: None,
               _lib_add=lambda **e: None, NO_PROMPT="no prompt: write one, or make it again", _NEEDS_PROMPT=("image", "video"))
    M = _img_model(); rendered = []
    for kind in ("image", "video"):
        ep = ns["_tracked"](kind)(lambda r, request=None: rendered.append(r.prompt) or {"ok": True})
        for body in (dict(prompt_ref=""), dict(prompt_ref=None), dict(), dict(prompt_ref=promptrefs.put("   "))):
            res = ep(r=M(**body))
            assert isinstance(res, JSONResponse) and res.status_code == 422, (kind, body)
            assert json.loads(res.body)["error"].startswith("no prompt")
        assert ep(r=M(prompt_ref=promptrefs.put("REAL"))) == {"ok": True, "job": "j"}
        assert ep(r=M(prompt="typed")) == {"ok": True, "job": "j"}
    assert rendered == ["REAL", "typed"] * 2 and opened == ["image", "image", "video", "video"]
    # other kinds (and server-made requests, which always pass prompt=) are not affected
    ep = ns["_tracked"]("audio")(lambda r, request=None: {"ok": True})
    assert ep(r=M()) == {"ok": True, "job": "j"}
    ep = ns["_tracked"]("image")(lambda r, request=None: {"ok": True})
    assert ep(r=M(prompt="")) == {"ok": True, "job": "j"}   # an explicit prompt="" (server-made, or a page as today) is left as it is


def test_rewrite_knows_text_came_from_a_ref():
    assert "_resolved: set = PrivateAttr(" in ast.get_source_segment(_SRC, _CLASSES["RewriteReq"])
    assert '"text" in r._resolved' in _seg("rewrite")


# 1. Cast Lock: validate's messages quote the desc; while hiding the page gets counts only
def _dup_look_plan():
    raw = {"characters": [{"cast_index": 0, "name": "Ben", "states": [
        {"id": "clothed", "label": "clothed", "desc": "RED SILK SHIRT"}, {"id": "clothed_2", "label": "clothed 2", "desc": "RED SILK SHIRT"}]}],
        "beats": [{"beat": 0, "features": [0], "uses": [{"cast_index": 0, "state": "clothed"}], "must_show": "x"},
                  {"beat": 1, "features": [0], "uses": [{"cast_index": 0, "state": "clothed_2"}], "must_show": "y"}]}
    return castlock.normalise(raw, 2, ["Ben"])


def test_lock_plan_errors_neutral_when_hiding():
    errs = castlock.validate(_dup_look_plan(), 2, 1, ["Ben walks", "Ben sits"], ["Ben"])
    assert any("RED SILK SHIRT" in m for m in errs)                      # the raw messages quote the desc
    out = promptrefs.plan_errors([errs, errs[:1]])
    assert "RED SILK" not in json.dumps(out)
    assert out == [[f"the writer's plan was rejected ({len(errs)} problem{'s' if len(errs) != 1 else ''})"], ["the writer's plan was rejected (1 problem)"]]
    seg = _seg("film_lock_analyse")
    assert "promptrefs.plan_errors(errors) if hide else" in seg
    seg = _seg("film_lock_run")
    i = seg.index("if errs:"); tail = seg[i:i + 400]
    assert "privacy.hiding(request)" in tail and "problem" in tail


# 2. Library makers: locked replies carry no written text; unlocked ones are unchanged
class _LibErr(Exception): pass
class _LibPartial(Exception):
    def __init__(self, msg, files): super().__init__(msg); self.files = list(files)


def _lib_ns(items_fn, **extra):
    import random, re as _re, traceback, urllib
    stubs = dict(privacy=privacy, re=_re, _random=random, traceback=traceback, urllib=urllib, _LibErr=_LibErr, _LibPartial=_LibPartial,
                 _CANCEL=set(), _DESC_MAX=8, _lib_stack_add=lambda *a: None, _lib_vision=lambda names: [],
                 _lib_check=lambda files, request, clips=False: list(files), _writer_items=items_fn,
                 _wp=types.SimpleNamespace(system=lambda *a, **k: "SYS", BEAT_LINE=_wp.BEAT_LINE, floor=lambda: ""))
    stubs.update(extra)
    return _exec("_lib_prompt", "_lib_done", "_lib_fail", "lib_describe", "_fable_story", "_fable_beats", "_fable_out",
                 "_fable_write", "_meld_instruction", "_meld_preview", "lib_recursify", **stubs)


def _items(sys_prompt, user, temp, n, images=None, keys=()):
    return [{"prompt": f"{SECRET} {i}", "changed": f"{SECRET} why", **{k: (f"plain {k} {i}" if k in ("title", "line") else f"{SECRET} {k}") for k in keys}} for i in range(n)], False


def _req_obj(**kw):
    d = dict(files=["a.png", "b.png"], file=None, n=None, seed=1, stack=None, job=None, fast=False, idea="", out="all", change="", instruction="")
    d.update(kw); return types.SimpleNamespace(**d)


def test_lib_describe_hides_written_prompts(hide):
    locked, unlocked = hide
    ns = _lib_ns(_items)
    out = ns["lib_describe"](_req_obj(), locked)
    assert out["ok"] and SECRET not in json.dumps(out) and len(out["prompt_refs"]) == 2 and out["count"] == 2
    assert promptrefs.get(out["prompt_refs"][0]).endswith(f"{SECRET} 0") and SECRET in promptrefs.get(out["combined_ref"])
    out = ns["lib_describe"](_req_obj(), unlocked)
    assert set(out) == {"ok", "each", "combined", "vision"} and SECRET in out["each"][0]


def test_lib_fable_hides_story_and_beats(hide):
    locked, unlocked = hide
    ns = _lib_ns(_items)
    out = ns["_fable_write"](_req_obj(out="all"), locked, ["a.png"])
    assert out["ok"] and SECRET not in json.dumps(out) and "story" not in out and promptrefs.get(out["story_ref"]).startswith(SECRET)
    b = out["beats"][0]
    assert {"title", "line", "prompt_ref", "motion_ref", "camera_ref"} <= set(b) and not {"prompt", "motion", "camera"} & set(b)
    back = [dict(b)]; promptrefs.resolve_beats(back, ("prompt", "motion", "camera"))
    assert back[0]["camera"] == f"{SECRET} camera"
    out = ns["_fable_write"](_req_obj(out="all"), unlocked, ["a.png"])
    assert SECRET in out["story"] and SECRET in out["beats"][0]["prompt"] and "line" in out["beats"][0]
    # fable make (out=all) uses the same holder
    assert "_fable_out(dict(story=story, beats=beats), request)" in _seg("_fable_make")


def test_lib_meld_preview_gives_a_ref(hide):
    locked, unlocked = hide
    ns = _lib_ns(_items)
    out = ns["_meld_preview"](_req_obj(), locked, ["a.png", "b.png"], None)
    assert out["ok"] and SECRET not in json.dumps(out) and SECRET in promptrefs.get(out["instruction_ref"])
    out = ns["_meld_preview"](_req_obj(), unlocked, ["a.png", "b.png"], None)
    assert SECRET in out["instruction"] and "instruction_ref" not in out
    assert "LibMeldReq" in _CLASSES and "instruction_ref" in _fields("LibMakeReq")   # meld renders from the ref (resolved in _tracked)


def test_lib_done_drops_instruction_when_hiding(hide):
    locked, unlocked = hide
    ns = _lib_ns(_items)
    out = ns["_lib_done"](_req_obj(), locked, ["o.png"], instruction=f"mzqv, {SECRET}", note="n")
    assert out == {"ok": True, "files": ["o.png"], "note": "n"}
    out = ns["_lib_done"](_req_obj(), unlocked, ["o.png"], instruction=f"mzqv, {SECRET}")
    assert out["instruction"] == f"mzqv, {SECRET}"
    for name in ("lib_fester", "_meld_render", "lib_frank"): assert "instruction=ins" in _seg(name)


def test_lib_recursify_hides_written_changes(hide):
    locked, unlocked = hide
    ns = _lib_ns(_items, _lib_one=lambda r, request: "a.png", _lib_n=lambda r, d: 2,
                 _lib_render=lambda refs, prompt, n, seed, job, **k: ["o.png"])
    out = ns["lib_recursify"](_req_obj(), locked)
    assert out["ok"] and SECRET not in json.dumps(out) and out["changes"] == ["", ""] and len(out["files"]) == 2
    out = ns["lib_recursify"](_req_obj(), unlocked)
    assert all(SECRET in c for c in out["changes"])
    out = ns["lib_recursify"](_req_obj(change="smile wider"), locked)   # the user's own words stay theirs
    assert out["changes"] == ["smile wider", "smile wider"]


def test_lib_order_hides_written_reasons(hide):
    locked, unlocked = hide
    def items(sys_prompt, user, temp, n, images=None, keys=()):
        return [{"prompt": "2", "changed": f"{SECRET} a"}, {"prompt": "1", "changed": f"{SECRET} b"}], False
    import re as _re
    ns = _exec("lib_order", privacy=privacy, re=_re, _ORDER_MAX=24, _JOIN_VID=(".mp4",), _JOIN_IMG=(".png",), _err=lambda e: {"ok": False},
               _visible_files=lambda *a, **k: [], _clip_frame_url=lambda p: None, _writer_items=items, OUT_DIR="/nonexistent",
               os=os, _FileErr=ValueError, _wp=types.SimpleNamespace(system=lambda *a, **k: "SYS"))
    body = types.SimpleNamespace(items=[types.SimpleNamespace(file=None, note="first", prompt=""), types.SimpleNamespace(file=None, note="second", prompt="")])
    out = ns["lib_order"](body, locked)
    assert out["order"] == [1, 0] and out["why"] == ["", ""] and SECRET not in json.dumps(out)
    out = ns["lib_order"](body, unlocked)
    assert out["why"] == [f"{SECRET} a", f"{SECRET} b"]


def test_other_lib_routes_return_no_written_text():
    # join labels its result with file names; stir returns part -> picture-number assignments: neither carries writer text
    assert "_writer_items" not in _seg("lib_join") and "_writer_items" not in _seg("lib_stir")
    assert "instruction=" not in _seg("lib_stir")


# ==== Task 8: page helpers (compose, library refs, rules check, more ref fields) =====================================
def test_compose_joins_text_and_refs(store):
    a, b = promptrefs.put("a written prompt"), promptrefs.put("a written style")
    assert promptrefs.compose(["mzqv", {"ref": a}], " ") == "mzqv a written prompt"
    assert promptrefs.compose([{"ref": a}, "", "  ", {"ref": b}], ", ") == "a written prompt, a written style"
    assert promptrefs.compose(["Keep it. ", {"ref": a}, " The end."]) == "Keep it. a written prompt The end."
    with pytest.raises(KeyError): promptrefs.compose([{"ref": "pr_nope"}])
    with pytest.raises(ValueError): promptrefs.compose(["x"] * 41)


def test_compose_endpoint(store):
    ns = _exec("prompt_ref_compose", privacy=types.SimpleNamespace())
    a = promptrefs.put(SECRET)
    out = ns["prompt_ref_compose"](types.SimpleNamespace(parts=["mzqv,", {"ref": a}], sep=" "))
    assert out["ok"] and set(out) == {"ok", "prompt_ref"} and promptrefs.get(out["prompt_ref"]) == f"mzqv, {SECRET}"
    bad = ns["prompt_ref_compose"](types.SimpleNamespace(parts=[{"ref": "pr_gone"}], sep=""))
    assert isinstance(bad, JSONResponse) and bad.status_code == 410
    empty = ns["prompt_ref_compose"](types.SimpleNamespace(parts=["", " "], sep=""))
    assert isinstance(empty, JSONResponse) and empty.status_code == 422


def test_library_prompt_ref_endpoint(store):
    items = [{"file": "img_a.png", "prompt": f"{SECRET} a", "kind": "image"}, {"file": "img_hid.png", "prompt": f"{SECRET} h", "kind": "image"},
             {"file": "img_none.png", "prompt": "", "kind": "image"}]
    st = types.SimpleNamespace(unlocked=lambda req: set(), is_hidden=lambda fn, un: fn == "img_hid.png")
    ns = _exec("library_prompt_ref", stacks=st, _lib_items=lambda: [dict(e) for e in items], os=os)
    out = ns["library_prompt_ref"](types.SimpleNamespace(file="img_a.png", files=[]), None)
    assert out["ok"] and SECRET not in json.dumps(out) and promptrefs.get(out["prompt_ref"]) == f"{SECRET} a"
    for f in ("img_hid.png", "img_none.png", "nope.png", "../img_a.png/../img_hid.png"):   # stack-hidden, no prompt, unknown
        out = ns["library_prompt_ref"](types.SimpleNamespace(file=f, files=[]), None)
        assert not out["ok"] and SECRET not in json.dumps(out), f
    out = ns["library_prompt_ref"](types.SimpleNamespace(file=None, files=["img_a.png", "img_hid.png", "img_none.png"]), None)
    assert out["ok"] and list(out["prompt_refs"]) == ["img_a.png"] and SECRET not in json.dumps(out)


def test_check_takes_prompt_ref(store):
    ns = _exec("check", privacy=types.SimpleNamespace(hiding=lambda req: False))
    a = promptrefs.put("mzqv, a man standing")
    assert ns["check"]({"prompt_ref": a, "required": ["mzqv"], "banned": ["woman"]})["ok"]
    assert ns["check"]({"prompt_ref": a, "required": ["beach"]})["issues"] == ["missing:beach"]
    assert ns["check"]({"prompt": "plain", "required": ["plain"]})["ok"]
    bad = ns["check"]({"prompt_ref": "pr_gone"})
    assert isinstance(bad, JSONResponse) and bad.status_code == 410


def test_more_boxes_take_refs(store):
    assert {"describe_ref", "style_ref", "avoid_ref"} <= _fields("EvolveSeedReq")
    assert {"describe_ref", "style_ref"} <= _fields("EvolveNextReq")
    assert {"idea_ref", "change_ref"} <= _fields("LibMakeReq")
    class R(BaseModel):
        describe: str = ""
        describe_ref: str | None = None
        style: str = ""
        style_ref: str | None = None
        change: str = ""
        change_ref: str | None = None
    a = promptrefs.put("rewritten idea")
    ns = _exec("_resolve_req", promptrefs=promptrefs)
    r = R(describe="my words", describe_ref=a, style="mine")
    ns["_resolve_req"](r, "evolve")
    assert r.describe == "rewritten idea" and r.style == "mine" and r.describe_ref is None


def test_lib_recursify_hides_a_rewritten_change(hide):
    """A change box holding a rewrite (change_ref) is model-fed text: Recursify must not echo it back while hiding."""
    locked, unlocked = hide
    ns = _lib_ns(_items, _lib_one=lambda r, request: "a.png", _lib_n=lambda r, d: 2,
                 _lib_render=lambda refs, prompt, n, seed, job, **k: ["o.png"])
    r = _req_obj(change=f"{SECRET} rewritten"); r._resolved = {"change"}
    out = ns["lib_recursify"](r, locked)
    assert out["ok"] and SECRET not in json.dumps(out) and len(out["files"]) == 2
    assert "_resolved: set = PrivateAttr(" in ast.get_source_segment(_SRC, _CLASSES["LibMakeReq"])


def test_check_is_no_word_oracle_while_hiding(hide):
    """Fix round 1: a locked browser must not recover held words by probing /api/check with a ref (rules live only in the
    browser, so the reply is just {ok, passed}: no issue list naming the probe words)."""
    locked, unlocked = hide
    ns = _exec("check", privacy=privacy)
    a = promptrefs.put(f"mzqv, {SECRET} beach")
    probes = ["beach", "zebra", "SECRET", "WRITTEN", "forest"]
    out = ns["check"]({"prompt_ref": a, "required": probes, "banned": probes}, locked)
    body = json.dumps(out)
    assert set(out) == {"ok", "passed"} and out["passed"] is False and not any(w in body for w in probes)
    out = ns["check"]({"prompt_ref": a, "required": ["beach"]}, unlocked)   # unlocked: the issues as before
    assert out["issues"] == [] and out["ok"]
    out = ns["check"]({"prompt": "typed words", "required": ["beach"]}, locked)   # the user's own text: unchanged
    assert out["issues"] == ["missing:beach"]


# ---- Task 9: the film writer reads a rewritten idea / style; a swapped lock keeps its must-show ----
def test_direct_takes_idea_and_style_refs(store):
    assert {"idea_ref", "style_ref"} <= _fields("DirectReq")
    ns = _exec("_resolve_req")

    class Req(BaseModel):
        idea: str = ""
        idea_ref: str | None = None
        style: str = ""
        style_ref: str | None = None
        draft: list = []
    i, s, b = promptrefs.put("REWRITTEN IDEA"), promptrefs.put("REWRITTEN STYLE"), promptrefs.put("WRITTEN SCENE")
    r = Req(idea="my words", idea_ref=i, style_ref=s, draft=[{"title": "t", "prompt_ref": b, "prompt": ""}])
    ns["_resolve_req"](r, "direct")
    assert (r.idea, r.style, r.draft[0]["prompt"]) == ("REWRITTEN IDEA", "REWRITTEN STYLE", "WRITTEN SCENE")


def test_film_run_swapped_lock_keeps_must_show():
    seg = _seg("film_run")
    assert "keep_must_show(lk, flag_run" in seg, "a swapped lock record from a locked page has blank must_show: take it from the lock run"


def test_promptrefs_read_only_when_unlocked(store):
    assert "/api/promptrefs/read" in _SRC
    hid = types.SimpleNamespace(on=True)
    ns = _exec("promptrefs_read", privacy=types.SimpleNamespace(hiding=lambda req: hid.on))
    rid = promptrefs.put("WRITTEN SCENE")
    req = types.SimpleNamespace(refs=[rid, "pr_0000000000000000", 7])
    out = ns["promptrefs_read"](req, request=object())
    assert isinstance(out, JSONResponse) and out.status_code == 403 and b"WRITTEN" not in out.body
    hid.on = False   # unlocked, or the switch is off
    out = ns["promptrefs_read"](req, request=object())
    assert out == {"ok": True, "texts": {rid: "WRITTEN SCENE"}}   # unknown refs (and non-strings) are left out


# ---- final review fixes (omt-show, preshowF) ----
def test_evolve_next_hides_written_notes(hide):
    locked, unlocked = hide
    items = lambda *a, **k: ([{"prompt": f"{SECRET} p", "changed": f"{SECRET} lighting"}], False)
    class NoRefs:
        pass
    ns = _exec("evolve_next", privacy=privacy, _refs_refused=lambda *a: None, _wp=types.SimpleNamespace(system=lambda *a, **k: "SYS"),
               _writer_items=items, urllib=__import__("urllib"), _err=lambda e: {"ok": False})
    r = types.SimpleNamespace(n=1, liked=["a nice prompt"], disliked=[], liked_images=[], disliked_images=[], probe=False, style="", describe="d",
                              guidance=None)
    out = ns["evolve_next"](r, locked)
    assert out["ok"] and out["changed"] == [""] and SECRET not in json.dumps(out)
    out = ns["evolve_next"](r, unlocked)
    assert out["changed"] == [f"{SECRET} lighting"]


def _strip_ns(setting, calls, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", types.SimpleNamespace(get_ffmpeg_exe=lambda: "ff"))
    ev = []
    return _exec("_strip_mp4", _wp=types.SimpleNamespace(setting=lambda k: setting), os=os, OUT_DIR="/o",
                 _mu=types.SimpleNamespace(strip_meta=lambda p, ff: calls.append(p) or True),
                 _event=lambda *a, **k: ev.append(a)), ev


def test_strip_mp4_runs_whatever_the_switch(monkeypatch):
    for setting in (True, False):
        calls = []
        ns, ev = _strip_ns(setting, calls, monkeypatch)
        assert ns["_strip_mp4"]("clip.mp4") is True and calls == [os.path.join("/o", "clip.mp4")] and not ev


def test_out_trash_refused_while_hiding(hide, tmp_path):
    locked, unlocked = hide
    root = tmp_path / "outroot"; (root / "trash").mkdir(parents=True)
    (root / "trash" / "t.png").write_bytes(b"x"); (root / "a.png").write_bytes(b"x")
    from backend import stacks
    ns = _exec("out_file", os=os, _OUT_REAL=os.path.realpath(str(root)), _OUT_PRIVATE=set(), privacy=privacy, stacks=stacks,
               FileResponse=lambda p: ("FILE", os.path.basename(p)))
    f = ns["out_file"]
    assert f("trash/t.png", locked).status_code == 404
    assert f("a.png", locked) == ("FILE", "a.png")
    assert f("trash/t.png", unlocked) == ("FILE", "t.png")
    _wp.set_settings(hide_prompts=False)
    assert f("trash/t.png", locked) == ("FILE", "t.png")
