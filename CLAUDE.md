# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What it is

Open Model Test is a private web app for text→image, image→video, and a "film" planner that keeps a cast of up to 4 reference images consistent across shots. Everything runs on a rented GPU VM (Hyperstack, RTX A6000 48 GB, 56 GB RAM). The user's PC only opens a browser. `BUILD.md` is the original spec. Its §5 file listings were garbled and truncated, and the repaired code in this repo supersedes them.

## Working conventions on this VM

This VM runs Ubuntu 24.04; BUILD.md assumes 22.04, so check version-specific steps.
- Don't reboot or change system config (networking, fstab, boot) without confirming first.
- Before any system-level change (apt install, service restarts, firewall), say what you'll change and why, then wait for an OK.
- Prefer user-level installs (venv, `pip install` inside `.venv`) and use sudo sparingly.
- Run long tasks (bootstrap, uvicorn, training, downloads) in tmux.
- Keep work inside the project folder rather than `/tmp` or `~`.
- After significant changes, verify with real command, build or server output rather than assumptions.

## Storage

- **Project:** `/mnt/models/omt`, on the 500 GB volume mounted at `/mnt/models` (fstab, by UUID, `nofail`).
- **Model cache:** `HF_HOME=/mnt/models/hf`. All 10 slots' weights are downloaded there (≈339 GB used, ≈128 GB free). The `ltx2` slot is 2024's LTX-Video, not LTX-2.5: the real LTX-2.5 uncensored (`ChrisColeTech/LTX-2.5-uncensored-v1.1-FP8`) is ComfyUI-only and needs the gated official config.
- **Re-downloading:** `/mnt/models/fetch_models.py` re-downloads only the files each pipeline needs. It runs with the separate venv at `/mnt/models/.tools`.
- **Old volume:** the original 49 GB volume (`LABEL=work`, `/mnt/work`) was detached on purpose. Its fstab line was removed; backups are at `/etc/fstab.bak-20261129*`. The `ephemeral0` fstab line belongs to cloud-init: leave it.

## Commands

`omt.sh` wraps everything below: `bash omt.sh setup|start|stop|restart|status|logs|smoke|autostart|check` (DATA_DIR defaults to /mnt/models). The raw commands, for reference:

```bash
DATA_DIR=/mnt/models bash bootstrap.sh     # venv + deps; DATA_DIR makes HF_HOME=/mnt/models/hf
# server (in tmux session omt-server):
source .venv/bin/activate && export HF_HOME=/mnt/models/hf HF_HUB_ENABLE_HF_TRANSFER=1
uvicorn backend.app:app --host 0.0.0.0 --port 8000
curl localhost:8000/api/models             # smoke test
```
Run tmux sessions as a plain shell and `send-keys` the command into them. If uvicorn is the session's only command, Ctrl-C ends the session.

Browser access is over Tailscale (VM hostname `omt-gpu`): `http://omt-gpu.tail34760a.ts.net:8000`, or `http://100.114.250.70:8000`. The server has no auth and binds 0.0.0.0, so don't open port 8000 publicly. The fallback is an SSH tunnel: `ssh -L 8000:localhost:8000 ubuntu@<vm-public-ip>`.

Unit tests: `.venv/bin/python -m pytest -q backend/tests --ignore=backend/tests/test_strip_old.py`. They need no graphics card; the page tests run parts of the scripts in `node`. There is no linter. The end-to-end check is `.venv/bin/python scripts/smoke_test.py [model_id ...]`, run against the live server. It sends each model one small request and writes `logs/smoke_results.json`. HTTP 200 doesn't prove the output is valid (FP8 or LoRA bugs can return noise), so look at the images in `out/` too.

Installed beyond the spec's list, all needed at runtime:
- `torchvision`: the Qwen-Image-2.1 processor.
- `peft`: any LoRA.
- `ftfy`: Wan prompt cleaning, checked at import time, so restart the server after installing it.
- `sentencepiece` and `protobuf`: LTX ships only `spiece.model`.
They're in `requirements.txt` and `bootstrap.sh`.

## Architecture

- **`backend/models.py`**: the `MODELS` list. Each entry has `id`, `kind` (`t2i` | `i2v`), `repo_id`, `ref_mode` (`none` | `edit` | `ipadapter`) and `defaults`, plus optional loader extras:
  - `loras`: a list of `{repo, weight_name, adapter, scale, transformer_2?}`
  - `pipe_kw`: extra `from_pretrained` kwargs. The MOSS models use `custom_pipeline="pipeline_moss_image", trust_remote_code=True`, which runs Python code from those repos.
  - `pipeline`: a pipeline class name that overrides `model_index.json`. LTX's repo index says `LTXPipeline`, which is text→video, so the entry forces `LTXImageToVideoPipeline`.
  - `single_file`: the transformer comes from a ComfyUI checkpoint, and everything else from `base`. Used for the Wan Rapid AIO entry.
  - `fp8`: components stored in FP8 and computed in bf16, so they fit in 48 GB.
- **`backend/app.py`** (FastAPI, single process):
  - **How a request finds its model:** the frontend sends `repo_id` plus `model_id`. `_spec()` applies the loader extras only while the request's `repo_id` still matches that entry. A custom repo or a Settings override gets a plain load.
  - **Loading:** `_load()` keeps **one pipeline resident** and evicts everything else on a model switch. Non-obvious rules, each learned from a crash:
    - **Load from cache paths, not repo ids.** Repos load from their cached snapshot path (`_local()`). diffusers' sharded loader calls the Hub API even when everything is cached, and that call failed intermittently.
    - **FP8 components go straight to the GPU.** Each loads with `device_map="cuda"` and is cast there. Staging two 14B Wan transformers in CPU RAM OOM-killed the server.
    - **Pre-built components need `_assemble()`.** When the loader supplies its own components (FP8 or single-file), the pipeline is built from `model_index.json` by hand. `from_pretrained` silently reloads components whose `__init__` arg has a default, such as Wan's `transformer`/`transformer_2`, even when they're passed in.
    - **LoRAs go on before the FP8 cast.** LoRAs for an FP8 component are applied while it's still bf16, and `lora_` layers are excluded from casting. PEFT creates LoRA weights in the base layer's dtype, and FP8 storage breaks the matmul.
  - **One request shape for every model:** `_accepted()` filters call kwargs against the pipeline's `__call__` signature, so the same request works across Qwen, MOSS, Wan and LTX. Unsupported kwargs are dropped silently.
  - **Reference images by `ref_mode`:**
    - `edit` passes them as `image`.
    - `ipadapter` passes them as `ip_adapter_image`. The h94 adapter is for SDXL and probably doesn't fit the MOSS models, so a failed load only prints a warning.
  - **I/O:** images and videos travel as base64 data URLs. Generated files are also written to `out/`.
  - **Negative prompt:** `negative_prompt` is sent only when non-empty. The MOSS pipeline crashes on `None`.
  - **Live progress:** `_Watch` temporarily wraps `pipe.scheduler.step`, the one hook every pipeline shares (MOSS has no `callback_on_step_end`). It publishes the step count, plus a small preview at most once a second, to `_prog`; the frontend polls `GET /api/progress` and matches the request's `job` id. The preview decodes the predicted clean image (x₀ = xₜ − σ·v, or a multistep scheduler's own `model_outputs[-1]`), not the noisy xₜ, which decodes as static. Downscaled latents go through the VAE with per-family unpacking in `_decode_preview`. Video previews show the last latent frame. Any preview error only disables previews for that run. The 4-step Rapid model's mid-run previews are genuinely noisy.
  - **Image resizing:** `_pil()` centre-crops inputs to the requested size (`ImageOps.fit`). The spec's original plain resize stretched them.
- **Jobs outlive the page.** `/api/image|video|extend|audio` take `background: true` and answer with a job id at once; without it they answer as before, when the render is done. `backend/turns.py` hands out the card in order. The page follows everything in `/api/jobs` (one poller, `activity.js`) and finds its own batches again after a reload. A batch goes in as one `POST /api/batch {shared, each}` (every picture is still a job of its own, through `image()`), so a page that closes right after the tap cuts nothing off; what never arrived is said by `arrived()` in `make.js`. A FastPAN2 clip on the only card calls `_writer_room` first: with the picture models still loaded the clip fails, and a writer that fits only partly takes minutes. A program that does a job's work is started with `_run_for`, so Stop can end it; whether a result may go into a PIN stack is decided when the request comes in (`_note_stack`), because the PIN can run out while it waits.
- **How long a film still takes:** `filmrun.eta_s` counts every kind of step by itself (a still takes seconds, a clip minutes): the run's own times, else what `_step_secs` measured on this box. It also expects as many second tries (`auto_retry_checks`) as the run had so far. `/api/jobs` gives it to the film's job as `left_s`, and the pages say that number. They never guess a film's time from its step count. A film never holds the card, only the step it is at does, and what waits goes before its next step: "starts in" on Make counts to the end of that step.
- **The ping:** `_job_close` hands a film that ended, or a clip made by itself, to `ping.py`. It waits 20 seconds for a page in use to show it (pages send `idle`, the seconds since they were last touched, with `/api/jobs`), then sends one line to the address in `data/ping_url`. Clips in a row are told together. The line holds kinds, numbers and times only: never put a prompt, a title or a file name in it, and never show the address on a page, in an answer or in the log.
- **Sleep by itself:** `idle.py` keeps `_LAST_ACT`, when somebody last used OMT. A job counts when it opens and closes, and `_hib_state` holds the clock while one runs, so a job must always be closed, also when it could not start. People count only by touching a page: every page tells `/api/jobs?idle=` how many seconds ago that was (`activity.js`; `touch.js`, which the server puts into the pages at `/old`). What a page asks for or sends is no sign of somebody, for an open page does that by itself all night. OMT has no provider key and never turns the machine off; a service outside this repository does, over `POST /api/autohib` (`watch`, `used`).
- **What the Library knows about a file:** `libmeta.py` (size, length, small pictures at `/api/thumb/<file>`), `marks.py` (Good/Bad in `data/marks.json`), `clipcheck.py` (faults of a finished clip, no AI). In `/api/library` a missing `faults` means never checked; an empty list means checked and nothing found. A file in a hidden stack is never named. `?files=a.png|b.mp4` asks for named files only, by the same rules. `/api/jobs` and `/api/library` both carry `lib`, a number that is another one after every change to an item, a mark or a stack: that is how an open Library notices what another device did (`libNews` in `app.js`, `wallSync` in `library.js`). `POST /api/marks` marks what is there and counts the rest as `gone`, without naming it.
- **`frontend/`**: vanilla JS and CSS, no build step, a hash router, served from `/static`. Load order matters and is in `index.html`; raise a file's `?v=` when you change it.
  - `omt.css` is the look (loaded last), `pages.css` the pages behind the tabs, `library.css` the Library and the viewer, `show.css` the big progress panel.
  - `ui.js` (`window.UI`): sheets, questions, messages, icons. `make.js` (`window.OMTMake`): the Make screen. `app.js`: the forms, what is sent, and Film, Activity, Prompt Lab, Captions, Settings. `library.js`: wall, viewer, review, stacks. `more.js`: the search and the switches. `priv.js`, `final.js`: hidden prompts, and the exact text before it is sent.
  - The page's list of pictures is `state.library` (the newest 400) plus what it works with (`libKeep`). `libItem(id)` answers null for anything else: never make up an item from its name. Every refresh asks the server about the kept ones, so a deleted or hidden picture leaves every box at once.
  - Words taken from a Library item, a saved preset or the Prompt Lab are only lent to a box (`OMTPriv.lend`): while prompts are hidden, or once they are hidden again, it holds them as a reference.
  - Film draws its beats anew on many occasions (`drawShots`). A beat being made is in `GOING`: its line, its progress and its Cancel are moved into the new drawing (`goOn`). Don't keep such state only in the page's elements.
  - `/old` serves `frontend_old/` when that folder exists (README, "the way back").
  - The browser keeps settings, the film and chosen seeds in `localStorage`; pictures and clips live on the server (`out/`), uploads too (`/api/upload`).

## Rules for the pages

`backend/tests/test_front_end.py` and `test_privacy.py` hold most of these.
- Every control id stays. The forms were laid out again; what is sent is read from the same fields.
- A prompt is shown only where `OMTPriv.unlocked||!OMTPriv.hiding` is tested on the same line of code.
- Nothing is added to a prompt that "What gets sent" does not show, and nobody's age is guessed or written into it. The underage check has no switch.
- No `alert`, `confirm` or `prompt`: use `UI.ask`, `UI.askText`, `UI.toast`. No emoji as icons: use `UI.ic`.
- Things to tap are 44 px, fields have 16 px type (an iPhone zooms in on less), nothing is under 13 px, everything works by keyboard, nothing moves when motion is switched off.
- Gold marks what is live: the button that makes something, a render, what is chosen. Nothing else is gold.

## Conventions from BUILD.md

- **Never invent Hugging Face repo ids.** The spec's MiniMax entry (`MiniMax/MiniMax-Hailuo-02`, not public) was removed. The real `MiniMaxAI/MiniMax-H3` needs 210 GB and more than 48 GB of VRAM.
- When running the BUILD.md bring-up steps, stop after each step, report the command and its output, and wait for the user's OK.
- Prompts for models that don't use negative prompts should state the fix as an affirmation (e.g. "forehead visible" rather than a negative prompt).
- **Trigger words:** put `nsfwsks` in motion prompts for the Wan adult LoRA. When the user's own LoRA is loaded, put `jx1` first in every prompt.
- Troubleshooting (BUILD.md §9):
  - "no kernel image": install the torch wheel that matches the CUDA version.
  - Out of memory: use fewer `num_frames`, a lower resolution, or the 4-step Rapid model.
  - Face drift: raise `ip_scale`, load the LoRA, or check `ref_mode`.
