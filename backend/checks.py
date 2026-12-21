"""Adherence checks: pure judging logic (torch-free).

Detectors (face embeddings, pose) and the vision writer live elsewhere and feed
these functions. Rules:
  * no face found      -> "skipped" ("no face found"), never a miss, never a retry
  * detector/writer down -> "unavailable" with the reason, never a miss, never a failure
  * only "miss" can mark a beat / trigger a retry.
"""
import math

STATUSES = ("pass", "miss", "skipped", "unavailable")


def _result(check, status, reason="", score=None):
    return {"check": check, "status": status, "score": score,
            "reason": reason, "frames": [], "ms": 0}


def _people(n):
    return "1 person" if n == 1 else f"{n} people"


def frame_times(duration_s):
    """First, middle and last frame times (last = duration - 0.05, never negative)."""
    d = max(0.0, float(duration_s or 0))
    return [0.0, round(d / 2, 3), round(max(0.0, d - 0.05), 3)]


def _finite(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def judge_face(sims, threshold, error=None, floor=None):
    """sims: {character name: similarity or None (no face found)}. floor (the setting face_match_floor): a face below it
    is somebody else, so the miss says "a face was found but it is not <name>: 0.12" (an identity swap)."""
    if error:
        return _result("face", "unavailable", str(error))
    sims = {k: _finite(v) for k, v in (sims or {}).items()}   # a nan / inf similarity counts as "no face found"
    found = {k: v for k, v in sims.items() if v is not None}
    if not found:
        reason = "no face found" if sims else "no characters to check"
        return _result("face", "skipped", reason)
    low = sorted(k for k, v in found.items() if v < threshold)
    score = round(min(found.values()), 3)
    if low:
        fl = _finite(floor)
        other = [k for k in low if fl is not None and found[k] < fl]
        weak = [k for k in low if k not in other]
        parts = [f"a face was found but it is not {k}: {found[k]:.2f}" for k in other]
        if weak:
            parts.append("face does not match " + ", ".join(f"{k} {found[k]:.2f}" for k in weak) + f" (needs {threshold:.2f})")
        return _result("face", "miss", "; ".join(parts), score)
    nofaces = sorted(k for k, v in sims.items() if v is None)
    reason = "all faces match"
    if nofaces:
        reason += "; no face found for " + ", ".join(nofaces)
    return _result("face", "pass", reason, score)


def judge_pose(people, expected, error=None):
    """people: [{"arms": int, "legs": int, "merged": bool}] as the detector reports them."""
    if error or people is None:
        return _result("pose", "unavailable", str(error or "pose detector gave no result"))
    if not isinstance(people, list) or not all(isinstance(p, dict) for p in people):
        return _result("pose", "unavailable", "pose detector gave an unreadable result")
    n = len(people)
    problems = []
    if n != int(expected):
        problems.append(f"{_people(n)} found, expected {int(expected)}")
    for i, p in enumerate(people, 1):
        if p.get("merged"):
            problems.append(f"person {i} looks merged with another")
        arms, legs = int(p.get("arms") or 0), int(p.get("legs") or 0)
        if arms > 2:
            problems.append(f"person {i} has {arms} arms")
        if legs > 2:
            problems.append(f"person {i} has {legs} legs")
    if problems:
        return _result("pose", "miss", "; ".join(problems), float(n))
    return _result("pose", "pass", "people and limbs look right", float(n))


def judge_must_show(reply, error):
    """reply: {"shows": bool, "reason": str} from the vision writer, or None."""
    if error:
        return _result("must_show", "unavailable", str(error))
    if not isinstance(reply, dict) or not isinstance(reply.get("shows"), bool):
        return _result("must_show", "unavailable", "vision writer gave no usable answer")
    reason = str(reply.get("reason") or "")
    if reply["shows"]:
        return _result("must_show", "pass", reason)
    return _result("must_show", "miss", reason or "required content not shown")


def outcome(results, retries, auto_retry):
    """"pass" | "retry" | "attention". Only a miss matters; one auto retry at most."""
    if not any(r.get("status") == "miss" for r in results or []):
        return "pass"
    if auto_retry and retries < 1:
        return "retry"
    return "attention"


def over_budget(results, budget_s):
    """Over check_budget_s, not counting a result's ms_model (time spent unloading the render model / loading the vision
    writer, which has its own limit)."""
    return sum(max(0, int(r.get("ms") or 0) - int(r.get("ms_model") or 0)) for r in results or []) > int(budget_s) * 1000
