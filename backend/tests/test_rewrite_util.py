from backend import rewrite_util as ru

P = "mzqv, nude, standing"


def test_split_and_apply_prefix_roundtrip():
    assert ru.split_prefix(P, P + ", in a forest") == "in a forest"
    assert ru.split_prefix(P, "other text") == "other text"
    assert ru.apply_prefix(P, "in a misty pine forest at dawn") == P + ", in a misty pine forest at dawn"


def test_apply_prefix_drops_repeats():
    assert ru.apply_prefix(P, P + ", forest") == P + ", forest"
    assert ru.apply_prefix(P, "mzqv, forest") == P + ", forest"
    assert ru.apply_prefix(P, "") == P
    assert ru.apply_prefix(P, P + ". A man") == P + ", A man"
    assert ru.apply_prefix(None, " x ") == "x"


def test_camera_valid_and_fix():
    ok = "<qma> right side view low-angle shot close-up. The face is clearly visible."
    assert ru.camera_valid(ok)
    assert ru.camera_fix(ok) == ok
    assert not ru.camera_valid("pan down so he is head-on")
    fixed = ru.camera_fix("Camera at a low-angle shot from the left side view, close-up on the face")
    assert ru.camera_valid(fixed)
    assert fixed.startswith("<qma> left side view low-angle shot close-up.")
    assert ru.camera_valid(ru.camera_fix("something vague"))
    assert ru.camera_fix("something vague").startswith("<qma> front view eye-level shot medium shot.")


def test_camera_terms_match_frontend_lists():
    assert "front-right quarter view" in ru.QMA_AZ and len(ru.QMA_AZ) == 8
    assert set(ru.QMA_EL) == {"low-angle shot", "eye-level shot", "elevated shot", "high-angle shot"}


def test_build_prompt_parts():
    sys, user = ru.build_prompt("camera", "", "SAFE. ", keep_prefix=P, context="film idea", n=3)
    assert "SAFE." in sys and P in sys and '"items"' in sys and "<qma>" in sys
    assert "film idea" in user and "empty" in user
    sys1, user1 = ru.build_prompt("unknown", "hi", "SAFE. ")
    assert sys1.startswith(ru.GOALS["image"]) and user1.endswith("hi")
    for g in ("negative", "camera", "story", "style", "idea", "prefix", "nudge"):
        assert g in ru.GOALS


def test_keep_subject_line_for_every_goal_with_text():
    for g in ru.GOALS:
        sys, _ = ru.build_prompt(g, "man on a rooftop", "SAFE. ")
        assert "Keep the user's subject" in sys and "gender" in sys
    sys3, _ = ru.build_prompt("image", "man on a rooftop", "SAFE. ", n=3)
    assert "vary only the wording" in sys3 and "clearly different" not in sys3
    sys0, _ = ru.build_prompt("image", "", "SAFE. ", context="idea")
    assert "Keep the user's subject" not in sys0


def test_apply_prefix_partial_echo():
    assert ru.apply_prefix(P, "mzqv, nude, a man in a forest") == P + ", a man in a forest"
    assert ru.apply_prefix(P, "mzqv, nudes everywhere") == P + ", nudes everywhere"


def test_camera_fix_keeps_extra_sentences():
    out = ru.camera_fix("Low-angle shot from the left side view. The face is clearly visible. Centre the frame on the torso.")
    assert out == "<qma> left side view low-angle shot medium shot. The face is clearly visible. Centre the frame on the torso."


# ---- model families, budgets, reference labels (rewrite-quality upgrade) ----
LABELS = {
    "Qwen-Image 2.1 + mzqv v4 (caption-terms vocabulary, 3000 steps), 35-step": "qwen-image",
    "Qwen-Image 2.1 Uncensored Omni, 8-step (turbo)": "qwen-image",
    "Qwen-Image 2.1 + mzqv v4 + QMA camera angles (remix viewpoints)": "qwen-image",
    "Z-Image Turbo, 8-step": "qwen-image",
    "Qwen-Image-Edit-2511": "qwen-edit",
    "MiniMax H3 · 8-step (sound) · #1 open model": "h3",
    "HyperFlow H3 · 8-step (sound) · #2 open model": "h3",
    "10Eros Max (MiniMax H3, NSFW) · 8-step (sound)": "h3",
    "Sulphur 3 (MiniMax H3, NSFW) · 8-step (sound)": "h3",
    "Pika H3 Flex · cast references (sound)": "pika",
    "Pika H3 Flex · start/end frame (sound) · #3 open model": "pika",
    "LTX-2.5 uncensored · 2-stage (sound, longer clips)": "ltx",
    "Wan 2.2 Rapid AllInOne v10 (4-step)": "wan",
    "FramePack F1 (HunyuanVideo I2V, drift-free long)": "framepack",
}


def test_model_family_every_label():
    for label, fam in LABELS.items():
        assert ru.model_family(label) == fam, label
        assert fam in ru.FAMILIES
    assert ru.model_family(None) == "" and ru.model_family("  ") == ""


def test_target_family_fits_goal():
    assert ru.target_family("edit", "Qwen-Image 2.1 Uncensored Omni, 35-step") == "qwen-edit"
    assert ru.target_family("edit", None) == "qwen-edit"
    assert ru.target_family("motion", None) == "h3"
    assert ru.target_family("motion", "Qwen-Image 2.1 Omni") == "h3"          # image label on a video box: default video family
    assert ru.target_family("image", "Wan 2.2 Rapid AllInOne v10 (4-step)") == "qwen-image"
    assert ru.target_family("motion", "FramePack F1 (HunyuanVideo I2V, drift-free long)") == "framepack"


def test_word_budgets():
    assert ru.word_budget("motion", "wan") == (15, 35)
    assert ru.word_budget("motion", "framepack") == (8, 25)
    assert ru.word_budget("motion", "ltx")[1] > ru.word_budget("motion", "wan")[1]
    assert ru.word_budget("image", "qwen-image") == (25, 60)
    assert ru.word_budget("image", "qwen-image", keep_prefix=P) == ru.MZQV_TAIL      # mzqv: short prose tail
    assert ru.word_budget("edit", "qwen-edit") == (15, 40)
    assert ru.word_budget("edit", "qwen-edit", refs=["a", "b"]) == (15, 40 + 2 * ru.REF_WORDS)
    assert ru.word_budget("motion", "wan", refs=["a"]) == (15, 35)                   # wan takes no reference labels
    for g in ru.GOALS:
        lo, hi = ru.word_budget(g)
        assert 0 < lo < hi <= 100


def test_budget_is_a_hard_instruction_per_family():
    sys_w, _ = ru.build_prompt("motion", "he walks", "SAFE. ", "Wan 2.2 Rapid AllInOne v10 (4-step)")
    assert "hard limit 35 words" in sys_w and "Never write sound" in sys_w and "Target family: wan" in sys_w
    sys_f, _ = ru.build_prompt("motion", "he walks", "SAFE. ", "FramePack F1 (HunyuanVideo I2V, drift-free long)")
    assert "hard limit 25 words" in sys_f and "first words" in sys_f
    sys_l, _ = ru.build_prompt("motion", "he walks", "SAFE. ", "LTX-2.5 uncensored · 2-stage (sound, longer clips)")
    assert "hard limit 80 words" in sys_l and "makes sound" in sys_l
    sys_i, _ = ru.build_prompt("image", "man on a rooftop", "SAFE. ", keep_prefix=P)
    lo, hi = ru.MZQV_TAIL
    assert f"{lo}-{hi} words, not counting the fixed opening; hard limit {hi} words" in sys_i and "closed-vocabulary" in sys_i
    sys_m, _ = ru.build_prompt("motion", "x", "SAFE. ")
    assert "never describe them again" in sys_m and "one camera move" in sys_m


def test_output_rule_and_fidelity_line():
    sys, _ = ru.build_prompt("story", "guy returns home", "SAFE. ")
    assert "no preamble" in sys and "no lists" in sys
    assert "content exactly as written" in sys and "never change who or what it is about" in sys
    assert sys.count("SAFE.") == 1


def test_refs_labelling_block():
    refs = ["the lead man", "the setting"]
    sys, _ = ru.build_prompt("edit", "put him in the bar", "SAFE. ", "Qwen-Image 2.1 Uncensored Omni, 35-step", refs=refs)
    assert "Image 1 = the lead man; Image 2 = the setting" in sys and "each at least once" in sys and "do not write it" in sys
    sys_p, _ = ru.build_prompt("motion", "he hugs him", "SAFE. ", "Pika H3 Flex · cast references (sound)", refs=refs)
    assert "Reference 1 = the lead man; Reference 2 = the setting" in sys_p
    for label in ("Wan 2.2 Rapid AllInOne v10 (4-step)", "FramePack F1 (HunyuanVideo I2V, drift-free long)"):
        s_, _ = ru.build_prompt("motion", "he walks", "SAFE. ", label, refs=refs)
        assert "Reference pictures" not in s_                                     # no reference input: never label
    s_cam, _ = ru.build_prompt("camera", "from behind", "SAFE. ", refs=refs)
    assert "Reference pictures" not in s_cam                                      # QMA grammar: never label
    s_none, _ = ru.build_prompt("edit", "red dress", "SAFE. ")
    assert "Reference pictures" not in s_none and "image 1" not in s_none.lower()
    assert ru.ref_labels("qwen-edit", [" a ", "", None, "b"]) == [("Image 1", "a"), ("Image 2", "b")]
    assert len(ru.clean_refs(["x" * 200] * 20)) == 8 and len(ru.clean_refs(["x" * 200])[0]) == 60


def test_ref_labels_come_from_the_film_run_table():
    from backend import filmrun as fr
    assert set(ru.REF_LABELS) == set(ru.FAMILIES)
    for fam, kind in ru.FAMILY_REF_KIND.items():
        assert ru.REF_LABELS[fam] == (fr.REF_STYLE[kind] if kind else None)


def test_with_legend_matches_filmrun_label_refs():
    from backend import filmrun as fr
    pika = dict(kind="i2v", refs=True, comfy=dict(graph="h3ref"))
    roles = fr.ref_roles(pika, 2, "video")
    out = ru.with_legend("he hugs him", None, "motion", "Pika H3 Flex · cast references (sound)", roles)
    assert out == fr.label_refs("he hugs him", roles, fr.ref_kind(pika))
    assert fr.label_refs(out, roles, fr.ref_kind(pika)) == out                  # the film run adds no second legend
    # a legend the writer wrote itself is replaced, never doubled
    once = ru.with_legend("Image 1 is the lead. The lead from Image 1 laughs.", None, "image", None, ["lead"])
    assert once == "Image 1 is the lead. The lead from Image 1 laughs."
    # the kept mzqv opening stays first and verbatim, the legend follows it
    full = "mzqv, uncut, covering, standing"
    o2 = ru.with_legend(full + ", a man at a bar", full, "image", None, ["the lead man"])
    assert o2 == full + ", Image 1 is the lead man. a man at a bar"
    assert ru.with_legend("he walks", None, "motion", "Wan 2.2 Rapid AllInOne v10 (4-step)", ["x"]) == "he walks"
    assert ru.with_legend("x", None, "image", None, None) == "x"


def test_mzqv_prefix_preserved_verbatim():
    full = ("mzqv, uncut, covering, flaccid, pointing forward, large, soft daylight")
    assert ru.apply_prefix(full, "a man in a kitchen at night") == full + ", a man in a kitchen at night"
    assert ru.apply_prefix(full, full + ", a man in a kitchen") == full + ", a man in a kitchen"
    assert ru.apply_prefix(full, "mzqv, uncut, covering, a man in a kitchen") == full + ", a man in a kitchen"
    assert ru.apply_prefix(full, "Mzqv, a man") == full + ", a man"
    body = ru.split_prefix(full, full + ", in a kitchen")
    sys, user = ru.build_prompt("image", body, "SAFE. ", keep_prefix=full)
    assert full in sys and user.endswith("in a kitchen") and full not in user
