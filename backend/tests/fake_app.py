"""OMT's own server with a pretend graphics card, for tests that need the whole app: `python fake_app.py PORT FOLDER`.

backend/app.py imports torch, so the other tests read its text. Here the real app runs in its own process and in a throwaway
folder (its own out/, data/ and logs/), with a stand-in torch and a pretend picture model that takes STEP seconds a step.
It never talks to the writer, ComfyUI or a real card, so it is safe to run on the box beside the live server.
"""
import contextlib, json, os, shutil, socket, subprocess, sys, time, types, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STEP = float(os.environ.get("FAKE_STEP", "0.05"))


def _torch():
    t = types.ModuleType("torch")
    t.float16, t.bfloat16, t.float32, t.uint8, t.float8_e4m3fn = "fp16", "bf16", "fp32", "u8", "fp8"
    t.OutOfMemoryError = type("OutOfMemoryError", (RuntimeError,), {})
    t.device = lambda n="cpu": types.SimpleNamespace(type=str(n))
    class Generator:
        def __init__(self, device=None): self.seed = 0
        def manual_seed(self, n): self.seed = int(n); return self
    t.Generator = Generator
    t.nn = types.SimpleNamespace(Module=type("Module", (), {}), functional=types.SimpleNamespace())
    t.cuda = types.SimpleNamespace(is_available=lambda: False, empty_cache=lambda: None, mem_get_info=lambda *a: (70 << 30, 80 << 30), device_count=lambda: 1)
    t.is_tensor = lambda x: False
    t.no_grad = t.inference_mode = contextlib.nullcontext
    return t


def _pipe():
    from PIL import Image
    class Scheduler: timesteps = []; sigmas = None; step_index = None
    class Pipe:
        def __init__(self): self.scheduler = Scheduler(); self.scheduler.step = lambda *a, **k: (None,)
        def set_adapters(self, *a): pass
        def __call__(self, prompt=None, image=None, width=64, height=64, num_inference_steps=4, guidance_scale=0, generator=None, negative_prompt=None):
            if "break the card" in str(prompt): raise RuntimeError("the pretend card broke")
            self.scheduler.timesteps = list(range(num_inference_steps))
            for i in range(num_inference_steps): time.sleep(STEP); self.scheduler.step(None, i, None)
            return types.SimpleNamespace(images=[Image.new("RGB", (int(width), int(height)), ((generator.seed * 53) % 255, 80, 120))])
    return Pipe()


def main(port, folder):
    folder = Path(folder); shutil.copytree(ROOT / "backend", folder / "backend", ignore=shutil.ignore_patterns("__pycache__", "tests"))
    for d in ("out", "data", "logs"): (folder / d).mkdir()
    if os.environ.get("FAKE_OUT"): shutil.copy(os.environ["FAKE_OUT"], folder / "out")      # a file that an earlier version left there
    for d in ("frontend", "frontend_old"):
        if d == "frontend" or os.environ.get("FAKE_OLD"): (folder / d).symlink_to(ROOT / "frontend")
    os.environ["OMT_WRITER_PROMPTS"] = str(folder / "data" / "writer_prompts.json")      # its default is the live server's own file
    sys.modules["torch"] = _torch(); sys.path.insert(0, str(folder)); os.chdir(folder)
    from backend import app as A, comfy_h3, writerprompts
    assert all(Path(p).resolve().is_relative_to(folder.resolve()) for p in (A.OUT_DIR, A.DATA_DIR, writerprompts.DATA_PATH, A._EV_FILE)), "the test server must keep to its own folder"
    A._load = lambda *a, **k: (time.sleep(float(os.environ.get("FAKE_LOAD", "0"))), A._cache.setdefault("picture model", _pipe()))[1]      # it stays on the card, as the real one does
    A._writer_unload = comfy_h3.free = lambda *a, **k: None; A._writer_up = lambda: bool(os.environ.get("FAKE_WRITER"))
    A._decode_preview = lambda *a, **k: None
    if os.environ.get("FAKE_UNLOCK_MIN"): A.stacks.make_cookie.__defaults__ = (float(os.environ["FAKE_UNLOCK_MIN"]),)      # how long an entered PIN lasts
    if os.environ.get("FAKE_CAPS"):      # a folder with src/ (training pictures) and v4/ (caption-terms.json, labels.json)
        c = Path(os.environ["FAKE_CAPS"]); A.CAP_SRC, A.CAP_V4 = str(c / "src"), str(c / "v4"); A.CAP_TERMS, A.CAP_LABELS = A.CAP_V4 + "/caption-terms.json", A.CAP_V4 + "/labels.json"
    if os.environ.get("FAKE_PING"): A.PING.wait = float(os.environ["FAKE_PING"])      # how long it waits for a page to look before the phone is told
    import uvicorn; uvicorn.run(A.app, host="127.0.0.1", port=port, log_level="error")


class Client:
    """What the tests talk to: get / post return (status, json)."""
    def __init__(self, port, folder): self.base = f"http://127.0.0.1:{port}"; self.folder = Path(folder); self.out = self.folder / "out"
    def raw(self, path, body=None, timeout=30, headers=None):
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r: return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e: return e.code, e.read(), dict(e.headers)
    def get(self, path, **k): s, b, _ = self.raw(path, **k); return s, json.loads(b)
    def post(self, path, body=None, **k): s, b, _ = self.raw(path, body or {}, **k); return s, json.loads(b)
    def image(self, **k): return self.post("/api/image", dict(dict(repo_id="x/y", model_id="zimage-turbo", prompt="a red fox", width=64, height=64, steps=2, guidance=0, seed=5), **k))
    def job(self, jid):
        j = self.get("/api/jobs?preview=0")[1]; return next((x for x in j["running"] + j["recent"] if x["id"] == jid), None)
    def wait(self, cond, secs=10):
        end = time.time() + secs
        while time.time() < end:
            v = cond()
            if v: return v
            time.sleep(.02)
        raise AssertionError("waited too long")
    def done(self, jid, secs=10): return self.wait(lambda: (lambda j: j if j and j["status"] != "running" else None)(self.job(jid)), secs)


@contextlib.contextmanager
def running(folder, **env):
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    log = open(Path(folder).parent / (Path(folder).name + ".log"), "w+")
    p = subprocess.Popen([sys.executable, __file__, str(port), str(folder)], stdout=log, stderr=log, env={**os.environ, "PYTHONUNBUFFERED": "1", **{k: str(v) for k, v in env.items()}})
    c = Client(port, folder)
    try:
        for _ in range(600):
            if p.poll() is not None: log.seek(0); raise RuntimeError("the server did not start:\n" + log.read()[-3000:])
            try: c.get("/api/models", timeout=2); break
            except OSError: time.sleep(.05)
        yield c
    finally: p.terminate(); p.wait(10); log.close()


if __name__ == "__main__": main(int(sys.argv[1]), sys.argv[2])
