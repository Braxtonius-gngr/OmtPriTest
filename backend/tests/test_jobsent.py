from backend import jobsent, comfy_h3


def test_record_keeps_used_seed_and_asked_seed():
    j = {"id": "ima-1", "seed": 101, "steps": 35}
    jobsent.record(j, {"prompt": "mzqv, a man", "seed": 102, "steps": 35, "negative": " ", "switches": []})
    assert j["seed"] == 102 and j["seed_asked"] == 101
    assert j["sent"]["prompt"] == "mzqv, a man" and j["sent"]["negative"] == " "
    assert "switches" not in j["sent"]          # empty lists are left out


def test_record_same_seed_has_no_asked_and_caps_prompt():
    j = {"id": "ima-2", "seed": 7}
    jobsent.record(j, {"prompt": "x" * 9000, "seed": 7, "frames": 81})
    assert "seed_asked" not in j and j["seed"] == 7 and j["frames"] == 81
    assert len(j["sent"]["prompt"]) == jobsent.PROMPT_CAP


def test_dropped_lists_fields_the_pipeline_ignored():
    assert jobsent.dropped({"prompt": 1, "negative_prompt": 2, "generator": 3}, {"prompt": 1}) == ["negative_prompt"]
    # guidance reaches the model under either name: not reported as ignored when one of them is taken
    assert jobsent.dropped({"guidance_scale": 3, "true_cfg_scale": 3}, {"true_cfg_scale": 3}) == []
    assert jobsent.dropped({"guidance_scale": 3, "true_cfg_scale": 3}, {}) == ["guidance_scale", "true_cfg_scale"]


def test_comfy_sent_settings_per_graph(monkeypatch):
    w = comfy_h3.sent_settings({"graph": "wan22"}, "blurry", 24, 3.5)
    assert w["negative"] == "blurry" and w["steps"] == 24 and w["guidance"] == 3.5 and not w["switches"]
    monkeypatch.setattr(comfy_h3, "USE_DEFAULT_NEG", lambda: True)
    l = comfy_h3.sent_settings({"graph": "ltx25"}, "", 30, 5)
    assert l["negative"] == comfy_h3.LTX_NEG and l["switches"]
    monkeypatch.setattr(comfy_h3, "USE_DEFAULT_NEG", lambda: False)
    assert comfy_h3.sent_settings({"graph": "ltx25"}, "", 30, 5)["negative"] == ""
    h = comfy_h3.sent_settings({"graph": "h3", "steps": 8}, "blurry", 30, 5)
    assert h["negative"] is None and h["steps"] == 8 and any("not used" in n for n in h["notes"])


# ---- Task 5: end frames (a split beat's next anchor) ----
def test_end_image_note_when_unsupported(monkeypatch):
    monkeypatch.setattr(comfy_h3, "USE_DEFAULT_NEG", lambda: True)
    for g in ("ltx25", "h3ref"):
        n = comfy_h3.sent_settings({"graph": g}, "", 30, 5, end_frame=True)["notes"]
        assert "end frame not supported by this model: started from the anchor only" in n, g
        assert comfy_h3.END_FRAME_NOTE not in comfy_h3.sent_settings({"graph": g}, "", 30, 5)["notes"]
    assert comfy_h3.END_FRAME_NOTE not in comfy_h3.sent_settings({"graph": "h3", "steps": 8}, "", 30, 5, end_frame=True)["notes"]
    assert comfy_h3.supports_end({"graph": "h3"}) and comfy_h3.supports_end({"graph": "wan22"}) and not comfy_h3.supports_end({"graph": "ltx25"})


def test_build_wires_the_end_image_into_the_h3_graph_only():
    g = comfy_h3.build({"graph": "h3", "unet": "u"}, "start.png", "p", 1024, 576, 121, 24, 7, end_image="end.png")
    node = next(n for n in g.values() if n["class_type"] == "MiniMaxH3ImageToVideo")
    assert "first_frame" in node["inputs"] and "last_frame" in node["inputs"]
    assert any(n["class_type"] == "LoadImage" and n["inputs"]["image"] == "end.png" for n in g.values())
    w = comfy_h3.build({"graph": "h3ref", "unet": "u"}, "start.png", "p", 1024, 576, 81, 16, 7, end_image="end.png")
    assert not any(n["class_type"] == "LoadImage" and n["inputs"]["image"] == "end.png" for n in w.values())


# ---- Task 5 fix round 1: wan22 takes the end frame (WanFirstLastFrameToVideo) ----
def test_wan22_end_frame_uses_first_last_frame_node():
    cm = {"graph": "wan22", "high": "h", "low": "l"}
    g = comfy_h3.build(cm, "start.png", "p", 1024, 576, 81, 16, 7, end_image="end.png")
    flf = [n for n in g.values() if n["class_type"] == "WanFirstLastFrameToVideo"]
    assert len(flf) == 1 and not any(n["class_type"] == "WanImageToVideo" for n in g.values())
    inp = flf[0]["inputs"]
    assert {"positive", "negative", "vae", "width", "height", "length", "batch_size", "start_image", "end_image"} <= set(inp)
    loads = {k: n["inputs"]["image"] for k, n in g.items() if n["class_type"] == "LoadImage"}
    assert sorted(loads.values()) == ["end.png", "start.png"]
    scale_of = lambda ref: g[ref[0]]["inputs"]["image"][0]
    assert loads[scale_of(inp["end_image"])] == "end.png" and loads[scale_of(inp["start_image"])] == "start.png"
    plain = comfy_h3.build(cm, "start.png", "p", 1024, 576, 81, 16, 7)
    assert any(n["class_type"] == "WanImageToVideo" for n in plain.values())
    assert not any(n["class_type"] == "WanFirstLastFrameToVideo" for n in plain.values())
    assert comfy_h3.supports_end(cm)
    assert comfy_h3.END_FRAME_NOTE not in comfy_h3.sent_settings(cm, "", 24, 3.5, end_frame=True)["notes"]
