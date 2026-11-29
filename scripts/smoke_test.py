"""Smoke-test every model in backend/models.py against a running server (one small request each).
Usage: python scripts/smoke_test.py [model_id ...]   (server on the tailnet IP; override with OMT_API)"""
import base64, glob, json, os, sys, time, urllib.request

API = os.environ.get("OMT_API", "http://100.114.250.70:8000")
ROOT = os.path.join(os.path.dirname(__file__), "..")
PROMPT_IMG = "a red apple on a wooden table, soft studio light, photorealistic"
PROMPT_VID = "the camera slowly orbits around the apple, gentle light flicker"

def post(path, body):
    req = urllib.request.Request(API + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=1800) as r: return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try: return e.code, json.load(e)
        except Exception: return e.code, {"ok": False, "error": str(e)}

def src_image():
    pngs = sorted(glob.glob(os.path.join(ROOT, "out", "img_*.png")))
    if not pngs: sys.exit("need one image in out/ first (generate any test image)")
    return "data:image/png;base64," + base64.b64encode(open(pngs[0], "rb").read()).decode()

models = json.load(urllib.request.urlopen(API + "/api/models"))
only = set(sys.argv[1:])
src = src_image()
results = []
for m in models:
    if only and m["id"] not in only: continue
    base = dict(model_id=m["id"], repo_id=m["repo_id"], seed=101, dtype="bf16")
    for k in ("ip_repo", "ip_subfolder", "ip_scale", "ip_weight", "ip_encoder", "cn_repo"):
        if m.get(k) is not None: base[k] = m[k]
    if m["kind"] == "t2i":
        g = m["defaults"].get("guidance", 4.0)
        body = dict(base, prompt=PROMPT_IMG, width=512, height=512, steps=min(m["defaults"]["steps"], 8), guidance=g)
        if m.get("ref_mode") in ("edit", "ipadapter"):   # exercise the reference-image path too
            body.update(ref_mode=m["ref_mode"], reference_images=[src])
        path = "/api/image"
    else:
        body = dict(base, prompt=PROMPT_VID, image=src, width=512, height=288, num_frames=17, fps=8,
                    steps=4, guidance=m["defaults"].get("guidance", 5.0))
        path = "/api/video"
    print(f"--- {m['id']} ({m['repo_id']}) ...", flush=True)
    t = time.time(); code, r = post(path, body); dt = time.time() - t
    res = dict(id=m["id"], http=code, ok=r.get("ok", False), secs=round(dt),
               file=r.get("file"), error=(r.get("error") or str(r.get("detail", "")))[:400] or None)
    results.append(res)
    print(("OK   " if res["ok"] else "FAIL ") + json.dumps(res), flush=True)

os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
json.dump(results, open(os.path.join(ROOT, "logs", "smoke_results.json"), "w"), indent=1)
print(f"### SMOKE DONE: {sum(r['ok'] for r in results)}/{len(results)} ok", flush=True)
