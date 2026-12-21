"""Task 11: show.js core (adapter, film layout, stages, beats panel) — what Python can pin by reading the files."""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[2] / "frontend"


def _read(name):
    return (FRONT / name).read_text(encoding="utf-8")


def _strip_css(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _blocks(css, media=()):
    css = _strip_css(css)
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


UNLOCKED = re.compile(r"/\* unlocked-only \*/(.*?)/\* end unlocked-only \*/", re.S)

# prompt-bearing names: `sent` (also sent_image, .sent), `.prompt` / ["prompt"], `negative`, `motion`.
# "present"/"absent" and CSS's "reduced-motion" are not property reads and do not count.
BANNED = {
    "sent": re.compile(r"(?<![A-Za-z])sent(?![a-z])"),
    ".prompt": re.compile(r"\.prompt\b|\[\s*['\"]prompt['\"]\s*\]|\bprompt\s*:"),
    "negative": re.compile(r"negative", re.I),
    "motion": re.compile(r"(?<![-\w])motion"),
}


def _outside_unlocked(js):
    return UNLOCKED.sub("", js)


def test_show_never_reads_prompts():
    js = _read("show.js")
    rest = _outside_unlocked(js)
    for name, rx in BANNED.items():
        hits = [m.group(0) for m in rx.finditer(rest)]
        assert not hits, f"{name!r} used outside the unlocked-only block: {hits[:5]}"
    # Task 13: the mini panel (its source and renderer) is held to the same rule, section by section
    for sec in ("mini source", "mini renderer"):
        m = re.search(r"/\* " + sec + r" \*/(.*?)/\* end " + sec + r" \*/", js, re.S)
        assert m, f"no {sec} section"
        part = _outside_unlocked(m.group(1))
        for name, rx in BANNED.items():
            hits = [h.group(0) for h in rx.finditer(part)]
            assert not hits, f"{name!r} used in the {sec} outside an unlocked-only block: {hits[:5]}"
    # the mini adapter too (omtMini is pure and reads no model-fed field)
    adp = re.search(r"function omtMini\(.*?\n/\* end adapter \*/", js, re.S)
    assert adp, "no omtMini in the adapter"
    for name, rx in BANNED.items():
        assert not rx.search(adp.group(0)), f"{name!r} in omtMini"


def test_banned_patterns_catch_the_real_thing():
    # the guard itself: these must be caught, the harmless words must not
    for bad in ["j.sent", "b.sent_image", "x.prompt", 'o["prompt"]', "{prompt:1}", "s.negative", "b.motion"]:
        assert any(rx.search(bad) for rx in BANNED.values()), bad
    for ok in ["present", "absent", "(prefers-reduced-motion: reduce)", "prompts_hidden"]:
        assert not any(rx.search(ok) for rx in BANNED.values()), ok


def test_unlocked_block_is_gated_on_the_unlock():
    js = _read("show.js")
    blocks = UNLOCKED.findall(js)
    assert blocks, "no /* unlocked-only */ block"
    for b in blocks:
        flat = re.sub(r"\s+", "", b)
        assert "OMTPriv.unlocked||!OMTPriv.hiding" in flat, "unlocked-only block is not gated on OMTPriv"
        # the "What was sent" control lives only here
    assert "What was sent" in "".join(blocks)
    assert "What was sent" not in _outside_unlocked(js)


def test_renderer_reads_only_the_model():
    js = _read("show.js")
    m = re.search(r"/\* renderer \*/(.*?)/\* end renderer \*/", js, re.S)
    assert m, "no renderer section"
    body = m.group(1)
    for bad in ["fetch(", "/api/", "XMLHttpRequest", "omtJobs", "lock_summary", ".beats[", "run."]:
        assert bad not in body, f"renderer touches {bad!r}"


def test_adapter_is_pure():
    js = _read("show.js")
    m = re.search(r"/\* adapter \*/(.*?)/\* end adapter \*/", js, re.S)
    assert m, "no adapter section"
    body = m.group(1)
    for bad in ["fetch(", "document.", "innerHTML", "setTimeout"]:
        assert bad not in body, f"adapter is not pure: {bad!r}"
    # the five stages, in order
    assert re.search(r'\["Story",\s*"Looks",\s*"Stills",\s*"Clips",\s*"Stitch"\]', body)
    # the unchecked / unavailable wording from the spec
    assert "checks run when the clip lands" in body.lower()
    assert "not checked" in body


def test_public_api():
    js = _read("show.js")
    assert "window.OMTShow" in js
    for name in ["open", "minimise", "close", "adapters", "omtRun", "omtJob", "_render", "_model"]:
        assert re.search(r"\b" + name + r"\b", js), name


def test_polling_cadence_and_backoff():
    js = _read("show.js")
    assert re.search(r"POLL_MS\s*=\s*2000", js)          # production.js's cadence
    assert re.search(r"BACKOFF_MS\s*=\s*10000", js)      # after 3 failures
    assert re.search(r"fails\s*>=\s*3", js)


def test_foil_follows_pointer_per_panel_in_percent():
    js = _read("show.js")
    assert "getBoundingClientRect" in js
    assert re.search(r"setProperty\(\s*['\"]--mx['\"].*%", js)
    assert re.search(r"setProperty\(\s*['\"]--my['\"].*%", js)


def test_film_layout_constants():
    css = _read("show.css")
    flat = re.sub(r"\s+", "", _strip_css(css))
    assert "grid-template-columns:112pxminmax(0,1fr)124px" in flat
    assert "grid-template-rows:64pxminmax(0,1fr)" in flat
    assert "width:400px" in flat
    phone = [b.replace(" ", "") for s, b, ms in _blocks(css)
             if any(re.search(r"max-width:\s*600px", m) for m in ms) and "grid-template-rows" in b]
    assert any("auto92pxminmax(0,1fr)84px" in b for b in phone), "phone rows auto · 92px · 1fr · 84px"
    # the overlay is one viewport tall
    assert "100dvh" in flat


def test_no_loops_in_show_css():
    assert "infinite" not in _strip_css(_read("show.css"))


def test_task10_carryovers():
    css = _read("show.css")
    # content sits above the grain and scanlines
    assert any(".pn-page>*" in s.replace(" ", "") and "z-index:1" in b.replace(" ", "")
               for s, b, _ in _blocks(css))
    # the phone foil opacity applies to touch screens only: a narrow desktop window keeps the pointer foil
    for s, b, ms in _blocks(css):
        if "::after" in s and "opacity" in b and any(re.search(r"max-width:\s*600px", m) for m in ms):
            assert any(re.search(r"hover:\s*none", m) for m in ms), s


def test_index_loads_show_js():
    html = _read("index.html")
    assert re.search(r'<script src="/static/show\.js\?v=\d+"></script>', html)
    assert html.find("/static/priv.js") < html.find("/static/show.js")


# ---- fix round 1 ----------------------------------------------------------------------------------------------------
def _section(js, name):
    m = re.search(r"/\* " + name + r" \*/(.*?)/\* end " + name + r" \*/", js, re.S)
    assert m, name
    return m.group(1)


def test_split_beat_offered_like_production():
    js = _read("show.js")
    assert 'data-a="split">Split beat<' in js
    src = re.sub(r"\s+", "", _section(js, "source"))
    # production.js: canSplit = make_movie && not a lock && not already split; canPatch = people from the lock > 0
    assert 'split:!!r.make_movie&&b.split_state!=="split"' in src
    assert "patch:patchChoices(i).people.length>0" in src
    assert "isLock(r))return{split:false,patch:false}" in src
    ren = re.sub(r"\s+", "", _section(js, "renderer"))
    assert '${can.split?' in ren and '${can.patch?' in ren   # both buttons gated per beat


def test_more_slot_click_opens_then_closes():
    ren = re.sub(r"\s+", "", _section(_read("show.js"), "renderer"))
    assert "if(V.moreOn&&V.moreByClick)setMore(false);else{setMore(true);V.moreByClick=true;}" in ren


def test_hidden_page_media_paused_not_resumed():
    js = _read("show.js")
    show = re.search(r"function show\(\)\{(.*?)\nfunction hide\(", js, re.S).group(1)
    assert 'querySelectorAll("video,audio")' in show and ".pause()" in show
    hide = re.search(r"function hide\(\)\{(.*?)\n(?:function|//)", js, re.S).group(1)
    assert ".play(" not in hide


def test_focus_trap_yields_to_other_modals():
    flat = re.sub(r"\s+", "", _read("show.js"))
    assert "closest('[aria-modal=\"true\"]')" in flat


def test_opened_list_always_fits():
    css = _read("show.css")
    flat = re.sub(r"\s+", "", _strip_css(css))
    m = re.search(r"\.sh-det\{[^}]*min-height:min\((\d+)px,(\d+)%\)", flat)
    assert m and int(m.group(1)) <= 140 and int(m.group(2)) <= 30, "the detail must give way first"
    grid = [b.replace(" ", "") for s, b, ms in _blocks(css) if ".sh-list.grid" in s and any("min-width:601px" in x.replace(" ", "") for x in ms)]
    assert any("display:grid" in b and "repeat(2,minmax(0,1fr))" in b for b in grid)
    assert re.search(r'toggle\("grid",bs\.length>8\)', _read("show.js"))
