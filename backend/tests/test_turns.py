"""One job at a time on the graphics card, first come first served; a waiting job can leave the line at once."""
import threading, time
import pytest
from backend.turns import Turns

HERE = threading.local()


def _until(cond, secs=2.0):
    end = time.time() + secs
    while time.time() < end:
        if cond(): return True
        time.sleep(.005)
    return False


class Off(Exception): pass


def _join_line(t, name, ran):
    def go():
        HERE.job = name
        try: t.acquire()
        except Off: ran.append(name + " left"); return
        ran.append(name); t.release()
    n = t.waiting(); th = threading.Thread(target=go, daemon=True); th.start()
    assert _until(lambda: t.waiting() == n + 1), f"{name} never joined the line"
    return th


def test_first_come_first_served():
    t, ran = Turns(), []
    assert t.acquire()
    ths = [_join_line(t, n, ran) for n in ("1", "2", "3", "4", "5", "6")]
    t.release()
    for th in ths: th.join(3)
    assert ran == ["1", "2", "3", "4", "5", "6"] and not t.locked() and t.waiting() == 0


def test_a_newcomer_cannot_jump_the_line():
    """A lock that is free for a moment while someone waits is not up for grabs."""
    t, ran = Turns(), []
    assert t.acquire()
    th = _join_line(t, "first", ran)
    t.release()
    if t.acquire(blocking=False):      # only allowed once the first in line has had its turn
        assert ran == ["first"]; t.release()
    th.join(3); assert ran == ["first"]


def test_a_waiter_can_be_called_off():
    """still() is asked in the waiting thread; when it raises, that caller has left the line and gets the exception."""
    off, ran = set(), []
    def still():
        if getattr(HERE, "job", None) in off: raise Off()
    t = Turns(still=still); assert t.acquire()
    a = _join_line(t, "a", ran); b = _join_line(t, "b", ran)
    t0 = time.time(); off.add("a"); a.join(3)
    assert ran == ["a left"] and time.time() - t0 < 1.0     # at once, while the card is still busy
    assert t.waiting() == 1
    t.release(); b.join(3)
    assert ran == ["a left", "b"] and not t.locked()


def test_arrive_is_told_once_per_caller():
    """The background answer waits for this: the job is accepted and has its place, whether the card is free or not."""
    seen, ran = [], []
    t = Turns(arrive=lambda: seen.append(getattr(HERE, "job", "main")))
    assert t.acquire() and seen == ["main"]
    th = _join_line(t, "a", ran); assert seen == ["main", "a"]
    assert not t.acquire(blocking=False) and seen == ["main", "a"]      # a look is not an arrival
    t.release(); th.join(3); assert seen == ["main", "a"]


def test_plain_lock_calls_still_work():
    t = Turns()
    assert not t.locked() and t.acquire(blocking=False) and t.locked()
    assert not t.acquire(blocking=False) and not t.acquire(timeout=.05) and t.waiting() == 0
    t.release()
    with t: assert t.locked()
    assert not t.locked()


def test_release_from_another_thread():
    """FastPAN2's slot is taken in one function and given back in another: a turn has no owner."""
    t = Turns(); t.acquire()
    th = threading.Thread(target=t.release); th.start(); th.join(2)
    assert not t.locked()


def test_release_unheld_raises():
    with pytest.raises(RuntimeError): Turns().release()
