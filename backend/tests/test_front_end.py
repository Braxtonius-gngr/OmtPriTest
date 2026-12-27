"""The new pages (2026-12-27): nothing that could be done before is gone, and the look keeps to its own rules.
These read the page's source; how it behaves in a browser was walked by hand (see the design document)."""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[2] / "frontend"
read = lambda name: (FRONT / name).read_text(encoding="utf-8")
PAGES = [p for p in sorted(FRONT.glob("*.js")) if p.name not in ("production.js",)]
CODE = "\n".join(p.read_text(encoding="utf-8") for p in PAGES)

# every field and button of the pages before this change (7df4440); a name ending in _* is made for each of p, i or k
OLD = """
im_model im_cust im_refs im_i2s im_prompt im_neg im_w im_h im_steps im_cfg im_seed im_batch im_lora im_loras im_pfx im_rules im_go
tr_ref tr_model tr_seed tr_sheet tr_mesh tr_go
rx_base rx_src rx_what rx_presets rx_orbit rx_elev rx_frame rx_focus rx_face rx_move rx_shots rx_angles rx_keep rx_model rx_seed rx_go
ex_at ex_seed ex_scene ex_go
vd_src vd_go
fm_routes fm_img fm_isteps fm_vid fm_vsteps fm_vcfg fm_vw fm_vh fm_vfps fm_seed fm_lora fm_loras fm_chain fm_cast fm_cast_clr fm_idea fm_style
fm_total fm_clip fm_beats fm_deep fm_create fm_upgrade fm_lock fm_add fm_allimg fm_allvid fm_movie fm_run_cx fm_run_pv fm_run_retry
op_model op_n op_seed op_q op_level op_desc op_avoid op_style op_start op_evolve op_export op_cont
cp_auto cp_redo cp_build cp_train cp_off cp_load cp_file cp_f cp_t cp_show cp_mo
ah_on ah_min ah_keep rn_err bx_ref bx_free bx_rst bx_upd
st_dev st_dt st_pfxon st_pfx st_rules st_req st_ban st_save
tb_setpin tb_unlock tb_remember tb_lock wp_text wp_save wp_reset wp_preset wp_sample wp_try wp_undo
""".split()
CLIP = "model cust prompt neg w h nf fps steps cfg seed lora loras vls vlf".split()


def test_every_old_control_is_still_there():
    gone = [i for i in OLD if f'id="{i}"' not in CODE]
    assert not gone, f"these controls are not on any page any more: {gone}"
    assert 'vidForm("vd"' in CODE and not [k for k in CLIP if f'id="${{p}}_{k}"' not in CODE]
    assert 'id="fm_t${i}"' in CODE and 'id="fm_l${i}"' in CODE and 'id="ex_${k}"' in CODE


def test_the_quick_edit_buttons_keep_their_words():
    """The owner's own one-tap edits and camera shots: same buttons, same words sent."""
    app = read("app.js")
    for k in ("nude", "zoomout", "zoomin", "hideface", "showface", "flaccid", "erect", "genitals2", "clear"): assert f'data-rp="{k}"' in app, k
    for k in ("oyster", "pov", "longup"): assert f'data-shot="{k}"' in app, k
    import hashlib
    words = app[app.index("const RX_PRESETS={"):app.index("$$(\"#rx_presets [data-rp]\")")] + app[app.index("const CAM={orbit:"):app.index("const camParts=")] + app[app.index("const SHOTS={"):app.index("$$(\"#rx_shots [data-shot]\")")]
    assert hashlib.sha256(re.sub(r"\s+", "", words).encode()).hexdigest() == "3164c66eebc69c3387ce2c1c261c95efff0e904c4468ed66a97f6bdbb01dbb50"


def test_old_links_still_open_something():
    app = read("app.js"); m = re.search(r"const PAGE=\{([^}]*)\}", app); assert m, "app.js has one table of addresses"
    table = dict(re.findall(r'(\w+):"(\w+)"', m.group(1))); html = read("index.html")
    for old in ("image", "video", "library", "film", "optimize", "settings", "captions", "running", "box"): assert f'id="p-{table[old]}"' in html, old
    for new in ("make", "library", "film", "activity", "more"): assert table[new] == new
    assert re.search(r'id="view-running"', html) and re.search(r'id="view-image"', html)      # what the old code draws into


def test_fonts_are_shipped():
    css = read("omt.css"); urls = re.findall(r"url\(([^)]+)\)", css); assert len(urls) >= 5
    for u in urls:
        u = u.strip("'\""); assert not re.match(r"(https?:)?//", u), f"{u} is fetched from somewhere else"
        assert u.startswith("data:") or (FRONT / u).is_file(), u
    assert (FRONT / "fonts" / "OFL.txt").is_file()
    assert "://" not in re.sub(r"<!doctype[^>]*>", "", read("index.html"), flags=re.I)


def test_omt_css_is_last():
    html = read("index.html"); sheets = re.findall(r'href="/static/([\w.-]+\.css)', html); assert sheets[-1] == "omt.css"
    body = [m.start() for m in re.finditer(r"<script ", html)]; assert body and html.index("/static/ui.js") < html.index("/static/app.js")


def test_no_small_type():
    css = re.sub(r"/\*.*?\*/", "", read("omt.css"), flags=re.S)
    small = [m.group(0) for m in re.finditer(r"font(?:-size)?:[^;}]*?(\d+(?:\.\d+)?)px", css) if float(m.group(1)) < 13]
    assert not small, small


def test_motion_can_be_switched_off():
    assert re.search(r"@media \(prefers-reduced-motion:\s*reduce\)", read("omt.css"))
