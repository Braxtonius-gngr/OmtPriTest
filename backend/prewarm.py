"""Read model files straight through before a loader maps them.

safetensors loads by memory-mapping and touching pages in scattered order. When the files have dropped out of the
page cache (another model ran in between), those scattered reads crawl on the network volume (~8 MB/s seen 12-16),
while one straight read of the same files runs at GB/s. Reading them first puts them in the page cache, so the
loader's own reads are then served from RAM. Skipped when the files would not fit in free memory.
"""
import concurrent.futures as cf
import os

EXTS = (".safetensors", ".bin", ".pt", ".pth", ".gguf", ".ckpt")


def model_files(roots):
    """Weight files under each root (a dir or a file), links resolved, each real file once."""
    seen, out = set(), []
    for r in roots or []:
        if not r:
            continue
        if os.path.isfile(r):
            cand = [r]
        elif os.path.isdir(r):
            cand = [os.path.join(d, f) for d, _, fs in os.walk(r, followlinks=True) for f in fs if f.endswith(EXTS)]
        else:
            continue
        for p in cand:
            rp = os.path.realpath(p)
            if rp in seen or not os.path.isfile(rp):
                continue
            seen.add(rp)
            out.append(rp)
    return out


def mem_available():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


def _read(path, bufsize=16 << 20):
    n = 0
    with open(path, "rb", buffering=0) as f:
        try:
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_SEQUENTIAL)
        except (AttributeError, OSError):
            pass
        mv = memoryview(bytearray(bufsize))
        while True:
            k = f.readinto(mv)
            if not k:
                break
            n += k
    return n


def prewarm(roots, headroom=8 << 30, workers=6, avail=None):
    """Read every weight file under `roots` once, in parallel. Returns {"files", "bytes", "skipped"}."""
    files = model_files(roots)
    if not files:
        return {"files": 0, "bytes": 0, "skipped": False}
    total = sum(os.path.getsize(p) for p in files)
    avail = mem_available() if avail is None else avail
    if total + headroom > avail:
        return {"files": len(files), "bytes": 0, "skipped": True}
    with cf.ThreadPoolExecutor(max(1, min(workers, len(files)))) as ex:
        n = sum(ex.map(_read, files))
    return {"files": len(files), "bytes": n, "skipped": False}
