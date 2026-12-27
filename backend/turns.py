"""Whose turn is it on the graphics card? One job at a time, first come first served.

threading.Lock wakes any waiter, so a batch of four could finish 1, 3, 2, 4, and a job waiting in line could not be told to
leave: it noticed that it had been cancelled only when its turn came. The calls are a Lock's own, plus waiting().
"""
import collections, threading, time

ASK_EVERY = 0.25   # how often a waiting job looks whether it is still wanted, in seconds


class Turns:
    """arrive(): called in the caller's thread when it asks for a turn, before it waits.
    still(): asked in the caller's thread while it waits; if it raises, the caller has left the line and gets the exception.
    It runs with the line held: it must be quick and must not call back into this object."""

    def __init__(self, arrive=None, still=None):
        self._c = threading.Condition(); self._line = collections.deque(); self._held = False
        self._arrive, self._still = arrive, still

    def acquire(self, blocking=True, timeout=-1):
        """True once it is this caller's turn; False when it is not free (blocking=False) or the time is up."""
        me = object(); end = None if timeout is None or timeout < 0 else time.monotonic() + timeout
        if blocking and self._arrive: self._arrive()
        with self._c:
            if not self._held and not self._line: self._held = True; return True
            if not blocking: return False
            self._line.append(me)
            try:
                while self._held or self._line[0] is not me:
                    left = None if end is None else end - time.monotonic()
                    if left is not None and left <= 0: return False
                    self._c.wait(ASK_EVERY if left is None else min(ASK_EVERY, left))
                    if self._still: self._still()
                self._held = True; return True
            finally:
                self._line.remove(me); self._c.notify_all()   # whoever is first now may go

    def release(self):
        with self._c:
            if not self._held: raise RuntimeError("release of a turn nobody holds")
            self._held = False; self._c.notify_all()

    def locked(self): return self._held

    def waiting(self): return len(self._line)

    def __enter__(self): self.acquire(); return self

    def __exit__(self, *a): self.release()
