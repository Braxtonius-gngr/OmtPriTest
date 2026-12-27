"""Renders that carry on without the page, and a line for the card that a cancelled job leaves at once (the whole app runs here)."""
import time
import pytest
from backend.tests import fake_app


@pytest.fixture(scope="module")
def omt(tmp_path_factory):
    with fake_app.running(tmp_path_factory.mktemp("omt") / "app") as c: yield c


def _busy(omt, jid, steps=40):
    """A render that holds the card for about two seconds, started from another thread."""
    import threading
    th = threading.Thread(target=lambda: omt.image(job=jid, steps=steps), daemon=True); th.start()
    omt.wait(lambda: (omt.job(jid) or {}).get("phase") == "denoising"); return th


def test_cancel_while_waiting(omt):
    import threading
    th = _busy(omt, "hold-1"); got = {}
    w = threading.Thread(target=lambda: got.update(r=omt.image(job="wait-1")), daemon=True); w.start()
    omt.wait(lambda: (omt.job("wait-1") or {}).get("status") == "running")
    t0 = time.time(); assert omt.post("/api/jobs/wait-1/cancel")[1]["ok"]
    assert omt.done("wait-1", 2)["status"] == "cancelled" and time.time() - t0 < 1.5
    w.join(2); status, body = got["r"]
    assert status == 500 and body["ok"] is False and "cancelled by you before it started" in body["error"] and body["job"] == "wait-1"
    assert omt.job("hold-1")["status"] == "running"      # the render on the card never noticed
    th.join(10); assert omt.job("hold-1")["status"] == "done"
