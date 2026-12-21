# Loader extras (applied server-side when a request's model_id + repo_id match an entry here):
#   loras:       [{repo, weight_name, adapter, scale, transformer_2?}]  loaded on top of repo_id
#   pipe_kw:     extra kwargs for from_pretrained (e.g. custom_pipeline / trust_remote_code)
#   pipeline:    diffusers pipeline class name to load with instead of model_index.json's class
#   single_file: {repo, filename, base} - transformer from a single checkpoint, rest from `base`
#   fp8:         component names stored in fp8, computed in bf16 (to fit 48 GB VRAM)
OMNI = "chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1"
WAN_LORA = "lopi999/Wan2.2-I2V_General-NSFW-LoRA"
WAN_BASE = "Wan-AI/Wan2.2-I2V-A14B-Diffusers"

# ComfyUI files (on /mnt/library or /mnt/models/comfy-models), used by the comfy video entries below
H3_FL2VA = "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
H3_REF2VA = "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
H3_FLASH = "minimax_h3_fl2va_hyperflow_flash_14b-int8_convrot.safetensors"
H3_TURBO8 = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"
H3_TURBO4 = "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"
HYPERFLOW8 = "custom_node_hyperflow_8step_v1.0_comfyui_pruned.safetensors"
PIKA_FL2VA = "pika_h3_flex_fl2va_v1_bf16.safetensors"
PIKA_REF2VA = "pika_h3_flex_ref2va_v1_bf16.safetensors"
PIKA_SIGMAS = "1.0, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0.0"   # Pika Flex: lcm sampler, 6 steps

MODELS = [
    dict(id="qwen-mzqv-v4", label="Qwen-Image 2.1 + mzqv v4 (caption-terms vocabulary, 3000 steps), 35-step",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit", trigger="mzqv",
         loras=[dict(repo="/mnt/models/omt/ref_lora/mzqv_ref_v4", weight_name="mzqv_ref_v4.safetensors", adapter="mzqv", scale=1.0)],
         defaults=dict(steps=35, guidance=2.0, width=1024, height=1024)),
    dict(id="qwen-mzqv-v4-s80", label="Qwen-Image 2.1 + mzqv v4 at 80% strength (caption-terms vocabulary, 3000 steps), 35-step",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit", trigger="mzqv",
         loras=[dict(repo="/mnt/models/omt/ref_lora/mzqv_ref_v4", weight_name="mzqv_ref_v4.safetensors", adapter="mzqv", scale=0.8)],
         defaults=dict(steps=35, guidance=2.0, width=1024, height=1024)),
    dict(id="qwen-omni-35", label="Qwen-Image 2.1 Uncensored Omni, 35-step",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit",
         loras=[dict(repo=OMNI, weight_name="chatrlabs-omni-lora-v0.1-bf16.safetensors", adapter="omni", scale=1.0)],
         defaults=dict(steps=35, guidance=4.0, width=1024, height=1024)),
    dict(id="qwen-omni-8", label="Qwen-Image 2.1 Uncensored Omni, 8-step (turbo)",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit",
         loras=[dict(repo=OMNI, weight_name="chatrlabs-omni-lora-v0.1-bf16.safetensors", adapter="omni", scale=1.0),
                dict(repo=OMNI, weight_name="chatrlabs-omni-turbo-8step-fp32.safetensors", adapter="turbo", scale=1.0)],
         defaults=dict(steps=8, guidance=0.0, width=1024, height=1024)),
    dict(id="qwen-mzqv", label="Qwen-Image 2.1 + mzqv reference (solo), 35-step",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit", trigger="mzqv",
         loras=[dict(repo="/mnt/models/omt/ref_lora/mzqv_ref_v2", weight_name="mzqv_ref_v2.safetensors", adapter="mzqv", scale=1.0)],
         defaults=dict(steps=35, guidance=4.0, width=1024, height=1024)),
    dict(id="qwen-mzqv-v3", label="Qwen-Image 2.1 + mzqv v3 (rebalanced test), 35-step",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit", trigger="mzqv",
         loras=[dict(repo="/mnt/models/omt/ref_lora/mzqv_ref_v3", weight_name="mzqv_ref_v3.safetensors", adapter="mzqv", scale=1.0)],
         defaults=dict(steps=35, guidance=4.0, width=1024, height=1024)),
    # Remix viewpoints: mzqv v3 + QMA camera-angle LoRA (edit LoRA; prompt "<qma> {azimuth} {elevation} {distance}")
    dict(id="qwen-mzqv-v4-cam", label="Qwen-Image 2.1 + mzqv v4 + QMA camera angles (remix viewpoints)",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit", trigger="mzqv", camera="qma",
         loras=[dict(repo="/mnt/models/omt/ref_lora/mzqv_ref_v4", weight_name="mzqv_ref_v4.safetensors", adapter="mzqv", scale=1.0),
                dict(repo="gribbliest/qwen-image-2.1-qma-camera-angles", weight_name="qwen-image-2.1-qma-camera-angles.safetensors", adapter="qma", scale=1.0)],
         defaults=dict(steps=30, guidance=3.0, width=1024, height=1024)),
    dict(id="qwen-mzqv-v3-cam", label="Qwen-Image 2.1 + mzqv v3 + QMA camera angles (remix viewpoints)",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit", trigger="mzqv", camera="qma",
         loras=[dict(repo="/mnt/models/omt/ref_lora/mzqv_ref_v3", weight_name="mzqv_ref_v3.safetensors", adapter="mzqv", scale=1.0),
                dict(repo="gribbliest/qwen-image-2.1-qma-camera-angles", weight_name="qwen-image-2.1-qma-camera-angles.safetensors", adapter="qma", scale=1.0)],
         defaults=dict(steps=30, guidance=3.0, width=1024, height=1024)),
    dict(id="qwen-base", label="Qwen-Image (official)", kind="t2i", repo_id="Qwen/Qwen-Image",
         ref_mode="none", fp8=["transformer"],
         defaults=dict(steps=30, guidance=4.0, width=1024, height=1024)),
    dict(id="kromoss", label="Kromoss, 50-step", kind="t2i", repo_id="lodestones/Kromoss",
         pipe_kw=dict(custom_pipeline="pipeline_moss_image", trust_remote_code=True),
         ref_mode="ipadapter", ip_repo="h94/IP-Adapter", ip_subfolder="sdxl_models", ip_scale=0.7,
         ip_weight="ip-adapter_sdxl_vit-h.safetensors", ip_encoder="models/image_encoder",
         defaults=dict(steps=50, guidance=6.5, width=1024, height=1024)),
    dict(id="juggernaut-moss", label="Juggernaut-Moss v1, 30-step", kind="t2i",
         repo_id="Kandoo/Juggernaut-Moss",
         pipe_kw=dict(custom_pipeline="pipeline_moss_image", trust_remote_code=True),
         ref_mode="ipadapter", ip_repo="h94/IP-Adapter", ip_subfolder="sdxl_models", ip_scale=0.7,
         ip_weight="ip-adapter_sdxl_vit-h.safetensors", ip_encoder="models/image_encoder",
         cn_repo=None, defaults=dict(steps=30, guidance=6.0, width=1024, height=1024)),
    dict(id="zimage-turbo", label="Z-Image Turbo, 8-step", kind="t2i", repo_id="Tongyi-MAI/Z-Image-Turbo",
         ref_mode="none",  # model card: 9 scheduler steps = 8 DiT forwards, guidance must be 0
         defaults=dict(steps=9, guidance=0.0, width=1024, height=1024)),
    dict(id="zimage", label="Z-Image (base), 50-step", kind="t2i", repo_id="Tongyi-MAI/Z-Image",
         ref_mode="none",  # model card: 28-50 steps, CFG 4, supports negative prompts
         defaults=dict(steps=50, guidance=4.0, width=1024, height=1024)),
    dict(id="wan22-adult", label="Wan 2.2 with the adult LoRA (trigger: nsfwsks)", kind="i2v",
         repo_id=WAN_BASE, fp8=["transformer", "transformer_2"],
         loras=[dict(repo=WAN_LORA, weight_name="NSFW-22-H-e8.safetensors", adapter="nsfw_high", scale=1.0),
                dict(repo=WAN_LORA, weight_name="NSFW-22-L-e8.safetensors", adapter="nsfw_low", scale=1.0, transformer_2=True)],
         defaults=dict(steps=30, guidance=5.0, num_frames=121, fps=24, width=1024, height=576)),
    dict(id="wan22-rapid", label="Wan 2.2 Rapid AllInOne v10 (4-step)", kind="i2v",
         repo_id="Phr00t/WAN2.2-14B-Rapid-AllInOne", fp8=["transformer"],
         single_file=dict(repo="Phr00t/WAN2.2-14B-Rapid-AllInOne",
                          filename="v10/wan2.2-i2v-rapid-aio-v10-nsfw.safetensors", base=WAN_BASE),
         defaults=dict(steps=4, guidance=0.0, num_frames=81, fps=16, width=1024, height=576)),
    dict(id="ltx2", label="LTX-Video (2024)", kind="i2v", repo_id="Lightricks/LTX-Video",
         pipeline="LTXImageToVideoPipeline",
         defaults=dict(steps=30, guidance=3.0, num_frames=97, fps=24, width=1024, height=576)),
    # --- MiniMax H3 family + LTX-2.5: run on the local ComfyUI (backend=comfyui); graphs in comfy_h3.py ---
    # LICENCE: MiniMax H3 and its fine-tunes (Pika Flex, HyperFlow, 10Eros, Sulphur) exclude the United States
    # -> private test/comparison only. LTX-2.5 is free under $10M revenue. repo_id is only a label here.
    dict(id="h3", label="MiniMax H3 · 8-step (sound) · #1 open model", kind="i2v", backend="comfyui", repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(graph="h3", unet=H3_FL2VA, loras=[[H3_TURBO8, 1.0]], steps=8, sampler="res_multistep"), defaults=dict(steps=8, guidance=1.0, num_frames=124, fps=24, width=1024, height=576)),
    dict(id="h3-fast", label="MiniMax H3 · 4-step turbo (sound, fastest H3)", kind="i2v", backend="comfyui", repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(graph="h3", unet=H3_FL2VA, loras=[[H3_TURBO4, 1.0]], steps=4, sampler="res_multistep"),
         defaults=dict(steps=4, guidance=1.0, num_frames=73, fps=24, width=832, height=480)),
    dict(id="h3-hyperflow", label="HyperFlow H3 · 8-step (sound) · #2 open model", kind="i2v", backend="comfyui", repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(graph="h3", unet=H3_FL2VA, loras=[[HYPERFLOW8, 1.0]], steps=8, sampler="res_multistep"), defaults=dict(steps=8, guidance=1.0, num_frames=124, fps=24, width=1024, height=576)),
    dict(id="pika-flex", label="Pika H3 Flex · start/end frame (sound) · #3 open model", kind="i2v", backend="comfyui", repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(graph="h3", unet=H3_FL2VA, loras=[[PIKA_FL2VA, 1.0]], sampler="lcm", sigmas=PIKA_SIGMAS), last_frame=True,
         defaults=dict(steps=6, guidance=1.0, num_frames=124, fps=24, width=1024, height=576)),
    dict(id="pika-flex-ref", label="Pika H3 Flex · cast references (sound)", kind="i2v", backend="comfyui", repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(graph="h3ref", unet=H3_REF2VA, loras=[[PIKA_REF2VA, 1.0]], sampler="lcm", sigmas=PIKA_SIGMAS), refs=True,
         defaults=dict(steps=6, guidance=1.0, num_frames=124, fps=24, width=1024, height=576)),
    dict(id="h3-flash", label="HyperFlow H3 Flash 14B · 6-step (sound, light)", kind="i2v", backend="comfyui", repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(graph="h3", unet=H3_FLASH, loras=[], steps=6, sampler="res_multistep"),
         defaults=dict(steps=6, guidance=1.0, num_frames=124, fps=24, width=1024, height=576)),
    dict(id="h3eros", label="10Eros Max (MiniMax H3, NSFW) · 8-step (sound)", kind="i2v", backend="comfyui", repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(graph="h3", unet="10Eros_Max_8stepTurbo_v1.0_hybrid-int8_HQ.safetensors", loras=[], steps=8, sampler="res_multistep"), defaults=dict(steps=8, guidance=1.0, num_frames=124, fps=24, width=1024, height=576)),
    dict(id="h3sulphur", label="Sulphur 3 (MiniMax H3, NSFW) · 8-step (sound)", kind="i2v", backend="comfyui", repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(graph="h3", unet="sulphur3_s3.safetensors", loras=[[H3_TURBO8, 1.0]], steps=8, sampler="res_multistep"), defaults=dict(steps=8, guidance=1.0, num_frames=124, fps=24, width=1024, height=576)),
    dict(id="ltx25", label="LTX-2.5 uncensored · 2-stage (sound, longer clips)", kind="i2v", backend="comfyui", repo_id="Lightricks/LTX-2.5",
         comfy=dict(graph="ltx25", unet="ltx25_uncensored_v1.1-int8.safetensors", te="gemma4_12b_ltx25_uncensored-int8.safetensors",
                    vae="ltx25_uncensored_video_vae.safetensors", avae="ltx25_uncensored_audio_vae.safetensors",
                    upscaler="ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors", lora="ltx-2.5-22b-distilled-lora-450-bf16.safetensors"),
         defaults=dict(steps=11, guidance=1.0, num_frames=121, fps=24, width=1024, height=576)),
    dict(id="framepack", label="FramePack F1 (HunyuanVideo I2V, drift-free long)", kind="i2v",
         repo_id="hunyuanvideo-community/HunyuanVideo",
         pipeline="HunyuanVideoFramepackPipeline", cpu_offload=True,
         framepack=dict(transformer_repo="lllyasviel/FramePack_F1_I2V_HY_20250503",
                        image_encoder_repo="lllyasviel/flux_redux_bfl"),
         defaults=dict(steps=25, guidance=10.0, num_frames=81, fps=16, width=640, height=640)),
]
# DaSiWa-WAN 2.2 I2V 14B TrueVision (civitai.com/models/2272580, Apache-2.0 + no-redistribution addendum): an NSFW-tuned
# High+Low pair on the local ComfyUI. Listed only once both files are in comfy-models/diffusion_models.
import os
DASIWA_DIR = "/mnt/models/comfy-models/diffusion_models"
DASIWA_HI = "DaSiWa_Wan22_I2V_14B_SnatchKiss_HIGH_v11_TrueVision_fp8_mixed.safetensors"
DASIWA_LO = "DaSiWa_Wan22_I2V_14B_SnatchKiss_LOW_v11_TrueVision_fp8_mixed.safetensors"
if all(os.path.isfile(os.path.join(DASIWA_DIR, f)) for f in (DASIWA_HI, DASIWA_LO)):
    MODELS.append(dict(id="wan22-dasiwa", label="DaSiWa Wan 2.2 TrueVision v11 (NSFW, no sound), 24-step", kind="i2v", backend="comfyui",
                       repo_id="civitai:2272580", comfy=dict(graph="wan22", high=DASIWA_HI, low=DASIWA_LO, shift=8.0),
                       defaults=dict(steps=24, guidance=3.5, num_frames=81, fps=16, width=1024, height=576)))
# mzqv video LoRA: Wan 2.2 T2V-A14B low-noise LoRA (musubi-tuner networks.lora_wan, rank 16), trained on T2V and applied
# to DaSiWa's I2V LOW-noise model only (comfy_h3.wan22_graph adds LoraLoaderModelOnly there; the high-noise model is
# untouched). ComfyUI reaches the saves through loras/mzqv_wan -> /mnt/models/wan-train/output_t2v (a symlink, no copies).
# Strength and save are per render (VidReq.lora_strength / lora_file) and listed in the job's "what was sent".
# The plain wan22-dasiwa entry stays as it is (no LoRA); film routes are not switched to this one until it passes its test.
import re as _re
VLORA_ROOT = "/mnt/models/comfy-models/loras"               # ComfyUI loras folder ("omt" in comfyui/extra_model_paths.yaml)
VLORA_SUBS = ("mzqv_wan", "mzqv_wan_conv", "mzqv_wan_ext")  # training saves / converted saves / other files the test script links
VLORA_FINAL = "mzqv_wan/mzqv_wan22_t2v_low_v1.safetensors"
VLORA_STRENGTH = 0.8


def _vlora_step(name):
    m = _re.search(r"-step(\d+)\.safetensors$", name)
    return int(m[1]) if m else 10 ** 9   # the final file (no step number) sorts after every step save


def video_lora_saves(root=None):
    """Every mzqv video LoRA file ComfyUI can load, as names relative to its loras folder (what LoraLoaderModelOnly takes),
    in step order with the final file last, training saves before converted/linked ones."""
    root = root or VLORA_ROOT; out = []
    for sub in VLORA_SUBS:
        d = os.path.join(root, sub)
        if os.path.isdir(d):
            out += [sub + "/" + f for f in os.listdir(d) if f.endswith(".safetensors") and os.path.isfile(os.path.join(d, f))]
    return sorted(out, key=lambda n: (VLORA_SUBS.index(n.split("/")[0]), _vlora_step(n), n))


def video_lora_default(root=None):
    """The save a render gets when it names none: the final file once it exists, else the newest step save, else None."""
    saves = video_lora_saves(root)
    if VLORA_FINAL in saves: return VLORA_FINAL
    own = [s for s in saves if s.startswith(VLORA_SUBS[0] + "/")]
    return own[-1] if own else None


def resolve_video_lora(spec, strength=None, file=None, root=None):
    """What a render of `spec` really gets: None for a model without a video LoRA (plain DaSiWa: no LoRA at all), else
    {"file", "strength"}. strength None = the entry's own; 0 = off (the graph then adds no loader, and says so).
    Raises ValueError for a strength outside 0..2, an unknown save, or no save yet."""
    vl = (spec or {}).get("video_lora")
    if not vl: return None
    s = float(vl.get("strength", VLORA_STRENGTH) if strength is None else strength)
    if not 0 <= s <= 2: raise ValueError(f"video LoRA strength {s:g} is outside 0..2")
    saves = video_lora_saves(root)
    f = file or video_lora_default(root)
    if not f: raise ValueError("no mzqv video LoRA save exists yet (training writes them to /mnt/models/wan-train/output_t2v)")
    if f not in saves: raise ValueError(f"unknown video LoRA save {f!r}: pick one of the {len(saves)} saves ComfyUI can load")
    return {"file": f, "strength": s}


_dasiwa = next((m for m in MODELS if m["id"] == "wan22-dasiwa"), None)
if _dasiwa:
    MODELS.append(dict(_dasiwa, id="wan22-dasiwa-mzqv",
                       label=f"DaSiWa Wan 2.2 TrueVision v11 + mzqv video LoRA at {VLORA_STRENGTH:g} (low-noise model only; NSFW, no sound), 24-step",
                       comfy=dict(_dasiwa["comfy"]), defaults=dict(_dasiwa["defaults"]),
                       video_lora=dict(strength=VLORA_STRENGTH, on="low-noise model only")))   # the save: resolve_video_lora, per render
# mzqv v4.1 (state word second in every caption). Judged best at guidance 4 (soft stays soft, hard works most often).
for _st, _w in (("", "mzqv_ref_v41.safetensors"),):
    MODELS.append(dict(id="qwen-mzqv-v41" + _st,
                       label="Qwen-Image 2.1 + mzqv v4.1 (state word first, " + (_st[2:] + "-step test checkpoint" if _st else "3000 steps") + "), 35-step",
                       kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit", trigger="mzqv",
                       loras=[dict(repo="/mnt/models/omt/ref_lora/mzqv_ref_v41", weight_name=_w, adapter="mzqv", scale=1.0)],
                       defaults=dict(steps=35, guidance=4.0, width=1024, height=1024)))
MODELS.append(dict(id="qwen-mzqv-v41-cam", label="Qwen-Image 2.1 + mzqv v4.1 + QMA camera angles (remix viewpoints)",
                   kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit", trigger="mzqv", camera="qma",
                   loras=[dict(repo="/mnt/models/omt/ref_lora/mzqv_ref_v41", weight_name="mzqv_ref_v41.safetensors", adapter="mzqv", scale=1.0),
                          dict(repo="gribbliest/qwen-image-2.1-qma-camera-angles", weight_name="qwen-image-2.1-qma-camera-angles.safetensors", adapter="qma", scale=1.0)],
                   defaults=dict(steps=30, guidance=3.0, width=1024, height=1024)))
# v4.1 is the default: put it (and its camera variant) first, so page dropdowns and the Remix camera pick find it first
MODELS.sort(key=lambda m: 0 if m["id"] == "qwen-mzqv-v41" else 1 if m["id"] == "qwen-mzqv-v41-cam" else 2)
MODELS = [m for m in MODELS if m["id"] not in {"qwen-base","ltx2","kromoss","juggernaut-moss","wan22-adult"}]

# Per-model prompting guidance, shown inline in the UI and fed to the AI-rewrite system prompt.
GUIDANCE = {
    "qwen-omni-35": "Qwen-Image 2.1 Omni: one rich natural-language description (subject, action, setting, light, framing). For edits/reference, describe the change plainly and what to keep. Put any in-image words in double quotes.",
    "qwen-omni-8": "Qwen-Image 2.1 Omni turbo (8-step): same as the 35-step but a little tighter. Guidance is off, so lean on clear description. Great for fast reference/edit passes.",
    "qwen-mzqv-v4": "Qwen-Image 2.1 Omni + mzqv reference LoRA. Begin the prompt with the trigger word mzqv, then one rich natural-language description (subject, action, setting, light, framing). Put any in-image words in double quotes.",
    "qwen-mzqv-v4-cam": "Qwen-Image 2.1 Omni + mzqv reference LoRA. Begin the prompt with the trigger word mzqv, then one rich natural-language description (subject, action, setting, light, framing). Put any in-image words in double quotes.",
    "qwen-mzqv": "Qwen-Image 2.1 Omni + mzqv reference LoRA. Begin the prompt with the trigger word mzqv, then one rich natural-language description (subject, action, setting, light, framing). Put any in-image words in double quotes.",
    "qwen-base": "Qwen-Image (official): one natural paragraph; it renders text well, so quote any words that should appear. No tag spam.",
    "kromoss": "Kromoss (MOSS-Image): plain descriptive sentences - subject, scene, style, lighting. A little longer gives more control; skip quality-tag spam.",
    "juggernaut-moss": "Juggernaut-Moss (photographic): write like a photo caption - image type, subject (face, hair, clothing, pose), surroundings, light and colour, then camera and lens. Sentences beat tags.",
    "zimage-turbo": "Z-Image Turbo: a short, concrete description is enough. Guidance is 0 (turbo); no negative prompt needed.",
    "zimage": "Z-Image base: concise description; supports a negative prompt and CFG around 4 for finer control.",
    "wan22-adult": "Wan 2.2 (image->video): one tight paragraph of motion - a single continuous action plus camera movement. The picture is the first frame, so describe only what changes. Trigger word nsfwsks for the adult LoRA.",
    "wan22-rapid": "Wan 2.2 Rapid (4-step i2v): short, clear motion description, one action. Fast, low guidance.",
    "wan22-dasiwa": "DaSiWa Wan 2.2 (NSFW i2v, no sound): one short paragraph of motion only (about 100 words at most), one continuous action plus any camera move you want. The picture is the first frame, so never re-describe it. Guidance 3.5, so the negative box works.",
    "ltx2": "LTX-Video: long, exact and directive - describe the opening frame, then each movement in order, then any camera move. It does little you do not ask for.",
    "h3": "MiniMax H3 (first-frame image to video, with sound): the picture is the opening frame, so describe what CHANGES - the motion in order, a camera move, then the sounds. No negative prompt.",
    "h3eros": "10Eros Max (MiniMax H3): first-frame to video with sound. Describe the motion in order and a camera move; the picture is the first frame. 8-step turbo.",
    "h3sulphur": "Sulphur 3 (MiniMax H3): first-frame to video with sound. Describe what changes - motion in order plus a camera move - then the sounds.",
    "framepack": "FramePack F1 (first-frame image to long video): the picture is the opening frame; describe the continuous motion in order plus any camera move. Built to resist drift over longer clips.",
}
for _k in ("qwen-mzqv-v41", "qwen-mzqv-v41-cam"):
    GUIDANCE[_k] = GUIDANCE["qwen-mzqv-v4"]
GUIDANCE["wan22-dasiwa-mzqv"] = (GUIDANCE["wan22-dasiwa"] + " The mzqv video LoRA sits on the low-noise model at the strength"
                                 " shown (0.8 unless you change it for this render); pick plain DaSiWa for no LoRA.")
for _m in MODELS:
    _m["guidance"] = GUIDANCE.get(_m["id"], "")


# ---- Film "Create" routes: presets for the film tab. Each sets the image + video generator and
# their settings; anything not set falls back to that model's own `defaults`. All overridable in the UI.
ROUTES = {
    "fast":   dict(label="Fast", blurb="Fastest drafts - quality and prompt adherence may dip",
                   image=dict(model="qwen-mzqv-v41", steps=15),
                   video=dict(model="wan22-rapid", steps=4, width=832, height=480, fps=16),
                   clip=3),
    "best":   dict(label="Best", blurb="Optimal balance of speed, quality and adherence",
                   image=dict(model="qwen-mzqv-v41", steps=30),
                   video=dict(model="wan22-rapid", steps=6, width=1024, height=576, fps=16),
                   clip=5),
    "robust": dict(label="Robust", blurb="Sound + top quality + adherence, slowest",
                   image=dict(model="qwen-mzqv-v41", steps=40),
                   video=dict(model="h3", steps=8, width=704, height=704, fps=24),
                   clip=5),
}
# Longest single clip (seconds) each video model handles well; longer films get more beats.
CLIP_MAX = {"wan22-dasiwa": 6, "wan22-rapid": 5, "framepack": 20, "h3": 5, "h3eros": 5, "h3sulphur": 5}
# Frame-count rule per video model: "4k+1" (Wan), "4k" (H3 length), "any".
FRAME_RULE = {"wan22-dasiwa": "4k+1", "wan22-rapid": "4k+1", "framepack": "any", "h3": "4k", "h3eros": "4k", "h3sulphur": "4k"}
# Video models that also generate sound.
HAS_SOUND = ["h3", "h3eros", "h3sulphur"]

# ---- video model metadata for the ComfyUI family (added with the A100 build) ----
_H3_IDS = ["h3", "h3-fast", "h3-hyperflow", "pika-flex", "pika-flex-ref", "h3-flash", "h3eros", "h3sulphur"]
CLIP_MAX.update({i: 5 for i in _H3_IDS}); CLIP_MAX["ltx25"] = 10
FRAME_RULE.update({i: "17k+5" for i in _H3_IDS}); FRAME_RULE["ltx25"] = "8k+1"
HAS_SOUND[:] = sorted(set(HAS_SOUND) | set(_H3_IDS) | {"ltx25"})
GUIDANCE.update({
    "h3": "MiniMax H3 (first frame to video, with sound): the picture is the opening frame, so describe what CHANGES - the motion in order (a timeline like [0s-2s] ..., [2s-5s] ... works well), one camera move, then the sounds. No negative prompt.",
    "h3-fast": "MiniMax H3, 4-step turbo: same prompting as H3 - motion in order, a camera move, then the sounds. Keep it to one clear action; the turbo pass favours simple motion.",
    "h3-hyperflow": "HyperFlow H3 (8-step): prompt like MiniMax H3 - what changes from the opening frame, in order, a camera move, then the sounds.",
    "pika-flex": "Pika H3 Flex (start frame, optional end frame, stereo sound): describe how the scene moves from the opening frame to the closing frame (if one is given), in order, then the sounds.",
    "pika-flex-ref": "Pika H3 Flex with reference pictures (stereo sound): <Picture 1> is the opening still and <Picture 2>, <Picture 3>... are the cast, in order. Name them explicitly (e.g. 'the man from <Picture 2>'), say which features must stay exactly the same, then the motion in order, a camera move, and the sounds.",
    "h3-flash": "HyperFlow H3 Flash (14B, 6-step): prompt like MiniMax H3 - motion from the opening frame in order, a camera move, then the sounds.",
    "ltx25": "LTX-2.5 (image to video with synced sound): one exact paragraph - start from the given image, then each action in order, the camera move, and the sounds or spoken lines. Long, precise prompts work best; it does little you do not ask for.",
})
for _m in MODELS:
    if _m["id"] in GUIDANCE: _m["guidance"] = GUIDANCE[_m["id"]]

# the mzqv video LoRA entry takes DaSiWa's clip length and frame rule (same model underneath)
for _t in (CLIP_MAX, FRAME_RULE):
    if "wan22-dasiwa" in _t: _t["wan22-dasiwa-mzqv"] = _t["wan22-dasiwa"]

# hidden until the ComfyUI-HyperFlow-Flash node is installed (needs its own loader + --enable-triton-backend)
_HIDDEN={"h3-flash"}
MODELS[:]=[x for x in MODELS if x["id"] not in _HIDDEN]

# ---- film routes on the A100 stack: every route has sound now ----
ROUTES.update({
    "fast":   dict(label="Fast", blurb="Fastest: H3 4-step turbo, with sound. Quality and adherence may dip",
                   image=dict(model="qwen-mzqv-v41", steps=15),
                   video=dict(model="h3-fast", steps=4, width=832, height=480, fps=24), clip=3),
    "best":   dict(label="Best", blurb="Balanced: HyperFlow H3 (the #2 open video model), with sound",
                   image=dict(model="qwen-mzqv-v41", steps=30),
                   video=dict(model="h3-hyperflow", steps=8, width=1024, height=576, fps=24), clip=5),
    "robust": dict(label="Robust", blurb="Most consistent: Pika H3 Flex with your cast as reference pictures, stereo sound. Slowest",
                   image=dict(model="qwen-mzqv-v41", steps=40),
                   video=dict(model="pika-flex-ref", steps=6, width=1024, height=576, fps=24), clip=5),
})


# ---- OMT loop round 1: Turbo 8-step stills (41 s -> 6 s on the A100, and better on the locked image checks) ----
_v41 = next((x for x in MODELS if x["id"] == "qwen-mzqv-v41"), None)
if _v41:
    _t8 = dict(_v41, id="qwen-mzqv-v41-t8", label="Qwen-Image 2.1 + mzqv v4.1 + Turbo 8-step (fast, guidance off)",
               loras=list(_v41["loras"]) + [dict(repo=OMNI, weight_name="chatrlabs-omni-turbo-8step-fp32.safetensors", adapter="turbo", scale=1.0)],
               defaults=dict(steps=8, guidance=0.0, width=1024, height=1024))
    _t8["guidance"] = GUIDANCE["qwen-mzqv-v41-t8"] = GUIDANCE.get("qwen-mzqv-v41", "") + " Turbo 8-step: guidance is off, so the negative box does nothing."
    MODELS.insert(MODELS.index(_v41) + 1, _t8)
    for _k in ("fast", "best"):
        ROUTES[_k]["image"] = dict(model="qwen-mzqv-v41-t8", steps=8)

# ---- LIVE_PAN2: FastPAN2 576p (Wan 2.2 base, sparse attention, Qwen vision rewriter) via backend/pan2/backends.py ----
MODELS.append(dict(id="fastpan2", label="FastPAN2 576p (prime pick: ~150 s / 5 s clip)", kind="i2v", backend="pan2",
                   defaults=dict(steps=8, guidance=1.0, num_frames=121, fps=24, width=1024, height=576)))
CLIP_MAX["fastpan2"] = 5; FRAME_RULE["fastpan2"] = "4k+1"
GUIDANCE["fastpan2"] = ("FastPAN2 (first frame to video, 576p, no sound): describe the motion in order plus one camera move. "
                        "A vision model rewrites your beat into a full caption from the picture before rendering. Say 'push in' for a slow zoom.")
MODELS[-1]["guidance"] = GUIDANCE["fastpan2"]

HAS_SOUND[:] = sorted(set(HAS_SOUND) | {"fastpan2"})   # LIVE_PAN2_SOUND
MODELS[-1]["label"] = "FastPAN2 576p + sound (prime pick)"
