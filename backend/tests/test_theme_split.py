"""Task 10: quiet everyday pages (prism.css), glass only in the show (show.css, scoped under .show)."""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[2] / "frontend"

# effect names that lived in prism.css before the split
EFFECT_NAMES = ["pn-foil-a", "pn-foil-b", "pn-sheen", "pn-scan", "pn-spin", "pn-holo", "pn-trace", "pn-brackets"]
EFFECT_PROPS = ["repeating-linear-gradient", "backdrop-filter", "border-image", "mix-blend-mode",
                "feTurbulence", "conic-gradient", "dashed", "color-dodge"]


def _strip(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _blocks(css, media=()):
    """Yield (selector, body, media_stack) for every style rule; @keyframes yield ('@keyframes name', body, media)."""
    css = _strip(css)
    i, n = 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            break
        head = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        body = css[j + 1:k - 1]
        if head.startswith("@media") or head.startswith("@supports"):
            yield from _blocks(body, media + (head,))
        else:
            yield head, body, media
        i = k


def _read(name):
    return (FRONT / name).read_text(encoding="utf-8")


def test_prism_has_no_show_effects():
    css = _strip(_read("prism.css"))
    for name in EFFECT_NAMES:
        assert name not in css, name
    for prop in EFFECT_PROPS:
        assert prop not in css, prop
    # grain/scanline pseudo-elements and the sheen/foil pseudo-elements are gone
    assert not re.search(r"\.pn-page::(before|after)", css)
    assert not re.search(r"\.pn-panel::(before|after)", css)
    assert not re.search(r"\.pn-leaf::after", css)


def test_prism_keeps_the_quiet_set():
    css = _read("prism.css")
    for keep in ["--pn-ground", "--pn-gold", "--pn-ok", "--pn-warn", "--pn-bad", "Georgia", ".pn-serif", ".pn-over",
                 ".pn-panel", ".pn-btn", ".pn-tab", ".pn-ok", ".pn-bad"]:
        assert keep in css, keep


def test_show_css_effects_only_under_show():
    css = _read("show.css")
    seen = set()
    for sel, body, media in _blocks(css):
        if sel.startswith("@keyframes"):
            seen.add(sel)
            continue
        for part in [p.strip() for p in sel.split(",")]:
            assert part.startswith(".show"), f"unscoped selector in show.css: {part}"
        text = sel + body
        for name in EFFECT_NAMES:
            if name in text:
                seen.add(name)
    # the carbon weave, seam, foil and rim are present and scoped
    blob = _strip(css)
    for needle in ["repeating-linear-gradient", "dashed", "conic-gradient", "backdrop-filter", "mix-blend-mode"]:
        assert needle in blob, needle


def test_rim_is_static_and_never_in_reduced_motion():
    css = _read("show.css")
    rim = [(s, b, m) for s, b, m in _blocks(css) if "conic-gradient" in b and not s.startswith("@")]
    assert rim, "no rim rule"
    for sel, body, media in rim:
        assert "animation" not in body, sel
        assert not any("prefers-reduced-motion" in m for m in media), sel
    # no reduced-motion block may touch the rim (::before) or hide it
    for sel, body, media in _blocks(css):
        if any("prefers-reduced-motion" in m for m in media):
            assert "::before" not in sel and "rim" not in (sel + body).lower() and "conic" not in body, sel
            assert "display:none" not in body.replace(" ", "")
    # nothing in the whole file loops (no infinite animation anywhere)
    assert "infinite" not in _strip(css)


def test_foil_follows_pointer_with_defaults():
    css = _strip(_read("show.css"))
    assert "var(--mx" in css and "var(--my" in css
    assert re.search(r"--mx:\s*50%", css) and re.search(r"--my:\s*50%", css)


def test_touch_and_phone_rules():
    css = _read("show.css")
    media = {m for _, _, ms in _blocks(css) for m in ms}
    assert any(re.search(r"hover:\s*none", m) for m in media)
    phone = [(s, b) for s, b, ms in _blocks(css) if any(re.search(r"max-width:\s*600px", m) for m in ms)]
    assert phone
    assert any("backdrop-filter:none" in b.replace(" ", "") for _, b in phone)
    # backdrop-filter blur only ever applied outside the phone block
    for s, b, ms in _blocks(css):
        if "blur" in b and "backdrop-filter" in b:
            assert not any("max-width:600px" in m.replace(" ", "") for m in ms), s


def test_index_links_show_css_after_prism():
    html = _read("index.html")
    a, b = html.find("/static/prism.css"), html.find("/static/show.css")
    assert a > 0 and b > a
    assert re.search(r"/static/show\.css\?v=\d+", html)
