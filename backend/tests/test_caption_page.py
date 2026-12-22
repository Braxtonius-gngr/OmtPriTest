"""The offline caption page: one self-contained file with every picture, safe against odd label text."""
import json
import os
import re
import subprocess
import sys

from PIL import Image

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts", "caption_page.py")


def test_page_holds_every_picture_and_label(tmp_path):
    src, v4 = tmp_path / "src", tmp_path / "v4"; src.mkdir(); v4.mkdir()
    for i in range(3): Image.new("RGB", (1200, 900), (i * 80, 20, 20)).save(src / f"p{i}.jpg")
    terms = dict(trigger="trig", fields=[dict(name="pose", terms=["standing"])], pairs=[], extras=["</script><b>"])
    (v4 / "caption-terms.json").write_text(json.dumps(terms))
    (v4 / "labels.json").write_text(json.dumps({"p1.jpg": dict(labels=dict(pose="standing"), extras=[], reviewed=True)}))
    out = tmp_path / "o.html"; r = subprocess.run([sys.executable, SCRIPT, str(out), str(src), str(v4)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    page = out.read_text(encoding="utf-8"); assert page.count("</script>") == 1 and "http://" not in page and "https://" not in page
    m = re.search(r"const T=(.*?),I=(\[.*?\]),KEY=", page, re.S)
    assert json.loads(m[1]) == terms; items = json.loads(m[2])
    assert [i["file"] for i in items] == ["p0.jpg", "p1.jpg", "p2.jpg"] and items[1]["reviewed"] and all(len(i["img"]) > 500 for i in items)
