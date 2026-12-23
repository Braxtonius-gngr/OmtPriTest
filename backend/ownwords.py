"""The user's words stay the user's words.

keep_ages(source, out): an AI writer's text without any age the user did not give. The writers are told not to state one
(writerprompts.OWN), but a language model still guesses "a 30-year-old man" now and then, so the reply is checked too.
Parts / final_*: the exact prompt a render sends, split into the user's words and each thing OMT adds, with the reason and
the switch that turns it off. The render path and the page's "Exact prompt" panel use the same functions."""
import json
import os
import re

from . import writerprompts as _wp

_TENS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
_ONES = "one|two|three|four|five|six|seven|eight|nine"
_WORDN = rf"(?:(?:{_TENS})(?:[- ](?:{_ONES}))?|eighteen|nineteen)"
_NUM = rf"(?:(?:1[89]|[2-9]\d)(?:\s?(?:-|–|to)\s?(?:1[89]|[2-9]\d))?|{_WORDN})"
_DEC = r"(?:[2-9]0'?s|twenties|thirties|forties|fifties|sixties|seventies|eighties|nineties)"
_PERSON = r"(?:man|men|woman|women|male|males|female|females|guy|guys|person|people|adult|adults|lady|ladies|couple|gentleman|gentlemen|dude|dudes|model|models|stud|studs|hunk|hunks)"
# job and hobby words name a person too ("a young surfer"); only for words that say little about things ("older computer" stays)
_DOER = r"(?:\w{2,}(?:ers?|ors?|ists?|cians?|anics?|[a-z]men|[a-z]man)|chefs?|cooks?|athletes?|cowboys?|students?|soldiers?|guards?|nurses?|pilots?)"
_SOFT = r"(?:young(?:er)?(?:[- ]looking)?|youthful|older|elderly|middle[- ]aged|mature)"
_Q = r"(?:about |around |roughly |approximately |maybe |probably )?"
# each alternative is a whole mention, so cutting it out leaves a sentence
AGE = re.compile(
    rf"(?P<yo>\b{_Q}(?P<n1>{_NUM})[- ]?(?:years?|yrs?)[- ]?olds?\b|\b{_Q}(?P<n2>{_NUM}) ?(?:yo|y/o)\b)"
    rf"|(?P<aged>\b(?:aged|age of|age:?) {_Q}(?P<n3>{_NUM})\b(?! ?(?:%|percent|mm|degrees)))"
    rf"|(?P<dec>\b(?:(?:apparently |probably )?in (?:his|her|their) )(?:early|mid|late)?(?:[- ]?to[- ]?(?:mid|late))?[- ]?{_DEC}\b)"
    rf"|(?P<dec2>\b(?:early|mid|late)[- ]{_DEC}\b(?= {_PERSON}\b| \w+ {_PERSON}\b))"
    rf"|(?P<soft>\b{_SOFT}\b(?=(?:(?:, [\w-]+){{0,3}},?(?: [\w-]+)?)? {_PERSON}\b)|\bold\b(?= {_PERSON}\b)"
    rf"|\b(?:young|youthful|elderly|middle[- ]aged)\b(?=(?: [\w-]+)? {_DOER}\b(?! (?:tree|plant|animal)s?)))", re.I)


def _n(m): return (m.group("n1") or m.group("n2") or m.group("n3") or "").lower()


def ages(text):
    """Every age mention in text, as written."""
    return [m.group(0).strip() for m in AGE.finditer(str(text or ""))]


def _tidy(t):
    t = re.sub(r"\(\s*\)", "", t)
    t = re.sub(r"[ \t]{2,}", " ", t); t = re.sub(r" +([,.;:!?)])", r"\1", t)
    t = re.sub(r"([,;:])(?:\s*[,;])+", r"\1", t); t = re.sub(r"[,;]\s*([.!?])", r"\1", t)
    t = re.sub(r"(^|[.!?]\s+)[,;]\s*", r"\1", t)
    return t.strip()


def keep_ages(source, out):
    """out without the ages that source (the user's own words) does not have. When the user gave exactly one age and the
    writer swapped it for another number, the user's number is put back. A text that reads as underage is left alone:
    refuse_minor has to see it. Off with the switch "own_ages"."""
    if not isinstance(out, str) or not out or not _wp.setting("own_ages") or _wp.minor_terms(out): return out
    src = list(AGE.finditer(str(source or "")))
    mine = {m.group(0).lower().strip() for m in src}; nums = {_n(m) for m in src if _n(m)}
    softs = {m.group("soft").lower() for m in src if m.group("soft")}
    one = next(iter(nums)) if len(nums) == 1 else None

    cut = []
    def sub(m):
        t = m.group(0)
        if t.lower().strip() in mine or (m.group("soft") and m.group("soft").lower() in softs): return t
        n = _n(m)
        if n and n in nums: return t
        if len(nums) > 1 and (m.group("soft") or "").lower() in ("older", "younger"): return t   # two given ages: this tells the people apart
        if n and one:
            a = next(g for g in ("n1", "n2", "n3") if m.group(g)); s = m.start(a) - m.start(0)
            return t[:s] + one + t[s + len(m.group(a)):]
        cut.append(t); return "\x00"
    new = AGE.sub(sub, out)
    if new == out: return out
    # what is left around a cut: "a \0 man" -> "a man", "a man, \0, in" -> "a man, in", "is \0." -> dropped with its verb
    new = re.sub(r"\b(?:who is|who's|he is|she is|they are|is|looks|appears(?: to be)?)\s+\x00(?=\s*[,.;]|\s*$)", "\x00", new, flags=re.I)
    new = re.sub(r"\s*,\s*\x00\s*(?=[,.;]|$)", "", new)
    new = re.sub(r"\b(a)n?\s+\x00[\s,-]*(\w)", lambda m: m.group(1) + ("n " if m.group(2).lower() in "aeiou" else " ") + m.group(2), new, flags=re.I)
    new = re.sub(r"\x00[\s,-]*", "", new)
    t = _tidy(new)
    return t[:1].upper() + t[1:] if out[:1].isupper() and t else t


def keep_ages_in(source, obj):
    """keep_ages over every text in a writer's reply (lists and dicts are walked, other values pass through)."""
    if isinstance(obj, str): return keep_ages(source, obj)
    if isinstance(obj, list): return [keep_ages_in(source, x) for x in obj]
    if isinstance(obj, dict): return {k: keep_ages_in(source, v) for k, v in obj.items()}
    return obj


def keep_ages_json(source, text):
    """keep_ages for a caption that may itself be JSON text (PAN2's timed captions): each value is checked, the shape stays."""
    try: obj = json.loads(text)
    except Exception: return keep_ages(source, text)
    new = keep_ages_in(source, obj)
    return text if new == obj else json.dumps(new, ensure_ascii=False)


# ---- the exact prompt ----
def add_trigger(prompt, trigger, off=False):
    """(prompt, added): the LoRA's trigger word in front when it is missing and the switch is on."""
    p = prompt or ""
    if not trigger or off or not _wp.setting("auto_trigger") or os.environ.get("RSI_AUTO_TRIGGER", "1") == "0" or str(trigger).lower() in p.lower(): return p, ""
    return (f"{trigger}, {p}", f"{trigger}, ") if p.strip() else (trigger, trigger)


def split_parts(final, words, added):
    """final as [{text, by, why?, switch?}] in order: `added` = [(text, why, switch)] found in final are OMT's, the rest is
    the user's. An added text that is not in final (the user already wrote it) is skipped."""
    marks = []
    for text, why, switch in added:
        at = final.find(text) if text else -1
        if at >= 0 and not any(at < b and a < at + len(text) for a, b, *_ in marks): marks.append((at, at + len(text), why, switch))
    out = []; at = 0
    for a, b, why, switch in sorted(marks):
        if final[at:a]: out.append(dict(text=final[at:a], by="you"))
        out.append(dict(text=final[a:b], by="omt", why=why, switch=switch)); at = b
    if final[at:]: out.append(dict(text=final[at:], by="you"))
    return out
