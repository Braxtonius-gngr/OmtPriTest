"""Every switch works from the page and reaches every writer; the underage check has no switch and runs everywhere."""
import os
import re
import sys
import types

import pytest

from backend import writerprompts as wp
from backend.writers_api import WriterSettingsReq

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def _fn(src, name):
    m = re.search(rf"(?ms)^def {name}\(.*?(?=^(?:def |class |@|# ----))", src)
    assert m, name
    return m.group(0)


def test_every_setting_can_be_saved_and_is_on_the_page():
    page = _read("frontend", "writers.js")
    for k in wp.SETTINGS_DEFAULTS:
        assert k in WriterSettingsReq.model_fields, f"{k}: the server drops this switch when the page saves it"
        assert f'"{k}"' in page, f"{k}: no control on the page"


@pytest.mark.parametrize("k", ["canon_line", "story_rules", "push_in", "rerender_before_lock", "edit_refs_keep_shape"])
def test_switch_round_trip(k):
    for want in (False, True):
        body = {a: b for a, b in WriterSettingsReq(**{k: want}).model_dump().items() if b is not None}
        assert wp.set_settings(**body)[k] is want


def test_floor_follows_both_switches():
    wp.set_settings(canon_line=False, safety_line=False, own_ages=False); assert wp.floor() == ""
    wp.set_settings(canon_line=True, safety_line=True, own_ages=True); assert wp.floor() == wp.CANON + wp.OWN + wp.SAFETY


def test_refuse_minor_searches_nested_text_and_has_no_switch():
    wp.set_settings(**{k: False for k, v in wp.SETTINGS_DEFAULTS.items() if isinstance(v, bool)})
    wp.refuse_minor("two men, 34 years old", None, [{"scene": "a bar", "seconds": 5}])
    for bad in ("a 15 year old", [{"scene": "a preteen"}], {"a": {"b": ["underage"]}}):
        with pytest.raises(wp.Refused): wp.refuse_minor("fine", bad)


def test_every_writer_call_in_the_app_is_checked():
    src = _read("backend", "app.py")
    for name in ("write", "direct", "rewrite", "_writer_items", "_writer_obj"):
        body = _fn(src, name)
        assert "refuse_minor(" in body, name
        assert body.index("refuse_minor(") < body.index("urllib.request.Request("), name
    for name in ("write", "direct", "rewrite"):
        assert "_wp.floor()" in _fn(src, name), name
    assert src.count('environ.get("RSI_WRITER_RULES"') == 0   # the switch decides, not the environment


def test_pan2_caption_uses_the_switches_and_the_check(monkeypatch, tmp_path):
    monkeypatch.setenv("OMT_DIR", ROOT)
    monkeypatch.syspath_prepend(os.path.join(ROOT, "backend", "pan2"))
    sys.modules.pop("backends", None)
    import backends
    img = tmp_path / "a.png"; img.write_bytes(b"x"); sent = []
    reply = {"cap": "A man in his thirties walks along a quiet harbour wall at dusk."}

    def post(url, body, timeout=900):
        sent.append(body["messages"][0]["content"])
        return {"message": {"content": '{"refined_prompt": "%s"}' % reply["cap"]}}
    monkeypatch.setattr(backends, "_post", post)
    wp.set_settings(canon_line=True, safety_line=True)
    assert backends.pan2_caption(str(img), "a man in his thirties walks", 5) == reply["cap"]
    assert backends.pan2_caption(str(img), "he walks", 5) == "A man walks along a quiet harbour wall at dusk."   # an age nobody wrote
    k = len(sent); wp.set_settings(pan2_rewrite=False)
    assert backends.pan2_caption(str(img), "he walks", 5) == "he walks" and len(sent) == k   # the user's words, as written
    wp.set_settings(pan2_rewrite=True); backends.pan2_caption(str(img), "he walks", 5)
    assert wp.CANON in sent[-1] and wp.SAFETY in sent[-1]
    wp.set_settings(canon_line=False, safety_line=False)
    backends.pan2_caption(str(img), "he walks", 5)
    assert "CANON RULE" not in sent[-1] and wp.SAFETY not in sent[-1]
    n = len(sent)
    with pytest.raises(wp.Refused): backends.pan2_caption(str(img), "a 15 year old walks", 5)
    assert len(sent) == n                      # refused before the model saw it
    reply["cap"] = "A schoolboy walks along a quiet harbour wall at dusk, camera still."
    with pytest.raises(wp.Refused): backends.pan2_caption(str(img), "he walks", 5)
