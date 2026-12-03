# Loader extras (applied server-side when a request's model_id + repo_id match an entry here):
#   loras:       [{repo, weight_name, adapter, scale, transformer_2?}]  loaded on top of repo_id
#   pipe_kw:     extra kwargs for from_pretrained (e.g. custom_pipeline / trust_remote_code)
#   pipeline:    diffusers pipeline class name to load with instead of model_index.json's class
#   single_file: {repo, filename, base} - transformer from a single checkpoint, rest from `base`
#   fp8:         component names stored in fp8, computed in bf16 (to fit 48 GB VRAM)
OMNI = "chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1"
WAN_LORA = "lopi999/Wan2.2-I2V_General-NSFW-LoRA"
WAN_BASE = "Wan-AI/Wan2.2-I2V-A14B-Diffusers"

MODELS = [
    dict(id="qwen-omni-35", label="Qwen-Image 2.1 Uncensored Omni, 35-step",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit",
         loras=[dict(repo=OMNI, weight_name="chatrlabs-omni-lora-v0.1-bf16.safetensors", adapter="omni", scale=1.0)],
         defaults=dict(steps=35, guidance=4.0, width=1024, height=1024)),
    dict(id="qwen-omni-8", label="Qwen-Image 2.1 Uncensored Omni, 8-step (turbo)",
         kind="t2i", repo_id="Qwen/Qwen-Image-2.1", ref_mode="edit",
         loras=[dict(repo=OMNI, weight_name="chatrlabs-omni-lora-v0.1-bf16.safetensors", adapter="omni", scale=1.0),
                dict(repo=OMNI, weight_name="chatrlabs-omni-turbo-8step-fp32.safetensors", adapter="turbo", scale=1.0)],
         defaults=dict(steps=8, guidance=0.0, width=1024, height=1024)),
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
    # --- MiniMax H3 family: runs on the ComfyUI box (backend=comfyui), not diffusers. ---
    # LICENCE: MiniMax H3 + fine-tunes exclude the United States -> private test/comparison only.
    # repo_id is a label only (the ComfyUI backend ignores it; it loads the `comfy` files below).
    dict(id="h3", label="MiniMax H3 (ComfyUI - private test only)", kind="i2v", backend="comfyui",
         repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(unet="minimax_h3_fl2va_pruned_int8_convrot.safetensors", lora=True),
         defaults=dict(steps=8, guidance=1.0, num_frames=124, fps=24, width=704, height=704)),
    dict(id="h3eros", label="10Eros Max v1.0 (MiniMax H3, ComfyUI - private test only)", kind="i2v", backend="comfyui",
         repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(unet="10Eros_Max_8stepTurbo_v1.0_hybrid-int8_HQ.safetensors", lora=False),
         defaults=dict(steps=8, guidance=1.0, num_frames=124, fps=24, width=704, height=704)),
    dict(id="h3sulphur", label="Sulphur 3 (MiniMax H3, ComfyUI - private test only)", kind="i2v", backend="comfyui",
         repo_id="Comfy-Org/MiniMax-H3",
         comfy=dict(unet="sulphur3_s3.safetensors", lora=True),
         defaults=dict(steps=8, guidance=1.0, num_frames=124, fps=24, width=704, height=704)),
]

# Per-model prompting guidance, shown inline in the UI and fed to the AI-rewrite system prompt.
GUIDANCE = {
    "qwen-omni-35": "Qwen-Image 2.1 Omni: one rich natural-language description (subject, action, setting, light, framing). For edits/reference, describe the change plainly and what to keep. Put any in-image words in double quotes.",
    "qwen-omni-8": "Qwen-Image 2.1 Omni turbo (8-step): same as the 35-step but a little tighter. Guidance is off, so lean on clear description. Great for fast reference/edit passes.",
    "qwen-base": "Qwen-Image (official): one natural paragraph; it renders text well, so quote any words that should appear. No tag spam.",
    "kromoss": "Kromoss (MOSS-Image): plain descriptive sentences - subject, scene, style, lighting. A little longer gives more control; skip quality-tag spam.",
    "juggernaut-moss": "Juggernaut-Moss (photographic): write like a photo caption - image type, subject (face, hair, clothing, pose), surroundings, light and colour, then camera and lens. Sentences beat tags.",
    "zimage-turbo": "Z-Image Turbo: a short, concrete description is enough. Guidance is 0 (turbo); no negative prompt needed.",
    "zimage": "Z-Image base: concise description; supports a negative prompt and CFG around 4 for finer control.",
    "wan22-adult": "Wan 2.2 (image->video): one tight paragraph of motion - a single continuous action plus camera movement. The picture is the first frame, so describe only what changes. Trigger word nsfwsks for the adult LoRA.",
    "wan22-rapid": "Wan 2.2 Rapid (4-step i2v): short, clear motion description, one action. Fast, low guidance.",
    "ltx2": "LTX-Video: long, exact and directive - describe the opening frame, then each movement in order, then any camera move. It does little you do not ask for.",
    "h3": "MiniMax H3 (first-frame image to video, with sound): the picture is the opening frame, so describe what CHANGES - the motion in order, a camera move, then the sounds. No negative prompt.",
    "h3eros": "10Eros Max (MiniMax H3): first-frame to video with sound. Describe the motion in order and a camera move; the picture is the first frame. 8-step turbo.",
    "h3sulphur": "Sulphur 3 (MiniMax H3): first-frame to video with sound. Describe what changes - motion in order plus a camera move - then the sounds.",
}
for _m in MODELS:
    _m["guidance"] = GUIDANCE.get(_m["id"], "")
