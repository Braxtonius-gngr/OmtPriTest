import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import privacy, stacks
from backend import writerprompts as _wp


@pytest.fixture
def env(tmp_path):
    (tmp_path / "out").mkdir(); (tmp_path / "data").mkdir()
    stacks.init(str(tmp_path / "out"), str(tmp_path / "data"))
    privacy.init(str(tmp_path / "data"))
    stacks._fails.clear()
    app = FastAPI(); app.include_router(privacy.router)
    return TestClient(app)


class Req:
    def __init__(self, cookie=None): self.cookies = {privacy.COOKIE: cookie} if cookie else {}


def test_switch_row_default_off():   # the user sees the full prompt unless the owner hides it
    assert _wp.SETTINGS_DEFAULTS["hide_prompts"] is False


def test_cookie_valid_then_expired(env):
    assert privacy.set_pin("1234")
    assert privacy.unlocked_from_cookie(privacy.make_cookie()) is True
    assert privacy.unlocked_from_cookie(privacy.make_cookie(minutes=-1)) is False
    assert privacy.unlocked_from_cookie("garbage") is False and privacy.unlocked_from_cookie(None) is False


def test_pin_change_voids_cookie(env):
    privacy.set_pin("1234"); c = privacy.make_cookie()
    assert privacy.unlocked_from_cookie(c)
    assert privacy.set_pin("5678", "1234")
    assert not privacy.unlocked_from_cookie(c)


def test_hiding_follows_switch_and_cookie(env):
    privacy.set_pin("1234"); c = privacy.make_cookie()
    for switch in (True, False):
        _wp.set_settings(hide_prompts=switch)
        assert privacy.hiding(Req()) is switch
        assert privacy.hiding(Req(c)) is False


def test_switch_off_needs_unlock(env):
    privacy.set_pin("1234")
    r = privacy.guard_settings({"hide_prompts": False}, Req())
    assert r is not None and r.status_code == 403
    assert privacy.guard_settings({"hide_prompts": True}, Req()) is None
    assert privacy.guard_settings({"safety_line": False}, Req()) is None
    assert privacy.guard_settings({"hide_prompts": False}, Req(privacy.make_cookie())) is None


def test_set_pin_needs_old_pin_when_one_exists(env):
    assert not privacy.has_pin()
    assert not privacy.set_pin("12")            # too short
    assert not privacy.set_pin("abcd")
    assert privacy.set_pin("1234") and privacy.has_pin()
    assert not privacy.set_pin("5678") and not privacy.set_pin("5678", "0000")
    assert privacy.check_pin("1234")
    assert privacy.set_pin("5678", "1234") and privacy.check_pin("5678") and not privacy.check_pin("1234")


def test_api_flow(env):
    c = env; _wp.set_settings(hide_prompts=True)
    s = c.get("/api/debug/state").json()
    assert s["has_pin"] is False and s["unlocked"] is False and s["hide_prompts"] is True
    assert c.post("/api/debug/pin", json={"pin": "1234"}).json()["ok"]
    assert c.post("/api/debug/unlock", json={"pin": "9999"}).json() == {"ok": False, "error": "wrong PIN"}
    assert c.post("/api/debug/unlock", json={"pin": "1234"}).json()["ok"]
    s = c.get("/api/debug/state").json()
    assert s["unlocked"] is True and 28 <= s["minutes_left"] <= 30
    assert c.post("/api/debug/lock").json()["ok"]
    assert c.get("/api/debug/state").json()["unlocked"] is False


def test_unlock_rate_limited(env):
    env.post("/api/debug/pin", json={"pin": "1234"})
    for _ in range(stacks.UNLOCK_TRIES):
        assert env.post("/api/debug/unlock", json={"pin": "0000"}).status_code == 200
    assert env.post("/api/debug/unlock", json={"pin": "1234"}).status_code == 429


def test_debug_unlock_does_not_open_stacks(env):
    privacy.set_pin("1234")
    assert stacks.unlocked_from_cookie(privacy.make_cookie()) == set()


def test_pin_endpoint_error_branches(env):
    assert env.post("/api/debug/pin", json={"pin": "12"}).json() == {"ok": False, "error": "PIN must be 4 to 12 digits"}
    assert env.post("/api/debug/pin", json={"pin": "1234"}).json()["ok"]
    assert env.post("/api/debug/pin", json={"pin": "5678", "old": "0000"}).json() == {"ok": False, "error": "wrong PIN"}
    assert env.post("/api/debug/pin", json={"pin": "5678"}).json() == {"ok": False, "error": "wrong PIN"}
    assert env.post("/api/debug/pin", json={"pin": "ab", "old": "1234"}).json() == {"ok": False, "error": "PIN must be 4 to 12 digits"}
    assert env.post("/api/debug/pin", json={"pin": "5678", "old": "1234"}).json()["ok"]


def test_pin_endpoint_old_pin_rate_limited(env):
    env.post("/api/debug/pin", json={"pin": "1234"})
    for _ in range(stacks.UNLOCK_TRIES):
        assert env.post("/api/debug/pin", json={"pin": "5678", "old": "0000"}).status_code == 200
    assert env.post("/api/debug/pin", json={"pin": "5678", "old": "1234"}).status_code == 429
    assert env.post("/api/debug/unlock", json={"pin": "1234"}).status_code == 429   # shared throttle


def test_writer_settings_endpoint_gate(env):
    from backend import writers_api
    app = FastAPI(); app.include_router(writers_api.router)
    c = TestClient(app)
    privacy.set_pin("1234"); _wp.set_settings(hide_prompts=True)
    r = c.post("/api/writer-settings", json={"hide_prompts": False})
    assert r.status_code == 403 and _wp.setting("hide_prompts") is True
    c.cookies.set(privacy.COOKIE, privacy.make_cookie())
    r = c.post("/api/writer-settings", json={"hide_prompts": False})
    assert r.status_code == 200 and _wp.setting("hide_prompts") is False


# ==== omt-show Task 3: redaction at every API exit; prompt-quoting events flagged ==========================================
# app.py imports torch, so these tests never import it: they parse its text with ast. The "unlocked half" (a cookie
# opens the Troubleshooting view) runs the real route functions, pulled out of app.py and exec'd with stubs.
import ast, os, types, threading

_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = {n: open(os.path.join(_BACKEND, n), encoding="utf-8").read() for n in ("app.py", "filmrun.py", "castlock.py")}
_TREE = ast.parse(_SRC["app.py"])
_FUNCS = {n.name: n for n in ast.walk(_TREE) if isinstance(n, ast.FunctionDef)}

# routes whose response carries a job, run, event or library record to the page: each must test privacy.hiding(request)
EXITS = ("jobs", "events", "film_runs", "film_run_get", "film_lock_get", "library",
         "film_run", "film_lock_run", "film_run_retry", "film_run_adjust", "film_run_cancel", "film_lock_check", "film_lock_then")


def test_routes_redact():
    for name in EXITS:
        assert name in _FUNCS, name
        seg = ast.get_source_segment(_SRC["app.py"], _FUNCS[name])
        assert "privacy.hiding(request)" in seg, f"{name} does not redact when prompts are hidden"
        assert any(a.arg == "request" for a in _FUNCS[name].args.args), f"{name} has no request parameter"


def _event_calls():
    """(file, call node, source segment, names used in the message) for each _event(...) call and direct event append."""
    out = []
    for fn, src in _SRC.items():
        for n in ast.walk(ast.parse(src)):
            if not isinstance(n, ast.Call): continue
            f = n.func
            if (isinstance(f, ast.Name) and f.id == "_event") or (isinstance(f, ast.Attribute) and f.attr in ("_event", "append") and
                                                                  isinstance(f.value, (ast.Name, ast.Attribute)) and
                                                                  getattr(f.value, "id", getattr(f.value, "attr", "")) == "_EVENTS"):
                if not n.args: continue
                a0 = n.args[0]
                names = {x.id for x in ast.walk(a0) if isinstance(x, ast.Name)} | {x.attr for x in ast.walk(a0) if isinstance(x, ast.Attribute)}
                subs = {x.slice.value for x in ast.walk(a0) if isinstance(x, ast.Subscript) and isinstance(x.slice, ast.Constant) and isinstance(x.slice.value, str)}
                out.append((fn, n, ast.get_source_segment(src, n) or "", names | subs))
    return out


# The heuristic (kept simple on purpose): an event call quotes a prompt when an f-string / concatenation in its message uses a
# name or key containing prompt, motion, text or draft; or when it is one of the known sites below whose text comes from a
# writer or a step error that can echo the prompt (a step's FAILED err, a rejected lock plan, adjustment notes, the splitter's log).
PROMPT_WORDS = ("prompt", "motion", "text", "draft")
KNOWN_QUOTING = ("FAILED: {err}", "plan was rejected", "adjustment {run['id']}: {n}", '" + m, lvl, run["job"]')


def test_event_writers_flagged():
    calls = _event_calls()
    assert calls, "found no _event calls: the scan is broken"
    seen_known = set()
    for fn, node, seg, names in calls:
        if fn == "app.py" and "_EVENTS" in seg and "append" in seg[:12]: continue   # the log replay in _jobs_load: flagged by pattern there
        quoting = any(w in n.lower() for n in names for w in PROMPT_WORDS)
        for k in KNOWN_QUOTING:
            if k in seg: quoting = True; seen_known.add(k)
        if quoting:
            assert any(k.arg == "quotes_prompt" and isinstance(k.value, ast.Constant) and k.value.value is True for k in node.keywords), \
                f"{fn}:{node.lineno} quotes prompt text but lacks quotes_prompt=True: {seg[:90]}"
    assert seen_known == set(KNOWN_QUOTING), f"known quoting sites not found (code moved?): {set(KNOWN_QUOTING) - seen_known}"


def test_event_signature_and_flag_stored():
    sig = _FUNCS["_event"].args
    assert "quotes_prompt" in [a.arg for a in sig.args] and len(sig.defaults) == 3
    assert "quotes_prompt" in ast.get_source_segment(_SRC["app.py"], _FUNCS["_event"]).split("_EVENTS.append")[0]


def _fns(*names, **extra):
    """The named top-level functions of app.py, exec'd together with stubs (decorators dropped)."""
    from fastapi import Request
    extra.setdefault("_AGAIN", {})
    ns = dict(Request=Request, privacy=privacy, filmrun=__import__("backend.filmrun", fromlist=["x"]), castlock=__import__("backend.castlock", fromlist=["x"]),
              stacks=stacks, time=__import__("time"), JSONResponse=JSONResponse, **extra)
    for nm in names:
        node = _FUNCS[nm]; node.decorator_list = []
        exec(compile(ast.fix_missing_locations(ast.Module([node], [])), "app.py", "exec"), ns)
    return ns


from fastapi.responses import JSONResponse
SECRET = "SECRET-PROMPT-TEXT"


def _req(cookie=None): return types.SimpleNamespace(cookies={privacy.COOKIE: cookie} if cookie else {})


def _hiding_env(env):
    _wp.set_settings(hide_prompts=True); privacy.set_pin("1234")
    return _req(), _req(privacy.make_cookie())


def test_events_route_redacts_flagged_only(env):
    locked, unlocked = _hiding_env(env)
    ev = [{"t": 5, "level": "info", "msg": "quotes " + SECRET, "job": None, "quotes_prompt": True},
          {"t": 6, "level": "info", "msg": "loading model x", "job": None}]
    ns = _fns("events", _EVENTS=ev, _JOBS={}, _JOBS_LOCK=threading.Lock(), _job_hidden=lambda *a: False,
              FILM=types.SimpleNamespace(hidden_jobs=lambda un: set()))
    msgs = [e["msg"] for e in ns["events"](locked)["events"]]
    assert msgs == ["rewrote the prompt", "loading model x"]
    assert SECRET not in str(ns["events"](locked))
    assert [e["msg"] for e in ns["events"](unlocked)["events"]] == ["quotes " + SECRET, "loading model x"]


def test_events_stack_blanking_comes_first(env):
    locked, unlocked = _hiding_env(env)
    ev = [{"t": 5, "level": "info", "msg": "x " + SECRET, "job": "j1", "quotes_prompt": True}]
    ns = _fns("events", _EVENTS=ev, _JOBS={"j1": {"id": "j1"}}, _JOBS_LOCK=threading.Lock(), _job_hidden=lambda *a: True,
              FILM=types.SimpleNamespace(hidden_jobs=lambda un: set()))
    assert ns["events"](unlocked)["events"][0]["msg"] == "(hidden)"   # the Troubleshooting unlock never opens a stack
    assert ns["events"](locked)["events"][0]["msg"] == "(hidden)"


def _job():
    return {"id": "j1", "kind": "image", "status": "done", "prompt": SECRET, "negative": SECRET, "sent": {"prompt": SECRET}, "file": "a.png",
            "started": 1, "model": "m", "error": None}


def test_jobs_route_redacts(env):
    locked, unlocked = _hiding_env(env)
    running = dict(_job(), id="j2", status="running")
    ns = _fns("jobs", _JOBS={"j1": _job(), "j2": running}, _JOBS_LOCK=threading.Lock(), _job_hidden=lambda *a: False,
              FILM=types.SimpleNamespace(hidden_jobs=lambda un: set()), _prog={}, _gpu=types.SimpleNamespace(locked=lambda: False),
              _sys=lambda: {}, _hib_state=lambda: {}, _BOOT=0, _LLM_KINDS=())
    out = ns["jobs"](locked)
    assert SECRET not in str(out)
    assert out["recent"][0]["prompts_hidden"] and out["running"][0]["prompts_hidden"] and out["recent"][0]["file"] == "a.png"
    assert SECRET in str(ns["jobs"](unlocked))


def test_jobs_blanked_stays_blank_when_unlocked(env):
    locked, unlocked = _hiding_env(env)
    ns = _fns("jobs", _JOBS={"j1": _job()}, _JOBS_LOCK=threading.Lock(), _job_hidden=lambda *a: True,
              FILM=types.SimpleNamespace(hidden_jobs=lambda un: set()), _prog={}, _gpu=types.SimpleNamespace(locked=lambda: False),
              _sys=lambda: {}, _hib_state=lambda: {}, _BOOT=0, _LLM_KINDS=())
    r = ns["jobs"](unlocked)["recent"][0]
    assert r["prompt"] == "" and r["file"] is None and r["hidden"]


def test_library_route_redacts(env):
    locked, unlocked = _hiding_env(env)
    items = [{"file": "a.png", "kind": "image", "prompt": SECRET, "model": "m"}]
    ns = _fns("library", _lib_items=lambda: items)
    out = ns["library"](locked)
    assert out["items"][0]["prompt"] == "" and out["items"][0]["file"] == "a.png" and SECRET not in str(out)
    assert ns["library"](unlocked)["items"][0]["prompt"] == SECRET


def _run(rid="r1", kind="film"):
    run = {"id": rid, "kind": kind, "status": "done", "job": "film-" + rid, "title": "T", "draft": [{"prompt": SECRET}], "then": {"x": SECRET},
           "beats": [{"prompt": SECRET, "motion": SECRET, "line": "plain line", "sent_image": {"prompt": SECRET}, "state": "done"}],
           "lock": {"characters": [{"states": [{"id": "s", "desc": SECRET}]}]}}
    return run


def _film_ns(*names, runs, **extra):
    store = types.SimpleNamespace(all=lambda: list(runs.values()), get=lambda rid: runs.get(rid))
    return _fns(*names, FILM=store, _film_visible=lambda x, req: True, _film_public=lambda x: __import__("copy").deepcopy(x), **extra)


def test_film_run_routes_redact(env):
    locked, unlocked = _hiding_env(env)
    runs = {"r1": _run()}
    ns = _film_ns("film_runs", "film_run_get", runs=runs)
    for out in (ns["film_runs"](locked), ns["film_run_get"]("r1", locked)):
        assert SECRET not in str(out)
    one = ns["film_run_get"]("r1", locked)["run"]
    assert one["title"] == "T" and one["beats"][0]["line"] == "plain line" and one["prompts_hidden"] is True
    assert SECRET in str(ns["film_runs"](unlocked)) and SECRET in str(ns["film_run_get"]("r1", unlocked))


def test_lock_get_route_redacts(env):
    locked, unlocked = _hiding_env(env)
    lock = _run("l1", "lock"); lock["status"] = "done"
    lock["beats"] = [{"desc": SECRET, "change": SECRET, "state": "s", "cast_index": 0, "views": []}]
    lock["flags"] = [{"id": "f", "reason": "uses " + SECRET}]
    runs = {"l1": lock}
    ns = _film_ns("film_lock_get", "_lock_get", "_lock_out", runs=runs)
    out = ns["film_lock_get"]("l1", locked)
    assert SECRET not in str(out) and out["id"] == "l1" and out["status"] == "done"
    assert SECRET in str(ns["film_lock_get"]("l1", unlocked))


def test_not_hiding_when_switch_off(env):
    locked, _ = _hiding_env(env)
    _wp.set_settings(hide_prompts=False)   # (set directly: the 403 gate is the route's, tested above)
    ns = _fns("library", _lib_items=lambda: [{"file": "a.png", "kind": "image", "prompt": SECRET}])
    assert ns["library"](locked)["items"][0]["prompt"] == SECRET


# ---- error strings ---------------------------------------------------------------------------------------------------
def test_scrub_error_hides_quoted_prompt_only_when_hiding(env):
    locked, unlocked = _hiding_env(env)
    err = f"rewrite: ValueError: could not parse {SECRET} here"
    assert privacy.scrub_error(err, locked, SECRET) == "failed (details hidden: unlock Troubleshooting)"
    assert privacy.scrub_error(err, unlocked, SECRET) == err
    plain = "writer: ConnectionError: refused"
    assert privacy.scrub_error(plain, locked, SECRET, "", None) == plain
    assert privacy.scrub_error(err, None, SECRET) == err   # an internal call without a request is not an exit
    assert privacy.scrub_error(err, locked, ["x", {"a": SECRET}]) .startswith("failed (details hidden")   # nested request fields


def test_writer_routes_scrub_their_errors():
    for name in ("write", "direct", "rewrite", "evolve_seed", "evolve_next"):
        seg = ast.get_source_segment(_SRC["app.py"], _FUNCS[name])
        assert "privacy.scrub_error(" in seg, name
        assert any(a.arg == "request" for a in _FUNCS[name].args.args), name


def test_tracked_still_finds_r_with_request_param():
    import inspect
    seg = ast.get_source_segment(_SRC["app.py"], _FUNCS["_tracked"])
    assert 'k.get("r", a[0] if a else None)' in seg   # FastAPI passes r= by keyword; an added request param does not change that
    for name in ("write", "direct", "rewrite", "evolve_seed"):
        assert _FUNCS[name].args.args[0].arg == "r"


# ---- fix round 1: failure text, server log ---------------------------------------------------------------------------
def test_job_close_flags_error_event_and_jobs_neutralise_error(env):
    seg = ast.get_source_segment(_SRC["app.py"], _FUNCS["_job_close"])
    assert "quotes_prompt=bool(error) and not _neutral_error(error)" in seg
    locked, unlocked = _hiding_env(env)
    bad = dict(_job(), id="j9", status="error", error=f"ValueError: bad {SECRET}")
    ok_cancel = dict(_job(), id="j8", status="cancelled", error="cancelled by you")
    ns = _fns("jobs", "_neutral_error", _JOBS={"j9": bad, "j8": ok_cancel}, _JOBS_LOCK=threading.Lock(), _job_hidden=lambda *a: False,
              FILM=types.SimpleNamespace(hidden_jobs=lambda un: set()), _prog={}, _gpu=types.SimpleNamespace(locked=lambda: False),
              _sys=lambda: {}, _hib_state=lambda: {}, _BOOT=0, _LLM_KINDS=(), NEUTRAL_ERRORS=("cancelled by you", "the server stopped while this was running"))
    out = ns["jobs"](locked)
    assert SECRET not in str(out)
    errs = {j["id"]: j["error"] for j in out["recent"]}
    assert errs["j9"] == privacy.HIDDEN_ERROR and errs["j8"] == "cancelled by you"
    assert SECRET in str(ns["jobs"](unlocked))
    # the matching event, as _job_close writes it
    ev = [{"t": 1, "level": "error", "msg": f"image FAILED after 3s: ValueError: bad {SECRET}", "job": None, "quotes_prompt": True}]
    e = _fns("events", _EVENTS=ev, _JOBS={}, _JOBS_LOCK=threading.Lock(), _job_hidden=lambda *a: False, FILM=types.SimpleNamespace(hidden_jobs=lambda un: set()))
    assert SECRET not in str(e["events"](locked)) and SECRET in str(e["events"](unlocked))


def test_replay_regex_marks_job_failures():
    rx = next(__import__("re").compile(ln.split("re.compile(", 1)[1].rsplit(")", 1)[0].strip().lstrip("r").strip('"'))
              for ln in _SRC["app.py"].splitlines() if ln.startswith("_QUOTING_RX"))
    assert rx.search("image FAILED after 12s: ValueError: x") and not rx.search("image finished after 12s: a.png")


def test_box_logs_locked_returns_neutral(env, tmp_path, monkeypatch):
    from backend import box
    log = tmp_path / "server.log"; log.write_text(f"Traceback ... {SECRET}\n")
    monkeypatch.setattr(box, "LOG", str(log))
    locked, unlocked = _hiding_env(env)
    r = box.logs(locked)
    assert r == {"ok": False, "error": "unlock Troubleshooting to read the server log"} and SECRET not in str(r)
    assert SECRET in str(box.logs(unlocked))
    _wp.set_settings(hide_prompts=False)
    assert SECRET in str(box.logs(locked))


# ---- fix round 1b: run / beat step errors ----------------------------------------------------------------------------
def test_run_errors_hidden_when_locked(env):
    from backend import filmrun
    assert filmrun.HIDDEN_ERROR == privacy.HIDDEN_ERROR
    locked, unlocked = _hiding_env(env)
    run = _run(); run["error"] = "x " + SECRET
    run["beats"][0]["error"] = "y " + SECRET
    run["beats"].append({"state": "error", "error": "cancelled by you", "anchors": [{"error": "a " + SECRET}], "parts": [{"error": "p " + SECRET}]})
    ns = _film_ns("film_run_get", runs={"r1": run})
    out = ns["film_run_get"]("r1", locked)
    assert SECRET not in str(out)
    assert out["run"]["error"] == privacy.HIDDEN_ERROR and out["run"]["beats"][1]["error"] == "cancelled by you"
    assert SECRET in str(ns["film_run_get"]("r1", unlocked))


# ==== omt-show Task 5: Again by job id =====================================================================================
import random as _rnd_mod
from backend import again as _again


def test_again_body_new_seed_no_job():
    req = {"repo_id": "m", "prompt": "a cat", "seed": 7, "job": "img-1", "prompt_ref": "r1", "negative_prompt_ref": "r2", "steps": 30}
    a = _again.again_body(req, rnd=_rnd_mod.Random(1)); b = _again.again_body(req, rnd=_rnd_mod.Random(2))
    assert "job" not in a and not any(k.endswith("_ref") for k in a)
    assert a["prompt"] == "a cat" and a["steps"] == 30 and a["repo_id"] == "m"
    assert a["seed"] != 7 and a["seed"] != b["seed"] and isinstance(a["seed"], int) and 0 <= a["seed"] < 2 ** 31
    assert req["seed"] == 7 and "job" in req   # the stored request is untouched
    assert _again.again_body({"seed": None, "prompt": "x"})["seed"] is None   # None = the handler draws one itself
    assert "seed" not in _again.again_body({"prompt": "x"})


def test_again_snapshot_drops_refs_job_and_big_values():
    s = _again.snapshot({"prompt": "p", "prompt_ref": "r", "motion_ref": None, "job": "x", "seed": 3, "w": 512})
    assert s == {"prompt": "p", "seed": 3, "w": 512}
    assert _again.snapshot({"prompt": "p", "init_image": "data:image/png;base64,AAAA"}) is None
    assert _again.snapshot({"prompt": "p", "reference_images": ["a.png", "x" * 5000]}) is None
    assert _again.snapshot({"prompt": "p", "reference_images": ["/out/a.png"]}) is not None


def test_again_route_present():
    assert "jobs_again" in _FUNCS
    fn = _FUNCS["jobs_again"]
    seg = ast.get_source_segment(_SRC["app.py"], fn)
    assert any(a.arg == "request" for a in fn.args.args) and fn.args.args[0].arg == "jid"
    assert '@app.post("/api/jobs/{jid}/again")' in _SRC["app.py"]   # (decorators are cleared on the shared node once _fns ran)
    assert "_job_hidden(" in seg and "this kind can't be repeated" in seg and "no such job" in seg
    assert "again.register(_AGAIN" in ast.get_source_segment(_SRC["app.py"], _FUNCS["_tracked"])
    assert "again.snapshot" in ast.get_source_segment(_SRC["app.py"], _FUNCS["_job_open"])


def test_req_redacted():
    from backend import filmrun
    j = dict(_job(), req={"prompt": SECRET, "seed": 1})
    assert SECRET not in str(filmrun.redact_job(j)) and filmrun.redact_job(j)["req"] in ("", None, {}, [])


def _again_env(env, hidden=lambda *a: False):
    from pydantic import BaseModel
    import functools, inspect, json
    from backend import promptrefs
    ns = _fns("_tracked", "_job_open", "_job_close", "_job_hidden", "_resolve_req", "_neutral_error", "jobs_again",
              functools=functools, inspect=inspect, json=json, BaseModel=BaseModel, promptrefs=promptrefs, again=_again,
              _AGAIN={}, _JOBS={}, _JOBS_LOCK=threading.RLock(), _jobs_save=lambda: None, _event=lambda *a, **k: None,
              _LAST_ACT=[0], _CANCEL=set(), _lib_add=lambda **k: None, _LLM_KINDS=("write",), WRITER_MODEL="w",
              NO_PROMPT="no prompt", _NEEDS_PROMPT=("image", "video"), NEUTRAL_ERRORS=("cancelled by you",),
              FILM=types.SimpleNamespace(hidden_jobs=lambda un, **k: set()), threading=threading, os=os,
              types=types, __builtins__=__builtins__)
    ns["_job_hidden"] = hidden
    return ns


def _again_app(ns):
    app = FastAPI(); app.post("/api/jobs/{jid}/again")(ns["jobs_again"]); return TestClient(app)


def test_again_replays_with_new_id_and_seed(env):
    from pydantic import BaseModel
    from fastapi import Request
    calls = []

    class Req(BaseModel):
        prompt: str = ""; prompt_ref: str | None = None; seed: int = 101; job: str | None = None; init_image: str | None = None

    ns = _again_env(env)

    def image(r: Req, request: Request = None):
        calls.append(r.model_dump()); return {"ok": True, "file": "a.png", "seed": r.seed}
    ns["Request"] = Request
    ns["image"] = ns["_tracked"]("image")(image)
    assert ns["_AGAIN"]["image"][1] is Req
    c = _again_app(ns)
    first = ns["image"](Req(prompt="a red hat", seed=5), None)
    jid = next(iter(ns["_JOBS"]))
    assert ns["_JOBS"][jid]["req"] == {"prompt": "a red hat", "seed": 5, "init_image": None}
    r = c.post(f"/api/jobs/{jid}/again")
    assert r.status_code == 200 and r.json()["ok"] and r.json()["job"] != jid and r.json()["job"] in ns["_JOBS"]
    assert calls[1]["prompt"] == "a red hat" and calls[1]["seed"] != 5 and calls[1]["job"] == r.json()["job"]
    assert ns["_JOBS"][r.json()["job"]]["req"]["prompt"] == "a red hat"


def test_again_takes_the_page_job_id(env):
    """Task 13: Again with ?job=<id> opens the new job under the page's id (the mini show follows it from its first step);
    an id that exists already or is not a plain short id is ignored and the server picks one."""
    from pydantic import BaseModel
    from fastapi import Request

    class Req(BaseModel):
        prompt: str = ""; seed: int = 1; job: str | None = None
    ns = _again_env(env); ns["Request"] = Request
    def image(r: Req, request: Request = None): return {"ok": True, "file": "a.png"}
    ns["image"] = ns["_tracked"]("image")(image)
    c = _again_app(ns)
    ns["image"](Req(prompt="p", seed=3), None)
    jid = next(iter(ns["_JOBS"]))
    r = c.post(f"/api/jobs/{jid}/again?job=ima-424242")
    assert r.status_code == 200 and r.json()["job"] == "ima-424242" and "ima-424242" in ns["_JOBS"]
    n = len(ns["_JOBS"])
    r2 = c.post(f"/api/jobs/{jid}/again?job=ima-424242")   # taken now: refused, no job made, no id echoed
    assert r2.status_code == 409 and "job" not in r2.json() and len(ns["_JOBS"]) == n
    r3 = c.post(f"/api/jobs/{jid}/again?job=../etc")
    assert r3.status_code == 409 and len(ns["_JOBS"]) == n
    r4 = c.post(f"/api/jobs/{jid}/again")                  # no ?job=: the server picks one, as before
    assert r4.status_code == 200 and r4.json()["job"] not in (jid, "ima-424242")


def test_job_open_never_takes_over_an_id(env):
    """Fix round 1: a request naming an existing job's id (a hidden running job, say) gets a server id instead, the old
    record is untouched, and the response says which id was used. The server's own film re-open keeps its umbrella id."""
    from pydantic import BaseModel
    from fastapi import Request

    class Req(BaseModel):
        prompt: str = ""; job: str | None = None
    ns = _again_env(env); ns["Request"] = Request
    seen = []
    def image(r: Req, request: Request = None): seen.append(r.job); return {"ok": True, "file": "b.png"}
    ns["image"] = ns["_tracked"]("image")(image)
    ns["_JOBS"]["victim"] = dict(id="victim", kind="image", status="running", prompt="HIDDEN", stack="s1")
    out = ns["image"](Req(prompt="mine", job="victim"), None)
    assert ns["_JOBS"]["victim"] == dict(id="victim", kind="image", status="running", prompt="HIDDEN", stack="s1")
    assert out["job"] != "victim" and out["job"] in ns["_JOBS"] and seen == [out["job"]]
    assert ns["_JOBS"][out["job"]]["prompt"] == "mine"
    fresh = ns["image"](Req(prompt="x", job="ima-777"), None)       # a free id is used as given
    assert fresh["job"] == "ima-777"
    ns["_JOBS"]["film-ab12"] = dict(id="film-ab12", kind="film", status="cancelled")
    assert ns["_job_open"]("film", types.SimpleNamespace(job="film-ab12"), reuse=True) == "film-ab12"
    src = ast.get_source_segment(_SRC["app.py"], _FUNCS["_film_job_open"])
    assert "reuse=True" in src


def test_again_refusals(env):
    from pydantic import BaseModel
    from fastapi import Request

    class Req(BaseModel):
        prompt: str = ""; job: str | None = None; init_image: str | None = None
    ns = _again_env(env); ns["Request"] = Request
    def typed(r: Req): return {"ok": True, "file": "a.png"}
    ns["typed"] = ns["_tracked"]("image")(typed)
    ns["plain"] = ns["_tracked"]("fable")(lambda r, request=None, names=None: {"ok": True})
    assert "fable" not in ns["_AGAIN"]
    c = _again_app(ns)
    assert c.post("/api/jobs/nope/again").status_code == 404 and c.post("/api/jobs/nope/again").json() == {"ok": False, "error": "no such job"}
    ns["typed"](Req(prompt="x", init_image="data:image/png;base64," + "A" * 10))   # big: no req stored
    big = next(iter(ns["_JOBS"]))
    assert "req" not in ns["_JOBS"][big] or ns["_JOBS"][big]["req"] is None
    r = c.post(f"/api/jobs/{big}/again"); assert r.status_code == 409 and r.json()["error"] == "this kind can't be repeated"
    ns["_JOBS"]["old"] = dict(id="old", kind="image", status="done")   # older job without req
    assert c.post("/api/jobs/old/again").status_code == 409
    ns["_JOBS"]["f1"] = dict(id="f1", kind="fable", status="done", req={"a": 1})
    assert c.post("/api/jobs/f1/again").status_code == 409
    ns2 = _again_env(env, hidden=lambda *a: True); ns2["_JOBS"]["h"] = dict(id="h", kind="image", status="done", req={"prompt": "x"})
    assert _again_app(ns2).post("/api/jobs/h/again").status_code == 404


def test_blank_job_clears_req_even_when_unlocked(env):
    from backend import filmrun
    j = dict(_job(), req={"prompt": "REQ-ONLY-TEXT", "negative_prompt": "REQ-ONLY-TEXT", "stack": "s"})
    assert filmrun.blank_job(j)["req"] is None
    locked, unlocked = _hiding_env(env)
    ns = _fns("jobs", _JOBS={"j1": j}, _JOBS_LOCK=threading.Lock(), _job_hidden=lambda *a: True,
              FILM=types.SimpleNamespace(hidden_jobs=lambda un: set()), _prog={}, _gpu=types.SimpleNamespace(locked=lambda: False),
              _sys=lambda: {}, _hib_state=lambda: {}, _BOOT=0, _LLM_KINDS=())
    for who in (locked, unlocked):
        out = ns["jobs"](who)
        assert "REQ-ONLY-TEXT" not in str(out) and "req" not in out["recent"][0] and out["recent"][0]["repeatable"] is False


def test_jobs_strip_req_and_flag_repeatable(env):
    locked, unlocked = _hiding_env(env)
    ok = dict(_job(), id="a", kind="image", req={"prompt": SECRET})
    noreq = dict(_job(), id="b", kind="image")
    other = dict(_job(), id="c", kind="fable", req={"prompt": SECRET})
    ambiguous = dict(_job(), id="d", kind="write", req={"prompt": SECRET})
    ns = _fns("jobs", _JOBS={x["id"]: x for x in (ok, noreq, other, ambiguous)}, _JOBS_LOCK=threading.Lock(), _job_hidden=lambda *a: False,
              FILM=types.SimpleNamespace(hidden_jobs=lambda un: set()), _prog={}, _gpu=types.SimpleNamespace(locked=lambda: False),
              _sys=lambda: {}, _hib_state=lambda: {}, _BOOT=0, _LLM_KINDS=(), _AGAIN={"image": (print, dict), "write": None})
    for who in (locked, unlocked):
        rec = {j["id"]: j for j in ns["jobs"](who)["recent"]}
        assert all("req" not in j for j in rec.values())
        assert [rec[k]["repeatable"] for k in "abcd"] == [True, False, False, False]
        assert SECRET not in str(rec) or who is unlocked
    assert "req" in ok   # the stored job keeps it


# ==== Task 8: the pages send references; prompts and "what was sent" appear only when unlocked =======================
import re as _re8

_FE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "frontend")


def _fe(name):
    with open(os.path.join(_FE, name), encoding="utf-8") as f: return f.read()


GATE = "OMTPriv.unlocked"
_ESC_PROMPT = _re8.compile(r"esc\((?:[^()]|\([^()]*\))*(?:prompt|sent|negative|motion|changed)")   # esc( ... prompt/sent/... ) with one level of nested parens


def test_pages_gate_sent_on_unlock():
    """Every place a page renders prompt text, or the "what was sent" panel, is guarded by the Troubleshooting unlock."""
    for name in ("app.js", "library.js", "activity.js"):
        for i, line in enumerate(_fe(name).splitlines(), 1):
            if _ESC_PROMPT.search(line): assert GATE in line, f"{name}:{i} renders a prompt without the unlock guard"
    # show.js (the film show; production.js is retired) is gated per block: outside its unlocked-only block nothing renders a prompt
    _sh = _fe("show.js")
    _out = _sh[:_sh.index("/* unlocked-only */")] + _sh[_sh.index("/* end unlocked-only */"):]
    for i, line in enumerate(_out.splitlines(), 1):
        assert not _ESC_PROMPT.search(line), f"show.js renders a prompt outside the unlocked-only block: {line.strip()[:80]}"
    app = _fe("app.js")
    d = next(l for l in app.splitlines() if "const sentHtml=" in l)
    assert GATE in d, "sentHtml must render nothing while locked"
    # the show's "What was sent" lives only in its unlocked-only block, gated on the unlock (production.js is retired)
    show = _fe("show.js")
    blk = show[show.index("/* unlocked-only */"):show.index("/* end unlocked-only */")]
    assert "What was sent" in blk and GATE in blk and "What was sent" not in show.replace(blk, "")
    # Task 9: the film beat editor's Scene / Motion boxes render only when unlocked or for the beat's own (typed, not held) words
    for f in ("prompt", "motion"):
        box = next(l for l in app.splitlines() if f'data-f="{f}"' in l and "<textarea" in l)
        assert GATE in box and "!x.written" in box and f'blank(x,"{f}")' in box and f'own(x,"{f}")' in box, f"film beat {f} box is not gated"
    sent = next(l for l in app.splitlines() if "still sent as" in l)
    assert GATE in sent, "the film 'still sent as' hint must render nothing while locked"
    run = next(l for l in app.splitlines() if "j.prompt.slice(0,180)" in l)   # the Running page's prompt quote
    assert GATE in run
    act = _fe("activity.js")
    assert "const hidden=j=>!!j.hidden;" in act, "activity: hidden uses j.hidden only (a blank prompt is not a hidden job)"
    assert "Hide prompts from all pages (unlock in Troubleshooting to see them)" in _fe("writers.js")
    assert '["wp_hideprompts","hide_prompts",' in _fe("writers.js")


def test_priv_js_shape():
    src = _fe("priv.js")
    assert "window.OMTPriv" in src and "/api/debug/state" in src and '"omt:priv"' in src
    for k in ("unlocked:false", "hiding:true", "P.refresh=", "P.setRef=", "P.clearRef=", "P.ref=", "P.field=", "P.compose=", "P.libRef="):
        assert k in src, k
    assert "✨ rewritten — sent as written" in src
    html = _fe("index.html")
    assert html.index("/static/priv.js") < html.index("/static/app.js"), "priv.js must load before app.js"
    assert "410" in src, "an expired reference is dropped from its box"


def test_rewrite_keeps_users_words_and_holds_the_ref():
    src = _fe("rewrite.js")
    assert "text_ref" in src and "r.ref" in src and "OMTPriv.setRef(" in src
    assert "r.refs" in src   # the 3-option popover works from references too


def test_submits_send_refs():
    app = _fe("app.js")
    for box in ("#im_prompt", "#im_neg", "#rx_what", "#op_desc", "#op_style", "#op_avoid"):
        assert any(f'OMTPriv.{fn}($("{box}")' in app for fn in ("field", "part", "ref")), box
    assert "prompt_ref" in app and "OMTPriv.libRef(snd.item)" in app and "Prompt from a Library item" in app
    assert "/api/library/prompt_ref" in _fe("priv.js")
    assert "/api/prompt_ref/compose" in _fe("priv.js")


def test_box_logs_show_the_server_message():
    app = _fe("app.js")
    k = app.index("/api/box/logs")
    assert "l.ok" in app[k:k + 400] and "l.error" in app[k:k + 400]


def test_library_search_and_send():
    lib = _fe("library.js")
    hit = next(l for l in lib.splitlines() if "hit=it=>" in l)
    for k in ("it.file", "it.model", "stackNames("):
        assert k in hit, k
    assert "/api/library/prompt_ref" in lib or "OMTPriv.libRef" in lib
    assert "item:it.file" in lib   # Send to Image with no visible prompt hands over the item, the Image page asks for a ref


def test_troubleshooting_section():
    w = _fe("writers.js")
    for k in ("/api/debug/pin", "/api/debug/unlock", "/api/debug/lock", "minutesLeft", "Troubleshooting"):
        assert k in w, k


def test_library_film_handoff_reports_a_failed_ref():
    """Fix round 1: To Film / Arrange -> Film must not hand over a beat with an empty prompt when the ref lookup fails."""
    lib = _fe("library.js")
    k = lib.index('if(a==="send-film")'); seg = lib[k:k + 900]
    assert "catch(e){ref=null;}" not in seg and "toast(" in seg[:seg.index("state.shots.push")]
    k = lib.index("async function toFilm("); seg = lib[k:k + 900]
    assert "catch(e){return asay(" in seg
    assert "throw new Error" in _fe("priv.js")[_fe("priv.js").index("P.libRefs="):][:300]


# ---- Task 9: film form and Cast Lock use title + line ----
def _seg_js(src, start, n=1500):
    k = src.index(start); return src[k:k + n]


def test_film_beat_shape_and_old_saves():
    """Beats are {title, line, prompt?, motion?, prompt_ref?, motion_ref?, seconds, ...}. Old saves (text prompt, no line)
    load with line "" and keep their text as typed; Library / Prompt Lab / Fable hand-offs keep their refs."""
    app = _fe("app.js")
    nb = _seg_js(app, "function fmBeat(", 700)
    assert 'line:String(x.line||"")' in nb and 'prompt:String(x.prompt||"")' in nb
    assert "prompt_ref" in nb and "motion_ref" in nb and "/^pr_/" in nb   # only real refs survive
    load = next(l for l in app.splitlines() if "function load()" in l or "state.shots=" in l and "s.shots" in l)
    assert "state.shots=(Array.isArray(s.shots)?s.shots:[]).map(fmBeat)" in app, "old saved beats go through fmBeat"
    imp = _seg_js(app, 'if(!hold&&snd&&snd.to==="film"', 800)
    assert "fmBeat(" in imp, "hand-off beats keep line / prompt_ref / motion_ref"
    assert 'line:"",prompt:"",motion:""' in app or "fmBeat({" in _seg_js(app, '$("#fm_add").onclick', 300)


def test_film_editor_title_line_and_replace_note():
    app = _fe("app.js")
    ed = _seg_js(app, "const drawShots=", 4000)
    assert 'data-f="title"' in ed and 'data-f="line"' in ed
    assert "Your words now replace the written prompt" in app
    k = app.index('if(f==="line")'); seg = app[k:k + 700]
    for want in ("delete x.prompt_ref", "delete x.motion_ref", "x.prompt=x.line", "x.written", "x.written=false"):
        assert want in seg, want
    assert "const blank=(x,f)=>" in app


def test_film_bodies_send_refs():
    app = _fe("app.js")
    assert "const fmRefs=x=>" in app
    run = next(l for l in app.splitlines() if "beats:state.shots.map(" in l)
    assert "fmRefs(x)" in run, "the run body sends each beat's refs"
    draft = next(l for l in app.splitlines() if "body.draft=" in l)
    assert "fmRefs(x)" in draft and "scene:" not in draft, "the upgrade draft sends refs (as prompt, so the server's ref wins)"
    d = _seg_js(app, "const direct=async", 2500)
    assert 'OMTPriv.field($("#fm_idea"),"idea")' in d and 'OMTPriv.field($("#fm_style"),"style")' in d
    assert "prompt_ref:x.prompt_ref" in d and "line:" in d
    # single-beat still / clip / sound pass the held text on
    assert "const fmPf=" in app
    sb = _seg_js(app, "const stillBody=", 300); cb = _seg_js(app, "const clipBody=", 700)
    assert "fmPf(" in sb and "fmPf(" in cb
    lab = _seg_js(app, "const refLabel=", 600)
    assert "prompt_ref" in lab and "/api/film/label" in lab
    sfx = _seg_js(app, 'act==="sfx"', 300)
    assert "addSound(x.video,fmPf(" in sfx
    assert "fmSyncRefs()" in _seg_js(app, "const runBody=", 200), "a box's rewrite ref is read before a body is made"


def test_film_rules_check_and_expired_refs():
    app = _fe("app.js")
    rc = _seg_js(app, "const fmRulesOk=", 1200)
    assert "OMTPriv.compose(" in rc and "prompt_ref" in rc and "c.issues&&c.issues.length" in rc
    st = _seg_js(app, "const startRun=", 1200)
    assert "fmRulesOk(" in st and "markExpired(" in st, "a 410 run start shows the message on the beats that hold the expired ref"
    me = _seg_js(app, "const markExpired=", 700)
    assert "410" in me and "fm_busy" in me


def test_castlock_sends_refs():
    cl = _fe("castlock.js")
    bb = next(l for l in cl.splitlines() if l.startswith("const beatsBody="))
    assert "prompt_ref" in bb and "motion_ref" in bb and "fmSyncRefs" in bb
    sig = next(l for l in cl.splitlines() if l.startswith("const sig="))
    assert "prompt_ref" in sig
    reuse = _seg_js(cl, "function canReusePlan(", 300)
    assert "recBlind" in reuse, "a lock record read while prompts are hidden has blank looks: never re-send it as the plan"
    assert "recBlind=" in _seg_js(cl, "function absorb(", 400)
    same = _seg_js(cl, "function sameLook(", 400)
    assert "desc_ref" in same


# ---- Task 9 fix round 1 ----
def test_written_beats_are_marked_where_they_arrive():
    """Only beats from the writer and the hand-offs are "written" (x.written): a user's own beat with an ✨ ref stays theirs."""
    app = _fe("app.js")
    assert "written:true" in _seg_js(app, "state.shots=r.beats.map(", 300), "writer beats"
    assert "written:true" in _seg_js(app, 'if(to==="film"){state.shots.push(', 300), "Prompt Lab -> Film"
    assert "written:true" in _seg_js(app, 'if(!hold&&snd&&snd.to==="film"', 800), "Library / Arrange / Fable hand-off"
    assert "written:true" in _seg_js(_fe("library.js"), 'const beat={title:"from Library"', 300), "Library viewer -> Film"
    nb = _seg_js(app, "function fmBeat(", 700)
    assert "written:!!x.written" in nb, "the flag survives saves; refs alone never make a beat written"
    assert "const written=x=>" not in app


def test_film_reads_held_text_when_unlocked():
    app = _fe("app.js")
    rd = _seg_js(app, "async function fmReadRefs(", 700)
    assert "/api/promptrefs/read" in rd and GATE in rd
    assert 'addEventListener("omt:priv"' in app and "FM_TEXT.clear()" in app, "the film beats redraw (and forget held text) when the unlock changes"
    cl = _fe("castlock.js")
    assert "fmReadRefs" in cl and 'addEventListener("omt:priv"' in cl
    d = next(l for l in cl.splitlines() if "cl-desc" in l)
    assert GATE in d, "look descriptions show only when unlocked"


def test_castlock_estimate_line_is_live_and_blind_comes_from_the_server():
    cl = _fe("castlock.js")
    for line in cl.splitlines():
        if "lk.est=d.estimate" in line:
            assert "//" not in line.split("lk.est=d.estimate")[0], "lk.est=d.estimate is inside a comment"
            break
    else: raise AssertionError("absorb no longer keeps the estimate")
    assert "lk.recBlind=!!d.prompts_hidden" in cl
    assert "recBlind:!!(window.OMTPriv" not in cl and "lk.recBlind=!!(window.OMTPriv" not in cl


def test_lock_replies_carry_the_hidden_marker():
    from backend import filmrun
    out = filmrun.redact_lock_out({"ok": True, "lock": {"characters": [{"states": [{"id": "c", "desc": "GREY TEE"}]}]}, "run": {"kind": "lock"}})
    assert out["prompts_hidden"] is True and out["lock"]["characters"][0]["states"][0]["desc"] == ""


# ---- Task 9 fix round 2 ----
def test_written_beat_fields_the_user_fills_stay_theirs():
    """Typing or ✨ into an empty box of a written beat makes that field the user's own: it stays visible while locked and the
    Story-line replace leaves it alone."""
    app = _fe("app.js")
    assert "const own=(x,f)=>!!(x.own&&x.own[f])" in app
    inp = _seg_js(app, 'el.oninput=()=>{const i=+el.dataset.i', 2200)
    assert "x.own={...(x.own||{}),[f]:true}" in inp, "typing in a beat box marks the field as the user's"
    sync = _seg_js(app, "function fmSyncRefs(", 600)
    assert "x.own={...(x.own||{}),[f]:true}" in sync and 'r!==x[f+"_ref"]' in sync, "a new ✨ ref marks the field (not the held ref put back)"
    k = app.index('if(f==="line")'); seg = app[k:k + 900]
    assert 'own(x,"prompt")' in seg and 'own(x,"motion")' in seg, "the line replace skips fields the user owns"
    note = next(l for l in app.splitlines() if "Written for you:" in l)
    assert "own(x," in note


def test_held_text_reads_stop_after_a_refusal():
    app = _fe("app.js")
    rd = _seg_js(app, "async function fmReadRefs(", 900)
    assert "403" in rd and "fmReadDenied" in rd
    pv = next(l for l in app.splitlines() if 'addEventListener("omt:priv"' in l)
    assert "fmReadDenied=false" in pv, "a new unlock state allows reading again"


# ---- Task 9b: Remember this device ----
YEAR = 365 * 86400


def _maxage(resp):
    import re as _re
    return int(_re.search(r"max-age=(\d+)", resp.headers["set-cookie"], _re.I).group(1))


def test_remember_sets_year_cookie(env):
    c = env
    assert c.post("/api/debug/pin", json={"pin": "1234"}).json()["ok"]
    r = c.post("/api/debug/unlock", json={"pin": "1234", "remember": True})
    assert r.json()["ok"]
    assert abs(_maxage(r) - YEAR) <= 5
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=lax" in r.headers["set-cookie"].lower()
    assert privacy.unlocked_from_cookie(c.cookies.get(privacy.COOKIE)) is True
    s = c.get("/api/debug/state").json()
    assert s["unlocked"] is True and s["remembered"] is True and s["minutes_left"] > 60 * 24 * 300


def test_default_unlock_still_30_minutes(env):
    c = env
    c.post("/api/debug/pin", json={"pin": "1234"})
    r = c.post("/api/debug/unlock", json={"pin": "1234"})
    assert _maxage(r) == privacy.COOKIE_MINUTES * 60 == 1800
    r2 = c.post("/api/debug/unlock", json={"pin": "1234", "remember": False})
    assert _maxage(r2) == 1800
    s = c.get("/api/debug/state").json()
    assert s["unlocked"] is True and s["remembered"] is False and 28 <= s["minutes_left"] <= 30


def test_state_remembered_false_when_locked(env):
    assert env.get("/api/debug/state").json()["remembered"] is False


def test_pin_change_voids_remembered_cookie(env):
    c = env
    c.post("/api/debug/pin", json={"pin": "1234"})
    c.post("/api/debug/unlock", json={"pin": "1234", "remember": True})
    assert c.get("/api/debug/state").json()["remembered"] is True
    assert c.post("/api/debug/pin", json={"pin": "5678", "old": "1234"}).json()["ok"]
    s = c.get("/api/debug/state").json()
    assert s["unlocked"] is False and s["remembered"] is False


def test_remember_checkbox_present():
    w = _fe("writers.js")
    assert "Remember this device (stays unlocked for a year; changing the PIN signs every device out)" in w
    assert "This device is remembered" in w and "Forget this device" in w
    assert "remember" in w and "remembered" in open(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "priv.js")).read()


# ---- final review fixes (omt-show, preshowF) ----
def test_hidden_error_wording_is_neutral():
    assert privacy.HIDDEN_ERROR == "failed (details hidden: unlock Troubleshooting)"
    assert "writer" not in privacy.HIDDEN_ERROR and "writer" not in _SRC["filmrun.py"].split("HIDDEN_ERROR = ", 1)[1].split("\n", 1)[0]


def test_troubleshooting_hint_mentions_remember_device():
    h = _fe("writers.js")
    assert "30 minutes" in h and "Remember this device" in h.split("Unlock to see", 1)[1].split("</div>", 1)[0]


def test_priv_js_starts_from_the_cached_state():
    src = _fe("priv.js")
    head = src.split("P.refresh=", 1)[0]
    assert "localStorage" in head and "omt_priv" in head and "hiding:true" in head   # default only when nothing cached
    assert 'localStorage.setItem("omt_priv"' in src.split("P.refresh=", 1)[1].split(".catch", 1)[0]


def test_locked_prompt_panel_offers_the_unlock():
    """The exact-prompt panel unlocks in place, through the same PIN route as the Troubleshooting card."""
    f = _fe("final.js")
    assert "Unlock to see the full prompt" in f and "/api/debug/unlock" in f and "Remember this device" in f
