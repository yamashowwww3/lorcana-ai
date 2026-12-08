"""Benchmark: one agent against a fixed pool of different opponents.

A loop that only checks "does the new AI beat the previous best?" can go
in circles or learn tricks that only work against its own family. This
measures an agent against a pool that does not change: older AIs, search
players that judge positions by hand-written styles (styles.py) and a
1-ply rule-based player. What counts is the average AND the worst
opponent: getting stronger means the worst match improves too.

Usage: python3 bench.py AGENT [--n 400] [--tag NAME] [--pool "a;b;..."]
Agents are written as in duel.py. Writes analysis/bench_<tag>.json and
appends every match to analysis/duels.jsonl. Restartable (finished game
chunks are kept under selfplay/bench/<tag>/).
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import json
import math
import os
import time

from duel import parse
from play_lib import HERE, match_jobs, run_jobs, summarize

B = "checkpoints/loop3/best_g04.npz"   # only gives the mulligan nets to the style players
POOL = [
    "checkpoints/model_s10000.npz:8,4,3,0",       # first search AI (1 run of 10k games)
    "checkpoints/loop2/best_g04.npz:8,4,3,0",     # second loop's best
    "checkpoints/model_final.npz:8,4,3,0",        # net trained by 1-ply self-play, used with search
    B + ":8,4,3,0~race",
    B + ":8,4,3,0~control",
    B + ":8,4,3,0~hoard",
    B + ":8,4,3,0~balanced",
    B + "~heuristic",
]
# Strong players with another personality: the learned net plus a style
# formula (styles.py). The pure styles above lose 93-100% to the learned AI.
STYLED = [
    B + ":8,4,3,0~race*0.5",
    B + ":8,4,3,0~control*0.5",
    B + ":8,4,3,0~hoard*0.5",
    B + ":8,4,3,0~balanced*1.0",
    "checkpoints/loop/best_g01.npz:8,4,3,0",      # first loop's best (another ancestor)
]
POOLS = {"base": POOL, "styled": STYLED, "all": POOL[:3] + STYLED}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("agent")
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--pool", default="base", help="a pool name (base, styled, all) or agents separated by ;")
    ap.add_argument("--seed", type=int, default=31)
    args = ap.parse_args()
    pool = POOLS.get(args.pool) or [p for p in args.pool.split(";") if p]
    out_json = os.path.join(HERE, "analysis", f"bench_{args.tag}.json")
    rows = []
    for j, opp in enumerate(pool):
        t = time.time()
        jobs = match_jobs(parse(args.agent), parse(opp), args.n, seed=args.seed * 100 + j,
                          out_prefix=os.path.join(HERE, "selfplay", "bench", args.tag, f"o{j}"))
        s = summarize(run_jobs(jobs))
        rec = {"a": args.agent, "b": opp, **s, "sec": round(time.time() - t)}
        rows.append(rec)
        print(json.dumps(rec, ensure_ascii=False), flush=True)
        with open(os.path.join(HERE, "analysis", "duels.jsonl"), "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    wr = [r["win_a"] for r in rows]
    n = sum(r["n"] for r in rows)
    summary = {"agent": args.agent, "tag": args.tag, "games": n,
               "mean": sum(wr) / len(wr), "min": min(wr), "worst": rows[wr.index(min(wr))]["b"],
               "se_each": math.sqrt(0.25 / args.n), "rows": rows}
    json.dump(summary, open(out_json, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
