"""What a job actually sent to the model, kept on its record so the Running page can show it:
the final prompt and negative, the seed and settings really used, and every switch that changed something."""

PROMPT_CAP = 4000


def record(job, sent):
    """Store `sent` on the job dict. The job's seed (and steps/frames) become the values actually used;
    a different requested seed is kept as seed_asked."""
    s = {k: v for k, v in dict(sent).items() if v is not None and v != []}
    for k in ("prompt", "negative"):
        if isinstance(s.get(k), str): s[k] = s[k][:PROMPT_CAP]
    used = s.get("seed")
    if used is not None:
        if job.get("seed") is not None and job["seed"] != used and "seed_asked" not in job:
            job["seed_asked"] = job["seed"]
        job["seed"] = used
    for k in ("steps", "frames"):
        if s.get(k) is not None: job[k] = s[k]
    job["sent"] = s
    return job


ALIASES = ({"guidance_scale", "true_cfg_scale"},)   # the same guidance value under each pipeline's own name


def dropped(asked, accepted, ignore=("generator",)):
    """Request fields the pipeline does not take (so they never reached the model)."""
    out = [k for k in asked if k not in accepted and k not in ignore]
    for g in ALIASES:
        if g & set(accepted): out = [k for k in out if k not in g]
    return out
