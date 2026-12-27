"""Pure helpers for /api/rewrite (no torch): goal texts, model families, word budgets, reference labels,
keep-prefix handling, QMA camera grammar, prompt assembly."""
import re

from . import filmrun as _fr   # reference-picture legend table (REF_STYLE), shared with the film run
from . import writerprompts as _wp   # editable writer prompts (Models & Settings > Writer prompts)

# Exact QMA camera-LoRA term lists: the same vocabulary as the QMA object in frontend/app.js (remix camera).
QMA_AZ = ["front view", "front-right quarter view", "right side view", "back-right quarter view", "back view",
          "back-left quarter view", "left side view", "front-left quarter view"]
QMA_EL = ["low-angle shot", "eye-level shot", "elevated shot", "high-angle shot"]
QMA_DI = ["close-up", "medium shot", "wide shot"]

GOALS = {
    "image": ("You rewrite a rough idea into one text-to-image prompt. Order: the subject with its key attributes, medium or style "
              "(only if the user gave one; otherwise a photo), setting, framing and camera, light, one telling detail. Front-load the subject. Natural sentences, not tag lists. "
              "Every word must change the picture: no quality stacks (masterpiece, 8k, ultra detailed, cinematic), no mood labels, "
              "no negations, nothing that contradicts. Only words the user wants written in the picture go in double quotes; never invent signs or text."),
    "edit": ("You rewrite a request into one image-edit instruction. Form: a verb, the change, where it applies; then 'Keep ... unchanged' "
             "naming only the traits that matter (face, hair, expression, pose, background). Keep every change the user asked for, "
             "most important first, a few words each. Never re-describe the person's face or body: the picture shows it. "
             "No camera-angle wording (the camera tool does that). Drop vague asks ('look better', 'nicer'): never write "
             "refine, enhance, improve or better."),
    "motion": ("You rewrite a request into an image-to-video motion prompt. The first frame already shows the subject, clothing, setting, "
               "light and style: never describe them again; refer to people by role ('he', 'the woman'). Write one shot: one main motion "
               "with a concrete verb and a speed word (slowly, steadily, quickly), one camera move (or 'the camera stays still'), "
               "optional motion in the surroundings, and what stays fixed. Mention only things the user named or that the motion needs: "
               "never invent props or set pieces (windows, puddles, crowds) that may not be in the frame. Every sentence adds a new action, "
               "camera or sound fact: no sentence that restates pace, smoothness or continuity. No mood adjectives, "
               "no negations, no contradictions, no cuts, no readable text."),
    "negative": ("You turn what the user does not want into a negative prompt: comma-separated short terms naming concrete artifacts or "
                 "unwanted things (for example: blurry, low quality, deformed hands, extra fingers, watermark, text; for video: morphing, "
                 "flicker, face deformation, identity change, sudden cuts). The user's own dislikes first, then the likeliest artifacts "
                 "for the medium. No sentences, no 'no' or 'avoid'."),
    "camera": ("You turn plain-words camera directions into the QMA camera-LoRA grammar. Output exactly "
               "'<qma> {azimuth} {elevation} {distance}.' and then, only if the user asked for something the grammar cannot express, "
               "one short sentence (for example: The face is clearly visible.); when everything maps to the three slots, output the "
               "<qma> line alone. Directions are relative to the original camera. "
               "azimuth is exactly one of: " + "; ".join(QMA_AZ) + ". elevation is exactly one of: " + "; ".join(QMA_EL)
               + ". distance is exactly one of: " + "; ".join(QMA_DI) + ". Use only these exact terms inside the <qma> part; "
               "a slot the user did not mention is front view, eye-level shot or medium shot. No style words, no degrees, "
               "no description of the subject. Example: '<qma> right side view low-angle shot close-up. The face is clearly visible.'"),
    "story": ("You turn a vague film idea into a premise: who, what they want or do, where, one turn, and the end state, as concrete "
              "visible actions and objects. 1 to 3 sentences. People by look, not by name. No camera terms, no style words, "
              "no dialogue, no emotion labels (show them through action). Keep the user's characters and constraints; "
              "add at most one new character. Example: 'A man returns to his childhood apartment after ten years. He opens each "
              "shuttered window in turn. By the last one the room is full of morning light.'"),
    "style": ("You turn rough style wishes into film style notes that can be appended to any prompt, in this order: lens or format, "
              "palette, light, texture or grain, camera feel or pacing. One comma-separated phrase of concrete photographic terms. "
              "No subject, no story, no quality stacks, never the word cinematic, no negations, no terms that fight each other "
              "(high-key with low-key)."),
    "idea": ("You sharpen a vague image idea into specifics a prompt seeder can vary: who (look and build), where, light, and the mood "
             "shown through concrete detail. One or two sentences."),
    "prefix": ("You write a reusable style prefix for image prompts: one comma-separated phrase about photographic style, lens and light. "
               "No subject, no scene, no quality stacks (masterpiece, 8k)."),
    "nudge": ("You rewrite the user's note into ONE small, specific change to a picture: its pose, light, framing, wardrobe or setting. "
              "One short imperative sentence: verb, what, how much; no purpose clause. Example: 'Warm the light to low golden evening sun.'"),
}

# ---- target-model families: each model label maps to one family, which picks the word budget and the phrasing ----
FAMILIES = ("qwen-image", "qwen-edit", "h3", "pika", "ltx", "wan", "framepack")
VIDEO_FAMILIES = ("h3", "pika", "ltx", "wan", "framepack")
SOUND_FAMILIES = ("h3", "pika", "ltx")
VIDEO_GOALS = ("motion",)
MODEL_GOALS = ("image", "edit", "motion")   # goals whose wording depends on the target model

FAMILY_STYLE = {
    "qwen-image": "Qwen-Image: natural-language sentences, subject first; double quotes only for words the user wants written in the picture.",
    "qwen-edit": "Qwen-Image-Edit: an instruction (verb plus change), never a description of the whole picture.",
    "h3": ("MiniMax H3 family (makes sound): plain present-tense sentences; the motion first, then the camera move in one sentence, "
           "then one short sound sentence (ambience from something visible, or quiet room tone; dialogue only if the user wrote some, "
           "in double quotes with its language). The sound counts toward the word limit."),
    "pika": ("Pika H3 Flex (makes sound): plain present-tense sentences; the motion first, then the camera move in one sentence, "
             "then one short sound sentence (ambience from something visible; dialogue only if the user wrote some, in double quotes). "
             "The sound counts toward the word limit."),
    "ltx": ("LTX-2.5 (makes sound): one flowing present-tense paragraph, a single continuous take, one verb per sentence in time order, "
            "physical cues instead of emotion words, the camera move relative to the subject, then the sound: ambience from visible sources, "
            "and when someone talks, a beat of stillness and then the actual words, for example: she says, \"It stopped raining.\" "
            "(write one short fitting line if the user gave none). No sentence that only restates pace or continuity. "
            "The sound counts toward the word limit."),
    "wan": "Wan 2.2 (no sound): one or two sentences, motion plus camera only. Never write sound.",
    "framepack": ("FramePack (no sound): the main motion in the first words; one large, clear movement (subtle movements barely show), "
                  "chain a second one with 'then' only if asked. Never write sound."),
}


def model_family(label):
    """The family of a target-model label (or id): one of FAMILIES, or '' when the label is empty."""
    s = (label or "").lower()
    if not s.strip():
        return ""
    if "pika" in s: return "pika"            # before h3: "Pika H3 Flex"
    if "ltx" in s: return "ltx"
    if "framepack" in s or "hunyuan" in s: return "framepack"
    if re.search(r"\bwan\b|\bwan\s?2", s): return "wan"
    if re.search(r"\bh3\b|minimax|hyperflow|hailuo|10eros|sulphur", s): return "h3"
    if "edit" in s: return "qwen-edit"
    return "qwen-image"   # Qwen-Image 2.1 (all its LoRA variants) and the other text-to-image models (Z-Image): same prose style


def target_family(goal, label):
    """The family a rewrite is written for: the label's family, fitted to the goal (an edit box on a Qwen model is qwen-edit)."""
    f = model_family(label)
    if goal in VIDEO_GOALS:
        return f if f in VIDEO_FAMILIES else "h3"   # most video routes here are H3-based
    if f in VIDEO_FAMILIES:
        f = ""
    if goal == "edit":
        return "qwen-edit"
    return f or "qwen-image"


# ---- word budgets (the writer's text only: the fixed mzqv opening is not counted). Research table, 2026-12-12. ----
BUDGETS = {
    "image": {"*": (25, 60)},
    "edit": {"*": (15, 40)},
    "motion": {"h3": (25, 70), "pika": (25, 70), "ltx": (35, 80), "wan": (15, 35), "framepack": (8, 25), "*": (25, 60)},
    "negative": {"*": (5, 25)},     # about 5-12 short terms
    "camera": {"*": (6, 20)},       # the <qma> head plus at most one short sentence
    "story": {"*": (40, 80)},
    "style": {"*": (15, 30)},
    "idea": {"*": (20, 45)},
    "prefix": {"*": (8, 25)},
    "nudge": {"*": (4, 15)},
}
MZQV_TAIL = (8, 30)     # after an "mzqv, term, ..." line the prose tail stays short (the LoRA was trained on terms only)
REF_WORDS = 6           # extra words allowed per labelled reference picture (its "image N is ..." clause)

# ---- reference-picture labels: the film run's table (backend/filmrun.py REF_STYLE) is the one source of truth.
# Each family maps to one of its keys; None = the family has no reference input, never label.
# Research section 6b notes: Qwen edit reads pictures by input order ("Image N" / "Figure N" / "the first image" all
# appear in working examples, no official preference: UNVERIFIED which is best). Pika H3 Flex documents "@ImageN" /
# "<Picture N>" slot syntax; the film run uses "Reference N" for every reference-taking video model, and we follow it
# so a prompt never mixes two conventions (UNVERIFIED that Pika reads "Reference N"). H3 / LTX: no reference input in
# this app today; if they get one they follow the same "video-ref" style (UNVERIFIED that they read numbers at all).
FAMILY_REF_KIND = {
    "qwen-image": "qwen-edit",   # Qwen-Image 2.1 runs the edit path when references are attached
    "qwen-edit": "qwen-edit",
    "pika": "video-ref",
    "h3": "video-ref",
    "ltx": "video-ref",
    "wan": None,                 # first frame only, no reference input
    "framepack": None,           # single start image, no reference input
}
REF_LABELS = {f: (_fr.REF_STYLE.get(k) if k else None) for f, k in FAMILY_REF_KIND.items()}


def clean_refs(refs):
    """Short role labels, blanks dropped, at most 8, each at most 60 characters."""
    return [str(x).strip()[:60] for x in (refs or []) if str(x or "").strip()][:8]


def ref_labels(family, refs, goal=""):
    """[(label, role), ...] in picture order, or [] when this goal/family takes no labels."""
    fmt = REF_LABELS.get(family)
    if goal == "camera" or not fmt:
        return []
    return [(fmt.format(n=i + 1), r) for i, r in enumerate(clean_refs(refs))]


def ref_block(family, refs, goal=""):
    labels = ref_labels(family, refs, goal)
    if not labels:
        return ""
    listing = "; ".join(f"{l} = {r}" for l, r in labels)
    return (f"\nReference pictures are attached in this order: {listing}. A legend naming them is put in front of your text for you: "
            "do not write it and do not restate what each picture is. In your text name the people and things by their label "
            f"(for example: the man in {labels[0][0]}, the jacket from {labels[-1][0]}), using the exact labels listed, each at least once. "
            "Keep the user's meaning of which picture gives what. Never mention a picture that is not listed. The pictures supply the look: never invent clothes, hair, face or decor for a referenced person or place.")


def legend(family, refs, goal=""):
    """The film run's legend for these pictures ('Image 1 is the lead. Image 2 is the setting.'), or ''."""
    labels = ref_labels(family, refs, goal)
    return _fr.legend([r for _, r in labels], FAMILY_REF_KIND.get(family)) if labels else ""


_LEGEND_RX = re.compile(r"^(?:\s*(?:@?image|reference|picture|figure)\s*\d+\s+(?:is|=|:)\s+[^.;]*[.;])+\s*", re.I)


def with_legend(text, keep_prefix, goal, model_label, refs):
    """The finished rewrite with the film-run legend in front of the writer's words (after a kept opening, which stays
    first and verbatim). A legend the writer wrote itself is replaced, so there is exactly one."""
    fam = target_family(goal if goal in GOALS else "image", model_label)
    lg = legend(fam, refs, goal)
    text = text or ""
    if not lg or not text.strip():
        return text
    if keep_prefix and text.startswith(keep_prefix):
        head, rest = keep_prefix + ", ", text[len(keep_prefix):].lstrip(" ,.;")
    else:
        m = _fr.LEAD_TRIGGER.match(text)   # a bare LoRA trigger ("mzqv, ...") stays first, as in filmrun.label_refs
        head, rest = (m.group(0), text[m.end():]) if m else ("", text)
    rest = _LEGEND_RX.sub("", rest, count=1).strip()
    return head + lg + (" " + rest if rest else "")


def word_budget(goal, family="", keep_prefix=None, refs=None):
    """(low, high) word budget; with refs it covers the finished text, legend included (REF_WORDS per picture)."""
    b = BUDGETS.get(goal, BUDGETS["image"])
    lo, hi = b.get(family, b["*"])
    if goal == "image" and keep_prefix and keep_prefix.lower().startswith("mzqv"):
        lo, hi = MZQV_TAIL
    return lo, hi + REF_WORDS * len(ref_labels(family, refs, goal))


def split_prefix(prefix, text):
    """The part of text after the fixed opening; the whole text when it does not start with it."""
    text = text or ""
    if prefix and text.startswith(prefix):
        return text[len(prefix):].lstrip(" ,.;")
    return text


def apply_prefix(prefix, out):
    """Put the fixed opening back verbatim in front of the writer's text, dropping any copy of it the writer repeated."""
    out = (out or "").strip()
    if not prefix:
        return out
    parts = [x for x in re.split(r"\s*,\s*", prefix) if x]
    for k in range(len(parts), 0, -1):   # the whole opening, or a leading part of it the writer echoed back
        head = re.compile(r"^" + r"\s*,\s*".join(map(re.escape, parts[:k])) + r"(?=$|[\s,.;])", re.I)
        if head.match(out):
            out = head.sub("", out, count=1)
            break
    out = out.lstrip(" ,.;")
    if prefix.lower().startswith("mzqv"):
        out = re.sub(r"^mzqv\b\s*,?\s*", "", out, flags=re.I)
    return prefix + (", " + out if out else "")


_QMA_RX = re.compile(r"^<qma>\s+(" + "|".join(map(re.escape, QMA_AZ)) + r")\s+(" + "|".join(map(re.escape, QMA_EL))
                     + r")\s+(" + "|".join(map(re.escape, QMA_DI)) + r")\s*(?:\.|$)", re.I)


def camera_valid(text):
    return bool(_QMA_RX.match((text or "").strip()))


def camera_fix(text):
    """Valid QMA grammar from a writer reply: kept when valid, else rebuilt from whatever exact terms it used
    (defaults: front view, eye-level shot, medium shot), keeping any extra sentences after the head."""
    t = (text or "").strip().strip('"').strip()
    m = _QMA_RX.match(t)
    if m:
        head = f"<qma> {m[1].lower()} {m[2].lower()} {m[3].lower()}."
        rest = t[m.end():].strip()
        return head + (" " + rest if rest else "")
    low = t.lower()
    pick = lambda terms, d: max(terms, key=lambda x: (x in low, len(x))) if any(x in low for x in terms) else d
    az, el, di = pick(QMA_AZ, "front view"), pick(QMA_EL, "eye-level shot"), pick(QMA_DI, "medium shot")
    # sentences that carried camera terms (or a broken <qma> head) are consumed; every other sentence is kept verbatim
    terms = QMA_AZ + QMA_EL + QMA_DI
    keep = [x.strip() for x in re.split(r"(?<=[.!?])\s+", t)
            if x.strip() and not x.strip().lower().startswith("<qma>") and not any(w in x.lower() for w in terms)]
    return f"<qma> {az} {el} {di}." + (" " + " ".join(keep) if keep else "")


def build_prompt(goal, text, safety, model_label=None, guidance=None, keep_prefix=None, context=None, n=1, refs=None):
    """(system, user) messages for one rewrite call. text is already stripped of keep_prefix.
    refs = short role labels of the attached reference pictures, in picture order (or None)."""
    g = goal if goal in GOALS else "image"
    fam = target_family(g, model_label)
    sys = _wp.get("rewrite." + g, GOALS[g])   # the user's override / preset, else the built-in goal text
    if _wp.setting("rw_model_notes"):
        if g in MODEL_GOALS:
            sys += f"\nTarget family: {fam}. {FAMILY_STYLE[fam]}"
        if model_label: sys += f"\nTarget model: {model_label}."
        if guidance: sys += f"\nHow this model likes prompts: {guidance}"
    if keep_prefix:
        sys += (f"\nThe final text starts with this fixed opening, which is kept verbatim and added for you: \"{keep_prefix}\". "
                "Do NOT repeat or change it: write only what follows it.")
        if keep_prefix.lower().startswith("mzqv") and _wp.setting("rw_mzqv_rule"):
            sys += (" It is a closed-vocabulary trigger line: never restate its terms in other words; add only what it cannot express "
                    "(action, scene, wardrobe, light, who the person is from the references) in one short phrase. Never add framing, camera, "
                    "body or pose words, and keep the user's own scene words. No style or quality words.")
    if _wp.setting("ref_legend"): sys += ref_block(fam, refs, g)
    if text and text.strip() and _wp.setting("rw_keep_subject"):
        sys += ("\nKeep the user's subject, the people in it (gender, age group, number of people) and the content exactly as written: "
                "add detail, never change who or what it is about.")
    if g not in ("camera", "negative") and _wp.setting("rw_model_notes"):
        sys += ("\nWrite only what the model should render: no commentary or purpose clauses ('adding a warm focal point', "
                "'creating a sense of ...'), no words about the composition itself.")
    lo, hi = word_budget(g, fam, keep_prefix)   # the writer's own words; the legend is added after
    rest = ", not counting the fixed opening" if keep_prefix else ""
    if not _wp.setting("rw_budget"):
        pass
    elif g == "camera":
        sys += f"\nLength: the <qma> line plus at most one sentence; hard limit {hi} words in all."
    elif g == "negative":
        sys += f"\nLength: about 5 to 12 terms, {lo}-{hi} words; hard limit {hi} words."
    else:
        sys += (f"\nLength: {lo}-{hi} words{rest}; hard limit {hi} words, which overrides any other length advice. "
                "Spend words only on things that change the result.")
    sys += "\n" + safety
    if n > 1:
        sys += (f'Give {n} versions that vary only the wording and the added detail, never the subject or the people. Reply with ONLY a JSON object {{"items": [{{"prompt": "<version>"}}, ...]}} '
                f"with {n} entries, no markdown.")
    else:
        sys += "Output ONLY the rewritten text as plain text: no preamble, no surrounding quotes, no lists, no markdown, no notes."
    user = ""
    if context and context.strip():
        user += "Context (what surrounds this box):\n" + context.strip()[:3000] + "\n\n"
    user += ("Text to rewrite:\n" + text.strip()) if text and text.strip() else "The box is empty: write a fresh suggestion that fits the context."
    return sys, user


# ---- writer prompts: every goal is an editable writer; GOALS above stay the built-in defaults ("Pro Concise") ----
REWRITE_WRITERS = {   # goal: (label, where it is used, sample for Try it)
    "image": ("Image prompt", "Make, Picture: your words. Film, a beat: the still", "dude on a rooftop at night neon vibes epic"),
    "edit": ("Edit instruction", "Make, Edit: what should change. Library: Fester", "make him wear a black leather jacket and put him in a bar, keep his face"),
    "motion": ("Motion prompt", "Make, Clip: your words. Film, a beat: what moves", "he turns toward the window and smiles, camera moves in"),
    "negative": ("Negative prompt", "Make, Fine tune: leave out. Prompt Lab: what to avoid", "don't make it blurry and no bad hands or text"),
    "camera": ("Camera move (QMA)", "Make, Edit: your own camera move", "show him from behind and a bit above, far away"),
    "story": ("Film idea", "Film: the idea. Library: the idea for Fable", "guy returns home after a long time"),
    "style": ("Style notes", "Film: style notes. Prompt Lab: the style", "make it look like an old movie, cool, artsy"),
    "idea": ("Prompt Lab idea", "Prompt Lab: what you want", "a man reading on a sunny balcony"),
    "prefix": ("Auto-prefix", "Prompt helpers: the auto-prefix", "soft natural light, film look"),
    "nudge": ("One small change", "Library, Recursify: what to change", "warmer light"),
}
_RW_NOTES = ("After this prompt the server adds only what the switches allow (model notes, keep-the-subject rule, mzqv rule, "
             "word limit, reference labels, safety line), plus the reply format (plain text, or JSON for several versions).")
for _g, (_label, _where, _sample) in REWRITE_WRITERS.items():
    _wp.register("rewrite." + _g, _label, _where, GOALS[_g], notes=_RW_NOTES, area="Rewrite", sample=_sample,
                 sample_hint="Text to rewrite")
