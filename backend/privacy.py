"""Hidden prompts: the hide_prompts switch, the Troubleshooting PIN and the omt_debug cookie.

Prompts are hidden from every page when the switch is on and the browser has no valid omt_debug cookie.
The PIN is scrypt-hashed in data/debug_pin.json with a `ver` counter; a PIN change bumps `ver` and voids every cookie.
Cookie body "<ver>|<expiry>" signed as "<ver>|<expiry>|<sig>" (stacks' HMAC secret). This never opens a stack lock."""
import hmac
import json
import os
import re
import threading
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import stacks
from . import writerprompts as _wp

COOKIE = "omt_debug"
COOKIE_MINUTES = stacks.COOKIE_MINUTES
REMEMBER_MINUTES = 365 * 24 * 60   # "Remember this device": a year
_REMEMBERED_AFTER = COOKIE_MINUTES * 60 + 300   # an expiry further away than this (30 min + 5 min margin) = remembered
_RL_ID = "debug"   # rate-limit id shared with stacks.unlock_blocked/failed/ok
_PIN_RE = re.compile(r"^\d{4,12}$")
_PATH = None
_LOCK = threading.RLock()


def init(data_dir):
    global _PATH
    os.makedirs(data_dir, exist_ok=True)
    _PATH = os.path.join(data_dir, "debug_pin.json")


def _load():
    try:
        with open(_PATH) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError, TypeError):
        return {}


def _save(d):
    tmp = _PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, _PATH)


def has_pin():
    with _LOCK:
        return bool(_load().get("hash"))


def _ver():
    try: return int(_load().get("ver") or 0)
    except (ValueError, TypeError): return 0


def check_pin(pin):
    with _LOCK:
        d = _load()
    if not d.get("hash") or not isinstance(pin, str): return False
    return hmac.compare_digest(stacks._hash_pin(pin, bytes.fromhex(d["salt"])), d["hash"])


def set_pin(pin, old=None):
    """First PIN needs no old one; later changes need the current PIN. PIN is 4-12 digits. Bumps ver (voids cookies)."""
    if not isinstance(pin, str) or not _PIN_RE.match(pin): return False
    with _LOCK:
        d = _load()
        if d.get("hash") and not check_pin(old or ""): return False
        salt = os.urandom(16)
        _save(dict(salt=salt.hex(), hash=stacks._hash_pin(pin, salt), ver=int(d.get("ver") or 0) + 1))
    return True


def make_cookie(minutes=COOKIE_MINUTES):
    body = f"{_ver()}|{int(time.time() + minutes * 60)}"
    return f"{body}|{stacks._sign(body)}"


def _expiry(value):
    """Expiry (epoch seconds) of a valid cookie value, else None."""
    try:
        ver, exp, sig = (value or "").split("|")
        if not hmac.compare_digest(sig.encode(), stacks._sign(f"{ver}|{exp}").encode()): return None
        if int(ver) != _ver() or int(exp) < time.time(): return None
        return int(exp)
    except (ValueError, TypeError, UnicodeError):
        return None


def unlocked_from_cookie(value):
    return _expiry(value) is not None


def unlocked(request):
    return unlocked_from_cookie(request.cookies.get(COOKIE))


def hiding(request):
    return bool(_wp.setting("hide_prompts")) and not unlocked(request)


HIDDEN_ERROR = "failed (details hidden: unlock Troubleshooting)"


def _strings(o, out):
    if isinstance(o, str):
        if len(o.strip()) >= 4: out.append(o.strip())
    elif isinstance(o, dict):
        for v in o.values(): _strings(v, out)
    elif isinstance(o, (list, tuple)):
        for v in o: _strings(v, out)


def scrub_error(msg, request, *texts):
    """An error string about to go to the page: when prompts are hidden and it quotes any of the request's own prompt text
    (texts: strings, or lists / dicts holding strings; anything under 4 characters is ignored), a neutral message instead.
    request None = an internal call, not an API exit: unchanged."""
    if request is None or not isinstance(msg, str) or not hiding(request): return msg
    ss = []; _strings(list(texts), ss)
    return HIDDEN_ERROR if any(s in msg for s in ss) else msg


def guard_settings(kw, request):
    """None when the settings change may go ahead; a 403 response when a locked browser tries to turn hiding off."""
    if kw.get("hide_prompts") is False and not unlocked(request):
        return JSONResponse({"ok": False, "error": "unlock Troubleshooting to show prompts"}, status_code=403)
    return None


# ---- API ----
router = APIRouter()


class PinReq(BaseModel):
    pin: str
    old: str | None = None


class UnlockReq(BaseModel):
    pin: str
    remember: bool = False


@router.get("/api/debug/state")
def debug_state(request: Request):
    exp = _expiry(request.cookies.get(COOKIE))
    return {"ok": True, "has_pin": has_pin(), "unlocked": exp is not None, "hide_prompts": bool(_wp.setting("hide_prompts")),
            "minutes_left": max(0, int((exp - time.time()) // 60)) if exp else 0,
            "remembered": bool(exp and exp - time.time() > _REMEMBERED_AFTER)}


@router.post("/api/debug/pin")
def debug_pin(r: PinReq):
    if has_pin():   # changing the PIN checks the old one: same throttle as /unlock so it cannot be brute-forced here
        if stacks.unlock_blocked(_RL_ID):
            return JSONResponse({"ok": False, "error": "too many wrong PINs, wait a little"}, status_code=429)
        if not check_pin(r.old or ""):
            stacks.unlock_failed(_RL_ID)
            return {"ok": False, "error": "wrong PIN"}
        stacks.unlock_ok(_RL_ID)
    if not set_pin(r.pin, r.old):
        return {"ok": False, "error": "PIN must be 4 to 12 digits"}
    return {"ok": True}


@router.post("/api/debug/unlock")
def debug_unlock(r: UnlockReq):
    if stacks.unlock_blocked(_RL_ID):
        return JSONResponse({"ok": False, "error": "too many wrong PINs, wait a little"}, status_code=429)
    if not check_pin(r.pin):
        stacks.unlock_failed(_RL_ID)
        return {"ok": False, "error": "wrong PIN"}
    stacks.unlock_ok(_RL_ID)
    resp = JSONResponse({"ok": True})
    mins = REMEMBER_MINUTES if r.remember else COOKIE_MINUTES
    resp.set_cookie(COOKIE, make_cookie(mins), max_age=mins * 60, httponly=True, samesite="lax")
    return resp


@router.post("/api/debug/lock")
def debug_lock():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    return resp
