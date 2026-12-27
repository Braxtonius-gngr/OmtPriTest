# OMT front end Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One screen to make pictures and clips from a phone, a library that says which clips are broken, and nothing lost from today's pages.

**Architecture:** The request-building code and every field id in `frontend/app.js` stay. The forms are laid out again as five mode panels whose field groups are sheets, inside a new shell (`omt.css`, `ui.js`, `make.js`, `more.js`). The server gains five small modules (turns, sizes, marks, clip check, timings) wired into `backend/app.py`.

**Tech Stack:** FastAPI, Python 3.12, Pillow, numpy, imageio-ffmpeg (all installed on the box already); plain JavaScript and CSS, no build step.

**Spec:** `docs/superpowers/specs/2026-12-27-omt-front-end-design.md`

**Execution:** native, one session, in task order. The owner approved the design and asked for a draft pull request; nothing is merged or installed on the box without a separate yes.

## Global Constraints

- No build step, no framework, no new Python packages, no model files.
- Existing tests are not edited, skipped or removed. Baseline here: 702 passed, 11 skipped, 3 failed (`test_detectors`, only because `onnxruntime` is not installed in the build container).
- No words are added to a prompt that the page does not show.
- Text that can hold a prompt is shown only when `OMTPriv.unlocked||!OMTPriv.hiding`, tested on the same line.
- A file in a hidden stack is never named by any new endpoint.
- The underage check has no switch.
- 44 px targets, 16 px inputs, nothing under 13 px, keyboard works, no motion under `prefers-reduced-motion`.
- Every control id in today's pages still exists after the change (Task 7's list).
- Without `background`, `/api/image`, `/api/video` and `/api/extend` answer exactly as today.

## Review Focus

1. The phone locks or the page closes in the middle of a batch: the batch finishes, and the page shows it again when it comes back. (Task 2, Task 8)
2. Prompts are hidden: the caption, the reel, the deck, the viewer and Activity show no prompt, and a held prompt is still sent. (Task 8, Task 9)
3. A picture sits in a hidden stack: it is missing from the reel, the pickers, the counts and the marks. (Task 3, Task 4)
4. The first run on an empty library: Make says what to do instead of showing an empty frame. (Task 8)
5. An item older than the newest 400 is sent from the Library to Make: it still becomes the picture to work from. (Task 8)

---

### Task 1: Turns on the graphics card

**Files:** Create `backend/turns.py`, `backend/tests/test_turns.py`. Modify `backend/app.py` (`_gpu`, the five places that wait for it).

**Interfaces:** Produces `Turns.acquire(blocking=True, timeout=-1, stop=None) -> bool`, `.release()`, `.locked() -> bool`, `.waiting() -> int`, and use as a `with` block; in `app.py`, `_turn(job) -> bool` and `_left_line()`.

- [ ] **Step 1:** Tests: `test_first_come_first_served` (three threads queue in order 1, 2, 3 and run in that order), `test_stop_leaves_the_line` (`stop` turning true returns `False` within a second and the next in line still gets its turn), `test_plain_lock_calls_still_work` (`acquire(blocking=False)` false while held, `with`, `locked()`), `test_release_unheld_raises` (`RuntimeError`).
- [ ] **Step 2:** `pytest backend/tests/test_turns.py -q` fails on the import.
- [ ] **Step 3:** Implement with one `threading.Condition` and a `deque` of tickets; `stop` is asked at least every 0.5 s. In `app.py`, `_gpu = Turns()`; image, extend, video, ComfyUI video, FastPAN2 slot and the sound pass wait with `_turn(r.job)`, which passes `stop=lambda: _is_cancelled(job)`. When it returns `False` they return `_left_line()`: status 500, `{"ok": false, "error": "cancelled by you before it started"}`, without touching `_prog`.
- [ ] **Step 4:** New tests and the whole suite pass at the baseline. **Step 5:** Commit.

### Task 2: Renders that do not need the page

**Files:** Modify `backend/app.py` (`ImgReq`, `VidReq`, `ExtendReq`, `_tracked`, `jobs_again`). Test `backend/tests/test_background.py`.

**Interfaces:** Produces the request field `background: bool = False` and the answer `{"ok": true, "job": id, "background": true}`; `POST /api/jobs/{id}/again?background=1`.

- [ ] **Step 1:** Tests against the real app with a pretend `torch` (`backend/tests/fake_app.py`, a fixture that imports `backend.app` in a temp folder in its own process and serves it): `test_background_answers_before_the_render_ends`, `test_background_refusal_answers_directly` (an underage word gives status 400 and `ok: false`), `test_without_background_nothing_changes` (keys are exactly `ok, image, file, seed, job`), `test_cancel_while_waiting` (second job cancelled while the first holds the card: its status is `cancelled` within two seconds), `test_again_in_background`.
- [ ] **Step 2:** They fail. **Step 3:** In `_tracked`, a request with `background` runs in a daemon thread; the wrapper waits on an event that `_turn` sets when the job joins the line, or on the handler returning first (a refusal), whichever comes first. **Step 4:** Pass. **Step 5:** Commit.

### Task 3: Sizes and first frames

**Files:** Create `backend/libmeta.py`, `backend/tests/test_libmeta.py`. Modify `backend/app.py` (`library`, `thumb`).

**Interfaces:** Produces `libmeta.probe(path) -> dict` (`w`, `h`, and `s` seconds for a clip; `{}` when unreadable), `libmeta.Sizes(path).of(folder, names) -> {name: dict}` (kept in `out/sizes.json`, read again when the file's time or size changed), `libmeta.first_frame(src, dst, ffmpeg, px=320) -> bool`. `/api/library` items gain `w`, `h`, `s`.

- [ ] **Step 1:** Tests: `test_picture_size`, `test_turned_photo_size` (EXIF rotation swaps the two), `test_clip_size_and_length` (a clip written by ffmpeg, 160x90, 2 s, no ffmpeg used to read it), `test_unreadable_file_is_empty`, `test_sizes_are_kept`, `test_changed_file_is_read_again`, `test_first_frame`.
- [ ] **Step 2:** Fail. **Step 3:** Pillow header for pictures; for clips a reader of the `moov` boxes (`mvhd` for length, `tkhd` for size and rotation). **Step 4:** Pass. **Step 5:** Commit.

### Task 4: Good, bad and needs a look

**Files:** Create `backend/marks.py`, `backend/tests/test_marks.py`. Modify `backend/app.py`.

**Interfaces:** Produces `marks.Store(path)` with `.set(files, mark)`, `.flag(file, faults)`, `.get(file) -> {"mark": "good"|"bad"|None, "faults": [[kind, seconds], ...] | None}`, `.forget(file)`; `marks.look(entry) -> bool` (has faults and no mark). `POST /api/marks {files, mark}`; `/api/library?mark=good|bad|look`; `/api/library` answers `counts: {all, image, video, good, bad, look}` and items with `mark` and `faults`.

- [ ] **Step 1:** Tests: `test_mark_and_unmark`, `test_a_marked_clip_no_longer_needs_a_look`, `test_unknown_mark_is_refused`, `test_store_survives_a_broken_file` (kept aside, a new one starts), `test_deleted_file_is_forgotten`, and in the served app `test_hidden_stack_file_is_not_counted_or_markable`.
- [ ] **Step 2:** Fail. **Step 3:** One JSON file `data/marks.json`, written to a temp file and moved into place like `stacks.Store`. **Step 4:** Pass. **Step 5:** Commit.

### Task 5: Quick check on every clip

**Files:** Create `backend/clipcheck.py`, `backend/tests/test_clipcheck.py`. Modify `backend/app.py` (`_tracked`), `backend/writerprompts.py`, `backend/writers_api.py`, `frontend/writers.js`.

**Interfaces:** Consumes `marks.Store.flag`. Produces `clipcheck.frames(path, ffmpeg) -> (numpy array, fps)`, `clipcheck.check(frames, fps) -> [(kind, seconds)]` with kinds `cut`, `freeze`, `flash`, `black`, `pop`; `clipcheck.Worker(run)`; switch `quick_check`, on by default, in the group "Checks".

- [ ] **Step 1:** Tests on made clips (a moving gradient, 3 s, 24 fps): `test_a_clean_clip_has_no_faults`, one test each for a planted cut, freeze of 1 s, one-frame flash and 0.3 s of black, `test_a_still_scene_is_not_a_freeze`, `test_fps_is_the_clips_own`, `test_switch_off_means_no_check`.
- [ ] **Step 2:** Fail. **Step 3:** Port the measured version (160x90 grey frames, thresholds unchanged). A single background worker checks each new `.mp4`, then older clips that were never checked, only while nothing renders. **Step 4:** Pass, `test_switches` included. **Step 5:** Commit.

### Task 6: How long it takes, and the way back

**Files:** Create `backend/timing.py`, `backend/tests/test_timing.py`. Modify `backend/app.py`.

**Interfaces:** Produces `timing.Times(path)` with `.add(model, kind, load, render, steps, w, h, frames)` and `.table() -> {"warm": model|None, "models": {id: {"per": seconds, "load": seconds}}}`, where `per` is the median of the last 8 of `render / (steps * w * h * (frames or 1) / 1e6)`; `GET /api/timings`. `/old` serves `frontend_old/` when that folder exists, with `/static/` rewritten to `/old/static/`.

- [ ] **Step 1:** Tests: `test_median_of_the_last_eight`, `test_load_time_is_kept_apart`, `test_survives_a_restart`, `test_old_pages_only_when_the_folder_exists`.
- [ ] **Step 2:** Fail. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Commit.

### Task 7: The shell

**Files:** Create `frontend/omt.css`, `frontend/ui.js`, `frontend/fonts/` (Barlow 400, 500, 600 and Barlow Semi Condensed 500, 600 as woff2 plus `OFL.txt`), `backend/tests/test_front_end.py`. Modify `frontend/index.html`, `frontend/app.js` (`route`).

**Interfaces:** Produces `window.UI`: `ic(name)`, `ring(n, done, size)`, `sheet({title, body, foot, wide}) -> dialog`, `toast(text, {action, run})`, `pick({title, max, chosen, kind}) -> Promise<ids|null>`, `rows(items)`, `ago(t)`. Routes `make`, `library`, `film`, `activity`, `more`; `image` and `video` open Make in that mode, `running` and `box` open Activity, `optimize`, `captions`, `settings` open under More.

- [ ] **Step 1:** Tests: `test_every_old_control_is_still_there` (the id list taken from `git show 7df4440:frontend/...`, each found in today's page code), `test_old_links_still_open_something`, `test_fonts_are_shipped` (every `url()` in `omt.css` exists, none points outside), `test_omt_css_is_last`, `test_no_small_type` (no `font-size` under 13 px in `omt.css`).
- [ ] **Step 2:** Fail. **Step 3:** Lift the look from the approved preview. **Step 4:** Pass. **Step 5:** Commit.

### Task 8: Make

**Files:** Create `frontend/make.js`. Modify `frontend/app.js` (`render.image`, `render.video`, `genImage`, `genVideo`, `refreshLib`), `frontend/extend.js`, `frontend/show.js` (`miniOpen`).

**Interfaces:** Consumes `UI`, `/api/timings`, `background`. Produces `window.OMTMake`: `mode(name)`, `base(id)`, `use(id, mode)`, `running(jobs)`; page event `omt:library` after `refreshLib`; device setting `omt_bigshow`.

- [ ] **Step 1:** Extend `test_front_end.py`: `test_shutter_is_the_old_button` (`im_go`, `rx_go`, `ex_go`, `tr_go`, `vd_go` carry `data-shutter`), `test_renders_are_sent_in_the_background`, `test_caption_hides_prompts`, `test_quiet_panel_is_the_default`.
- [ ] **Step 2:** Fail. **Step 3:** Build. A batch is sent whole, then followed by job id; on load the page adopts jobs that are already running. **Step 4:** Pass; then in a browser on the pretend server: a batch of four survives a reload, an empty library shows the invitation, an item older than 400 can be worked from. **Step 5:** Commit.

### Task 9: Library

**Files:** Modify `frontend/library.js`, `frontend/library.css` (only rules that fight the new rows), `frontend/omt.css`.

**Interfaces:** Consumes `w`, `h`, `s`, `mark`, `faults`, `counts`, `UI.rows`, `OMTMake.use`. Produces `window.OMTReview.open(items)`.

- [ ] **Step 1:** `test_fault_words` (every kind in `clipcheck` has words in `library.js`), `test_marks_are_posted_once_per_tap`. **Step 2:** Fail. **Step 3:** Build rows by day, filters, select bar with Good and Bad, review mode, viewer with its four ways on. **Step 4:** Pass; browser walk. **Step 5:** Commit.

### Task 10: Film, Activity and More

**Files:** Create `frontend/more.js`. Modify `frontend/app.js` (`render.film`, `render.running`, `render.box`, `render.optimize`, `render.settings`, `render.captions`), `frontend/activity.js`, `frontend/writers.js`, `frontend/castlock.js` only where the layout needs it.

**Interfaces:** Produces `window.OMTSwitches` (the switch list with names and groups) and a search over it plus every tool.

- [ ] **Step 1:** `test_search_covers_every_switch`, `test_every_place_is_listed` (the nine old pages each have a line in "Where everything went"). **Step 2:** Fail. **Step 3:** Build. **Step 4:** Pass; browser walk. **Step 5:** Commit.

### Task 11: Walk it, write it down, open the draft

- [ ] Walk every page on the pretend server at 390x664, 390x844, 360x560, 844x390, 820x1100 and 1280x800: no page errors, no sideways scroll, no target under 44 px, keyboard only, reduced motion. Look at every screenshot.
- [ ] Full suite at the baseline plus the new tests.
- [ ] `README.md` and `CLAUDE.md`: the new pages, the new modules, how to install with `frontend_old/` and how to go back.
- [ ] Push `claude/new-front-end`, open a draft pull request, watch it.
