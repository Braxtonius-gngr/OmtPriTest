import io, base64, gc, inspect, json, os, time, traceback, urllib.request, urllib.error, threading
import numpy as np, torch, imageio
from PIL import Image, ImageOps
from fastapi import FastAPI
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from .models import MODELS
from . import comfy_h3

app = FastAPI(title="Open Model Test")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
@app.middleware("http")
async def _no_cache(req, call_next):   # phones cache app.js hard; force revalidation so updates show on reload
    resp = await call_next(req)
    if req.url.path == "/" or req.url.path.startswith("/static"): resp.headers["Cache-Control"] = "no-cache"
    return resp
OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "out"); os.makedirs(OUT_DIR, exist_ok=True)
FRONT_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")
MODEL_BY_ID = {m["id"]: m for m in MODELS}
_cache = {}; _ip_done = set(); _cn_done = set()
_gpu = threading.Lock()  # one GPU job at a time: one model + one generation on the single 48 GB card

def _dtype(s): return {"fp16":torch.float16,"bf16":torch.bfloat16,"fp32":torch.float32}[s]
def _device(s): return torch.device(s) if (torch.cuda.is_available() or s!="cuda") else "cpu"
def _b64(img):
    b=io.BytesIO(); img.convert("RGB").save(b,"PNG")
    return "data:image/png;base64,"+base64.b64encode(b.getvalue()).decode()
def _pil(b64,w,h):
    """Decode a data URL and centre-crop to w x h (keeps aspect; the spec's plain resize stretched it)."""
    im=Image.open(io.BytesIO(base64.b64decode(b64.split(",")[-1]))).convert("RGB")
    return ImageOps.fit(im,(w,h),method=Image.Resampling.LANCZOS)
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
    _cache.clear(); gc.collect()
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

def _load(repo,variant,dt,dev,lora,lscale,ref_mode="none",ip_repo=None,ip_sub=None,cn_repo=None,
          ip_weight=None,ip_enc=None,spec=None):
    spec=spec or {}
    key=(repo,variant,str(dt),str(dev),lora,lscale,ref_mode,ip_repo,ip_sub,cn_repo,ip_weight,ip_enc,spec.get("id"))
    if key in _cache: return _cache[key]
    _evict()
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
        pipe.load_lora_weights(_local(l["repo"]),weight_name=l["weight_name"],adapter_name=l["adapter"],**extra)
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
    pipe=pipe.to(dev); _cache[key]=pipe
    return pipe
# ---- live progress: every pipeline calls scheduler.step once per denoising step (MOSS has no callback
# hook), so wrapping it gives a universal step counter + the current latents for a cheap preview decode.
_prog = {"job": None, "phase": "idle", "step": 0, "total": 0, "preview": None, "t": 0}
PREVIEW_EVERY = 1.0   # seconds between preview decodes (each one costs a small VAE decode)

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
        _prog.update(phase="denoising", step=0, preview=None, t=time.time())
        def step(*a, **k):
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
    _prog.update(job=job, phase="loading", step=0, total=total, preview=None, t=time.time())

def _err(e):
    traceback.print_exc(); _prog.update(phase="error")
    if isinstance(e,torch.OutOfMemoryError): _evict()
    return JSONResponse({"ok":False,"error":f"{type(e).__name__}: {e}"},status_code=500)

# ---- film writer: proxies to the chat LLM on node msi-1 (that machine hibernates when idle) ----
WRITER_URL = "https://deepseek.tail34760a.ts.net/v1/chat/completions"
WRITER_MODEL = "r1-70b"

class WriteReq(BaseModel):
    idea: str
    shots: int = 6

@app.post("/api/write")
def write(r: WriteReq):
    try:
        n = max(1, min(r.shots, 20))
        sys = ("You are a film director. Turn the user's idea into a shot list. "
               "Reply with ONLY a JSON array of objects {\"prompt\": \"...\", \"motion\": \"...\"}, no markdown, no extra text. "
               "\"prompt\" is one detailed visual description of a single camera shot: subject, setting, camera distance and angle, "
               "lighting, mood, style. No dialogue and no camera movement inside prompt. "
               "\"motion\" is one short sentence describing what moves in that shot, for image-to-video generation. "
               f"Exactly {n} shots, in story order, that together tell the idea.")
        req = urllib.request.Request(WRITER_URL, data=json.dumps(dict(
            model=WRITER_MODEL, temperature=0.9, max_tokens=2000,
            messages=[dict(role="system", content=sys), dict(role="user", content=r.idea)])).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as f: data = json.load(f)
        txt = data["choices"][0]["message"]["content"]
        s, e = txt.find("["), txt.rfind("]")
        if s < 0 or e <= s: raise ValueError("no JSON array in the model's answer")
        arr = json.loads(txt[s:e+1])
        shots = [dict(prompt=str(x.get("prompt", "")).strip(), motion=str(x.get("motion", "")).strip()) for x in arr][:n]
        if not any(x["prompt"] for x in shots): raise ValueError("empty shot list")
        return {"ok": True, "shots": shots}
    except urllib.error.URLError:
        return JSONResponse({"ok": False, "error": "writer: chat machine is asleep or unreachable"}, status_code=503)
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"writer: {type(e).__name__}: {e}"}, status_code=500)

# ---- AI rewrite: reshape a rough prompt for the chosen model + goal (same R1-70B chat machine) ----
REWRITE_GOALS = {
    "image": "You rewrite a rough image prompt into one vivid, concrete description for a text-to-image model: subject, appearance, setting, lighting, framing, style. Keep the user's intent and subjects. Add only concrete, observable detail; drop empty words like 'cinematic' or 'masterpiece'.",
    "motion": "You rewrite a rough prompt into a short motion description for an image-to-video model. The starting picture is the first frame, so describe only what CHANGES: one continuous action and any camera movement, in order.",
    "edit": "You rewrite a rough instruction into a precise image-EDIT instruction for a reference-image model. Say exactly what to change and what to keep, concretely, in one or two sentences.",
}

class RewriteReq(BaseModel):
    text: str
    goal: str = "image"
    model_label: str | None = None
    guidance: str | None = None

@app.post("/api/rewrite")
def rewrite(r: RewriteReq):
    try:
        if not (r.text or "").strip(): raise ValueError("no text to rewrite")
        sys = REWRITE_GOALS.get(r.goal, REWRITE_GOALS["image"])
        if r.model_label: sys += f"\nTarget model: {r.model_label}."
        if r.guidance: sys += f"\nHow this model likes prompts: {r.guidance}"
        sys += ("\nNever add anyone underage or of ambiguous age, non-consent, or any real or named public figure. "
                "Output ONLY the rewritten prompt as plain text: no preamble, no quotes, no markdown, no notes.")
        req = urllib.request.Request(WRITER_URL, data=json.dumps(dict(
            model=WRITER_MODEL, temperature=0.7, max_tokens=1200,
            messages=[dict(role="system", content=sys), dict(role="user", content=r.text)])).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as f: data = json.load(f)
        txt = (data["choices"][0]["message"]["content"] or "")
        if "</think>" in txt: txt = txt.split("</think>")[-1]
        txt = txt.strip().strip('"').strip()
        if not txt: raise ValueError("the model returned nothing")
        return {"ok": True, "text": txt}
    except urllib.error.URLError:
        return JSONResponse({"ok": False, "error": "rewrite: chat machine is asleep or unreachable"}, status_code=503)
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"rewrite: {type(e).__name__}: {e}"}, status_code=500)

class ImgReq(BaseModel):
    repo_id:str; prompt:str; model_id:str|None=None
    negative_prompt:str=""; width:int=1024; height:int=1024
    steps:int=30; guidance:float=5.0; seed:int=101
    variant:str|None=None; device:str="cuda"; dtype:str="bf16"
    lora:str|None=None; lora_scale:float|None=None
    init_image:str|None=None; img2img_strength:float=0.5
    reference_images:list=[]; ref_mode:str="none"
    ip_repo:str|None=None; ip_subfolder:str|None=None; ip_scale:float|None=None
    ip_weight:str|None=None; ip_encoder:str|None=None
    pose_image:str|None=None; cn_repo:str|None=None; cn_scale:float=0.8
    job:str|None=None
class VidReq(BaseModel):
    repo_id:str; prompt:str; image:str; model_id:str|None=None
    negative_prompt:str=""; num_frames:int=81; fps:int=16; width:int=1024; height:int=576
    steps:int=30; guidance:float=5.0; seed:int=101
    variant:str|None=None; device:str="cuda"; dtype:str="bf16"
    lora:str|None=None; lora_scale:float|None=None
    job:str|None=None

@app.get("/api/progress")
def progress(): return _prog
@app.get("/api/models")
def models(): return MODELS
@app.post("/api/check")
def check(b:dict):
    p=b.get("prompt",""); req=b.get("required",[]); ban=b.get("banned",[])
    issues=[f"missing:{w}" for w in req if w.lower() not in p.lower()]
    issues+=[f"banned:{w}" for w in ban if w.lower() in p.lower()]
    return {"ok":not issues,"issues":issues}

@app.post("/api/image")
def image(r:ImgReq):
    _gpu.acquire()
    try:
        _begin(r.job,r.steps)
        dev,dt=_device(r.device),_dtype(r.dtype)
        pipe=_load(r.repo_id,r.variant,dt,dev,r.lora,r.lora_scale,r.ref_mode,r.ip_repo,r.ip_subfolder,r.cn_repo,
                   r.ip_weight,r.ip_encoder,_spec(r.model_id,r.repo_id))
        gen=torch.Generator(device=dev).manual_seed(r.seed)
        refs=[_pil(b,r.width,r.height) for b in r.reference_images]
        c=dict(prompt=r.prompt,
               width=r.width, height=r.height, num_inference_steps=r.steps,
               guidance_scale=r.guidance, true_cfg_scale=r.guidance, generator=gen)
        if r.negative_prompt: c["negative_prompt"]=r.negative_prompt  # else keep each pipeline's own default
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
        with _Watch(pipe,r.job,r.height,r.width): img=pipe(**_accepted(pipe,c)).images[0]
        _prog.update(phase="done")
        name=f"img_{int(time.time())}_{r.seed}.png"; img.save(os.path.join(OUT_DIR,name))
        return {"ok":True,"image":_b64(img),"file":name,"seed":r.seed}
    except Exception as e: return _err(e)
    finally: _gpu.release()

# H3 family runs on the ComfyUI box over the tailnet (no diffusers pipeline, no local GPU).
# Private comparison/testing only: H3's community licence excludes the United States.
def _video_comfyui(r, spec):
    try:
        _begin(r.job, r.steps)
        cm = spec.get("comfy") or {}
        name = comfy_h3.upload_image(r.image)
        graph = comfy_h3.h3_graph(cm.get("unet"), bool(cm.get("lora")), name, r.prompt,
                                  r.width, r.height, r.num_frames, r.seed)
        mp4 = comfy_h3.run(graph)
        _prog.update(phase="done")
        fn = f"vid_{int(time.time())}_{r.seed}.mp4"
        with open(os.path.join(OUT_DIR, fn), "wb") as f: f.write(mp4)
        return {"ok": True, "video": "data:video/mp4;base64," + base64.b64encode(mp4).decode(), "file": fn, "seed": r.seed}
    except Exception as e:
        return _err(e)

@app.post("/api/video")
def video(r:VidReq):
    spec=MODEL_BY_ID.get(r.model_id or "")
    if spec and spec.get("backend")=="comfyui":
        return _video_comfyui(r,spec)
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
        with _Watch(pipe,r.job,r.height,r.width): out=pipe(**_accepted(pipe,c))
        pils=_frames_to_pil(out.frames[0])
        name=f"vid_{int(time.time())}_{r.seed}.mp4"; p=_save_video(pils,r.fps,name)
        with open(p,"rb") as f: b64="data:video/mp4;base64,"+base64.b64encode(f.read()).decode()
        _prog.update(phase="done")
        return {"ok":True,"video":b64,"file":name,"seed":r.seed}
    except Exception as e: return _err(e)
    finally: _gpu.release()

from .box import router as _box_router
app.include_router(_box_router)

@app.get("/")
def index(): return FileResponse(os.path.join(FRONT_DIR,"index.html"))
app.mount("/static", StaticFiles(directory=FRONT_DIR), name="static")
app.mount("/out", StaticFiles(directory=OUT_DIR), name="out")
