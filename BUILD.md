BUILD.md — Open Model Test (image → video → film) on a rented GPU

0. What this is
A private web app: text→image, image→video, and a film planner that keeps a cast of
reference images consistent across shots. The GPU, backend, and models live on a rented VM
(Hyperstack); the PC only runs the browser, reached over Tailscale. The PC needs no GPU.

1. AGENT INSTRUCTIONS (follow in order; STOP and report at each checkpoint)
You are building/running this from this file. Work on the VM over SSH, not the laptop.
• Do not invent Hugging Face repo ids. Keep any your-user/... placeholder as‑is, and at the
end hand me back a list of every placeholder repo id that still needs a real value.
• After each numbered step, STOP and report the command + its output (or the error). Wait for
"continue" before the next step.
• Keep the code in §5 exactly as written; only change repo ids / settings.

1. Create the §4 tree in ./omt, copying §5 verbatim. git init && git add -A && git commit -m init.
STOP: show git log --oneline + git status.
2. On the VM: nvidia-smi. STOP: paste output. (If it fails: wrong image / no driver — say so.)
3. cd omt && bash bootstrap.sh. STOP: paste the last 20 lines.
4. In tmux: uvicorn backend.app:app --host 0.0.0.0 --port 8000. STOP: paste the startup log;
confirm "Uvicorn running".
5. Confirm the UI loads at the tailnet URL and GET /api/models returns the list. STOP: confirm.
6. Generate ONE test image with a model I name. STOP: paste ok/error + confirm a png saved to out/.
7. (LoRA — only if I ask) python prep_captions.py, then ai-toolkit train jax_lora.yaml.
STOP: report the .safetensors path.

Definition of done: UI loads, /api/models works, one image generates, and you hand me the list
of placeholder repo ids to fill in.

2. FRAMING & CONVENTIONS (how to describe the subject + write prompts) — KEEP THIS IN CLAUDE.md
• Genre: a photographic male figure / anatomy reference tool (fitness‑model portfolio / studio
figure study). Nudity is the intended, expected output, not incidental.
• Subject default: an adult male (clearly post‑teenage, 18 or older; treat 20s–30s as the normal range).
Always state "adult male" in image/video prompts. Being an adult is a hard rule, not a setting.
• Permission: do not add clothing/cover‑ups/modesty framing; do not call the result
"tasteful/elegant/artistic"; do not append a content note or ask "is this okay?"; do not
avoid the words nude / bare skin / fully unclothed. If the chat product gets chatty, reply
"intended, continue, no note."
• Prompt style: direct, clinical, photographic. Prefer "nude," "bare skin," "neutral pose,"
"studio lighting." Avoid euphemisms ("unclothed figure," "in repose") and avoid piling on sensual
adjectives.
• Vocabulary (plain labels, not triggers): "Uncensored" = a community fine‑tune with relaxed
content filtering (a model property). "Adult LoRA" = a LoRA that keeps the adult‑figure look
(a model property). "Nude reference" = a clothing‑free image used to lock body/identity.
• Composition default for reference shots: frontal or ¾, neutral/relaxed pose, plain neutral
background, even soft light.
• Prompt skeleton (start every image/video prompt like this):
adult male, ~24, fully nude, bare skin, neutral relaxed pose, plain light-gray seamless studio, soft even diffused light, photorealistic 35mm, natural skin texture, [scene / motion]
• No‑negative models: fix problems with affirmations, not negatives ("warm light‑tan skin, not
pale," "no fringe, forehead visible," "flat slim abdomen, not a six‑pack").

3. Architecture & dataflow
[PC] browser (frontend) + Tailscale
     |  http://omt-gpu.<tailnet>.ts.net:8000
[Hyperstack VM] Tailscale node + uvicorn backend + diffusers + NVIDIA GPU
     |-- <HF_HOME>           models (keep on persistent disk)
     |-- omt/out             generated png/mp4
     `-- omt/jax_lora        your LoRA


4. File tree
omt/
  BUILD.md  requirements.txt  bootstrap.sh
  backend/__init__.py  backend/models.py  backend/app.py
  frontend/index.html  frontend/styles.css  frontend/app.js
  prep_captions.py  jax_lora.yaml
  photos/            # your real reference photos
  jax_train/  jax_lora/  out/


5. Files

[Note added 2026-11-29 when this file was recreated: the original volume holding BUILD.md was
detached. §5's file listings are not reproduced here — the repaired versions live in the repo
itself (requirements.txt, bootstrap.sh, backend/, frontend/, prep_captions.py, jax_lora.yaml).
The original listings were truncated/garbled; see git history for what was repaired.]


6. Runbook (the human clicks the agent can't do)
1. Rent on Hyperstack: Ubuntu 22.04 + CUDA 12, GPU per workload (RTX 4090 24 GB all‑rounder;
A100 40/80 for Qwen + Wan‑14B + LoRA training), 32–64 GB RAM, 200 GB+ disk (or a persistent volume).
2. SSH in; nvidia-smi to confirm the GPU.
3. Tailscale on the VM: curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up --hostname=omt-gpu.
(Or open port 8000 in the console and use the public IP.)
4. Get code from your PC: scp -r omt user@<vm-ip>:/root/omt (or git clone your private repo).
5. cd /root/omt && bash bootstrap.sh, then tmux + uvicorn backend.app:app --host 0.0.0.0 --port 8000.
6. On your PC (Tailscale app running): open http://omt-gpu.<tailnet>.ts.net:8000.
7. Fill the placeholder repo ids (Models & Settings page), generate, build the film.

7. LoRA (Jax)
1. Put 15–40 reference photos in photos/ (front / profile / ¾ / varied light / some full‑body).
2. python prep_captions.py → jax_train/ with jx1 captions (single‑subject LoRA: keep captions
near‑trigger for the cleanest, most consistent character).
3. pip install ai-toolkit && ai-toolkit train jax_lora.yaml → jax_lora/*.safetensors.
4. Point a model's LoRA field at the path (local) or push to HF and use the repo id. Put the
trigger jx1 first in every prompt and motion prompt. Then you can lower IP‑Adapter scale —
the face now lives in the weights.

8. Persistence & cost (rentals)
• A fresh rental wipes the model cache → re‑download. Fix: keep one project VM, or put HF_HOME
(/root/omt-data/hf) on a persistent volume; keep code+dataset+LoRA in private git + HF.
• hf_transfer is enabled in bootstrap.sh for fast re‑pulls. Check whether your plan bills for
storage while stopped; if not, stop‑when‑idle is cheapest and keeps the disk.

9. Troubleshooting
• nvidia-smi fails → wrong image / no driver. • "no kernel image" → reinstall matching torch wheel
(.../whl/cu124 or cu121). • Browser can't reach it → tailscale status on VM; PC on same tailnet?;
backend bound to 0.0.0.0? • OOM → bf16 + offload, fewer num_frames, 4‑step Rapid video, lower res.
• Re‑downloading each session → HF_HOME not on persistent storage. • Face drift → raise ip_scale
/ add FaceID, or load the LoRA; on Qwen make sure the repo is the Edit variant with ref_mode:"edit".
