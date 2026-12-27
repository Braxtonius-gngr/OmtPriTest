"""Since when nobody uses OMT: the clock behind "Sleep by itself" (Activity, The box).

Jobs set it when they open and close (app.py). People set it by touching a page: every page says how many seconds ago that was, with
/api/jobs?idle= (activity.js, and touch.js for the pages at /old). Only that counts, for a page left open asks for things, and sends
some, by itself all night long.

OMT never turns the machine off itself. A small service on the box does, so that it also happens when OMT is down. Twice a minute it
says what goes on outside OMT ("a terminal") and gets this clock and the owner's choice back: POST /api/autohib {"watch": true, "used": ""}."""
import time


class Clock:
    def __init__(self, last, now=time.time): self.last, self.now, self.called, self.outside = last, now, 0.0, ""      # last: [when somebody last used OMT], shared with the job list

    def used(self, ago=0.0): self.last[0] = max(self.last[0], self.now() - max(0.0, ago))

    def report(self, outside=""):
        """The service on the box is there, and this is what it sees somebody do outside OMT."""
        self.called, self.outside = self.now(), outside[:40]
        if outside: self.used()

    def there(self, start):
        """Is there somebody who can turn the box off? OMT that started a moment ago gives it time to call."""
        return self.now() - max(self.called, start) < 120
