"""Extend a picture past its edges (outpainting) with PrunaAI's add-on for Qwen-Image 2.1. Pure: sizes, canvas, blend.

The add-on wants the photo on a larger canvas with the new area in flat gray, one fixed instruction, and its own six
sampling steps. frontend/extend.js repeats plan() for the live preview; test_extend.py keeps the two the same."""
import math
import numpy as np
from PIL import Image, ImageOps

INSTRUCTION = ("Outpaint the image: replace the solid gray areas with a seamless continuation of the scene, "
               "keeping the existing picture unchanged.")
SCENE = " Scene: "                       # the add-on's own form for an optional description
GRAY = (128, 128, 128)
SIGMAS = [1.0, 0.925, 0.85, 0.625, 0.375, 0.125]   # unshifted: the scheduler shifts them by image size
MIN_AREA, MAX_AREA = 1024 * 1024, 1536 * 1536      # trained from 1 to about 2 MP
MIN_KEPT = 1 / 6                         # trained keeping at least about a sixth of the canvas
MAX_PCT = 400

# Not in models.MODELS: it only extends, so it must not show up in the model pickers. Research licence: private use only.
SPEC = dict(id="qwen-extend", label="Qwen-Image 2.1 + P-Q outpaint, 6-step", kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit",
            loras=[dict(repo="PrunaAI/P-Q-Image-2.1", weight_name="p_q_image_2.1_6_steps_v0.2.safetensors", adapter="distill", scale=1.0),
                   dict(repo="PrunaAI/P-Q-Image-2.1-Outpaint", weight_name="p_q_image_2.1_outpaint_6_steps_v0.2.safetensors", adapter="outpaint", scale=1.0)])
SCHEDULER = dict(use_dynamic_shifting=True, shift=1.0, shift_terminal=None)


def _r(x): return int(math.floor(x + 0.5))


def _axis(photo, before, after):
    """Canvas length (a multiple of 32) and the space before the photo; an axis nothing is added to keeps its length."""
    add = before + after
    if add <= 0: return photo, 0
    full = _r((photo + add) / 32) * 32
    if full - photo < 16: full += 32
    return full, _r((full - photo) * before / add)


def plan(w, h, left, right, top, bottom):
    """Percentages of the picture's own width (left, right) and height (top, bottom) -> the canvas and the photo's box."""
    l, r, t, b = (max(0.0, float(v or 0)) for v in (left, right, top, bottom))
    if not all(math.isfinite(v) and v <= MAX_PCT for v in (l, r, t, b)): raise ValueError(f"each side can grow by at most {MAX_PCT}%")
    if l + r + t + b <= 0: raise ValueError("nothing to add: pick a shape, or type how much to add")
    l, r, t, b = w * l / 100, w * r / 100, h * t / 100, h * b / 100
    area = (w + l + r) * (h + t + b)
    k = math.sqrt(MAX_AREA / area) if area > MAX_AREA * 1.01 else math.sqrt(MIN_AREA / area) if area < MIN_AREA else 1.0
    pw, ph = max(16, _r(w * k)), max(16, _r(h * k))
    W, x = _axis(pw, l * k, r * k); H, y = _axis(ph, t * k, b * k)
    kept = pw * ph / (W * H)
    if kept < MIN_KEPT: raise ValueError("that is too much new space for one go: extend it part of the way, then extend the result")
    return dict(width=W, height=H, x=x, y=y, pw=pw, ph=ph, scale=k, kept=kept)


def prompt(scene):
    s = (scene or "").strip()
    return INSTRUCTION + (SCENE + s if s else "")


def canvas(photo, p):
    """(the photo at its size on the canvas, the canvas with flat gray where the model must paint)."""
    ph = photo.convert("RGB")
    if ph.size != (p["pw"], p["ph"]): ph = ph.resize((p["pw"], p["ph"]), Image.Resampling.LANCZOS)
    c = Image.new("RGB", (p["width"], p["height"]), GRAY); c.paste(ph, (p["x"], p["y"]))
    return ph, c


def resolution(p): return _r(math.sqrt(p["width"] * p["height"]))


def gen_size(p):
    """The size the pipeline really generates at (its calculate_dimensions), for the live preview."""
    a = resolution(p) ** 2; w = math.sqrt(a * p["width"] / p["height"]); h = w * p["height"] / p["width"]
    return round(w / 32) * 32, round(h / 32) * 32


def finish(out, photo, p):
    """The result at canvas size with the real photo put back over the model's redraw of it; only a thin strip along the
    joined edges is blended, so no line shows."""
    W, H, x, y = p["width"], p["height"], p["x"], p["y"]
    im = out.convert("RGB")
    if im.size != (W, H): im = im.resize((W, H), Image.Resampling.LANCZOS)
    pw, ph = photo.size; f = max(4, min(16, min(pw, ph) // 40))
    ax = np.ones(pw, np.float32); ay = np.ones(ph, np.float32); ramp = np.arange(1, f + 1, dtype=np.float32) / (f + 1)
    if x > 0: ax[:f] = ramp
    if x + pw < W: ax[-f:] = ramp[::-1]
    if y > 0: ay[:f] = ramp
    if y + ph < H: ay[-f:] = ramp[::-1]
    m = Image.fromarray((np.minimum(ax[None, :], ay[:, None]) * 255 + 0.5).astype(np.uint8))
    im.paste(photo, (x, y), m)
    return im


def load(data):
    """Picture bytes -> upright RGB, whole."""
    import io
    return ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
