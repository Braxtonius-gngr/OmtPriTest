import importlib.util, json, os, subprocess, threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import imageio_ffmpeg
import pytest

FF = imageio_ffmpeg.get_ffmpeg_exe()
_spec = importlib.util.spec_from_file_location("strip_old_meta", "/mnt/models/build/strip_old_meta.py")
som = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(som)


def _clip(path, tag=None):
    cmd = [FF, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=12", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "use_metadata_tags"]
    if tag: cmd += ["-metadata", f"prompt={tag}"]
    assert subprocess.run(cmd + [str(path)], capture_output=True).returncode == 0


def _api(running):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            b = json.dumps({"running": running}).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def log_message(self, *a): pass
    srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


@pytest.fixture
def tree(tmp_path):
    out = tmp_path / "out"; (out / "trash").mkdir(parents=True); (tmp_path / "data").mkdir()
    _clip(out / "vid_1_a.mp4", "SECRET-ONE"); _clip(out / "vid_2_b.mp4", "SECRET-TWO"); _clip(out / "vid_3_c.mp4")
    _clip(out / "trash" / "vid_4_d.mp4", "SECRET-TRASH")
    return tmp_path


def test_dry_run_changes_nothing(tree):
    srv, api = _api([])
    before = {p: p.read_bytes() for p in (tree / "out").rglob("*.mp4")}
    c = som.main(str(tree / "out"), str(tree / "data"), api=api)
    srv.shutdown()
    assert c["seen"] == 3 and c["skipped_trash"] == 1 and c["failed"] == 0
    assert {p: p.read_bytes() for p in (tree / "out").rglob("*.mp4")} == before
    assert not (tree / "data" / "stripped_meta.jsonl").exists()


def test_apply_strips_and_logs(tree):
    srv, api = _api([{"id": "t1", "kind": "train"}])   # training alone does not block
    c = som.main(str(tree / "out"), str(tree / "data"), apply=True, api=api)
    srv.shutdown()
    assert c == dict(seen=3, stripped=2, skipped_trash=1, already_clean=1, failed=0)
    lines = [json.loads(l) for l in (tree / "data" / "stripped_meta.jsonl").read_text().splitlines()]
    assert len(lines) == 2 and {l["file"] for l in lines} == {"vid_1_a.mp4", "vid_2_b.mp4"}
    assert any("SECRET-ONE" in l["meta"] for l in lines) and all("t" in l for l in lines)
    assert b"SECRET-ONE" not in (tree / "out" / "vid_1_a.mp4").read_bytes()
    assert b"SECRET-TRASH" in (tree / "out" / "trash" / "vid_4_d.mp4").read_bytes()   # trash untouched
    c2 = som.main(str(tree / "out"), str(tree / "data"), apply=True, api=api if False else _api([])[1])
    assert c2["stripped"] == 0 and c2["already_clean"] == 3


def test_busy_refuses(tree):
    srv, api = _api([{"id": "v1", "kind": "video"}])
    with pytest.raises(SystemExit) as e:
        som.main(str(tree / "out"), str(tree / "data"), apply=True, api=api)
    srv.shutdown()
    assert e.value.code == 2
    assert b"SECRET-ONE" in (tree / "out" / "vid_1_a.mp4").read_bytes()


def test_other_tags_are_dirty(tmp_path):
    out = tmp_path / "out"; out.mkdir(); (tmp_path / "data").mkdir()
    p = out / "vid_9_z.mp4"
    cmd = [FF, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=12", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-movflags", "use_metadata_tags", "-metadata", "comment=SECRET-CMT", str(p)]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    assert "comment" in som._extra_tags(som._global_meta(str(p), FF))
    srv, api = _api([])
    c = som.main(str(out), str(tmp_path / "data"), apply=True, api=api); srv.shutdown()
    assert c["stripped"] == 1 and c["already_clean"] == 0 and b"SECRET-CMT" not in p.read_bytes()
