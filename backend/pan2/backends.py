# External video backends for the OMT loop: open-licence image-to-video models that are NOT wired into the live OMT app.
# The harness writes a jobs file and runs this once per candidate, so the model loads once:
#   python backends.py BACKEND jobs.json results.json
# jobs.json: [{"id", "image" (png path), "prompt", "seed", "seconds", "out" (mp4 path)}]
# results.json: {"backend", "settings", "rows": [{"id", "ok", "secs", "error", ...extras}]}
# Each row's secs is wall time for that clip, model load included on the first one (= the harness's "cold").
# Backends:
#   pan2      FastPAN2 (Apache-2.0) on ComfyUI, INT8, 8 calls, VSA sparse attention, 1248x704 @ 24 fps.
#             The caption goes through PAN2's own rewriter prompt (ComfyUI template video_fastpan2) on the box's
#             Ollama vision model, as the template does with its LLM node; that time is counted in secs.
#   wan_lx    Wan 2.2 I2V A14B fp8 + lightx2v 4-step distill LoRAs (Apache-2.0) on ComfyUI, cfg 1, 832x480 @ 16 fps.
#   k6        Kandinsky 6.0 Pro distill (MIT) in diffusers, 10 steps, guidance 1, 864x480 @ 24 fps, no audio.
import json, os, re, sys, time, base64, urllib.request

OMT = os.environ.get("OMT_DIR", "/mnt/models/omt")
EXT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(OMT, "backend"))
sys.path.insert(0, OMT)
from backend import writerprompts as _wp, ownwords as _own   # the same switches as the app (torch-free)
OLLAMA = "http://127.0.0.1:11434"
REWRITER_MODEL = os.environ.get("PAN2_REWRITER", "huihui_ai/qwen3.5-abliterated:27b-q8_0")   # has vision


def _post(url, body, timeout=900):
    rq = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(rq, timeout=timeout))


def _frames(secs, fps, rule):
    n = int(round(secs * fps))
    if rule == "4k+1": return 4 * ((n + 3) // 4) + 1
    return n


# ---------------------------------------------------------------- FastPAN2 (ComfyUI)
def pan2_caption(image, prompt, secs):
    _wp.refuse_minor(prompt)
    sysmsg = open(os.path.join(EXT_DIR, "pan2_rewriter.txt")).read().rstrip() + ("\n\n" + _wp.floor() if _wp.floor() else "")
    if os.environ.get("PAN2_NOREWRITE") or not _wp.setting("pan2_rewrite"):   # c37: skip the rewriter, send the beat as written
        return prompt
    if os.environ.get("PAN2_ACTION"):   # c33: ask for every listed action to be completed, in order, with its end state
        prompt = prompt.rstrip(". ") + (". Every action listed must be carried out fully and finished before the clip ends, in the stated order; "
                  "give each action its own time span and state its visible end result (counts included). Nothing appears that is not in the first frame. "
                  "The person's face and build stay exactly as in the first frame.")
    user = json.dumps({"original_prompt": prompt, "target_duration_sec": float(secs)})
    img = base64.b64encode(open(image, "rb").read()).decode()
    r = _post(OLLAMA + "/api/chat", {"model": REWRITER_MODEL, "stream": False, "think": False, "keep_alive": os.environ.get("PAN2_KEEPALIVE", 0),
                                     "messages": [{"role": "system", "content": sysmsg},
                                                  {"role": "user", "content": user, "images": [img]}],
                                     "options": {"temperature": 0.2, "top_p": 0.9, "num_ctx": 16384, "num_predict": 8192}})
    raw = (r.get("message") or {}).get("content") or ""
    raw = re.sub(r"(?s)<think>.*?</think>", "", raw).strip()
    m = re.search(r"(?s)\{.*\}", raw)
    cap = None
    if m:
        try: cap = json.loads(m.group(0)).get("refined_prompt")
        except Exception: cap = None
    if not cap:   # the template's regex fallback
        m = re.search(r'(?s)"refined_prompt"\s*:\s*"(.*)"', raw)
        cap = m.group(1).encode().decode("unicode_escape") if m else None
    if isinstance(cap, (dict, list)): cap = json.dumps(cap)
    if not cap or len(cap) < 40: raise RuntimeError("rewriter returned no usable caption")
    cap = _own.keep_ages_json(prompt, cap)   # no age the user did not write
    _wp.refuse_minor(cap)
    return cap


def pan2_graph(ch, image_name, caption, negative, w, h, frames, seed):
    g, add = ch._g()
    m = add("UNETLoader", {"unet_name": "fastpan2_int8_convrot.safetensors", "weight_dtype": "default"})
    m = add("BlockSparseAttention", {"model": [m, 0], "selection": "vsa", "selection.keep_percent": float(os.environ.get("PAN2_KEEP", "10")), "start_percent": 0.0,
                                     "end_percent": 1.0, "dense_blocks": "", "min_tokens": 12288, "extra_tokens": 256,
                                     "sink_conditioning": "exact_kv_and_rows", "verbose": False})
    clip = add("CLIPLoader", {"clip_name": "qwen3.5_9b_int8_convrot.safetensors", "type": "pan2", "device": "default"})
    vae = add("VAELoader", {"vae_name": "wan2.2_vae.safetensors"})
    pos = add("CLIPTextEncode", {"clip": [clip, 0], "text": caption})
    neg = add("CLIPTextEncode", {"clip": [clip, 0], "text": negative})
    im = add("LoadImage", {"image": image_name})
    im = add("ImageScale", {"image": [im, 0], "upscale_method": "lanczos", "width": w, "height": h, "crop": "center"})
    lat = add("Wan22ImageToVideoLatent", {"vae": [vae, 0], "width": w, "height": h, "length": frames, "batch_size": 1, "start_image": [im, 0]})
    s = add("KSampler", {"model": [m, 0], "seed": int(seed), "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
                         "positive": [pos, 0], "negative": [neg, 0], "latent_image": [lat, 0], "denoise": 1.0})
    v = add("CreateVideo", {"images": [add("VAEDecode", {"samples": [s, 0], "vae": [vae, 0]}), 0], "fps": 24.0})
    add("SaveVideo", {"video": [v, 0], "filename_prefix": "rsi-pan2", "format": "auto", "codec": "auto"})
    return g


def wan_lx_graph(ch, image_name, prompt, w, h, frames, fps, seed):
    g, add = ch._g()
    hi = add("UNETLoader", {"unet_name": "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors", "weight_dtype": "default"})
    hi = add("LoraLoaderModelOnly", {"model": [hi, 0], "lora_name": "eph_wan22_i2v_high_lightx2v_4step_1022.safetensors", "strength_model": 1.0})
    hi = add("ModelSamplingSD3", {"model": [hi, 0], "shift": 5.0})
    lo = add("UNETLoader", {"unet_name": "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors", "weight_dtype": "default"})
    lo = add("LoraLoaderModelOnly", {"model": [lo, 0], "lora_name": "eph_wan22_i2v_low_lightx2v_4step_1022.safetensors", "strength_model": 1.0})
    lo = add("ModelSamplingSD3", {"model": [lo, 0], "shift": 5.0})
    clip = add("CLIPLoader", {"clip_name": ch.WAN_TE, "type": "wan", "device": "default"})
    vae = add("VAELoader", {"vae_name": ch.WAN_VAE})
    pos = add("CLIPTextEncode", {"clip": [clip, 0], "text": prompt})
    neg = add("CLIPTextEncode", {"clip": [clip, 0], "text": ""})
    im = add("LoadImage", {"image": image_name})
    im = add("ImageScale", {"image": [im, 0], "upscale_method": "lanczos", "width": w, "height": h, "crop": "center"})
    cond = add("WanImageToVideo", {"positive": [pos, 0], "negative": [neg, 0], "vae": [vae, 0], "width": w, "height": h,
                                   "length": frames, "batch_size": 1, "start_image": [im, 0]})
    common = {"noise_seed": int(seed), "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
              "positive": [cond, 0], "negative": [cond, 1]}
    s1 = add("KSamplerAdvanced", dict(common, model=[hi, 0], add_noise="enable", latent_image=[cond, 2],
                                      start_at_step=0, end_at_step=2, return_with_leftover_noise="enable"))
    s2 = add("KSamplerAdvanced", dict(common, model=[lo, 0], add_noise="disable", latent_image=[s1, 0],
                                      start_at_step=2, end_at_step=10000, return_with_leftover_noise="disable"))
    v = add("CreateVideo", {"images": [add("VAEDecode", {"samples": [s2, 0], "vae": [vae, 0]}), 0], "fps": float(fps)})
    add("SaveVideo", {"video": [v, 0], "filename_prefix": "rsi-wanlx", "format": "auto", "codec": "auto"})
    return g


def run_comfy(backend, jobs):
    import comfy_h3 as ch
    neg_fmt = open(os.path.join(EXT_DIR, "pan2_negative.txt")).read()
    rows = []
    for j in jobs:
        t0 = time.time(); row = {"id": j["id"]}
        try:
            name = ch.upload_image("data:image/png;base64," + base64.b64encode(open(j["image"], "rb").read()).decode(),
                                   name=f"rsi_{j['id']}.png")
            if backend == "pan2":
                t1 = time.time(); cap = pan2_caption(j["image"], j["prompt"], j["seconds"]); row["rewrite_secs"] = round(time.time() - t1, 1)
                row["caption_chars"] = len(cap)
                os.makedirs(os.path.dirname(j["out"]), exist_ok=True)
                open(j["out"][:-4] + ".caption.txt", "w").write(cap)
                fr = _frames(j["seconds"], 24, "4k+1")
                pw, ph = [int(x) for x in os.environ.get("PAN2_SIZE", "1248x704").split("x")]
                g = pan2_graph(ch, name, cap, neg_fmt.format(a=float(j["seconds"])), pw, ph, fr, j["seed"])
                row.update(width=pw, height=ph, frames=fr, fps=24)
            else:
                fr = _frames(j["seconds"], 16, "4k+1")
                g = wan_lx_graph(ch, name, j["prompt"], 832, 480, fr, 16, j["seed"])
                row.update(width=832, height=480, frames=fr, fps=16)
            data = ch.run(g, timeout=1800)
            os.makedirs(os.path.dirname(j["out"]), exist_ok=True)
            open(j["out"], "wb").write(data); row["ok"] = True
        except Exception as e:
            row["ok"] = False; row["error"] = f"{type(e).__name__}: {str(e)[:400]}"
        row["secs"] = round(time.time() - t0, 2); rows.append(row); print("[ext]", json.dumps(row), flush=True)
    return rows


# ---------------------------------------------------------------- Kandinsky 6 Pro distill (diffusers)
def run_k6(jobs):
    import torch
    from diffusers import Kandinsky6TI2VAPipeline
    from diffusers.utils import encode_video
    from PIL import Image
    path = os.environ.get("K6_PATH", "kandinskylab/Kandinsky-6.0-Pro-distill-5s-Diffusers")
    rows = []; pipe = None; mode = None
    for j in jobs:
        t0 = time.time(); row = {"id": j["id"]}
        try:
            if pipe is None:
                pipe = Kandinsky6TI2VAPipeline.from_pretrained(path, torch_dtype=torch.bfloat16)
                try: pipe.to("cuda"); mode = "resident"
                except torch.OutOfMemoryError:
                    torch.cuda.empty_cache(); pipe.enable_model_cpu_offload(); mode = "cpu_offload"
            fr = _frames(j["seconds"], 24, "4k+1")
            kw = dict(prompt=j["prompt"], image=Image.open(j["image"]).convert("RGB"), height=480, width=864, num_frames=fr,
                      num_inference_steps=10, guidance_scale=1.0, sample_audio=False,
                      generator=torch.Generator("cuda").manual_seed(int(j["seed"])))
            try: out = pipe(**kw)
            except torch.OutOfMemoryError:
                if mode != "resident": raise
                pipe.to("cpu"); torch.cuda.empty_cache(); pipe.enable_model_cpu_offload(); mode = "cpu_offload"
                kw["generator"] = torch.Generator("cuda").manual_seed(int(j["seed"])); out = pipe(**kw)
            os.makedirs(os.path.dirname(j["out"]), exist_ok=True)
            encode_video(out.frames[0], fps=24, output_path=j["out"])
            row.update(ok=True, width=864, height=480, frames=fr, fps=24, mode=mode,
                       peak_gb=round(torch.cuda.max_memory_allocated() / 2**30, 1))
        except Exception as e:
            row["ok"] = False; row["error"] = f"{type(e).__name__}: {str(e)[:400]}"
        row["secs"] = round(time.time() - t0, 2); rows.append(row); print("[ext]", json.dumps(row), flush=True)
    return rows


if __name__ == "__main__":
    backend, jf, rf = sys.argv[1], sys.argv[2], sys.argv[3]
    jobs = json.load(open(jf))
    rows = run_k6(jobs) if backend == "k6" else run_comfy(backend, jobs)
    json.dump({"backend": backend, "rows": rows}, open(rf, "w"), indent=1)
