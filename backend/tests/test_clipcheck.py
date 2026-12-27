"""The quick check: faults a finished clip shows without any AI. The clips here are drawn, so every answer is known."""
import os, subprocess, threading, time
import imageio_ffmpeg, numpy as np, pytest
from backend import clipcheck as cc

FF = imageio_ffmpeg.get_ffmpeg_exe(); FPS = 24


def scene(n=72, seed=1, speed=2.0):
    """A soft landscape that slides sideways, 160x90 grey: what a calm camera move looks like to the check."""
    x = np.linspace(0, 6 * np.pi, 160)[None, :]; y = np.linspace(0, 3 * np.pi, 90)[:, None]; r = np.random.default_rng(seed); a, b, c = r.uniform(.5, 1.5, 3)
    return np.stack([110 + 40 * np.sin(a * x + t * speed * .05) + 30 * np.cos(b * y + c * 3 + t * .02) for t in range(n)]).astype(np.float32)


def held(at, n):
    """The camera stops for n frames and then goes on from where it was."""
    f = scene(); return np.concatenate([f[:at], np.repeat(f[at:at + 1], n, 0), f[at + 1:72 - n + 1]])


kinds = lambda f, fps=FPS: [k for k, _ in cc.check(f, fps)]


def test_a_clean_clip_has_no_faults():
    assert cc.check(scene(), FPS) == [] and cc.check(scene(speed=.4), FPS) == []


def test_cut():
    f = scene(); f[40:] = scene(seed=9)[40:] * .6 + 70; got = cc.check(f, FPS)
    assert [k for k, _ in got] == ["cut"] and abs(got[0][1] - 40 / FPS) < .06


def test_freeze():
    got = cc.check(held(30, 24), FPS); assert [k for k, _ in got] == ["freeze"] and abs(got[0][1] - 30 / FPS) < .1


def test_flash():
    f = scene(); f[30] += 60; assert kinds(np.clip(f, 0, 255)) == ["flash"]


def test_black():
    f = scene(); f[30:37] = 0; assert "black" in kinds(f)


def test_something_pops_in():
    f = scene(speed=.4); f[30:, 40:66, 60:90] = 10; assert kinds(f) == ["pop"]


def test_a_clip_that_never_moves_is_a_freeze():
    assert cc.check(np.repeat(scene(1), 72, 0), FPS) == [("freeze", 0.0)]


def test_a_quiet_scene_is_not_a_freeze():
    """A locked camera on a still room with one thing moving in it."""
    f = np.repeat(scene(1), 72, 0)
    for t in range(72): f[t, 30:60, 20 + t:50 + t] += 45
    assert cc.check(f, FPS) == []


def test_a_still_room_with_one_thing_vanishing():
    f = np.repeat(scene(1), 72, 0); f[:40, 40:52, 60:72] = 200; assert kinds(f) == ["freeze"]


def test_fps_is_the_clips_own():
    """The same 12 still frames are half a second at 24 a second (a freeze) and a fifth of one at 60 (not one)."""
    f = held(30, 12); assert kinds(f, 24) == ["freeze"] and kinds(f, 60) == []


def test_too_short_to_judge(): assert cc.check(scene(5), FPS) == []


def _write(path, f, fps=FPS):
    p = subprocess.Popen([FF, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "160x90", "-r", str(fps), "-i", "-", "-vf", "scale=640:360", "-pix_fmt", "yuv420p", "-crf", "16", str(path)], stdin=subprocess.PIPE)
    p.communicate(f.clip(0, 255).astype(np.uint8).tobytes()); assert p.returncode == 0


def test_a_real_file(tmp_path):
    f = scene(); f[40:] = scene(seed=9)[40:] * .6 + 70; _write(tmp_path / "v.mp4", f, 12)
    got = cc.check_file(str(tmp_path / "v.mp4"), FF); assert [k for k, _ in got] == ["cut"] and abs(got[0][1] - 40 / 12) < .1      # 12 frames a second read from the file
    (tmp_path / "bad.mp4").write_bytes(b"nope"); assert cc.check_file(str(tmp_path / "bad.mp4"), FF) == [("unreadable", 0.0)]


def test_every_kind_is_listed(): assert set(cc.KINDS) == {"cut", "freeze", "flash", "black", "pop", "unreadable"}


def _until(c, secs=5):
    end = time.time() + secs
    while time.time() < end:
        if c(): return True
        time.sleep(.01)
    return False


def test_worker_new_clips_at_once_older_ones_when_idle():
    todo, seen, idle = ["new", "old-1", "old-2"], [], [False]
    def one(f): seen.append(f); todo.remove(f)
    w = cc.Worker(lambda: list(todo), one, lambda: idle[0], every=.05); w.poke()
    assert _until(lambda: seen == ["new"]); time.sleep(.2); assert seen == ["new"]      # a render is running: the backlog waits
    idle[0] = True; assert _until(lambda: seen == ["new", "old-1", "old-2"])
    todo.append("newer"); w.poke(); assert _until(lambda: seen[-1] == "newer")


def test_worker_goes_on_after_a_failure():
    todo, seen = ["a", "b"], []
    def one(f):
        todo.remove(f)
        if f == "a": raise RuntimeError("boom")
        seen.append(f)
    cc.Worker(lambda: list(todo), one, lambda: True, every=.05).poke(); assert _until(lambda: seen == ["b"])


def test_the_app_checks_new_and_old_clips(tmp_path):
    from backend.tests import fake_app
    f = scene(); f[40:] = scene(seed=9)[40:] * .6 + 70
    with fake_app.running(tmp_path / "app") as omt:
        old = omt.out / "vid_1700000000_1.mp4"; _write(old, f); os.utime(old, (1700000000,) * 2)
        half = omt.out / "vid_1700000001_1.mp4"; half.write_bytes(b"still being written")
        omt.image()      # any new item wakes the check
        item = lambda: next(i for i in omt.get("/api/library")[1]["items"] if i["file"] == old.name)
        omt.wait(lambda: item().get("faults")); assert item()["faults"][0][0] == "cut" and omt.get("/api/library")[1]["counts"]["look"] == 1
        assert "faults" not in next(i for i in omt.get("/api/library")[1]["items"] if i["file"] == half.name)      # touched a moment ago and not filed yet
        assert omt.post("/api/marks", {"files": [old.name], "mark": "good"})[1]["ok"] and omt.get("/api/library")[1]["counts"]["look"] == 0


def test_switch_off_means_no_check(tmp_path):
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "app") as omt:
        s, j = omt.post("/api/writer-settings", {"quick_check": False}); assert j["ok"] and j["settings"]["quick_check"] is False
        f = scene(); f[40:] = scene(seed=9)[40:] * .6 + 70; old = omt.out / "vid_1700000000_1.mp4"; _write(old, f); os.utime(old, (1700000000,) * 2)
        omt.image(); time.sleep(.8); assert omt.get("/api/library")[1]["counts"]["look"] == 0


def test_a_clean_clip_says_it_was_checked(tmp_path):
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "app") as omt:
        old = omt.out / "vid_1700000000_1.mp4"; _write(old, scene()); os.utime(old, (1700000000,) * 2); omt.image()
        item = lambda: next(i for i in omt.get("/api/library")[1]["items"] if i["file"] == old.name)
        omt.wait(lambda: "faults" in item()); assert item()["faults"] == [] and omt.get("/api/library")[1]["counts"]["look"] == 0


def test_a_clip_that_cannot_be_filed_does_not_stop_the_others():
    """A full disk makes every note fail: the check goes on, tries that clip once, and does not spin."""
    todo, tried = ["a", "b", "c"], []
    def one(f):
        tried.append(f)
        if f == "a": raise OSError("No space left on device")
        todo.remove(f)
    cc.Worker(lambda: list(todo), one, lambda: True, every=.05).poke()
    assert _until(lambda: "c" in tried); time.sleep(.4); assert tried == ["a", "b", "c"]


def test_a_joined_clip_is_not_checked_for_cuts(tmp_path):
    """A film and a join have cuts on purpose."""
    from backend.tests import fake_app
    f = scene(); f[40:] = scene(seed=9)[40:] * .6 + 70
    with fake_app.running(tmp_path / "app") as omt:
        for n, name in enumerate(("vid_movie_1700000000_ab12.mp4", "vid_movie_1700000000_ab12_sfx5.mp4", "vid_1700000002_1.mp4")): _write(omt.out / name, f); os.utime(omt.out / name, (1700000000 + n,) * 2)
        omt.image(); by = lambda: {i["file"]: i for i in omt.get("/api/library")[1]["items"]}
        omt.wait(lambda: by()["vid_1700000002_1.mp4"].get("faults")); time.sleep(.6); d = by()
        assert "faults" not in d["vid_movie_1700000000_ab12.mp4"] and "faults" not in d["vid_movie_1700000000_ab12_sfx5.mp4"] and omt.get("/api/library")[1]["counts"]["look"] == 1
