"""OMT adds no words the user cannot see, and no age or body trait the user did not give."""
import json

import pytest

from backend import castlock, ownwords as own, writerprompts as wp


@pytest.fixture(autouse=True)
def _store(tmp_path, monkeypatch):
    monkeypatch.setattr(wp, "DATA_PATH", str(tmp_path / "w.json"))


@pytest.mark.parametrize("src,out,want", [
    ("a man on a roof", "A 30-year-old man stands on a roof at night.", "A man stands on a roof at night."),
    ("a man", "a 30 year old athletic man by a pool", "an athletic man by a pool"),
    ("a man", "A muscular man in his early 30s leans on a car.", "A muscular man leans on a car."),
    ("a man", "a man, 35 years old, smiling", "a man, smiling"),
    ("a man", "A man aged 40, in a suit", "A man in a suit"),
    ("a man", "The man is 30 years old. He walks.", "The man. He walks."),
    ("a man", "a thirty-two-year-old man", "a man"),
    ("a man", "a middle-aged man and a young, muscular man", "a man and a muscular man"),
    ("two guys", "Two men in their late twenties kiss", "Two men kiss"),
    ("a 24 year old man", "a 30-year-old man with dark hair", "a 24-year-old man with dark hair"),
    ("a 24 year old man", "a 24-year-old man with dark hair", "a 24-year-old man with dark hair"),
    ("a man in his 40s", "A man in his 40s, grey beard", "A man in his 40s, grey beard"),
    ("an older man", "An older man with a cane", "An older man with a cane"),
    ("a 24 year old and a 50 year old man", "a 24-year-old man and a 50-year-old man", "a 24-year-old man and a 50-year-old man"),
])
def test_only_the_users_ages_survive(src, out, want):
    assert own.keep_ages(src, out) == want


@pytest.mark.parametrize("t", ["an old wooden barn", "warm 70s film look, in the 80s", "a 35mm lens, 85 mm", "a house aged by the sea", "young trees by the road",
                               "a 30 second clip", "20 men in a bar", "the old town at night", "A man, 180 cm tall", "mature oak trees", "50% grey", ""])
def test_words_that_are_not_a_persons_age_are_untouched(t):
    assert own.keep_ages("a man", t) == t


def test_underage_wording_is_never_edited_away():
    for t in ("a 15 year old", "a teen, 30 years old"): assert own.keep_ages("a man", t) == t
    with pytest.raises(wp.Refused): wp.refuse_minor(own.keep_ages("a man", "a 15 year old"))


def test_the_switch_and_nested_replies():
    beats = [{"scene": "a 30-year-old man", "seconds": 5}]
    assert own.keep_ages_in("a man", beats) == [{"scene": "a man", "seconds": 5}]
    assert wp.OWN in wp.floor()
    wp.set_settings(own_ages=False)
    assert own.keep_ages_in("a man", beats) == beats and wp.OWN not in wp.floor()


def test_prompts_are_shown_by_default():
    assert wp.SETTINGS_DEFAULTS["hide_prompts"] is False


def test_trigger_and_parts_account_for_every_character():
    p, t = own.add_trigger("a 24 year old man", "mzqv")
    assert (p, t) == ("mzqv, a 24 year old man", "mzqv, ")
    assert own.add_trigger("mzqv, a man", "mzqv") == ("mzqv, a man", "") and own.add_trigger("a man", "mzqv", off=True) == ("a man", "")
    parts = own.split_parts("Soft light. " + p, "a 24 year old man", [("Soft light. ", "your Auto-prefix", "prefix"), (t, "trigger", "auto_trigger"), ("not there", "x", None)])
    assert "".join(x["text"] for x in parts) == "Soft light. " + p
    assert [(x["text"], x["by"]) for x in parts] == [("Soft light. ", "omt"), ("mzqv, ", "omt"), ("a 24 year old man", "you")]
    wp.set_settings(auto_trigger=False); assert own.add_trigger("a man", "mzqv") == ("a man", "")


def test_cast_lock_states_no_body_facts_nobody_gave():
    p = castlock.patch_prompt("fully nude")
    for w in ("uncut", "flaccid", "beard", "body hair", "adult"): assert w not in p


# ---- /api/prompt/final and the render path (app.py imports torch, so the real functions are pulled out of its text) ----
import ast, os, types
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = open(os.path.join(ROOT, "backend", "app.py"), encoding="utf-8").read()


def _final(models, hiding=False):
    from pydantic import BaseModel
    from fastapi.responses import JSONResponse
    from backend import filmrun, promptrefs
    ns = dict(BaseModel=BaseModel, Request=object, JSONResponse=JSONResponse, promptrefs=promptrefs, filmrun=filmrun, _own=own, _wp=wp,
              privacy=types.SimpleNamespace(hiding=lambda r: hiding), MODEL_BY_ID=models, _LIB_REFS_MAX=8, comfy_h3=types.SimpleNamespace(LTX_NEG="blurry"), _pan2_negative=lambda s: "pan2 neg")
    for n in ast.parse(SRC).body:
        if getattr(n, "name", "") in ("FinalReq", "prompt_final"):
            n.decorator_list = []; exec(compile(ast.Module([n], []), "app", "exec"), ns)
    return lambda **k: ns["prompt_final"](ns["FinalReq"](**k), object())


M = {"q": dict(id="q", kind="t2i", repo_id="Qwen/x", trigger="mzqv", ref_mode="edit"), "ltx": dict(id="ltx", comfy={"graph": "ltx25"}), "pan2": dict(id="pan2", backend="pan2")}


def test_final_prompt_names_every_added_word():
    f = _final(M); r = f(prompt="a 24 year old man", model_id="q", prefix="Film still. ")
    assert r["prompt"] == "mzqv, Film still. a 24 year old man" and "".join(p["text"] for p in r["parts"]) == r["prompt"]
    assert [p["text"] for p in r["parts"] if p["by"] == "you"] == ["a 24 year old man"]
    assert all(p["why"] for p in r["parts"] if p["by"] == "omt")
    wp.set_settings(auto_trigger=False); r = f(prompt="a 24 year old man", model_id="q")
    assert [p["by"] for p in r["parts"]] == ["you"] and r["off"][0]["switch"] == "auto_trigger"


def test_final_prompt_cast_video_and_refusal():
    f = _final(M); r = f(prompt="they walk", model_id="q", cast=2, names=["Ethan", "Marco"])
    lg = [p for p in r["parts"] if p.get("switch") == "ref_legend"]
    assert len(lg) == 1 and "Ethan" in lg[0]["text"] and "".join(p["text"] for p in r["parts"]) == r["prompt"]
    v = f(prompt="he walks", what="video", model_id="ltx")
    assert v["prompt"] == "he walks" and v["negative"] == "blurry" and v["negative_why"]
    assert f(prompt="he walks", what="video", model_id="ltx", negative="rain")["negative"] == "rain"
    assert f(prompt="he walks", what="video", model_id="pan2")["rewrite"]
    assert f(prompt="a 15 year old", model_id="q")["refused"]
    assert _final(M, hiding=True)(prompt="x") == {"ok": True, "hidden": True}


def test_the_render_uses_the_same_trigger_function():
    img = next(n for n in ast.parse(SRC).body if getattr(n, "name", "") == "image")
    assert "_own.add_trigger" in ast.unparse(img) and "RSI_AUTO_TRIGGER" not in SRC


def test_every_writer_reply_is_checked_for_ages():
    fns = {n.name: ast.unparse(n) for n in ast.parse(SRC).body if isinstance(n, ast.FunctionDef)}
    for name in ("write", "direct", "rewrite", "_writer_items", "_writer_obj"): assert "_own.keep_ages" in fns[name], name


def test_json_captions_keep_their_shape():
    assert own.keep_ages_json("he walks", '{"a": "a 30-year-old man", "b": [1]}') == '{"a": "a man", "b": [1]}'


def test_cast_lock_shows_the_prompt_of_every_picture():
    plan = dict(characters=[dict(cast_index=0, name="Ethan", states=[dict(id="clothed", label="as shown", desc="blue jeans", kind="turnaround"),
                                                                    dict(id="nude", label="nude", kind="patch", base_state="clothed", change="fully nude", desc="")])])
    ps = castlock.look_prompts(plan, ["a.png"])
    assert ps[-1]["view"] == "patch" and ps[-1]["prompt"] == castlock.patch_prompt("fully nude", "blue jeans")
    assert {p["view"] for p in ps} >= {"front", "back", "patch"} and all("mzqv" in p["prompt"] for p in ps)


def test_job_words_name_a_person_too():
    assert own.keep_ages("a surfer", "A young surfer waits by a young tree.") == "A surfer waits by a young tree."
    assert own.keep_ages("a mechanic", "a middle-aged bearded mechanic") == "a bearded mechanic"
    assert own.keep_ages("a desk", "an older computer on an old desk") == "an older computer on an old desk"


def test_two_given_ages_may_be_told_apart():
    src = "a 24 year old man teaches a 60 year old man to surf"
    assert own.keep_ages(src, "The older man falls; the younger man laughs.") == "The older man falls; the younger man laughs."
    assert own.keep_ages("a 24 year old man reads", "A young man reads") == "A man reads"


def test_the_film_summary_is_checked_too():
    fn = next(ast.unparse(n) for n in ast.parse(SRC).body if getattr(n, "name", "") == "direct")
    assert "_own.keep_ages(user, str(obj.get('logline'" in fn and "_own.keep_ages(user, str(obj.get('title'" in fn


def test_a_story_without_its_last_bracket_is_still_read():
    node = next(n for n in ast.parse(SRC).body if getattr(n, "name", "") == "_shot_list"); ns = {"json": json}
    exec(ast.unparse(node), ns); f = ns["_shot_list"]
    assert [x["line"] for x in f('[ {"line": "a", "prompt": "x,\n y"}, {"line": "b [close]"}')] == ["a", "b [close]"]
    assert f('ok: [{"line": "a"}]') == [{"line": "a"}] and f('{"shots": [{"line": "a"}]}') == [{"line": "a"}]
    with pytest.raises(ValueError): f("sorry, no")
