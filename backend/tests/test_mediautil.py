import os, re, subprocess

import imageio_ffmpeg
import pytest

from backend import mediautil

FF = imageio_ffmpeg.get_ffmpeg_exe()


def _info(path):
    return subprocess.run([FF, "-hide_banner", "-i", path], capture_output=True, text=True).stderr


def _clip(path, secs=1, secret="SECRET-PROMPT-TEXT"):
    p = subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=duration={secs}:size=64x64:rate=12",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-metadata", f"prompt={secret}", "-metadata", f"comment={secret}", str(path)],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def _dur(info):
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def test_strip_removes_prompt_tag(tmp_path):
    f = tmp_path / "a.mp4"; _clip(f)
    before = _info(str(f)); assert "SECRET-PROMPT-TEXT" in before
    assert mediautil.strip_meta(str(f), FF) is True
    after = _info(str(f))
    assert "SECRET-PROMPT-TEXT" not in after and not re.search(r"^\s+prompt\s*:", after, re.M)
    assert abs(_dur(after) - _dur(before)) < 0.1
    assert "SECRET-PROMPT-TEXT" not in f.read_bytes().decode("latin-1")
    assert [p.name for p in tmp_path.iterdir()] == ["a.mp4"]   # no temp file left behind


def test_strip_failure_keeps_original(tmp_path):
    f = tmp_path / "bad.mp4"; f.write_bytes(b"not a video at all" * 50)
    orig = f.read_bytes()
    assert mediautil.strip_meta(str(f), FF) is False
    assert f.read_bytes() == orig
    assert [p.name for p in tmp_path.iterdir()] == ["bad.mp4"]


def test_strip_missing_file_is_false(tmp_path):
    assert mediautil.strip_meta(str(tmp_path / "nope.mp4"), FF) is False

def test_temp_name_not_matched_by_library_scan(tmp_path):
    n = os.path.basename(mediautil._tmp_name(str(tmp_path / "vid_1_2.mp4")))
    assert not (n.startswith(("img_", "vid_", "up_")) and n.endswith((".png", ".jpg", ".jpeg", ".webp", ".mp4")))
    assert os.path.dirname(mediautil._tmp_name(str(tmp_path / "vid_1_2.mp4"))) == str(tmp_path)


def test_strip_keeps_mtime(tmp_path):
    f = tmp_path / "a.mp4"; _clip(f); os.utime(f, (1_600_000_000, 1_600_000_123))
    assert mediautil.strip_meta(str(f), FF) is True
    st = os.stat(f); assert int(st.st_mtime) == 1_600_000_123 and int(st.st_atime) == 1_600_000_000
