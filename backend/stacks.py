"""Stacks: named groups of library files (model / rend / cast), with lock, PIN-hide and rip.

Torch-free on purpose so it can be unit-tested fast. app.py owns the file-moving
parts (drop -> trash); this module owns storage, the unlock cookie and the API.
"""
import copy, hashlib, hmac, json, logging, os, re, secrets, shutil, tempfile, threading, time, uuid, zipfile
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr
from starlette.background import BackgroundTask

TYPES = ("model", "rend", "cast")
CAST_MAX = 4
FIELDS = ("name", "cover", "color", "smoked", "locked")
COOKIE = "omt_unlock"
COOKIE_MINUTES = 30
NOTE_MAX = 4000   # characters in one prompt note

log = logging.getLogger("omt.stacks")
STORE = None
OUT_DIR = None
_SECRET_PATH = None
_secret_cache = None


def _hash_pin(pin, salt):
    return hashlib.scrypt(str(pin).encode(), salt=salt, n=2**14, r=8, p=1).hex()


class Store:
    def __init__(self, path):
        self.path = path
        self._lock = threading.RLock()
        self._stacks = []
        self._notes = {}   # "note:<uuid>" -> text, for the note items in rend stacks
        self._broken = None
        try:
            with open(path) as f:
                d = json.load(f); self._stacks = d["stacks"]; self._notes = d.get("notes") or {}
        except FileNotFoundError: pass
        except (ValueError, KeyError, TypeError) as e:
            # never overwrite a store we could not read: keep a copy, serve empty, refuse writes
            bak = f"{path}.corrupt-{int(time.time())}"
            shutil.copy2(path, bak)
            self._broken = f"{path} is unreadable ({e!r}); copy kept at {bak}"
            log.error("stacks store corrupt: %s", self._broken)

    def _save(self):
        if self._broken: raise RuntimeError(self._broken)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f: json.dump({"stacks": self._stacks, "notes": self._notes}, f)
        os.replace(tmp, self.path)

    def _find(self, sid):
        for st in self._stacks:
            if st["id"] == sid: return st
        raise KeyError(sid)

    @staticmethod
    def _merge(items, files, kind):
        out = list(items)
        for f in files:
            if f not in out: out.append(f)
        if kind == "cast" and len(out) > CAST_MAX: raise ValueError(f"cast holds {CAST_MAX}")
        return out

    def all(self):
        with self._lock: return copy.deepcopy(self._stacks)

    def get(self, sid):
        with self._lock:
            try: return copy.deepcopy(self._find(sid))
            except KeyError: return None

    def create(self, name, type, items=()):
        with self._lock:
            if type not in TYPES: raise ValueError(f"type must be one of {', '.join(TYPES)}")
            if type == "cast" and any(s["type"] == "cast" for s in self._stacks):
                raise ValueError("there is only one cast stack")
            st = dict(id=secrets.token_hex(4), name=name or type.capitalize(), type=type,
                      items=self._merge([], items, type), cover=None, color=None,
                      smoked=False, locked=False, pin=None, created=time.time())
            self._stacks.append(st); self._save()
            return copy.deepcopy(st)

    def update(self, sid, **fields):
        with self._lock:
            st = self._find(sid)
            bad = set(fields) - set(FIELDS)
            if bad: raise ValueError("cannot set " + ", ".join(sorted(bad)))
            if fields.get("cover") is not None and (fields["cover"] not in st["items"] or str(fields["cover"]).startswith("note:")):
                raise ValueError("cover must be one of the stack's files")
            st.update(fields); self._save()
            return copy.deepcopy(st)

    def add(self, sid, files):
        with self._lock:
            st = self._find(sid)
            st["items"] = self._merge(st["items"], files, st["type"]); self._save()
            return copy.deepcopy(st)

    def remove(self, sid, files):
        with self._lock:
            st = self._find(sid)
            if st["locked"]: raise PermissionError(f"stack '{st['name']}' is locked")
            st["items"] = [f for f in st["items"] if f not in set(files)]
            if st["cover"] in files: st["cover"] = None
            self._gc_notes(); self._save()
            return copy.deepcopy(st)

    # ---- notes: prompt text kept as "note:<uuid>" items in rend stacks ----
    def _gc_notes(self):
        used = {f for s in self._stacks for f in s["items"]}
        for k in [k for k in self._notes if k not in used]: del self._notes[k]

    def notes_for(self, items):
        with self._lock: return {f: self._notes[f] for f in items if f in self._notes}

    def add_note(self, sid, text):
        text = (text or "").strip()
        if not text: raise ValueError("a note needs some text")
        if len(text) > NOTE_MAX: raise ValueError(f"a note holds at most {NOTE_MAX} characters")
        with self._lock:
            st = self._find(sid)
            if st["type"] != "rend": raise ValueError("notes go in rend stacks")
            nid = "note:" + uuid.uuid4().hex
            self._notes[nid] = text; st["items"].append(nid); self._save()
            return nid

    def update_note(self, sid, nid, text):
        text = (text or "").strip()
        if not text: raise ValueError("a note needs some text")
        if len(text) > NOTE_MAX: raise ValueError(f"a note holds at most {NOTE_MAX} characters")
        with self._lock:
            st = self._find(sid)
            if nid not in st["items"] or nid not in self._notes: raise KeyError(nid)
            self._notes[nid] = text; self._save()

    def set_pin(self, sid, pin):
        with self._lock:
            st = self._find(sid)
            if pin:
                salt = os.urandom(16)
                st["pin"] = dict(salt=salt.hex(), hash=_hash_pin(pin, salt))
            else: st["pin"] = None
            st["pin_ver"] = int(st.get("pin_ver") or 0) + 1   # unlock cookies name this version: a PIN change voids them
            self._save()

    def pin_ver(self, sid):
        with self._lock:
            try: return int(self._find(sid).get("pin_ver") or 0)
            except KeyError: return 0

    def check_pin(self, sid, pin):
        with self._lock:
            p = self._find(sid).get("pin")
        if not p: return False
        return hmac.compare_digest(_hash_pin(pin, bytes.fromhex(p["salt"])), p["hash"])

    def locked_files(self):
        with self._lock: return {f for s in self._stacks if s["locked"] for f in s["items"]}

    def locked_stack(self, file):
        """The first locked stack holding `file` (dict), or None."""
        with self._lock:
            return next((copy.deepcopy(s) for s in self._stacks if s["locked"] and file in s["items"]), None)

    def hidden_files(self):
        with self._lock: return {f for s in self._stacks if s["pin"] for f in s["items"]}

    def hidden_ids_for(self, file):
        with self._lock: return {s["id"] for s in self._stacks if s["pin"] and file in s["items"]}

    def drop(self, sid):
        """Delete the stack; return its files that are safe to trash (not held by another locked or hidden stack)."""
        with self._lock:
            st = self._find(sid)
            if st["locked"]: raise PermissionError(f"stack '{st['name']}' is locked")
            keep = {f for s in self._stacks if s is not st and (s["locked"] or s["pin"]) for f in s["items"]}
            self._stacks.remove(st); self._gc_notes(); self._save()
            return [f for f in st["items"] if f not in keep and not f.startswith("note:")]   # notes are not files

    def forget(self, file):
        with self._lock:
            hit = False
            for s in self._stacks:
                if file in s["items"]: s["items"].remove(file); hit = True
                if s["cover"] == file: s["cover"] = None; hit = True
            if hit: self._save()


# ---- unlock cookie: "id1:ver,id2:ver|expiry|hmac" (ver = the stack's pin_ver when it was unlocked) ----
def _secret():
    global _secret_cache
    if _secret_cache is None:
        if _SECRET_PATH:
            if not os.path.exists(_SECRET_PATH):
                fd = os.open(_SECRET_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f: f.write(os.urandom(32))
            with open(_SECRET_PATH, "rb") as f: _secret_cache = f.read()
        else: _secret_cache = os.urandom(32)
    return _secret_cache


def _sign(body):
    return hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()


def _ver(sid):
    return STORE.pin_ver(sid) if STORE is not None else 0


def make_cookie(ids, minutes=COOKIE_MINUTES):
    body = f"{','.join(sorted(f'{i}:{_ver(i)}' for i in ids))}|{int(time.time() + minutes * 60)}"
    return f"{body}|{_sign(body)}"


def unlocked_from_cookie(value):
    try:
        ids, exp, sig = (value or "").split("|")
        if not hmac.compare_digest(sig.encode(), _sign(f"{ids}|{exp}").encode()) or int(exp) < time.time(): return set()
        out = set()
        for ent in ids.split(","):
            sid, sep, ver = ent.partition(":")
            if sid and sep and ver.isdigit() and int(ver) == _ver(sid): out.add(sid)   # stale after a PIN change; old format ignored
        return out
    except (ValueError, TypeError, UnicodeError):
        return set()


def unlocked(request):
    return unlocked_from_cookie(request.cookies.get(COOKIE))


def is_hidden(file, unlocked_ids):
    """True if `file` is in a PIN-hidden stack and none of those stacks is unlocked."""
    ids = STORE.hidden_ids_for(file)
    return bool(ids) and not (ids & set(unlocked_ids))


def visible_items(st, unlocked_ids):
    """The stack's items minus files hidden from this caller (a file can sit in a visible stack and a hidden one)."""
    return [f for f in st["items"] if f.startswith("note:") or not is_hidden(f, unlocked_ids)]


# ---- /unlock backoff: after UNLOCK_TRIES wrong PINs a stack refuses every PIN for UNLOCK_WAIT seconds (memory only) ----
UNLOCK_TRIES = 5
UNLOCK_WAIT = 30
_fails = {}   # sid -> (wrong PINs in a row, refuse until)
_fails_lock = threading.Lock()


def unlock_blocked(sid):
    with _fails_lock: return time.time() < _fails.get(sid, (0, 0.0))[1]


def unlock_failed(sid):
    with _fails_lock:
        n, until = _fails.get(sid, (0, 0.0))
        _fails[sid] = (0, time.time() + UNLOCK_WAIT) if n + 1 >= UNLOCK_TRIES else (n + 1, until)


def unlock_ok(sid):
    with _fails_lock: _fails.pop(sid, None)


def init(out_dir, data_dir):
    """out_dir is served and holds the media; data_dir (NOT served) holds the store and the cookie secret."""
    global STORE, OUT_DIR, _SECRET_PATH, _secret_cache
    OUT_DIR = out_dir
    os.makedirs(data_dir, exist_ok=True)
    _SECRET_PATH = os.path.join(data_dir, ".stack_secret"); _secret_cache = None
    _secret()
    STORE = Store(os.path.join(data_dir, "stacks.json"))


# ---- API ----
router = APIRouter()


def _public(st, request):
    if st["pin"] and st["id"] not in unlocked(request):
        return dict(id=st["id"], name="Hidden", hidden=True, locked_out=True)
    un = unlocked(request)
    d = {k: v for k, v in st.items() if k != "pin"}
    d["items"] = visible_items(st, un)
    if d.get("cover") and is_hidden(d["cover"], un): d["cover"] = None
    d["hidden"] = bool(st["pin"]); d["locked_out"] = False
    return d


def _err(msg, status=200): return JSONResponse({"ok": False, "error": str(msg)}, status_code=status)


def _split_hidden(files, request):
    """(files to keep as basenames, names skipped because they sit in a hidden stack that is not unlocked)"""
    ok, skipped, un = [], [], unlocked(request)
    for f in files:
        f = os.path.basename(f)
        if f.startswith("note:"): continue   # notes are only made through /note
        (skipped if is_hidden(f, un) else ok).append(f)
    return ok, skipped


def _stack_or_404(sid, request):
    """The stack, or None when it does not exist or is hidden and not unlocked (looks the same)."""
    st = STORE.get(sid)
    if st is None or (st["pin"] and sid not in unlocked(request)): return None
    return st


class CreateReq(BaseModel):
    name: str = ""
    type: str
    items: list[str] = []

class FilesReq(BaseModel):
    files: list[str]

class PinReq(BaseModel):
    pin: str | None = None
    old_pin: str | None = None

class UpdateReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr | None = None
    cover: StrictStr | None = None
    color: StrictStr | None = None
    smoked: StrictBool | None = None
    locked: StrictBool | None = None

class UnlockReq(BaseModel):
    pin: str

class NoteReq(BaseModel):
    text: str


@router.get("/api/stacks")
def list_stacks(request: Request):
    pub = [_public(s, request) for s in STORE.all()]
    # note texts only for stacks the caller can see (a hidden stack that is locked out shows nothing)
    return {"stacks": pub, "notes": STORE.notes_for([f for p in pub if not p.get("locked_out") for f in p["items"]])}


@router.post("/api/stacks")
def create_stack(r: CreateReq, request: Request):
    ok, skipped = _split_hidden(r.items, request)
    try: return {"ok": True, "stack": _public(STORE.create(r.name, r.type, ok), request), "skipped": skipped}
    except ValueError as e: return _err(e)


@router.post("/api/stacks/lock-all")  # before /{sid}, or it would be taken as an id
def lock_all():
    resp = JSONResponse({"ok": True}); resp.delete_cookie(COOKIE); return resp


@router.post("/api/stacks/{sid}")
def update_stack(sid: str, r: UpdateReq, request: Request):
    if not _stack_or_404(sid, request): return _err("no such stack", 404)
    try: return {"ok": True, "stack": _public(STORE.update(sid, **r.model_dump(exclude_unset=True)), request)}
    except ValueError as e: return _err(e)


@router.post("/api/stacks/{sid}/add")
def add_files(sid: str, r: FilesReq, request: Request):
    if not _stack_or_404(sid, request): return _err("no such stack", 404)
    ok, skipped = _split_hidden(r.files, request)
    try: return {"ok": True, "stack": _public(STORE.add(sid, ok), request), "skipped": skipped}
    except ValueError as e: return _err(e)


@router.post("/api/stacks/{sid}/remove")
def remove_files(sid: str, r: FilesReq, request: Request):
    if not _stack_or_404(sid, request): return _err("no such stack", 404)
    try: return {"ok": True, "stack": _public(STORE.remove(sid, [os.path.basename(f) for f in r.files]), request)}
    except PermissionError as e: return _err(f"{e}: unlock it first")


@router.post("/api/stacks/{sid}/note")
def add_note(sid: str, r: NoteReq, request: Request):
    if not _stack_or_404(sid, request): return _err("no such stack", 404)
    try: nid = STORE.add_note(sid, r.text)
    except KeyError: return _err("no such stack", 404)
    except ValueError as e: return _err(e)
    return {"ok": True, "note": nid, "text": STORE.notes_for([nid])[nid], "stack": _public(STORE.get(sid), request)}


@router.post("/api/stacks/{sid}/note/{nid}")
def edit_note(sid: str, nid: str, r: NoteReq, request: Request):
    if not _stack_or_404(sid, request): return _err("no such stack", 404)
    try: STORE.update_note(sid, nid, r.text)
    except KeyError: return _err("no such note", 404)
    except ValueError as e: return _err(e)
    return {"ok": True, "note": nid, "text": STORE.notes_for([nid])[nid]}


@router.post("/api/stacks/{sid}/pin")
def pin_stack(sid: str, r: PinReq, request: Request):
    st = _stack_or_404(sid, request)
    if not st: return _err("no such stack", 404)
    if st["pin"] and not STORE.check_pin(sid, r.old_pin or ""): return _err("wrong PIN")
    STORE.set_pin(sid, r.pin or None)
    resp = JSONResponse({"ok": True, "hidden": bool(r.pin)})
    if r.pin:  # the stack was just PIN-protected by someone who knows the PIN: keep it open for them
        resp.set_cookie(COOKIE, make_cookie(unlocked(request) | {sid}), max_age=COOKIE_MINUTES * 60, httponly=True, samesite="lax")
    return resp


@router.post("/api/stacks/{sid}/unlock")
def unlock_stack(sid: str, r: UnlockReq, request: Request):
    st = STORE.get(sid)
    if st is None or not st["pin"]: return _err("wrong PIN")
    if unlock_blocked(sid): return _err("wrong PIN")   # too many wrong PINs: refuse for a while, same answer
    if not STORE.check_pin(sid, r.pin): unlock_failed(sid); return _err("wrong PIN")
    unlock_ok(sid)
    resp = JSONResponse({"ok": True})
    resp.set_cookie(COOKIE, make_cookie(unlocked(request) | {sid}), max_age=COOKIE_MINUTES * 60, httponly=True, samesite="lax")
    return resp


def _prompts():
    """file -> latest non-empty prompt from library.jsonl."""
    out = {}
    try:
        with open(os.path.join(OUT_DIR, "library.jsonl")) as f:
            for line in f:
                try: e = json.loads(line)
                except ValueError: continue
                if e.get("file") and e.get("prompt"): out[e["file"]] = e["prompt"]
    except OSError: pass
    return out


@router.get("/api/stacks/{sid}/rip")
def rip_stack(sid: str, request: Request):
    st = _stack_or_404(sid, request)
    if not st: return _err("no such stack", 404)
    prompts, un = _prompts(), unlocked(request)
    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False); tmp.close()
    with zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_STORED) as z:
        lines = []
        for fn in st["items"]:
            p = os.path.join(OUT_DIR, os.path.basename(fn))
            if not os.path.isfile(p) or is_hidden(os.path.basename(fn), un): continue
            z.write(p, os.path.basename(fn))
            lines.append(f"{fn}\t{re.sub(r'\s+', ' ', prompts.get(fn, ''))}")
        z.writestr("prompts.txt", "\n".join(lines) + ("\n" if lines else ""))
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", st["name"]).strip("_") or "stack"
    return FileResponse(tmp.name, media_type="application/zip", filename=f"{name}.zip",
                        background=BackgroundTask(os.unlink, tmp.name))
