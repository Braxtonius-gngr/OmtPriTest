import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend import stacks


@pytest.fixture
def s(tmp_path, monkeypatch):
    (tmp_path / "out").mkdir(); (tmp_path / "data").mkdir()
    stacks.init(str(tmp_path / "out"), str(tmp_path / "data"))
    return stacks.STORE


def test_create_and_add(s):
    st = s.create("Faces", "model", ["a.png", "b.png"])
    assert len(st["items"]) == 2
    st = s.add(st["id"], ["a.png"])
    assert len(st["items"]) == 2


def test_single_cast_capped(s):
    c = s.create("Cast", "cast", ["1.png", "2.png", "3.png", "4.png"])
    with pytest.raises(ValueError):
        s.create("Cast2", "cast")
    with pytest.raises(ValueError, match="cast holds 4"):
        s.add(c["id"], ["5.png"])


def test_locked_blocks_delete(s):
    st = s.create("X", "rend", ["a.png"])
    s.update(st["id"], locked=True)
    assert "a.png" in s.locked_files()
    with pytest.raises(PermissionError):
        s.drop(st["id"])


def test_drop_spares_shared(s):
    x = s.create("X", "rend", ["a.png", "b.png"])
    y = s.create("Y", "rend", ["a.png"])
    s.update(y["id"], locked=True)
    assert s.drop(x["id"]) == ["b.png"]
    assert s.get(x["id"]) is None


def test_pin_roundtrip(s):
    st = s.create("X", "model", ["a.png"])
    s.set_pin(st["id"], "1234")
    assert s.check_pin(st["id"], "1234") is True
    assert s.check_pin(st["id"], "0000") is False
    assert "1234" not in json.dumps(s.get(st["id"]))
    with open(s.path) as f:
        assert "1234" not in f.read()


def test_hidden_gate(s):
    st = s.create("X", "model", ["a.png"])
    s.set_pin(st["id"], "1234")
    assert stacks.is_hidden("a.png", set()) is True
    assert stacks.is_hidden("a.png", {st["id"]}) is False
    assert stacks.is_hidden("other.png", set()) is False


def test_cookie_roundtrip_and_expiry(s):
    ck = stacks.make_cookie({"abc"})
    assert stacks.unlocked_from_cookie(ck) == {"abc"}
    assert stacks.unlocked_from_cookie(ck[:-1] + ("0" if ck[-1] != "0" else "1")) == set()
    assert stacks.unlocked_from_cookie(ck.replace("abc", "abd")) == set()
    assert stacks.unlocked_from_cookie(stacks.make_cookie({"abc"}, minutes=-1)) == set()
    assert stacks.unlocked_from_cookie(None) == set()


def test_cover_cleared_when_file_removed(s):
    st = s.create("X", "model", ["a.png"])
    s.update(st["id"], cover="a.png")
    s.forget("a.png")
    assert s.get(st["id"])["cover"] is None
    assert s.get(st["id"])["items"] == []


def test_cookie_non_ascii_does_not_raise(s):
    assert stacks.unlocked_from_cookie("abc|9999999999|\u00e9\u00e9") == set()
    assert stacks.unlocked_from_cookie("\u00e9|x|y") == set()


def test_corrupt_store_is_backed_up_and_refuses_writes(tmp_path):
    (tmp_path / "data").mkdir()
    bad = tmp_path / "data" / "stacks.json"
    bad.write_text("{not json")
    store = stacks.Store(str(bad))
    assert store.all() == []
    assert list(tmp_path.glob("data/stacks.json.corrupt-*"))
    with pytest.raises(RuntimeError):
        store.create("X", "model")
    assert bad.read_text() == "{not json"


def test_update_validates_fields(s):
    st = s.create("X", "model", ["a.png"])
    with pytest.raises(ValueError):
        s.update(st["id"], cover="../etc/passwd")
    assert s.update(st["id"], cover="a.png")["cover"] == "a.png"


@pytest.fixture
def client(s):
    app = FastAPI(); app.include_router(stacks.router)
    return TestClient(app)


def test_api_update_rejects_string_bool_and_bad_cover(s, client):
    st = s.create("X", "model", ["a.png"])
    assert client.post(f"/api/stacks/{st['id']}", json={"locked": "false"}).status_code == 422
    assert client.post(f"/api/stacks/{st['id']}", json={"name": 5}).status_code == 422
    assert client.post(f"/api/stacks/{st['id']}", json={"cover": "../x"}).json()["ok"] is False
    assert s.get(st["id"])["locked"] is False
    assert client.post(f"/api/stacks/{st['id']}", json={"locked": True}).json()["stack"]["locked"] is True


def test_api_hidden_files_skipped_in_create_add_rip(s, client, tmp_path):
    out = tmp_path / "out"
    for n in ("a.png", "h.png"): (out / n).write_bytes(b"x")
    hid = s.create("Secret", "model", ["h.png"])
    s.set_pin(hid["id"], "1234")
    r = client.post("/api/stacks", json={"name": "P", "type": "rend", "items": ["a.png", "h.png"]}).json()
    assert r["stack"]["items"] == ["a.png"] and r["skipped"] == ["h.png"]
    sid = r["stack"]["id"]
    r = client.post(f"/api/stacks/{sid}/add", json={"files": ["h.png"]}).json()
    assert r["skipped"] == ["h.png"] and r["stack"]["items"] == ["a.png"]
    # even if a hidden file got into a stack another way, rip leaves it (and its prompt) out
    s.add(sid, ["h.png"])
    (out / "library.jsonl").write_text(json.dumps({"file": "h.png", "prompt": "secret prompt"}) + "\n")
    z = client.get(f"/api/stacks/{sid}/rip")
    import io, zipfile
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    assert sorted(zf.namelist()) == ["a.png", "prompts.txt"]
    assert b"secret" not in zf.read("prompts.txt")


def test_note_items(s, client):
    r = s.create("Plan", "rend", ["a.png", "b.mp4"])
    nid = s.add_note(r["id"], "  a slow dolly in  ")
    assert nid.startswith("note:") and len(nid) > len("note:")
    assert s.get(r["id"])["items"] == ["a.png", "b.mp4", nid]
    assert s.notes_for(s.get(r["id"])["items"]) == {nid: "a slow dolly in"}
    # round-trips through the file
    again = stacks.Store(s.path)
    assert again.get(r["id"])["items"][-1] == nid and again.notes_for([nid]) == {nid: "a slow dolly in"}
    # an edit keeps the id; empty text and unknown ids are refused
    s.update_note(r["id"], nid, "dolly out")
    assert s.notes_for([nid])[nid] == "dolly out"
    with pytest.raises(ValueError): s.add_note(r["id"], "   ")
    with pytest.raises(KeyError): s.update_note(r["id"], "note:nope", "x")
    # notes live in rend stacks only
    m = s.create("Faces", "model", ["a.png"])
    with pytest.raises(ValueError): s.add_note(m["id"], "hi")
    # the API hands notes out with the stack, but not for a hidden stack that is locked out
    j = client.post(f"/api/stacks/{r['id']}/note", json={"text": "second"}).json()
    assert j["ok"] and j["note"].startswith("note:") and j["text"] == "second"
    assert client.post(f"/api/stacks/{r['id']}/note/{nid}", json={"text": "edited"}).json()["ok"]
    got = client.get("/api/stacks").json()
    assert got["notes"][nid] == "edited" and got["notes"][j["note"]] == "second"
    # a client cannot smuggle a note: id into a stack through add / create
    assert client.post(f"/api/stacks/{r['id']}/add", json={"files": ["note:evil"]}).json()["stack"]["items"].count("note:evil") == 0
    s.set_pin(r["id"], "1234")
    assert client.get("/api/stacks").json()["notes"] == {}
    assert client.post(f"/api/stacks/{r['id']}/note", json={"text": "x"}).status_code == 404
    unl = client.post(f"/api/stacks/{r['id']}/unlock", json={"pin": "1234"})
    assert unl.json()["ok"] and nid in client.get("/api/stacks").json()["notes"]
    # removing a note item deletes its text
    s.remove(r["id"], [nid])
    assert s.notes_for([nid]) == {} and nid not in s.get(r["id"])["items"]
    with open(s.path) as f: assert "edited" not in f.read()
    # drop never returns a note as a file to trash, and takes the notes with it
    keep = j["note"]
    assert s.drop(r["id"]) == ["a.png", "b.mp4"]
    assert s.notes_for([keep]) == {}
    with open(s.path) as f: assert "second" not in f.read()


def test_trim_seconds():
    from backend.mediautil import trim_s, TRIM_MAX
    assert trim_s(1.5) == 1.5 and trim_s("2") == 2.0
    for bad in (None, "", "x", 0, -1, float("nan"), float("inf"), float("-inf"), [1]):
        assert trim_s(bad) is None
    assert trim_s(10**9) == TRIM_MAX == 36000.0


def test_cover_rejects_note_id(s):
    st = s.create("Plan", "rend", ["a.png"])
    nid = s.add_note(st["id"], "an idea")
    with pytest.raises(ValueError): s.update(st["id"], cover=nid)
    assert s.get(st["id"])["cover"] is None
    assert s.update(st["id"], cover="a.png")["cover"] == "a.png"


def test_note_route_404_for_missing_stack(client):
    assert client.post("/api/stacks/nope/note", json={"text": "x"}).status_code == 404


# ---- final review fixes ----
def test_public_drops_hidden_items_and_cover(s, client):
    vis = s.create("Open", "rend", ["a.png", "h.png"])
    s.update(vis["id"], cover="h.png")
    nid = s.add_note(vis["id"], "keep me")
    hid = s.create("Secret", "model", ["h.png"])
    s.set_pin(hid["id"], "1234")
    got = {x["id"]: x for x in client.get("/api/stacks").json()["stacks"]}
    assert got[vis["id"]]["items"] == ["a.png", nid] and got[vis["id"]]["cover"] is None
    assert "h.png" not in json.dumps(client.get("/api/stacks").json())
    # unlocked: the file and the cover come back
    assert client.post(f"/api/stacks/{hid['id']}/unlock", json={"pin": "1234"}).json()["ok"]
    got = {x["id"]: x for x in client.get("/api/stacks").json()["stacks"]}
    assert got[vis["id"]]["items"] == ["a.png", "h.png", nid] and got[vis["id"]]["cover"] == "h.png"
    # the store itself is untouched
    assert s.get(vis["id"])["items"] == ["a.png", "h.png", nid]


def test_visible_items(s):
    st = s.create("Open", "rend", ["a.png", "h.png"])
    hid = s.create("Secret", "model", ["h.png"]); s.set_pin(hid["id"], "1234")
    assert stacks.visible_items(s.get(st["id"]), set()) == ["a.png"]
    assert stacks.visible_items(s.get(st["id"]), {hid["id"]}) == ["a.png", "h.png"]


def test_pin_change_voids_unlock_cookie(s, client):
    st = s.create("Secret", "model", ["h.png"])
    s.set_pin(st["id"], "1234")
    ck = stacks.make_cookie({st["id"]})
    assert stacks.unlocked_from_cookie(ck) == {st["id"]}
    s.set_pin(st["id"], "9999")   # PIN changed: the old cookie no longer opens it
    assert stacks.unlocked_from_cookie(ck) == set()
    assert stacks.unlocked_from_cookie(stacks.make_cookie({st["id"]})) == {st["id"]}
    # an old-format entry (no version) is ignored
    body = f"{st['id']}|9999999999"
    assert stacks.unlocked_from_cookie(f"{body}|{stacks._sign(body)}") == set()
    # through the API: unlock, change the PIN from another session, the first cookie is dead
    assert client.post(f"/api/stacks/{st['id']}/unlock", json={"pin": "9999"}).json()["ok"]
    old = client.cookies.get(stacks.COOKIE)
    assert client.get("/api/stacks").json()["stacks"][0]["locked_out"] is False
    other = TestClient(client.app)
    assert other.post(f"/api/stacks/{st['id']}/unlock", json={"pin": "9999"}).json()["ok"]
    assert other.post(f"/api/stacks/{st['id']}/pin", json={"pin": "5555", "old_pin": "9999"}).json()["ok"]
    client.cookies.clear(); client.cookies.set(stacks.COOKIE, old)
    assert client.get("/api/stacks").json()["stacks"][0]["locked_out"] is True
    assert other.get("/api/stacks").json()["stacks"][0]["locked_out"] is False   # whoever set the new PIN stays in


def test_unlock_backoff(s, client):
    stacks._fails.clear()
    st = s.create("Secret", "model", ["h.png"]); s.set_pin(st["id"], "1234")
    url = f"/api/stacks/{st['id']}/unlock"
    for _ in range(stacks.UNLOCK_TRIES):
        assert client.post(url, json={"pin": "0000"}).json() == {"ok": False, "error": "wrong PIN"}
    # now even the right PIN is refused, with the same answer and no cookie
    r = client.post(url, json={"pin": "1234"})
    assert r.json() == {"ok": False, "error": "wrong PIN"} and stacks.COOKIE not in r.cookies
    # another stack is not affected
    st2 = s.create("Other", "model", ["g.png"]); s.set_pin(st2["id"], "4321")
    assert client.post(f"/api/stacks/{st2['id']}/unlock", json={"pin": "4321"}).json()["ok"]
    # once the wait is over, the right PIN works and clears the count
    n, until = stacks._fails[st["id"]]
    assert 25 < until - __import__("time").time() <= stacks.UNLOCK_WAIT
    stacks._fails[st["id"]] = (0, 0.0)
    assert client.post(url, json={"pin": "1234"}).json()["ok"]
    assert st["id"] not in stacks._fails
    # fewer than UNLOCK_TRIES wrong PINs never block
    for _ in range(stacks.UNLOCK_TRIES - 1): client.post(url, json={"pin": "0000"})
    assert client.post(url, json={"pin": "1234"}).json()["ok"]
    stacks._fails.clear()


def test_remove_refused_while_locked(s, client):
    st = s.create("Kept", "rend", ["a.png", "b.png"])
    s.update(st["id"], locked=True)
    with pytest.raises(PermissionError):
        s.remove(st["id"], ["a.png"])
    r = client.post(f"/api/stacks/{st['id']}/remove", json={"files": ["a.png"]}).json()
    assert r["ok"] is False and "locked" in r["error"]
    assert s.get(st["id"])["items"] == ["a.png", "b.png"]
    s.update(st["id"], locked=False)
    assert client.post(f"/api/stacks/{st['id']}/remove", json={"files": ["a.png"]}).json()["stack"]["items"] == ["b.png"]
