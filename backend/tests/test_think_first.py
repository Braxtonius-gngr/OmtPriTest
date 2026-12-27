"""Film, "Think first": the writer thinks before it writes the beats, and what it thinks counts against the same limit as its answer.
Measured on the box (27 December, six beats): about 3,400 tokens of thinking and 850 of beats, against a limit of 2,600: never a list."""
import http.server, json, threading

import pytest

from backend.tests import fake_app

BEATS = {"title": "The Keeper's Light", "logline": "l", "beats": [dict(title=f"b{i}", line="l", scene="a lamp room", motion="the lamp turns", seconds=5) for i in range(6)]}


class Writer:
    """Answers as the real one does: nothing at all when the limit is reached while it still thinks."""
    def __init__(self):
        self.asked, self.thinks, self.writes = [], 3400, 900; me = self
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self): self.say({"models": []})
            def do_POST(self):
                b = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); me.asked.append(b); left = b["max_tokens"] - (0 if b.get("reasoning_effort") == "none" else me.thinks)
                full = json.dumps(BEATS); text = full if left >= me.writes else full[:120] if left > 0 else ""
                self.say({"choices": [{"message": {"content": text}, "finish_reason": "stop" if text == full else "length"}]})
            def say(self, d):
                raw = json.dumps(d).encode(); self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); self.url = f"http://127.0.0.1:{self.srv.server_port}/v1/chat/completions"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    w = Writer()
    with fake_app.running(tmp_path_factory.mktemp("think") / "omt", FAKE_WRITER="1", WRITER_URL=w.url) as omt: yield omt, w
    w.srv.shutdown()


def ask(film, thinks=3400, writes=900, **k):
    omt, w = film; w.asked.clear(); w.thinks, w.writes = thinks, writes
    s, r = omt.post("/api/direct", dict({"idea": "A lighthouse keeper repairs the lamp."}, **k)); return s, r, list(w.asked)


def test_thinking_gets_room_of_its_own(film):
    s, r, asked = ask(film, deep=True); assert s == 200 and r["ok"] and len(r["beats"]) == 6, r
    assert len(asked) == 1 and "reasoning_effort" not in asked[0]
    assert ask(film, deep=True, beats=20)[2][0]["max_tokens"] <= 12000       # the prompt and all of it fit the writer's 16,384


def test_thinking_without_end_still_gives_a_film(film):
    s, r, asked = ask(film, thinks=10**6, deep=True); assert s == 200 and len(r["beats"]) == 6, r
    assert len(asked) == 2 and "reasoning_effort" not in asked[0] and asked[1]["reasoning_effort"] == "none"


def test_without_it_nothing_is_different(film):
    s, r, asked = ask(film); assert r["ok"] and len(asked) == 1
    assert asked[0]["max_tokens"] == 2600 and asked[0]["reasoning_effort"] == "none" and asked[0]["temperature"] == 0.85


def test_a_list_that_never_comes_is_said_in_plain_words(film):
    for deep in (True, False):
        s, r, asked = ask(film, writes=10**6, deep=deep); assert s == 500 and r["ok"] is False and len(asked) == 2
        assert "JSON" not in r["error"] and "broke off" in r["error"] and ("Think first" in r["error"]) == deep, r
