"""Beat splitting with anchor stills (design 9a). Torch-free on purpose so it can be unit-tested fast.

A two-person beat whose split flag was accepted is rendered as 2-3 shorter parts (3-5 s each, ONE contact or motion
change each), written by the vision/chat writer from the user's own beat wording. Each part starts from an anchor still
and, where the video graph supports it, ends on the next one: N parts need N + 1 anchors. When the writer cannot give
a valid split (twice), fallback() keeps the beat whole and the film run renders it as an ordinary beat.

Where the text lives (blank it for hidden stacks): run.beats[i].parts[k].prompt / .motion / .must_show,
run.beats[i].anchors[k].prompt, and the sent_image / sent_video of each.
"""
import re

PARTS_MIN, PARTS_MAX = 2, 3
PART_S_MIN, PART_S_MAX = 3.0, 5.0
SUM_SLACK_S = 1.0          # the parts together must be within this many seconds of the beat
N_DEFAULT = 2              # parts assumed before the writer has answered (plan projection, lock estimate)
TEXT_MAX = 1200

SYSTEM = ("You split ONE beat of a film into 2 or 3 shorter parts, so a video model renders each part as one simple "
          "movement. Each part shows exactly ONE contact or motion change (one hand moves, one person turns, one touch "
          "begins), lasts 3 to 5 seconds, and the parts together last as long as the beat. Keep the user's own wording: "
          "reuse their words and add no new people, actions, clothing, places or camera moves. Name the people by the "
          "names given.\n"
          "For every part write: prompt (the shot, in the beat's words), motion (only what changes during the part, one "
          "sentence), seconds, and must_show (one plain sentence a viewer could check in the part's last frame).\n"
          "Also write the anchor stills: the still at the start of each part plus the still at the very end, so there "
          "is one more anchor than there are parts. Anchor k is the exact moment where part k-1 ends and part k begins. "
          "Describe it as a still photo: who is where, how each body is posed, which hand touches what, who faces which "
          "way. Plain positions, no motion words.")
TAIL = ('\nReply with ONLY a JSON object {"parts": [{"prompt": "...", "motion": "...", "seconds": 3, "must_show": "..."}], '
        '"anchors": [{"prompt": "..."}]} with one more anchor than parts, no markdown, no commentary.')


def _txt(v, n=TEXT_MAX): return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def beat_seconds(beat, default=5.0):
    s = (beat or {}).get("seconds")
    return float(s) if isinstance(s, (int, float)) and not isinstance(s, bool) and s > 0 else float(default)


def can_split(seconds):
    """A beat shorter than two 3-second parts (with the 1 s slack) cannot be split."""
    return float(seconds or 0) + SUM_SLACK_S >= PARTS_MIN * PART_S_MIN


def messages(beat, must_show, names, system=None, seconds=None):
    """The writer request: [system, user]. `system` overrides the built-in prompt (the editable writer prompt
    film.split, which already carries the reply contract)."""
    b = beat or {}
    sec = float(seconds) if seconds else beat_seconds(b)
    people = ", ".join(n for n in (_txt(x, 60) for x in names or []) if n) or "(no names given)"
    user = (f"The beat ({sec:g} seconds):\n{_txt(b.get('prompt'))}\n"
            + (f"Motion: {_txt(b.get('motion'))}\n" if _txt(b.get("motion")) else "")
            + (f"It must show: {_txt(must_show, 400)}\n" if _txt(must_show) else "")
            + f"People in it: {people}\n"
            + f"Split it into {PARTS_MIN} or {PARTS_MAX} parts of {PART_S_MIN:g} to {PART_S_MAX:g} seconds that add up to about {sec:g} seconds.")
    return [dict(role="system", content=system if system else SYSTEM + TAIL), dict(role="user", content=user)]


def with_errors(msgs, errors):
    """The same request once more, telling the writer exactly what was wrong (the one retry)."""
    out = [dict(m) for m in msgs]
    out[-1]["content"] += "\n\nYour last answer was rejected: " + "; ".join(str(e) for e in errors[:8]) + ". Fix exactly these problems."
    return out


def _num(v):
    if isinstance(v, bool): return None
    try: v = float(v)
    except (TypeError, ValueError): return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def validate(obj, beat_seconds):
    """[] when the writer's split can be used; else the problems, in words the writer can act on."""
    if not isinstance(obj, dict): return ["the reply is not a JSON object"]
    parts, anchors = obj.get("parts"), obj.get("anchors")
    errs = []
    if not isinstance(parts, list): return ['"parts" must be a list']
    if not isinstance(anchors, list): return ['"anchors" must be a list']
    if not PARTS_MIN <= len(parts) <= PARTS_MAX: errs.append(f"give {PARTS_MIN} or {PARTS_MAX} parts, not {len(parts)}")
    if len(anchors) != len(parts) + 1: errs.append(f"give {len(parts) + 1} anchors for {len(parts)} parts (one more than the parts), not {len(anchors)}")
    total = 0.0
    for k, p in enumerate(parts):
        if not isinstance(p, dict): errs.append(f"part {k + 1} is not an object"); continue
        if not _txt(p.get("prompt")): errs.append(f"part {k + 1} has no prompt")
        s = _num(p.get("seconds"))
        if s is None: errs.append(f"part {k + 1} has no seconds")
        else:
            total += s
            if not PART_S_MIN <= s <= PART_S_MAX: errs.append(f"part {k + 1} lasts {s:g} s: each part must last {PART_S_MIN:g} to {PART_S_MAX:g} s")
    for k, a in enumerate(anchors):
        if not isinstance(a, dict) or not _txt(a.get("prompt")): errs.append(f"anchor {k + 1} has no prompt")
    bs = float(beat_seconds or 0)
    if parts and all(isinstance(p, dict) and _num(p.get("seconds")) is not None for p in parts) and abs(total - bs) > SUM_SLACK_S:
        errs.append(f"the parts add up to {total:g} s but the beat lasts {bs:g} s (allowed: within {SUM_SLACK_S:g} s)")
    return errs


def _part(prompt, motion, seconds, must_show):
    return dict(prompt=prompt, motion=motion, seconds=seconds, must_show=must_show, video=None, status="pending",
                sent_video=None, checks=[])


def _anchor(prompt):
    return dict(prompt=prompt, image=None, sent_image=None, checks=[])


def clean(obj):
    """A validated split as stored on the beat: parts [{prompt, motion, seconds, must_show, video, status, sent_video,
    checks}] and anchors [{prompt, image, sent_image, checks}]."""
    parts = [_part(_txt(p["prompt"]), _txt(p.get("motion")) or _txt(p["prompt"]), float(_num(p["seconds"])), _txt(p.get("must_show"), 400))
             for p in obj["parts"]]
    return dict(parts=parts, anchors=[_anchor(_txt(a["prompt"])) for a in obj["anchors"]], whole=False)


def fallback(beat):
    """No split: one part equal to the beat and two anchors that are both the beat's still. `whole` tells the film
    run to render the beat as an ordinary beat (one still, one clip)."""
    b = beat or {}
    p = _txt(b.get("prompt"))
    return dict(parts=[_part(p, _txt(b.get("motion")) or p, beat_seconds(b), "")], anchors=[_anchor(p), _anchor(p)], whole=True)
