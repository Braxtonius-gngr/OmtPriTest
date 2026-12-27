"""How long each model really takes on this box, so a page can say "about 25 seconds" and mean it.

A sample is one finished render: seconds of loading, seconds of drawing, and how much was drawn (steps x pixels x frames, in
millions). The last eight of a model count, by their median, so one slow render doesn't spoil the answer.
"""
import json, os, statistics, threading

KEEP = 8
COLD = 3.0   # a load shorter than this found the model in memory already


class Times:
    def __init__(self, path):
        self.path = path; self.warm = None; self._lock = threading.Lock()   # warm: the model that would start drawing at once
        try:
            with open(path) as f: self._d = {k: [x for x in v if len(x) == 3][-KEEP:] for k, v in json.load(f).items()}
        except Exception: self._d = {}

    def add(self, model, load, render, steps, w, h, frames=None):
        units = (steps or 0) * (w or 0) * (h or 0) * (frames or 1) / 1e6
        if not model or units <= 0 or render <= 0: return
        with self._lock:
            self._d[model] = [*self._d.get(model, []), [round(load, 2), round(render, 2), round(units, 4)]][-KEEP:]; self.warm = model
            try:
                with open(self.path + ".tmp", "w") as f: json.dump(self._d, f, separators=(",", ":"))
                os.replace(self.path + ".tmp", self.path)
            except OSError: pass   # an estimate is not worth failing a render for

    def cool(self): self.warm = None   # the card's memory was emptied

    def table(self):
        """{"warm", "models": {id: {"per": seconds for one million step-pixels, "load": seconds to load it first}}}"""
        out = {}
        for m, xs in list(self._d.items()):
            cold = [a for a, _, _ in xs if a > COLD]
            out[m] = {"per": statistics.median(r / u for _, r, u in xs), "load": statistics.median(cold) if cold else 0}
        return {"warm": self.warm, "models": out}
