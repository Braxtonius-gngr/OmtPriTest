"""Good and bad marks, and what the quick check found: one small store, and what the library makes of it."""
import json, os
import pytest
from backend import marks


@pytest.fixture
def store(tmp_path): return marks.Store(str(tmp_path / "marks.json"))


def test_mark_and_unmark(store):
    store.set(["a.png", "b.mp4"], "good"); assert store.get("a.png")["mark"] == store.get("b.mp4")["mark"] == "good"
    store.set(["a.png"], "bad"); assert store.get("a.png")["mark"] == "bad"
    store.set(["a.png"], None); assert store.get("a.png") == {"mark": None, "faults": None}
    assert marks.Store(store.path).get("b.mp4")["mark"] == "good"      # kept over a restart


def test_a_marked_clip_no_longer_needs_a_look(store):
    assert not marks.look(store.get("v.mp4"))
    store.flag("v.mp4", [("cut", 1.25)]); assert store.get("v.mp4")["faults"] == [["cut", 1.25]] and marks.look(store.get("v.mp4"))
    store.set(["v.mp4"], "good"); assert not marks.look(store.get("v.mp4")) and store.get("v.mp4")["faults"] == [["cut", 1.25]]      # what was found stays readable
    store.set(["v.mp4"], None); assert marks.look(store.get("v.mp4"))


def test_a_clean_clip_is_remembered_as_checked(store):
    assert not store.checked("v.mp4"); store.flag("v.mp4", []); assert store.checked("v.mp4") and not marks.look(store.get("v.mp4"))


def test_unknown_mark_is_refused(store):
    with pytest.raises(ValueError): store.set(["a.png"], "great")
    assert store.get("a.png")["mark"] is None and not os.path.exists(store.path)


def test_store_survives_a_broken_file(tmp_path):
    p = tmp_path / "marks.json"; p.write_text('{"a.png": '); s = marks.Store(str(p)); s.set(["b.png"], "good")
    assert json.loads(p.read_text()) == {"b.png": {"mark": "good"}}
    aside = [f for f in os.listdir(tmp_path) if f.startswith("marks.json.corrupt-")]; assert len(aside) == 1 and (tmp_path / aside[0]).read_text() == '{"a.png": '


def test_deleted_file_is_forgotten(store):
    store.set(["a.png"], "good"); store.forget("a.png"); assert json.load(open(store.path)) == {}
    store.forget("never.png")


@pytest.fixture(scope="module")
def omt(tmp_path_factory):
    from backend.tests import fake_app
    with fake_app.running(tmp_path_factory.mktemp("omt") / "app") as c: yield c


def test_the_library_shows_and_finds_marks(omt):
    a, b, c = (omt.image(seed=n)[1]["file"] for n in (1, 2, 3))
    assert omt.post("/api/marks", {"files": [a], "mark": "good"}) == (200, {"ok": True, "files": [a], "mark": "good"})
    assert omt.post("/api/marks", {"files": [b], "mark": "bad"})[1]["ok"]
    lib = omt.get("/api/library")[1]; by = {i["file"]: i for i in lib["items"]}
    assert by[a]["mark"] == "good" and by[b]["mark"] == "bad" and "mark" not in by[c]
    assert lib["counts"] == {"all": 3, "image": 3, "video": 0, "good": 1, "bad": 1, "look": 0}
    good = omt.get("/api/library?mark=good")[1]; assert [i["file"] for i in good["items"]] == [a] and good["total"] == 1 and good["counts"] == lib["counts"]
    assert omt.get("/api/library?mark=look")[1]["items"] == []
    assert omt.post("/api/library/delete", {"file": a})[1]["ok"] and omt.get("/api/library")[1]["counts"]["good"] == 0
    assert a not in json.loads((omt.folder / "data" / "marks.json").read_text())


def test_several_are_marked_when_one_of_them_is_gone(omt):
    """What was deleted since (or hidden: the same answer) is counted, never named, and the others get their mark all the same."""
    a, b, c = (omt.image(seed=n)[1]["file"] for n in (11, 12, 13)); omt.post("/api/library/delete", {"file": b})
    s, r = omt.post("/api/marks", {"files": [a, b, c], "mark": "good"}); assert s == 200 and r == {"ok": True, "files": [a, c], "mark": "good", "gone": 1}
    st = omt.post("/api/stacks", {"name": "p", "type": "model", "items": [c]})[1]["stack"]; assert omt.post(f"/api/stacks/{st['id']}/pin", {"pin": "2468"})[1]["ok"]
    assert omt.post("/api/marks", {"files": [a, b, c], "mark": "bad"})[1] == {"ok": True, "files": [a], "mark": "bad", "gone": 2}
    s, r = omt.post("/api/marks", {"files": [b, c], "mark": "bad"}); assert s == 404 and r["ok"] is False and b not in r["error"] and c not in r["error"]


def test_an_open_page_can_tell_that_the_library_changed(omt):
    """/api/jobs, which every open page asks for anyway, carries a number that changes with every item, mark and stack; the list carries the one it was read at."""
    num = lambda: omt.get("/api/jobs?preview=0")[1]["lib"]
    f, g = (omt.image(seed=n)[1]["file"] for n in (21, 22)); a = num(); assert a and num() == a == omt.get("/api/library?limit=5")[1]["lib"]
    seen = [a]
    for path, body in (("/api/marks", {"files": [f], "mark": "good"}), ("/api/library/delete", {"file": f}), ("/api/stacks", {"name": "t", "type": "model", "items": [g]})):
        assert omt.post(path, body)[1]["ok"]; seen.append(num())
    (omt.out / g).rename(omt.out / "trash" / g); seen.append(num())      # also when a file goes by hand
    assert len(set(seen)) == 5, seen


def test_a_job_that_starts_is_no_news_of_the_library(omt):
    """The job list is saved in the same folder as the pictures: an open wall would ask for its whole list at every job, for nothing."""
    f = omt.image(seed=31)[1]["file"]; num = lambda: omt.get("/api/jobs?preview=0")[1]["lib"]; a = num()
    (omt.out / "jobs.json").write_text("[]"); (omt.out / "jobs.json.tmp").write_text("[]"); (omt.out / "jobs.json.tmp").replace(omt.out / "jobs.json"); assert num() == a
    (omt.out / "mine.png").write_bytes((omt.out / f).read_bytes()); assert num() != a      # a picture put there by hand is news


def test_refusals(omt):
    f = omt.image()[1]["file"]
    for body in ({"files": ["nope.png"], "mark": "good"}, {"files": [f], "mark": "great"}, {"files": [], "mark": "good"}, {"files": ["../data/marks.json"], "mark": "good"}):
        s, r = omt.post("/api/marks", body); assert s in (400, 404) and r["ok"] is False, body


def test_hidden_stack_file_is_not_counted_or_markable(omt):
    f = omt.image(seed=77)[1]["file"]; omt.post("/api/marks", {"files": [f], "mark": "good"}); before = omt.get("/api/library")[1]["counts"]
    st = omt.post("/api/stacks", {"name": "s", "type": "model", "items": [f]})[1]["stack"]
    s, r = omt.post(f"/api/stacks/{st['id']}/pin", {"pin": "2468"}); assert r.get("ok"), r
    after = omt.get("/api/library")[1]["counts"]; assert after["good"] == before["good"] - 1 and after["all"] == before["all"] - 1
    hidden, gone = omt.post("/api/marks", {"files": [f], "mark": "bad"}), omt.post("/api/marks", {"files": ["img_1_1.png"], "mark": "bad"})
    assert hidden[0] == gone[0] and hidden[1]["error"].replace(f, "X") == gone[1]["error"].replace("img_1_1.png", "X")      # hidden and missing look the same


def test_the_library_answers_for_named_files(omt):
    """A page that works with an older picture asks for it by name: the same rows and the same rules as the list, nothing for a hidden or missing one."""
    a, b, c = (omt.image(seed=n)[1]["file"] for n in (71, 72, 73))
    r = omt.get(f"/api/library?files={a}|{c}|nope.png|../data/marks.json")[1]; rows = {i["file"]: i for i in omt.get("/api/library")[1]["items"]}
    assert r["total"] == 2 and r["items"] == [rows[c], rows[a]] and r["items"][0]["w"] == 64
    st = omt.post("/api/stacks", {"name": "n", "type": "model", "items": [a]})[1]["stack"]; assert omt.post(f"/api/stacks/{st['id']}/pin", {"pin": "2468"})[1]["ok"]
    assert [i["file"] for i in omt.get(f"/api/library?files={a}|{b}")[1]["items"]] == [b]
