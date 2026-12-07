"""Second overnight pipeline, after pipeline.py. Restartable like the first:
every step is skipped when its output exists.

 F. wait for pipeline.py to finish (first loop, its mulligan refit and duels),
    or for selfplay/loop/STOPPED: the first loop was stopped by hand
 G. second loop (alphaloop2.py): old-feature and version-2 nets trained side
    by side, 2000 games a generation (8 generations, to finish overnight),
    the best of them gated
 H. mulligan refit on the search games of both loops
 I. final evaluation:
      the new mulligan model vs the loop's best (same value nets)
      final vs s10000 (where we started), 1000 games
      more search at play time (width 12, top 6, 6 determinizations)
      final vs the model trained with 1-ply play (model_final)
"""
import blas1  # noqa: F401
import json
import os
import subprocess
import time

from pipeline import HERE, duel, git_push, log, run


def main():
    # ---------------------------------------------------------------- F
    stopped = os.path.join(HERE, "selfplay", "loop", "STOPPED")
    while "ALL DONE" not in open(os.path.join(HERE, "selfplay", "pipeline.log")).read() and not os.path.exists(stopped):
        if subprocess.run(["pgrep", "-f", r"python3 pipeline\.py$"], capture_output=True).returncode != 0:
            log("F: pipeline.py is not running and not done; starting it again")
            subprocess.Popen(["python3", "pipeline.py"], cwd=HERE,
                             stdout=open(os.path.join(HERE, "selfplay", "pipeline.out"), "a"),
                             stderr=subprocess.STDOUT)
        time.sleep(60)
    st1 = json.load(open(os.path.join(HERE, "selfplay", "loop", "state.json")))
    log(f"F done: first loop best {st1['best']}, trainee {st1['trainee']}")
    # ---------------------------------------------------------------- G
    # the version-2 trainee starts from the first loop's best if that is a
    # version-2 net (its later candidates, trained on a shorter window, were weaker)
    v2_start = st1["best"] if "loop/best_" in st1["best"] else st1["trainee"]
    league = ["checkpoints/model_s10000.npz"] + [p for p in st1["league"] if p != "checkpoints/model_s10000.npz"]
    gens = int(os.environ.get("GENS2", "8"))
    # gate threshold 0.52 from generation 4 on: candidates kept scoring
    # 0.49-0.52, a gain 600 games cannot separate at 0.53
    run(["alphaloop2.py", "--gens", str(gens), "--games", os.environ.get("GAMES2", "2000"), "--gate-thr", "0.52",
         "--best", st1["best"],
         "--trainees", "checkpoints/model_s10000.npz," + v2_start,
         "--league", ",".join(league)], "alphaloop2.out")
    st2 = json.load(open(os.path.join(HERE, "selfplay", "loop2", "state.json")))
    log(f"G done: second loop best {st2['best']}")
    # ---------------------------------------------------------------- H
    # the last version-2 trainee may be better than the last accepted best:
    # 1000 more games decide which one gets the new mulligan model
    sp = ":8,4,3,0"
    base = st2["best"]
    last = [t for t in st2["trainees"] if t != st2["best"] and "cand_" in t and t.endswith("_t1.npz")]
    if last:
        r = duel(last[0] + sp, st2["best"] + sp, 1000)
        log(f"H: last trainee {last[0]} vs best {st2['best']}: {r['win_a']:.3f} {r['by_side']}")
        if r["win_a"] >= 0.52:
            base = last[0]
    log(f"H: final value nets from {base}")
    final = "checkpoints/model_loop2_final.npz"
    if not os.path.exists(os.path.join(HERE, final)):
        run(["mull_fit2.py", base, final, "selfplay/loop*/g*/*.json"], "mull_fit2.out")
    log("H done: mulligan refit")
    # ---------------------------------------------------------------- I
    for a, b, n in [(final + sp, base + sp, 600),
                    (final + sp, "checkpoints/model_s10000.npz" + sp, 1000),
                    (final + ":12,6,6,0", final + sp, 400),
                    (final + sp, "checkpoints/model_final.npz" + sp, 400)]:
        r = duel(a, b, n)
        log(f"I: {a} vs {b}: {r['win_a']:.3f} {r['by_side']}")
    git_push("Second improvement loop: final model and evaluation",
             [final, "analysis/duels.jsonl", "analysis/mull_search.json", "analysis/loop2_state.json"])
    log("ALL DONE 2")


if __name__ == "__main__":
    main()
