"""Round robin between checkpoints (search agents, same search settings).

Every pair plays a balanced match (each side half the games, first/second
alternating). Prints the win-rate table and a Bradley-Terry (Elo-like)
rating. The games are also recorded (version-2 features) as training data.
Usage: python3 rr.py N_PER_PAIR name1 name2 ...   (names under checkpoints/)
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import itertools
import json
import math
import os
import sys

from play_lib import match_jobs, run_jobs, summarize, HERE

OUT = os.path.join(HERE, "selfplay", "rr")


def bt_ratings(names, table):
    """Bradley-Terry fit by simple iteration; returns Elo-scale ratings."""
    r = {n: 0.0 for n in names}
    for _ in range(2000):
        for a in names:
            num = den = 0.0
            for b in names:
                if a == b or (a, b) not in table:
                    continue
                w, n = table[(a, b)]
                p = 1 / (1 + 10 ** ((r[b] - r[a]) / 400))
                num += w - n * p
                den += n * p * (1 - p)
            if den:
                r[a] += 400 / math.log(10) * num / den * 0.5
        m = sum(r.values()) / len(r)
        r = {k: v - m for k, v in r.items()}
    return r


def main():
    n = int(sys.argv[1])
    names = sys.argv[2:]
    spec = lambda nm: {"path": f"checkpoints/model_{nm}.npz"}
    jobs, owner = [], []
    for i, (a, b) in enumerate(itertools.combinations(names, 2)):
        js = match_jobs(spec(a), spec(b), n, seed=100 + i, out_prefix=os.path.join(OUT, f"{a}__{b}"), record=True)
        jobs += js
        owner += [(a, b)] * len(js)
    print(len(jobs), "jobs", flush=True)
    res = run_jobs(jobs, log=lambda r: print(r["a"]["path"][-12:], r["b"]["path"][-12:], r["side_a"], r["wins_a"], "/", r["n"], r["sec"], flush=True))
    table = {}
    out = {"pairs": {}}
    for a, b in itertools.combinations(names, 2):
        rs = [r for r, o in zip(res, owner) if o == (a, b)]
        s = summarize(rs)
        table[(a, b)] = (s["win_a"] * s["n"], s["n"])
        table[(b, a)] = ((1 - s["win_a"]) * s["n"], s["n"])
        out["pairs"][f"{a} vs {b}"] = s
        print(f"{a:>8} vs {b:<8} {s['win_a']:.3f}  (A as ES {s['by_side']['ES']:.2f}, as RS {s['by_side']['RS']:.2f})  n={s['n']}")
    r = bt_ratings(names, table)
    out["elo"] = r
    for k in names:
        print(f"{k:>8} {r[k]:+.0f}")
    json.dump(out, open(os.path.join(HERE, "analysis", "round_robin.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
