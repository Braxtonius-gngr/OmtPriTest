import os, glob, shutil
os.makedirs("jax_train", exist_ok=True)
TRIGGER = "jx1"            # your LoRA trigger word
for s in glob.glob("photos/jax*.*"):
    n = os.path.basename(s); shutil.copy(s, f"jax_train/{n}")
    open(f"jax_train/{n}.txt", "w").write(TRIGGER)   # add a one-line scene after the trigger if you want
