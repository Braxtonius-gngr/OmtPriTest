"""Since when nobody uses OMT: the clock behind "Sleep by itself" (Activity, The box).

Jobs set it when they open and close (app.py). People set it with what they ask for: anything that changes something, a page they
open, something their device has not asked for before. A page left open asks for the same things again and again, and that is
nobody; the pages of today also say how long ago they were last touched (/api/jobs?idle=).

OMT never turns the machine off itself. A small service on the box does, so that it also happens when OMT is down. Twice a minute it
says what goes on outside OMT ("a terminal") and gets this clock and the owner's choice back: POST /api/autohib {"watch": true, "used": ""}."""
import time

HERE, PAGES = ("127.0.0.1", "::1"), ("/", "/old", "/old/")


class Clock:
    def __init__(self, last, now=time.time):
        self.last, self.now = last, now                        # last: [when somebody last used OMT], shared with the job list
        self.asked, self.called, self.outside = set(), 0.0, ""

    def used(self, ago=0.0): self.last[0] = max(self.last[0], self.now() - max(0.0, ago))

    def request(self, host, method, path):
        if host in HERE: return
        if method in ("GET", "HEAD", "OPTIONS") and path not in PAGES:
            if (host, path) in self.asked: return
            if len(self.asked) > 20_000: self.asked.clear()
            self.asked.add((host, path))
        self.used()

    def report(self, outside=""):
        """The service on the box is there, and this is what it sees somebody do outside OMT."""
        self.called, self.outside = self.now(), outside[:40]
        if outside: self.used()

    def there(self, start):
        """Is there somebody who can turn the box off? OMT that started a moment ago gives it time to call."""
        return self.now() - max(self.called, start) < 120
