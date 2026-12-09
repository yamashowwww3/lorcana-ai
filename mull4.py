"""Does choosing the mulligan with the value net beat the mulligan net?

The mulligan net (64-32, trained on game results) and the value net
disagree: RS puts Sisu back from 96% of opening hands although the value
net rates Sisu in hand above any other RS card. Here the same best model
plays with mull_mode "value" (the mulligan net's top choices re-ranked by
the value net on re-dealt starts, search4.SearchAgent4.mull_by_value)
against itself with the mulligan net alone, over all 16 pairings.

  python3 mull4.py --tag m1 --games 1600 --top 24,6 --workers 4
Writes analysis/mull4_<tag>.json.
"""
import argparse
import json
import os
import time

from play4 import match_jobs, run_jobs, summarize

HERE = os.path.dirname(os.path.abspath(__file__))


def best_model():
    return json.load(open(os.path.join(HERE, "selfplay", "four", "state.json")))["best"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="m1")
    ap.add_argument("--model", default=None)
    ap.add_argument("--games", type=int, default=1600, help="per variant, over the 16 pairings")
    ap.add_argument("--top", default="24,6", help="variants: how many of the net's choices the value net re-ranks")
    ap.add_argument("--k", type=int, default=8)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    path = a.model or best_model()
    base = {"path": path}
    out_dir = os.path.join(HERE, "selfplay", "mull4", a.tag)
    os.makedirs(out_dir, exist_ok=True)
    res = {"model": path, "k": a.k, "variants": {}}
    for i, top in enumerate(int(x) for x in a.top.split(",")):
        spec = dict(base, mull_mode="value", mull_top=top, mull_k=a.k)
        jobs = match_jobs(spec, base, a.games, seed=7100 + i, out_prefix=os.path.join(out_dir, f"top{top}"))
        t0 = time.time()
        rs = run_jobs(jobs, a.workers)
        s = summarize(rs)
        s["secs"] = round(time.time() - t0)
        res["variants"][f"top{top}"] = s
        print(f"{time.strftime('%H:%M')} top{top}: {s['win_a']:.3f} ({s['n']} games) edge {s['edge']}", flush=True)
        json.dump(res, open(os.path.join(HERE, "analysis", f"mull4_{a.tag}.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
