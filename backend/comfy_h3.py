# MiniMax H3 video family runs on ComfyUI (the `comfy` box, reached over the tailnet),
# because H3 has no diffusers pipeline. This is a direct port of the model-test page's
# H3 graph (ComfyUI's own video_minimax_h3_i2v template, built-in nodes only).
#
# LICENCE: MiniMax H3 and its fine-tunes (10Eros Max, Sulphur 3) carry a community licence
# that EXCLUDES THE UNITED STATES -> private comparison/testing only, never shippable.
import base64, json, os, time, urllib.request, urllib.error, urllib.parse

COMFY_URL = os.environ.get("COMFY_URL", "http://127.0.0.1:8188").rstrip("/")   # ComfyUI runs on this box now
TURBO_LORA = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"


def _open(path, data=None, headers=None, method=None, timeout=120):
    req = urllib.request.Request(COMFY_URL + path, data=data, headers=headers or {}, method=method)
    return urllib.request.urlopen(req, timeout=timeout)


def upload_image(b64, name=None):
    """Upload the start frame to ComfyUI's input dir; returns the stored filename."""
    if b64.strip().startswith("/out/"):   # server library reference
        with open(os.path.join(os.path.dirname(__file__), "..", "out", os.path.basename(b64.strip().split("?")[0])), "rb") as f: raw = f.read()
    else:
        if b64.strip().startswith("data:") and "," in b64:
            b64 = b64.split(",", 1)[1]
        raw = base64.b64decode(b64)
    boundary = "----omtH3" + str(int(time.time() * 1000))
    pre = ("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\n"
           "Content-Type: image/png\r\n\r\n" % (boundary, name or ("omt_%d_%s.png" % (time.time() * 1000, os.urandom(3).hex())))).encode()
    mid = ("\r\n--%s\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--%s--\r\n"
           % (boundary, boundary)).encode()
    body = pre + raw + mid
    r = _open("/upload/image", data=body,
              headers={"Content-Type": "multipart/form-data; boundary=" + boundary}, method="POST")
    d = json.load(r)
    return d["name"]


def _stage(ct):
    """Human label for the ComfyUI node class that is executing."""
    ct = ct or ""
    if "Loader" in ct or ct.startswith("Load"): return "loading"
    if "TextEncode" in ct or "ImageToVideo" in ct or "Reference" in ct or "Conditioning" in ct: return "encoding prompt + image"
    if "Sampler" in ct or "Guider" in ct: return "denoising"
    if "Decode" in ct: return "decoding"
    if "Video" in ct or "Save" in ct: return "saving"
    return ct


def free():
    """Ask ComfyUI to unload its models (before the OMT loads a diffusers pipeline on the same GPU)."""
    try:
        _open("/free", data=json.dumps({"unload_models": True, "free_memory": True}).encode(),
              headers={"Content-Type": "application/json"}, method="POST", timeout=10).read()
    except Exception:
        pass


def run(graph, timeout=2400, tick=None, on_progress=None, on_preview=None, on_stage=None):
    """Queue the graph on ComfyUI, follow its websocket for live progress, return the output video bytes."""
    import struct, uuid
    cid = uuid.uuid4().hex
    ws = None
    try:
        import websocket   # websocket-client
        ws = websocket.create_connection(COMFY_URL.replace("http", "ws", 1) + "/ws?clientId=" + cid, timeout=4)
    except Exception as e:
        print("[comfy] no websocket, polling only:", e)
    body = json.dumps({"prompt": graph, "client_id": cid}).encode()
    pid = json.load(_open("/prompt", data=body, headers={"Content-Type": "application/json"}, method="POST"))["prompt_id"]
    start = time.time(); last_hist = 0.0
    try:
        while time.time() - start < timeout:
            if ws is not None:
                try:
                    msg = ws.recv()
                    if isinstance(msg, (bytes, bytearray)):
                        if len(msg) > 8 and struct.unpack(">I", msg[:4])[0] == 1 and on_preview:
                            on_preview(bytes(msg[8:]))
                    else:
                        m = json.loads(msg); t = m.get("type"); d = m.get("data") or {}
                        if d.get("prompt_id") not in (None, pid):
                            pass
                        elif t == "progress" and on_progress:
                            on_progress(d.get("value"), d.get("max"))
                        elif t == "executing" and d.get("node") and on_stage:
                            on_stage(_stage((graph.get(str(d["node"])) or {}).get("class_type")))
                        elif t == "execution_error":
                            raise RuntimeError("ComfyUI error: " + str(d.get("exception_message") or d)[:400])
                except RuntimeError:
                    raise
                except Exception:
                    pass   # recv timeout: fall through to the history check
            else:
                time.sleep(2)
            if tick:
                try: tick(time.time() - start)
                except Exception: pass
            if time.time() - last_hist < 2:
                continue
            last_hist = time.time()
            entry = json.load(_open("/history/" + pid)).get(pid)
            if not entry:
                continue
            st = entry.get("status") or {}
            if st.get("status_str") == "error":
                raise RuntimeError("ComfyUI error: " + json.dumps(st.get("messages") or [])[:400])
            for node in (entry.get("outputs") or {}).values():
                vids = node.get("gifs") or node.get("videos") or node.get("video") or node.get("images")
                if vids:
                    v = vids[0]
                    q = "/view?" + urllib.parse.urlencode({
                        "filename": v["filename"], "subfolder": v.get("subfolder", ""), "type": v.get("type", "output")})
                    return _open(q).read()
            if st.get("completed"):
                raise RuntimeError("ComfyUI finished without a video")
        raise RuntimeError("timed out on ComfyUI after %d s" % timeout)
    finally:
        if ws is not None:
            try: ws.close()
            except Exception: pass


# ---------------------------------------------------------------------------------------------------
# Graph builders (API format), ported from ComfyUI's official templates:
#   h3     <- video_minimax_h3_i2v / video_pika_h3_flex_fl2va  (first frame, optional last frame)
#   h3ref  <- video_pika_h3_flex_ref2va / video_minimax_h3_r2v  (reference pictures)
#   ltx25  <- video_ltx2_5_i2v (two-stage distilled: half-res pass, 2x latent upscale, refine; audio+video)
# ---------------------------------------------------------------------------------------------------
H3_TE = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
H3_VAE = "minimax_h3_video_vae_fp16.safetensors"
H3_AVAE = "minimax_h3_audio_vae_fp32.safetensors"
LTX_S1 = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"
LTX_S2 = "0.85, 0.7250, 0.4219, 0.0"


def _g():
    g = {}
    def add(ct, inputs):
        i = str(len(g) + 1); g[i] = {"class_type": ct, "inputs": inputs}; return i
    return g, add


def _save(add, images, audio, fps, prefix):
    v = add("CreateVideo", {"images": [images, 0], "audio": [audio, 0], "fps": float(fps)})
    add("SaveVideo", {"video": [v, 0], "filename_prefix": prefix, "format": "auto", "codec": "auto"})


def _h3_model(add, unet, loras):
    m = add("UNETLoader", {"unet_name": unet, "weight_dtype": "default"})
    for name, s in loras:
        m = add("LoraLoaderModelOnly", {"model": [m, 0], "lora_name": name, "strength_model": float(s)})
    return m


def _h3_sample(g, add, model, cond, seed, steps, sampler, sigmas, vae, avae):
    guider = add("BasicGuider", {"model": [model, 0], "conditioning": [cond, 0]})
    samp = add("KSamplerSelect", {"sampler_name": sampler})
    sig = (add("ManualSigmas", {"sigmas": sigmas}) if sigmas else
           add("BasicScheduler", {"model": [model, 0], "scheduler": "simple", "steps": int(steps), "denoise": 1}))
    noise = add("RandomNoise", {"noise_seed": int(seed)})
    out = add("SamplerCustomAdvanced", {"noise": [noise, 0], "guider": [guider, 0], "sampler": [samp, 0],
                                        "sigmas": [sig, 0], "latent_image": [cond, 1]})
    _save(add, add("VAEDecode", {"samples": [out, 0], "vae": [vae, 0]}),
          add("VAEDecodeAudio", {"samples": [out, 0], "vae": [avae, 0]}), 24, "omt-h3")
    return g


def h3_graph(unet, image, prompt, w, h, frames, seed, loras=(), steps=8, sampler="res_multistep", sigmas=None, last=None):
    g, add = _g()
    model = _h3_model(add, unet, loras)
    clip = add("CLIPLoader", {"clip_name": H3_TE, "type": "minimax", "device": "default"})
    vae = add("VAELoader", {"vae_name": H3_VAE}); avae = add("VAELoader", {"vae_name": H3_AVAE})
    inp = {"clip": [clip, 0], "vae": [vae, 0], "prompt": prompt, "width": int(w), "height": int(h), "length": int(frames)}
    for key, name in (("first_frame", image), ("last_frame", last)):
        if name:
            im = add("LoadImage", {"image": name})
            inp[key] = [add("ImageScale", {"image": [im, 0], "upscale_method": "lanczos", "width": int(w), "height": int(h), "crop": "center"}), 0]
    cond = add("MiniMaxH3ImageToVideo", inp)
    return _h3_sample(g, add, model, cond, seed, steps, sampler, sigmas, vae, avae)


def h3_ref_graph(unet, refs, prompt, w, h, frames, seed, loras=(), steps=6, sampler="lcm", sigmas=None):
    g, add = _g()
    model = _h3_model(add, unet, loras)
    clip = add("CLIPLoader", {"clip_name": H3_TE, "type": "minimax", "device": "default"})
    vae = add("VAELoader", {"vae_name": H3_VAE}); avae = add("VAELoader", {"vae_name": H3_AVAE})
    inp = {"clip": [clip, 0], "vae": [vae, 0], "audio_vae": [avae, 0], "prompt": prompt,
           "width": int(w), "height": int(h), "length": int(frames), "ref_image_size": "match"}
    for i, name in enumerate(refs[:12]):
        inp[f"ref_images.ref_image_{i}"] = [add("LoadImage", {"image": name}), 0]
    cond = add("MiniMaxH3ReferenceToVideo", inp)
    return _h3_sample(g, add, model, cond, seed, steps, sampler, sigmas, vae, avae)


LTX_NEG = "pc game, console game, video game, cartoon, childish, ugly"
USE_DEFAULT_NEG = lambda: True   # app.py points this at the "video_negative" setting


def ltx25_graph(cm, image, prompt, negative, w, h, frames, fps, seed):
    g, add = _g()
    model = add("UNETLoader", {"unet_name": cm["unet"], "weight_dtype": "default"})
    if cm.get("lora"):
        model = add("LoraLoaderModelOnly", {"model": [model, 0], "lora_name": cm["lora"], "strength_model": float(cm.get("lora_strength", 1.0))})
    clip = add("CLIPLoader", {"clip_name": cm["te"], "type": "ltxv", "device": "default"})
    vae = add("VAELoader", {"vae_name": cm["vae"]}); avae = add("VAELoader", {"vae_name": cm["avae"]})
    im = add("LoadImage", {"image": image})
    im = add("ImageScale", {"image": [im, 0], "upscale_method": "lanczos", "width": int(w), "height": int(h), "crop": "center"})
    pre = add("LTXVPreprocess", {"image": [im, 0], "img_compression": 18})
    pos = add("CLIPTextEncode", {"clip": [clip, 0], "text": prompt})
    neg = add("CLIPTextEncode", {"clip": [clip, 0], "text": negative or (LTX_NEG if USE_DEFAULT_NEG() else "")})
    cond = add("LTXVConditioning", {"positive": [pos, 0], "negative": [neg, 0], "frame_rate": float(fps)})
    guider = add("LTXVDualCFGGuider", {"model": [model, 0], "positive": [cond, 0], "negative": [cond, 1], "video_cfg": 1.0, "audio_cfg": 1.0})
    # stage 1: half resolution, video + audio together
    lat = add("EmptyLTXVLatentVideo", {"width": int(w) // 2, "height": int(h) // 2, "length": int(frames), "batch_size": 1})
    lat = add("LTXVImgToVideoInplace", {"vae": [vae, 0], "image": [pre, 0], "latent": [lat, 0], "strength": 0.7, "bypass": False})
    alat = add("LTXVEmptyLatentAudio", {"frames_number": int(frames), "frame_rate": float(fps), "batch_size": 1, "audio_vae": [avae, 0]})
    s1 = add("SamplerCustomAdvanced", {"noise": [add("RandomNoise", {"noise_seed": int(seed)}), 0], "guider": [guider, 0],
                                       "sampler": [add("KSamplerSelect", {"sampler_name": "euler_ancestral"}), 0],
                                       "sigmas": [add("ManualSigmas", {"sigmas": LTX_S1}), 0],
                                       "latent_image": [add("LTXVConcatAVLatent", {"video_latent": [lat, 0], "audio_latent": [alat, 0]}), 0]})
    sep1 = add("LTXVSeparateAVLatent", {"av_latent": [s1, 0]})
    # 2x latent upscale, re-anchor the first frame, short refine
    up = add("LTXVLatentUpsampler", {"samples": [sep1, 0], "upscale_model": [add("LatentUpscaleModelLoader", {"model_name": cm["upscaler"]}), 0], "vae": [vae, 0]})
    up = add("LTXVImgToVideoInplace", {"vae": [vae, 0], "image": [pre, 0], "latent": [up, 0], "strength": 1.0, "bypass": False})
    s2 = add("SamplerCustomAdvanced", {"noise": [add("RandomNoise", {"noise_seed": int(seed) + 1}), 0], "guider": [guider, 0],
                                       "sampler": [add("KSamplerSelect", {"sampler_name": "euler_ancestral"}), 0],
                                       "sigmas": [add("ManualSigmas", {"sigmas": LTX_S2}), 0],
                                       "latent_image": [add("LTXVConcatAVLatent", {"video_latent": [up, 0], "audio_latent": [sep1, 1]}), 0]})
    sep2 = add("LTXVSeparateAVLatent", {"av_latent": [s2, 0]})
    vid = add("VAEDecodeTiled", {"samples": [sep2, 0], "vae": [vae, 0], "tile_size": 512, "overlap": 64, "temporal_size": 64, "temporal_overlap": 16})
    aud = add("LTXVAudioVAEDecode", {"samples": [sep2, 1], "audio_vae": [avae, 0]})
    _save(add, vid, aud, fps, "omt-ltx25")
    return g


WAN_TE = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan_2.1_vae.safetensors"


def wan22_graph(cm, image, prompt, negative, w, h, frames, fps, seed, steps=24, cfg=3.5, last=None):
    """Wan 2.2 I2V-A14B, shaped like ComfyUI's video_wan2_2_14B_i2v template: the high-noise expert takes the first half
    of the steps and hands its leftover noise to the low-noise expert. No sound. The negative is only what the user typed.
    last: an end frame -> WanFirstLastFrameToVideo (ComfyUI core, comfy_extras.nodes_wan) instead of WanImageToVideo."""
    g, add = _g()
    steps = max(2, int(steps or 24)); half = steps // 2; shift = float(cm.get("shift", 8.0))
    hi = add("ModelSamplingSD3", {"model": [add("UNETLoader", {"unet_name": cm["high"], "weight_dtype": "default"}), 0], "shift": shift})
    lo = add("UNETLoader", {"unet_name": cm["low"], "weight_dtype": "default"})
    ll = cm.get("low_lora")   # {"file", "strength"} from models.resolve_video_lora: the LOW-noise model only; strength 0 = no loader
    if ll and float(ll.get("strength") or 0) > 0:
        lo = add("LoraLoaderModelOnly", {"model": [lo, 0], "lora_name": ll["file"], "strength_model": float(ll["strength"])})
    lo = add("ModelSamplingSD3", {"model": [lo, 0], "shift": shift})
    clip = add("CLIPLoader", {"clip_name": cm.get("te", WAN_TE), "type": "wan", "device": "default"})
    vae = add("VAELoader", {"vae_name": cm.get("vae", WAN_VAE)})
    pos = add("CLIPTextEncode", {"clip": [clip, 0], "text": prompt})
    neg = add("CLIPTextEncode", {"clip": [clip, 0], "text": negative or ""})
    im = add("LoadImage", {"image": image})
    im = add("ImageScale", {"image": [im, 0], "upscale_method": "lanczos", "width": int(w), "height": int(h), "crop": "center"})
    base = {"positive": [pos, 0], "negative": [neg, 0], "vae": [vae, 0], "width": int(w), "height": int(h),
            "length": int(frames), "batch_size": 1, "start_image": [im, 0]}
    if last:
        end = add("LoadImage", {"image": last})
        end = add("ImageScale", {"image": [end, 0], "upscale_method": "lanczos", "width": int(w), "height": int(h), "crop": "center"})
        cond = add("WanFirstLastFrameToVideo", dict(base, end_image=[end, 0]))   # outputs: positive, negative, latent
    else:
        cond = add("WanImageToVideo", base)
    common = {"noise_seed": int(seed), "steps": steps, "cfg": float(cfg), "sampler_name": cm.get("sampler", "euler"),
              "scheduler": cm.get("scheduler", "simple"), "positive": [cond, 0], "negative": [cond, 1]}
    s1 = add("KSamplerAdvanced", dict(common, model=[hi, 0], add_noise="enable", latent_image=[cond, 2],
                                      start_at_step=0, end_at_step=half, return_with_leftover_noise="enable"))
    s2 = add("KSamplerAdvanced", dict(common, model=[lo, 0], add_noise="disable", latent_image=[s1, 0],
                                      start_at_step=half, end_at_step=10000, return_with_leftover_noise="disable"))
    v = add("CreateVideo", {"images": [add("VAEDecode", {"samples": [s2, 0], "vae": [vae, 0]}), 0], "fps": float(fps)})
    add("SaveVideo", {"video": [v, 0], "filename_prefix": "omt-wan22", "format": "auto", "codec": "auto"})
    return g


END_FRAME_GRAPHS = ("h3", "wan22")   # graphs that take a last frame: MiniMaxH3ImageToVideo.last_frame, WanFirstLastFrameToVideo.end_image
END_FRAME_NOTE = "end frame not supported by this model: started from the anchor only"


def supports_end(cm):
    return (cm or {}).get("graph", "h3") in END_FRAME_GRAPHS


def sent_settings(cm, negative="", steps=None, cfg=None, end_frame=False, end_note=None):
    """What build() really uses, for the job record: some graphs ignore the negative prompt, steps or guidance.
    end_frame: an end frame was asked for; a graph that cannot take one says so in the notes."""
    d = _sent_settings(cm, negative, steps, cfg)
    if end_frame and not supports_end(cm): d["notes"] = list(d["notes"]) + [end_note or END_FRAME_NOTE]
    return d


def _sent_settings(cm, negative="", steps=None, cfg=None):
    kind = cm.get("graph", "h3")
    if kind == "wan22":
        d = dict(negative=negative or "", steps=steps or 24, guidance=3.5 if cfg is None else cfg, switches=[], notes=[])
        ll = cm.get("low_lora")
        if ll:   # the video LoRA, exactly as wan22_graph applies it
            s = float(ll.get("strength") or 0)
            d["video_lora"] = {"file": ll["file"], "strength": s, "on": "low-noise model only", "loaded": s > 0}
            d["loras"] = [f"{ll['file']} {s:g} (low-noise model only)"] if s > 0 else []
            if s <= 0: d["notes"] = [f"video LoRA {ll['file']} at strength 0: not loaded"]
        return d
    if kind == "ltx25":
        used = negative or (LTX_NEG if USE_DEFAULT_NEG() else "")
        sw = ["LTX 2.5 video: use its default negative when yours is blank: added it"] if used and not negative else []
        return dict(negative=used, steps=None, guidance=None, switches=sw, notes=["this graph uses its own fixed steps and guidance"])
    st = cm.get("steps", 6 if kind == "h3ref" else 8)
    return dict(negative=None, steps=st, guidance=None, switches=[],
                notes=["this graph has no negative prompt" + (": yours was not used" if negative else ""),
                       f"it uses its own {st} steps and no guidance setting"])


def build(cm, image, prompt, w, h, frames, fps, seed, last=None, refs=None, negative="", steps=None, cfg=None, end_image=None):
    """Pick the graph for a model's `comfy` spec (models.py). steps/cfg are used only by graphs that take them (wan22).
    last / end_image: the clip's last frame (uploaded name); only END_FRAME_GRAPHS use it (sent_settings notes the rest)."""
    kind = cm.get("graph", "h3")
    last = last or end_image
    if kind == "wan22":
        return wan22_graph(cm, image, prompt, negative, w, h, frames, fps, seed, steps or 24, 3.5 if cfg is None else cfg, last=last)
    loras = [tuple(x) for x in cm.get("loras", [])] or ([(TURBO_LORA, 1.0)] if cm.get("lora") else [])
    if kind == "ltx25":
        return ltx25_graph(cm, image, prompt, negative, w, h, frames, fps, seed)
    if kind == "h3ref":
        return h3_ref_graph(cm["unet"], refs or ([image] if image else []), prompt, w, h, frames, seed, loras,
                            cm.get("steps", 6), cm.get("sampler", "lcm"), cm.get("sigmas"))
    return h3_graph(cm["unet"], image, prompt, w, h, frames, seed, loras, cm.get("steps", 8),
                    cm.get("sampler", "res_multistep"), cm.get("sigmas"), last)
