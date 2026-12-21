"""Fixes from the 12-16 live test: model pre-read, mini action band, film preview follows the working beat,
the movie caption steps aside while the movie plays."""
import os
import re
from pathlib import Path

from backend import prewarm

FRONT = Path(__file__).resolve().parents[2] / "frontend"


def _js():
    return (FRONT / "show.js").read_text(encoding="utf-8")


def _fn(src, name):
    i = src.index(f"function {name}(")
    j = src.index("\nfunction ", i + 1)
    return src[i:j]


# ---- 1. pre-read model files -----------------------------------------------------------------------------------
def _tree(tmp_path):
    blobs = tmp_path / "blobs"; blobs.mkdir()
    (blobs / "a").write_bytes(b"x" * 1000)
    (blobs / "b").write_bytes(b"y" * 500)
    snap = tmp_path / "snap"; (snap / "transformer").mkdir(parents=True)
    os.symlink(blobs / "a", snap / "transformer" / "m.safetensors")
    os.symlink(blobs / "b", snap / "model.bin")
    (snap / "config.json").write_text("{}")
    lora = tmp_path / "l.safetensors"; os.symlink(blobs / "a", lora)   # same blob twice: read once
    return snap, lora


def test_model_files_follow_links_and_skip_duplicates(tmp_path):
    snap, lora = _tree(tmp_path)
    fs = prewarm.model_files([str(snap), str(lora), None, str(tmp_path / "missing")])
    assert sorted(os.path.basename(f) for f in fs) == ["a", "b"]


def test_prewarm_reads_every_byte(tmp_path):
    snap, lora = _tree(tmp_path)
    out = prewarm.prewarm([str(snap), str(lora)], headroom=0, avail=10**9)
    assert out == {"files": 2, "bytes": 1500, "skipped": False}


def test_prewarm_skips_when_memory_is_short(tmp_path):
    snap, lora = _tree(tmp_path)
    out = prewarm.prewarm([str(snap)], headroom=0, avail=1000)
    assert out["skipped"] is True and out["bytes"] == 0


def test_loader_prewarms_before_loading():
    src = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    body = src[src.index("def _load(repo,"):src.index("pipe=cls.from_pretrained(src,**kw)")]
    assert "_prewarm(" in body
    assert body.index("_prewarm(") < body.index("from_pretrained(")


# ---- 2. mini: Keep / Again / Open in Library get their own band under the picture ---------------------------
def test_mini_fit_reserves_the_action_band():
    fit = _fn(_js(), "fitOut")
    assert re.search(r"ACT_BAND\s*", fit), fit
    assert "marginBottom" in fit
    assert re.search(r"const ACT_BAND\s*=\s*\d+", _js())


# ---- 3. film preview: the beat being worked on, not just the newest file ------------------------------------
def test_preview_prefers_the_beat_in_progress():
    pv = _fn(_js(), "previewOf")
    assert 'beatState(r,b,i)==="rendering"' in pv
    assert pv.index("rendering") < pv.rindex("newest(")


# ---- 4. the movie caption steps aside while the movie plays -------------------------------------------------
def test_caption_hidden_while_movie_plays():
    js = _js()
    assert re.search(r'Q\("\.sh-cap"\)\.hidden\s*=\s*p\.kind==="movie"&&!!pv\.__playing', _fn(js, "preview"))
    assert 'Q(".sh-cap").hidden=true' in _fn(js, "playMovie")
