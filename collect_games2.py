"""Logged games of the final AI (search agent v2) for the report, in the
same record format as collect_games.py (events, end-of-turn rich snapshots,
text log, lore sources). Batches of 100 games per file; restartable.
Usage: python3 collect_games2.py MODEL.npz GAMES OUT_DIR [width,topk,dets,opp_width]"""
import blas1  # noqa: F401
import gzip
import os
import pickle
import random
import sys
from multiprocessing import Pool

import collect_games  # noqa: F401  (patches Game: rich snapshots, Dime targets)
from play_lib import HERE, make_agent
from search2 import play_game2


def run(args):
    path, out_dir, b, params = args
    out = os.path.join(out_dir, f"games_{b:03d}.pkl.gz")
    if os.path.exists(out):
        return out
    rng = random.Random(4242 + b)
    w, k, d, ow = params
    sp = {"path": path, "width": w, "topk": k, "dets": d, "opp_width": ow}
    games = []
    for i in range(100):
        ag = {s: make_agent(sp, rng) for s in ("ES", "RS")}
        g, _, mulls = play_game2(ag, seed=rng.random(), first=i % 2, log=True)
        if g.winner is None:
            continue
        games.append({
            "winner": g.P[g.winner].side, "first": g.P[g.first].side, "turn": g.turn, "reason": g.win_reason,
            "events": g.events, "snaps": g.snaps, "rich": g.rich, "logs": g.logs,
            "lore_src": {p.side: p.stats for p in g.P}, "final_lore": {p.side: p.lore for p in g.P},
            "mulls": mulls,
        })
    tmp = out + ".tmp"
    with gzip.open(tmp, "wb") as f:
        pickle.dump(games, f)
    os.replace(tmp, out)
    return out


def main():
    path, n, out_dir = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    params = tuple(int(x) for x in (sys.argv[4] if len(sys.argv) > 4 else "8,4,3,0").split(","))
    out_dir = out_dir if os.path.isabs(out_dir) else os.path.join(HERE, out_dir)
    os.makedirs(out_dir, exist_ok=True)
    jobs = [(path, out_dir, b, params) for b in range(n // 100)]
    with Pool(4) as pool:
        for r in pool.imap_unordered(run, jobs):
            print("done", r, flush=True)


if __name__ == "__main__":
    main()
