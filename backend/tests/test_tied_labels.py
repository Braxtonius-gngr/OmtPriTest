"""Two labels tied to each other: the one you tap stays, and the one tied to it gives way. It used to be the other way round,
and as the tie runs both ways, neither of the two could be changed any more: every tap was turned back without a word."""
import json, re, shutil, subprocess
from pathlib import Path

import pytest
from PIL import Image

from backend.tests import fake_app

ROOT = Path(__file__).resolve().parents[2]
TERMS = dict(trigger="trig", extras=["plain"], fields=[dict(name="door", terms=["open", "shut"]), dict(name="light", terms=["on", "dim", "off", "gone"]), dict(name="wall", terms=["red", "blue"])],
             pairs=[dict(when=["door", "open"], must=["light", "on"]), dict(when=["light", "on"], must=["door", "open"])])
TIED = dict(door="open", light="on", wall="red")
# what the picture has, the tap, what it has afterwards
TAPS = [(TIED, dict(light="off"), dict(door="shut", light="off")),        # only one other choice is left for the door: it takes it
        (TIED, dict(door="shut"), dict(door="shut", light=None)),         # three are left for the light: empty, for you to choose
        (TIED, dict(door=None), dict(door=None, light=None)),             # a label taken away takes the tied one with it
        (TIED, dict(light=None), dict(door=None, light=None)),
        (TIED, dict(wall="blue"), dict(door="open", light="on", wall="blue")),
        (dict(door="shut", light=None, wall="red"), dict(light="dim"), dict(door="shut", light="dim")),
        (dict(door="shut", light=None, wall="red"), dict(light="on"), dict(door="open", light="on")),      # the tie itself works as before, both ways
        (dict(door="shut", light="off", wall="red"), dict(door="open"), dict(door="open", light="on")),
        (dict(door="shut", light="off", wall="red"), dict(light="on"), dict(door="open", light="on"))]


@pytest.fixture(scope="module")
def omt(tmp_path_factory):
    d = tmp_path_factory.mktemp("caps"); (d / "src").mkdir(); (d / "v4").mkdir()
    Image.new("RGB", (60, 80), (90, 40, 40)).save(d / "src" / "a.jpg"); (d / "v4" / "caption-terms.json").write_text(json.dumps(TERMS))
    with fake_app.running(tmp_path_factory.mktemp("omt") / "app", FAKE_CAPS=str(d)) as c: c.labels = d / "v4" / "labels.json"; yield c


def _tap(c, had, tap, reviewed=False):
    c.labels.write_text(json.dumps({"a.jpg": dict(labels=had, extras=[], reviewed=False, t=1)}))
    s, r = c.post("/api/captions/item", dict(file="a.jpg", labels={**had, **tap}, extras=[], reviewed=reviewed)); assert s == 200 and r["ok"]
    kept = json.loads(c.labels.read_text())["a.jpg"]; assert kept["labels"] == r["labels"] and kept["reviewed"] is reviewed; return kept["labels"]


@pytest.mark.parametrize("had,tap,want", TAPS)
def test_the_label_you_tap_stays(omt, had, tap, want): assert _tap(omt, had, tap) == {**had, **want}


def test_reviewed_changes_no_label(omt):
    for had in (TIED, dict(door="shut", light="dim", wall="blue"), dict(door="shut", light=None, wall="blue")): assert _tap(omt, had, {}, True) == had


def test_a_picture_without_labels_yet(omt):
    omt.labels.write_text("{}"); _, r = omt.post("/api/captions/item", dict(file="a.jpg", labels=dict(door="open"))); assert r["labels"] == dict(door="open", light="on", wall=None)


def _node(code):
    if not shutil.which("node"): pytest.skip("needs node")
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True); assert r.returncode == 0, r.stderr; return json.loads(r.stdout)


@pytest.mark.parametrize("had,tap,want", TAPS)
def test_the_offline_page_does_the_same(had, tap, want):
    page = (ROOT / "scripts" / "capoffline.html").read_text(encoding="utf-8"); fn = re.search(r"^function pairs\(.*$", page, re.M)[0]; assert "pairs(i,fd.name)" in page
    assert _node(f"const T={json.dumps(TERMS)};{fn};const i={{labels:{json.dumps({**had, **tap})}}};pairs(i,{json.dumps(next(iter(tap)))});console.log(JSON.stringify(i.labels))") == {**had, **want}


def test_the_page_says_which_label_to_choose_next():
    js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8"); fn = re.search(r"^const capGone=.*$", js, re.M)[0]
    g = lambda was, now, tapped: _node(f"{fn}\nconsole.log(JSON.stringify(capGone({json.dumps(was)},{json.dumps(now)},{json.dumps(tapped)})))")
    assert g(TIED, dict(door="shut", light=None, wall="red"), "door") == ["light"] and g(TIED, dict(door="shut", light="off", wall="red"), "light") == [] and g(TIED, dict(door=None, light="on"), "door") == ["wall"]
    assert g(None, dict(door="open"), "door") == [] and "capGone(" in js.split("const capGone=")[1] and "Mark it reviewed anyway" in js
