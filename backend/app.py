import io, base64, gc, inspect, json, os, time, traceback, urllib.request, urllib.error, threading
import numpy as np, torch, imageio
from PIL import Image, ImageOps
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, PrivateAttr
from .models import MODELS, ROUTES, CLIP_MAX, FRAME_RULE, HAS_SOUND
from .models import resolve_video_lora, video_lora_saves, video_lora_default, VLORA_STRENGTH, VLORA_ROOT
from . import comfy_h3, stacks, filmrun, castlock, checks, splitter
from .mediautil import trim_s as _trim_s
from . import mediautil as _mu
from . import again, clipcheck, libmeta, marks, ping, timing, turns
from . import ownwords as _own
from . import extend as _ext

app = FastAPI(title="Open Model Test")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
@app.middleware("http")
async def _no_cache(req, call_next):   # phones cache app.js hard; force revalidation so updates show on reload
    resp = await call_next(req)
    if req.url.path == "/" or req.url.path.startswith("/static"): resp.headers["Cache-Control"] = "no-cache"
    return resp
OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "out"); os.makedirs(OUT_DIR, exist_ok=True)
FRONT_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")   # never served: some of these files name hidden items
_TIMES = timing.Times(os.path.join(DATA_DIR, "timings.json"))
MODEL_BY_ID = {m["id"]: m for m in MODELS}
_cache = {}; _ip_done = set(); _cn_done = set()
# One GPU job at a time, first come first served (turns.py). While a job waits, the line asks whether it is still wanted:
# a cancelled one leaves at once. again.LAST.id is the job this thread opened last, so every endpoint that waits is covered.
def _here(): return getattr(again.LAST, "id", None)
def _still_wanted():
    if _is_cancelled(_here()): raise _Cancelled("cancelled by you before it started")
_BG = threading.local()   # .ev: set in a background render's own thread, told when the job has its place in line (_detached)
def _arrived():
    ev = getattr(_BG, "ev", None)
    if ev: ev.set()
_gpu = turns.Turns(arrive=_arrived, still=_still_wanted)

def _dtype(s): return {"fp16":torch.float16,"bf16":torch.bfloat16,"fp32":torch.float32}[s]
def _device(s): return torch.device(s) if (torch.cuda.is_available() or s!="cuda") else "cpu"
def _b64(img):
    b=io.BytesIO(); img.convert("RGB").save(b,"PNG")
    return "data:image/png;base64,"+base64.b64encode(b.getvalue()).decode()
def _ref_bytes(s):
    """A picture given as a data URL / base64, or as a server library reference "/out/<file>"."""
    s = (s or "").strip()
    if s.startswith("/out/"):
        with open(os.path.join(OUT_DIR, os.path.basename(s.split("?")[0])), "rb") as f: return f.read()
    return base64.b64decode(s.split(",")[-1])
class _FileErr(ValueError): pass
def _visible_files(files, request, kinds=None, what=None):
    """Client file names or "/out/<file>" refs -> basenames of real library files this caller may see.
    Raises _FileErr. A file in a hidden stack gets exactly the same answer as a missing one."""
    names = [os.path.basename(str(f).split("?")[0]) for f in (files or []) if f]
    if kinds:
        bad = [n for n in names if not n.lower().endswith(kinds)]
        if bad: raise _FileErr((what or "these files can't be used here") + ": " + ", ".join(bad))
    un = stacks.unlocked(request) if request is not None else set()
    gone = [n for n in names if not n or n.startswith(".") or stacks.is_hidden(n, un) or not os.path.isfile(os.path.join(OUT_DIR, n))]
    if gone: raise _FileErr("these files are not on the server: " + ", ".join(gone))
    return names
def _out_refs(*fields):
    """The "/out/<file>" references among picture fields (strings or lists); data URLs are not files."""
    out = []
    for v in fields:
        for s in (v if isinstance(v, (list, tuple)) else [v]):
            if isinstance(s, str) and s.strip().startswith("/out/"): out.append(s.strip())
    return out
def _refs_refused(request, *fields):
    """None when every /out/ reference is a file the caller may see; else the error response."""
    try: _visible_files(_out_refs(*fields), request); return None
    except _FileErr as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=404)
def _earlier(refs):
    """The jobs among reference pictures: "job:<id>" is the picture that job is still to make (it is ahead in the line)."""
    return [s[4:] for s in refs or [] if isinstance(s, str) and s.startswith("job:")]
def _jobs_refused(request, ids):
    """None when the caller may see every one of these jobs; a hidden one is answered like one that does not exist."""
    un = stacks.unlocked(request) if request is not None else set()
    for i in ids:
        with _JOBS_LOCK: j = dict(_JOBS.get(str(i)) or {})
        if not j or _job_hidden(j, un, FILM.hidden_jobs(un)): return JSONResponse({"ok": False, "error": f"no such job: {i}"}, status_code=404)
    return None
def _job_file(i): return (_JOBS.get(str(i)) or {}).get("file")
def _from_jobs(refs):
    """The same pictures with every "job:<id>" replaced by the file that job made."""
    out = []
    for s in refs:
        for i in _earlier([s]):
            f = _job_file(i); s = f and "/out/" + f
            if not f: raise ValueError(f"the picture it was to follow did not finish ({i})")
        out.append(s)
    return out
def _stack_refused(sid, request):
    if sid and not stacks._stack_or_404(sid, request): return JSONResponse({"ok": False, "error": "no such stack"}, status_code=404)
    return None
def _note_stack(r, request):
    """An entered PIN lasts 30 minutes, and a render can wait longer than that for the card. So whether its result may go into the
    stack it was asked for is decided when the request comes in; decided at the end, a picture for a hidden stack could land in the
    open Library."""
    sid, scope = getattr(r, "stack", None), getattr(request, "scope", None)
    if isinstance(sid, str) and isinstance(scope, dict) and stacks._stack_or_404(sid, request): scope["omt_into"] = sid
def _to_stack(sid, f, request):
    """Put a new output into the stack it was made for, the moment it exists. A note for the response, or None."""
    if not sid or not f: return None
    try: return _lib_stack_add(sid, [f], request)
    except Exception as e: return f"not added to the stack: {type(e).__name__}: {e}"
def _pil(b64,w,h):
    """Decode a picture (data URL or /out/ reference) and centre-crop to w x h (keeps aspect)."""
    im=Image.open(io.BytesIO(_ref_bytes(b64))).convert("RGB")
    return ImageOps.fit(im,(w,h),method=Image.Resampling.LANCZOS)
def _pil_keep(b64, max_area=1536*1536):
    """Decode a picture whole, in its own shape; only shrunk (aspect kept) when larger than max_area pixels."""
    im=ImageOps.exif_transpose(Image.open(io.BytesIO(_ref_bytes(b64)))).convert("RGB")
    if im.width*im.height>max_area:
        k=(max_area/(im.width*im.height))**0.5; im=im.resize((max(16,int(im.width*k)),max(16,int(im.height*k))),Image.Resampling.LANCZOS)
    return im
def _frames_to_pil(fr):
    if isinstance(fr,(list,tuple)) and fr and isinstance(fr[0],Image.Image): return list(fr)
    if torch.is_tensor(fr):
        fr=fr.detach().cpu()
        if fr.dim()==4 and fr.shape[1]==3: fr=fr[0]
        fr=(fr*255).clamp(0,255).to(torch.uint8).numpy()
    a=np.asarray(fr)
    if a.ndim==4: a=a[0]
    if a.shape[-1]!=3: a=np.transpose(a,(1,2,0))
    return [Image.fromarray(x) for x in a]
def _save_video(pils,fps,name):
    p=os.path.join(OUT_DIR,name)
    with imageio.get_writer(p,fps=fps,codec="libx264",quality=8) as w:
        for x in pils: w.append_data(np.asarray(x))
    return p
def _accepted(pipe,c):
    ps=set(inspect.signature(pipe.__call__).parameters)
    return {k:v for k,v in c.items() if k in ps}
def _spec(model_id,repo_id):
    """Loader extras from models.py, only when the request still uses that entry's repo."""
    m=MODEL_BY_ID.get(model_id or "")
    return m if m and m["repo_id"]==repo_id else {}
def _evict():
    """One pipeline resident at a time: these models don't fit in 48 GB together."""
    _cache.clear(); gc.collect(); _TIMES.cool()
    if torch.cuda.is_available(): torch.cuda.empty_cache()
def _fp8(model,dt):
    """fp8 storage / bf16 compute. LoRA layers are skipped: they have no upcast hook of their own."""
    from diffusers.hooks.layerwise_casting import DEFAULT_SKIP_MODULES_PATTERN
    model.enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn, compute_dtype=dt,
                                   skip_modules_pattern=(*DEFAULT_SKIP_MODULES_PATTERN, "lora_"))
    return model

def _local(repo):
    """Cached snapshot dir for a hub repo (no network: diffusers' shard loader calls the Hub API
    even when cached, which failed intermittently). Falls back to the repo id if not cached."""
    from huggingface_hub.constants import HF_HUB_CACHE
    d=os.path.join(HF_HUB_CACHE,"models--"+repo.replace("/","--"))
    try: return os.path.join(d,"snapshots",open(os.path.join(d,"refs","main")).read().strip())
    except OSError: return repo
def _prewarm(repo,spec,lora):
    """Read the model's weight files straight through first (backend/prewarm.py): a cold load otherwise crawls."""
    from . import prewarm
    spec=spec or {}; roots=[_local(repo)]
    sf=spec.get("single_file")
    if sf: roots+=[_local(sf["base"]),os.path.join(_local(sf["repo"]),sf["filename"])]
    fpk=spec.get("framepack")
    if fpk: roots+=[_local(fpk["transformer_repo"]),_local(fpk["image_encoder_repo"])]
    roots+=[os.path.join(_local(l["repo"]),l["weight_name"]) for l in spec.get("loras",[])]
    if lora: roots.append(lora if os.path.exists(lora) else _local(lora))
    t=time.time()
    try: out=prewarm.prewarm(roots)
    except Exception as e: print(f"[prewarm] skipped: {type(e).__name__}: {e}"); return
    if out["bytes"]: print(f"[prewarm] read {out['files']} files, {out['bytes']/2**30:.1f} GB in {time.time()-t:.1f}s")
    elif out["skipped"]: print(f"[prewarm] skipped: {out['files']} files would not fit in free memory")
def _assemble(src,pipe_cls,given,dt):
    """Build a pipeline from model_index.json, using pre-built components from `given`.
    Needed because from_pretrained re-loads components whose __init__ arg has a default
    (e.g. Wan's transformer/transformer_2) even when they are passed in."""
    import diffusers, transformers
    mi=json.load(open(os.path.join(src,"model_index.json")))
    cls=getattr(diffusers,pipe_cls or mi["_class_name"])
    sig=inspect.signature(cls.__init__).parameters; comps={}
    for k,v in mi.items():
        if k.startswith("_") or k not in sig: continue
        if k in given: comps[k]=given[k]; continue
        if not isinstance(v,list): comps[k]=v; continue
        if v[0] is None: comps[k]=None; continue
        C=getattr({"diffusers":diffusers,"transformers":transformers}[v[0]],v[1])
        extra={"torch_dtype":dt} if issubclass(C,torch.nn.Module) else {}
        comps[k]=C.from_pretrained(src,subfolder=k,**extra)
    for k in given:
        if k in sig and k not in comps: comps[k]=given[k]
    return cls(**comps)

# ai-toolkit trains Qwen-Image MLP LoRA on the FUSED gate_up projection (4096->24576), but the
# diffusers model keeps gate and up SEPARATE (img_mlp.gate_layer + img_mlp.proj, each ->12288), so
# the fused delta was silently dropped. Split lora_B into its two halves (gate first, up second),
# sharing lora_A; img_mlp.out already matches. LoRAs without a gate_up key (OMNI, Wan) pass through.
def _load_one_lora(pipe, repo, weight_name, adapter, extra):
    import os
    from safetensors.torch import load_file
    path = _local(repo)
    f = os.path.join(path, weight_name) if weight_name else None
    if f and os.path.isfile(f):
        try:
            sd = load_file(f)
            if any(k.startswith("diffusion_model.") for k in sd):   # ComfyUI naming -> diffusers naming
                sd = {("transformer." + k[len("diffusion_model."):]) if k.startswith("diffusion_model.") else k: v for k, v in sd.items()}
            if any(".img_mlp.gate_up.lora_" in k for k in sd) or any(k.startswith("transformer.") for k in sd):
                nsd = {}
                for k, v in sd.items():
                    if ".img_mlp.gate_up.lora_A" in k:
                        b = k.replace(".img_mlp.gate_up.lora_A", ".img_mlp.{}.lora_A")
                        nsd[b.format("gate_layer")] = v
                        nsd[b.format("proj")] = v.clone()
                    elif ".img_mlp.gate_up.lora_B" in k:
                        h = v.shape[0] // 2
                        b = k.replace(".img_mlp.gate_up.lora_B", ".img_mlp.{}.lora_B")
                        nsd[b.format("gate_layer")] = v[:h].clone()
                        nsd[b.format("proj")] = v[h:].clone()
                    else:
                        nsd[k] = v
                pipe.load_lora_weights(nsd, adapter_name=adapter, **extra)
                return
        except Exception as e:
            print("[warn] lora MLP split fell back to default load:", e)
    pipe.load_lora_weights(path, weight_name=weight_name, adapter_name=adapter, **extra)

def _load(repo,variant,dt,dev,lora,lscale,ref_mode="none",ip_repo=None,ip_sub=None,cn_repo=None,
          ip_weight=None,ip_enc=None,spec=None):
    spec=spec or {}
    key=(repo,variant,str(dt),str(dev),lora,lscale,ref_mode,ip_repo,ip_sub,cn_repo,ip_weight,ip_enc,spec.get("id"))
    if key in _cache: return _cache[key]
    _evict()
    _t_load = time.time(); _event(f"loading model {spec.get('id') or repo}", "info", _prog.get("job"))
    comfy_h3.free()   # ComfyUI shares this GPU: make it unload first
    _writer_unload()   # and the LLM writer
    _prewarm(repo,spec,lora)
    import diffusers
    kw=dict(torch_dtype=dt, **spec.get("pipe_kw",{}))
    if variant: kw["variant"]=variant
    src=_local(repo); fp8=list(spec.get("fp8",[])); given={}; preloaded=set()
    dm={"device_map":str(dev)} if str(dev).startswith("cuda") else {}
    sf=spec.get("single_file")
    if sf:
        src=_local(sf["base"]); ckpt=os.path.join(_local(sf["repo"]),sf["filename"])
        tr=diffusers.WanTransformer3DModel.from_single_file(ckpt,config=src,subfolder="transformer",torch_dtype=dt)
        if "transformer" in fp8: _fp8(tr,dt); fp8.remove("transformer")
        given.update(transformer=tr.to(dev), transformer_2=None, boundary_ratio=None)
        gc.collect(); torch.cuda.empty_cache()
    fpk=spec.get("framepack")
    if fpk:
        import transformers
        tr=diffusers.HunyuanVideoFramepackTransformer3DModel.from_pretrained(_local(fpk["transformer_repo"]),torch_dtype=dt)
        ie=transformers.SiglipVisionModel.from_pretrained(_local(fpk["image_encoder_repo"]),subfolder="image_encoder",torch_dtype=dt)
        fe=transformers.SiglipImageProcessor.from_pretrained(_local(fpk["image_encoder_repo"]),subfolder="feature_extractor")
        given.update(transformer=tr, image_encoder=ie, feature_extractor=fe)   # CPU; cpu_offload places them
        gc.collect(); torch.cuda.empty_cache()
    if fp8:  # big components one at a time, straight onto the GPU, then fp8 storage there.
        # Staging them in CPU RAM first OOM-killed the server on Wan 2.2 (2x14B > 56 GB RAM).
        # Any LoRA for that component is applied while it is still bf16 (PEFT creates LoRA weights in
        # the base layer's dtype, so loading into fp8 storage breaks the matmul and loses precision).
        mi=json.load(open(os.path.join(src,"model_index.json")))
        pcls=getattr(diffusers,spec.get("pipeline") or mi["_class_name"])
        for comp in fp8:
            cls=getattr(diffusers,mi[comp][1])
            m=cls.from_pretrained(src,subfolder=comp,torch_dtype=dt,**dm)
            for l in spec.get("loras",[]):
                if ("transformer_2" if l.get("transformer_2") else "transformer")!=comp: continue
                sd=pcls.lora_state_dict(_local(l["repo"]),weight_name=l["weight_name"])
                pcls.load_lora_into_transformer(sd,transformer=m,adapter_name=l["adapter"])
                preloaded.add(l["adapter"])
            given[comp]=_fp8(m,dt).to(dev)
            gc.collect(); torch.cuda.empty_cache()
    if given: pipe=_assemble(src,spec.get("pipeline"),given,dt)
    else:
        cls=getattr(diffusers,spec["pipeline"]) if spec.get("pipeline") else diffusers.DiffusionPipeline
        pipe=cls.from_pretrained(src,**kw)
    names,weights=[],[]
    for l in spec.get("loras",[]):
        names.append(l["adapter"]); weights.append(l.get("scale",1.0))
        if l["adapter"] in preloaded: continue
        extra={"load_into_transformer_2":True} if l.get("transformer_2") else {}
        _load_one_lora(pipe, l["repo"], l["weight_name"], l["adapter"], extra)
    if lora:
        pipe.load_lora_weights(_local(lora) if "/" in lora and not os.path.exists(lora) else lora, adapter_name="lora")
        names.append("lora"); weights.append(1.0 if lscale is None else lscale)
    if names: pipe.set_adapters(names, adapter_weights=weights)
    if ref_mode=="ipadapter" and ip_repo and key not in _ip_done:
        try:
            kw2=dict(subfolder=ip_sub or "", weight_name=ip_weight)
            if ip_enc: kw2["image_encoder_folder"]=ip_enc
            pipe.load_ip_adapter(_local(ip_repo), **kw2)
            _ip_done.add(key)
        except Exception as e: print("[warn] IP-Adapter:",e)
    if cn_repo and key not in _cn_done:
        try: pipe.load_controlnet(cn_repo); _cn_done.add(key)
        except Exception as e: print("[warn] ControlNet:",e)
    def _too_big(pp, frac=0.8):   # OMT_AUTO_OFFLOAD=1 (48 GB cards): offload any pipeline that would not fit whole on the GPU
        tot=sum(sum(q.numel()*q.element_size() for q in m.parameters()) for m in pp.components.values() if isinstance(m,torch.nn.Module))
        return tot > frac*torch.cuda.get_device_properties(0).total_memory
    def _split2(pp):   # 2 visible GPUs: biggest component alone on cuda:0, the rest on cuda:1; hooks move tensors between them
        if torch.cuda.device_count()<2: return False
        from accelerate.hooks import add_hook_to_module, AlignDevicesHook
        mods={n:m for n,m in pp.components.items() if isinstance(m,torch.nn.Module)}
        sz={n:sum(q.numel()*q.element_size() for q in m.parameters()) for n,m in mods.items()}
        big=max(sz,key=sz.get)
        if sz[big]>0.85*torch.cuda.get_device_properties(0).total_memory: return False
        if sum(v for n,v in sz.items() if n!=big)>0.85*torch.cuda.get_device_properties(1).total_memory: return False
        for n,m in mods.items():
            d=torch.device("cuda:0" if n==big else "cuda:1")
            m.to(d); add_hook_to_module(m, AlignDevicesHook(execution_device=d, io_same_device=True))
        return True
    if not spec.get("cpu_offload") and os.environ.get("OMT_AUTO_OFFLOAD")=="1" and _too_big(pipe, float(os.environ.get("OMT_SPLIT_FRAC","0.6"))) and _split2(pipe):
        _event("model is bigger than one GPU: split across 2 GPUs", "info", _prog.get("job"))
    elif spec.get("cpu_offload") or (os.environ.get("OMT_AUTO_OFFLOAD")=="1" and _too_big(pipe)):
        _event("model is bigger than this GPU: CPU offload on", "info", _prog.get("job")); pipe.enable_model_cpu_offload()
    else: pipe=pipe.to(dev)
    _cache[key]=pipe
    _event(f"model ready after {time.time()-_t_load:.0f}s: {spec.get('id') or repo}", "info", _prog.get("job"))
    return pipe
# ---- live progress: every pipeline calls scheduler.step once per denoising step (MOSS has no callback
# hook), so wrapping it gives a universal step counter + the current latents for a cheap preview decode.
_prog = {"job": None, "phase": "idle", "step": 0, "total": 0, "preview": None, "t": 0}
PREVIEW_EVERY = 0.4   # seconds between preview decodes (each one costs a small VAE decode)

def _small(z, cap=64):
    """Downscale 4D/5D latents spatially so the preview decode stays cheap in time and VRAM."""
    h, w = z.shape[-2:]; f = cap / max(h, w)
    if f >= 1: return z
    size = (max(1, round(h * f)), max(1, round(w * f)))
    if z.ndim == 5:
        b, c, t = z.shape[:3]
        z = z.permute(0, 2, 1, 3, 4).reshape(b * t, c, h, w)
        z = torch.nn.functional.interpolate(z.float(), size=size, mode="bilinear").to(z.dtype)
        return z.reshape(b, t, c, *size).permute(0, 2, 1, 3, 4)
    return torch.nn.functional.interpolate(z.float(), size=size, mode="bilinear").to(z.dtype)

def _decode_preview(pipe, lat, h, w):
    """Decode the current noisy latents to a small PIL image, per pipeline family. None if unsupported."""
    vae = getattr(pipe, "vae", None)
    if vae is None: return None
    cfg = vae.config; name = type(pipe).__name__
    z = lat[:1].detach()
    if hasattr(vae, "bn"):                                   # MOSS (FLUX.2 VAE): bn-denorm, unshuffle 2x2
        z = z.to(vae.dtype); bn = vae.bn; eps = cfg.batch_norm_eps
        z = z * (bn.running_var + eps).sqrt().to(z).view(1, -1, 1, 1) + bn.running_mean.to(z).view(1, -1, 1, 1)
        b, c, hh, ww = z.shape
        z = z.reshape(b, c // 4, 2, 2, hh, ww).permute(0, 1, 4, 2, 5, 3).reshape(b, c // 4, 2 * hh, 2 * ww)
        x = vae.decode(_small(z), return_dict=False)[0]
    elif name.startswith("LTX"):                             # packed [B, seq, C]: first latent frame only
        sp, tp = pipe.transformer_spatial_patch_size, pipe.transformer_temporal_patch_size
        lh, lw = h // pipe.vae_spatial_compression_ratio, w // pipe.vae_spatial_compression_ratio
        if z.ndim == 3:   # LTXPipeline steps on packed latents; the image2video pipeline unpacks them first
            lf = z.shape[1] // ((lh // sp) * (lw // sp))
            z = pipe._unpack_latents(z, lf, lh, lw, sp, tp)
        z = z[:, :, -1:]   # last latent frame: where the motion ends up (frame 0 is just the input image)
        z = pipe._denormalize_latents(z, vae.latents_mean, vae.latents_std, cfg.scaling_factor).to(vae.dtype)
        kw = {"temb": torch.zeros(1, device=z.device, dtype=z.dtype)} if cfg.timestep_conditioning else {}
        x = vae.decode(_small(z), return_dict=False, **kw)[0][:, :, 0]
    elif getattr(cfg, "latents_mean", None) is not None:     # Wan-style VAE (Qwen-Image, Wan)
        if z.ndim == 3: z = pipe._unpack_latents(z, h, w, pipe.vae_scale_factor)   # Qwen packs latents
        z = z[:, :, -1:].to(vae.dtype)
        m = torch.tensor(cfg.latents_mean).view(1, -1, 1, 1, 1).to(z)
        s = torch.tensor(cfg.latents_std).view(1, -1, 1, 1, 1).to(z)
        x = vae.decode(_small(z * s + m), return_dict=False)[0][:, :, 0]
    elif z.ndim == 4:                                        # SD-style (Z-Image)
        z = z.to(vae.dtype) / cfg.scaling_factor + (getattr(cfg, "shift_factor", None) or 0)
        x = vae.decode(_small(z), return_dict=False)[0]
    else: return None
    x = ((x[0].float().clamp(-1, 1) + 1) * 127.5).permute(1, 2, 0).byte().cpu().numpy()
    return Image.fromarray(x)

def _jpg(img):
    b = io.BytesIO(); img.convert("RGB").save(b, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()

class _Watch:
    """Context manager: wraps pipe.scheduler.step for one generation and publishes progress to _prog."""
    def __init__(self, pipe, job, h, w): self.pipe, self.job, self.h, self.w = pipe, job, h, w
    def __enter__(self):
        sch = self.pipe.scheduler; self.orig = sch.step; last = [0.0]; dead = [False]
        _prog.update(phase="denoising", step=0, preview=None, t=time.time()); _drew(self.job)
        def step(*a, **k):
            if _is_cancelled(_prog.get("job")): raise _Cancelled("cancelled by you")
            x0 = None
            try:   # flow-matching models: predicted clean image x0 = x_t - sigma * v (much clearer than x_t)
                if not dead[0] and time.time() - last[0] >= PREVIEW_EVERY:
                    v = k.get("model_output", a[0] if a else None); x = k.get("sample", a[2] if len(a) > 2 else None)
                    sig = getattr(sch, "sigmas", None); i = getattr(sch, "step_index", None)
                    if v is not None and x is not None and sig is not None and v.shape == x.shape:
                        if i is None: x0 = False    # first step: index not set yet; skip rather than show noise
                        else: x0 = x.float() - sig[i].to(x.device).float() * v.float()
            except Exception: x0 = None
            out = self.orig(*a, **k)
            try:   # multistep schedulers (UniPC/DPM, used by Wan) keep their own exact x0 prediction
                mo = getattr(sch, "model_outputs", None)
                if x0 is not None and x0 is not False and mo and mo[-1] is not None and mo[-1].shape == x0.shape:
                    x0 = mo[-1]
            except Exception: pass
            try:                                             # best-effort: never break the generation
                ts = getattr(sch, "timesteps", None)
                _prog["step"] += 1; _prog["total"] = len(ts) if ts is not None else _prog["total"]
                if x0 is not False and not dead[0] and time.time() - last[0] >= PREVIEW_EVERY:
                    lat = x0 if x0 is not None else (out[0] if isinstance(out, tuple) else out.prev_sample)
                    img = _decode_preview(self.pipe, lat, self.h, self.w)
                    if img is None: dead[0] = True
                    else: _prog["preview"] = _jpg(img)
                    last[0] = time.time()
                _prog["t"] = time.time()
            except Exception as e:
                print(f"[preview] disabled for this run: {type(e).__name__}: {e}"); dead[0] = True
            return out
        sch.step = step
        return self
    def __exit__(self, *exc):
        self.pipe.scheduler.step = self.orig
        _prog.update(phase="decoding" if exc[0] is None else "error", t=time.time())

def _begin(job, total):
    if job and _is_cancelled(job): raise _Cancelled("cancelled by you before it started")
    _prog.update(job=job, phase="loading", step=0, total=total, preview=None, t=time.time())
    if job in _JOBS: _JOBS[job]["began"] = time.time()   # it has the card; until now it waited in line

def _drew(job):
    """The model is loaded and drawing has begun (the first call counts)."""
    if job in _JOBS: _JOBS[job].setdefault("drew", time.time())

def _time_it(j):
    """A finished render's real seconds, for the page's "about 25 seconds" (timing.py)."""
    s = j.get("sent") or {}; w, _, h = str(s.get("size") or j.get("size") or "").partition("x"); drew = j.get("drew") or j["began"]
    if w.isdigit() and h.isdigit():
        _TIMES.add(s.get("model") or j.get("model"), drew - j["began"], j["finished"] - drew, j.get("steps"), int(w), int(h), j.get("frames"))

# ---- job registry + timestamped event log: powers the Running page. Survives restarts via out/jobs.json;
# a job that was "running" when the server died is reported as interrupted on the next start.
import functools, collections, subprocess, re
from . import jobsent as _jsent
_BOOT = time.time()
_JOBS = collections.OrderedDict(); _JOBS_LOCK = threading.Lock()
_EVENTS = collections.deque(maxlen=800)
_JOBS_FILE = os.path.join(OUT_DIR, "jobs.json")
_EV_FILE = os.path.join(os.path.dirname(__file__), "..", "logs", "events.log")
_LLM_KINDS = ("direct", "write", "rewrite", "evolve", "order", "describe", "fable", "meld-write")

def _event(msg, level="info", job=None, quotes_prompt=False):
    """quotes_prompt=True: the text can quote model-fed text (a prompt, motion, draft, a writer's reply). The events.log line
    keeps the full text; /api/events shows "rewrote the prompt" instead while prompts are hidden (filmrun.redact_event)."""
    e = {"t": time.time(), "level": level, "msg": msg, "job": job}
    if quotes_prompt: e["quotes_prompt"] = True
    _EVENTS.append(e)
    try:
        with open(_EV_FILE, "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(e["t"])) + f"Z [{level}] " + (f"({job}) " if job else "") + msg + "\n")
    except Exception: pass

def _strip_mp4(name, job=None):
    """ComfyUI (and others) tag each MP4 with the workflow, prompt included. Whatever the Hide prompts switch says, drop that metadata
    right after the file is written (the switch can be turned on later); a failed strip leaves the clip as it was and writes one warning naming only the file."""
    try:
        import imageio_ffmpeg
        ok = _mu.strip_meta(os.path.join(OUT_DIR, os.path.basename(name)), imageio_ffmpeg.get_ffmpeg_exe())
    except Exception: ok = False
    if not ok: _event(f"could not strip the hidden metadata from {os.path.basename(name)}", "warn", job)
    return ok

_QUOTING_RX = re.compile(r" FAILED: |the writer's plan was rejected|adjustment [\w-]+: (?!what it changes)| FAILED after \d+s: |film run: beat \d+: (?!beat splitter unloaded|split into|a check missed)")

def _jobs_save():
    try:
        with open(_JOBS_FILE + ".tmp", "w") as f: json.dump(list(_JOBS.values())[-100:], f)
        os.replace(_JOBS_FILE + ".tmp", _JOBS_FILE)
    except Exception as e: print("[jobs] save failed:", e)

def _jobs_load():
    import calendar
    try:   # replay the tail of the event log so the page shows what happened before a crash/restart
        rx = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)Z \[(\w+)\] (?:\(([^)]*)\) )?(.*)$")
        for line in open(_EV_FILE).read().splitlines()[-400:]:
            m = rx.match(line)
            if m:
                ev = {"t": calendar.timegm(time.strptime(m[1], "%Y-%m-%d %H:%M:%S")), "level": m[2], "job": m[3], "msg": m[4]}
                if _QUOTING_RX.search(m[4]): ev["quotes_prompt"] = True   # the log keeps no flag: recognise the kinds that quote by their wording
                _EVENTS.append(ev)
    except FileNotFoundError: pass
    except Exception as e: print("[events] replay failed:", e)
    try:
        for j in json.load(open(_JOBS_FILE)): _JOBS[j["id"]] = j
    except FileNotFoundError: pass
    except Exception as e: print("[jobs] load failed:", e)
    for j in _JOBS.values():
        if j.get("status") == "running":
            j.update(status="interrupted", error="the server stopped while this was running (crash, out-of-memory kill, or restart)")
            _event(f"{j['kind']} on {j.get('model')} was INTERRUPTED: the server stopped while it ran", "warn", j["id"])
    _event("server started", "info"); _jobs_save()

_CANCEL = set(); _PROCS = {}; _LAST_ACT = [time.time()]
class _Cancelled(Exception): pass
_LIB_PARENT = {}   # sub-job -> the making action it belongs to: cancelling the action cancels its running render
def _is_cancelled(job):
    if job in _CANCEL: return True
    p = _LIB_PARENT.get(job)
    if p is not None and p in _CANCEL: _CANCEL.add(job); return True
    return False

def _job_open(kind, r, reuse=False):
    """Open a tracked job under the caller's id (`job`), else a server id. An id that already names a job is never taken
    over (a page could otherwise replace another job's record, a stack-hidden one included): the job gets a server id and
    the tracked endpoint's response says which (`job`). reuse=True is the server's own re-open of a film run's umbrella."""
    jid = getattr(r, "job", None) or ""
    model = getattr(r, "model_id", None) or getattr(r, "repo_id", None) or (f"writer: {WRITER_MODEL}" if kind in _LLM_KINDS else None)
    size = f"{r.width}x{r.height}" if hasattr(r, "width") and hasattr(r, "height") else None
    j = dict(id=jid, kind=kind, model=model, prompt=(getattr(r, "prompt", None) or getattr(r, "idea", None) or getattr(r, "describe", None) or "")[:240],
             size=size, steps=getattr(r, "steps", None), frames=getattr(r, "num_frames", None), seed=getattr(r, "seed", None),
             status="running", started=time.time(), finished=None, error=None, file=None,
             stack=getattr(r, "stack", None) if isinstance(getattr(r, "stack", None), str) else None)
    if _AGAIN.get(kind) and isinstance(r, BaseModel):   # Again by job id: the request after ref resolution (None when it carries pictures)
        j["req"] = again.snapshot(r.model_dump())
        if j["req"] is None: del j["req"]
    _LAST_ACT[0] = time.time()
    with _JOBS_LOCK:
        if not jid or (jid in _JOBS and not reuse):
            n = int(time.time()*1000) % 10**9
            while f"{kind[:3]}-{n}" in _JOBS: n += 1
            jid = f"{kind[:3]}-{n}"
        j["id"] = jid; again.LAST.id = jid
        _JOBS[jid] = j
        while len(_JOBS) > 100:   # drop the oldest finished job; never one that is still running (a film run's umbrella)
            old = next((k for k, v in _JOBS.items() if v.get("status") != "running"), None)
            if old is None: break
            _JOBS.pop(old)
        _jobs_save()
    _event(f"{kind} started: {model}" + (f", {size}" if size else "") + (f", {j['steps']} steps" if j["steps"] else "")
           + (f", {j['frames']} frames" if j["frames"] else ""), "info", jid)
    return jid

NEUTRAL_ERRORS = filmrun.NEUTRAL_ERRORS   # job errors that quote nothing: shown as they are while prompts are hidden

def _neutral_error(e): return isinstance(e, str) and e.startswith(NEUTRAL_ERRORS)

def _job_close(jid, ok, error=None, file=None):
    with _JOBS_LOCK:
        j = _JOBS.get(jid)
        if not j: return
        cancelled = jid in _CANCEL and not ok; _CANCEL.discard(jid); _LAST_ACT[0] = time.time()
        if cancelled: error = "cancelled by you"
        j.update(status="cancelled" if cancelled else ("done" if ok else "error"), finished=time.time(), error=error, file=file)
        if ok and j.get("began"): _time_it(j)
        _jobs_save()
    _event(f"{j['kind']} {'finished' if ok else ('CANCELLED' if j['status'] == 'cancelled' else 'FAILED')} after {j['finished'] - j['started']:.0f}s" + (f": {file}" if file else "")
           + (f": {error}" if error else ""), "info" if ok else "error", jid, quotes_prompt=bool(error) and not _neutral_error(error))   # an error can quote the prompt
    if "_tell_phone" in globals(): _tell_phone(j)   # (older test stubs exec _job_close without it)

def _own_clip(j): return j["kind"] == "video" and not filmrun.job_run(j["id"])   # not one of a film's clips

def _clips_left():
    with _JOBS_LOCK: return any(j["status"] == "running" and _own_clip(j) for j in _JOBS.values())

PING = ping.Pinger(DATA_DIR, say=lambda line, level: _event(line, level), busy=_clips_left)

def _tell_phone(j):
    """A film or a clip ended: one line to the phone, unless a page somebody is using shows it first (ping.py). Kinds, numbers
    and times only. It never fails a job."""
    try:
        if j["kind"] != "film" and not _own_clip(j): return
        if j["status"] == "cancelled": return PING.check()   # nothing to tell, but clips that were done before it may wait for this
        ok = j["status"] == "done"
        done = ping.of_run(FILM.get(j["id"][5:]), ok, j["started"]) if j["kind"] == "film" else dict(kind="clip", ok=ok, secs=j["finished"] - (j.get("began") or j["started"]))
        if done: PING.finished(**done)
    except Exception: traceback.print_exc()

def _job_sent(jid, sent):
    """Keep on the job exactly what went to the model (prompt, negative, seed, settings, switches that changed it)."""
    with _JOBS_LOCK:
        j = _JOBS.get(jid)
        if j: _jsent.record(j, sent); _jobs_save()

def _job_hidden(j, un, film_hidden=()):
    """A job whose output is hidden from this caller (its file sits in a hidden stack, or it was made for one), or a
    film run's umbrella / step job when that run is hidden from the caller (film_hidden = FILM.hidden_jobs(un)).
    The rule lives in filmrun.job_hidden, so it is unit-tested without importing this module."""
    return filmrun.job_hidden(j, un, film_hidden)

NO_PROMPT = "no prompt: write one, or make it again"
_NEEDS_PROMPT = ("image", "video")

def _resolve_req(r, kind=None):
    """Prompt references (omt-show Task 4) in a request, in place: prompt_ref / motion_ref / negative_prompt_ref / text_ref /
    instruction_ref -> the text (the *_ref is then cleared, so a stored request replays from text); beats[] and draft[]
    items with prompt_ref / motion_ref -> text; Prompt Lab votes (liked / disliked items {"prompt_ref"}) -> strings.
    Plain text passes unchanged. Raises KeyError for an unknown ref. Image / video: a caller that sent a prompt_ref, or no
    prompt at all, and ends up with no prompt text gets ValueError(NO_PROMPT): never a render with an empty prompt.
    (Server-made requests always pass prompt= and never prompt_ref, so they behave as before.)"""
    if not isinstance(r, BaseModel): return
    sent = set(getattr(r, "model_fields_set", ()) or ())
    # every text field a page may send as <field>_ref (a box holding an AI rewrite while prompts are hidden); only the fields
    # a request model declares are touched
    done = promptrefs.resolve_obj(r, ("prompt", "motion", "negative_prompt", "text", "instruction", "describe", "style", "avoid", "idea", "change"))
    if hasattr(r, "_resolved"): r._resolved = set(done)   # requests that must know what came from a reference (rewrite)
    if kind in _NEEDS_PROMPT and "prompt_ref" in type(r).model_fields and ("prompt_ref" in sent or "prompt" not in sent) \
            and not str(getattr(r, "prompt", "") or "").strip():
        raise ValueError(NO_PROMPT)
    for f in ("beats", "draft"):
        v = getattr(r, f, None)
        if isinstance(v, list): promptrefs.resolve_beats(v)
    for f in ("liked", "disliked"):
        v = getattr(r, f, None)
        if isinstance(v, list): setattr(r, f, promptrefs.texts(v))

def _resolve_then(then):
    """A film body a Cast Lock keeps for its chain (lock/run's and /then's `then`): its beats' refs -> text. Raises KeyError."""
    if isinstance(then, dict) and isinstance(then.get("beats"), list): promptrefs.resolve_beats(then["beats"])

_AGAIN = {}   # kind -> (the decorated endpoint function, its request model class): what POST /api/jobs/{id}/again replays

def _tracked(kind):
    """Endpoint decorator: registers the request as a job (start/finish/fail, timestamps, output file).
    Prompt references are resolved first, so the job record, its `sent` and the library keep the real text; an unknown
    reference refuses with 410 and opens no job."""
    def deco(fn):
        @functools.wraps(fn)
        def w(*a, **k):
            r = k.get("r", a[0] if a else None)
            try: _resolve_req(r, kind)
            except KeyError as e: return JSONResponse({"ok": False, "error": promptrefs.why(e)}, status_code=410)
            except ValueError as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=422)
            if "_note_stack" in globals(): _note_stack(r, k.get("request", a[1] if len(a) > 1 else None))   # (older test stubs exec _tracked without it)
            jid = _job_open(kind, r)
            if r is not None and hasattr(r, "job") and getattr(r, "job", None) != jid:
                try: r.job = jid          # so live progress (_prog.job) matches this job (also when its id was taken)
                except Exception: pass
            try:
                res = fn(*a, **k)
            except _Cancelled as e: res = _err(e, prog=False)   # it left the line for the card; the job on the card keeps its own progress
            except Exception as e:
                _job_close(jid, False, f"{type(e).__name__}: {e}"); raise
            body = res
            if isinstance(res, JSONResponse):
                try: body = json.loads(res.body)
                except Exception: body = {}
            ok = bool(body.get("ok")) if isinstance(body, dict) else True
            _job_close(jid, ok, None if ok else str(body.get("error") if isinstance(body, dict) else "failed")[:400],
                       body.get("file") if isinstance(body, dict) else None)
            if ok and isinstance(body, dict) and body.get("file"):
                try: _lib_add(file=body["file"], prompt=getattr(r, "prompt", "") or "", model=getattr(r, "model_id", None) or getattr(r, "repo_id", None),
                              seed=body.get("seed", getattr(r, "seed", None)), job=jid, source=kind)
                except Exception as e: print("[library] add failed:", e)
                if getattr(r, "sheet", None): _sheet_of([*r.sheet, jid], jid)
            # the job id actually used (the page's own, or a server id when that one was taken): the page follows it
            if isinstance(res, dict): return {**res, "job": res.get("job") or jid}
            if isinstance(res, JSONResponse) and isinstance(body, dict) and "job" not in body:
                return JSONResponse({**body, "job": jid}, status_code=res.status_code)
            return res
        if "_AGAIN" in globals(): again.register(_AGAIN, kind, w, fn)   # (older test stubs exec _tracked without it)
        return w
    return deco

def _detached(w):
    """`background: true` on a slow render: the answer comes as soon as the job has its place in line ({"ok", "job",
    "background"}) and the render carries on by itself, so a locked phone or a closed page can't cut a batch short. A refusal
    (an underage word, a picture that can't be used) still answers directly: the handler is back before it asks for the card."""
    @functools.wraps(w)
    def d(*a, **k):
        r = k.get("r", a[0] if a else None)
        if not getattr(r, "background", False): return w(*a, **k)
        ev = threading.Event(); out = {}
        def run():
            _BG.ev = ev
            try: res = w(*a, **k)
            except Exception as e: res = _err(e, prog=False)
            if not ev.is_set(): out["res"] = res   # refused; once a job has had its place in line, its record tells how it ended
            ev.set()
        threading.Thread(target=run, daemon=True).start(); ev.wait(60)
        return out.get("res") or {"ok": True, "job": r.job, "background": True}
    return d

_SYS = {"t": 0, "v": None}
def _sys():
    if time.time() - _SYS["t"] < 3 and _SYS["v"] is not None: return _SYS["v"]
    v = {}
    try:
        o = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=3).stdout.strip().split(", ")
        v["gpu"] = dict(name=o[0], mem_used=int(o[1]), mem_total=int(o[2]), util=int(o[3]))
    except Exception: v["gpu"] = None
    try:
        mi = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
        v["ram"] = dict(total=mi["MemTotal"] // 1024, avail=mi["MemAvailable"] // 1024,
                        swap_total=mi["SwapTotal"] // 1024, swap_used=(mi["SwapTotal"] - mi["SwapFree"]) // 1024)
    except Exception: v["ram"] = None
    try: v["up"] = int(float(open("/proc/uptime").read().split()[0]))   # how long the machine itself is on (_BOOT: only OMT)
    except Exception: v["up"] = None
    v["writer_up"] = _writer_up()
    try: urllib.request.urlopen(comfy_h3.COMFY_URL + "/system_stats", timeout=1.5); v["comfy_up"] = True
    except Exception: v["comfy_up"] = False
    _SYS.update(t=time.time(), v=v); return v

def _err(e, prog=True):
    traceback.print_exc()
    if prog: _prog.update(phase="error")
    if isinstance(e,torch.OutOfMemoryError): _evict(); _event("GPU out of memory: models were unloaded", "error", _prog.get("job"))
    return JSONResponse({"ok":False,"error":f"{type(e).__name__}: {e}"},status_code=500)

# ---- film writer: proxies to the chat LLM on node msi-1 (that machine hibernates when idle) ----
WRITER_URL = os.environ.get("WRITER_URL", "http://localhost:11434/v1/chat/completions")
WRITER_MODEL = os.environ.get("WRITER_MODEL", "huihui_ai/qwen3.5-abliterated:27b-q8_0")
WRITER_FALLBACK = os.environ.get("WRITER_FALLBACK", "mannix/llama3.1-8b-abliterated")   # used while a render holds the GPU
WRITER_NEED_GB = float(os.environ.get("WRITER_NEED_GB", "34"))   # q8 27B + context, fully on the GPU
WRITER_EXTRA = json.loads(os.environ.get("WRITER_EXTRA", '{"reasoning_effort": "none"}'))   # thinking switch, chosen by benchmark
WRITER_TIMEOUT = float(os.environ.get("WRITER_TIMEOUT", "60"))  # read timeout once the box answers
WRITER_PROBE = float(os.environ.get("WRITER_PROBE", "3"))        # fast TCP pre-check; dead box fails instantly
def _writer_up():
    import socket
    from urllib.parse import urlparse
    u = urlparse(WRITER_URL)
    host, port = u.hostname, (u.port or (443 if u.scheme == "https" else 80))
    try:
        with socket.create_connection((host, port), timeout=WRITER_PROBE):
            return True
    except OSError:
        return False

def _ollama(path, body=None, timeout=10):
    base = WRITER_URL.split("/v1/")[0]
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))

def _writer_unload():
    """Before a render loads its models: drop any writer the LLM server still holds (it would squat on VRAM)."""
    try:
        for m in _ollama("/api/ps").get("models", []):
            _ollama("/api/generate", {"model": m["name"], "keep_alive": 0}, timeout=20)
    except Exception: pass

class WriterWouldEvict(RuntimeError):
    """The big writer is not loaded and does not fit without unloading the render model, and the caller may not unload it."""

WOULD_EVICT = ("the vision writer would unload the render model, and the switch 'Must-show check may unload the render model' "
               "is off (Models & Settings)")
WRITER_LOAD_S = 180   # the must-show check loads the vision writer first, within this many seconds, outside its check budget (Task F)

def _writer_room(job):
    """Before a FastPAN2 clip on the only card, which it shares with everything else: the picture models leave no room for it (the clip
    failed), and a writer that fits only partly prepares the prompt in minutes instead of seconds. The caller holds _gpu."""
    if _cache: _evict(); _event("unloaded the OMT image model so ComfyUI gets the GPU", "info", job)
    try:
        m = next((m for m in _ollama("/api/ps").get("models", []) if m["name"] == WRITER_MODEL), None)
        if m and m.get("size_vram", 0) >= 0.95 * m.get("size", 1): return
        if m or torch.cuda.mem_get_info()[0] / 2**30 < WRITER_NEED_GB: _writer_unload(); comfy_h3.free(); time.sleep(1)
    except Exception: pass

def _writer_pick(may_evict=True, info=None):
    """The big writer only when it fits fully on the GPU (a CPU/GPU split crawls); else make room; else the small one.
    may_evict=False (the must-show check, unless check_writer_may_evict is on): never unload anything and never fall
    back to the small writer; raise WriterWouldEvict instead. info (a dict) gets evicted_s when models were unloaded."""
    try:
        for m in _ollama("/api/ps").get("models", []):     # already loaded, fully on GPU -> use it
            if m["name"] == WRITER_MODEL and m.get("size_vram", 0) >= 0.95 * m.get("size", 1): return WRITER_MODEL
    except Exception: pass
    free_gb = lambda: torch.cuda.mem_get_info()[0] / 2**30 if torch.cuda.is_available() else 999
    if free_gb() >= WRITER_NEED_GB: return WRITER_MODEL
    if not may_evict: raise WriterWouldEvict(WOULD_EVICT)
    if _gpu.acquire(blocking=False):                      # nothing rendering: free the GPU for the writer
        t_ev = time.time(); before = free_gb(); had = bool(_cache)
        try:
            comfy_h3.free(); _TIMES.cool()
            if _cache: _evict(); _event("unloaded the image model so the writer runs fully on the GPU", "info")
        finally: _gpu.release()
        time.sleep(1)
        gained = free_gb() - before
        # Task F: evicted_s only when something was really unloaded (the image model, or ComfyUI gave back >= 1 GB)
        if info is not None and (had or gained >= 1.0): info["evicted_s"] = time.time() - t_ev; info["evicted_gb"] = round(max(0.0, gained), 1)
        if free_gb() >= WRITER_NEED_GB: return WRITER_MODEL
    _event(f"GPU busy with a render: using the small writer ({WRITER_FALLBACK}) for this request", "warn")
    return WRITER_FALLBACK

class WriteReq(BaseModel):
    idea: str
    shots: int = 6

def _shot_list(txt):
    """The shots in the writer's answer. The writer often leaves off the closing ] or breaks a line inside a text, so each
    {...} is read on its own when the whole list does not parse."""
    s, e = txt.find("["), txt.rfind("]")
    if 0 <= s < e:
        try:
            arr = json.loads(txt[s:e+1], strict=False)
            if isinstance(arr, list) and any(isinstance(x, dict) for x in arr): return arr
        except ValueError: pass
    dec = json.JSONDecoder(strict=False); out = []; at = txt.find("{")
    while at >= 0:
        try: x, end = dec.raw_decode(txt, at)
        except ValueError: end = at + 1
        else: out += x["shots"] if isinstance(x.get("shots"), list) else [x]
        at = txt.find("{", end)
    if not out: raise ValueError("no JSON array in the model's answer")
    return out

@app.post("/api/write")
@_tracked("write")
def write(r: WriteReq, request: Request = None):
    try:
        _wp.refuse_minor(r.idea)
        n = max(1, min(r.shots, 20))
        if not _writer_up():
            return JSONResponse({"ok": False, "error": "writer: chat machine is asleep or unreachable"}, status_code=503)
        sys = ("You are a film director. Turn the user's idea into a shot list. "
               "Reply with ONLY a JSON array of objects {\"line\": \"...\", \"prompt\": \"...\", \"motion\": \"...\"}, no markdown, no extra text. "
               "\"prompt\" is one detailed visual description of a single camera shot: subject, setting, camera distance and angle, "
               "lighting, mood, style. No dialogue and no camera movement inside prompt. "
               "\"motion\" is one short sentence describing what moves in that shot, for image-to-video generation. "
               + _wp.BEAT_LINE +
               f"Exactly {n} shots, in story order, that together tell the idea. " + _wp.floor())
        if _rsi_wr(): sys = sys.rstrip() + "\n" + _RSI_RULES.replace('"scene"', '"prompt"')   # the story_rules switch
        req = urllib.request.Request(WRITER_URL, data=json.dumps(dict(
            model=_writer_pick(), **WRITER_EXTRA, temperature=0.9, max_tokens=2000,
            messages=[dict(role="system", content=sys), dict(role="user", content=r.idea)])).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=WRITER_TIMEOUT) as f: data = json.load(f)
        txt = data["choices"][0]["message"]["content"]
        arr = _shot_list(txt)
        shots = [dict(prompt=str(x.get("prompt", "")).strip(), motion=str(x.get("motion", "")).strip(), title=str(x.get("title") or "").strip(),
                      line=str(x.get("line") or "").strip() or str(x.get("title") or "").strip() or f"Shot {i + 1}")
                 for i, x in enumerate(a for a in arr if isinstance(a, dict))][:n]
        shots = _own.keep_ages_in(r.idea, shots)
        if not any(x["prompt"] for x in shots): raise ValueError("empty shot list")
        return {"ok": True, "shots": promptrefs.hold_beats(shots, request is not None and privacy.hiding(request))}
    except _wp.Refused as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except urllib.error.URLError:
        return JSONResponse({"ok": False, "error": "writer: chat machine is asleep or unreachable"}, status_code=503)
    except Exception as e:
        return JSONResponse({"ok": False, "error": privacy.scrub_error(f"writer: {type(e).__name__}: {e}", request, r.idea)}, status_code=500)

# ---- film director: turns a loose idea (or an existing draft) into an optimized, model-aware beat sheet ----
class DirectReq(BaseModel):
    idea: str = ""
    route: str = "best"
    total_seconds: float | None = None   # target film length
    clip_seconds: float | None = None    # default length of one beat
    beats: int | None = None             # explicit beat count (overrides total/clip)
    image_model_id: str | None = None
    video_model_id: str | None = None
    cast: int = 0                         # number of reference pictures in the cast
    style: str = ""                       # optional director notes / style
    idea_ref: str | None = None           # hidden prompts: an ✨ rewrite of the idea / style box held on the server (Task 9)
    style_ref: str | None = None
    draft: list = []                      # current beats to upgrade: [{title, scene, motion, seconds}]
    deep: bool = False                    # let the writer reason first (better beats, ~100 s instead of ~25 s)

@app.get("/api/routes")
def routes(): return {"routes": ROUTES, "clip_max": CLIP_MAX, "frame_rule": FRAME_RULE, "has_sound": HAS_SOUND}

def _unlabel(text, vm):
    """Drop a copied model name/advice prefix like 'Wan 2.2 Rapid (4-step i2v): ...' from the start of a prompt."""
    mt = re.match(r"^\s*([^:]{2,80}):\s+", text)
    if mt:
        p = mt.group(1).lower()
        if p in (vm.get("guidance") or "").lower() or p in (vm.get("label") or "").lower(): return text[mt.end():]
    return text

# ---- RSI writer_rules patch (restored after the harness run) ----
def _rsi_wr():
    return _wp.setting("story_rules")   # RSI_WRITER_RULES only sets where the switch starts

_RSI_ARC = "Decide what makes the best film: a clear arc (setup, build, peak, resolution), "
_RSI_SOUND = "This video model also generates sound: end each motion with the sounds that should be heard.\n"
_RSI_RULES = (
    "\nSTORY RULES (these override anything above about improving, strengthening or deciding the story):\n"
    "- Every action and event the idea states appears in the beats, in the idea's order. Never skip, merge away or replace one.\n"
    "- When an action changes the state of something (opens a door, lifts a lid, sits down), show it happening: "
    "that beat's \"scene\" shows the moment BEFORE the action (the door still closed) and its \"motion\" performs the action. "
    "Never start a beat from the finished state.\n"
    "- Stop at the idea's last event. No beat shows anything that happens after it: no leaving, travelling on, aftermath or epilogue. The final beat's motion ends at the moment that last event completes.\n"
    "- Copy every stated detail exactly: weather and its strength (a drizzle stays a drizzle, a calm sea stays calm), colours, clothing, counts, "
    "places, time of day. Never intensify, soften or change them.\n"
    "- Use only the people, props and actions the idea names. Do not add props, tools or actions it does not mention "
    "(if the idea says he pours the tea, he pours it: no added tools, no extra steps such as stirring). "
    "Unstated background stays plain and generic, never new story.\n"
    "- If there are more beats than stated events, split one stated event into several shots of the same action "
    "(different framing or distance) instead of inventing new events.\n"
    "- Any style, tone or look the user asks for (for example \"noir\", \"handheld home video\", \"warm 70s film\") is written into EVERY scene, in those words.\n"
    "- A stated state change (opens, lifts, lights, closes) must be visible: the scene shows the thing still in its earlier state "
    "(the jar still sealed) and the motion shows the change. The line names that action too.\n"
    "- The last beat stops the instant the last stated action is complete (he has sat down: stop). Do not show what he does next.\n"
    "MOTION RULES:\n"
    "- Each \"motion\" describes ONE main action (that beat's stated event) plus at most one camera move. "
    "Never chain several actions with \"then\", \"and\" or commas.\n"
    "- \"motion\" is visual only: no sounds, noises, music, voices, dialogue or sound effects.\n")


def _rsi_trig_rule(trig):
    who = "one specific man" if str(trig).lower() == "mzqv" else "one specific person"
    return (f'LORA CHARACTER: the main character is {who}, rendered by a special model. If the lead of the story fits that description (for example the lead is a man), that lead IS that character. Do NOT write any trigger or code word in '
            f'"scene" or "motion"; the system adds it. Instead give every beat a field "lora": true when that character is visible in the shot, '
            f'true even if that character is small, partly visible or in the background; false only when the shot shows only someone else (for example a woman, a child, another man) or nobody.\n')


def _rsi_fix_trig(raw, trig):
    """Deterministic trigger: strip the trigger everywhere, then lead with it only on beats flagged lora=true."""
    import re as _re
    pat = _re.compile(r"\b" + _re.escape(str(trig)) + r"\b[,:]?\s*", _re.I)
    out, flags = [], []
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict): out.append(x); continue
        x = dict(x); k = "scene" if x.get("scene") else ("prompt" if x.get("prompt") else "scene")
        sc = pat.sub("", str(x.get(k) or "")).strip()
        x["motion"] = pat.sub("", str(x.get("motion") or "")).strip()
        lo = x.get("lora"); lo = (str(lo).lower() in ("true", "1", "yes")) if not isinstance(lo, bool) else lo
        if str(trig).lower() == "mzqv":   # this trigger means a man: decide from the scene text, not the writer's flag
            _m = _re.search(r"\b(woman|girl|lady|she|her|man|guy|he|his|him|himself)\b", sc, _re.I)   # first person named = the subject
            lo = bool(_m) and _m.group(1).lower() in ("man", "guy", "he", "his", "him", "himself")
        x[k] = (f"{trig}, " + sc) if lo else sc; flags.append(lo); out.append(x)
    print("[rsi writer_rules] trigger flags:", flags)
    return out


def _rsi_writer_rules(sys_p, user, trig, sound):
    """Edit the director's system prompt and user message when RSI_WRITER_RULES is on; logs what changed."""
    done = []
    try:
        if trig:
            old = f'Begin every "scene" with the trigger word {trig}.\n'
            if old in sys_p: sys_p = sys_p.replace(old, _rsi_trig_rule(trig)); done.append("trigger")
            else: sys_p += "\n" + _rsi_trig_rule(trig); done.append("trigger(appended)")
        if _RSI_ARC in sys_p:
            sys_p = sys_p.replace(_RSI_ARC, "Tell exactly the user's story, in the user's order, with "); done.append("arc")
        if sound and _RSI_SOUND in sys_p:
            sys_p = sys_p.replace(_RSI_SOUND, ""); done.append("nosound")
        sys_p = sys_p.rstrip() + "\n" + _RSI_RULES; done.append("rules")
        user = user + ("\n\nFollow the idea exactly: every stated action, in order, nothing after its last event, "
                       "stated details unchanged, no new props; one main action per motion, no sounds.")
        print("[rsi writer_rules] applied:", ",".join(done))
    except Exception as e:
        print("[rsi writer_rules] skipped:", e)
    return sys_p, user

@app.post("/api/direct")
@_tracked("direct")
def direct(r: DirectReq, request: Request = None):
    try:
        if not (r.idea.strip() or r.draft):
            return JSONResponse({"ok": False, "error": "director: give an idea (or a draft to upgrade)"}, status_code=400)
        _wp.refuse_minor(r.idea, r.style, r.draft)
        if not _writer_up():
            return JSONResponse({"ok": False, "error": "director: chat model is asleep or unreachable"}, status_code=503)
        rkey = r.route if r.route in ROUTES else "best"; rt = ROUTES[rkey]
        img_id = r.image_model_id or rt["image"]["model"]; vid_id = r.video_model_id or rt["video"]["model"]
        im = MODEL_BY_ID.get(img_id, {}); vm = MODEL_BY_ID.get(vid_id, {})
        cmax = float(CLIP_MAX.get(vid_id, 5))
        clip = max(1.0, min(cmax, float(r.clip_seconds or rt.get("clip", 5))))
        if r.beats: n = int(r.beats)
        elif r.draft and not r.total_seconds: n = len(r.draft)
        elif r.total_seconds: n = round(float(r.total_seconds) / clip)
        else: n = 6
        n = max(1, min(n, 20))
        total = float(r.total_seconds or n * clip)
        trig = im.get("trigger")
        sound = vid_id in HAS_SOUND
        sys = (
            f"You are a film director and screenwriter. Turn the user's idea into the strongest possible short film, told as exactly {n} beats "
            "(one beat = one shot = one generated clip). Decide what makes the best film: a clear arc (setup, build, peak, resolution), "
            "visual variety between beats (wide / medium / close, angle changes), and strict continuity of the same characters, wardrobe and setting. "
            "Each beat is made in two steps: an image model renders the opening still, then an image-to-video model animates that still.\n"
            f"IMAGE MODEL: {im.get('label', img_id)}. Prompting advice (follow it; never copy this advice into the prompts): {im.get('guidance') or 'one rich, concrete natural-language description.'}\n"
            + (f'Begin every "scene" with the trigger word {trig}.\n' if trig else "")
            + (f"The user supplies {r.cast} reference picture(s) of the cast. Refer to them as 'the person from the reference' (or 'the people from the references') "
               "and keep their identity exactly; never invent a new look for them.\n" if r.cast else "")
            + f"VIDEO MODEL: {vm.get('label', vid_id)}. Prompting advice (follow it; never copy this advice into the prompts): {vm.get('guidance') or 'describe only what changes: one continuous action plus camera movement.'}\n"
            + ("This video model also generates sound: end each motion with the sounds that should be heard.\n" if sound else "")
            + f"A clip lasts at most {cmax:g} seconds. Target film length: about {total:g} seconds. Give each beat a \"seconds\" value from 1 to {cmax:g}; "
              f"together they should add up to about {total:g}. Give slower, important moments more time.\n"
            "Reply with ONLY a JSON object, no markdown and no extra text: "
            '{"title": "...", "logline": "...", "beats": [{"title": "...", "line": "...", "scene": "...", "motion": "...", "seconds": 5}]}. '
            '"scene" is one rich, concrete description of the OPENING FRAME of the shot: subject, pose/action, setting, camera distance and angle, lighting, mood. '
            'No camera movement inside "scene". "motion" says what CHANGES during the clip: one continuous action plus any camera move, in order. '
            + _wp.BEAT_LINE + _wp.floor())
        user = (f"Idea: {r.idea.strip()}" if r.idea.strip() else "Idea: (improve the draft below)") + (f"\nStyle / director notes: {r.style.strip()}" if r.style.strip() else "")
        if r.draft:
            dr = [dict(title=str(d.get("title", "")), scene=str(d.get("scene") or d.get("prompt") or ""), motion=str(d.get("motion", "")),
                       seconds=d.get("seconds")) for d in r.draft if isinstance(d, dict)]
            user += ("\n\nCurrent draft beat sheet. Upgrade it: keep what works and the intent of the user's edits, fix weak or vague beats, "
                     "tighten continuity, and rewrite the prompts to get the best results from these models:\n" + json.dumps(dr, ensure_ascii=False))
        if _rsi_wr(): sys, user = _rsi_writer_rules(sys, user, trig, sound)   # RSI_WRITER_RULES
        obj = None; best = None
        for attempt in range(2):   # forced-JSON output; one retry (cooler sampling) if a reply still does not parse
            think = r.deep and attempt == 0   # what it thinks counts against the limit (about 3,400 tokens for six beats): room of its own, and the second try answers straight away
            req = urllib.request.Request(WRITER_URL, data=json.dumps(dict(
                model=_writer_pick(), **({} if think else WRITER_EXTRA), response_format={"type": "json_object"},
                temperature=(0.7 if r.draft else 0.85) - 0.25 * attempt, max_tokens=min(6000, 500 + n * 350) + (6000 if think else 0),
                messages=[dict(role="system", content=sys), dict(role="user", content=user)])).encode(),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=max(WRITER_TIMEOUT, 330 if think else 240)) as f: data = json.load(f)
            txt = data["choices"][0]["message"]["content"] or ""
            if "</think>" in txt: txt = txt.split("</think>")[-1]
            for lo, hi in (("{", "}"), ("[", "]")):
                s_, e_ = txt.find(lo), txt.rfind(hi)
                if obj is None and s_ >= 0 and e_ > s_:
                    try: obj = json.loads(txt[s_:e_+1])
                    except Exception: obj = None
            got = (obj.get("beats") or obj.get("shots")) if isinstance(obj, dict) else obj
            if obj is not None and (attempt == 1 or len(got or []) >= n): break
            if obj is not None:    # too few beats: keep this answer as a fallback and ask once more
                best = obj; _event(f"director returned {len(got or [])} of {n} beats; asking again", "warn")
                user += f"\n\nReturn exactly {n} beats in the beats array."; obj = None; continue
            _event(f"director reply was not valid JSON (attempt {attempt + 1}); retrying", "warn")
        if obj is None: obj = best
        if isinstance(obj, list): obj = {"beats": obj}
        if not isinstance(obj, dict): raise ValueError("the writer's answer broke off before the beats were complete. Try again" + (", or turn Think first off." if r.deep else "."))
        raw = obj.get("beats") or obj.get("shots") or []
        if _rsi_wr() and trig: raw = _rsi_fix_trig(raw, trig)   # RSI_WRITER_RULES
        beats = []
        for x in raw[:n]:
            if not isinstance(x, dict): continue
            try: sec = float(x.get("seconds") or clip)
            except Exception: sec = clip
            beats.append(dict(title=str(x.get("title", "")).strip(), scene=str(x.get("scene") or x.get("prompt") or "").strip(),
                              motion=_unlabel(str(x.get("motion", "")).strip(), vm), seconds=sec,
                              line=str(x.get("line") or "").strip() or str(x.get("title", "")).strip()))
        beats = _own.keep_ages_in(user, beats)   # user: the idea, the style notes and the draft
        if not any(b["scene"] for b in beats): raise ValueError("empty beat sheet")
        cl = lambda v: max(1.0, min(cmax, v))
        for b in beats: b["seconds"] = cl(b["seconds"])
        if r.total_seconds:
            tgt = float(r.total_seconds); tot = sum(b["seconds"] for b in beats) or 1.0
            for b in beats: b["seconds"] = cl(b["seconds"] * tgt / tot)
            for _ in range(6):   # beats clamped at the max lose time; hand the shortfall to beats with room left
                gap = tgt - sum(b["seconds"] for b in beats)
                room = [b for b in beats if (b["seconds"] < cmax if gap > 0 else b["seconds"] > 1.0)]
                if abs(gap) < 0.05 or not room: break
                for b in room: b["seconds"] = cl(b["seconds"] + gap / len(room))
        for b in beats: b["seconds"] = round(b["seconds"], 1)
        return {"ok": True, "title": _own.keep_ages(user, str(obj.get("title", "")).strip()), "logline": _own.keep_ages(user, str(obj.get("logline", "")).strip()),
                "beats": promptrefs.hold_beats(beats, request is not None and privacy.hiding(request), "scene"),
                "route": rkey, "image_model_id": img_id, "video_model_id": vid_id,
                "clip_max": cmax, "total": round(sum(b["seconds"] for b in beats), 1)}
    except _wp.Refused as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except urllib.error.URLError:
        return JSONResponse({"ok": False, "error": "director: chat model is asleep or unreachable"}, status_code=503)
    except Exception as e:
        return JSONResponse({"ok": False, "error": privacy.scrub_error(f"director: {type(e).__name__}: {e}", request, r.idea, r.draft, r.style)}, status_code=500)

# ---- AI rewrite: reshape a rough prompt for the chosen model + goal (same R1-70B chat machine) ----
from . import rewrite_util as _rw, writerprompts as _wp
REWRITE_GOALS = _rw.GOALS

class RewriteReq(BaseModel):
    text: str = ""
    goal: str = "image"
    model_label: str | None = None
    guidance: str | None = None
    n: int = 1                       # 1, or 3 options
    context: str | None = None       # what surrounds the box (film idea for a beat, idea for a style...)
    keep_prefix: str | None = None   # fixed opening (term picker's "mzqv, ..."), preserved verbatim
    refs: list[str] | None = None    # role labels of the attached reference pictures, in picture order ("the lead man", ...)
    text_ref: str | None = None      # an earlier rewrite held on the server (hidden prompts): rewritten again in place of `text`
    _resolved: set = PrivateAttr(default_factory=set)   # fields _resolve_req filled from a reference

@app.post("/api/rewrite")
@_tracked("rewrite")
def rewrite(r: RewriteReq, request: Request = None):
    try:
        pfx = r.keep_prefix if (r.keep_prefix and (r.text or "").startswith(r.keep_prefix)) else None
        body = _rw.split_prefix(pfx, r.text or "")
        if not body.strip() and not (r.context or "").strip() and not pfx: raise ValueError("no text to rewrite")
        _wp.refuse_minor(r.text, r.context)
        if not _writer_up():
            return JSONResponse({"ok": False, "error": "rewrite: chat machine is asleep or unreachable"}, status_code=503)
        n = 3 if r.n and r.n > 1 else 1
        sys, user = _rw.build_prompt(r.goal, body, _wp.floor(), r.model_label, r.guidance, pfx, r.context, n, refs=r.refs)
        def finish(t):
            if "</think>" in t: t = t.split("</think>")[-1]
            t = _own.keep_ages("\n".join(x for x in (r.text, r.context, r.keep_prefix, *(r.refs or [])) if x), t.strip().strip('"').strip())
            if r.goal == "camera" and t: t = _rw.camera_fix(t)
            return (_rw.with_legend(_rw.apply_prefix(pfx, t), pfx, r.goal, r.model_label, r.refs) if _wp.setting("ref_legend") else _rw.apply_prefix(pfx, t)) if t else ""
        hide = request is not None and privacy.hiding(request)
        line = "" if "text" in r._resolved else (r.text or "")   # hidden prompts: the page keeps the user's own words; the rewrite stays here
        if n > 1:
            texts = [x for x in (finish(i["prompt"]) for i in _writer_items(sys, user, 0.9, n)[0]) if x]
            if not texts: raise ValueError("the model returned nothing")
            return promptrefs.rewrite_out(texts, hide, line)
        req = urllib.request.Request(WRITER_URL, data=json.dumps(dict(
            model=_writer_pick(), **WRITER_EXTRA, temperature=0.7, max_tokens=1200,
            messages=[dict(role="system", content=sys), dict(role="user", content=user)])).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=WRITER_TIMEOUT) as f: data = json.load(f)
        txt = finish(data["choices"][0]["message"]["content"] or "")
        if not txt: raise ValueError("the model returned nothing")
        return promptrefs.rewrite_out([txt], hide, line)
    except _wp.Refused as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except urllib.error.URLError:
        return JSONResponse({"ok": False, "error": "rewrite: chat machine is asleep or unreachable"}, status_code=503)
    except RuntimeError as e:
        if "asleep" in str(e): return JSONResponse({"ok": False, "error": "rewrite: chat machine is asleep or unreachable"}, status_code=503)
        return JSONResponse({"ok": False, "error": privacy.scrub_error(f"rewrite: {type(e).__name__}: {e}", request, r.text, r.context, r.keep_prefix)}, status_code=500)
    except Exception as e:
        return JSONResponse({"ok": False, "error": privacy.scrub_error(f"rewrite: {type(e).__name__}: {e}", request, r.text, r.context, r.keep_prefix)}, status_code=500)

# ---- Evolutionary prompt optimizer: seed + evolve prompt populations via the local writer ----
EVOLVE_SAFETY = _wp.SAFETY   # the locked safety floor (backend/writerprompts.py), appended after every writer prompt

def _vision_url(ref, size=448):
    """A library picture as a small JPEG data URL, for the writer to look at."""
    im = Image.open(io.BytesIO(_ref_bytes(ref))).convert("RGB"); im.thumbnail((size, size))
    b = io.BytesIO(); im.save(b, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()

def _writer_items(sys_prompt, user_text, temp, n, images=None, keys=()):
    """Ask the writer for {"items": [...]}; forced JSON, one retry. images = [(label, ref)] makes it look at pictures
    (only the big Qwen3.5 writer can see; with the small fallback the pictures are dropped). Returns (items, saw_images)."""
    if not _writer_up():
        raise RuntimeError("writer: chat machine is asleep or unreachable")
    _wp.refuse_minor(user_text)
    model = _writer_pick(); saw = bool(images) and model == WRITER_MODEL
    content = user_text
    if saw:
        content = [{"type": "text", "text": user_text}]
        for label, ref in images:
            try:
                content += [{"type": "text", "text": label}, {"type": "image_url", "image_url": {"url": _vision_url(ref)}}]
            except Exception as ex: print("[vision] skipped a picture:", ex)
    for attempt in range(2):
        req = urllib.request.Request(WRITER_URL, data=json.dumps(dict(
            model=model, **WRITER_EXTRA, response_format={"type": "json_object"}, temperature=temp - 0.2 * attempt, max_tokens=3000,
            messages=[dict(role="system", content=sys_prompt), dict(role="user", content=content)])).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=max(WRITER_TIMEOUT, 240)) as f: data = json.load(f)
        txt = data["choices"][0]["message"]["content"] or ""
        if "</think>" in txt: txt = txt.split("</think>")[-1]
        obj = None
        for lo, hi in (("{", "}"), ("[", "]")):
            s_, e_ = txt.find(lo), txt.rfind(hi)
            if obj is None and s_ >= 0 and e_ > s_:
                try: obj = json.loads(txt[s_:e_+1])
                except Exception: obj = None
        arr = (obj.get("items") or obj.get("prompts") or []) if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
        out = []
        for x in arr:
            if isinstance(x, str): x = {"prompt": x}
            if isinstance(x, dict) and str(x.get("prompt", "")).strip():
                out.append({"prompt": str(x["prompt"]).strip(), "changed": str(x.get("changed", "")).strip(),
                            **{k: str(x.get(k, "") or "").strip() for k in keys}})
        if out: return _own.keep_ages_in(user_text, out[:n]), saw
        _event(f"optimizer writer reply unusable (attempt {attempt + 1}); retrying", "warn")
    raise ValueError("the writer did not return any prompts")

def _writer_array(sys_prompt, user_prompt, temp, n):
    return [x["prompt"] for x in _writer_items(sys_prompt, user_prompt, temp, n)[0]]

def _writer_loaded(model):
    try: return any(m.get("name") == model for m in _ollama("/api/ps").get("models", []))
    except Exception: return False

def _writer_obj(sys_prompt, user_text, temp, images=None, max_tokens=4000, tries=2, job=None, may_evict=True, timeout=None, info=None,
                preload_s=None):
    """Like _writer_items, for a reply that is ONE JSON object of any shape (the Cast Lock plan). Forced JSON, one
    retry on an unreadable reply. images = [(label, ref)] as in _writer_items. Returns (object, saw_images).
    preload_s (Task F, the must-show check): when the big writer is not loaded yet, load it first within its own
    preload_s seconds, so `timeout` covers only the answer; info gets load_s."""
    if not _writer_up():
        raise RuntimeError("writer: chat machine is asleep or unreachable")
    _wp.refuse_minor(user_text)
    model = _writer_pick(may_evict=may_evict, info=info); saw = bool(images) and model == WRITER_MODEL
    if preload_s and model == WRITER_MODEL and not _writer_loaded(model):
        t_ld = time.time()
        try: _ollama("/api/generate", {"model": model, "keep_alive": "10m"}, timeout=preload_s)   # no prompt: only loads it
        except Exception as e:
            raise RuntimeError(f"the vision writer did not load within {preload_s} s ({type(e).__name__})") from None
        if info is not None: info["load_s"] = time.time() - t_ld
    content = user_text
    if saw:
        content = [{"type": "text", "text": user_text}]
        for label, ref in images:
            try: content += [{"type": "text", "text": label}, {"type": "image_url", "image_url": {"url": _vision_url(ref)}}]
            except Exception as ex: print("[vision] skipped a picture:", ex)
    for attempt in range(max(1, int(tries))):
        req = urllib.request.Request(WRITER_URL, data=json.dumps(dict(
            model=model, **WRITER_EXTRA, response_format={"type": "json_object"}, temperature=max(0.05, temp - 0.2 * attempt), max_tokens=max_tokens,
            messages=[dict(role="system", content=sys_prompt), dict(role="user", content=content)])).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout if timeout else max(WRITER_TIMEOUT, 240)) as f: data = json.load(f)
        txt = data["choices"][0]["message"]["content"] or ""
        if "</think>" in txt: txt = txt.split("</think>")[-1]
        s_, e_ = txt.find("{"), txt.rfind("}")
        if s_ >= 0 and e_ > s_:
            try:
                obj = json.loads(txt[s_:e_ + 1])
                if isinstance(obj, dict): return _own.keep_ages_in(user_text, obj), saw
            except Exception: pass
        _event(f"writer reply was not a JSON object (attempt {attempt + 1})", "warn", job)
    raise ValueError("the writer did not return a JSON object")

class EvolveSeedReq(BaseModel):
    describe: str
    avoid: str = ""
    style: str = ""
    describe_ref: str | None = None; style_ref: str | None = None; avoid_ref: str | None = None   # hidden prompts: rewritten boxes
    n: int = 6
    guidance: str | None = None

@app.post("/api/evolve/seed")
@_tracked("evolve")
def evolve_seed(r: EvolveSeedReq, request: Request = None):
    try:
        if not (r.describe or "").strip(): raise ValueError("nothing to describe")
        n = max(1, min(r.n, 12))
        sys = _wp.system("lab.seed", n=n, tail=   # editable prompt (Writer prompts) + locked floor + reply contract
               'Reply with ONLY a JSON object {"items": ["prompt 1", "prompt 2", ...]}, no markdown, no commentary.')
        if r.guidance: sys += f"\nThe target image model likes prompts written like this: {r.guidance}"
        u = r.describe.strip()
        if r.style.strip(): u += f"\n(Overall style the user wants, context only - do not repeat it verbatim in every prompt: {r.style.strip()})"
        prompts = _writer_array(sys, u, 0.95, n)
        return {"ok": True, **promptrefs.hold_list(prompts, request is not None and privacy.hiding(request))}   # R2: refs while hiding
    except urllib.error.URLError:
        return JSONResponse({"ok": False, "error": "evolve: chat machine is asleep or unreachable"}, status_code=503)
    except Exception as e:
        return JSONResponse({"ok": False, "error": privacy.scrub_error(f"evolve: {type(e).__name__}: {e}", request, r.describe, r.style)}, status_code=500)

class EvolveNextReq(BaseModel):
    describe: str
    liked: list = []
    disliked: list = []
    liked_images: list = []      # Vision-Led: library refs ("/out/<file>") of the liked pictures, same order as `liked`
    disliked_images: list = []
    probe: bool = False          # Control-Probing: change one aspect of the best prompt per new prompt
    style: str = ""
    describe_ref: str | None = None; style_ref: str | None = None   # hidden prompts: rewritten boxes, resolved in _tracked
    n: int = 6
    guidance: str | None = None

@app.post("/api/evolve/next")
@_tracked("evolve")
def evolve_next(r: EvolveNextReq, request: Request = None):
    bad = _refs_refused(request, r.liked_images, r.disliked_images)
    if bad: return bad
    try:
        n = max(1, min(r.n, 12))
        liked = [str(x).strip() for x in r.liked if str(x).strip()][:12]
        disliked = [str(x).strip() for x in r.disliked if str(x).strip()][:12]
        if not liked and not disliked: raise ValueError("no votes to evolve from")
        sys = _wp.system("lab.evolve", n=n, tail=   # editable prompt (Writer prompts) + locked floor + reply contract
               'Reply with ONLY a JSON object {"items": ["prompt 1", "prompt 2", ...]}, no markdown, no commentary.')
        if r.guidance: sys += f"\nThe target image model likes prompts written like this: {r.guidance}"
        parts = [f"Core idea: {r.describe.strip()}"]
        if r.style.strip(): parts.append(f"Overall style (context only): {r.style.strip()}")
        if liked: parts.append("LIKED prompts:\n" + "\n".join(f"- {p}" for p in liked))
        if disliked: parts.append("DISLIKED prompts:\n" + "\n".join(f"- {p}" for p in disliked))
        if r.probe and liked:
            sys = _wp.system("lab.probe", n=n, tail=   # editable prompt (Writer prompts) + locked floor + reply contract
                   'Reply with ONLY a JSON object {"items": [{"prompt": "...", "changed": "lighting"}, ...]}, no markdown.')
            if r.guidance: sys += f"\nThe target image model likes prompts written like this: {r.guidance}"
        imgs = []
        for tag, prompts_, refs in (("LIKED", liked, r.liked_images), ("DISLIKED", disliked, r.disliked_images)):
            for i, ref in enumerate([x for x in (refs or []) if x][:4]):
                imgs.append((f"{tag} picture {i + 1}" + (f" (prompt: {prompts_[i][:300]})" if i < len(prompts_) else ""), ref))
        if imgs:
            parts.append("The pictures these prompts produced follow. Judge what the user actually liked or disliked from the PICTURES "
                         "(composition, lighting, body, pose, framing, mood), not only from the words, and steer the new prompts accordingly.")
        items, saw = _writer_items(sys, "\n\n".join(parts), 0.9, n, images=imgs or None)
        return {"ok": True, **promptrefs.hold_list([x["prompt"] for x in items], request is not None and privacy.hiding(request)),
                "changed": [("" if privacy.hiding(request) else x["changed"]) for x in items], "vision": saw}   # a writer's note can quote a prompt
    except urllib.error.URLError:
        return JSONResponse({"ok": False, "error": "evolve: chat machine is asleep or unreachable"}, status_code=503)
    except Exception as e:
        return JSONResponse({"ok": False, "error": privacy.scrub_error(f"evolve: {type(e).__name__}: {e}", request, r.describe, r.style, r.liked, r.disliked)}, status_code=500)

class ImgReq(BaseModel):
    repo_id:str; prompt:str=""; model_id:str|None=None
    prompt_ref:str|None=None; negative_prompt_ref:str|None=None   # hidden prompts: text held on the server (promptrefs), resolved in _tracked
    negative_prompt:str=""; width:int=1024; height:int=1024
    steps:int=30; guidance:float=5.0; seed:int=101
    variant:str|None=None; device:str="cuda"; dtype:str="bf16"
    lora:str|None=None; lora_scale:float|None=None
    init_image:str|None=None; img2img_strength:float=0.5
    reference_images:list=[]; ref_mode:str="none"; no_auto_trigger:bool=False
    ip_repo:str|None=None; ip_subfolder:str|None=None; ip_scale:float|None=None
    ip_weight:str|None=None; ip_encoder:str|None=None
    pose_image:str|None=None; cn_repo:str|None=None; cn_scale:float=0.8
    adapter_scales:dict|None=None
    ref_seeds:list=[]   # seeds of the reference pictures, when the page knows them
    sheet:list=[]   # job ids: once this picture is done, theirs and this one go side by side on one more picture (4 angles)
    job:str|None=None
    background: bool = False   # answer once the job is in line; the page follows it in /api/jobs (_detached)
    stack:str|None=None   # the output also goes into this stack, as soon as it is saved
class VidReq(BaseModel):
    repo_id:str; image:str; prompt:str=""; model_id:str|None=None
    prompt_ref:str|None=None; negative_prompt_ref:str|None=None   # hidden prompts: resolved in _tracked
    negative_prompt:str=""; num_frames:int=81; fps:int=16; width:int=1024; height:int=576
    steps:int=30; guidance:float=5.0; seed:int=101
    variant:str|None=None; device:str="cuda"; dtype:str="bf16"
    lora:str|None=None; lora_scale:float|None=None
    last_image:str|None=None; ref_images:list=[]
    end_image:str|None=None   # the clip's last frame (a split beat's next anchor) where the graph takes one; else noted in sent.notes
    job:str|None=None
    background: bool = False   # answer once the job is in line; the page follows it in /api/jobs (_detached)
    stack:str|None=None
    sound:bool=True   # LIVE_PAN2_SOUND_OPT: false = no sound pass on a clip model that adds one
    lora_strength:float|None=None   # video LoRA strength for a model that has one (wan22-dasiwa-mzqv); None = the entry's own, 0 = off
    lora_file:str|None=None         # which save (name under ComfyUI's loras folder, see /api/video_loras); None = the default save

@app.get("/api/progress")
def progress(request: Request):
    j = _JOBS.get(_prog.get("job") or "")
    if j:
        un = stacks.unlocked(request); fr = filmrun.job_run(j.get("id"))
        if _job_hidden(j, un, FILM.hidden_jobs(un, only={fr}) if fr else ()): return {**_prog, "preview": None}
    return _prog
@app.get("/api/models")
def models(): return MODELS
@app.get("/api/video_loras")
def video_loras():
    """The mzqv video LoRA saves ComfyUI can load (for the strength/save fields beside the video model pickers)."""
    return {"saves": video_lora_saves(), "default": video_lora_default(), "strength": VLORA_STRENGTH, "root": VLORA_ROOT}
@app.post("/api/check")
def check(b:dict, request: Request = None):
    p=b.get("prompt",""); req=b.get("required",[]); ban=b.get("banned",[])
    held = bool(b.get("prompt_ref"))
    if held:   # hidden prompts: the rules check reads the text held here
        p = promptrefs.get(b["prompt_ref"])
        if p is None: return JSONResponse({"ok": False, "error": promptrefs.EXPIRED, "issues": [promptrefs.EXPIRED]}, status_code=410)
    issues=[f"missing:{w}" for w in req if w.lower() not in p.lower()]
    issues+=[f"banned:{w}" for w in ban if w.lower() in p.lower()]
    # the rule lists live in the browser, so a held text checked for a locked browser answers pass / fail only: naming the
    # missing or banned words would let the page probe the hidden prompt word by word
    if held and request is not None and privacy.hiding(request): return {"ok": not issues, "passed": not issues}
    return {"ok":not issues,"issues":issues}

class FinalReq(BaseModel):
    prompt: str = ""
    prompt_ref: str|None = None
    prefix: str = ""                 # the page's Auto-prefix, when on
    fixed: list = []                 # [text, why] the page itself put into prompt (a tool's own instruction)
    model_id: str|None = None
    what: str = "image"              # image | video
    cast: int = 0                    # how many cast pictures go along (film beats): they get the "Image 1 is ..." names
    names: list|None = None
    guidance: float|None = None
    negative: str = ""
    no_auto_trigger: bool = False

@app.post("/api/prompt/final")
def prompt_final(r: FinalReq, request: Request = None):
    """The exact text a render with these settings sends, and who wrote each part. Renders nothing, changes nothing."""
    try: promptrefs.resolve_obj(r)
    except KeyError as e: return JSONResponse({"ok": False, "error": promptrefs.why(e)}, status_code=410)
    if request is not None and privacy.hiding(request): return {"ok": True, "hidden": True}
    md = MODEL_BY_ID.get(r.model_id or "") or {}; video = r.what == "video"; added = []; p = r.prompt or ""
    if r.cast and _wp.setting("ref_legend"):
        roles = filmrun.ref_roles(md, max(0, min(int(r.cast), _LIB_REFS_MAX)), r.what, r.names); k = filmrun.ref_kind(md)
        if not video or md.get("refs"):
            lg = filmrun.legend(roles, k); had = lg and lg in p; p = filmrun.label_refs(p, roles, k)
            if lg and not had: added.append((lg, "tells the model which reference picture is who", "ref_legend"))
    if r.prefix and not video: p = r.prefix + p; added.append((r.prefix, "your Auto-prefix", "prefix"))
    if not video:
        p, t = _own.add_trigger(p, md.get("trigger"), r.no_auto_trigger)
        if t: added.append((t, "this model's trigger word: its training only switches on with it", "auto_trigger"))
    added += [(str(f[0]), str(f[1]), None) for f in r.fixed if isinstance(f, (list, tuple)) and len(f) == 2 and f[0]]
    off = []; trg = md.get("trigger")
    if not video and trg and not r.no_auto_trigger and not _wp.setting("auto_trigger") and str(trg).lower() not in p.lower(): off.append(dict(switch="auto_trigger", what=f"this model's trigger word, {trg}"))
    if r.cast and not _wp.setting("ref_legend") and (not video or md.get("refs")): off.append(dict(switch="ref_legend", what="the names of the cast pictures"))
    if video and md.get("backend") == "pan2" and not _wp.setting("pan2_rewrite"): off.append(dict(switch="pan2_rewrite", what="PAN2's rewrite of the motion prompt"))
    neg = r.negative; nwhy = None
    if video and not neg.strip() and (md.get("comfy") or {}).get("graph") == "ltx25" and _wp.setting("video_negative"):
        neg = comfy_h3.LTX_NEG; nwhy = "LTX 2.5's default negative prompt, because yours is empty"
    if video and md.get("backend") == "pan2": neg = _pan2_negative(5); nwhy = "PAN2's own fixed negative prompt; yours is not used by this model"
    bad = _wp.minor_terms(p)
    return {"ok": True, "prompt": p, "parts": _own.split_parts(p, r.prompt, added), "negative": neg, "negative_why": nwhy, "off": off,
            "rewrite": "PAN2 was trained on long timed captions, so an AI writer expands this from the first frame when the clip starts. The job lists the text it sent."
                       if video and md.get("backend") == "pan2" and _wp.setting("pan2_rewrite") else None,
            "refused": f"\"{bad}\" reads as underage: this will be refused." if bad else None}

@app.post("/api/image")
@_detached
@_tracked("image")
def image(r:ImgReq, request: Request = None):
    bad = _refs_refused(request, r.reference_images, r.pose_image, r.init_image) or _stack_refused(r.stack, request) or _jobs_refused(request, _earlier(r.reference_images) + r.sheet)
    if bad: return bad
    _mt = _wp.minor_terms(r.prompt)
    if _mt: return JSONResponse({"ok": False, "error": f"Refused: \"{_mt}\" reads as underage. Your prompt was not changed."}, status_code=400)
    _gpu.acquire()
    try:
        _begin(r.job,r.steps)
        r.reference_images=_from_jobs(r.reference_images)
        _sp=_spec(r.model_id,r.repo_id); _fired=[]
        if (r.reference_images or r.init_image) and _wp.setting("edit_new_seed"):
            _rf={os.path.basename(str(x).split("?")[0]) for x in [*r.reference_images, r.init_image] if isinstance(x,str) and x.strip().startswith("/out/")}
            _taken=list(r.ref_seeds or [])+([e.get("seed") for e in _lib_items() if e["file"] in _rf] if _rf else [])
            _ns=_wp.fresh_seed(r.seed,_taken)
            if _ns!=r.seed:
                _event(f"seed {r.seed} is a reference picture's own seed, which only redraws it: using {_ns} instead "
                       "(switch: Models & Settings, \"Edits: don't reuse a reference picture's seed\")", "info", r.job)
                _fired.append(f"Edits: don't reuse a reference picture's seed: seed {r.seed} changed to {_ns}")
                r.seed=_ns
        _trig=_sp.get("trigger")
        r.prompt,_tadd=_own.add_trigger(r.prompt,_trig,r.no_auto_trigger)
        if _tadd:
            _fired.append(f"Put the LoRA trigger word first: added \"{_trig}\" at the start of the prompt")
        dev,dt=_device(r.device),_dtype(r.dtype)
        pipe=_load(r.repo_id,r.variant,dt,dev,r.lora,r.lora_scale,r.ref_mode,r.ip_repo,r.ip_subfolder,r.cn_repo,
                   r.ip_weight,r.ip_encoder,_sp)
        if r.adapter_scales and _sp.get("loras"):
            _nm=[l["adapter"] for l in _sp["loras"]]
            _wt=[float(r.adapter_scales.get(l["adapter"], l.get("scale",1.0))) for l in _sp["loras"]]
            try: pipe.set_adapters(_nm,_wt)
            except Exception as _e: print("adapter_scales override failed:",_e)
        _lw={l["adapter"]: float((r.adapter_scales or {}).get(l["adapter"], l.get("scale",1.0))) for l in (_sp.get("loras") or [])}
        gen=torch.Generator(device=dev).manual_seed(r.seed)
        if r.ref_mode=="edit" and r.reference_images and _wp.setting("edit_refs_keep_shape"):
            refs=[_pil_keep(b) for b in r.reference_images]   # whole picture, own shape: the edit model sizes each reference itself
            if any(abs(x.width/x.height-r.width/r.height)>0.02 for x in refs):
                _fired.append("Edits: pass reference pictures whole: a reference with another shape than the output was passed whole, not centre-cropped")
        else: refs=[_pil(b,r.width,r.height) for b in r.reference_images]
        c=dict(prompt=r.prompt,
               width=r.width, height=r.height, num_inference_steps=r.steps,
               guidance_scale=r.guidance, true_cfg_scale=r.guidance, generator=gen)
        if r.negative_prompt: c["negative_prompt"]=r.negative_prompt  # else keep each pipeline's own default
        elif (r.guidance or 0) > 1 and _wp.setting("blank_negative"):   # Qwen turns true CFG on only when a negative prompt is given
            c["negative_prompt"]=" "; _fired.append("Image guidance: send a blank negative prompt when yours is empty: sent a blank one so guidance takes effect")
        if refs and r.ref_mode=="edit":            c["image"]=refs
        elif refs and r.ref_mode=="ipadapter":
            c["ip_adapter_image"]=refs
            if r.ip_scale is not None:
                try: pipe.set_ip_adapter_scale(r.ip_scale)
                except Exception: pass
        if r.pose_image and r.cn_repo:
            c["image"]=_pil(r.pose_image,r.width,r.height)
            c["controlnet_conditioning_scale"]=r.cn_scale
        if r.init_image and "image" not in c:
            c["image"]=_pil(r.init_image,r.width,r.height); c["strength"]=r.img2img_strength
        _cc=_accepted(pipe,c); _nt=[]
        if "negative_prompt" not in c and (r.guidance or 0) > 1: _nt.append("no negative prompt sent (blank-negative switch off): guidance has no effect on Qwen models")
        _dr=_jsent.dropped(c,_cc)
        if _dr: _nt.append("this model ignores: "+", ".join(_dr))
        _job_sent(r.job, dict(model=r.model_id or r.repo_id, prompt=_cc.get("prompt"), negative=_cc.get("negative_prompt"),
                              seed=r.seed, steps=r.steps, guidance=r.guidance, size=f"{r.width}x{r.height}",
                              loras=[f"{k} {v:g}" for k,v in _lw.items()]+([f"{r.lora} {(r.lora_scale if r.lora_scale is not None else 1.0):g}"] if r.lora else []),
                              refs=len(refs) or None, ref_mode=r.ref_mode if refs else None, strength=_cc.get("strength"),
                              switches=_fired, notes=_nt))
        with _Watch(pipe,r.job,r.height,r.width): img=pipe(**_cc).images[0]
        _prog.update(phase="done")
        name=f"img_{int(time.time())}_{r.seed}.png"; img.save(os.path.join(OUT_DIR,name))
        sn=_to_stack(r.stack,name,request)
        return {"ok":True,**({} if r.background else {"image":_b64(img)}),"file":name,"seed":r.seed,**({"stack_note":sn} if sn else {})}
    except Exception as e: return _err(e)
    finally: _gpu.release()

class BatchReq(BaseModel):
    shared: dict = {}; each: list[dict] = []   # what the pictures have in common (ImgReq fields), and what differs per picture
@app.post("/api/batch")
def image_batch(r: BatchReq, request: Request):
    """A whole batch of pictures in one request, so a page that closes right after the tap can't cut it short. Each gets its place
    in line, in this order; the first one refused ends it, and its answer says why (410, as for one picture: its words have expired on the
    server). A picture may name an earlier one of the batch by the id the page gave it ("job:<id>", sheet), also when that id was taken and
    the job got another."""
    out, real, code = [], {}, 200
    for e in r.each:
        try: q = ImgReq(**{**r.shared, **e, "background": True})
        except ValueError as x: out.append({"ok": False, "error": "; ".join(f"{'.'.join(map(str, f['loc']))}: {f['msg']}" for f in x.errors())}); break
        mine = q.job
        try:
            q.sheet = [real.get(i, i) for i in q.sheet]
            q.reference_images = ["job:" + real.get(s[4:], s[4:]) if isinstance(s, str) and s.startswith("job:") else s for s in q.reference_images]
            a = image(q, Request({**request.scope}))   # (its own copy: a render notes in it which stack it may go into)
        except Exception as x: a = _err(x, prog=False)   # nobody can make sense of it: those before it are in line, so their ids are told
        out.append(a if isinstance(a, dict) else json.loads(a.body)); code = getattr(a, "status_code", 200)
        if not out[-1].get("ok"): break
        real[mine] = out[-1]["job"]
    said = {"ok": len(out) == len(r.each) and all(a.get("ok") for a in out), "jobs": out}
    return JSONResponse(said, status_code=410) if code == 410 else said

class ExtendReq(BaseModel):
    image: str                       # "/out/<file>" or a data URL
    left: float = 0; right: float = 0; top: float = 0; bottom: float = 0   # how much to add, % of the picture's width / height
    prompt: str = ""                 # what the whole scene shows (optional)
    prompt_ref: str|None = None
    exact: bool = False              # prompt is the whole text, edited in the "Exact prompt" panel: sent as written
    seed: int|None = None
    device: str = "cuda"; dtype: str = "bf16"
    job: str|None = None
    background: bool = False   # answer once the job is in line; the page follows it in /api/jobs (_detached)
    stack: str|None = None

@app.post("/api/extend")
@_detached
@_tracked("extend")
def extend(r: ExtendReq, request: Request = None):
    """The picture with new space around it, filled in by the outpainting add-on (backend/extend.py)."""
    bad = _refs_refused(request, r.image) or _stack_refused(r.stack, request)
    if bad: return bad
    _mt = _wp.minor_terms(r.prompt)
    if _mt: return JSONResponse({"ok": False, "error": f"Refused: \"{_mt}\" reads as underage. Your prompt was not changed."}, status_code=400)
    try: photo = _ext.load(_ref_bytes(r.image))
    except Exception: return JSONResponse({"ok": False, "error": "that picture can't be read"}, status_code=400)
    try: p = _ext.plan(photo.width, photo.height, r.left, r.right, r.top, r.bottom)
    except ValueError as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    text = r.prompt if r.exact and r.prompt.strip() else _ext.prompt(r.prompt)
    seed = r.seed if r.seed is not None else _random.randrange(2**31)
    _gpu.acquire()
    try:
        _begin(r.job, len(_ext.SIGMAS))
        dev, dt = _device(r.device), _dtype(r.dtype); sp = _ext.SPEC
        pipe = _load(sp["repo_id"], None, dt, dev, None, None, "edit", spec=sp)
        if not getattr(pipe, "_omt_extend", False):   # this pipeline is cached under the add-on's own id: no other tool sees the change
            from diffusers import FlowMatchEulerDiscreteScheduler
            pipe.scheduler = FlowMatchEulerDiscreteScheduler.from_config(pipe.scheduler.config, **_ext.SCHEDULER); pipe._omt_extend = True
        photo, cv = _ext.canvas(photo, p)
        c = dict(prompt=text, image=[cv], sigmas=list(_ext.SIGMAS), num_inference_steps=len(_ext.SIGMAS), true_cfg_scale=1.0,
                 output_resolution=_ext.resolution(p), generator=torch.Generator(device=dev).manual_seed(seed))
        lost = _jsent.dropped(c, _accepted(pipe, c))
        if lost: raise RuntimeError("the installed diffusers is too old for the outpainting add-on (it does not take " + ", ".join(lost) + ")")
        _job_sent(r.job, dict(model=sp["id"], prompt=text, seed=seed, steps=len(_ext.SIGMAS), guidance=1.0, size=f"{p['width']}x{p['height']}",
                              loras=[f"{l['adapter']} {l['scale']:g}" for l in sp["loras"]], refs=1, ref_mode="edit",
                              notes=[f"kept {p['kept']*100:.0f}% of the canvas; the original picture was put back over the result"]))
        gw, gh = _ext.gen_size(p)
        with _Watch(pipe, r.job, gh, gw): out = pipe(**c).images[0]
        img = _ext.finish(out, photo, p)
        _prog.update(phase="done")
        name = f"img_{int(time.time())}_{seed}.png"; img.save(os.path.join(OUT_DIR, name))
        sn = _to_stack(r.stack, name, request)
        return {"ok": True, **({} if r.background else {"image": _b64(img)}), "file": name, "seed": seed, "width": img.width, "height": img.height, **({"stack_note": sn} if sn else {})}
    except Exception as e: return _err(e)
    finally: _gpu.release()

# H3 family runs on the ComfyUI box over the tailnet (no diffusers pipeline, no local GPU).
# Private comparison/testing only: H3's community licence excludes the United States.
def _snap_frames(mid, n):
    """Clip length -> the nearest frame count the model accepts (FRAME_RULE "Ak+B", e.g. 17k+5 for H3)."""
    n = max(1, int(n or 1)); m = re.match(r"^(\d+)k\+?(\d*)$", FRAME_RULE.get(mid or "", "any"))
    if not m: return n
    a_, b_ = int(m[1]), int(m[2] or 0)
    return a_ * max(1, round((n - b_) / a_)) + b_

def _video_comfyui(r, spec, request=None):
    _gpu.acquire()   # same single-GPU lock as diffusers jobs
    try:
        _begin(r.job, r.steps)
        if _cache: _evict(); _event("unloaded the OMT image model so ComfyUI gets the GPU", "info", r.job)
        _prog.update(phase="loading on ComfyUI", t=time.time())
        _writer_unload()
        cm = spec.get("comfy") or {}
        try: _vl = resolve_video_lora(spec, r.lora_strength, r.lora_file)   # None for a model without a video LoRA (plain DaSiWa)
        except ValueError as e:   # refused (unknown save, bad strength, no save yet): the job still shows what was asked
            _job_sent(r.job, dict(model=r.model_id or spec.get("id"), prompt=r.prompt, seed=r.seed, size=f"{r.width}x{r.height}",
                                  frames=r.num_frames, fps=r.fps,
                                  video_lora=dict(file=r.lora_file or "(default save)", strength=r.lora_strength if r.lora_strength is not None
                                                  else (spec.get("video_lora") or {}).get("strength"), loaded=False),
                                  notes=[f"video LoRA refused, nothing rendered: {e}"]))
            raise
        if _vl: cm = dict(cm, low_lora=_vl)
        _vnote = [] if _vl or (r.lora_strength is None and not r.lora_file) else ["this model has no video LoRA: the LoRA strength/save fields were not used"]
        frames = _snap_frames(spec.get("id"), r.num_frames)
        name = comfy_h3.upload_image(r.image) if r.image else None
        want_end = r.end_image or r.last_image   # only graphs that take an end frame get one; the others say so in sent.notes
        last = comfy_h3.upload_image(want_end) if want_end and comfy_h3.supports_end(cm) else None
        refs = [comfy_h3.upload_image(b) for b in (r.ref_images or [])][:11]
        if cm.get("graph") == "h3ref" and name: refs = [name] + refs   # the opening still is Picture 1
        comfy_h3.USE_DEFAULT_NEG = lambda: _wp.setting("video_negative")
        graph = comfy_h3.build(cm, name, r.prompt, r.width, r.height, frames, r.fps, r.seed,
                               last=last, refs=refs, negative=r.negative_prompt, steps=r.steps, cfg=r.guidance)
        _event(f"ComfyUI graph '{cm.get('graph', 'h3')}': {frames} frames" + (", end frame" if last else "") + (f", {len(refs)} reference pictures" if refs else "")
               + (f", video LoRA {_vl['file']} at {_vl['strength']:g} on the low-noise model" if _vl else ""), "info", r.job)
        _ss = comfy_h3.sent_settings(cm, r.negative_prompt, r.steps, r.guidance, end_frame=bool(want_end),
                                     end_note=None if r.end_image else "end frame not supported by this model: started from the first frame only")
        _job_sent(r.job, dict(model=r.model_id or spec.get("id"), prompt=r.prompt, negative=_ss["negative"], seed=r.seed, steps=_ss["steps"],
                              guidance=_ss["guidance"], size=f"{r.width}x{r.height}", frames=frames, fps=r.fps, start_image=bool(name) or None,
                              refs=len(refs) or None, end_frame=bool(last) or None, switches=_ss["switches"], notes=list(_ss["notes"]) + _vnote,
                              loras=_ss.get("loras"), video_lora=_ss.get("video_lora")))
        def _pg(v, m): _drew(r.job); _prog.update(phase="denoising", step=int(v or 0), total=int(m or 0), t=time.time())
        def _pv(b): _prog.update(preview="data:image/jpeg;base64," + base64.b64encode(b).decode(), t=time.time())
        def _st(s): _prog.update(phase=s if s != "denoising" else "denoising", t=time.time())
        def _tk(s):   # keep the heartbeat alive only while ComfyUI is still loading models (no progress events yet)
            if str(_prog.get("phase", "")).startswith("loading"): _prog.update(t=time.time())
        mp4 = comfy_h3.run(graph, tick=_tk, on_progress=_pg, on_preview=_pv, on_stage=_st)
        _prog.update(phase="done")
        fn = f"vid_{int(time.time())}_{r.seed}.mp4"
        with open(os.path.join(OUT_DIR, fn), "wb") as f: f.write(mp4)
        _rsi_push_in(fn, r.prompt, r.job)   # RSI_PUSH_IN
        _strip_mp4(fn, r.job)
        sn = _to_stack(r.stack, fn, request)
        return {"ok": True, "video": "/out/" + fn, "file": fn, "seed": r.seed, **({"stack_note": sn} if sn else {})}  # stream from /out (inline b64 stalled mobile)
    except Exception as e:
        return _err(e)
    finally:
        _gpu.release()


_PUSH_RE = re.compile(r"\b(push(es|ing)?[- ]?in|dolly(ing)?[- ]in|zoom(s|ing)?[- ]in|slow(ly)? zoom)", re.I)
def _rsi_push_in(fn, prompt, job=None):
    """RSI p1: the video models ignore 'slow push-in', so do it after render: a smooth 12% centre zoom, same size, no cut."""
    try:
        if not _wp.setting("push_in") or not prompt or not _PUSH_RE.search(prompt): return
        import imageio_ffmpeg, subprocess as sp
        src = os.path.join(OUT_DIR, fn); tmp = src + ".push.mp4"
        info = sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", src], capture_output=True, text=True).stderr
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info); wh = re.search(r", (\d{3,5})x(\d{3,5})", info); fr = re.search(r"([\d.]+) fps", info)
        if not (m and wh and fr): raise RuntimeError("could not read the clip's size/length")
        fps = float(fr.group(1)); n = max(1, round((int(m.group(1))*3600 + int(m.group(2))*60 + float(m.group(3))) * fps) - 1)
        w, h = int(wh.group(1)), int(wh.group(2))
        vf = (f"scale={w*3}:{h*3}:flags=lanczos,zoompan=z='1+0.12*on/{n}':d=1:s={w}x{h}:fps={fps:g}"
              ":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'")
        pr = sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-vf", vf,
                     "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "copy", tmp], capture_output=True, text=True)
        if pr.returncode != 0: raise RuntimeError(pr.stderr[-300:])
        os.replace(tmp, src)
        _event("camera push-in applied after render (the model ignores it)", "info", job)
    except Exception as e:
        _event(f"push-in step skipped: {e}", "warn", job)

# ---- LIVE_PAN2_SOUND: MMAudio track for a FastPAN2 clip (caller holds _gpu). On failure the silent clip is kept. ----
def _pan2_sound(name, prompt, seed, job, card=None):
    import tempfile, shutil as sh
    try:
        src = os.path.join(OUT_DIR, name); dur = round(_clip_seconds(src), 2)
        comfy_h3.free(); _writer_unload()
        _prog.update(phase="generating sound (MMAudio)", t=time.time())
        tmp = tempfile.mkdtemp(prefix="mma_")
        cmd = [MMA_DIR + "/.venv/bin/python", "demo.py", "--variant", "large_44k_v2", "--video", src, "--prompt", prompt,
               "--negative_prompt", "music, speech, voice", "--duration", str(dur), "--num_steps", "25",
               "--cfg_strength", "4.5", "--seed", str(seed), "--output", tmp]
        p = _run_for(job, cmd, 1800, cwd=MMA_DIR,   # stopped here, the finished clip is kept without sound
                     env=(dict(os.environ, CUDA_VISIBLE_DEVICES=card or os.environ["MMA_GPU"]) if (card or os.environ.get("MMA_GPU")) else None))
        out = os.path.join(tmp, os.path.splitext(name)[0] + ".mp4")
        if p.returncode != 0 or not os.path.isfile(out): raise RuntimeError((p.stdout + p.stderr)[-300:])
        new = os.path.splitext(name)[0] + "_sfx.mp4"
        sh.move(out, os.path.join(OUT_DIR, new)); sh.rmtree(tmp, ignore_errors=True)
        try: os.remove(src)
        except Exception: pass
        _event("sound track added (MMAudio)", "info", job)
        return new
    except Exception as e:
        _event(f"sound step skipped, clip kept silent: {e}", "warn", job)
        return name

# ---- LIVE_PAN2: render a clip with FastPAN2 through backend/pan2/backends.py (own process; frees the GPU after) ----
# ---- OMT_TWO_CLIPS: with two cards (OMT_GPU_SPLIT) there is one ComfyUI per card, so two FastPAN2 clips render at once.
# Card 1 (port 8188) is tried first; card 0 (port 8189) is shared with the image model and keeps the one-job lock _gpu. ----
_GPU1 = threading.Lock()
def _pan2_slot():
    if not os.environ.get("OMT_GPU_SPLIT"): _gpu.acquire(); return _gpu, None, None
    _arrived()
    while True:
        for lk, url, card in ((_GPU1, "http://127.0.0.1:8188", "1"), (_gpu, "http://127.0.0.1:8189", "0")):
            if lk.acquire(blocking=False): return lk, url, card
        time.sleep(0.5); _still_wanted()
_VID_STAMP = [0, threading.Lock()]
def _vid_stamp():
    """The second a clip's file name carries, never the same twice: two clips started together must not share a file."""
    with _VID_STAMP[1]:
        _VID_STAMP[0] = max(int(time.time()), _VID_STAMP[0] + 1); return _VID_STAMP[0]

def _pan2_negative(secs):
    try: return open(os.path.join(os.path.dirname(__file__), "pan2", "pan2_negative.txt"), encoding="utf-8").read().format(a=float(secs))
    except Exception: return ""

def _run_for(job, cmd, timeout, **kw):
    """subprocess.run for the program that does a job's work: Stop ends it (job_cancel kills what is in _PROCS), whatever it is doing."""
    import subprocess as sp
    p = sp.Popen(cmd, stdout=sp.PIPE, stderr=sp.PIPE, text=True, **kw); _PROCS[job] = p
    try: out, err = p.communicate(timeout=timeout)
    except BaseException: p.kill(); p.communicate(); raise
    finally: _PROCS.pop(job, None)
    if _is_cancelled(job): raise _Cancelled("cancelled by you")
    return sp.CompletedProcess(cmd, p.returncode, out, err)

def _video_pan2(r, spec, request=None):
    import tempfile, sys
    lk, curl, card = _pan2_slot()   # OMT_TWO_CLIPS
    try:
        _begin(r.job, r.steps)
        if card is None: _writer_room(r.job)
        w, h = int(r.width or 1024), int(r.height or 576)
        secs = max(1.0, min(5.0, (r.num_frames or 121) / float(r.fps or 24)))
        td = tempfile.mkdtemp(prefix="pan2_")
        ip = os.path.join(td, "start.png"); _pil(r.image, w, h).save(ip)
        name = f"vid_{_vid_stamp()}_{r.seed}.mp4"; outp = os.path.join(OUT_DIR, name)
        jf = os.path.join(td, "jobs.json"); rf = os.path.join(td, "res.json")
        json.dump([dict(id="live", image=ip, prompt=r.prompt, seed=int(r.seed), seconds=secs, out=outp)], open(jf, "w"))
        sent = dict(model="fastpan2", prompt=r.prompt, negative=_pan2_negative(secs), seed=r.seed, size=f"{w}x{h}", frames=r.num_frames, fps=24, start_image=True,
                    notes=["the AI writer is expanding this prompt; the text it sends replaces this line when the clip is done" if _wp.setting("pan2_rewrite") else "sent as written"])
        _job_sent(r.job, sent)
        _prog.update(phase="rendering (FastPAN2)")
        env = dict(os.environ, PAN2_SIZE=f"{w}x{h}", PAN2_KEEPALIVE="10m")
        if curl: env["COMFY_URL"] = curl
        pr = _run_for(r.job, [sys.executable, "-u", os.path.join(os.path.dirname(__file__), "pan2", "backends.py"), "pan2", jf, rf], 3600, env=env)
        row = (json.load(open(rf)).get("rows") or [{}])[0] if os.path.exists(rf) else {}
        if not row.get("ok") or not os.path.exists(outp):
            raise RuntimeError(row.get("error") or (pr.stderr or pr.stdout)[-400:] or "FastPAN2 produced no clip")
        cf = outp[:-4] + ".caption.txt"
        try:   # what PAN2 really got goes on the job: no rewrite the user cannot read
            cap = open(cf, encoding="utf-8").read(); os.remove(cf)
            if cap and cap != r.prompt: _job_sent(r.job, dict(sent, prompt=cap, notes=["expanded by the AI writer from: " + r.prompt]))
        except Exception: pass
        _rsi_push_in(name, r.prompt, r.job)   # RSI_PUSH_IN
        if r.sound: name = _pan2_sound(name, r.prompt, r.seed, r.job, card)   # LIVE_PAN2_SOUND (LIVE_PAN2_SOUND_OPT: skip when sound=false)
        else: _event("sound pass skipped: the request asked for a silent clip", "info", r.job)
        _strip_mp4(name, r.job)
        _prog.update(phase="done")
        sn = _to_stack(r.stack, name, request)
        return {"ok": True, "video": "/out/" + name, "file": name, "seed": r.seed, **({"stack_note": sn} if sn else {})}
    except Exception as e: return _err(e)
    finally: lk.release()

@app.post("/api/video")
@_detached
@_tracked("video")
def video(r:VidReq, request: Request = None):
    bad = _refs_refused(request, r.image, r.last_image, r.end_image, r.ref_images) or _stack_refused(r.stack, request)
    if bad: return bad
    _mt = _wp.minor_terms(r.prompt)
    if _mt: return JSONResponse({"ok": False, "error": f"Refused: \"{_mt}\" reads as underage. Your prompt was not changed."}, status_code=400)
    spec=MODEL_BY_ID.get(r.model_id or "")
    if spec and spec.get("backend")=="comfyui":
        return _video_comfyui(r,spec,request)
    if spec and spec.get("backend")=="pan2":   # LIVE_PAN2
        return _video_pan2(r,spec,request)
    _gpu.acquire()
    try:
        _begin(r.job,r.steps)
        dev,dt=_device(r.device),_dtype(r.dtype)
        pipe=_load(r.repo_id,r.variant,dt,dev,r.lora,r.lora_scale,spec=_spec(r.model_id,r.repo_id))
        gen=torch.Generator(device=dev).manual_seed(r.seed)
        c=dict(prompt=r.prompt,
               image=_pil(r.image,r.width,r.height), width=r.width, height=r.height,
               num_frames=r.num_frames, num_inference_steps=r.steps,
               guidance_scale=r.guidance, generator=gen, output_type="pil")
        if r.negative_prompt: c["negative_prompt"]=r.negative_prompt
        _cc=_accepted(pipe,c); _dr=_jsent.dropped(c,_cc)
        _job_sent(r.job, dict(model=r.model_id or r.repo_id, prompt=_cc.get("prompt"), negative=_cc.get("negative_prompt"), seed=r.seed,
                              steps=r.steps, guidance=r.guidance, size=f"{r.width}x{r.height}", frames=r.num_frames, fps=r.fps, start_image=True,
                              notes=(["this model ignores: "+", ".join(_dr)] if _dr else [])
                                    +([comfy_h3.END_FRAME_NOTE if r.end_image else "end frame not supported by this model: started from the first frame only"]
                                      if (r.end_image or r.last_image) else [])))
        with _Watch(pipe,r.job,r.height,r.width): out=pipe(**_cc)
        pils=_frames_to_pil(out.frames[0])
        name=f"vid_{int(time.time())}_{r.seed}.mp4"; p=_save_video(pils,r.fps,name)
        _rsi_push_in(name, r.prompt, r.job)   # RSI_PUSH_IN
        _strip_mp4(name, r.job)
        _prog.update(phase="done")
        sn=_to_stack(r.stack,name,request)
        return {"ok":True,"video":"/out/"+name,"file":name,"seed":r.seed,**({"stack_note":sn} if sn else {})}  # stream from /out; inline b64 (~19MB) stalled mobile
    except Exception as e: return _err(e)
    finally: _gpu.release()

# ---- audio pass: MMAudio (video -> matching sound), run in its own venv so its deps never touch the OMT ----
MMA_DIR = "/mnt/models/mmaudio"
class AudioReq(BaseModel):
    file: str                    # a clip in out/ (as returned by /api/video)
    prompt: str = ""             # what it should sound like
    negative_prompt: str = ""
    prompt_ref: str|None = None; negative_prompt_ref: str|None = None   # hidden prompts: resolved in _tracked
    steps: int = 25; cfg: float = 4.5; seed: int = 1
    job: str|None = None
    background: bool = False   # answer once the job is in line; the page follows it in /api/jobs (_detached)
    stack: str|None = None

def _clip_seconds(path):
    import imageio_ffmpeg, subprocess as sp
    err = sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", path], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 5.0

@app.post("/api/audio")
@_detached
@_tracked("audio")
def audio(r: AudioReq, request: Request = None):
    import subprocess as sp, tempfile, shutil
    src = os.path.join(OUT_DIR, os.path.basename(r.file))
    try: _visible_files([r.file], request)
    except _FileErr: return JSONResponse({"ok": False, "error": f"no such clip in out/: {r.file}"}, status_code=404)
    bad = _stack_refused(r.stack, request)
    if bad: return bad
    _gpu.acquire()
    try:
        _begin(r.job, r.steps)
        _evict()
        comfy_h3.free(); _writer_unload()
        dur = round(_clip_seconds(src), 2)
        _prog.update(phase="generating sound (MMAudio)", t=time.time())
        tmp = tempfile.mkdtemp(prefix="mma_")
        cmd = [MMA_DIR + "/.venv/bin/python", "demo.py", "--variant", "large_44k_v2", "--video", src, "--prompt", r.prompt,
               "--negative_prompt", r.negative_prompt, "--duration", str(dur), "--num_steps", str(r.steps),
               "--cfg_strength", str(r.cfg), "--seed", str(r.seed), "--output", tmp]
        p = sp.Popen(cmd, cwd=MMA_DIR, stdout=sp.PIPE, stderr=sp.STDOUT, text=True); _PROCS[r.job] = p
        lines = []
        for line in p.stdout:              # stream its log: keeps the heartbeat alive and keeps the tail for errors
            lines.append(line.rstrip()); lines[:] = lines[-40:]
            _prog.update(t=time.time())
        p.wait(timeout=1800)
        out = os.path.join(tmp, os.path.splitext(os.path.basename(src))[0] + ".mp4")
        if p.returncode != 0 or not os.path.isfile(out):
            raise RuntimeError("MMAudio failed: " + " | ".join(lines[-6:])[:500])
        name = os.path.splitext(os.path.basename(src))[0] + f"_sfx{r.seed}.mp4"
        shutil.move(out, os.path.join(OUT_DIR, name)); shutil.rmtree(tmp, ignore_errors=True)
        _strip_mp4(name, r.job)
        _prog.update(phase="done")
        sn = _to_stack(r.stack, name, request)
        return {"ok": True, "video": "/out/" + name, "file": name, "seconds": dur, **({"stack_note": sn} if sn else {})}
    except Exception as e: return _err(e)
    finally: _gpu.release()

@app.get("/api/debug/adapters")
def dbg_adapters():
    out = {}
    for key, pipe in _cache.items():
        t = getattr(pipe, "transformer", None); d = {"model": str(key[-1])}
        try: d["listed"] = pipe.get_list_adapters()
        except Exception as e: d["listed"] = str(e)
        try: d["active"] = pipe.get_active_adapters()
        except Exception as e: d["active"] = str(e)
        cnt = {}; scl = {}
        if t is not None:
            for n, mod in t.named_modules():
                la = getattr(mod, "lora_A", None)
                if la is not None and hasattr(la, "keys"):
                    for ad in la.keys():
                        cnt[ad] = cnt.get(ad, 0) + 1
                        if ad not in scl: scl[ad] = getattr(mod, "scaling", {}).get(ad)
        d["patched_layers"] = cnt; d["scaling_example"] = scl; out[str(key[0])] = d
    return out

# ---- shared library: one index of everything on the server, so every device sees the same pictures and clips ----
_LIB_FILE = os.path.join(OUT_DIR, "library.jsonl"); _LIB_LOCK = threading.Lock()
_SIZES = libmeta.Sizes(os.path.join(DATA_DIR, "sizes.json")); _MARKS = marks.Store(os.path.join(DATA_DIR, "marks.json"))
_TRASH = os.path.join(OUT_DIR, "trash"); _THUMBS = os.path.join(OUT_DIR, "thumbs")
def _lib_add(**e):
    e.setdefault("t", time.time())
    with _LIB_LOCK, open(_LIB_FILE, "a") as f: f.write(json.dumps(e) + "\n")
    _CHECKS.poke()
def _lib_rev():
    """A number that is another one after every change to a library item, a mark or a stack. An open page gets it with /api/jobs, and
    asks for its list again when it is not the one its list was read at: made, deleted, marked or hidden on another device."""
    t = 0
    for p in (_LIB_FILE, _MARKS.path, stacks.STORE.path):
        try: st = os.stat(p); t += st.st_mtime_ns + st.st_size
        except OSError: pass
    try:   # files put into out/ or taken out by hand: counted, because the job list is saved there too and is no news of the library
        m = os.stat(OUT_DIR).st_mtime_ns
        if _OUT_SEEN[0] != m: _OUT_SEEN[:] = [m, sum(n.lower().endswith(_JOIN_IMG + _JOIN_VID) for n in os.listdir(OUT_DIR))]
        t += _OUT_SEEN[1]
    except OSError: pass
    return format(t, "x")
_OUT_SEEN = [None, 0]   # when out/ last changed, and how many pictures and clips were in it then
def _lib_items():
    idx = {}
    try:
        for line in open(_LIB_FILE):
            try: e = json.loads(line)
            except Exception: continue
            if e.get("deleted"): idx[e["file"]] = None
            else: idx[e["file"]] = {**(idx.get(e["file"]) or {}), **e}
    except FileNotFoundError: pass
    jp = {j.get("file"): j for j in _JOBS.values() if j.get("file")}
    for fn in os.listdir(OUT_DIR):   # older outputs made before the index existed
        if fn in idx or not (fn.startswith(("img_", "vid_", "up_")) and fn.endswith((".png", ".jpg", ".jpeg", ".webp", ".mp4"))): continue
        j = jp.get(fn) or {}
        idx[fn] = dict(file=fn, t=os.path.getmtime(os.path.join(OUT_DIR, fn)), prompt=j.get("prompt", ""), model=j.get("model"), seed=j.get("seed"))
    out = []
    for fn, e in idx.items():
        if e and os.path.exists(os.path.join(OUT_DIR, fn)):
            e["kind"] = "video" if fn.endswith(".mp4") else "image"; out.append(e)
    return sorted(out, key=lambda e: -e.get("t", 0))

def _unchecked():
    """Clips the quick check has not looked at, newest first; none while its switch is off. A file that is not filed yet may
    still be written (the push-in zoom and the sound pass replace it), so it has to be a minute old."""
    if not _wp.setting("quick_check"): return []
    def ready(e):
        try: return e.get("job") or e.get("source") or time.time() - os.path.getmtime(os.path.join(OUT_DIR, e["file"])) > 60
        except OSError: return False
    joined = lambda e: e["file"].startswith("vid_movie_")   # a film or a join: its cuts are on purpose, and its parts were checked one by one
    return [e["file"] for e in _lib_items() if e["kind"] == "video" and not _MARKS.checked(e["file"]) and not joined(e) and ready(e)]
def _check_clip(fn):
    import imageio_ffmpeg
    _MARKS.flag(fn, clipcheck.check_file(os.path.join(OUT_DIR, fn), imageio_ffmpeg.get_ffmpeg_exe()))
_CHECKS = clipcheck.Worker(_unchecked, _check_clip, idle=lambda: not _gpu.locked())

def _lib_marked(items, mark):
    """(how many of each kind and mark there are, the items with that mark). `items`: what this caller may see."""
    m = {e["file"]: _MARKS.get(e["file"]) for e in items}; n = lambda f: sum(1 for e in items if f(e))
    counts = {"all": len(items), "image": n(lambda e: e["kind"] == "image"), "video": n(lambda e: e["kind"] == "video"),
              "good": n(lambda e: m[e["file"]]["mark"] == "good"), "bad": n(lambda e: m[e["file"]]["mark"] == "bad"), "look": n(lambda e: marks.look(m[e["file"]]))}
    return counts, [e for e in items if not mark or (marks.look(m[e["file"]]) if mark == "look" else m[e["file"]]["mark"] == mark)]

def _lib_shapes(page):
    """w, h (and s, a clip's seconds) of each item, its mark and what the quick check found."""
    sz = _SIZES.of(OUT_DIR, [e["file"] for e in page])
    return [{**e, **sz[e["file"]], **{k: v for k, v in _MARKS.get(e["file"]).items() if v is not None}} for e in page]   # faults []: checked, nothing found

@app.get("/api/library")
def library(request: Request, limit: int = 300, offset: int = 0, kind: str = "", mark: str = "", files: str = ""):   # files: only these, "a.png|b.mp4"
    un = stacks.unlocked(request); more = {}; full = "_MARKS" in globals()   # (older test stubs exec library without the marks)
    if full: more["lib"] = _lib_rev()   # read before the list: a change in between is asked for once more, not missed
    items = [e for e in _lib_items() if not stacks.is_hidden(e["file"], un)]
    if full: more["counts"], items = _lib_marked(items, mark)
    items = [e for e in items if (not kind or e["kind"] == kind) and (not files or e["file"] in files.split("|"))]
    page = items[offset:offset + limit]
    if full: page = _lib_shapes(page)
    if privacy.hiding(request): page = [filmrun.redact_lib(e) for e in page]   # after the stack hiding above; the unlock never reopens a stack
    return {"total": len(items), "items": page, **more}

class MarkReq(BaseModel):
    files: list = []; mark: str|None = None
@app.post("/api/marks")
def marks_set(r: MarkReq, request: Request):
    """Good, bad, or neither (mark: null) on library files. One that is gone does not stop the others: it is counted, never named,
    and a hidden file gets the same answer as a missing one."""
    files, gone = [], 0
    for f in r.files:
        try: files += _visible_files([f], request)
        except _FileErr: gone += 1
    if not files: return JSONResponse({"ok": False, "error": ("It is" if gone == 1 else "They are") + " not on the server any more." if gone else "no files given"}, status_code=404 if gone else 400)
    try: _MARKS.set(files, r.mark)
    except ValueError as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    return {"ok": True, "files": files, "mark": r.mark, **({"gone": gone} if gone else {})}

@app.get("/api/thumb/{fn}")
def thumb(fn: str, request: Request, big: int = 0):   # big=1: up to 1280 px, for the viewfinder
    fn = os.path.basename(fn); src = os.path.join(OUT_DIR, fn); dst = os.path.join(_THUMBS, fn + (".big.jpg" if big else ".jpg"))
    if not os.path.isfile(src) or stacks.is_hidden(fn, stacks.unlocked(request)): return JSONResponse({"error": "no such file"}, status_code=404)
    if not os.path.isfile(dst) or os.path.getmtime(dst) < os.path.getmtime(src):
        os.makedirs(_THUMBS, exist_ok=True)
        if fn.lower().endswith(".mp4"):
            import imageio_ffmpeg
            make = lambda: libmeta.first_frame(src, dst, imageio_ffmpeg.get_ffmpeg_exe())
        else: make = lambda: libmeta.shrink(src, dst, 1280 if big else 320, 86 if big else 80)
        end = time.time() + 4
        while not make():   # a new render shows up here while its file is still being written: it is whole a moment later
            if time.time() > end or time.time() - os.path.getmtime(src) > 10: return JSONResponse({"error": "that file can't be read"}, status_code=404)
            time.sleep(.2)
    return FileResponse(dst, headers={"Cache-Control": "max-age=86400"})

class UploadReq(BaseModel):
    b64: str; name: str = ""
@app.post("/api/upload")
def upload(r: UploadReq, request: Request = None):
    bad = _refs_refused(request, r.b64)
    if bad: return bad
    try:
        im = Image.open(io.BytesIO(_ref_bytes(r.b64))); im = ImageOps.exif_transpose(im).convert("RGB")
        fn = f"up_{int(time.time()*1000)}_{os.urandom(2).hex()}.png"; im.save(os.path.join(OUT_DIR, fn))
        _lib_add(file=fn, kind="image", prompt="(uploaded) " + (r.name or ""), model=None, seed=None)
        return {"ok": True, "file": fn}
    except Exception as e: return _err(e)

class LibRefReq(BaseModel):
    file: str|None = None
    files: list = []
@app.post("/api/library/prompt_ref")
def library_prompt_ref(r: LibRefReq, request: Request):
    """A library item's stored prompt as a reference (hidden prompts: Library "Send to Image / Film" hands the page a ref,
    never the text). Same visibility rule as /api/library: a stack-hidden file is 'no such item'. {file} -> {prompt_ref};
    {files} -> {prompt_refs: {file: ref}} for the items that have a prompt."""
    un = stacks.unlocked(request)
    want = [os.path.basename(str(f)) for f in ([r.file] if r.file else []) + list(r.files or [])[:200] if f]
    idx = {e["file"]: e for e in _lib_items()}
    texts = {}
    for fn in want:
        e = idx.get(fn)
        if e and not stacks.is_hidden(fn, un) and str(e.get("prompt") or "").strip(): texts[fn] = str(e["prompt"])
    m = dict(zip(texts, promptrefs.put_many(list(texts.values())))) if texts else {}
    if r.file and not r.files:
        rid = m.get(os.path.basename(str(r.file)))
        return {"ok": True, "prompt_ref": rid} if rid else {"ok": False, "error": "no prompt for that item"}
    return {"ok": True, "prompt_refs": m}

class ComposeReq(BaseModel):
    parts: list = []      # plain strings and {"ref": id}
    sep: str = ""
@app.post("/api/prompt_ref/compose")
def prompt_ref_compose(r: ComposeReq):
    """One reference from page parts (promptrefs.compose): the page puts its own words around a held text (Auto-prefix,
    Remix's instruction, Prompt Lab's style) without ever seeing it."""
    try: t = promptrefs.compose(r.parts, r.sep)
    except KeyError as e: return JSONResponse({"ok": False, "error": promptrefs.why(e)}, status_code=410)
    except ValueError as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    if not t.strip(): return JSONResponse({"ok": False, "error": NO_PROMPT}, status_code=422)
    return {"ok": True, "prompt_ref": promptrefs.put(t)}

class RefReadReq(BaseModel):
    refs: list = []
@app.post("/api/promptrefs/read")
def promptrefs_read(r: RefReadReq, request: Request):
    """The text behind held references, for a page that may show prompts (Troubleshooting unlocked, or the switch off): the
    film editor fills written beats' Scene / Motion, Cast Lock shows its look descriptions. Locked: 403. Unknown or expired
    references are left out of texts."""
    if privacy.hiding(request): return JSONResponse({"ok": False, "error": "unlock Troubleshooting to read prompts"}, status_code=403)
    out = {}
    for x in [x for x in (r.refs or []) if isinstance(x, str)][:500]:
        t = promptrefs.get(x)
        if t is not None: out[x] = t
    return {"ok": True, "texts": out}

class LibDelReq(BaseModel):
    file: str
@app.post("/api/library/delete")
def library_delete(r: LibDelReq, request: Request):
    fn = os.path.basename(r.file)
    if (not fn.lower().endswith(_JOIN_IMG + _JOIN_VID) or fn.startswith(".") or not os.path.isfile(os.path.join(OUT_DIR, fn))
            or stacks.is_hidden(fn, stacks.unlocked(request))):
        return {"ok": False, "error": "no such file"}
    locked = stacks.STORE.locked_stack(fn)
    if locked: return {"ok": False, "error": f"in locked stack '{locked['name']}'"}
    _trash_file(fn)
    return {"ok": True, "moved_to": "out/trash"}

def _trash_file(fn):
    """Move a library file to out/trash, mark it deleted, and drop it from every stack."""
    src = os.path.join(OUT_DIR, fn)
    if os.path.isfile(src): os.makedirs(_TRASH, exist_ok=True); os.replace(src, os.path.join(_TRASH, fn))
    _lib_add(file=fn, deleted=True)
    stacks.STORE.forget(fn); _MARKS.forget(fn)

@app.post("/api/stacks/{sid}/drop")
def stack_drop(sid: str, request: Request):
    st = stacks.STORE.get(sid)
    if st is None or (st["pin"] and sid not in stacks.unlocked(request)):
        return JSONResponse({"ok": False, "error": "no such stack"}, status_code=404)
    try: files = stacks.STORE.drop(sid)
    except PermissionError as e: return {"ok": False, "error": str(e)}
    for fn in files: _trash_file(fn)
    return {"ok": True, "trashed": files}

# ---- film: stitch the beats' clips into one movie (normalised size/fps; silent clips get a silent track) ----
class StitchReq(BaseModel):
    files: list
    title: str = ""
    job: str|None = None
    trims: list|None = None   # optional per-file "first N seconds" (null / 0 = the whole clip); same order as files
    stack: str|None = None    # the movie also goes into this stack
def _probe(path):
    import subprocess as sp
    d = json.loads(sp.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path], capture_output=True, text=True).stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    return dict(w=int(v.get("width", 0)), h=int(v.get("height", 0)), dur=float((d.get("format") or {}).get("duration", 0) or 0),
                audio=any(s.get("codec_type") == "audio" for s in d.get("streams", [])))
@app.post("/api/film/stitch")
@_tracked("movie")
def film_stitch(r: StitchReq, request: Request = None):
    import subprocess as sp
    jid = r.job
    def phase(p):   # a render holding the GPU owns _prog (and its cancel); then the stitch reports on its own job record
        if _gpu.locked():
            with _JOBS_LOCK:
                if jid in _JOBS: _JOBS[jid]["phase"] = p
        else: _prog.update(job=jid, phase=p, t=time.time())
    try:
        if jid and _is_cancelled(jid): raise _Cancelled("cancelled by you before it started")
        if not _gpu.locked(): _prog.update(job=jid, phase="loading", step=0, total=1, preview=None, t=time.time())
        phase("stitching the movie")
        if r.stack and not stacks._stack_or_404(r.stack, request): raise ValueError("no such stack")
        tr = list(r.trims or []) + [None] * len(r.files)
        keep = [(f, tr[i]) for i, f in enumerate(r.files) if f]
        paths = [os.path.join(OUT_DIR, n) for n in _visible_files([f for f, _ in keep], request, _JOIN_VID, "only clips can be stitched")]
        trims = [_trim_s(t) for _, t in keep]
        if len(paths) < 1: raise ValueError("no clips to stitch")
        info = [_probe(p) for p in paths]
        for inf, t in zip(info, trims):   # a trimmed input counts as its trimmed length (silent-audio length, total seconds)
            if t: inf["dur"] = min(inf["dur"], t) if inf["dur"] else t
        W, H = (info[0]["w"] // 2) * 2 or 1024, (info[0]["h"] // 2) * 2 or 576
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
        for p, t in zip(paths, trims): cmd += (["-t", f"{t:.3f}"] if t else []) + ["-i", p]
        n = len(paths); fil = []; extra = 0
        for i, inf in enumerate(info):
            fil.append(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p,setsar=1[v{i}]")
            if inf["audio"]: fil.append(f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo[a{i}]")
            else:
                cmd += ["-f", "lavfi", "-t", f"{max(inf['dur'], 0.1):.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
                fil.append(f"[{n + extra}:a]anull[a{i}]"); extra += 1
        fil.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]")
        name = f"vid_movie_{int(time.time())}_{os.urandom(2).hex()}.mp4"
        cmd += ["-filter_complex", ";".join(fil), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", os.path.join(OUT_DIR, name)]
        p = sp.run(cmd, capture_output=True, text=True, timeout=1800)
        if p.returncode != 0: raise RuntimeError("ffmpeg: " + (p.stderr or "")[-500:])
        _strip_mp4(name, jid)
        phase("done")
        sn = _to_stack(r.stack, name, request)
        return {"ok": True, "video": "/out/" + name, "file": name, "clips": n, "seconds": round(sum(i["dur"] for i in info), 1), "size": f"{W}x{H}",
                **({"stack_note": sn} if sn else {})}
    except Exception as e:
        if not _gpu.locked(): return _err(e)
        phase("error"); return _err(e, prog=False)

# ---- library: Join. Clips are stitched by film_stitch (one implementation); pictures go side by side on one white sheet ----
_JOIN_VID = (".mp4", ".webm", ".mov"); _JOIN_IMG = (".png", ".jpg", ".jpeg", ".webp")
_JOIN_MAX_PICS = 12
def _side_by_side(files):
    """Pictures next to each other on one white picture: common height, 16 px gaps. -> (its file name, "WxH")"""
    ims = []
    for n in files:
        im = ImageOps.exif_transpose(Image.open(os.path.join(OUT_DIR, n)))
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA"); bg = Image.new("RGB", im.size, (255, 255, 255)); bg.paste(im, mask=im.split()[3]); im = bg
        ims.append(im.convert("RGB"))
    h = min(i.height for i in ims); gap = 16
    ims = [i.resize((max(1, round(i.width * h / i.height)), h), Image.LANCZOS) for i in ims]
    sheet = Image.new("RGB", (sum(i.width for i in ims) + gap * (len(ims) + 1), h + gap * 2), (255, 255, 255))
    x = gap
    for i in ims: sheet.paste(i, (x, gap)); x += i.width + gap
    name = f"img_join_{int(time.time())}_{os.urandom(2).hex()}.png"; sheet.save(os.path.join(OUT_DIR, name))
    return name, f"{sheet.width}x{sheet.height}"
def _sheet_of(ids, jid):
    """The pictures of a finished batch on one sheet, filed as the newest item. One missing: no sheet, and the log says so."""
    files = [_job_file(i) for i in ids]
    try:
        if not all(files): raise ValueError("not every picture of the batch finished")
        _lib_add(file=_side_by_side(files)[0], prompt="Sheet: " + ", ".join(files), model=None, seed=None, job=jid, source="sheet")
    except Exception as e: _event(f"no combined sheet: {e}", "warn", jid)
class LibJoinReq(BaseModel):
    files: list
@app.post("/api/lib/join")
def lib_join(r: LibJoinReq, request: Request):
    try:
        names = [os.path.basename(str(f).split("?")[0]) for f in r.files if f]
        if len(names) < 2: return {"ok": False, "error": "pick at least 2 items to join"}
        try: names = _visible_files(names, request, _JOIN_VID + _JOIN_IMG, "only pictures or videos can be joined")
        except _FileErr as e: return {"ok": False, "error": str(e)}
        vids = [n for n in names if n.lower().endswith(_JOIN_VID)]; imgs = [n for n in names if n.lower().endswith(_JOIN_IMG)]
        if vids and imgs: return {"ok": False, "error": "join pictures or videos, not both"}
        if len(vids) != len(names) and len(imgs) != len(names): return {"ok": False, "error": "only pictures or videos can be joined"}
        label = "Joined: " + ", ".join(names)
        if vids:
            res = film_stitch(StitchReq(files=names), request=request)   # the existing stitch (it also lists the movie in the library)
            if isinstance(res, dict) and res.get("ok") and res.get("file"):
                _lib_add(file=res["file"], prompt=label[:400], source="join")
            return res
        if len(imgs) > _JOIN_MAX_PICS: return {"ok": False, "error": f"join at most {_JOIN_MAX_PICS} pictures at a time"}
        name, size = _side_by_side(imgs)
        _lib_add(file=name, prompt=label[:400], model=None, seed=None, source="join")
        return {"ok": True, "file": name, "image": "/out/" + name, "count": len(imgs), "size": size}
    except Exception as e: return _err(e, prog=False)   # no GPU here: never touch a running render's progress

# ---- library: Auto order for a film. The writer sees every item's prompt plus a frame / picture, and proposes an order ----
class LibOrderItem(BaseModel):
    file: str|None = None     # a library picture or clip
    note: str|None = None     # a prompt note (text only)
    prompt: str = ""
class LibOrderReq(BaseModel):
    items: list[LibOrderItem]
_ORDER_MAX = 24
def _clip_frame_url(path):
    """One frame of a clip (about 1 s in) as a small JPEG data URL, for the writer to look at; None when ffmpeg can't."""
    import subprocess as sp, tempfile
    d = _probe(path)["dur"]; t = 1.0 if d > 1.5 else max(d / 2, 0.0)
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "f.jpg")
        sp.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1",
                "-vf", "scale='min(448,iw)':-2", "-q:v", "4", out], capture_output=True, timeout=60)
        if not os.path.isfile(out): return None
        with open(out, "rb") as f: return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()
@app.post("/api/lib/order")
@_tracked("order")
def lib_order(r: LibOrderReq, request: Request):
    try:
        n = len(r.items)
        if n < 2: return {"ok": False, "error": "need at least 2 items to put in order"}
        if n > _ORDER_MAX: return {"ok": False, "error": f"order at most {_ORDER_MAX} items at a time"}
        files = [os.path.basename(str(it.file).split("?")[0]) if it.file else None for it in r.items]
        try: _visible_files([f for f in files if f], request, _JOIN_VID + _JOIN_IMG, "only pictures, clips and notes can be ordered")
        except _FileErr as e: return {"ok": False, "error": str(e)}
        if any(not it.file and not (it.note or it.prompt or "").strip() for it in r.items):
            return {"ok": False, "error": "every item needs a file or a note"}
        lines, imgs = [], []
        for i, (it, f) in enumerate(zip(r.items, files)):
            txt = re.sub(r"\s+", " ", (it.note if not f and it.note else it.prompt) or "").strip()[:400]
            kind = "prompt note (text only)" if not f else "clip" if f.lower().endswith(_JOIN_VID) else "picture"
            lines.append(f"Item {i + 1} [{kind}]: {txt or '(no prompt)'}")
            try:
                if f and kind == "picture": imgs.append((f"Item {i + 1} ({kind})", "/out/" + f))
                elif f:
                    u = _clip_frame_url(os.path.join(OUT_DIR, f))
                    if u: imgs.append((f"Item {i + 1} (a frame from the clip)", u))
            except Exception as ex: print("[order] no picture for", f, ex)
        sys = _wp.system("order", tail=   # editable prompt (Writer prompts) + locked floor + reply contract
               f'Reply with ONLY a JSON object {{"items": [{{"prompt": "<the number of the original item placed at this step>", '
               f'"changed": "<one short sentence on why it goes here>"}}, ...]}} with exactly {n} entries, one per step in the NEW order, '
               "every item number used exactly once, no markdown, no commentary.")
        ident = list(range(n)); fallback = lambda why: {"ok": True, "fallback": True, "order": ident, "why": [""] * n, "note": why}
        try:
            items, saw = _writer_items(sys, "\n".join(lines), 0.4, n, images=imgs or None)
            order = [int(re.search(r"\d+", x["prompt"]).group()) - 1 for x in items]
        except Exception as ex:
            print("[order] writer failed:", type(ex).__name__, ex)
            return fallback(f"the writer could not order these ({type(ex).__name__}); your order is kept")
        if sorted(order) != ident: return fallback("the writer's order was not valid; your order is kept")
        why = [x["changed"] for x in items]
        if privacy.hiding(request): why = [""] * len(why)   # the writer's reasons can quote the items' prompts
        return {"ok": True, "fallback": False, "order": order, "why": why, "vision": saw}
    except Exception as e: return _err(e)

# ---- library: the making actions (Describe, Fable, Recursify, Fester, Meld, Frankenstein, Stir) ----
# Every render goes through the normal /api/image handler (GPU lock, live progress, cancel, Running page, library),
# one tracked image job per picture, inside the action's own tracked job. Cancelling the action stops the batch.
import math as _math, random as _random, itertools as _itertools
_LIB_SEQ = _itertools.count(1)
LIB_MODEL = "qwen-mzqv-v41"; LIB_CAM_MODEL = "qwen-mzqv-v41-cam"   # "<qma>" in the prompt picks the camera variant
LIB_PARTS = ("face", "hair", "chest", "arms", "groin", "legs", "skin", "setting")
_LIB_REFS_MAX = 4
_LIB_NOTE_REFS = "used the first 4 pictures"
class _LibErr(Exception): pass
class _LibPartial(Exception):
    """A render failed part-way: carries the files that did finish, so they are kept (and stacked) instead of lost."""
    def __init__(self, msg, files): super().__init__(msg); self.files = list(files)

def _lib_check(files, request, clips=False):
    """Client file names -> basenames that are real, visible pictures (and clips when allowed). Same rules as Join/Order."""
    try: return _visible_files(files, request, _JOIN_IMG + (_JOIN_VID if clips else ()),
                               ("only pictures and clips" if clips else "only pictures") + " can be used here")
    except _FileErr as e: raise _LibErr(str(e)) from None

def _lib_refs(names):
    """At most 4 reference pictures, and the note to show when more were given."""
    return names[:_LIB_REFS_MAX], (_LIB_NOTE_REFS if len(names) > _LIB_REFS_MAX else None)

def _lib_size(ref):
    """About 1 MP in the first reference's shape, multiples of 32 (the remix rule: max(1024^2, min(w*h, 1536^2)))."""
    try:
        with Image.open(os.path.join(OUT_DIR, os.path.basename(ref))) as im: w, h = ImageOps.exif_transpose(im).size
    except Exception: w, h = 1024, 1024
    ar = w / h; sz = max(1024 * 1024, min(w * h, 1536 * 1536))
    r32 = lambda v: max(64, int(round(v / 32)) * 32)
    return r32(_math.sqrt(sz * ar)), r32(_math.sqrt(sz / ar))

def _lib_render(refs: list, prompt: str, n: int, seed, job, fast=False, request=None, stack=None) -> list:
    """n edit renders of `prompt` with `refs` (library file names) as reference pictures. Returns the new files
    (already in library.jsonl through the image handler). Stops early, without an error, when `job` is cancelled.
    When `stack` is a hidden stack, each picture goes into it as soon as it is saved (never seen in the open library)."""
    st = stacks._stack_or_404(stack, request) if stack else None
    hid = stack if st and st["pin"] else None
    mid = LIB_CAM_MODEL if "<qma>" in (prompt or "") else LIB_MODEL
    spec = MODEL_BY_ID[mid]; refs = list(refs)[:_LIB_REFS_MAX]
    w, h = _lib_size(refs[0]); steps = 12 if fast else 30
    base = seed if seed is not None else _random.randrange(2**31)
    out = []
    for i in range(max(1, int(n))):
        if job and job in _CANCEL: break
        sub = f"{job}.{next(_LIB_SEQ)}" if job else None   # the live poller follows "<job>." sub-jobs
        if sub: _LIB_PARENT[sub] = job
        try:
            res = image(ImgReq(repo_id=spec["repo_id"], model_id=mid, prompt=prompt, negative_prompt="", width=w, height=h,
                               steps=steps, guidance=3.0, seed=(base + i) % 2**31, reference_images=["/out/" + f for f in refs],
                               ref_mode="edit", job=sub, stack=hid), request=request)
        except Exception as e:
            if job and job in _CANCEL: break
            raise _LibPartial(f"{type(e).__name__}: {e}", out) from e
        finally:
            if sub: _LIB_PARENT.pop(sub, None)
        body = res if isinstance(res, dict) else json.loads(res.body)
        if not body.get("ok"):
            if job and job in _CANCEL: break
            raise _LibPartial(body.get("error") or "the render failed", out)
        out.append(body["file"])
    return out

def _lib_stack_add(sid, files, request):
    """Results go into the stack the action came from. Returns a note for the response, or None."""
    if not sid or not files: return None
    st = stacks._stack_or_404(sid, request) or (stacks.STORE.get(sid) if (getattr(request, "scope", None) or {}).get("omt_into") == sid else None)
    if not st: return "that stack is not available, so the results were not added to it"
    if st["type"] == "cast":   # the cast holds 4: add what fits, skip the rest
        vis = stacks.visible_items(st, stacks.unlocked(request))   # same filter as /api/stacks: never count by hidden names
        room = max(0, min(stacks.CAST_MAX - len(vis), stacks.CAST_MAX - len(st["items"])))
        fit = [f for f in files if f not in st["items"]][:room]
        if fit:
            try: stacks.STORE.add(sid, fit)
            except (KeyError, ValueError) as e: return f"not added to the stack: {e}"
        left = len([f for f in files if f not in st["items"]]) - len(fit)
        return f"the cast holds {stacks.CAST_MAX}, so {left} result{'s' if left != 1 else ''} were not added to it" if left else None
    try: stacks.STORE.add(sid, files); return None
    except (KeyError, ValueError) as e: return f"not added to the stack: {e}"

def _lib_done(r, request, files, **extra):
    """The response for a render action: partial results on cancel, plus the stack and reference notes."""
    if request is not None and privacy.hiding(request): extra.pop("instruction", None)   # the model-fed instruction stays here
    out = {"ok": True, "files": files, **{k: v for k, v in extra.items() if v is not None}}
    sn = _lib_stack_add(getattr(r, "stack", None), files, request)
    if sn: out["stack_note"] = sn
    if r.job and r.job in _CANCEL:
        out.update(ok=False, cancelled=True, error="cancelled by you" + (f" after {len(files)} of the pictures" if files else ""))
    return out

def _lib_fail(e, r=None, request=None):
    if isinstance(e, _LibErr): return {"ok": False, "error": str(e)}
    if isinstance(e, _LibPartial):   # keep what finished: same done path, so the stack-add still runs
        traceback.print_exception(e)
        if r is None or not e.files: return {"ok": False, "error": str(e)}
        try: out = _lib_done(r, request, e.files)
        except Exception as e2:   # the stack-add or the log failed: still hand back what finished
            traceback.print_exception(e2)
            return {"ok": False, "error": f"{e} (after {len(e.files)} finished; not added to the stack: {type(e2).__name__}: {e2})", "files": list(e.files)}
        if not out.get("cancelled"): out.update(ok=False, error=f"{e} (after {len(e.files)} finished)")
        return out
    if isinstance(e, urllib.error.URLError): return {"ok": False, "error": "the writer (chat machine) is asleep or unreachable"}
    traceback.print_exc()
    return {"ok": False, "error": f"{type(e).__name__}: {e}"}

def _lib_n(r, dflt, lo=1, hi=6):
    return 1 if getattr(r, "fast", False) else max(lo, min(hi, int(r.n if r.n is not None else dflt)))

def _lib_vision(names):
    """[(label, image)] for the writer: pictures as /out/ refs, clips as one frame."""
    imgs = []
    for i, f in enumerate(names):
        try:
            if f.lower().endswith(_JOIN_VID):
                u = _clip_frame_url(os.path.join(OUT_DIR, f))
                if u: imgs.append((f"Item {i + 1} (a frame from a clip)", u))
            else: imgs.append((f"Picture {i + 1}", "/out/" + f))
        except Exception as ex: print("[lib] no picture for", f, ex)
    return imgs

def _lib_prompt(p):
    p = re.sub(r"\s+", " ", str(p or "")).strip()
    return p if p.lower().startswith("mzqv") else "mzqv, " + p

def _lib_frank_text(assign):
    """assign: {part: picture number}. The Frankenstein instruction, built exactly from the picks."""
    bits = [f"{p} from picture {assign[p]}" for p in LIB_PARTS if p in assign]
    return "mzqv, one man built from the reference pictures: " + "; ".join(bits) + ". Seamless, one consistent body and lighting."

class LibMakeReq(BaseModel):
    files: list = []
    file: str|None = None
    n: int|None = None
    seed: int|None = None
    stack: str|None = None
    job: str|None = None
    fast: bool = False
    prompt_ref: str|None = None        # hidden prompts: a written prompt / instruction held on the server, resolved in _tracked
    instruction_ref: str|None = None
    idea_ref: str|None = None          # Fable's idea / Recursify's change box after an AI rewrite (hidden prompts)
    change_ref: str|None = None
    _resolved: set = PrivateAttr(default_factory=set)   # fields _resolve_req filled from a reference (a rewritten box is model-fed text)
class LibDescribeReq(LibMakeReq): pass
class LibFableReq(LibMakeReq):
    idea: str = ""
    out: str = "story"
class LibRecursifyReq(LibMakeReq):
    change: str = ""
class LibFesterReq(LibMakeReq):
    keep: str = ""
    prompt: str = ""
class LibMeldReq(LibMakeReq):
    preview: bool = False
    instruction: str = ""
class LibFrankReq(LibMakeReq):
    parts: dict = {}

_DESC_MAX = 8
@app.post("/api/lib/describe")
@_tracked("describe")
def lib_describe(r: LibDescribeReq, request: Request):
    try:
        names = _lib_check(r.files, request, clips=True)
        if not names: raise _LibErr("pick at least 1 item to describe")
        if len(names) > _DESC_MAX: raise _LibErr(f"describe at most {_DESC_MAX} items at a time")
        k = len(names)
        sys = _wp.system("describe", k=k, s="s" if k > 1 else "", tail=   # editable prompt + locked floor + reply contract
               ("Then write one more prompt that combines all of them into a single picture of one scene. " if k > 1 else "") +
               f'Reply with ONLY a JSON object {{"items": [{{"prompt": "...", "changed": "picture 1"}}, ...]}} with exactly {k + (1 if k > 1 else 0)} entries'
               + (', the last one with "changed": "combined"' if k > 1 else "") + ", no markdown, no commentary.")
        items, saw = _writer_items(sys, f"Describe these {k} items.", 0.5, k + 1, images=_lib_vision(names))
        each = [_lib_prompt(x["prompt"]) for x in items[:k]]
        if len(each) < k: raise _LibErr("the writer described fewer items than it was given; try again")
        comb = next((x["prompt"] for x in items[k:] if x["prompt"]), None) if k > 1 else each[0]
        comb = _lib_prompt(comb or " ".join(each))
        if privacy.hiding(request):   # hidden prompts: the written prompts stay here; "Send to Image/Remix" sends the refs
            ids = promptrefs.put_many(each + [comb])
            return {"ok": True, "prompt_refs": ids[:-1], "combined_ref": ids[-1], "count": k, "vision": saw}
        return {"ok": True, "each": each, "combined": comb, "vision": saw}
    except Exception as e: return _lib_fail(e)

_FABLE_OUT = ("story", "beats", "pictures", "all")
def _fable_story(r, names):
    sys = _wp.system("fable.story", tail='Reply with ONLY a JSON object {"items": [{"prompt": "<the story>"}]}, no markdown.')
    u = "Write the story." + (f" The idea to follow: {r.idea.strip()}" if (r.idea or "").strip() else "")
    items, _ = _writer_items(sys, u, 0.9, 1, images=_lib_vision(names))
    return items[0]["prompt"]
def _fable_beats(r, names, story, k):
    sys = _wp.system("fable.beats", tail=   # editable prompt (Writer prompts) + locked floor + reply contract
           _wp.BEAT_LINE + f'Reply with ONLY a JSON object {{"items": [{{"title": "...", "line": "...", "prompt": "...", "camera": "...", "motion": "..."}}, ...]}} with {k} beats, no markdown.')
    items, _ = _writer_items(sys, f"The story:\n{story}", 0.7, k, images=_lib_vision(names), keys=("camera", "motion", "title", "line"))
    return [{"prompt": _lib_prompt(x["prompt"]), "camera": x.get("camera", ""), "motion": x.get("motion", ""), "title": x.get("title", ""),
             "line": x.get("line") or x.get("title") or f"Beat {i + 1}"} for i, x in enumerate(items)]

def _fable_out(out, request):
    """Hidden prompts: the story and the beats' prompt / motion / camera go to the page as references (beats shaped like
    the film writer's: title, line, prompt_ref, motion_ref, camera_ref)."""
    if not privacy.hiding(request): return out
    if "story" in out: out["story_ref"] = promptrefs.put(out.pop("story"))
    if "beats" in out: out["beats"] = promptrefs.hold_beats(out["beats"], True, "prompt", extra=("camera",))
    return out

@_tracked("fable")
def _fable_write(r, request, names):
    try:
        story = _fable_story(r, names)
        out = {"ok": True}
        if r.out in ("story", "all"): out["story"] = story
        if r.out in ("beats", "all"): out["beats"] = _fable_beats(r, names, story, 6)
        return _fable_out(out, request)
    except Exception as e: return _lib_fail(e)

@_tracked("fable-make")
def _fable_make(r, request, names):
    try:
        pics, note = _lib_refs([f for f in names if f.lower().endswith(_JOIN_IMG)])
        if not pics: raise _LibErr("pictures need at least one picture as a reference")
        n = _lib_n(r, 4)
        story = _fable_story(r, names)
        beats = _fable_beats(r, names, story, max(n, 6) if r.out == "all" else n)
        files = []; base = r.seed if r.seed is not None else _random.randrange(2**31)
        for i in range(n):
            if r.job in _CANCEL: break
            try: files += _lib_render(pics, beats[i % len(beats)]["prompt"], 1, base + i, r.job, fast=r.fast, request=request, stack=r.stack)
            except _LibPartial as e: e.files = files + e.files; raise
        extra = {"note": note}
        if r.out == "all": extra.update(_fable_out(dict(story=story, beats=beats), request))
        return _lib_done(r, request, files, **extra)
    except Exception as e: return _lib_fail(e, r, request)

@app.post("/api/lib/fable")
def lib_fable(r: LibFableReq, request: Request):
    try:
        if r.out not in _FABLE_OUT: raise _LibErr("out must be one of " + ", ".join(_FABLE_OUT))
        names = _lib_check(r.files, request, clips=True)
        if not names: raise _LibErr("pick at least 1 item for a fable")
        if len(names) > _DESC_MAX: raise _LibErr(f"use at most {_DESC_MAX} items for a fable")
    except Exception as e: return _lib_fail(e)
    if r.out in ("story", "beats"): return _fable_write(r=r, request=request, names=names)
    return _fable_make(r=r, request=request, names=names)

def _lib_one(r, request):
    names = _lib_check([r.file] if r.file else r.files[:1], request)
    if len(names) != 1: raise _LibErr("pick exactly 1 picture")
    return names[0]

@app.post("/api/lib/recursify")
@_tracked("recursify")
def lib_recursify(r: LibRecursifyReq, request: Request):
    try:
        f = _lib_one(r, request); n = _lib_n(r, 4)
        ch = re.sub(r"\s+", " ", r.change or "").strip().rstrip(".")
        if ch: changes = [ch] * n
        else:
            sys = ("You plan small variations of a photo of one man. Look at the picture and propose "
                   f"{n} different small changes, each ONE thing only: pose, light, framing, expression or setting. Use a different kind of "
                   "change for each. Each change is a short phrase (under 15 words) that an image editor can follow. "
                   + _wp.floor() + f'Reply with ONLY a JSON object {{"items": [{{"prompt": "<the change>"}}, ...]}} with {n} entries, no markdown.')
            changes = [x["prompt"].strip().rstrip(".") for x in _writer_items(sys, "Propose the changes.", 0.9, n, images=_lib_vision([f]))[0]]
            if not changes: raise _LibErr("the writer did not propose any changes")
            changes = (changes * n)[:n]
        files, done = [], []; base = r.seed if r.seed is not None else _random.randrange(2**31)
        for i, c in enumerate(changes):
            if r.job in _CANCEL: break
            try: got = _lib_render([f], f"mzqv, same man, same face, same body and proportions, same skin. Change only: {c}.", 1, base + i, r.job, fast=r.fast, request=request, stack=r.stack)
            except _LibPartial as e: e.files = files + e.files; raise
            files += got; done += [c] * len(got)
        if (not ch or "change" in getattr(r, "_resolved", ())) and privacy.hiding(request):
            done = [""] * len(done)   # the writer's changes (or a rewritten change box) are model-fed text: counts only
        return _lib_done(r, request, files, changes=done)
    except Exception as e: return _lib_fail(e, r, request)

@app.post("/api/lib/fester")
@_tracked("fester")
def lib_fester(r: LibFesterReq, request: Request):
    try:
        f = _lib_one(r, request)
        if r.keep not in LIB_PARTS: raise _LibErr("keep must be one of " + ", ".join(LIB_PARTS))
        p = re.sub(r"\s+", " ", r.prompt or "").strip().rstrip(".")
        if not p: raise _LibErr("say what everything else should become")
        ins = f"mzqv, keep the {r.keep} exactly as in the picture. Everything else: {p}."
        return _lib_done(r, request, _lib_render([f], ins, _lib_n(r, 3, 2, 4), r.seed, r.job, fast=r.fast, request=request, stack=r.stack), instruction=ins)
    except Exception as e: return _lib_fail(e, r, request)

def _lib_many(r, request):
    names = _lib_check(r.files, request)
    if len(names) < 2: raise _LibErr("pick at least 2 pictures")
    return _lib_refs(names)

def _meld_instruction(refs):
    sys = _wp.system("meld", tail='Reply with ONLY a JSON object {"items": [{"prompt": "<the instruction>"}]}, no markdown.')
    items, _ = _writer_items(sys, f"Combine these {len(refs)} pictures.", 0.7, 1, images=_lib_vision(refs))
    return "mzqv, " + re.sub(r"^\s*mzqv[,:]?\s*", "", items[0]["prompt"].strip(), flags=re.I)

@_tracked("meld-write")
def _meld_preview(r, request, refs, note):
    try:   # hidden prompts: the instruction stays here (no edit step); the page renders from instruction_ref
        ins = _meld_instruction(refs)
        return {"ok": True, **({"instruction_ref": promptrefs.put(ins)} if privacy.hiding(request) else {"instruction": ins}), **({"note": note} if note else {})}
    except Exception as e: return _lib_fail(e)

@_tracked("meld")
def _meld_render(r, request, refs, note):
    try:
        ins = _lib_prompt(r.instruction) if (r.instruction or "").strip() else _meld_instruction(refs)
        return _lib_done(r, request, _lib_render(refs, ins, _lib_n(r, 3, 2, 4), r.seed, r.job, fast=r.fast, request=request, stack=r.stack), instruction=ins, note=note)
    except Exception as e: return _lib_fail(e, r, request)

@app.post("/api/lib/meld")
def lib_meld(r: LibMeldReq, request: Request):
    try: refs, note = _lib_many(r, request)
    except Exception as e: return _lib_fail(e)
    if r.preview: return _meld_preview(r=r, request=request, refs=refs, note=note)
    return _meld_render(r=r, request=request, refs=refs, note=note)

@app.post("/api/lib/frank")
@_tracked("frank")
def lib_frank(r: LibFrankReq, request: Request):
    try:
        refs, note = _lib_many(r, request)
        assign = {}
        for p, k in (r.parts or {}).items():
            if p not in LIB_PARTS: raise _LibErr(f"unknown part: {p}")
            try: k = int(k)
            except Exception: raise _LibErr(f"{p}: pick a picture number")
            if not 1 <= k <= len(refs): raise _LibErr(f"{p}: picture {k} is not one of the {len(refs)} pictures")
            assign[p] = k
        if not assign: raise _LibErr("pick at least one part")
        ins = _lib_frank_text(assign)
        return _lib_done(r, request, _lib_render(refs, ins, _lib_n(r, 3, 2, 4), r.seed, r.job, fast=r.fast, request=request, stack=r.stack), instruction=ins, note=note)
    except Exception as e: return _lib_fail(e, r, request)

@app.post("/api/lib/stir")
@_tracked("stir")
def lib_stir(r: LibMakeReq, request: Request):
    try:
        refs, note = _lib_many(r, request)
        rng = _random.Random(r.seed if r.seed is not None else _random.randrange(2**31))
        n = _lib_n(r, 6, 1, 12); files, assigns = [], []
        plan = [({p: rng.randint(1, len(refs)) for p in LIB_PARTS}, rng.randrange(2**31)) for _ in range(n)]
        for a, sd in plan:
            if r.job in _CANCEL: break
            try: got = _lib_render(refs, _lib_frank_text(a), 1, sd, r.job, fast=r.fast, request=request, stack=r.stack)
            except _LibPartial as e: e.files = files + e.files; raise
            files += got; assigns += [a] * len(got)
        return _lib_done(r, request, files, assignments=assigns, note=note)
    except Exception as e: return _lib_fail(e, r, request)

@app.post("/api/jobs/{jid}/cancel")
def job_cancel(jid: str):
    j = _JOBS.get(jid)
    if not j or j.get("status") != "running": return {"ok": False, "error": "that job is not running"}
    if j["kind"] in _LLM_KINDS: return {"ok": False, "error": "writer calls finish on their own in seconds"}
    _CANCEL.add(jid); _event("cancel requested", "warn", jid)
    cur = _prog.get("job")
    if cur and cur != jid and _LIB_PARENT.get(cur) == jid and _JOBS.get(cur, {}).get("status") == "running":
        _CANCEL.add(cur)   # the parent's current step (a film run's render): interrupt it below like any job
    else: cur = jid
    if _prog.get("job") == cur:
        try: comfy_h3._open("/interrupt", data=b"{}", headers={"Content-Type": "application/json"}, method="POST", timeout=5).read()
        except Exception: pass
        p = _PROCS.pop(cur, None)
        if p:
            try: p.kill()
            except Exception: pass
    return {"ok": True}

# ---- auto-hibernate: after N idle minutes (no jobs), hibernate this VM through the Hyperstack API ----
# Needs the API key in /mnt/models/.hyperstack_api_key (on the volume, so it follows the volumes to any VM).
_HIB_FILE = os.path.join(OUT_DIR, "autohib.json"); _HIB_KEY = "/mnt/models/.hyperstack_api_key"
_HIB_API = "https://infrahub-api.nexgencloud.com/v1"
_HIB = {"enabled": False, "minutes": 30, "keep_until": 0.0, "last": None}
try: _HIB.update(json.load(open(_HIB_FILE)))
except Exception: pass
def _hib_save():
    try: json.dump({k: _HIB[k] for k in ("enabled", "minutes", "keep_until")}, open(_HIB_FILE, "w"))
    except Exception: pass
def _hib_call(path):
    key = open(_HIB_KEY).read().strip()
    req = urllib.request.Request(_HIB_API + path, headers={"api_key": key, "accept": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))
def _hib_state():
    import socket
    idle = time.time() - _LAST_ACT[0]; busy = any(j.get("status") == "running" for j in _JOBS.values()) or _gpu.locked()
    left = None
    if _HIB["enabled"] and not busy:
        left = max(0, max(_HIB["minutes"] * 60 - idle, _HIB["keep_until"] - time.time()))
    return {"enabled": _HIB["enabled"], "minutes": _HIB["minutes"], "idle_s": round(idle), "busy": busy, "has_key": os.path.isfile(_HIB_KEY),
            "keep_until": _HIB["keep_until"], "sleeps_in_s": None if left is None else round(left), "host": socket.gethostname(), "last": _HIB["last"]}
def _hib_training():
    import subprocess as sp
    return sp.run(["pgrep", "-f", "run.py config/"], capture_output=True).returncode == 0
def _hib_loop():
    import socket
    while True:
        time.sleep(60)
        try:
            st = _hib_state()
            if not (st["enabled"] and st["has_key"]) or st["busy"] or st["sleeps_in_s"] is None or st["sleeps_in_s"] > 0: continue
            g = (_sys() or {}).get("gpu") or {}
            if g.get("util", 0) > 10 or _hib_training(): _LAST_ACT[0] = time.time(); continue   # something outside OMT is using the GPU
            vms = _hib_call("/core/virtual-machines").get("instances", [])
            me = next((v for v in vms if v.get("name") == socket.gethostname()), None)
            if not me: _event("auto-hibernate: could not find this VM in Hyperstack (name " + socket.gethostname() + ")", "error"); continue
            _event(f"auto-hibernate: idle for {st['idle_s'] // 60} min, hibernating VM '{me['name']}' now", "warn")
            _HIB["last"] = time.time(); _hib_call(f"/core/virtual-machines/{me['id']}/hibernate"); time.sleep(600)
        except Exception as e:
            _event(f"auto-hibernate check failed: {type(e).__name__}: {str(e)[:160]}", "error"); time.sleep(240)
threading.Thread(target=_hib_loop, daemon=True).start()

class PingReq(BaseModel):
    on: bool | None = None
    test: bool = False
@app.post("/api/ping")
def ping_set(r: PingReq):
    """The ping to the phone, on or off; test: one line now."""
    if r.on is not None: PING.switch(r.on)
    why = PING.try_it() if r.test else ""
    return {"ok": not why, **({"error": why} if why else {}), **PING.state()}

class HibReq(BaseModel):
    enabled: bool | None = None
    minutes: int | None = None
    keep_minutes: int | None = None
@app.post("/api/autohib")
def autohib(r: HibReq):
    if r.enabled is not None: _HIB["enabled"] = bool(r.enabled)
    if r.minutes is not None: _HIB["minutes"] = max(5, min(int(r.minutes), 24 * 60))
    if r.keep_minutes is not None: _HIB["keep_until"] = time.time() + max(0, int(r.keep_minutes)) * 60
    _hib_save(); _event(f"auto-hibernate {'on' if _HIB['enabled'] else 'off'}, after {_HIB['minutes']} idle min", "info")
    return _hib_state()

# ---- v4 LoRA captions: auto-label in the caption-terms vocabulary (Qwen3.5 looks at each picture), review, build, train ----
import sys, types, shutil as _sh, subprocess as _sp
CAP_SRC = "/mnt/models/omt/ref_train"; CAP_V4 = "/mnt/models/omt/ref_train_v4"
CAP_TERMS = CAP_V4 + "/caption-terms.json"; CAP_LABELS = CAP_V4 + "/labels.json"
AIT = "/mnt/models/omt/ai-toolkit"; V4_LOG = "/mnt/models/omt/ref_lora_v4_train.log"
V41_LOG = "/mnt/models/omt/ref_lora_v41_train.log"
def _train_run():
    """(log, run name) of the newest training run: v4 from the Captions page, or v4.1 started by hand."""
    runs = [(V4_LOG, "mzqv_ref_v4"), (V41_LOG, "mzqv_ref_v41")]
    return max(runs, key=lambda r: os.path.getmtime(r[0]) if os.path.exists(r[0]) else 0)
_CAP = {"running": False, "done": 0, "total": 0, "errors": 0, "current": None}
_CAP_LOCK = threading.Lock(); _TRAIN = {"running": False}
def _cap_terms(): return json.load(open(CAP_TERMS))
def _cap_load():
    try: return json.load(open(CAP_LABELS))
    except Exception: return {}
def _cap_save(lb):
    with _CAP_LOCK:
        json.dump(lb, open(CAP_LABELS + ".tmp", "w")); os.replace(CAP_LABELS + ".tmp", CAP_LABELS)
def _cap_files(): return sorted(f for f in os.listdir(CAP_SRC) if f.lower().endswith((".jpg", ".jpeg", ".png")))
def _cap_truth(f):
    try: t = open(os.path.join(CAP_SRC, os.path.splitext(f)[0] + ".txt")).read().lower()
    except Exception: return None
    for s in ("semi-erect", "flaccid", "erect"):
        if s in t: return s
    return None
def _cap_fix(labels, extras, terms, truth=None):
    """Keep only terms from the vocabulary (anything else -> blank for review), apply the known state and the pair rules."""
    out = {}
    for fd in terms["fields"]:
        v = str((labels or {}).get(fd["name"]) or "").strip().lower()
        out[fd["name"]] = next((o for o in fd["terms"] if o.lower() == v), None)
    if truth: out["state"] = truth
    for p in terms.get("pairs", []):
        if out.get(p["when"][0]) == p["when"][1]: out[p["must"][0]] = p["must"][1]
    ex = [e for e in terms.get("extras", []) if e.lower() in [str(x).lower() for x in (extras or [])]]
    return out, ex
def _cap_caption(it, terms):
    lab = it.get("labels") or {}
    return ", ".join([terms["trigger"]] + [lab[fd["name"]] for fd in terms["fields"] if lab.get(fd["name"])] + list(it.get("extras") or []))
def _cap_jpeg(path, size=768):
    im = Image.open(path); im = ImageOps.exif_transpose(im).convert("RGB"); im.thumbnail((size, size))
    b = io.BytesIO(); im.save(b, "JPEG", quality=85); return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()

def _cap_worker(files):
    terms = _cap_terms()
    sysmsg = ("You label adult training photographs (every subject is a verified, consenting adult) for an image-generation LoRA. "
              "For the picture, choose exactly ONE term for each field below, copied exactly from that field's list. "
              "If a feature is hidden, pick the closest allowed term (for example 'testicles not visible'). Size and girth are judged by eye. "
              'Reply with ONLY a JSON object: {"<field>": "<term>", ..., "extras": [<any allowed extras that apply>]}.\n'
              + "\n".join(f'{fd["name"]}: {json.dumps(fd["terms"])}' for fd in terms["fields"])
              + f'\nextras (optional): {json.dumps(terms.get("extras", []))}')
    jid = _job_open("caption", types.SimpleNamespace(prompt=f"auto-label {len(files)} training pictures", job=None, model_id=f"writer: {WRITER_MODEL}"))
    _CAP.update(running=True, done=0, total=len(files), errors=0); ok = True
    try:
        for f in files:
            if jid in _CANCEL: break
            _CAP["current"] = f; truth = _cap_truth(f)
            _prog.update(job=jid, phase=f"labelling {f}", step=_CAP["done"], total=_CAP["total"], t=time.time())
            try:
                img = _cap_jpeg(os.path.join(CAP_SRC, f))
                with _gpu:   # one picture at a time: renders can run in between
                    comfy_h3.free()
                    if _cache: _evict()
                    req = urllib.request.Request(WRITER_URL, data=json.dumps(dict(model=WRITER_MODEL, **WRITER_EXTRA,
                        response_format={"type": "json_object"}, temperature=0.1, max_tokens=900,
                        messages=[dict(role="system", content=sysmsg), dict(role="user", content=[
                            {"type": "text", "text": f"Label this picture.{' Its state is known: ' + truth + '.' if truth else ''}"},
                            {"type": "image_url", "image_url": {"url": img}}])])).encode(), headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=300) as fh: data = json.load(fh)
                txt = data["choices"][0]["message"]["content"] or ""
                obj = json.loads(txt[txt.find("{"):txt.rfind("}") + 1])
                lab, ex = _cap_fix(obj, obj.get("extras"), terms, truth)
                lb = _cap_load(); old = lb.get(f) or {}
                if not old.get("reviewed"):
                    lb[f] = {"labels": lab, "extras": ex, "reviewed": False, "auto": True, "t": time.time()}; _cap_save(lb)
            except Exception as e:
                _CAP["errors"] += 1; _event(f"auto-label failed on {f}: {type(e).__name__}: {str(e)[:120]}", "warn", jid)
            _CAP["done"] += 1
        if jid in _CANCEL: ok = False
    except Exception as e:
        ok = False; _event(f"auto-label stopped: {e}", "error", jid)
    finally:
        _CAP.update(running=False, current=None); _job_close(jid, ok and _CAP["errors"] < len(files))

def _train_state():
    st = {"running": _sp.run(["tmux", "has-session", "-t", "lora-train"], capture_output=True).returncode == 0, "step": 0, "total": 0}
    try:
        tail = open(_train_run()[0], errors="replace").read()[-20000:]
        m = re.findall(r"(\d+)/(\d+) \[", tail)
        if m: st["step"], st["total"] = int(m[-1][0]), int(m[-1][1])
        st["exit"] = re.findall(r"TRAIN EXIT (\d+)", tail)[-1:] or None
    except Exception: pass
    st["run"] = _train_run()[1]; d = "/mnt/models/omt/ref_lora/" + st["run"]
    st["checkpoints"] = sorted(f for f in os.listdir(d) if f.endswith(".safetensors")) if os.path.isdir(d) else []
    return st

def _train_watch(jid, start):
    """Hold the GPU while the tmux training session runs; mirror its progress into the Running page."""
    with _gpu:
        if start:
            comfy_h3.free(); _evict(); _writer_unload()
            open(AIT + "/_train_v4.sh", "w").write("#!/usr/bin/env bash\nset -o pipefail\ncd " + AIT + "\nexport HF_HOME=/mnt/models/hf\nsource venv/bin/activate\n"
                "echo \"=== TRAIN START $(date -u) ===\"\npython run.py config/mzqv_ref_v4.yaml 2>&1 | tee -a " + V4_LOG + "\necho \"=== TRAIN EXIT $? $(date -u) ===\" | tee -a " + V4_LOG + "\n")
            _sp.run(["tmux", "new-session", "-d", "-s", "lora-train", "bash " + AIT + "/_train_v4.sh"], check=True)
        _TRAIN["running"] = True
        while _sp.run(["tmux", "has-session", "-t", "lora-train"], capture_output=True).returncode == 0:
            st = _train_state(); _prog.update(job=jid, phase="training", step=st["step"], total=st["total"] or 0, t=time.time())
            if jid in _CANCEL: _sp.run(["tmux", "kill-session", "-t", "lora-train"]); break
            time.sleep(15)
        _TRAIN["running"] = False
    st = _train_state(); ok = bool(st.get("exit")) and st["exit"][0] == "0"
    _job_close(jid, ok, None if ok else "training did not finish cleanly: see " + os.path.basename(_train_run()[0]),
               (st["run"] + "/" + st["checkpoints"][-1]) if st["checkpoints"] else None)

@app.get("/api/captions")
def captions():
    terms = _cap_terms(); lb = _cap_load(); items = []
    counts = {fd["name"]: {t: 0 for t in fd["terms"]} for fd in terms["fields"]}
    for f in _cap_files():
        it = lb.get(f) or {"labels": {}, "extras": [], "reviewed": False, "auto": False}
        for k, v in (it.get("labels") or {}).items():
            if v and k in counts and v in counts[k]: counts[k][v] += 1
        items.append({"file": f, **it, "truth_state": _cap_truth(f), "caption": _cap_caption(it, terms) if it.get("labels") else ""})
    return {"terms": terms, "items": items, "counts": counts, "progress": _CAP, "built": os.path.isdir(CAP_V4 + "/dataset"), "training": _train_state()}

@app.get("/api/captions/offline")
def captions_offline():
    """One web page with every picture and its labels inside, to fix captions while the box is off (scripts/caption_page.py)."""
    out = os.path.join(CAP_V4, "caption-fixer.html"); script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "caption_page.py")
    r = _sp.run([sys.executable, script, out], capture_output=True, text=True, timeout=300)
    if r.returncode: return JSONResponse({"ok": False, "error": "could not build the page: " + r.stderr[-300:]}, status_code=500)
    return FileResponse(out, media_type="text/html", filename="caption-fixer.html", headers={"Cache-Control": "no-store"})

@app.get("/api/capimg/{fn}")
def capimg(fn: str, full: int = 0):
    fn = os.path.basename(fn); src = os.path.join(CAP_SRC, fn)
    if not os.path.isfile(src): return JSONResponse({"error": "no such picture"}, status_code=404)
    if full: return FileResponse(src)
    dst = os.path.join(CAP_V4, "thumbs", fn + ".jpg")
    if not os.path.isfile(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        im = ImageOps.exif_transpose(Image.open(src)).convert("RGB"); im.thumbnail((384, 384)); im.save(dst, "JPEG", quality=80)
    return FileResponse(dst, headers={"Cache-Control": "max-age=86400"})

class CapAutoReq(BaseModel):
    only_missing: bool = True
@app.post("/api/captions/auto")
def captions_auto(r: CapAutoReq):
    if _CAP["running"]: return {"ok": False, "error": "auto-labelling is already running"}
    lb = _cap_load()
    files = [f for f in _cap_files() if not (lb.get(f) or {}).get("reviewed") and (not r.only_missing or not (lb.get(f) or {}).get("labels"))]
    if not files: return {"ok": False, "error": "nothing to label (everything is labelled or reviewed)"}
    threading.Thread(target=_cap_worker, args=(files,), daemon=True).start()
    return {"ok": True, "queued": len(files)}

class CapItemReq(BaseModel):
    file: str; labels: dict = {}; extras: list = []; reviewed: bool = False
@app.post("/api/captions/item")
def captions_item(r: CapItemReq):
    terms = _cap_terms(); f = os.path.basename(r.file)
    lab, ex = _cap_fix(r.labels, r.extras, terms)   # your edits win (no forced state); pair rules still apply
    lb = _cap_load(); lb[f] = {**(lb.get(f) or {}), "labels": lab, "extras": ex, "reviewed": bool(r.reviewed), "t": time.time()}; _cap_save(lb)
    return {"ok": True, "caption": _cap_caption(lb[f], terms), "labels": lab, "extras": ex}

@app.post("/api/captions/build")
def captions_build():
    terms = _cap_terms(); lb = _cap_load(); files = _cap_files()
    problems = [f for f in files if not all((lb.get(f) or {}).get("labels", {}).get(fd["name"]) for fd in terms["fields"])]
    if problems: return {"ok": False, "error": f"{len(problems)} pictures still miss a field", "problems": problems[:50]}
    root = CAP_V4 + "/dataset"; _sh.rmtree(root, ignore_errors=True)
    per = {}
    for f in files:
        st = lb[f]["labels"]["state"]; d = os.path.join(root, st.replace(" ", "_")); os.makedirs(d, exist_ok=True)
        _sh.copy2(os.path.join(CAP_SRC, f), os.path.join(d, f))
        open(os.path.join(d, os.path.splitext(f)[0] + ".txt"), "w").write(_cap_caption(lb[f], terms))
        per[st] = per.get(st, 0) + 1
    src = open(AIT + "/config/mzqv_ref_v3.yaml").read().replace("mzqv_ref_v3", "mzqv_ref_v4")
    reps = {"flaccid": 1}
    block = "      datasets:\n" + "".join(
        f'        - folder_path: "{root}/{st.replace(" ", "_")}"   # {n} {st}\n          caption_ext: "txt"\n          caption_dropout_rate: 0.05\n'
        f'          shuffle_tokens: false\n          cache_latents_to_disk: true\n          num_repeats: {reps.get(st, 2)}\n          resolution: [ 512, 768, 1024 ]\n'
        for st, n in sorted(per.items()))
    s0 = src.index("      datasets:"); s1 = src.index("      train:")
    cfg = src[:s0] + block + src[s1:]
    cfg = re.sub(r"(\n\s+steps:\s*)\d+", r"\g<1>3000", cfg, count=1)
    open(AIT + "/config/mzqv_ref_v4.yaml", "w").write(cfg)
    _event(f"v4 dataset built: {sum(per.values())} pictures {per}; config mzqv_ref_v4.yaml (3000 steps)", "info")
    return {"ok": True, "per_state": per, "config": "ai-toolkit/config/mzqv_ref_v4.yaml", "sample_caption": _cap_caption(lb[files[0]], terms)}

@app.post("/api/captions/train")
def captions_train():
    if _train_state()["running"]: return {"ok": False, "error": "a training session is already running"}
    if not os.path.isfile(AIT + "/config/mzqv_ref_v4.yaml"): return {"ok": False, "error": "build the v4 dataset first"}
    jid = _job_open("train", types.SimpleNamespace(prompt="mzqv v4 LoRA training (3000 steps)", job=None, steps=3000))
    threading.Thread(target=_train_watch, args=(jid, True), daemon=True).start()
    return {"ok": True, "job": jid}

if _sp.run(["tmux", "has-session", "-t", "lora-train"], capture_output=True).returncode == 0:   # server restarted mid-training: keep guarding the GPU
    threading.Thread(target=_train_watch, args=(_job_open("train", types.SimpleNamespace(prompt=_train_run()[1].replace("mzqv_ref_", "mzqv ") + " LoRA training (re-attached after restart)", job=None)), False), daemon=True).start()

@app.get("/api/jobs")
def jobs(request: Request, preview: int = 1, idle: float | None = None):
    """idle: seconds since the page that asks was last touched (a page in use shows what is done, so the phone stays quiet)."""
    if idle is not None: PING.looked(idle)
    now = time.time()
    with _JOBS_LOCK: js = [dict(j) for j in _JOBS.values()]
    un = stacks.unlocked(request); fh = FILM.hidden_jobs(un)
    for j in js:   # a job whose output is hidden must not show its file, its prompt, its sent record or its live preview
        if _job_hidden(j, un, fh): filmrun.blank_job(j)
    for j in js:   # the saved request is for Again, server side only: the page learns just whether the job can be repeated
        j["repeatable"] = bool(_AGAIN.get(j.get("kind")) and j.get("req")); j.pop("req", None); j.pop("drew", None)
        if j["status"] != "running": j.pop("began", None)   # a running one says since when it has the card
    for j in js:
        if j["status"] != "running": continue
        if j["kind"] == "film" and (left := _film_left(j["id"])) is not None: j["left_s"] = left
        if _prog.get("job") == j["id"]:
            j.update(phase=_prog.get("phase"), step=_prog.get("step"), total=_prog.get("total"), heartbeat=_prog.get("t"))
            if preview and not j.get("hidden"): j["preview"] = _prog.get("preview")
        else:   # a stitch beside a render keeps its own phase on its job record
            j.update(phase=j.get("phase") or ("writing (LLM)" if j["kind"] in _LLM_KINDS else "queued: waiting for the GPU"), heartbeat=j.get("heartbeat") or j["started"])
    running, recent = [j for j in js if j["status"] == "running"], [j for j in reversed(js) if j["status"] != "running"][:40]
    if privacy.hiding(request):   # after the stack blanking above: prompts, negatives and sent records leave with the page's copy only
        running, recent = [filmrun.redact_job(j) for j in running], [filmrun.redact_job(j) for j in recent]
        for j in running + recent:   # a failure's text can quote the prompt (writer exceptions, refusals): neutral unless known-neutral
            if j.get("error") and not _neutral_error(j["error"]) and j["error"] != filmrun.HIDDEN: j["error"] = privacy.HIDDEN_ERROR
    return {"now": now, "boot": _BOOT, "gpu_busy": _gpu.locked(), "sys": _sys(), "autohib": _hib_state(),
            "running": running, "recent": recent, **({"lib": _lib_rev(), "ping": PING.state()} if "_lib_rev" in globals() else {})}

@app.get("/api/timings")
def timings(): return {"ok": True, **_TIMES.table()}

@app.get("/api/events")
def events(request: Request, n: int = 300, since: float = 0):
    un = stacks.unlocked(request); fh = FILM.hidden_jobs(un)
    with _JOBS_LOCK: js = [dict(j) for j in _JOBS.values()]
    hid = {j["id"] for j in js if _job_hidden(j, un, fh)}
    out = [({**e, "msg": "(hidden)", "quotes_prompt": False} if e.get("job") in hid or filmrun.job_run(e.get("job")) in fh else e)
           for e in list(_EVENTS) if e["t"] > since][-n:]
    if privacy.hiding(request): out = [filmrun.redact_event(e) for e in out]   # "(hidden)" stays "(hidden)": stack blanking comes first
    return {"now": time.time(), "events": out}

@app.post("/api/jobs/{jid}/again")
def jobs_again(jid: str, request: Request, job: str|None = None, background: bool = False):
    """Make the job again: same request (prompts stay on the server), new random seed, through the registered endpoint, so the
    new job gets its own id, tracking, library entry and stack rules like any call. Plain def: runs in the thread pool.
    ?job=<id>: the page's id for the new job (the mini show follows it from its first step); taken or not a plain id -> 409.
    ?background=1: answer at once, like a render sent with background (_detached)."""
    with _JOBS_LOCK: j = dict(_JOBS.get(jid) or {})
    if not j or _job_hidden(j, stacks.unlocked(request), FILM.hidden_jobs(stacks.unlocked(request))):
        return JSONResponse({"ok": False, "error": "no such job"}, status_code=404)
    ent = _AGAIN.get(j.get("kind")); req = j.get("req")
    if not ent or not isinstance(req, dict): return JSONResponse({"ok": False, "error": "this kind can't be repeated"}, status_code=409)
    handler, model = ent
    body = again.again_body(req)
    if job is not None:   # the page's id for the new job: taken or not a plain id -> refused (the page picks another)
        with _JOBS_LOCK: cj = again.client_job(job, set(_JOBS))
        if not cj: return JSONResponse({"ok": False, "error": "that job id can't be used"}, status_code=409)
        body["job"] = cj
    body["background"] = background; body.pop("sheet", None)   # a new take of one picture, not a new sheet
    if background: handler = _detached(handler)
    try: r = model(**body)
    except Exception: return JSONResponse({"ok": False, "error": "this job's saved request no longer fits: make it again by hand"}, status_code=409)
    again.LAST.id = None
    kw = {"r": r}
    if "request" in inspect.signature(handler).parameters: kw["request"] = request
    res = handler(**kw)
    new = getattr(r, "job", None) or getattr(again.LAST, "id", None)
    if isinstance(res, JSONResponse):
        try: body = json.loads(res.body)
        except Exception: return res
        if isinstance(body, dict): body["job"] = new
        return JSONResponse(body, status_code=res.status_code)
    return {**res, "job": new} if isinstance(res, dict) else res

_jobs_load(); _CHECKS.poke()   # clips made before the quick check existed, or while it was off

from .box import router as _box_router
app.include_router(_box_router)
stacks.init(OUT_DIR, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data"))
app.include_router(stacks.router)
from . import privacy; privacy.init(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")); app.include_router(privacy.router)   # hide_prompts switch + Troubleshooting unlock
from . import promptrefs; promptrefs.init(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "prompt_refs.json"))   # server-written prompts go to the page as references
from . import writers_api; app.include_router(writers_api.router)   # Models & Settings > Writer prompts (/api/writers)

# ---- film runs: a whole film rendered on the server (stills -> clips -> sound -> stitch). Survives closing the page and a
# restart. Each step calls the normal handler in-process (a normal tracked job); the run itself is a tracked "film" job.
# One worker: runs go in creation order; between steps the GPU lock is free, so single renders can slip in.
FILM = filmrun.RunStore(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "film_runs.json"))
filmrun.OUT_DIR = OUT_DIR
if FILM._broken: _event("FILM RUN STORE WAS CORRUPT and has been set aside; earlier film runs are not listed: " + FILM._broken, "error")
_FILM_SEQ = _itertools.count(int(time.time() * 1000) % 10**11)   # step ids "<run job>.<n>": time-based, so never reused after a restart
FILM_STEP_GAP = 0.75   # seconds between steps, so a single render waiting for the GPU gets it first

def _film_job_set(jid, **kw):
    with _JOBS_LOCK:
        j = _JOBS.get(jid)
        if j: j.update(kw, heartbeat=time.time())

def _film_job_open(run):
    rt = run.get("route") or {}
    mods = [m for m in ((rt.get("image") or {}).get("model_id"), (rt.get("video") or {}).get("model_id")) if m]
    r0 = types.SimpleNamespace(job=run["job"], stack=run.get("stack"), model_id=("film: " + " + ".join(mods)) if mods else "film",
                               prompt=run.get("title") or (run["beats"][0]["prompt"] if run["beats"] else ""))
    jid = _job_open("film", r0, reuse=True)   # a resumed / dequeued run keeps its umbrella "film-<id>"
    ahead = FILM.queued_ahead(run["id"])
    _film_job_set(jid, phase="queued: waiting for the film run ahead" if ahead else "queued: waiting for the GPU",
                  step=run.get("done_steps", 0), total=filmrun.public(run)["total_steps"])
    return jid

def _film_body(res):
    return res if isinstance(res, dict) else json.loads(res.body)

# ---- adherence checks after each still / clip (switches: Models & Settings; logic: filmrun.run_checks / checks.py) ----
MUST_SHOW_PROMPT = ("You check one shot of a film against the one sentence it must show. You get the still, or the first, "
                    "middle and last frame of the clip. Judge only what is visible. Answer yes only when the pictures clearly show "
                    "what the sentence asks for: who is there, what they are doing, their state (clothing) and the camera. "
                    "When the answer is no, say in one short sentence what is different or missing.")
MUST_SHOW_TAIL = '\nReply with ONLY a JSON object {"shows": true or false, "reason": "one short sentence"}, no markdown, no commentary.'
try: _wp.register("film.must_show", "Must-show checker", "Film: checks each still and clip against the beat's must-show sentence",
                  MUST_SHOW_PROMPT, area="Film")
except Exception as _e: print("[checks] writer prompt not registered:", _e)

def _ask_must_show(text, frames, timeout_s=None):
    """The vision writer's verdict on frames [(label, path)] against the beat's must-show sentence: {"shows", "reason"}.
    Raises when the writer is down or cannot see; filmrun turns that into an "unavailable" result."""
    imgs = []
    for label, path in frames:
        with open(path, "rb") as f: data = base64.b64encode(f.read()).decode()
        imgs.append(("The still" if label == "still" else f"Frame at {float(label):.1f} s", "data:image/png;base64," + data))
    try: sys_p = _wp.system("film.must_show", MUST_SHOW_PROMPT, tail=MUST_SHOW_TAIL)
    except Exception: sys_p = MUST_SHOW_PROMPT + "\n" + _wp.floor() + MUST_SHOW_TAIL
    info = {}
    obj, saw = _writer_obj(sys_p, f"The shot must show: {text}\nDoes it?", 0.2, images=imgs, max_tokens=1500, tries=1,
                           may_evict=bool(_wp.setting("check_writer_may_evict")), timeout=timeout_s, info=info,
                           preload_s=WRITER_LOAD_S)   # loading the writer has its own time, outside the check budget (Task F)
    if not saw: raise RuntimeError("the vision writer could not look at the pictures (only the big writer can see)")
    if info.get("evicted_s") and isinstance(obj, dict): obj["_evicted_s"] = info["evicted_s"]
    if info.get("load_s") and isinstance(obj, dict): obj["_load_s"] = info["load_s"]
    return obj

class _DetectorsDown:
    """Stands in for backend.detectors when it cannot even be imported: every call raises, so each check is "unavailable"."""
    def __init__(self, e): self.e = e
    def __getattr__(self, name):
        def f(*a, **k): raise RuntimeError(f"the detectors could not be loaded: {self.e}")
        return f

def _run_checks(run, i, what, output_path, **kw):
    """[Result] for beat i's still ("image") / clip ("video"): [] when check_beats is off or the beat has no lock uses.
    Face and pose run on CPU/GPU detectors (lazy-loaded), must-show asks the vision writer. Never raises."""
    try: from . import detectors as det
    except Exception as e: det = _DetectorsDown(e)
    p = os.path.join(OUT_DIR, os.path.basename(str(output_path).split("?")[0]))
    return filmrun.run_checks(run, i, what, p, det, _ask_must_show, **kw)

def _job_note(jid, note):
    """Add a line to a job's sent record (notes): a step changed what it sent, and says so."""
    with _JOBS_LOCK:
        j = _JOBS.get(jid)
        if j:
            sn = j.get("sent") if isinstance(j.get("sent"), dict) else {}
            sn["notes"] = list(sn.get("notes") or []) + [note]; j["sent"] = sn; _jobs_save()

def _film_retry_notes(sub, add, seed_now, seed_was):
    if add: _job_note(sub, "check retry: added the must-show hint")
    if seed_now != seed_was: _job_note(sub, f"check retry: new seed {seed_now} (was {seed_was})")

def _film_checked(run, step, body, sub):
    """After a still / clip succeeded: run the checks (never fails the step) and hand them to step_ok via body["_checks"]."""
    if not (isinstance(body, dict) and body.get("ok") and body.get("file")): return body
    log = lambda m, lvl="warn": _event("film run: " + m, lvl, sub)
    chk = filmrun.step_checks(run, step, body["file"], _run_checks, log=log)
    if chk and chk[1]:
        what, res, secs = chk
        try:
            budget = int(_wp.setting("check_budget_s"))
            ev = sum(float(r.get("evicted_s") or 0) for r in res)
            ld = sum(float(r.get("load_s") or 0) for r in res)
            if ev: _event(f"must-show check unloaded the render model so the vision writer fits ({ev:.1f} s); the next render "
                          "loads it again (setting: Must-show check may unload the render model)", "warn", sub)
            if ld: _event(f"must-show check loaded the vision writer first ({ld:.1f} s, its own limit {WRITER_LOAD_S} s): "
                          "not counted against the check budget", "info", sub)
            _event(f"checks on beat {step[1] + 1}'s {filmrun.check_label(what)}: "
                   + ", ".join(f"{r.get('check')} {r.get('status')}" for r in res) + f" ({secs:.1f} s"
                   + (f", of which {ev:.1f} s unloading the render model" if ev else "")
                   + (f", {ld:.1f} s loading the vision writer" if ld else "") + ")", "info", sub)
            if checks.over_budget(res, budget) or secs - ev - ld > budget:
                _event(f"checks took {secs - ev - ld:.0f} s (budget {budget} s)" + (f", plus {ev + ld:.0f} s unloading the render model / "
                       "loading the vision writer (not counted)" if ev or ld else ""), "warn", sub)
        except Exception: traceback.print_exc()
    body["_checks"] = chk
    return body

try: _wp.register("film.split", "Beat splitter", "Film: splits a two-person beat into 2-3 short parts with anchor stills",
                  splitter.SYSTEM, area="Film")
except Exception as _e: print("[split] writer prompt not registered:", _e)

def _film_split(run, i):
    """The split step: the writer splits beat i (one retry with the errors), else the beat is kept whole. Never fails."""
    rt = run.get("route") or {}
    log = lambda m, lvl="warn": _event("film run: " + m, lvl, run["job"], quotes_prompt=True)   # the splitter's messages can quote a beat
    try: sys_p = _wp.system("film.split", splitter.SYSTEM, tail=splitter.TAIL)
    except Exception: sys_p = splitter.SYSTEM + "\n" + _wp.floor() + splitter.TAIL
    info = {}; may = bool(_wp.setting("split_writer_may_evict"))
    def ask(msgs):
        try: return _writer_obj(msgs[0]["content"], msgs[1]["content"], 0.4, max_tokens=3000, tries=1, job=run["job"], may_evict=may, info=info)[0]
        except WriterWouldEvict:
            raise RuntimeError("the writer would unload the render model, and the switch 'Beat splitter may unload the render model' "
                               "is off: turn it on in Models & Settings to split beats while a render model is loaded")
    res, errors = filmrun.split_beat(run, i, ask, log=log, system=sys_p, default_s=float(rt.get("clip") or 5))
    if info.get("evicted_s"):
        _event(f"film run: beat {i + 1}: beat splitter unloaded the render model ({info['evicted_s']:.1f} s); the next render "
               "loads it again (setting: Beat splitter may unload the render model)", "warn", run["job"])
    if not res.get("whole"):
        _event(f"film run: beat {i + 1}: split into {len(res['parts'])} parts with {len(res['anchors'])} anchor stills", "info", run["job"])
    return {"ok": True, "file": "split", "split": res}

def _film_split_notes(sub, run, step, extra=()):
    """A split step sends the splitter's text instead of the beat's: said in the step job's sent.notes."""
    kind, i, k = step[0], step[1], step[2]; b = run["beats"][i]; n = len(b.get("parts") or [])
    if kind == "anchor":
        _job_note(sub, f"split beat {i + 1}: anchor {k + 1}/{n + 1}: sent the splitter's anchor still prompt instead of the beat prompt")
        if k == 0 and b.get("own_image"): _job_note(sub, "split beat: the beat's own still was not used; its parts start from anchor stills")
    else:
        _job_note(sub, f"split beat {i + 1}: part {k + 1}/{n}: sent the splitter's part prompt instead of the beat motion; "
                       f"start frame = anchor {k + 1}, end frame = anchor {k + 2}")
    for x in extra: _job_note(sub, x)

def _film_step(run, step):
    """One step through the existing handler, exactly as the Film page would send it. Returns (response body, prompt sent)."""
    caller = filmrun.step_caller(run)   # built per step: a fresh 30-minute unlock cookie, PIN changes re-checked
    kind, i = step[0], step[1]; k = step[2] if len(step) > 2 else None
    rt = run.get("route") or {}; im = rt.get("image") or {}; vd = rt.get("video") or {}
    cast = list(run.get("cast") or []); seed = lambda d: int(d["seed"]) if d.get("seed") not in (None, "") else 101
    dev, dt = rt.get("device") or "cuda", rt.get("dtype") or "bf16"
    sub = f"{run['job']}.{next(_FILM_SEQ)}"; _LIB_PARENT[sub] = run["job"]   # cancelling the run cancels this step
    run["step_job"] = sub   # Task 8: _film_execute keeps it on the beat (job_ids) for "What was sent"
    try:
        if kind == "look":   # Cast Lock: one view of a turnaround, or one beat patch, through the normal image handler
            q = castlock.look_request(run, i); md = MODEL_BY_ID[LIB_MODEL]
            w, h = q["size"] or _lib_size(q["refs"][0])
            req = ImgReq(repo_id=md["repo_id"], model_id=md["id"], prompt=q["prompt"], negative_prompt="", width=w, height=h,
                         steps=LOCK_STEPS, guidance=LOCK_GUIDANCE, seed=q["seed"], device=dev, dtype=dt,
                         reference_images=["/out/" + f for f in q["refs"]], ref_mode="edit", job=sub, stack=run.get("stack"))
            return _film_body(image(req, request=caller)), q["prompt"]
        if kind == "split": return _film_split(run, i), None
        if kind == "patchlook":   # Task 7 Patch this beat: one patch look (castlock patch rules) through the normal image handler
            q = filmrun.patch_request(run); md = MODEL_BY_ID[LIB_MODEL]
            w, h = _lib_size(q["refs"][0])
            req = ImgReq(repo_id=md["repo_id"], model_id=md["id"], prompt=q["prompt"], negative_prompt="", width=w, height=h,
                         steps=LOCK_STEPS, guidance=LOCK_GUIDANCE, seed=q["seed"], device=dev, dtype=dt,
                         reference_images=["/out/" + f for f in q["refs"]], ref_mode="edit", job=sub, stack=run.get("stack"))
            return _film_body(image(req, request=caller)), q["prompt"]
        warn = []
        lref = castlock.beat_refs(run.get("lock"), i, cast, warnings=warn) if kind in ("img", "vid", "anchor", "part") else None   # the beat's state looks
        if warn:   # recorded on the beat; the person simply gets no reference (never another state's picture)
            FILM.update(run["id"], lambda z, w="; ".join(warn): z["beats"][i].update(lock_warning=w))
            _event(f"film run: beat {i + 1}: " + "; ".join(warn), "warn", run["job"])
        rc, rn = lref if lref is not None else (cast, run["beats"][i].get("names") if i is not None else None)
        if kind in ("img", "anchor"):   # an anchor still: same settings and references as the beat still, the splitter's prompt
            b = run["beats"][i]; md = MODEL_BY_ID.get(im.get("model_id") or ""); d = (md or {}).get("defaults") or {}
            if not md: raise ValueError("pick an image generator")
            w, h = filmrun.still_dims(vd.get("width"), vd.get("height"))
            text = b["prompt"] if kind == "img" else filmrun.anchor_prompt(run, i, k)
            sent = filmrun.label_refs(text, filmrun.ref_roles(md, len(rc), "image", rn), filmrun.ref_kind(md)) if _wp.setting("ref_legend") else text
            if kind == "img":
                add = filmrun.retry_addition(run, i, "image"); sd = filmrun.retry_seed(seed(im), b, "image")
            else:
                add = filmrun.sub_retry_addition(run, i, "anchor", k); sd = filmrun.sub_retry_seed(seed(im), b["anchors"][k])
            sent += add   # a check retry: the must-show hint (recorded in sent.notes)
            lora = im.get("lora") or None
            _nat = False   # OMT_REF_FIRST: no cast -> the first finished trigger still is the reference for the others
            _tg = str(md.get("trigger") or "").lower()
            if kind == "img" and _tg and not cast and not run.get("lock"):
                _has = lambda x: str(x.get("prompt") or "").lstrip().lower().startswith(_tg)
                if any(_has(x) for x in run["beats"]) and not _has(b) and _wp.setting("story_rules"): _nat = True
                if _has(b) and not rc and md.get("ref_mode") == "edit" and os.environ.get("OMT_REF_FIRST", "1") != "0":
                    _f = next((x.get("image") for j, x in enumerate(run["beats"]) if j != i and _has(x) and x.get("image")
                               and os.path.exists(os.path.join(OUT_DIR, os.path.basename(str(x.get("image")))))), None)
                    if _f: rc = [os.path.basename(str(_f))]; _event(f"film run: beat {i + 1}: no cast, so the first still of the character is its reference", "info", run["job"])
            req = ImgReq(repo_id=im.get("repo_id") or md["repo_id"], model_id=md["id"], prompt=(rt.get("prefix") or "") + sent, width=w, height=h,
                         steps=int(im.get("steps") or d.get("steps") or 30), guidance=float(d.get("guidance", 5)), seed=sd, device=dev, dtype=dt,
                         lora=lora, lora_scale=float(im["lora_scale"]) if lora and im.get("lora_scale") not in (None, "") else None,
                         reference_images=["/out/" + f for f in rc], ref_mode=(md.get("ref_mode") or "none") if rc else "none",
                         ip_repo=md.get("ip_repo"), ip_subfolder=md.get("ip_subfolder"), ip_scale=md.get("ip_scale"), ip_weight=md.get("ip_weight"),
                         ip_encoder=md.get("ip_encoder"), cn_repo=md.get("cn_repo"), job=sub, stack=run.get("stack"), no_auto_trigger=_nat)
            res = _film_body(image(req, request=caller)); _film_retry_notes(sub, add, sd, seed(im))
            if kind == "anchor": _film_split_notes(sub, run, step)
            return _film_checked(run, step, res, sub), sent
        if kind in ("vid", "part"):   # a part: from anchor k to anchor k+1 (end frame where the graph takes one)
            b = run["beats"][i]; md = MODEL_BY_ID.get(vd.get("model_id") or "") or {}
            pq = filmrun.part_request(run, i, k) if kind == "part" else None
            start = pq["image"] if pq else b.get("image")
            if not start: raise ValueError("render the anchor still first" if pq else "render the still first")
            if not (md or vd.get("repo_id")): raise ValueError("pick a video generator")
            g = (md.get("comfy") or {}).get("graph"); extra = {}; snotes = []
            if md.get("refs") and rc: extra["ref_images"] = ["/out/" + f for f in rc]   # cast (or the beat's state looks) -> pictures 2..N
            if pq:
                if pq["end_image"]: extra["end_image"] = "/out/" + pq["end_image"]
                if rt.get("chain"): snotes.append("split beat: the chain switch (next beat's still as the last frame) does not apply inside a split beat")
            elif rt.get("chain") and md.get("backend") == "comfyui" and g not in ("h3ref", "ltx25") and i + 1 < len(run["beats"]):
                nx = run["beats"][i + 1].get("image")
                if nx: extra["last_image"] = "/out/" + nx
            base = (pq["prompt"] if pq else b.get("motion") or b.get("prompt")) or ""
            sent = filmrun.label_refs(base, filmrun.ref_roles(md, len(rc), "video", rn), filmrun.ref_kind(md)) if extra.get("ref_images") and _wp.setting("ref_legend") else base
            if pq:
                add = filmrun.sub_retry_addition(run, i, "part", k); sd = filmrun.sub_retry_seed(seed(vd), b["parts"][k])
            else:
                add = filmrun.retry_addition(run, i, "video"); sd = filmrun.retry_seed(seed(vd), b, "video")
            sent += add   # a check retry: the must-show hint (recorded in sent.notes)
            want = float((pq["seconds"] if pq else None) or b.get("seconds") or rt.get("clip") or 5)
            fps = int(vd.get("fps") or 16); sec = min(want, CLIP_MAX.get(md.get("id"), 5))
            if pq and sec < want: snotes.append(f"split beat: part lasts {want:g} s but this model makes at most {sec:g} s: rendered {sec:g} s")
            req = VidReq(repo_id=vd.get("repo_id") or md.get("repo_id"), model_id=md.get("id"), prompt=sent, image="/out/" + start, negative_prompt="",
                         width=int(vd.get("width") or 1024), height=int(vd.get("height") or 576), num_frames=filmrun.film_frames(md.get("id"), sec, fps, FRAME_RULE),
                         fps=fps, steps=int(vd.get("steps") or 30), guidance=float(vd.get("guidance") or 0), seed=sd, device=dev, dtype=dt,
                         job=sub, stack=run.get("stack"), lora_strength=vd.get("lora_strength"), lora_file=vd.get("lora_file"), **extra)
            res = _film_body(video(req, request=caller)); _film_retry_notes(sub, add, sd, seed(vd))
            if pq: _film_split_notes(sub, run, step, snotes)
            return _film_checked(run, step, res, sub), sent
        if kind == "join":   # the parts become the beat's clip through the movie stitcher
            b = run["beats"][i]; files = [p.get("video") for p in b.get("parts") or []]
            if not files or not all(filmrun._have(f) for f in files): raise ValueError("a part of this beat has no clip")
            req = StitchReq(files=files, title=f"{run.get('title') or 'Film'}: beat {i + 1}", job=sub, stack=run.get("stack"))
            return _film_body(film_stitch(req, request=caller)), None
        if kind == "sfx":
            b = run["beats"][i]
            req = AudioReq(file=b["video"], prompt=b.get("motion") or b.get("prompt") or "", job=sub, stack=run.get("stack"))
            return _film_body(audio(req, request=caller)), None
        files, trims = filmrun.stitch_inputs(run)
        req = StitchReq(files=files, title=run.get("title") or "", job=sub, trims=trims if any(trims) else None, stack=run.get("stack"))
        return _film_body(film_stitch(req, request=caller)), None
    finally:
        if run.get("kind") == "adjust":   # Task 7: what the adjustment changed, in this step job's sent.notes
            for n in filmrun.adjust_notes(run, step): _job_note(sub, n)
        _LIB_PARENT.pop(sub, None)

def _film_pair(run, steps):
    """OMT_TWO_CLIPS: the next two whole-beat FastPAN2 clips of different beats, when there are two cards; else None."""
    if not os.environ.get("OMT_GPU_SPLIT") or steps[0][0] != "vid": return None
    md = MODEL_BY_ID.get((((run.get("route") or {}).get("video")) or {}).get("model_id") or "") or {}
    if md.get("backend") != "pan2": return None
    nx = next((x for x in steps[1:] if x[0] == "vid" and x[1] != steps[0][1]), None)
    return [steps[0], nx] if nx else None

def _film_two(rid, jid, run, pair, left):
    """Render two clip steps side by side (one per card), then record each exactly as the one-step loop does. True = cancelled."""
    _film_job_set(jid, phase=filmrun.step_label(run, pair[0]) + " + beat " + str(pair[1][1] + 1), step=run["done_steps"], total=run["done_steps"] + left)
    for st in pair: FILM.beat_running(rid, st[1], st)
    out = [None, None]
    def go(n):
        r = FILM.get(rid)
        try: body, sent = _film_step(r, pair[n]); out[n] = (body, sent, None, r.get("step_job"))
        except Exception as e: traceback.print_exc(); out[n] = ({}, None, f"{type(e).__name__}: {e}", r.get("step_job"))
    ts = [threading.Thread(target=go, args=(n,), daemon=True) for n in (0, 1)]
    for t in ts: t.start()
    for t in ts: t.join()
    cancelled = False
    for st, (body, sent, err, sj) in zip(pair, out):
        ok = err is None and bool(body.get("ok")) and bool(body.get("file"))
        if not ok:
            err = err or str(body.get("error") or "the step failed")
            if FILM.get(rid)["cancel"] or jid in _CANCEL: FILM.step_cancelled(rid, st); cancelled = True; continue
            FILM.step_failed(rid, st, err, job=sj)
            _event(f"film run: {filmrun.step_label(run, st)[6:]} FAILED: {err}", "warn", jid, quotes_prompt=True)
        else:
            done = FILM.step_ok(rid, st, body["file"], sent, checks=body.get("_checks"), split=body.get("split"), job=sj)
            oc = done.get("check_outcome")
            if oc in ("retry", "attention"):
                _event(f"film run: beat {st[1] + 1}: a check missed: " + ("rendering it once more" if oc == "retry" else "marked: needs you"), "warn", jid)
    return cancelled

def _film_sweep():
    """Queued runs cancelled from the Running page / activity bar end at once (they never started)."""
    for r in FILM.all():
        if r["status"] == "queued" and r["job"] in _CANCEL:
            FILM.request_cancel(r["id"]); _job_close(r["job"], False)

def _film_execute(rid):
    with FILM.cond:   # the POST that made the run registers its job under this lock
        run = FILM.start(rid); jid = run["job"]
        if run["status"] not in filmrun.ACTIVE:   # cancelled between being picked and starting: nothing to do
            if _JOBS.get(jid, {}).get("status") == "running": _CANCEL.add(jid); _job_close(jid, False)
            return
        if _JOBS.get(jid, {}).get("status") != "running": _film_job_open(run)
    _event(f"film run {rid} started: {len(run['beats'])} beats, {run['only']}" + (", then the movie" if run["make_movie"] else ""), "info", jid)
    if not run.get("done_steps"):
        for m in filmrun.split_skips(run): _event("film run: " + m, "warn", jid)
    cancelled = False; crash = None
    try:
        while True:
            _film_sweep()
            run = FILM.get(rid)
            if run["cancel"] or jid in _CANCEL: cancelled = True; break
            steps = filmrun.plan(run)
            if not steps: break
            step = steps[0]
            pair = _film_pair(run, steps)   # OMT_TWO_CLIPS
            if pair:
                if _film_two(rid, jid, run, pair, len(steps)): cancelled = True; break
                time.sleep(FILM_STEP_GAP); continue
            _film_job_set(jid, phase=filmrun.step_label(run, step), step=run["done_steps"], total=run["done_steps"] + len(steps))
            FILM.beat_running(rid, step[1], step)
            body, sent, err = {}, None, None
            try: body, sent = _film_step(run, step)
            except Exception as e: traceback.print_exc(); err = f"{type(e).__name__}: {e}"
            ok = err is None and bool(body.get("ok")) and bool(body.get("file"))
            if not ok:
                err = err or str(body.get("error") or "the step failed")
                if FILM.get(rid)["cancel"] or jid in _CANCEL: FILM.step_cancelled(rid, step); cancelled = True; break
                FILM.step_failed(rid, step, err, job=run.get("step_job"))
                _event(f"film run: {filmrun.step_label(run, step)[6:]} FAILED: {err}", "warn", jid, quotes_prompt=True)
            else:
                done = FILM.step_ok(rid, step, body["file"], sent, checks=body.get("_checks"), split=body.get("split"), job=run.get("step_job"))
                oc = done.get("check_outcome")
                if oc in ("retry", "attention"):
                    _event(f"film run: beat {step[1] + 1}: a check missed: " + ("rendering it once more" if oc == "retry" else "marked: needs you"), "warn", jid)
            time.sleep(FILM_STEP_GAP)
    except Exception as e:
        traceback.print_exc(); crash = f"{type(e).__name__}: {e}"
    finally:   # whatever happens (even a failed save), the umbrella job is closed and never left "running"
        status, err, movie = "error", crash, None
        try:
            run = FILM.finish(rid, cancelled=cancelled, error=crash)
            status, err, movie = run["status"], run["error"], run.get("movie")
        except Exception as e:
            traceback.print_exc(); err = f"the run could not be saved: {type(e).__name__}: {e}"
            _event("film run: saving the run FAILED: " + err, "error", jid)
        if status == "cancelled": _CANCEL.add(jid)
        _job_close(jid, status == "done", err, file=movie)

def _film_worker():
    while True:
        try:
            _film_sweep()
            run = FILM.wait_runnable(timeout=20)
            if run: _film_execute(run["id"])
        except Exception:
            traceback.print_exc(); time.sleep(5)

def _film_visible(run, request):
    """The hidden-stack rule for runs (filmrun.run_visible, unit-tested there): its stack, and every file it names --
    cast, lock looks, outputs, rejected / checked outputs, anchors, parts, history, the patch look."""
    return filmrun.run_visible(run, stacks.unlocked(request))

def _step_secs(run):
    """What each kind of film step takes: measured on this box with the run's models, else the defaults."""
    return {**filmrun.ADJUST_SECONDS, **{k: v for k, v in _adjust_secs(run).items() if v}}

def _film_left(jid):
    """Seconds a film run still needs, by the id of its job; None when nothing is known yet."""
    run = FILM.get(jid[5:]); return filmrun.eta_s(run, secs=_step_secs(run)) if run else None

def _film_public(run):
    p = filmrun.public(run, _step_secs(run))
    j = _JOBS.get(run["job"]) or {}
    if run["status"] in filmrun.ACTIVE: p["phase"] = j.get("phase")
    return p

class FilmRunReq(BaseModel):
    beats: list
    route: dict = {}
    cast: list = []
    stack: str|None = None
    title: str = ""
    make_movie: bool = False
    only: str = "all"
    stitch_partial: bool = False
    force: bool = False
    lock: dict|str|None = None   # a Cast Lock run id, or a lock record: each beat's still / clip gets its state looks
    splits: list|None = None     # beats to split (indexes); None = the lock run's accepted split flags
    lock_id: str|None = None     # with a lock record (swapped looks): the lock run it came from, for its split flags

def _film_inputs(r, request):
    """The checks a film run and a chained one (lock -> movie) share: (cast, route, sound) or the refusal to return."""
    if r.only not in filmrun.ONLY: return {"ok": False, "error": "only must be images, videos or all"}
    try:
        cast = _visible_files([c for c in r.cast if c], request, _JOIN_IMG, "the cast must be pictures")[:_LIB_REFS_MAX]
        refs = []
        for k, b in enumerate(r.beats):
            if not isinstance(b, dict): raise _FileErr(f"beat {k + 1} is not a beat")
            for f in ("image", "video"):
                v = str(b.get(f) or "").strip()
                if v and not v.startswith("/out/"): raise _FileErr(f"beat {k + 1}'s {'still' if f == 'image' else 'clip'} is saved only on this device")
                if v: refs.append(v)
        _visible_files(refs, request)
    except _FileErr as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=404)
    rt = dict(r.route or {}); im = rt.get("image") or {}; vd = rt.get("video") or {}
    if r.only in ("images", "all") and not MODEL_BY_ID.get(im.get("model_id") or ""): return {"ok": False, "error": "pick an image generator"}
    if r.only in ("videos", "all") and not (vd.get("model_id") or vd.get("repo_id")): return {"ok": False, "error": "pick a video generator"}
    sound = bool(rt.get("sound")) and vd.get("model_id") not in HAS_SOUND   # the sound pass only where the clip model is silent
    return cast, rt, sound

@app.post("/api/film/run")
def film_run(r: FilmRunReq, request: Request):
    bad = _stack_refused(r.stack, request)
    if bad: return bad
    try:   # written beats come back as prompt_ref / motion_ref (hidden prompts); typed ones as text. A lock record may carry must_show_ref.
        promptrefs.resolve_beats(r.beats)
        if isinstance(r.lock, dict): promptrefs.resolve_plan(r.lock)
    except KeyError as e: return JSONResponse({"ok": False, "error": promptrefs.why(e)}, status_code=410)
    chk = _film_inputs(r, request)
    if not isinstance(chk, tuple): return chk
    cast, rt, sound = chk
    lk = None; flag_run = None
    if r.lock:
        if isinstance(r.lock, str):
            lr = FILM.get(r.lock)
            if not lr or lr.get("kind") != "lock" or not _film_visible(lr, request):
                return JSONResponse({"ok": False, "error": "no such cast lock"}, status_code=404)
            why = castlock.lock_refusal(lr)
            if why: return {"ok": False, "error": why}
            lk = filmrun.keep_must_show(castlock.film_lock(lr.get("lock")), lr.get("lock"))
            flag_run = lr   # its split flags, accepted (or defaulted) in the lock review
        else:
            lk = filmrun.keep_must_show(castlock.film_lock(r.lock), r.lock if isinstance(r.lock, dict) else None)
            if r.lock_id: flag_run = _lock_get(r.lock_id, request)
            if flag_run:   # a swapped record from a page that reads with prompts hidden has blank must_show: the lock run's own, page's text first
                filmrun.keep_must_show(lk, flag_run.get("lock")); filmrun.keep_must_show(lk, r.lock if isinstance(r.lock, dict) else None)
        lerr = castlock.lock_errors(lk)
        if lerr: return {"ok": False, "error": "the cast lock does not fit this film: " + "; ".join(lerr[:4]), "errors": lerr}
        try: _visible_files(castlock.lock_files(lk), request, _JOIN_IMG, "a cast lock look must be a picture")
        except _FileErr as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=404)
    splits, snote = filmrun.splits_from(r.lock or None, flag_run, r.splits)
    un = {sid: stacks.STORE.pin_ver(sid) for sid in stacks.unlocked(request)}
    with FILM.cond:
        flags = (flag_run or {}).get("flags") if flag_run else (r.lock.get("flags") if isinstance(r.lock, dict) else None)   # Task 8
        try: run = FILM.create(r.beats, rt, cast, only=r.only, make_movie=r.make_movie, stack=r.stack, title=r.title,
                               stitch_partial=r.stitch_partial, force=r.force, sound=sound, unlocked=un, lock=lk, splits=splits,
                               flags=flags)
        except ValueError as e: return {"ok": False, "error": str(e)}
        _film_job_open(run)
    if snote: _event("film run: " + snote, "warn", run["job"])
    pub = _film_public(run)
    if privacy.hiding(request): pub = filmrun.redact_run(pub)
    return {"ok": True, "run": pub, "ahead": len(FILM.queued_ahead(run["id"]))}

@app.get("/api/film/runs")
def film_runs(request: Request, active: int = 0):
    out = [_film_public(x) for x in FILM.all() if _film_visible(x, request) and (not active or x["status"] in filmrun.ACTIVE)]
    if privacy.hiding(request): out = [filmrun.redact_run(x) for x in out]
    return {"runs": list(reversed(out))}

@app.get("/api/film/runs/{rid}")
def film_run_get(rid: str, request: Request):
    x = FILM.get(rid)
    if not x or not _film_visible(x, request): return JSONResponse({"ok": False, "error": "no such run"}, status_code=404)
    pub = _film_public(x)
    if privacy.hiding(request): pub = filmrun.redact_run(pub)
    return {"ok": True, "run": pub}

@app.post("/api/film/runs/{rid}/cancel")
def film_run_cancel(rid: str, request: Request):
    x = FILM.get(rid)
    if not x or not _film_visible(x, request): return JSONResponse({"ok": False, "error": "no such run"}, status_code=404)
    if x["status"] not in filmrun.ACTIVE: return {"ok": False, "error": "that run is not going"}
    x, was_running = FILM.request_cancel(rid)
    job_cancel(x["job"])   # the Running page's cancel path: stops the step that is rendering now
    if not was_running: _job_close(x["job"], False)
    pub = _film_public(FILM.get(rid))
    if privacy.hiding(request): pub = filmrun.redact_run(pub)
    return {"ok": True, "run": pub}

@app.post("/api/film/runs/{rid}/retry")
def film_run_retry(rid: str, request: Request):
    x = FILM.get(rid)
    if not x or not _film_visible(x, request): return JSONResponse({"ok": False, "error": "no such run"}, status_code=404)
    un = {sid: stacks.STORE.pin_ver(sid) for sid in stacks.unlocked(request)}
    with FILM.cond:
        if FILM.get(rid)["status"] in filmrun.ACTIVE: return {"ok": False, "error": "this run is still going"}
        try:
            if un: FILM.update(rid, lambda z: z["unlocked"].update(un))
            x = FILM.retry(rid)
        except ValueError as e: return {"ok": False, "error": str(e)}
        _film_job_open(x)
    pub = _film_public(x)
    if privacy.hiding(request): pub = filmrun.redact_run(pub)
    return {"ok": True, "run": pub}

class FilmAdjustReq(BaseModel):
    beat: int
    action: str
    state: str|None = None
    confirm: bool = False
    person: int|None = None   # Patch: which cast member (cast index) changes state, when more than one in the beat could

def _adjust_secs(run):
    """Seconds per step for an adjustment's estimate: medians of finished jobs of the run's own models (else the defaults)."""
    with _JOBS_LOCK: js = [dict(j) for j in _JOBS.values()]
    rt = (run or {}).get("route") or {}
    im = filmrun.measured_seconds(js, "image", (rt.get("image") or {}).get("model_id"))
    vd = filmrun.measured_seconds(js, "video", (rt.get("video") or {}).get("model_id"))
    return {"img": im, "anchor": im, "vid": vd, "part": vd, "patchlook": castlock.measured_render_seconds(js)}

def _adjust_descs(run):
    """(cast_index, state) -> outfit words from the cast lock run the film came from (a film's own lock keeps no descs)."""
    lr = FILM.get(run.get("lock_id")) if run.get("lock_id") else None
    if not lr or lr.get("kind") != "lock": return {}
    return {(lk.get("cast_index"), lk.get("state")): lk.get("desc") or "" for lk in lr.get("beats") or [] if isinstance(lk, dict)}

_NOBODY = types.SimpleNamespace(cookies={})   # a caller without the unlock cookie: the hidden-stack rule for event lines

@app.post("/api/film/runs/{rid}/adjust")
def film_run_adjust(rid: str, r: FilmAdjustReq, request: Request):
    """Try again / Split beat / Patch this beat (design 8). confirm false: the estimate, nothing queued. confirm true: an
    adjust run queued behind the film run (by seq; it never edits the running plan) and an adjustments[] entry on it.
    404 exactly when the film run is hidden from the caller (the same answer as a missing run)."""
    un = {sid: stacks.STORE.pin_ver(sid) for sid in stacks.unlocked(request)}
    x = FILM.get(rid)
    secs = _adjust_secs(x) if x else None
    with FILM.cond:
        code, out, run = filmrun.adjust_request(FILM, rid, r.model_dump(), lambda z: _film_visible(z, request), unlocked=un,
                                                secs=secs, descs=_adjust_descs)
        if run:
            _film_job_open(run); out["run"] = _film_public(FILM.get(run["id"]) or run)
            if privacy.hiding(request): out["run"] = filmrun.redact_run(out["run"])
    if run:
        eline = out["estimate"]["text"]   # the estimate line names the action and counts, never a prompt
        _event(f"film run {rid}: adjustment {run['id']} queued: " + eline, "info", run["job"])
        if not _film_visible(run, _NOBODY):   # notes can name people and quote the change: hidden runs keep them on the run only
            _event(f"film run {rid}: adjustment {run['id']}: what it changes is recorded on the run", "info", run["job"])
        else:
            for n in run.get("adjust_notes") or []: _event(f"film run {rid}: adjustment {run['id']}: {n}", "info", run["job"], quotes_prompt=True)
    return out if code == 200 else JSONResponse(out, status_code=code)

class FilmLabelReq(BaseModel):
    prompt: str = ""
    prompt_ref: str|None = None   # hidden prompts: a written beat prompt held on the server; the labelled one goes back as a ref
    model_id: str|None = None
    cast: int = 0
    what: str = "image"
    names: list|None = None

@app.post("/api/film/label")
def film_label(r: FilmLabelReq, request: Request = None):
    """The reference legend a single-beat render uses: the same helper as a server film run. A prompt_ref in, or prompts
    hidden: the labelled prompt goes back as prompt_ref; plain text both ways otherwise."""
    try: promptrefs.resolve_obj(r)
    except KeyError as e: return JSONResponse({"ok": False, "error": promptrefs.why(e)}, status_code=410)
    hide = request is not None and privacy.hiding(request)
    md = MODEL_BY_ID.get(r.model_id or "") or {}; k = filmrun.ref_kind(md)
    roles = filmrun.ref_roles(md, max(0, min(int(r.cast or 0), _LIB_REFS_MAX)), "video" if r.what == "video" else "image", r.names)
    if not _wp.setting("ref_legend"): return {"ok": True, **promptrefs.hold(r.prompt, hide), "legend": "", "roles": roles, "off": True}
    return {"ok": True, **promptrefs.hold(filmrun.label_refs(r.prompt, roles, k), hide), "legend": filmrun.legend(roles, k), "roles": roles}

# ---- Cast Lock: the cast's looks per state (turnarounds and beat patches), made as one server run on the film queue ----
LOCK_STEPS = 30; LOCK_GUIDANCE = 3.0   # the Library makers' edit settings for qwen-mzqv-v4 (blank negative turns true CFG on)

LOCK_PROMPT = ("You plan the looks of a film's cast. Each person appears in the story in one or more states: what they wear, how "
            "undressed they are, and in nude or pants-down states whether the penis is flaccid, semi-erect or erect. Look at the "
            "cast pictures, read the idea and the beats, and decide for each person the SMALLEST set of states the story needs, "
            "and which state each person is in during each beat.\n"
            "Rules:\n- " + castlock.vocabulary_text() + "\n"
            "- Make a state only when the story needs it. A person who never undresses gets one state. Reuse a state in every "
            "beat where it matches; never two states that mean the same.\n"
            f"- At most {castlock.STATES_MAX} states per person.\n"
            "- desc: for clothed, underwear and shirt_off states, the outfit in a few words (from the cast picture or the "
            "story). For pants_down states: the bottoms pulled down, then ';', then what is still worn on top (for example: "
            "blue shorts; white t-shirt still on). For nude states leave it empty.\n"
            "- In every beat, features lists every cast_index that appears in it, and uses gives exactly one state for each of them.\n"
            "- Every state is used by at least one beat.\n"
            "- must_show: one short sentence per beat: who does what, in which state, and the camera.\n"
            "- needs_views: true only for a state the beats show from the back or the side.\n"
            "- Every person named in any beat must appear in characters with at least one state.")
LOCK_TAIL = ('Reply with ONLY a JSON object, no markdown: {"characters": [{"cast_index": 0, "name": "...", "states": [{"id": '
            '"clothed", "label": "clothed", "desc": "grey t-shirt and denim shorts", "needs_views": false}]}], "beats": [{"beat": 0, '
            '"features": [0], "uses": [{"cast_index": 0, "state": "clothed"}], "must_show": "..."}]}')
try: _wp.register("castlock.analyse", "Cast Lock analyser", "Film: Cast Lock (plans each person's looks and which look each beat uses)",
                  LOCK_PROMPT, area="Film")
except Exception as _e: print("[castlock] writer prompt not registered:", _e)
LOCK_SYS = LOCK_PROMPT + "\n" + _wp.floor() + LOCK_TAIL   # the built-in prompt as sent (the editable one may differ)

def _lock_sys():
    """The planner's system prompt: the active (editable) prompt + the locked safety floor + the reply contract."""
    try: return _wp.system("castlock.analyse", LOCK_PROMPT, tail=LOCK_TAIL)
    except Exception: return LOCK_PROMPT + "\n" + _wp.floor() + LOCK_TAIL

def _lock_cast_files(cast, request=None):
    """(file names, labels) with positions kept: cast_index = slot. An empty slot is refused (it would shift every later
    person's index); with a request, each slot must be a picture the caller may see. Raises _FileErr."""
    files, names = _lock_cast(cast)
    try: castlock.cast_slots(files)
    except ValueError as e: raise _FileErr(str(e)) from None
    if request is not None: files = [_visible_files([f], request, _JOIN_IMG, "the cast must be pictures")[0] for f in files]
    else: files = [os.path.basename(f.split("?")[0]) for f in files]
    return files, names

def _lock_cast(cast):
    """[{label, file}] or ["file"] -> (file names, labels), at most 4 people, in cast order (cast_index)."""
    files, names = [], []
    for c in list(cast or [])[:castlock.CAST_MAX]:
        if isinstance(c, dict): files.append(str(c.get("file") or "")); names.append(re.sub(r"\s+", " ", str(c.get("label") or "")).strip()[:40])
        else: files.append(str(c or "")); names.append("")
    return files, names

def _lock_beats(beats):
    return [b if isinstance(b, dict) else {"prompt": str(b or "")} for b in list(beats or [])[:filmrun.BEATS_MAX]]

def _lock_texts(beats): return [f"{b.get('prompt') or ''} {b.get('motion') or ''}".strip() for b in beats]

def _lock_names(plan, names):
    for c in plan["characters"]:   # the user's own cast labels win over the writer's names
        ci = c.get("cast_index")
        if isinstance(ci, int) and not isinstance(ci, bool) and 0 <= ci < len(names) and names[ci]: c["name"] = names[ci]
    return plan

def _lock_render_s():
    with _JOBS_LOCK: js = [dict(j) for j in _JOBS.values()]
    return castlock.measured_render_seconds(js)

class LockAnalyseReq(BaseModel):
    idea: str = ""
    beats: list = []          # [{prompt, motion}] in film order (numbered from 0)
    cast: list = []           # [{label, file}] in cast order: cast_index = position
    full_views: bool = False  # the "full 4-angle" toggle, for the estimate
    stack: str|None = None    # the film's stack: a hidden one keeps this job's prompt and events hidden
    job: str|None = None

@app.post("/api/film/lock/analyse")
@_tracked("write")
def film_lock_analyse(r: LockAnalyseReq, request: Request = None):
    """The writer reads the idea, the beats and the cast pictures and plans the looks. The plan is validated here, not
    trusted: one retry with the errors, then one state per person. Returns the plan, the estimate and the review flags."""
    bad = _stack_refused(r.stack, request)
    if bad: return bad
    if not [f for f in _lock_cast(r.cast)[0] if f.strip()]: return {"ok": False, "error": "the cast is empty: add 1 to 4 people first"}
    try: files, names = _lock_cast_files(r.cast, request)
    except _FileErr as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=404)
    jstack, blank = castlock.analyse_job_stack(r.stack, files, stacks.STORE.hidden_ids_for)
    if jstack and r.job:   # a hidden cast hides this job's prompt and events from anyone who has not unlocked it
        with _JOBS_LOCK:
            j = _JOBS.get(r.job)
            if j: j["stack"] = jstack
            if j and blank: j["prompt"] = ""
            _jobs_save()
    beats = _lock_beats(r.beats)
    if not beats: return {"ok": False, "error": "no beats to plan"}
    n, texts = len(beats), _lock_texts(beats)
    user = (f"Idea: {(r.idea or '').strip() or '(none)'}\n\nCast (cast_index: name):\n"
            + "\n".join(f"{i}: {names[i] or 'no name; ' + filmrun.cast_roles(i + 1)[i]}" for i in range(len(files)))
            + f"\n\nBeats ({n}, numbered from 0):\n"
            + "\n".join(f"{i}: {b.get('prompt') or ''}" + (f" | motion: {b['motion']}" if b.get("motion") else "") for i, b in enumerate(beats)))
    imgs = [(f"Cast picture for cast_index {i}" + (f" ({names[i]})" if names[i] else ""), "/out/" + f) for i, f in enumerate(files)]
    plan, errors, saw, note = None, [], False, None
    mt = min(12000, 1500 + 300 * n)   # room for the whole plan: grows with the beats
    try:
        for attempt in range(2):   # at most 2 writer calls in all (an unreadable reply counts as one)
            u = user if not errors else user + "\n\nYour last plan was rejected: " + "; ".join(errors[-1][:12]) + ". Fix exactly these problems."
            try: raw, saw = _writer_obj(_lock_sys(), u, 0.4, images=imgs, max_tokens=mt, tries=1, job=r.job)
            except ValueError as e: errors.append([str(e)]); continue
            cand = _lock_names(castlock.normalise(raw, n, names), names)
            errs = castlock.validate(cand, n, len(files), texts, names)
            if not errs: plan = cand; break
            errors.append(errs); _event(f"cast lock: the writer's plan was rejected (attempt {attempt + 1}): " + "; ".join(errs[:4]), "warn", r.job, quotes_prompt=True)
    except urllib.error.URLError: note = "the writer (chat machine) is asleep or unreachable"
    except Exception as e: traceback.print_exc(); note = privacy.scrub_error(f"the writer failed: {type(e).__name__}: {e}", request, r.idea, r.beats)
    fallback = plan is None
    if fallback:
        plan = castlock.fallback_plan(n, names, texts)
        note = (note or "the writer's plan failed the checks twice") + ": using one look per person (as shown in the cast picture)"
    castlock.assign_kinds(plan)
    plan["fingerprint"] = castlock.fingerprint(files, beats, r.idea, plan)
    flags = castlock.flags(plan, files, texts, have_file=lambda f: os.path.isfile(os.path.join(OUT_DIR, f)))
    hide = request is not None and privacy.hiding(request)   # the plan's desc / change / must_show feed the look prompts: refs while hiding
    return {"ok": True, "prompts": [] if hide else castlock.look_prompts(plan, files, r.full_views),
            "plan": promptrefs.hold_plan(castlock.public_plan(plan), hide), "estimate": castlock.estimate(plan, r.full_views, _lock_render_s(), flags=flags),
            "flags": flags, "fallback": fallback, "note": note, "vision": saw,
            "errors": promptrefs.plan_errors(errors) if hide else [[privacy.scrub_error(m, request, r.idea, r.beats) for m in errs] for errs in errors]}

class LockRunReq(BaseModel):
    plan: dict
    cast: list = []           # [{label, file}] in cast order, as for analyse
    stack: str|None = None
    full_views: bool = False
    decisions: dict = {}      # {flag id: true (accept) | false (decline)}; a flag left out takes its default
    idea: str = ""
    beats: list = []          # the beats the plan was made for (staleness); empty = keep the plan's own fingerprint
    previous: str|None = None # an earlier lock run: looks whose inputs are unchanged are reused, not rendered again
    title: str = ""
    then: dict|None = None    # a film run body (as for /api/film/run, no lock): the server starts it when this lock finishes done

def _then_body(raw, stack, request, lock=None):
    """(the film body a lock run keeps for its chain, None) or (None, the refusal to return): filmrun.then_body with this
    server's FilmRunReq, _film_inputs and _lock_cast_files. The body's `idea` and `lock_cast` are kept so the chain can
    check the lock is not stale; lock (for /then): refuse a body that no longer fits the running lock's plan."""
    return filmrun.then_body(raw, stack, lambda d: FilmRunReq(**d), lambda f: _film_inputs(f, request),
                             lambda c: _lock_cast_files(c, request)[0], lock=lock)

@app.post("/api/film/lock/run")
def film_lock_run(r: LockRunReq, request: Request):
    """Freeze the plan (finalized_at, flags accepted / declined) and make every look as one server run."""
    bad = _stack_refused(r.stack, request)
    if bad: return bad
    try: files, names = _lock_cast_files(r.cast, request)
    except _FileErr as e: return JSONResponse({"ok": False, "error": str(e)}, status_code=404)
    try:   # hidden prompts: the analysed plan, the beats and the chained movie come back with references
        promptrefs.resolve_plan(r.plan); promptrefs.resolve_beats(r.beats); _resolve_then(r.then)
    except KeyError as e: return JSONResponse({"ok": False, "error": promptrefs.why(e)}, status_code=410)
    raw = r.plan if isinstance(r.plan, dict) else {}
    beats = _lock_beats(r.beats); n = len(raw.get("beats") or [])
    if beats and len(beats) != n: return {"ok": False, "error": f"the plan has {n} beats but {len(beats)} were sent"}
    texts = _lock_texts(beats) if beats else None
    plan = _lock_names(castlock.normalise(raw, n, names), names)
    errs = castlock.validate(plan, n, len(files), texts, names)
    if errs:   # validate() quotes the states' desc (the look prompts' words): neutral text while prompts are hidden
        if privacy.hiding(request):
            msg = f"the plan is not valid ({len(errs)} problem{'s' if len(errs) != 1 else ''})"
            return {"ok": False, "error": msg, "errors": [msg]}
        return {"ok": False, "error": "the plan is not valid: " + "; ".join(errs[:6]), "errors": errs}
    castlock.assign_kinds(plan)
    offered = castlock.flags(plan, files, texts, have_file=lambda f: os.path.isfile(os.path.join(OUT_DIR, f)))
    applied = castlock.apply_decisions(plan, offered, r.decisions or {})
    plan["fingerprint"] = castlock.fingerprint(files, beats, r.idea, plan) if beats else (raw.get("fingerprint") or castlock.fingerprint(files, [], r.idea, plan))
    looks = castlock.looks_from_plan(plan, files, r.full_views)
    prev = FILM.get(r.previous) if r.previous else None
    if prev and (prev.get("kind") != "lock" or not _film_visible(prev, request)): prev = None
    reused = castlock.reuse_from(prev, looks, r.full_views)
    lock = castlock.public_plan(plan)
    castlock.sync_lock_files({"beats": looks, "lock": lock})
    done = {(lk["cast_index"], lk["state"]) for lk in looks if lk.get("reused")}
    est = castlock.estimate(plan, r.full_views, _lock_render_s(), have=lambda ci, sid: (ci, sid) in done, flags=applied)
    then = None
    if r.then is not None:
        then, bad = _then_body(r.then, r.stack, request, lock=lock)   # Task F: the movie must fit the plan being locked
        if bad: return bad
    un = {sid: stacks.STORE.pin_ver(sid) for sid in stacks.unlocked(request)}
    with FILM.cond:
        try: run = FILM.create_lock(looks, lock, files, stack=r.stack, title=r.title or "Cast lock", unlocked=un, flags=applied,
                                    finalized_at=time.time(), full_views=bool(r.full_views), reused=reused, estimate=est,
                                    previous=prev["id"] if prev else None, adjustments=[], then=then)
        except ValueError as e: return {"ok": False, "error": str(e)}
        if run["status"] in filmrun.ACTIVE: _film_job_open(run)
    out = {"ok": True, "run": _film_public(run), "lock": castlock.lock_record(run), "estimate": est,
           "ahead": len(FILM.queued_ahead(run["id"])) if run["status"] in filmrun.ACTIVE else 0}
    return filmrun.redact_lock_out(out) if privacy.hiding(request) else out

def _lock_get(rid, request):
    x = FILM.get(rid)
    if not x or x.get("kind") != "lock" or not _film_visible(x, request): return None
    return x

def _lock_out(x):
    lk = castlock.lock_record(x)
    return {"ok": True, "id": x["id"], "status": x["status"], "lock": lk, "stale": bool(lk.get("stale")),
            "changed": x.get("changed"), "redo": x.get("redo") or [], "reanalyse": bool(x.get("reanalyse")),
            "flags": x.get("flags") or [], "finalized_at": x.get("finalized_at"), "estimate": x.get("estimate"), "run": _film_public(x),
            "then_run": x.get("then_run"), "then_skipped": x.get("then_skipped"),
            "then_pending": bool(x.get("then")) and not x.get("then_run") and not x.get("then_skipped")}

@app.get("/api/film/lock/{rid}")
def film_lock_get(rid: str, request: Request):
    x = _lock_get(rid, request)
    if not x: return JSONResponse({"ok": False, "error": "no such cast lock"}, status_code=404)
    out = _lock_out(x)
    return filmrun.redact_lock_out(out) if privacy.hiding(request) else out

class LockCheckReq(BaseModel):
    idea: str = ""
    beats: list = []
    cast: list = []
    uses: list|None = None    # the beats' current uses, if the user swapped a state chip

@app.post("/api/film/lock/{rid}/check")
def film_lock_check(rid: str, r: LockCheckReq, request: Request):
    """Is the lock stale for the film as this device has it now? Computed for the caller only: nothing is written to the
    run record (two devices with different film states must not overwrite each other)."""
    x = _lock_get(rid, request)
    if not x: return JSONResponse({"ok": False, "error": "no such cast lock"}, status_code=404)
    try: promptrefs.resolve_beats(r.beats)   # refs -> text, so the fingerprint matches the one made from the real text
    except KeyError as e: return JSONResponse({"ok": False, "error": promptrefs.why(e)}, status_code=410)
    try: files, _ = _lock_cast_files(r.cast)   # same per-slot rule as analyse and run, so the fingerprints agree
    except _FileErr as e: return {"ok": False, "error": str(e)}
    st = castlock.staleness(x.get("lock"), files, _lock_beats(r.beats), r.idea, r.uses)
    out = _lock_out(x)
    out["lock"]["stale"] = st["stale"]
    out.update(stale=st["stale"], changed=st["changed"], redo=st["redo"], reanalyse=st["reanalyse"])
    return filmrun.redact_lock_out(out) if privacy.hiding(request) else out

class ThenReq(BaseModel):
    then: dict

@app.post("/api/film/lock/{rid}/then")
def film_lock_then(rid: str, r: ThenReq, request: Request):
    """Ask a lock that is still going to start the movie when it finishes (the page pressed Make the movie while it ran)."""
    x = _lock_get(rid, request)
    if not x: return JSONResponse({"ok": False, "error": "no such cast lock"}, status_code=404)
    try: _resolve_then(r.then)   # the movie's written beats come back as references while prompts are hidden
    except KeyError as e: return JSONResponse({"ok": False, "error": promptrefs.why(e)}, status_code=410)
    then, bad = _then_body(r.then, x.get("stack"), request, lock=x.get("lock") or {})   # Task F: refused when the beats no longer fit the plan
    if bad: return bad
    try: x = FILM.set_then(rid, then)
    except ValueError as e: return {"ok": False, "error": str(e)}
    _event(f"film run: cast lock {rid}: the movie will start when it finishes", "info", x["job"])
    out = _lock_out(x)
    return filmrun.redact_lock_out(out) if privacy.hiding(request) else out

def _film_on_chain(lock, film, msg, level, notes=()):
    """A finished lock started its film run, or could not: both runs say so in the event log (and the Activity page).
    Lock order: this runs inside the run store's RLock and _film_job_open then takes _JOBS_LOCK, so the order is always
    store lock -> _JOBS_LOCK. Nothing may call FILM while holding _JOBS_LOCK (checked: no code does)."""
    if film: _film_job_open(film)
    _event("film run: " + msg, level, lock["job"])
    if film: _event(f"film run {film['id']}: started by cast lock {lock['id']}: it uses the lock's looks and the splits accepted there", "info", film["job"])
    for n in notes or []: _event(f"film run {film['id'] if film else lock['id']}: {n}", "warn", film["job"] if film else lock["job"])

FILM.on_chain = _film_on_chain

def _film_on_adjust(parent, adj, msg, level):
    """An adjust run ended: applied to its film run, or why not. Both runs say so in the event log. Runs inside the store
    lock (store lock -> _JOBS_LOCK order, as _film_on_chain); messages carry no prompt text or names."""
    _event("film run: " + msg, level, adj["job"])
    if parent: _event(f"film run {parent['id']}: " + msg, level, parent["job"])

FILM.on_adjust = _film_on_adjust
for _rid in FILM.resume_all():   # the server stopped mid-run: carry on from the first beat without output
    _film_job_open(FILM.get(_rid)); _event(f"film run {_rid} resumed after a restart", "warn", "film-" + _rid)
threading.Thread(target=_film_worker, daemon=True, name="film-runs").start()

@app.get("/")
def index(): return FileResponse(os.path.join(FRONT_DIR,"index.html"))
app.mount("/static", StaticFiles(directory=FRONT_DIR), name="static")
# The way back: put the pages a new front end replaces in frontend_old/ and they stay open at /old, on the same server and library.
_OLD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend_old")
if os.path.isfile(os.path.join(_OLD_DIR, "index.html")):
    @app.get("/old")
    def old_index():
        with open(os.path.join(_OLD_DIR, "index.html"), encoding="utf-8") as f: return HTMLResponse(f.read().replace('"/static/', '"/old/static/'), headers={"Cache-Control": "no-cache"})
    app.mount("/old/static", StaticFiles(directory=_OLD_DIR), name="old_static")
_OUT_REAL = os.path.realpath(OUT_DIR)
_OUT_PRIVATE = {os.path.realpath(os.path.join(_OUT_REAL, n)) for n in ("library.jsonl", "jobs.json")}   # index files: they carry the prompts and names of hidden files
@app.api_route("/out/{fn:path}", methods=["GET", "HEAD"])
def out_file(fn: str, request: Request):
    """Same as the old StaticFiles mount (Range, content types), minus dotfiles, the index files and hidden-stack files."""
    parts = [x for x in fn.split("/") if x]
    if not parts or any(x.startswith(".") for x in parts) : return JSONResponse({"error": "not found"}, status_code=404)
    if parts[0] == "trash" and privacy.hiding(request): return JSONResponse({"error": "not found"}, status_code=404)   # trashed files keep their prompts: closed while hidden
    path = os.path.realpath(os.path.join(_OUT_REAL, *parts))
    if os.path.commonpath([path, _OUT_REAL]) != _OUT_REAL or path in _OUT_PRIVATE or not os.path.isfile(path): return JSONResponse({"error": "not found"}, status_code=404)
    name = parts[-1]
    if parts[0] == "thumbs" and name.endswith(".jpg"): name = name[:-4].removesuffix(".big")   # a small copy follows its source file
    if stacks.is_hidden(name, stacks.unlocked(request)): return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(path)


# ---- OMT_GPU_SPLIT: two cards. Writer + image model live on card 0, ComfyUI video + MMAudio on card 1,
# so nothing has to be unloaded to make room for anything else. ----
if os.environ.get("OMT_GPU_SPLIT"):
    comfy_h3.free = lambda: None
    def _writer_unload(): pass
    def _writer_pick(may_evict=True, info=None): return WRITER_MODEL   # the LLM server places it across both cards
