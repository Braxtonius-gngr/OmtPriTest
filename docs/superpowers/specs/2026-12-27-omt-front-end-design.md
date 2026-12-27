# OMT front end: one screen to make, one tap to judge

Approved by the owner on 2026-12-27 from a tap-through preview. This is the written version of that preview, plus how it is built.

## Why

OMT is used mostly from a phone, also from a tablet and a computer. Measured on today's pages with 256 pictures and 64 clips in the library:

| Page | Phone screens tall | |
|---|---|---|
| Image | 48 | the prompt box is on screen 11, the Make button on screen 13 |
| Film | 14 | |
| Captions | 13.4 | |
| Image to Video | 12.2 | |

One cause explains most of it: every "pick a picture" box draws the whole library inside the form, six times over. The page has 1,346 controls and 1,280 thumbnails before anything is made.

Success: from opening OMT to a picture being made takes one screen and one tap, nothing that exists today is lost, and a finished clip says by itself when it is broken.

## What it looks like

A camera. Black body, gold ring. The picture is the biggest thing on every screen. Gold only ever means "live": the shutter, a render in progress, the mode you are in. Everything tapped often is in the bottom half of a phone. Rare things are one tap deeper and can be found by name.

Five places: **Make, Library, Film, Activity, More**. A bar at the bottom on a phone, a rail at the side from 700 px, controls beside the picture from 1000 px.

- **Make** is one screen that never scrolls: a viewfinder with the newest items to swipe through; the modes Extend, Edit, Picture, Clip, Angles; the words; three settings; the gold shutter. The ring has one segment for each step the model takes. A render develops in the viewfinder with its time left. Everything else about a mode is in a sheet: the words (with the improver, the terms list and *What gets sent*), the model, the shape, how many, *Fine tune*.
- **Library**: search, rows by day, All / Pictures / Clips / Needs a look / Good / Bad / Stacks, select, and a review mode that goes through flagged clips one by one.
- **Film**: Idea, Cast, Beats. One beat at a time on a big screen with a strip of all beats under it.
- **Activity**: what is being made, what is waiting, the box, what finished, the log.
- **More**: a search over every switch and tool, then Prompt Lab, Captions, Writer prompts, Models, Runtime, the switches in groups, and a list of where everything went.

## Goals

1. Making something is one screen, one tap.
2. Every control and switch that exists today still exists and still does the same thing.
3. A finished clip is checked by itself for cuts, freezes, flashes and black frames. It only flags. One tap marks a clip good or bad.
4. A batch finishes even if the phone locks or the page closes.
5. Pages stay light with a big library.

## Not goals

- No new models and no change to what any model is sent. No words are added to a prompt that the page does not show.
- The AI clip checker (LLaVA-OneVision) is not part of this. It needs a permanent install on the box first, so it gets no switch here: a switch that does nothing would be a lie.
- Motion transfer for MiniMax H3 (copying the moves of a clip) is a later step: see the end.
- The retired Production view stays retired.

## It would be a failure if

- something that could be done before cannot be found;
- a prompt shows on a screen while prompts are hidden;
- a hidden stack's picture shows up in a new place (the reel, the picker, Needs a look);
- the page gets slower on a phone.

## Constraints

- Plain HTML, CSS and JavaScript, no build step, no frameworks. The server is FastAPI, one process.
- The box has little free disk. The new parts add no model files.
- The existing tests stay as they are and pass. They pin real promises: prompts hidden without the Troubleshooting PIN, every render opens the progress view, no underage words, every switch on the page and in exactly one group.
- Every switch stays on the page for now (owner's rule).

## Approaches

1. **Drive the old pages from a new one.** Keep the long forms hidden and copy values in and out. Quick, but two copies of every value, and they drift.
2. **Rewrite the pages.** Clean, but about 5,000 lines of behaviour with many learned-the-hard-way details would have to be found again.
3. **Same engine, new body (picked).** The fields, their ids and the code that builds each request stay. The forms are laid out again: each mode is a small panel, and its field groups become sheets. The field is the only copy of a value; the deck shows it and changes it. Tests keep holding the engine still while the body changes.

A safety net for all of it: the old pages stay reachable at `/old` for as long as the folder `frontend_old/` is there. Installing puts today's pages in it.

## How it is built

### Server

- **Turns** (`backend/turns.py`): the graphics card serves jobs first come, first served, and a job that is still waiting can be cancelled at once. It replaces a plain lock with the same calls.
- **Background renders**: `/api/image`, `/api/video` and `/api/extend` take `background: true`. The job is on the list at once, the answer comes back at once, the server carries on without the page. A refusal still answers directly. Without the flag nothing changes, so scripts and film runs behave as before.
- **Sizes and first frames** (`backend/libmeta.py`): `/api/library` gives each item's width, height and seconds, read from the file header once and kept. `/api/thumb/` also works for clips.
- **Marks** (`backend/marks.py`): good / bad per file, and what the check found. One small JSON file. `/api/marks`. A hidden file is never named.
- **Quick check** (`backend/clipcheck.py`): reads a finished clip as small grey frames and looks for a cut, a freeze, a flash, a black frame, or something popping in. About a hundredth of a second a clip on the processor, no AI. Measured before: no false alarm on 54 real clips; planted faults found 54 of 54 for freeze, flash and black, 51 of 54 for a cut, 22 of 54 for something popping in. It cannot see wrong lettering, small objects, faces that drift or bad hands, and the page says what it looked for rather than "fine". Switch: *Quick check on every clip*.
- **Timings** (`backend/timing.py`): how long each model really took lately, so "about 25 seconds" is this box's own number.

### Pages

- `omt.css`: the look. Fonts are shipped with the app.
- `ui.js`: icons, the ring, sheets, the toast, the picture picker, rows that fill the width.
- `make.js`: the viewfinder and the deck.
- `more.js`: More and its search.
- `app.js`, `library.js`, `extend.js`, `writers.js`, `activity.js`, `show.js`: same engine, new layout.
- The big progress view opens on a tap on the ring instead of jumping over the viewfinder. A per-device setting brings the old behaviour back.

### Rules that hold everywhere

- What a hidden stack holds never leaves the server, so no page has to remember to hide it.
- Any text that can hold a prompt is shown only when `OMTPriv.unlocked||!OMTPriv.hiding`.
- 44 px targets, 16 px inputs, nothing under 13 px, works with a keyboard, no motion when the device asks for none.

## Tests

- New: turns, background flag, sizes, marks, quick check (synthetic clips), timings, the fonts, the page order, and one test that lists every control id of the old pages and fails if one is missing.
- The real server runs with a pretend graphics card, and a browser walks every page at phone, tablet and computer size: no errors, no sideways scroll, no small targets, keyboard only, reduced motion.

## Left to the builder

File names, the wording of small labels, the exact breakpoints, how the ring is drawn.

## Next, not now

**Copy the moves from a clip.** `minimax_h3_motion_transfer_v2.0` for MiniMax H3 makes the person or thing in your picture follow the motion of a guide clip. The base files it needs are on the box already; the add-on is 395 MB and it needs one ComfyUI node (TARA-H3). It would sit in Make, Clip. Two things to know first: its prompt has a fixed trained shape, which would have to be shown and editable like everything else, and MiniMax H3's licence does not cover the USA, the EU, the UK or South Korea, so it can only ever be a private test and never part of the store.
