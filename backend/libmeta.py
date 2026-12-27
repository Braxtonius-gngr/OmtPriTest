"""How big a picture or clip is and how long it runs, so a page can lay out a wall of them before a single one has loaded.

Pictures: Pillow reads the header. Clips: the `moov` box of the MP4 is read here (no ffmpeg, about a fifth of a millisecond).
What was read is kept in one small file, so a library of thousands costs one directory look per page.
"""
import json, os, struct, subprocess, tempfile, threading
from PIL import Image

TURNED = (5, 6, 7, 8)   # EXIF: stored on its side


def _boxes(f, end):
    """(type, start of the content, end) of each box from here to `end`."""
    while f.tell() + 8 <= end:
        at = f.tell(); size, kind = struct.unpack(">I4s", f.read(8)); head = 8
        if size == 1: size = struct.unpack(">Q", f.read(8))[0]; head = 16
        if size == 0: size = end - at
        if size < head or at + size > end: return
        yield kind, at + head, at + size
        f.seek(at + size)


def _mp4(path):
    end = os.path.getsize(path); w = h = 0; secs = 0.0
    with open(path, "rb") as f:
        moov = next(((a, b) for k, a, b in _boxes(f, end) if k == b"moov"), None)
        if not moov: return {}
        f.seek(moov[0])
        for kind, a, b in list(_boxes(f, moov[1])):
            if kind == b"mvhd":
                f.seek(a); v = f.read(1)[0]; f.seek(a + (20 if v else 12))
                scale, dur = struct.unpack(">IQ", f.read(12)) if v else struct.unpack(">II", f.read(8))
                secs = dur / scale if scale else 0.0
            elif kind == b"trak" and not w:
                f.seek(a)
                t = next((x for k, x, _ in _boxes(f, b) if k == b"tkhd"), None)
                if t is None: continue
                f.seek(t); v = f.read(1)[0]; f.seek(t + (52 if v else 40))
                m = struct.unpack(">9i", f.read(36)); tw, th = (x / 65536 for x in struct.unpack(">II", f.read(8)))
                if tw and th: w, h = (round(th), round(tw)) if m[0] == 0 and m[1] else (round(tw), round(th))   # a quarter turn in the matrix
    return {"w": w, "h": h, **({"s": round(secs, 2)} if secs else {})} if w and h else {}


def probe(path):
    """{"w", "h"} of a picture, {"w", "h", "s"} of a clip (s = seconds); {} when it can't be read."""
    try:
        if path.lower().endswith(".mp4"): return _mp4(path)
        with Image.open(path) as im:
            w, h = im.size
            if im.getexif().get(274) in TURNED: w, h = h, w
            return {"w": w, "h": h}
    except Exception: return {}


class Sizes:
    """probe() for many files of one folder, kept in a JSON file and read again when a file changed."""

    def __init__(self, path):
        self.path = path; self._lock = threading.Lock()
        try:
            with open(path) as f: self._d = {k: v for k, v in json.load(f).items() if isinstance(v, list) and len(v) == 3}
        except Exception: self._d = {}

    def of(self, folder, names):
        out, new = {}, False
        with self._lock:
            for n in names:
                p = os.path.join(folder, n)
                try: st = os.stat(p); key = [round(st.st_mtime, 3), st.st_size]
                except OSError: out[n] = {}; continue
                e = self._d.get(n)
                if not e or e[:2] != key: e = self._d[n] = [*key, probe(p)]; new = True
                out[n] = dict(e[2])
            if new: self._save()
        return out

    def _save(self):
        try:
            with open(self.path + ".tmp", "w") as f: json.dump(self._d, f, separators=(",", ":"))
            os.replace(self.path + ".tmp", self.path)
        except OSError: pass   # a full disk must not take the library down: the sizes are read again next time


def first_frame(src, dst, ffmpeg, px=320):
    """The clip's first frame as a small JPEG at `dst`. False (and no file) when the clip can't be read."""
    fd, tmp = tempfile.mkstemp(suffix=".jpg", dir=os.path.dirname(dst)); os.close(fd)
    try:
        subprocess.run([ffmpeg, "-y", "-v", "error", "-i", src, "-frames:v", "1", "-vf", f"scale='min({px},iw)':'min({px},ih)':force_original_aspect_ratio=decrease",
                        "-q:v", "4", tmp], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        if os.path.getsize(tmp) == 0: return False
        os.chmod(tmp, 0o644); os.replace(tmp, dst); return True
    except (OSError, subprocess.SubprocessError): return False
    finally:
        try: os.remove(tmp)
        except OSError: pass


def shrink(src, dst, px, quality):
    """A picture as a JPEG of at most `px` at `dst`, never enlarged. False (and no file) when it can't be read, as while it is being written."""
    fd, tmp = tempfile.mkstemp(suffix=".jpg", dir=os.path.dirname(dst)); os.close(fd)
    try:
        with Image.open(src) as im: im = im.convert("RGB")
        im.thumbnail((px, px)); im.save(tmp, "JPEG", quality=quality); os.chmod(tmp, 0o644); os.replace(tmp, dst); return True
    except (OSError, SyntaxError, ValueError): return False      # (Pillow raises SyntaxError for a broken PNG)
    finally:
        try: os.remove(tmp)
        except OSError: pass
