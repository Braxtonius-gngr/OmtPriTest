"""Torch-free media helpers (importable from tests)."""
import math, os, re, subprocess

TRIM_MAX = 36000.0   # seconds; a trim above 10 hours is nonsense


def trim_s(t):
    """A per-clip "first N seconds" as a positive finite float (clamped to TRIM_MAX), or None for 'the whole clip'."""
    try: t = float(t)
    except (TypeError, ValueError): return None
    if not math.isfinite(t) or t <= 0: return None
    return min(t, TRIM_MAX)


_DUR_RX = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")


def _duration(path, ffmpeg):
    """Seconds from `ffmpeg -i` stderr, or None when it can't be read."""
    try:
        err = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, text=True, timeout=60).stderr
    except Exception:
        return None
    m = _DUR_RX.search(err or "")
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None


def _tmp_name(path):
    """Temp file beside the clip. Dot-prefixed and not .mp4 so the library's legacy scan (vid_*/img_*/up_* + media extension) never lists it."""
    d, b = os.path.split(path)
    return os.path.join(d, f".{b}.strip{os.getpid()}.tmp")


def strip_meta(path, ffmpeg):
    """Drop all container metadata (ComfyUI's SaveVideo writes the whole workflow, prompt included, as a `prompt` tag) without
    re-encoding. Writes a temp file beside the clip, checks it (size > 0.9 x original, duration within 0.1 s), then replaces the
    original. Any failure leaves the original untouched and returns False."""
    tmp = _tmp_name(path)
    try:
        st = os.stat(path); orig = st.st_size
        d0 = _duration(path, ffmpeg)
        if orig <= 0 or d0 is None: return False
        p = subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", path, "-map_metadata", "-1", "-c", "copy",
                            "-movflags", "+faststart", "-f", "mp4", tmp], capture_output=True, text=True, timeout=600)
        if p.returncode != 0 or not os.path.isfile(tmp) or os.path.getsize(tmp) <= 0.9 * orig: return False
        d1 = _duration(tmp, ffmpeg)
        if d1 is None or abs(d1 - d0) > 0.1: return False
        os.utime(tmp, (st.st_atime, st.st_mtime))   # keep the library's date order
        os.replace(tmp, path)
        return True
    except Exception:
        return False
    finally:
        try:
            if os.path.exists(tmp): os.remove(tmp)
        except OSError: pass
