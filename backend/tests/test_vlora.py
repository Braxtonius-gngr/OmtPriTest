"""mzqv video LoRA on DaSiWa Wan 2.2 (vlora): the loader sits on the low-noise model only, plain DaSiWa has none,
and the job's sent record names the model, the LoRA file and its strength. Stubbed: no GPU, no ComfyUI, temp dirs only."""
import os

import pytest

from backend import comfy_h3, jobsent, models

DASIWA = {"graph": "wan22", "high": "HIGH.safetensors", "low": "LOW.safetensors", "shift": 8.0}


def _loras_dir(tmp_path, names=("mzqv_wan22_t2v_low_v1-step00000250.safetensors",
                                "mzqv_wan22_t2v_low_v1-step00000500.safetensors")):
    d = tmp_path / "loras" / "mzqv_wan"; d.mkdir(parents=True)
    for n in names: (d / n).write_bytes(b"x")
    return str(tmp_path / "loras")


def _spec():
    return {"id": "wan22-dasiwa-mzqv", "comfy": dict(DASIWA), "video_lora": {"strength": 0.8}}


def _model_chain(g, sampler_model_ref):
    """Walk back from a sampler's model input to the UNETLoader: the class types on the way, and the unet name."""
    chain, ref = [], sampler_model_ref
    while True:
        n = g[ref[0]]; chain.append(n["class_type"])
        if n["class_type"] == "UNETLoader": return chain, n["inputs"]["unet_name"]
        ref = n["inputs"]["model"]


def _samplers(g):
    ks = [n for n in g.values() if n["class_type"] == "KSamplerAdvanced"]
    hi = next(n for n in ks if n["inputs"]["start_at_step"] == 0)
    lo = next(n for n in ks if n["inputs"]["start_at_step"] != 0)
    return hi, lo


def test_lora_model_puts_loader_on_low_noise_only(tmp_path):
    root = _loras_dir(tmp_path)
    vl = models.resolve_video_lora(_spec(), None, None, root=root)
    assert vl == {"file": "mzqv_wan/mzqv_wan22_t2v_low_v1-step00000500.safetensors", "strength": 0.8}   # newest save until the final exists
    g = comfy_h3.build(dict(DASIWA, low_lora=vl), "start.png", "p", 832, 480, 49, 16, 7, steps=24, cfg=3.5)
    loaders = [n for n in g.values() if n["class_type"] == "LoraLoaderModelOnly"]
    assert len(loaders) == 1
    assert loaders[0]["inputs"]["lora_name"] == vl["file"] and loaders[0]["inputs"]["strength_model"] == 0.8
    hi, lo = _samplers(g)
    lo_chain, lo_unet = _model_chain(g, lo["inputs"]["model"])
    hi_chain, hi_unet = _model_chain(g, hi["inputs"]["model"])
    assert lo_unet == "LOW.safetensors" and lo_chain == ["ModelSamplingSD3", "LoraLoaderModelOnly", "UNETLoader"]
    assert hi_unet == "HIGH.safetensors" and "LoraLoaderModelOnly" not in hi_chain


def test_per_render_strength_and_save(tmp_path):
    root = _loras_dir(tmp_path)
    vl = models.resolve_video_lora(_spec(), 1.0, "mzqv_wan/mzqv_wan22_t2v_low_v1-step00000250.safetensors", root=root)
    g = comfy_h3.build(dict(DASIWA, low_lora=vl), "start.png", "p", 832, 480, 49, 16, 7)
    (ld,) = [n for n in g.values() if n["class_type"] == "LoraLoaderModelOnly"]
    assert ld["inputs"] == {"model": ld["inputs"]["model"], "lora_name": "mzqv_wan/mzqv_wan22_t2v_low_v1-step00000250.safetensors", "strength_model": 1.0}
    with pytest.raises(ValueError):
        models.resolve_video_lora(_spec(), None, "../../etc/passwd", root=root)   # only saves ComfyUI lists
    with pytest.raises(ValueError):
        models.resolve_video_lora(_spec(), 3.0, None, root=root)
    with pytest.raises(ValueError):   # no save at all yet
        models.resolve_video_lora(_spec(), None, None, root=str(tmp_path / "empty"))


def test_final_file_is_the_default_once_it_exists(tmp_path):
    root = _loras_dir(tmp_path, ("mzqv_wan22_t2v_low_v1-step00002500.safetensors", "mzqv_wan22_t2v_low_v1.safetensors"))
    assert models.video_lora_default(root) == models.VLORA_FINAL
    assert models.video_lora_saves(root)[-1] == models.VLORA_FINAL   # step saves first, final last


def test_strength_zero_adds_no_loader_and_says_so(tmp_path):
    vl = models.resolve_video_lora(_spec(), 0, None, root=_loras_dir(tmp_path))
    cm = dict(DASIWA, low_lora=vl)
    g = comfy_h3.build(cm, "start.png", "p", 832, 480, 49, 16, 7)
    assert not any(n["class_type"] == "LoraLoaderModelOnly" for n in g.values())
    ss = comfy_h3.sent_settings(cm, "", 24, 3.5)
    assert ss["video_lora"]["strength"] == 0 and ss["video_lora"]["loaded"] is False and not ss["loras"]
    assert any("strength 0: not loaded" in x for x in ss["notes"])


def test_plain_dasiwa_has_no_lora():
    plain = next((m for m in models.MODELS if m["id"] == "wan22-dasiwa"), {"id": "wan22-dasiwa", "comfy": dict(DASIWA)})
    assert "video_lora" not in plain and models.resolve_video_lora(plain, 1.0, "anything") is None
    g = comfy_h3.build(plain["comfy"], "start.png", "p", 832, 480, 49, 16, 7)
    assert not any(n["class_type"].startswith("Lora") for n in g.values())
    ss = comfy_h3.sent_settings(plain["comfy"], "", 24, 3.5)
    assert "video_lora" not in ss and "loras" not in ss


def test_entry_sits_beside_dasiwa_and_routes_unchanged():
    ids = [m["id"] for m in models.MODELS]
    if "wan22-dasiwa" not in ids: pytest.skip("DaSiWa files not on this box")
    m = models.MODEL_BY_ID["wan22-dasiwa-mzqv"] if hasattr(models, "MODEL_BY_ID") else next(x for x in models.MODELS if x["id"] == "wan22-dasiwa-mzqv")
    d = next(x for x in models.MODELS if x["id"] == "wan22-dasiwa")
    assert "0.8" in m["label"] and m["video_lora"]["strength"] == 0.8 and m["comfy"]["low"] == d["comfy"]["low"]
    assert "file" not in m["video_lora"]   # the save is resolved per render, never fixed in the entry
    assert "low_lora" not in d["comfy"] and "video_lora" not in d   # the old entry is unchanged
    assert all(r["video"]["model"] != "wan22-dasiwa-mzqv" for r in models.ROUTES.values())
    assert models.CLIP_MAX["wan22-dasiwa-mzqv"] == models.CLIP_MAX["wan22-dasiwa"]
    assert models.FRAME_RULE["wan22-dasiwa-mzqv"] == models.FRAME_RULE["wan22-dasiwa"]


def test_sent_record_names_model_file_and_strength(tmp_path):
    vl = models.resolve_video_lora(_spec(), 0.8, None, root=_loras_dir(tmp_path))
    ss = comfy_h3.sent_settings(dict(DASIWA, low_lora=vl), "", 24, 3.5)
    job = {"id": "vid-1", "seed": 7}
    # the same fields app._video_comfyui hands to _job_sent
    jobsent.record(job, dict(model="wan22-dasiwa-mzqv", prompt="p", negative=ss["negative"], seed=7, steps=ss["steps"],
                             guidance=ss["guidance"], size="832x480", frames=49, fps=16, switches=ss["switches"],
                             notes=ss["notes"], loras=ss.get("loras"), video_lora=ss.get("video_lora")))
    s = job["sent"]
    assert s["model"] == "wan22-dasiwa-mzqv"
    assert s["video_lora"] == {"file": vl["file"], "strength": 0.8, "on": "low-noise model only", "loaded": True}
    assert s["loras"] == [vl["file"] + " 0.8 (low-noise model only)"]   # shown as "LoRAs" in "what was sent"


def test_app_wires_the_video_lora_into_the_sent_record():
    """app.py is too heavy to import here (torch, the GPU): check the wiring in its source instead."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "app.py"), encoding="utf-8").read()
    assert "lora_strength:float|None=None" in src and "lora_file:str|None=None" in src
    assert "resolve_video_lora(spec, r.lora_strength, r.lora_file)" in src
    assert 'loras=_ss.get("loras"), video_lora=_ss.get("video_lora")' in src
    assert 'lora_strength=vd.get("lora_strength"), lora_file=vd.get("lora_file")' in src   # film runs pass it through


def test_refused_lora_request_still_leaves_a_sent_record():
    src = open(os.path.join(os.path.dirname(__file__), "..", "app.py"), encoding="utf-8").read()
    i = src.index("try: _vl = resolve_video_lora(")
    block = src[i:i + 900]
    assert "except ValueError as e:" in block and "_job_sent(r.job" in block and "video LoRA refused" in block
    assert 'file=r.lora_file or "(default save)"' in block and "raise" in block


def test_every_video_model_picker_has_the_lora_row():
    fe = os.path.join(os.path.dirname(__file__), "..", "..", "frontend")
    app = open(os.path.join(fe, "app.js"), encoding="utf-8").read()
    f2 = open(os.path.join(fe, "film2.html"), encoding="utf-8").read()
    assert "${vloraRow(p)}" in app and '${vloraRow("fm",F.vls)}' in app and "vls:val(\"#fm_vls\")" in app
    assert 'id="vlStrength"' in f2 and 'id="vlFile"' in f2 and "...vloraFields(v.m)" in f2 and "'default: '" in f2
