"""Again by job id (omt-show Task 5): what a job keeps of its request, and how a replay is built from it. Pure (no torch)."""
import inspect, random, re, threading
from pydantic import BaseModel

LAST = threading.local()   # .id = the job this thread opened last (the replay reports it)

BIG = 4096   # a string longer than this (base64 images, data URLs) keeps the job file small: such a job is not repeatable


def too_big(v):
    """True if the value holds a data URL or a string over BIG chars anywhere inside it."""
    if isinstance(v, str): return len(v) > BIG or v.startswith("data:")
    if isinstance(v, dict): return any(too_big(x) for x in v.values())
    if isinstance(v, (list, tuple)): return any(too_big(x) for x in v)
    return False


def snapshot(dump):
    """The request as stored on its job: `dump` is model_dump() AFTER ref resolution. Drops `job` and every key ending in
    `_ref` (a replay never depends on an expired ref, and never trips the no-prompt check through model_fields_set).
    Returns None (the job is then not repeatable) if the request carries pictures or other big text."""
    if not isinstance(dump, dict): return None
    req = {k: v for k, v in dump.items() if k != "job" and not k.endswith("_ref")}
    return None if too_big(req) else req


def again_body(req, rnd=random):
    """The body to rebuild the request model from: no `job`, no `*_ref`, and a fresh random seed (R4: same request, new take).
    A seed that was None stays None (those handlers pick a random one themselves); a number becomes a new one."""
    body = {k: v for k, v in (req or {}).items() if k != "job" and not k.endswith("_ref")}
    if body.get("seed") is not None: body["seed"] = rnd.randrange(2 ** 31)
    return body


_JOB_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def client_job(v, taken):
    """The page's own id for the new job of an Again (omt-show Task 13: the mini panel follows that job from its first
    step). A short plain id that no job has yet, else None (the server then picks one, as before)."""
    if not isinstance(v, str) or not _JOB_RX.fullmatch(v) or ".." in v: return None
    return None if v in taken else v


def register(table, kind, w, fn):
    """Register a tracked endpoint for Again: table[kind] = (w, request model), the model being the first parameter's
    annotation. A function without a pydantic model there is not repeatable; two endpoints sharing one kind (write, evolve)
    would be ambiguous, so neither is (table[kind] = None)."""
    try:
        prm = next(iter(inspect.signature(fn).parameters.values()), None)
        model = prm.annotation if prm is not None else None
        if isinstance(model, str): model = eval(model, fn.__globals__)
    except Exception: model = None
    if kind in table: table[kind] = None
    elif isinstance(model, type) and issubclass(model, BaseModel): table[kind] = (w, model)
