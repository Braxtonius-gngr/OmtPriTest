# Box control: status, logs, restart, free GPU, update. Lets the phone run the VM without SSH.
# Only reachable on the tailnet (the server is not exposed publicly), so no extra auth here.
import os, shutil, subprocess, time
from fastapi import APIRouter, Request
from . import privacy

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_DIR = os.environ.get("DATA_DIR", "/mnt/models")
LOG = os.path.join(ROOT, "logs", "server.log")
STARTED = time.time()
router = APIRouter(prefix="/api/box")


def _run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except Exception as e:
        return f"error: {e}"


def _detached(args):
    # New session so the child survives this server process being killed by the restart.
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    with open(os.path.join(ROOT, "logs", "box-actions.log"), "a") as f:
        subprocess.Popen(args, cwd=ROOT, stdout=f, stderr=f, start_new_session=True)


@router.get("/status")
def status():
    gpu = _run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                "--format=csv,noheader,nounits"])
    g = None
    if gpu and not gpu.startswith("error") and "," in gpu:
        n, used, tot, util = [x.strip() for x in gpu.splitlines()[0].split(",")]
        g = {"name": n, "mem_used_mb": int(used), "mem_total_mb": int(tot), "util_pct": int(util)}
    disk = None
    if os.path.ismount(DATA_DIR):
        d = shutil.disk_usage(DATA_DIR)
        disk = {"used_gb": round(d.used / 1e9, 1), "total_gb": round(d.total / 1e9, 1)}
    mem = {}
    try:
        for line in open("/proc/meminfo"):
            k, v = line.split(":")
            if k in ("MemTotal", "MemAvailable"): mem[k] = round(int(v.split()[0]) / 1e6, 1)
    except Exception:
        pass
    from . import app as _app  # loaded models live in app._cache
    return {"gpu": g, "gpu_raw": None if g else gpu, "volume": disk, "volume_mounted": disk is not None,
            "ram_gb": mem, "uptime_s": int(time.time() - STARTED),
            "loaded_models": [str(k) for k in getattr(_app, "_cache", {}).keys()],
            "busy": getattr(_app, "_gpu").locked() if hasattr(_app, "_gpu") else False,
            "commit": _run(["git", "log", "-1", "--format=%h %s"])}


@router.get("/logs")
def logs(request: Request, n: int = 60):
    if privacy.hiding(request):   # tracebacks in the raw log can quote prompts and writer replies
        return {"ok": False, "error": "unlock Troubleshooting to read the server log"}
    n = max(10, min(n, 400))
    try:
        with open(LOG, errors="replace") as f:
            return {"lines": f.readlines()[-n:]}
    except FileNotFoundError:
        return {"lines": ["(no logs/server.log yet)"]}


@router.post("/free")
def free():
    from . import app as _app
    import gc, torch
    if _app._gpu.locked():
        return {"ok": False, "msg": "a generation is running; try again when it finishes"}
    with _app._gpu:
        n = len(_app._cache); _app._cache.clear(); _app._TIMES.cool(); gc.collect()
        if torch.cuda.is_available(): torch.cuda.empty_cache()
    return {"ok": True, "msg": f"unloaded {n} model(s)"}


@router.post("/restart")
def restart():
    _detached(["bash", "-c", "sleep 1; bash omt.sh restart"])
    return {"ok": True, "msg": "restarting; the page reconnects in ~20-60 s"}


@router.post("/update")
def update():
    # Pull the current branch, then restart so backend changes load.
    out = _run(["git", "pull", "--ff-only"], timeout=60)
    if "error" in out.lower() or "fatal" in out.lower():
        return {"ok": False, "msg": out}
    _detached(["bash", "-c", "sleep 1; bash omt.sh restart"])
    return {"ok": True, "msg": out + "\nrestarting..."}
