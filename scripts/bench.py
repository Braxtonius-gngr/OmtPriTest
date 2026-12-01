"""One-shot benchmark of the OMT text->image pipelines against the live server.
Times each model at its own defaults (1024x1024), then tests the reference flow:
uses the first model's own output as a reference image for the edit-mode models.
Writes logs/bench_results.json and saves every result into out/."""
import base64, json, os, sys, time, urllib.request

BASE = "http://127.0.0.1:8000"
OUT = "/mnt/models/omt/out"

def post(path, body, timeout_s=900):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            j = json.loads(r.read())
        return time.time() - t0, j
    except Exception as e:
        return time.time() - t0, {"ok": False, "error": f"{type(e).__name__}: {e}"}

def data_url(path):
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()

models = json.load(urllib.request.urlopen(BASE + "/api/models", timeout=30))
t2i = [m for m in models if m["kind"] == "t2i"]
PROMPT = ("a woman in her late thirties, auburn hair in a low chignon, strong jaw, "
          "faint laugh lines, green eyes, plain white background, head and shoulders portrait")

rows = []
first_file = None
for m in t2i:
    d = m.get("defaults") or {}
    body = dict(repo_id=m["repo_id"], model_id=m["id"], prompt=PROMPT,
                width=d.get("width", 1024), height=d.get("height", 1024),
                steps=d.get("steps", 30), guidance=d.get("guidance", 4.0),
                seed=42, device="cuda", dtype="bf16")
    sys.stderr.write(f"running {m['id']} ({body['steps']} steps)...\n"); sys.stderr.flush()
    ms, j = post("/api/image", body)
    row = dict(id=m["id"], steps=body["steps"], ok=bool(j.get("ok")),
               seconds=round(ms / 1000, 1), file=j.get("file"), error=j.get("error"))
    rows.append(row)
    sys.stderr.write(f"  -> {row['ok']} in {row['seconds']}s {row['error'] or ''}\n"); sys.stderr.flush()
    if row["ok"] and first_file is None:
        first_file = os.path.join(OUT, row["file"])

# Reference flow: feed the first generated face back into the edit-mode models.
if first_file and os.path.exists(first_file):
    ref = data_url(first_file)
    sys.stderr.write(f"reference image: {first_file}\n"); sys.stderr.flush()
    for mid in ("qwen-omni-8", "qwen-omni-35"):
        m = next(x for x in models if x["id"] == mid)
        d = m.get("defaults") or {}
        body = dict(repo_id=m["repo_id"], model_id=mid, ref_mode=m["ref_mode"], prompt=PROMPT,
                    width=d.get("width", 1024), height=d.get("height", 1024),
                    steps=d.get("steps", 30), guidance=d.get("guidance", 4.0),
                    seed=42, device="cuda", dtype="bf16", reference_images=[ref])
        sys.stderr.write(f"running {mid} WITH REFERENCE...\n"); sys.stderr.flush()
        ms, j = post("/api/image", body)
        row = dict(id=mid + "+ref", steps=body["steps"], ok=bool(j.get("ok")),
                   seconds=round(ms / 1000, 1), file=j.get("file"), error=j.get("error"))
        rows.append(row)
        sys.stderr.write(f"  -> {row['ok']} in {row['seconds']}s {row['error'] or ''}\n"); sys.stderr.flush()

with open("/mnt/models/omt/logs/bench_results.json", "w") as f:
    json.dump(rows, f, indent=1)
print(json.dumps(rows, indent=1))
