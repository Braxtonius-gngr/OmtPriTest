# MiniMax H3 video family runs on ComfyUI (the `comfy` box, reached over the tailnet),
# because H3 has no diffusers pipeline. This is a direct port of the model-test page's
# H3 graph (ComfyUI's own video_minimax_h3_i2v template, built-in nodes only).
#
# LICENCE: MiniMax H3 and its fine-tunes (10Eros Max, Sulphur 3) carry a community licence
# that EXCLUDES THE UNITED STATES -> private comparison/testing only, never shippable.
import base64, json, os, time, urllib.request, urllib.error, urllib.parse

COMFY_URL = os.environ.get("COMFY_URL", "https://comfy.tail34760a.ts.net").rstrip("/")
TURBO_LORA = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"


def _open(path, data=None, headers=None, method=None, timeout=120):
    req = urllib.request.Request(COMFY_URL + path, data=data, headers=headers or {}, method=method)
    return urllib.request.urlopen(req, timeout=timeout)


def upload_image(b64):
    """Upload the start frame to ComfyUI's input dir; returns the stored filename."""
    if b64.strip().startswith("data:") and "," in b64:
        b64 = b64.split(",", 1)[1]
    raw = base64.b64decode(b64)
    boundary = "----omtH3" + str(int(time.time() * 1000))
    pre = ("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"start.png\"\r\n"
           "Content-Type: image/png\r\n\r\n" % boundary).encode()
    mid = ("\r\n--%s\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--%s--\r\n"
           % (boundary, boundary)).encode()
    body = pre + raw + mid
    r = _open("/upload/image", data=body,
              headers={"Content-Type": "multipart/form-data; boundary=" + boundary}, method="POST")
    d = json.load(r)
    return d["name"]


def h3_graph(unet, lora, image_name, prompt, w, h, frames, seed):
    g = {}
    def add(ct, inputs):
        i = str(len(g) + 1); g[i] = {"class_type": ct, "inputs": inputs}; return i
    model = add("UNETLoader", {"unet_name": unet, "weight_dtype": "default"})
    if lora:
        model = add("LoraLoaderModelOnly", {"model": [model, 0], "lora_name": TURBO_LORA, "strength_model": 1})
    text = add("CLIPLoader", {"clip_name": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "type": "minimax", "device": "default"})
    vae = add("VAELoader", {"vae_name": "minimax_h3_video_vae_fp16.safetensors"})
    avae = add("VAELoader", {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"})
    shown = add("LoadImage", {"image": image_name})
    sized = add("ImageScale", {"image": [shown, 0], "upscale_method": "lanczos", "width": w, "height": h, "crop": "center"})
    cond = add("MiniMaxH3ImageToVideo", {"clip": [text, 0], "vae": [vae, 0], "prompt": prompt, "width": w, "height": h, "length": frames, "first_frame": [sized, 0]})
    guider = add("BasicGuider", {"model": [model, 0], "conditioning": [cond, 0]})
    sampler = add("KSamplerSelect", {"sampler_name": "euler"})
    sigmas = add("BasicScheduler", {"model": [model, 0], "scheduler": "simple", "steps": 8, "denoise": 1})
    noise = add("RandomNoise", {"noise_seed": seed})
    sampled = add("SamplerCustomAdvanced", {"noise": [noise, 0], "guider": [guider, 0], "sampler": [sampler, 0], "sigmas": [sigmas, 0], "latent_image": [cond, 1]})
    decoded = add("VAEDecode", {"samples": [sampled, 0], "vae": [vae, 0]})
    sound = add("VAEDecodeAudio", {"samples": [sampled, 0], "vae": [avae, 0]})
    video = add("CreateVideo", {"images": [decoded, 0], "audio": [sound, 0], "fps": 24})
    add("SaveVideo", {"video": [video, 0], "filename_prefix": "omt-h3", "format": "auto", "codec": "auto"})
    return g


def run(graph, timeout=2400):
    """Queue the graph on ComfyUI, wait, and return the output video bytes."""
    body = json.dumps({"prompt": graph}).encode()
    pid = json.load(_open("/prompt", data=body, headers={"Content-Type": "application/json"}, method="POST"))["prompt_id"]
    start = time.time()
    while time.time() - start < timeout:
        time.sleep(2)
        hist = json.load(_open("/history/" + pid))
        entry = hist.get(pid)
        if not entry:
            continue
        st = entry.get("status") or {}
        if st.get("status_str") == "error":
            msgs = st.get("messages") or []
            raise RuntimeError("ComfyUI error: " + json.dumps(msgs)[:300])
        for node in (entry.get("outputs") or {}).values():
            vids = node.get("gifs") or node.get("videos") or node.get("video") or node.get("images")
            if vids:
                v = vids[0]
                q = "/view?" + urllib.parse.urlencode({
                    "filename": v["filename"], "subfolder": v.get("subfolder", ""), "type": v.get("type", "output")})
                return _open(q).read()
        if st.get("completed"):
            raise RuntimeError("ComfyUI finished without a video")
    raise RuntimeError("H3 timed out on ComfyUI after %d s" % timeout)
