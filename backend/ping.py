"""One line to the owner's phone when a film or a clip is done and nobody is looking at OMT.

The address (an ntfy topic or a Discord webhook) is one line in data/ping_url, on the box only: who knows it can read and send
these lines, so no page, log or answer shows it. A line says what kind of thing ended, how many beats it had and how long it
took, never a word of a prompt, a title or a file name.
"""
import http.client, json, os, re, threading, time, urllib.request

WAIT = 20         # seconds an open page gets to show it first
LOOKING = 120     # a page that nobody touched for longer than this is open, but nobody is looking at it
WHAT = {"film": ("Your film", "is"), "stills": ("The stills of your film", "are"), "clips": ("The clips of your film", "are"), "looks": ("The looks for your film", "are"),
        "no film": ("The looks for your film", "are"), "beat": ("The beat you changed", "is"), "clip": ("Your clip", "is")}


# ---- the words ----
def _n(n, what): return f"{n} {what}" + ("" if n == 1 else "s")


def _time(s):
    if s < 90: return _n(max(1, round(s)), "second")
    m = round(s / 60)
    return _n(m, "minute") if m < 60 else f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")


def of_run(run, ok, opened):
    """What to tell of a film run that ended; None: nothing. opened: when its job was opened (a run that is tried again keeps
    its first start). A cast lock that started its film stays quiet, for the film tells; one whose film did not start says so."""
    if run.get("kind") == "lock":
        if run.get("then_run"): return None
        kind = "no film" if ok and run.get("then_skipped") else "looks"
    elif run.get("kind") == "adjust": kind = "beat"
    else: kind = "stills" if run.get("only") == "images" else "film" if run.get("make_movie") else "clips"
    return dict(kind=kind, ok=ok, secs=run["finished"] - max(run.get("started") or 0, opened), beats=len(run["beats"]), failed=len(run.get("failed") or []))


def line(done):
    """What ended, in one line: films first, then the clips together."""
    out = []; clips = [d for d in done if d["kind"] == "clip"]; good = sum(d["ok"] for d in clips); bad = len(clips) - good
    for d in [d for d in done if d["kind"] != "clip"] + (clips if len(clips) == 1 else []):
        name, is_ = WHAT[d["kind"]]
        if d["kind"] == "no film": out.append(f"{name} {is_} done, but the film did not start. OMT says why.")
        elif not d["ok"]: out.append(f"{name} {is_} not finished: {d['failed']} of {_n(d['beats'], 'beat')} failed." if d["failed"] else f"{name} stopped with an error.")
        elif d["kind"] in ("film", "stills", "clips"): out.append(f"{name} {is_} done: {_n(d['beats'], 'beat')} in {_time(d['secs'])}.")
        else: out.append(f"{name} {is_} done, after {_time(d['secs'])}.")
    if len(clips) > 1:
        out.append(", ".join(([f"{_n(good, 'clip')} {'is' if good == 1 else 'are'} done"] if good else []) + ([f"{bad if good else _n(bad, 'clip')} stopped with an error"] if bad else [])) + ".")
    return " ".join(out)


# ---- the way out ----
def request(url, text):
    if re.match(r"https://(\w+\.)?discord(app)?\.com/api/webhooks/", url): data, head = json.dumps({"content": "**OMT**: " + text}).encode(), {"Content-Type": "application/json"}
    else: data, head = text.encode(), {"Title": "OMT"}
    return urllib.request.Request(url, data=data, headers={"User-Agent": "OMT", **head})


def send(url, text, tries=3, opener=urllib.request.urlopen, sleep=time.sleep):
    """True once it is out. Never raises."""
    for n in range(tries):
        try:
            with opener(request(url, text), timeout=20): return True
        except (OSError, ValueError, http.client.HTTPException):
            if n + 1 < tries: sleep(5 * (n + 1))
    return False


def _later(secs, fn): t = threading.Timer(secs, fn); t.daemon = True; t.start()


class Pinger:
    """folder: where the address and the switch are kept. say(text, level): the log. busy(): more clips are being made or wait."""
    def __init__(self, folder, say=lambda text, level: None, busy=lambda: False, send=send, later=_later):
        self.file, self.conf, self.wait = os.path.join(folder, "ping_url"), os.path.join(folder, "ping.json"), WAIT
        self._say, self._busy, self._send, self._later, self._lock = say, busy, send, later, threading.Lock()
        self._new = []      # what ended and was not seen on a page yet

    def _url(self):
        try:
            with open(self.file, encoding="utf-8") as f: u = f.read().strip()
        except (OSError, ValueError): return ""
        return u if re.fullmatch(r"https?://\S+", u) else ""

    def _on(self):
        try:
            with open(self.conf, encoding="utf-8") as f: return json.load(f)["on"] is not False
        except (OSError, ValueError, KeyError, TypeError): return True

    def state(self):
        u = self._url(); return {"on": self._on(), "set": bool(u), "to": "" if not u else "ntfy" if "://ntfy.sh/" in u else "Discord" if "discord" in u.split("/")[2] else "your address"}

    def switch(self, on):
        with open(self.conf + ".tmp", "w", encoding="utf-8") as f: json.dump({"on": bool(on)}, f)
        os.replace(self.conf + ".tmp", self.conf)
        with self._lock: self._new.clear()

    def looked(self, idle):
        """A page asked how things are. idle: seconds since somebody touched it. What it shows need not be told."""
        if idle < LOOKING:
            with self._lock: self._new.clear()

    def finished(self, kind, ok, secs, beats=0, failed=0):
        if not self._on(): return
        with self._lock: self._new.append(dict(kind=kind, ok=ok, secs=secs, beats=beats, failed=failed))
        self.check()

    def check(self):
        """Something ended: what waits to be told may go in a moment."""
        if self._new: self._later(self.wait, self._tell)

    def _tell(self):
        busy = self._busy()
        with self._lock:
            if not self._new or (busy and all(d["kind"] == "clip" for d in self._new)): return      # more clips are coming: one line for all
            done, self._new = self._new, []
        url = self._url()
        if not url: return
        text = line(done)
        if self._send(url, text): self._say("Told your phone: " + text, "info")
        else: self._say("A ping to your phone did not get out: check the address, or the line.", "warn")

    def try_it(self):
        """One line now. Returns what went wrong, or ""."""
        url = self._url()
        if not url: return "this box has no phone address yet"
        return "" if self._send(url, "This is a test. Your films and clips will be told here.", tries=1) else "the address did not take it"
