import io, base64, gc, inspect, json, os, time, traceback
import numpy as np, torch, imageio
from PIL import Image, ImageOps
from fastapi import FastAPI
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from .models import MODELS

app = FastAPI(title="Open Model Test")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "out"); os.makedirs(OUT_DIR, exist_ok=True)
FRONT_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")
MODEL_BY_ID = {m["id"]: m for m in MODELS}
_cache = {}; _ip_done = set(); _cn_done = set()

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
def _err(e):
    traceback.print_exc()
    if isinstance(e,torch.OutOfMemoryError): _evict()
    return JSONResponse({"ok":False,"error":f"{type(e).__name__}: {e}"},status_code=500)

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
class VidReq(BaseModel):
    repo_id:str; prompt:str; image:str; model_id:str|None=None
    negative_prompt:str=""; num_frames:int=81; fps:int=16; width:int=1024; height:int=576
    steps:int=30; guidance:float=5.0; seed:int=101
    variant:str|None=None; device:str="cuda"; dtype:str="bf16"
    lora:str|None=None; lora_scale:float|None=None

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
    try:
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
        img=pipe(**_accepted(pipe,c)).images[0]
        name=f"img_{int(time.time())}_{r.seed}.png"; img.save(os.path.join(OUT_DIR,name))
        return {"ok":True,"image":_b64(img),"file":name,"seed":r.seed}
    except Exception as e: return _err(e)

@app.post("/api/video")
def video(r:VidReq):
    try:
        dev,dt=_device(r.device),_dtype(r.dtype)
        pipe=_load(r.repo_id,r.variant,dt,dev,r.lora,r.lora_scale,spec=_spec(r.model_id,r.repo_id))
        gen=torch.Generator(device=dev).manual_seed(r.seed)
        c=dict(prompt=r.prompt,
               image=_pil(r.image,r.width,r.height), width=r.width, height=r.height,
               num_frames=r.num_frames, num_inference_steps=r.steps,
               guidance_scale=r.guidance, generator=gen, output_type="pil")
        if r.negative_prompt: c["negative_prompt"]=r.negative_prompt
        out=pipe(**_accepted(pipe,c))
        pils=_frames_to_pil(out.frames[0])
        name=f"vid_{int(time.time())}_{r.seed}.mp4"; p=_save_video(pils,r.fps,name)
        with open(p,"rb") as f: b64="data:video/mp4;base64,"+base64.b64encode(f.read()).decode()
        return {"ok":True,"video":b64,"file":name,"seed":r.seed}
    except Exception as e: return _err(e)

@app.get("/")
def index(): return FileResponse(os.path.join(FRONT_DIR,"index.html"))
app.mount("/static", StaticFiles(directory=FRONT_DIR), name="static")
app.mount("/out", StaticFiles(directory=OUT_DIR), name="out")
