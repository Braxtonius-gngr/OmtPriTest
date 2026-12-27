# Open Model Test (OMT)

A private web app for testing open image and video models on a rented GPU machine: text to image, image to video, and a film mode that writes a shot list, renders a still and a clip for each shot, and stitches the clips into one movie. The browser is only a remote control; everything runs on the GPU machine.

This repository is the code as it runs on the live box. `CLAUDE.md` holds the working conventions and the loader notes; `BUILD.md` is the original spec.

## What is in it

| Path | What it does |
|---|---|
| `backend/app.py` | The FastAPI server: image, video, sound, library, jobs, film runs, cast lock, box status. |
| `backend/models.py` | The model list: ids, repos, loader extras, defaults, guidance text. |
| `backend/filmrun.py` | The film run store and planner (which step comes next, retries, splits). No torch, so it tests fast. |
| `backend/castlock.py`, `checks.py`, `detectors.py`, `splitter.py` | Cast Lock looks, the face / pose / must-show checks, and beat splitting. |
| `backend/extend.py` | Extend a picture past its edges: sizes, the gray canvas, and putting the original back. |
| `backend/comfy_h3.py` | Client for the local ComfyUI (the MiniMax H3 family, LTX-2.5, Wan graphs). |
| `backend/pan2/` | FastPAN2 image-to-video through ComfyUI, with its caption rewriter prompt. |
| `backend/writerprompts*.py`, `writers_api.py`, `rewrite_util.py` | The film writer's prompts, presets and API. |
| `backend/stacks.py`, `privacy.py`, `promptrefs.py`, `jobsent.py` | PIN-locked stacks, hidden prompts, prompt references, and the "what was sent" record. |
| `backend/turns.py` | Whose turn it is on the graphics card: first come, first served, and a waiting job can leave the line. |
| `backend/libmeta.py`, `marks.py`, `clipcheck.py` | Sizes and small pictures for the Library, the Good and Bad marks, and the quick check that flags broken clips (no AI). |
| `backend/timing.py` | How long each model really takes here, for the times the pages show. |
| `backend/ping.py` | One line to your phone when a film or a clip is done and nobody is looking at OMT. |
| `backend/idle.py` | Since when nobody uses OMT: the clock behind "Sleep by itself". |
| `backend/tests/` | Unit tests (pytest). |
| `frontend/` | Vanilla JS single-page app, served from `/static`. No build step. |
| `omt.sh` | One entry point: `setup`, `start`, `stop`, `restart`, `status`, `logs`, `smoke`, `check`. |
| `omt.env` | Read by `omt.sh start`: the writer model and the settings below. |

## The pages

| Page | What you do there |
|---|---|
| **Make** | Pictures, edits, extended pictures, angles and clips on one screen. The newest result fills it; the gold button makes the next one. |
| **Library** | Everything made so far: search, filters, stacks, Good and Bad marks, a review of clips that look broken, and every tool that works on a picture. |
| **Film** | Idea, cast, beats: one beat at a time on a big screen, all of them in a strip below it. |
| **Activity** | What is being made, what waits, the box, the ping to your phone, what finished and why something failed. |
| **More** | One search over every switch and tool, then Prompt Lab, Captions, the writers' prompts, models and settings. |

- A render goes on when the phone locks or the page closes. The page finds it again.
- When a film or a clip is done and you are not looking at OMT, your phone gets one line about it: what kind of thing, how many beats, how long it took, never what is in it. For this, put the address of an [ntfy](https://ntfy.sh) topic or a Discord webhook in `data/ping_url`, one line. Who knows that address can read the lines, so keep it out of the repository. The switch and a test are in Activity, The box.
- "Sleep by itself" (Activity, The box) turns the box off after 30 minutes without a tap or a render. OMT only keeps the clock and holds no key of your provider. A small service of yours on the box does the rest, so it also works when OMT is down. Twice a minute it sends `POST /api/autohib` with `{"watch": true, "used": ""}` (`used`: what somebody does outside OMT, such as "a terminal") and gets `enabled`, `minutes`, `idle_s`, `busy` and `keep_until` back. Without such a service the switch says that it can't. A page left open on another screen does not keep the box on.
- What OMT adds to a prompt is always shown before it is sent, under "What gets sent".
- Old addresses such as `#/image` and `#/video` still open the right place.

## New pages on the box, and the way back

The pages are plain files, so today's can stay beside the new ones. In the project folder on the box:

```bash
mkdir -p frontend_old && cp -r frontend/. frontend_old/
```

Then copy the new `backend/` and `frontend/` over and restart:

```bash
bash omt.sh restart
```

The new pages are at `/`, the ones from before at `/old`, on the same server with the same Library. To go back for good, swap the two folders and restart:

```bash
mv frontend frontend_new && mv frontend_old frontend && bash omt.sh restart
```

Nothing in `out/` or in the existing files of `data/` is changed. New in `data/` are `marks.json`, `sizes.json` and `timings.json`; without them OMT starts them again.

## Running it

```bash
bash omt.sh setup
```

```bash
bash omt.sh start
```

The server listens on port 8000 and has no login of its own. Keep that port closed to the internet and put a login in front of it (the live box uses Caddy with basic auth, and a firewall rule on the model ports).

Three helpers run beside the server on the same machine:

- **Ollama** on port 11434: the film writer and the FastPAN2 caption rewriter.
- **ComfyUI** on port 8188: FastPAN2 and the other ComfyUI video models.
- **MMAudio**, started per clip, for the sound pass.

Models and weights are not in this repository. They live on the machine's data volume (`/mnt/models`).

## Two graphics cards

With `OMT_GPU_SPLIT=1` in `omt.env`, OMT expects two cards and a second ComfyUI on port 8189 bound to card 0 (the first stays on 8188, card 1):

- Nothing is unloaded to make room: the writer and image model stay on card 0, video and sound on card 1.
- Film mode renders two FastPAN2 clips at once, one per card.

Without the setting, OMT behaves exactly as before on one card.

Measured on 2026-12-21 with the same 4-shot film (4 stills, 4 five-second FastPAN2 clips at 576p with the sound pass):

| Setup | Film time |
|---|---|
| One A100 80 GB | 1,011 s |
| Two A100s, clips one after another | 917 s |
| Two A100s, two clips at once | 519 s |

Start the second ComfyUI with `--cuda-device 0 --port 8189` and its own `--output-directory` and `--temp-directory`. Give Ollama a long `OLLAMA_KEEP_ALIVE` so the writer stays loaded.

## Tests

```bash
.venv/bin/python -m pytest -q backend/tests --ignore=backend/tests/test_strip_old.py
```

`test_strip_old.py` needs a script that lives outside this repository on the box. As of 2026-12-27, away from the box: 961 pass, 11 skipped, 3 fail (`test_detectors.py`, only because `onnxruntime` is not installed there). The page tests need `node`.

## Licences of the models

Model licences differ and some forbid commercial use or use in some countries (the MiniMax H3 family excludes the United States). Check each model's licence before using its output for anything but private testing.

The picture extender (`PrunaAI/P-Q-Image-2.1-Outpaint` on Qwen-Image 2.1) is under a research licence: non-commercial use only.
