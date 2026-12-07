"""Self-play games that also record, at the start of each turn, what the
player to move can see of the opponent's hand and what it really is
(hand-reading training data, see hand.py).
Usage: python3 collect_hand.py MODEL.npz GAMES OUT_DIR [SEED]
Restartable: finished jobs are skipped."""
import blas1  # noqa: F401
import os
import sys
import time

from play_lib import HERE, match_jobs, run_jobs, summarize

model, n, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
seed = int(sys.argv[4]) if len(sys.argv) > 4 else 9500
sp = {"path": model, "width": 8, "topk": 4, "dets": 3, "opp_width": 0}
jobs = match_jobs(sp, sp, n, seed=seed, out_prefix=os.path.join(HERE, out, "self"), record=True)
for j in jobs:
    j["hand"] = True
t = time.time()
s = summarize(run_jobs(jobs))
print(f"{s['n']} games in {time.time() - t:.0f}s", flush=True)
