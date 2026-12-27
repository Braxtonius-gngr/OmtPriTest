"""Quick check: faults a finished clip shows without any AI. It looks at small grey frames for a jump to another picture, a freeze,
a flash, a black frame, or something popping in. Processor only, a fraction of a second a clip. It only flags: nothing is changed,
retried or deleted.

Measured on 54 real clips: no false alarm; faults planted in them were found 54 of 54 (freeze, flash, black), 51 of 54 (cut) and
22 of 54 (something popping in). It can't see wrong lettering, a small object, a face that drifts or a bad hand, so "nothing
found" is not "fine".
"""
import subprocess, threading, time
import numpy as np
from . import libmeta

KINDS = ("cut", "freeze", "flash", "black", "pop", "unreadable")
W, H, B = 160, 90, 10   # frame size the check looks at; B: the blocks it compares


def frames(path, ffmpeg):
    """(the clip's frames as small grey pictures, its own frames per second)"""
    r = subprocess.run([ffmpeg, "-v", "error", "-threads", "2", "-i", path, "-vf", f"scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
    f = np.frombuffer(r.stdout[:len(r.stdout) // (W * H) * (W * H)], np.uint8).reshape(-1, H, W).astype(np.float32)
    secs = libmeta.probe(path).get("s"); return f, (len(f) / secs if secs else 24.0)


def check(f, fps=24.0):
    """-> [(kind, seconds into the clip)]"""
    n = len(f); out = []
    if n < 8: return out
    diff = np.abs(f[1:] - f[:-1]); d = diff.mean((1, 2)); light = f.mean((1, 2))            # d[t]: how much changes from frame t to t+1
    bl = diff.reshape(n - 1, H // B, B, W // B, B).mean((2, 4)); hot = (bl > 14).mean((1, 2))   # how much of the picture changes a lot
    still = bl.max((1, 2)) < 1                                                              # nothing changes anywhere, a small thing in a quiet room included
    if still.mean() > .92: return [("freeze", 0.0)]                                         # it never moves
    usual = lambda t, k=10: np.median(np.r_[d[max(0, t - k):max(0, t - 1)], d[t + 2:t + 2 + k]]) if n > 14 else np.median(d)
    skip = -1
    for t in range(1, n - 2):
        if t <= skip: continue
        m = usual(t)
        if d[t] <= max(3.0, 4 * m): continue
        back = next((u for u in range(t + 2, min(n, t + 2 + int(.7 * fps))) if np.abs(f[u] - f[t]).mean() < .45 * d[t] + 1.5 * m), None)   # the old picture returns
        if back is not None: out.append(("flash", round((t + 1) / fps, 2))); skip = back + 1; continue
        out.append(("cut" if hot[t] > .45 or d[t] > 14 else "pop", round((t + 1) / fps, 2))); skip = t + 4
    run = 0
    for t in range(n - 1):
        run = run + 1 if still[t] and d[t] < .06 else 0
        if run == max(2, int(.4 * fps)): out.append(("freeze", round((t + 1 - run) / fps, 2)))
    if (light < 9).any() and np.median(light) > 16: out.append(("black", round(int(np.argmax(light < 9)) / fps, 2)))
    return out


def check_file(path, ffmpeg):
    try: f, fps = frames(path, ffmpeg)
    except (OSError, subprocess.SubprocessError): f, fps = (), 24.0
    return check(f, fps) if len(f) else [("unreadable", 0.0)]


class Worker:
    """Checks clips in one background thread. todo(): the clips not checked yet, newest first. The newest is checked as soon as
    poke() says something landed; the rest wait until idle(), so an old library is caught up on while nothing renders."""

    def __init__(self, todo, one, idle, every=30):
        self._ev = threading.Event(); self._a = (todo, one, idle, every)
        threading.Thread(target=self._run, daemon=True, name="quick-check").start()

    def poke(self): self._ev.set()

    def _run(self):
        todo, one, idle, every = self._a; left = False; later = {}   # later: clips that could not be noted (a full disk), and when to try again
        ready = lambda: [f for f in todo() if later.get(f, 0) < time.time()]
        while True:
            fresh = self._ev.wait(every if left else None); self._ev.clear()
            try:
                files = ready(); left = bool(files or later)
                while files and (fresh or idle()):
                    try: one(files[0]); later.pop(files[0], None)
                    except Exception as e: later[files[0]] = time.time() + 600; print("[quick check]", type(e).__name__, e)
                    fresh = self._ev.is_set(); self._ev.clear(); files = ready(); left = bool(files or later)
            except Exception as e: print("[quick check] list:", type(e).__name__, e)
