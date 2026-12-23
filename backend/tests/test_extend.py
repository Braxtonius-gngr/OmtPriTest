"""Extend a picture (outpainting): sizes, the canvas, the blend, the words sent, and the route with a stand-in model."""
import ast, base64, contextlib, io, json, os, random, shutil, subprocess, sys, threading, time, types
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from backend import extend as ext, jobsent, models, writerprompts

ROOT = Path(__file__).resolve().parents[2]
JS = (ROOT / "frontend" / "extend.js").read_text(encoding="utf-8")
CASES = [(896, 1152, 64.29, 64.29, 0, 0), (1024, 1024, 0, 77.78, 0, 0), (1344, 768, 0, 0, 105.9, 105.9), (512, 512, 25, 25, 25, 25),
         (1536, 1536, 100, 0, 0, 50), (777, 1013, 0.5, 0, 0, 0), (333, 1500, 10, 33.3, 0, 7), (4000, 3000, 0, 0, 20, 0), (1000, 1000, 50, 50, 50, 50)]


@pytest.mark.parametrize("c", CASES)
def test_plan_fits_and_keeps_the_shape(c):
    w, h, l, r, t, b = c; p = ext.plan(*c)
    assert p["x"] >= 0 and p["y"] >= 0 and p["x"] + p["pw"] <= p["width"] and p["y"] + p["ph"] <= p["height"]
    assert abs(p["pw"] / p["ph"] - w / h) < 0.01, "the photo is never squashed"
    if l + r > 0: assert p["width"] % 32 == 0 and p["width"] - p["pw"] >= 16
    else: assert p["width"] == p["pw"] and p["x"] == 0
    if t + b > 0: assert p["height"] % 32 == 0
    else: assert p["height"] == p["ph"]
    if l == 0: assert p["x"] == 0
    if r == 0 and l > 0: assert p["x"] + p["pw"] == p["width"], "nothing is added on a side that was left at 0"
    assert 0.9 * ext.MIN_AREA < p["width"] * p["height"] < 1.06 * ext.MAX_AREA
    gw, gh = ext.gen_size(p); assert gw % 32 == 0 and gh % 32 == 0 and abs(gw / gh - p["width"] / p["height"]) < 0.06


def test_a_usual_portrait_to_widescreen_is_not_resized():
    p = ext.plan(896, 1152, 64.29, 64.29, 0, 0)
    assert (p["width"], p["height"], p["pw"], p["ph"]) == (2048, 1152, 896, 1152) and p["scale"] == 1.0


@pytest.mark.parametrize("bad", [(0, 0, 0, 0), (-5, 0, 0, 0), (500, 0, 0, 0), (float("inf"), 0, 0, 0), (float("nan"), 0, 0, 0), (200, 200, 200, 200)])
def test_plan_refuses(bad):
    with pytest.raises(ValueError): ext.plan(1000, 1000, *bad)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_page_shows_the_size_the_server_makes():
    bad = [(1000, 1000, 0, 0, 0, 0), (1000, 1000, 200, 200, 200, 200)]
    code = ("global.window=global;" + JS + ";const C=" + json.dumps(CASES + bad) +
            ";console.log(JSON.stringify([C.map(c=>OMTExtend.plan(c[0],c[1],c.slice(2))),OMTExtend.INSTR,"
            "OMTExtend.sides(896,1152,16/9,.5),OMTExtend.sides(1344,768,9/16,0),OMTExtend.sides(1000,1000,1,.5),OMTExtend.sides(896,1152,16/9,1)]))")
    got, instr, a, b, c, d = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    assert instr == ext.INSTRUCTION
    for case, g in zip(CASES, got):
        p = ext.plan(*case)
        assert {k: g[k] for k in ("width", "height", "x", "y", "pw", "ph")} == {k: p[k] for k in ("width", "height", "x", "y", "pw", "ph")}, case
    assert all(g.get("error") for g in got[len(CASES):])
    assert a == [64.29, 64.29, 0, 0] and b[2] == 0 and b[3] > 200 and c == [0, 0, 0, 0] and d == [128.57, 0, 0, 0]


def test_canvas_is_flat_gray_with_a_sharp_edge():
    im = Image.new("RGB", (896, 1152), (200, 10, 10)); p = ext.plan(896, 1152, 64.29, 64.29, 0, 0)
    ph, c = ext.canvas(im, p); a = np.asarray(c)
    assert c.size == (2048, 1152) and (a[:, :p["x"]] == 128).all() and (a[:, p["x"] + p["pw"]:] == 128).all()
    assert (a[:, p["x"]:p["x"] + p["pw"]] == [200, 10, 10]).all()


def test_the_original_comes_back_pixel_for_pixel():
    rng = np.random.default_rng(1); im = Image.fromarray(rng.integers(0, 255, (1152, 896, 3), dtype=np.uint8))
    p = ext.plan(896, 1152, 64.29, 0, 0, 0); ph, _ = ext.canvas(im, p)
    out = ext.finish(Image.new("RGB", ext.gen_size(p), (0, 255, 0)), ph, p); a = np.asarray(out)
    assert out.size == (p["width"], p["height"])
    x = p["x"]; assert (a[:, x + 16:x + 896] == np.asarray(im)[:, 16:]).all(), "untouched beyond the 16 px blend, up to the picture's free edges"
    assert (a[:, :x] == [0, 255, 0]).all()


def test_only_the_instruction_and_the_users_words_are_sent():
    assert ext.prompt("  ") == ext.INSTRUCTION
    assert ext.prompt("a beach at dusk") == ext.INSTRUCTION + " Scene: a beach at dusk"


def test_the_add_on_is_not_offered_as_a_picture_model():
    assert ext.SPEC["id"] not in {m["id"] for m in models.MODELS}
    assert [l["adapter"] for l in ext.SPEC["loras"]] == ["distill", "outpaint"] and len(ext.SIGMAS) == 6


# ---- the route itself, with a stand-in for the model -----------------------------------------------------------------
class Sched:
    def __init__(self): self.config = {"shift": 3.0}
    @classmethod
    def from_config(cls, config, **kw): s = cls(); s.config = {**config, **kw}; return s


class Pipe:
    def __init__(self): self.scheduler = Sched(); self.calls = []
    def __call__(self, prompt=None, image=None, sigmas=None, num_inference_steps=50, true_cfg_scale=1.0, output_resolution=1024, generator=None):
        self.calls.append(dict(prompt=prompt, image=image, sigmas=sigmas, steps=num_inference_steps, res=output_resolution))
        return types.SimpleNamespace(images=[Image.new("RGB", (image[0].width // 32 * 32, image[0].height // 32 * 32), (0, 0, 255))])


class OldPipe(Pipe):
    def __call__(self, prompt=None, image=None, generator=None): raise AssertionError("must not run")


@pytest.fixture
def route(tmp_path, monkeypatch):
    import inspect
    from typing import Optional  # noqa: F401
    from pydantic import BaseModel
    from fastapi import Request
    from fastapi.responses import JSONResponse
    monkeypatch.setitem(sys.modules, "diffusers", types.SimpleNamespace(FlowMatchEulerDiscreteScheduler=Sched))
    gen = types.SimpleNamespace(manual_seed=lambda s: ("gen", s)); sent = {}
    def _b64(im): b = io.BytesIO(); im.save(b, "PNG"); return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()
    ns = dict(BaseModel=BaseModel, Request=Request, JSONResponse=JSONResponse, os=os, time=time, json=json, _random=random, _ext=ext, _jsent=jobsent, _wp=writerprompts,
              torch=types.SimpleNamespace(Generator=lambda device=None: gen), _gpu=threading.Lock(), _prog={}, OUT_DIR=str(tmp_path), _b64=_b64,
              _begin=lambda j, n: None, _device=lambda d: d, _dtype=lambda d: d, _refs_refused=lambda *a: None, _stack_refused=lambda *a: None, _to_stack=lambda *a: None,
              _ref_bytes=lambda s: base64.b64decode(s.split(",")[-1]), _job_sent=lambda j, s: sent.update(s), _Watch=lambda *a: contextlib.nullcontext(),
              _accepted=lambda pipe, c: {k: v for k, v in c.items() if k in inspect.signature(pipe.__call__).parameters},
              _err=lambda e: JSONResponse({"ok": False, "error": str(e)}, status_code=500), pipe=Pipe())
    ns["_load"] = lambda *a, **k: ns["pipe"]
    tree = ast.parse((ROOT / "backend" / "app.py").read_text(encoding="utf-8"))
    for n in tree.body:
        if getattr(n, "name", "") in ("ExtendReq", "extend"):
            if isinstance(n, ast.FunctionDef): n.decorator_list = []
            exec(compile(ast.Module([n], []), "app", "exec"), ns)
    pic = _b64(Image.new("RGB", (896, 1152), (200, 10, 10)))
    def go(**k):
        r = ns["extend"](ns["ExtendReq"](image=k.pop("image", pic), **{"left": 64.29, "right": 64.29, "seed": 7, **k}))
        return r if isinstance(r, dict) else json.loads(r.body)
    return types.SimpleNamespace(go=go, ns=ns, sent=sent, out=tmp_path)


def test_route_makes_and_saves_the_picture(route):
    r = route.go(prompt="a beach"); c = route.ns["pipe"].calls[0]
    assert r["ok"] and (r["width"], r["height"]) == (2048, 1152) and r["seed"] == 7
    a = np.asarray(Image.open(route.out / r["file"]))
    assert tuple(a[600, 1024]) == (200, 10, 10) and tuple(a[600, 50]) == (0, 0, 255)
    assert c["prompt"] == ext.INSTRUCTION + " Scene: a beach" and c["sigmas"] == ext.SIGMAS and c["steps"] == 6 and c["res"] == 1536
    assert route.sent["prompt"] == c["prompt"] and route.sent["size"] == "2048x1152"
    cfg = route.ns["pipe"].scheduler.config
    assert cfg["use_dynamic_shifting"] is True and cfg["shift"] == 1.0 and cfg["shift_terminal"] is None
    assert not route.ns["_gpu"].locked()


def test_route_sends_an_edited_prompt_as_written(route):
    route.go(prompt="only these words", exact=True); assert route.ns["pipe"].calls[0]["prompt"] == "only these words"


def test_route_refusals_never_reach_the_model(route):
    assert "nothing to add" in route.go(left=0, right=0)["error"]
    assert "can't be read" in route.go(image="data:image/png;base64,AAAA")["error"]
    assert "underage" in route.go(prompt="a 12 year old boy")["error"]
    assert not route.ns["pipe"].calls and not route.ns["_gpu"].locked()


def test_route_says_so_when_the_library_is_too_old(route):
    route.ns["pipe"] = OldPipe(); r = route.go()
    assert not r["ok"] and "too old" in r["error"] and not route.ns["_gpu"].locked()


def test_page_wiring():
    fe = lambda n: (ROOT / "frontend" / n).read_text(encoding="utf-8")
    html = fe("index.html"); assert html.index("extend.js") < html.index("/static/app.js") and "extend.css" in html
    app = fe("app.js"); assert 'OMTExtend.mount($("#ex_card"))' in app and 'snd.to==="extend"' in app
    assert '["extend",' in fe("library.js") and 'to:"extend"' in fe("library.js")
    assert "OMTShow.open({mode:'mini'" in JS and JS.count("OMTShow.settle(") == JS.count("safeShow(()=>OMTShow.settle(")
