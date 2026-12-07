"""Search agent vs 1-ply agent (same nets), balanced sides and first/second."""
import json
import random
import sys
import time
from multiprocessing import Pool

from agent import NetAgent
from evaluate import load
from search import SearchAgent, play_game_search


def job(args):
    path, opp_path, side, n, seed, width, topk, dets = args
    nets, mnets = load(path)
    opp_search = opp_path.startswith("search:")
    onets, omnets = load(opp_path.replace("search:", ""))
    rng = random.Random(seed)
    other = "RS" if side == "ES" else "ES"
    w = 0
    for i in range(n):
        sa = SearchAgent(nets, mnets, width=width, topk=topk, dets=dets, rng=rng)
        if opp_search:
            fa = SearchAgent(onets, omnets, width=width, topk=topk, dets=dets, rng=rng)
        else:
            fa = NetAgent(onets, rng=rng, mull_nets=omnets)
        g, _ = play_game_search({side: sa, other: fa}, seed=rng.random(), first=i % 2)
        w += g.winner is not None and g.P[g.winner].side == side
    return w


def main():
    path = sys.argv[1]
    opp = sys.argv[2]
    n = int(sys.argv[3])
    width, topk, dets = (int(x) for x in sys.argv[4].split(","))
    t = time.time()
    with Pool(4) as pool:
        for side in ("ES", "RS"):
            w = sum(pool.map(job, [(path, opp, side, n // 4, 900 + k, width, topk, dets) for k in range(4)]))
            print(json.dumps({"search": path, "vs_1ply": opp, "side": side, "params": [width, topk, dets],
                              "win": w / (n // 4 * 4), "n": n // 4 * 4, "sec": round(time.time() - t)}), flush=True)


if __name__ == "__main__":
    main()
