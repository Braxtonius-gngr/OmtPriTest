"""How big a picture or clip is and how long it runs, read from the file header, and a clip's first frame for its tile."""
import json, os, subprocess, time
import imageio_ffmpeg, pytest
from PIL import Image
from backend import libmeta as lm

FF = imageio_ffmpeg.get_ffmpeg_exe()


def clip(path, *extra, size="160x90", secs=2, fps=24):
    subprocess.run([FF, "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:d={secs}:r={fps}", "-pix_fmt", "yuv420p", *extra, str(path)], check=True)
    return str(path)


def test_picture_size(tmp_path):
    p = tmp_path / "a.png"; Image.new("RGB", (832, 1216)).save(p)
    assert lm.probe(str(p)) == {"w": 832, "h": 1216}


def test_turned_photo_size(tmp_path):
    """A phone photo stored sideways with a "turn me" note shows upright, so its size is the turned one."""
    p = tmp_path / "a.jpg"; im = Image.new("RGB", (40, 30)); ex = im.getexif(); ex[274] = 6; im.save(p, exif=ex)
    assert lm.probe(str(p)) == {"w": 30, "h": 40}


@pytest.mark.parametrize("extra", [(), ("-movflags", "+faststart"), ("-f", "mp4", "-movflags", "frag_keyframe+empty_moov")])
def test_clip_size_and_length(tmp_path, extra):
    got = lm.probe(clip(tmp_path / "v.mp4", *extra))
    assert (got["w"], got["h"]) == (160, 90)
    if "frag_keyframe+empty_moov" not in extra: assert abs(got["s"] - 2) < .1


def test_clip_with_sound(tmp_path):

    subprocess.run([FF, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", "-f", "lavfi", "-i", "testsrc2=s=160x90:d=2:r=24", "-map", "0:a", "-map", "1:v", "-pix_fmt", "yuv420p", str(tmp_path / "s.mp4")], check=True)
    got = lm.probe(str(tmp_path / "s.mp4")); assert (got["w"], got["h"]) == (160, 90) and abs(got["s"] - 2) < .1      # the sound track is first and has no size


def test_unreadable_file_is_empty(tmp_path):
    for n, b in (("a.png", b"nope"), ("b.mp4", b"\0\0\0\x18ftypmp42" + b"\0" * 12), ("c.mp4", b""), ("d.mp4", b"\0\0\0\1moov" + b"\xff" * 20)):
        (tmp_path / n).write_bytes(b); assert lm.probe(str(tmp_path / n)) == {}, n
    assert lm.probe(str(tmp_path / "gone.png")) == {}


def test_sizes_are_kept(tmp_path, monkeypatch):
    Image.new("RGB", (10, 20)).save(tmp_path / "a.png"); s = lm.Sizes(str(tmp_path / "sizes.json"))
    assert s.of(str(tmp_path), ["a.png", "gone.png"]) == {"a.png": {"w": 10, "h": 20}, "gone.png": {}}
    monkeypatch.setattr(lm, "probe", lambda p: pytest.fail("read again: " + p))
    assert s.of(str(tmp_path), ["a.png"]) == {"a.png": {"w": 10, "h": 20}}
    assert lm.Sizes(str(tmp_path / "sizes.json")).of(str(tmp_path), ["a.png"]) == {"a.png": {"w": 10, "h": 20}}      # also after a restart


def test_changed_file_is_read_again(tmp_path):
    p = tmp_path / "a.png"; Image.new("RGB", (10, 20)).save(p); s = lm.Sizes(str(tmp_path / "sizes.json")); s.of(str(tmp_path), ["a.png"])
    Image.new("RGB", (64, 32)).save(p); os.utime(p, (time.time() + 5,) * 2)
    assert s.of(str(tmp_path), ["a.png"]) == {"a.png": {"w": 64, "h": 32}}


def test_a_broken_sizes_file_is_no_problem(tmp_path):
    (tmp_path / "sizes.json").write_text("{nope"); Image.new("RGB", (10, 20)).save(tmp_path / "a.png")
    assert lm.Sizes(str(tmp_path / "sizes.json")).of(str(tmp_path), ["a.png"])["a.png"] == {"w": 10, "h": 20}


def test_first_frame(tmp_path):
    src = clip(tmp_path / "v.mp4", size="640x360"); dst = str(tmp_path / "t.jpg")
    assert lm.first_frame(src, dst, FF) and Image.open(dst).size == (320, 180)
    (tmp_path / "bad.mp4").write_bytes(b"nope"); assert not lm.first_frame(str(tmp_path / "bad.mp4"), str(tmp_path / "b.jpg"), FF)
    assert not (tmp_path / "b.jpg").exists() and sorted(os.listdir(tmp_path)) == ["bad.mp4", "t.jpg", "v.mp4"]      # nothing half made left behind


def test_the_library_says_the_shape(tmp_path):
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "app") as omt:
        j = omt.image(width=96, height=64)[1]; clip(omt.out / "vid_9999999999_1.mp4")
        items = {i["file"]: i for i in omt.get("/api/library")[1]["items"]}
        assert (items[j["file"]]["w"], items[j["file"]]["h"]) == (96, 64) and "s" not in items[j["file"]]
        v = items["vid_9999999999_1.mp4"]; assert (v["w"], v["h"]) == (160, 90) and abs(v["s"] - 2) < .1
        s, b, h = omt.raw("/api/thumb/vid_9999999999_1.mp4"); assert s == 200 and b[:3] == b"\xff\xd8\xff"
        assert (omt.folder / "data" / "sizes.json").is_file() and omt.raw("/out/sizes.json")[0] == 404      # it names every file, hidden ones too: never served
        (omt.out / "vid_9999999998_1.mp4").write_bytes(b"nope"); assert omt.raw("/api/thumb/vid_9999999998_1.mp4")[0] == 404


def test_a_sharper_picture_for_the_viewfinder(tmp_path):
    """?big=1: a JPEG of at most 1280 px, kept beside the small one. A phone then loads a tenth of the PNG."""
    import io
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "app") as omt:
        Image.new("RGB", (2000, 1000), (200, 30, 30)).save(omt.out / "img_1_1.png")
        size = lambda q: Image.open(io.BytesIO(omt.raw("/api/thumb/img_1_1.png" + q)[1])).size
        assert size("") == (320, 160) and size("?big=1") == (1280, 640) and size("") == (320, 160)
        Image.new("RGB", (600, 900)).save(omt.out / "img_2_1.png"); assert Image.open(io.BytesIO(omt.raw("/api/thumb/img_2_1.png?big=1")[1])).size == (600, 900)   # never enlarged


def test_a_picture_still_being_written(tmp_path):
    """A render shows up in the library the moment its file appears; its small picture must not be an error, or half a picture."""
    import io, threading, time
    from PIL import Image
    from backend.tests import fake_app
    buf = io.BytesIO(); Image.effect_noise((900, 700), 60).convert("RGB").save(buf, "PNG"); whole = buf.getvalue()
    with fake_app.running(tmp_path / "app") as omt:
        f = omt.out / "img_1700000000_1.png"; f.write_bytes(whole[:len(whole) // 2])
        threading.Timer(.6, lambda: f.write_bytes(whole)).start()
        s, body, head = omt.raw("/api/thumb/img_1700000000_1.png?big=1"); assert s == 200 and Image.open(io.BytesIO(body)).load() is not None
        (omt.out / "img_1700000000_2.png").write_bytes(b"not a picture"); import os; os.utime(omt.out / "img_1700000000_2.png", (1700000000,) * 2)
        t = time.time(); assert omt.raw("/api/thumb/img_1700000000_2.png")[0] == 404 and time.time() - t < 1


def test_small_pictures_are_never_seen_half_made(tmp_path):
    """Two pages ask at once: the small picture appears whole or not at all, and nothing half-made stays behind."""
    from backend import libmeta
    src = tmp_path / "a.png"; Image.effect_noise((900, 700), 60).convert("RGB").save(src); out = tmp_path / "t"; out.mkdir(); dst = out / "a.jpg"
    real, seen = os.replace, []
    def replace(a, b): seen.append((os.path.exists(b), Image.open(a).size)); real(a, b)
    os.replace = replace
    try: assert libmeta.shrink(str(src), str(dst), 320, 80) is True
    finally: os.replace = real
    assert seen == [(False, (320, 249))] and Image.open(dst).size == (320, 249) and os.listdir(out) == ["a.jpg"]
    bad = tmp_path / "b.png"; bad.write_bytes(src.read_bytes()[:9000]); assert libmeta.shrink(str(bad), str(out / "b.jpg"), 320, 80) is False and os.listdir(out) == ["a.jpg"]


def test_a_hidden_pictures_small_copies_are_hidden_too(tmp_path):
    from backend.tests import fake_app
    with fake_app.running(tmp_path / "app") as omt:
        f = omt.image(seed=4711)[1]["file"]
        for q in ("", "?big=1"): assert omt.raw(f"/api/thumb/{f}{q}")[0] == 200
        copies = sorted(x.name for x in (omt.out / "thumbs").glob(f + "*")); assert len(copies) == 2 and all(omt.raw(f"/out/thumbs/{n}")[0] == 200 for n in copies)
        st = omt.post("/api/stacks", {"name": "s", "type": "model", "items": [f]})[1]["stack"]; assert omt.post(f"/api/stacks/{st['id']}/pin", {"pin": "2468"})[1]["ok"]
        assert [omt.raw(f"/out/thumbs/{n}")[0] for n in copies] == [404, 404]
