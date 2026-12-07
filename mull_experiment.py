"""Randomised mulligan experiment.

Play is done by the trained model. At mulligan, each card of the opening 7
is put back independently with probability 1/2. Because the keep/toss choice
is random, the win-rate difference between "kept" and "put back" for a card
is an unbiased estimate of the effect of keeping it (averaged over hands).
The same data is then used to (re)fit the mulligan model.
"""
import json
import os
import random
import sys
from multiprocessing import Pool

import numpy as np

from agent import MLP, MULL_DIM, NetAgent, mull_feat, play_game, SIDES
from engine import DEFS
from evaluate import load

HERE = os.path.dirname(os.path.abspath(__file__))


class RandMull(NetAgent):
    def mulligan(self, g):
        pi = g.decider()
        return [k for k in g.P[pi].hand if self.rng.random() < 0.5]


def run(args):
    path, n, seed = args
    nets, _ = load(path)
    rng = random.Random(seed)
    ag = RandMull(nets, eps=0.0, rng=rng)
    rows = []
    for i in range(n):
        g = play_game({"ES": ag, "RS": ag}, seed=rng.random(), first=i % 2, log=True)
        if g.winner is None:
            continue
        for e in g.events:
            if e[2] == "mulligan":
                pi = e[3]
                rows.append({"side": g.P[pi].side, "first": g.first == pi, "hand": list(e[5]),
                             "toss": list(e[4]), "win": g.winner == pi})
    return rows


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "100000"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 40000
    path = os.path.join(HERE, "checkpoints", f"model_{tag}.npz")
    with Pool(4) as pool:
        parts = pool.map(run, [(path, n // 4, 500 + k) for k in range(4)])
    rows = [r for p in parts for r in p]
    json.dump(rows, open(os.path.join(HERE, "analysis", "mull_rows.json"), "w"))
    print(len(rows), "mulligan records")


if __name__ == "__main__":
    main()
