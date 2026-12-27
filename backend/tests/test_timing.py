"""How long each model really takes on this box, so the page can say "about 25 seconds"; and the way back to the old pages."""
import json
from backend import timing


def T(tmp_path): return timing.Times(str(tmp_path / "timings.json"))


def test_median_of_the_last_eight(tmp_path):
    t = T(tmp_path)
    for secs in (900, 900, 900, 8, 8, 8, 9, 9, 9, 9, 400): t.add("m", load=0, render=secs, steps=8, w=1000, h=1000)
    assert t.table()["models"]["m"]["per"] == 9 / 8      # not the slow start, and one odd slow one does not count


def test_scales_with_the_work(tmp_path):
    t = T(tmp_path); t.add("v", load=0, render=120, steps=4, w=1024, h=576, frames=121)
    per = t.table()["models"]["v"]["per"]; assert abs(per * 4 * 1024 * 576 * 121 / 1e6 - 120) < .01


def test_load_time_is_kept_apart(tmp_path):
    t = T(tmp_path); t.add("m", load=41, render=6, steps=8, w=1000, h=1000); t.add("m", load=.02, render=6, steps=8, w=1000, h=1000)
    m = t.table()["models"]["m"]; assert m["load"] == 41 and m["per"] == .75      # a model already in memory says nothing about loading


def test_which_model_is_ready(tmp_path):
    t = T(tmp_path); assert t.table()["warm"] is None
    t.add("m", load=1, render=6, steps=8, w=1000, h=1000); assert t.table()["warm"] == "m"
    t.cool(); assert t.table()["warm"] is None


def test_survives_a_restart(tmp_path):
    t = T(tmp_path); t.add("m", load=41, render=6, steps=8, w=1000, h=1000); u = T(tmp_path)
    assert u.table()["models"] == t.table()["models"] and u.table()["warm"] is None      # nothing is in memory after a start
    (tmp_path / "timings.json").write_text("{nope"); assert T(tmp_path).table() == {"warm": None, "models": {}}


def test_nonsense_is_not_kept(tmp_path):
    t = T(tmp_path)
    for k in (dict(steps=0, w=1, h=1), dict(steps=None, w=1, h=1), dict(steps=8, w=0, h=9)): t.add("m", load=0, render=5, **k)
    assert t.table()["models"] == {}


def test_the_app_times_its_renders(tmp_path):
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "app", FAKE_STEP=.1, FAKE_LOAD=.3) as omt:
        assert omt.get("/api/timings")[1] == {"ok": True, "warm": None, "models": {}}
        r = omt.image(steps=5)[1]; t = omt.get("/api/timings")[1]; m = t["models"]["zimage-turbo"]
        assert t["warm"] == "zimage-turbo" and .5 <= m["per"] * 5 * 64 * 64 / 1e6 < .8 and "began" not in json.dumps(omt.job(r["job"]))
        assert omt.post("/api/box/free")[1]["ok"] and omt.get("/api/timings")[1]["warm"] is None


def test_old_pages_only_when_the_folder_exists(tmp_path):
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "a") as omt: assert omt.raw("/old")[0] == 404
    with fake_app.running(tmp_path / "b", FAKE_OLD=1) as omt:
        s, b, _ = omt.raw("/old"); page = b.decode(); assert s == 200 and '"/old/static/app.js' in page and '"/static/' not in page
        assert omt.raw("/old/static/app.js")[0] == 200 and omt.raw("/")[0] == 200


def test_a_running_job_says_since_when_it_has_the_card(tmp_path):
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "app") as omt:
        omt.image(job="on-1", steps=40, background=True); omt.image(job="on-2", background=True)
        j = omt.wait(lambda: {x["id"]: x for x in omt.get("/api/jobs?preview=0")[1]["running"] if x["id"] == "on-2"} and [x for x in omt.get("/api/jobs?preview=0")[1]["running"] if x.get("began")])
        assert [x["id"] for x in j] == ["on-1"] and j[0]["began"] >= j[0]["started"]                 # the one in line has no such time
        assert omt.done("on-2") and not any("began" in x or "drew" in x for x in omt.get("/api/jobs")[1]["recent"])


def test_how_long_the_machine_has_been_on(tmp_path):
    """The page says how long the box has been on (and billing). `boot` is only when OMT itself started."""
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "app") as omt:
        up = omt.get("/api/jobs")[1]["sys"]["up"]; real = float(open("/proc/uptime").read().split()[0])
        assert isinstance(up, int) and abs(up - real) < 60


def test_a_film_being_made_says_how_long_it_still_takes(tmp_path):
    """The film's own line in /api/jobs carries the server's estimate, so every page says the same time."""
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "app", FAKE_STEP=.15) as omt:
        beats = [{"title": "", "prompt": f"a quiet harbour, view {n}", "motion": "", "seconds": 3} for n in range(5)]
        r = omt.post("/api/film/run", {"beats": beats, "only": "images", "route": {"image": {"model_id": "zimage-turbo", "steps": 5}, "video": {"width": 128, "height": 64}}})[1]; jid = r["run"]["job"]
        j = omt.wait(lambda: (lambda x: x if x and x.get("left_s") and x["step"] >= 2 else None)(omt.job(jid)), 15); assert 0 < j["left_s"] <= 5
        assert "left_s" not in omt.done(jid, 20)      # nothing left to wait for
