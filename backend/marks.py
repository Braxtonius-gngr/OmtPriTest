"""Good or bad, one tap per picture or clip, and what the quick check (clipcheck.py) found in a clip.

{"<file>": {"mark": "good" | "bad", "faults": [["cut", 1.25], ...]}} in data/marks.json. No "faults": never checked; an empty list:
checked, nothing found. Not a stack on purpose: a mark must never hide, lock or move anything.
"""
import json, os, shutil, threading, time

MARKS = ("good", "bad")
NONE = {"mark": None, "faults": None}


def look(entry): return bool(entry["faults"]) and not entry["mark"]   # something was found and nobody has said good or bad yet


class Store:
    def __init__(self, path):
        self.path = path; self._lock = threading.RLock(); self._d = {}
        try:
            with open(path) as f: d = json.load(f)
            self._d = {k: v for k, v in d.items() if isinstance(v, dict)}
        except FileNotFoundError: pass
        except (ValueError, AttributeError): shutil.copy2(path, f"{path}.corrupt-{int(time.time())}")   # keep what was there, start new

    def _save(self):
        with open(self.path + ".tmp", "w") as f: json.dump(self._d, f, separators=(",", ":"))
        os.replace(self.path + ".tmp", self.path)

    def get(self, file):
        e = self._d.get(file) or {}; return {"mark": e.get("mark"), "faults": e.get("faults")}

    def set(self, files, mark):
        if mark is not None and mark not in MARKS: raise ValueError("a mark is good, bad or nothing")
        with self._lock:
            for f in files:
                e = self._d.setdefault(f, {})
                if mark: e["mark"] = mark
                else: e.pop("mark", None)
                if not e: del self._d[f]
            self._save()

    def flag(self, file, faults):
        with self._lock: self._d.setdefault(file, {})["faults"] = [[k, round(float(t), 2)] for k, t in faults]; self._save()

    def checked(self, file): return self.get(file)["faults"] is not None

    def forget(self, file):
        with self._lock:
            if self._d.pop(file, None) is not None: self._save()
