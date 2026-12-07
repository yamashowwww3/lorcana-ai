"""Overnight pipeline: every step is skipped if its output already exists,
so the whole script can simply be started again after an interruption.

 A. round robin of old checkpoints (rr.py; resumes by itself)
 B. train the version-2 net on the round-robin games
 C. duels to choose the settings:
      v2 (new features) vs s10000 (old best)
      opponent read as a whole-turn beam (opp_width 3) vs one action at a time
 D. AlphaZero-style loop (alphaloop.py; resumes from its state file)
 E. mulligan refit on the loop's games, final evaluation
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "selfplay", "pipeline.log")
PY = sys.executable


def log(msg):
    line = time.strftime("%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def run(args, out=None):
    log("run: " + " ".join(args))
    with open(os.path.join(HERE, "selfplay", out or "pipeline_sub.out"), "a") as fh:
        r = subprocess.run([PY] + args, cwd=HERE, stdout=fh, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        log(f"FAILED ({r.returncode}): {' '.join(args)}")
        sys.exit(1)


def duels():
    p = os.path.join(HERE, "analysis", "duels.jsonl")
    if not os.path.exists(p):
        return []
    return [json.loads(l) for l in open(p) if l.strip()]


def duel(a, b, n):
    for d in duels():
        if d["a"] == a and d["b"] == b and d["n"] >= n * 0.95:
            return d
    run(["duel.py", a, b, str(n)], "duels.out")
    return [d for d in duels() if d["a"] == a and d["b"] == b][-1]


def git_push(msg, paths):
    trailer = ("\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n"
               "Claude-Session: https://claude.ai/code/session_014zUV1i576qoKxDTsQ2MPbr")
    subprocess.run(["git", "add", "-f"] + paths, cwd=HERE)
    subprocess.run(["git", "commit", "-q", "-m", msg + trailer], cwd=HERE)
    for i in range(4):
        if subprocess.run(["git", "-c", "push.negotiate=true", "push", "-u", "origin", "main"], cwd=HERE).returncode == 0:
            return
        time.sleep(2 ** (i + 1))


def main():
    os.makedirs(os.path.join(HERE, "selfplay"), exist_ok=True)
    names = ["final", "s1000", "s2500", "s5000", "s7500", "s10000"]
    # ---------------------------------------------------------------- A
    if not os.path.exists(os.path.join(HERE, "analysis", "round_robin.json")):
        while subprocess.run(["pgrep", "-f", "^python3 rr.py"], capture_output=True).returncode == 0:
            time.sleep(30)
        if not os.path.exists(os.path.join(HERE, "analysis", "round_robin.json")):
            run(["rr.py", "400"] + names, "rr_pipeline.out")
        log("A done: round robin")
        git_push("Round robin of checkpoints (search agents)", ["analysis/round_robin.json"])
    # ---------------------------------------------------------------- B
    boot = "checkpoints/model_v2_boot.npz"
    if not os.path.exists(os.path.join(HERE, boot)):
        run(["train_v2.py", boot, "selfplay/rr/*.npz", "--epochs", "6", "--lr", "1e-3"], "train_v2.out")
        log("B done: v2 net trained")
    # ---------------------------------------------------------------- C
    d1 = duel(boot, "checkpoints/model_s10000.npz", 400)
    log(f"C: v2_boot vs s10000 = {d1['win_a']:.3f} {d1['by_side']}")
    d2 = duel("checkpoints/model_s10000.npz:8,4,3,3", "checkpoints/model_s10000.npz:8,4,3,0", 400)
    log(f"C: opponent beam(3) vs greedy = {d2['win_a']:.3f} {d2['by_side']}")
    ow = 3 if d2["win_a"] >= 0.53 else 0
    best = boot if d1["win_a"] >= 0.53 else "checkpoints/model_s10000.npz"
    git_push("Duels: v2 features and opponent model", ["analysis/duels.jsonl"])
    # ---------------------------------------------------------------- D
    gens = int(os.environ.get("GENS", "10"))
    run(["alphaloop.py", "--gens", str(gens), "--best", best, "--trainee", boot,
         "--search", f"8,4,3,{ow}"], "alphaloop.out")
    log("D done: loop finished")
    # ---------------------------------------------------------------- E
    st = json.load(open(os.path.join(HERE, "selfplay", "loop", "state.json")))
    final = "checkpoints/model_loop_final.npz"
    if not os.path.exists(os.path.join(HERE, final)):
        run(["mull_fit2.py", st["best"], final, "selfplay/loop/g*/*.json"], "mull_fit2.out")
    sp = f":8,4,3,{ow}"
    duel(final + sp, st["best"] + sp, 600)                       # does the new mulligan help?
    duel(final + sp, "checkpoints/model_s10000.npz:8,4,3,0", 600)  # new vs old best, each its own settings
    duel(final + sp, "checkpoints/model_final.npz:8,4,3,0", 400)   # vs the search with the 1-ply-trained net
    log("E done: final evaluation")
    git_push("Final model of the improvement loop and its evaluation",
             [final, "analysis/duels.jsonl", "analysis/mull_search.json", "analysis/loop_state.json"])
    log("ALL DONE")


if __name__ == "__main__":
    main()
