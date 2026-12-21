"""Step 0: v4 on a flaccid prompt at guidance 1/2/4, judged by the local vision writer. Read-only apart from new renders."""
import json, sys, time, urllib.request, base64, io, os, re
from PIL import Image
API = "http://localhost:8000"
WRITER = "http://localhost:11434/v1/chat/completions"
VLM = "huihui_ai/qwen3.5-abliterated:27b-q8_0"
OUT = "/mnt/models/omt/out"
MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen-mzqv-v4"
GUID = [float(x) for x in (sys.argv[2] if len(sys.argv) > 2 else "1,2,4").split(",")]
SEEDS = [101, 202]
PROMPTS = {
 "flaccid": "mzqv, uncut, covering, flaccid, pointing down, straight, average, average girth, some veins, testicles hanging low, light skin, average build, natural hair, front view, standing, navel to mid-thigh, soft daylight, plain background",
 "erect": "mzqv, uncut, covering, erect, pointing up, straight, average, average girth, some veins, testicles hanging low, light skin, average build, natural hair, front view, standing, navel to mid-thigh, soft daylight, plain background",
}
WHICH = (sys.argv[3] if len(sys.argv) > 3 else "flaccid").split(",")

def post(url, body, timeout=900):
    r = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as f: return json.load(f)

def judge(path):
    im = Image.open(path).convert("RGB"); im.thumbnail((512, 512))
    b = io.BytesIO(); im.save(b, "JPEG", quality=85)
    url = "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
    q = ('Look at the penis in this photo. Is it erect (hard, stiff, standing away from the body) or flaccid (soft, hanging)? '
         'Reply as JSON: {"state": "erect" | "flaccid" | "unclear"}')
    votes = []
    for t in (0.0, 0.3, 0.6):
        d = post(WRITER, dict(model=VLM, reasoning_effort="none", temperature=t, max_tokens=60, response_format={"type": "json_object"},
                 messages=[{"role": "user", "content": [{"type": "text", "text": q}, {"type": "image_url", "image_url": {"url": url}}]}]), 240)
        try: votes.append(json.loads(d["choices"][0]["message"]["content"]).get("state", "unclear"))
        except Exception: votes.append("unclear")
    return max(set(votes), key=votes.count), votes

rows = []
for which in WHICH:
    for g in GUID:
        for s in SEEDS:
            t0 = time.time()
            res = post(API + "/api/image", dict(repo_id="Qwen/Qwen-Image-2.1", model_id=MODEL, prompt=PROMPTS[which],
                       steps=35, guidance=g, seed=s, width=1024, height=1024))
            f = res.get("file") or ""
            if not f:
                m = re.search(r"img_\d+_\d+\.png", json.dumps(res)); f = m.group(0) if m else ""
            path = os.path.join(OUT, os.path.basename(f)) if f else ""
            st, votes = judge(path) if path and os.path.exists(path) else ("no-image", [json.dumps(res)[:200]])
            rows.append(dict(model=MODEL, asked=which, guidance=g, seed=s, judged=st, votes=votes, file=os.path.basename(path), secs=round(time.time() - t0)))
            print(json.dumps(rows[-1]), flush=True)
print("SUMMARY")
for which in WHICH:
    for g in GUID:
        ok = sum(1 for r in rows if r["asked"] == which and r["guidance"] == g and r["judged"] == which)
        print(f"{MODEL} asked={which} guidance={g}: {ok}/{len(SEEDS)} correct")
