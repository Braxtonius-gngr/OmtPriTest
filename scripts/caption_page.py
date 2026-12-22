"""Build one web page with every training picture and its labels inside, to fix captions with the box off.
  python scripts/caption_page.py OUT.html     Work is kept in that browser; "Save my labels" makes a labels file to load back later."""
import base64, io, json, os, sys
from PIL import Image, ImageOps
SRC = "/mnt/models/omt/ref_train"; V4 = "/mnt/models/omt/ref_train_v4"
if len(sys.argv) > 3: SRC, V4 = sys.argv[2:4]
terms = json.load(open(V4 + "/caption-terms.json")); lb = json.load(open(V4 + "/labels.json")); items = []
for f in sorted(x for x in os.listdir(SRC) if x.lower().endswith((".jpg", ".jpeg", ".png"))):
    im = ImageOps.exif_transpose(Image.open(os.path.join(SRC, f))).convert("RGB"); im.thumbnail((900, 900)); b = io.BytesIO(); im.save(b, "JPEG", quality=78)
    it = lb.get(f) or {}
    items.append(dict(file=f, labels=it.get("labels") or {}, extras=it.get("extras") or [], reviewed=bool(it.get("reviewed")), img=base64.b64encode(b.getvalue()).decode()))
js = lambda o: json.dumps(o, ensure_ascii=False).replace("<", "\\u003c")
page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "capoffline.html"), encoding="utf-8").read()
open(sys.argv[1], "w", encoding="utf-8").write(page.replace("/*TERMS*/null", js(terms)).replace("/*ITEMS*/null", js(items)))
print(len(items), "pictures", round(os.path.getsize(sys.argv[1]) / 1e6, 1), "MB")
