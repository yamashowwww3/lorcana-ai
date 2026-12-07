"""Compare checkpoints against the same fixed opponent with balanced first/second."""
import json
import os
import random
import sys
from multiprocessing import Pool

import numpy as np

from agent import MLP, FEAT, SIDES, NetAgent, HeuristicAgent, play_game, MULL_DIM

CK = os.path.join(os.path.dirname(__file__), "checkpoints")


def load(path):
    z = np.load(path, allow_pickle=True)
    nets, mnets = {}, {}
    for s in SIDES:
        m = MLP(FEAT[s].dim); m.set(z[s].item()); nets[s] = m
        mm = MLP(MULL_DIM[s], 32, 16); mm.set(z["mull_" + s].item()); mnets[s] = mm
    return nets, mnets


def agent_from(path, rng, eps=0.0):
    nets, mnets = load(path)
    return NetAgent(nets, eps=eps, rng=rng, mull_nets=mnets)


def job(args):
    path, side, opp_kind, n, seed = args
    rng = random.Random(seed)
    if opp_kind == "heuristic":
        opp = HeuristicAgent(rng)
    else:
        opp = agent_from(opp_kind, rng)
    me = agent_from(path, rng)
    other = "RS" if side == "ES" else "ES"
    w = 0
    for i in range(n):
        g = play_game({side: me, other: opp}, seed=rng.random(), first=i % 2)
        w += g.winner is not None and g.P[g.winner].side == side
    return w


def main():
    tags = sys.argv[1].split(",")
    opp = sys.argv[2] if len(sys.argv) > 2 else "heuristic"
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 200
    res = {}
    with Pool(4) as pool:
        for t in tags:
            path = os.path.join(CK, f"model_{t}.npz")
            for side in SIDES:
                jobs = [(path, side, opp, n // 4, 1000 + k) for k in range(4)]
                w = sum(pool.map(job, jobs))
                res[(t, side)] = w / (n // 4 * 4)
                print(json.dumps({"ckpt": t, "side": side, "opp": os.path.basename(opp), "win": res[(t, side)], "n": n // 4 * 4}), flush=True)


if __name__ == "__main__":
    main()
