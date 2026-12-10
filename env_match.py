"""Our four decks against the environment decks (envdecks4: Steelsong SS,
Bounce BM), the same model playing both sides: the matchup win rates of the
four decks against two lists of the real-world field.

  python env_match.py --tag g09nd --model checkpoints/fourb/best_g09nd.npz --n 800

Writes analysis/env_match_<tag>.json (resumable through selfplay/env/<tag>/).
"""
import argparse
import json
import math
import os

from play4 import match_jobs, run_jobs, summarize

HERE = os.path.dirname(os.path.abspath(__file__))
OURS = ("ES", "RS", "AE", "AR")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--model", default=open(os.path.join(HERE, "checkpoints", "current4.txt")).read().strip())
    ap.add_argument("--env-model", default=None, help="the model playing the environment decks (default: --model)")
    ap.add_argument("--a", default="{}", help="extra settings of our side")
    ap.add_argument("--n", type=int, default=800)
    ap.add_argument("--env", default="SS,BM")
    ap.add_argument("--ours", default=",".join(OURS))
    ap.add_argument("--search", default="8,4,3,0")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=81)
    ap.add_argument("--events", action="store_true")
    args = ap.parse_args()
    w, k, d, o = (int(x) for x in args.search.split(","))
    base = {"width": w, "topk": k, "dets": d, "opp_width": o}
    sa = {**base, "path": args.model, **json.loads(args.a)}
    sb = {**base, "path": args.env_model or args.model}
    pairs = [(x, e) for x in args.ours.split(",") for e in args.env.split(",")]
    out = os.path.join(HERE, "selfplay", "env", args.tag)
    os.makedirs(out, exist_ok=True)
    jobs = match_jobs(sa, sb, args.n, seed=args.seed, out_prefix=os.path.join(out, "env"), pairs=pairs)
    for j in jobs:
        j["events"] = args.events
    res = run_jobs(jobs, args.workers, log=lambda r: print(r["deck_a"], r["deck_b"], r["wins_a"], "/", r["n"], flush=True))
    s = summarize(res)
    table = {}
    for r in res:
        t = table.setdefault(f"{r['deck_a']}-{r['deck_b']}", [0, 0])
        t[0] += r["wins_a"]
        t[1] += r["n"]
    rep = {"model": args.model, "env_model": sb["path"], "a": json.loads(args.a), "n": s["n"],
           "by_pair": {p: {"win": round(wn / n, 3), "se": round(math.sqrt(wn / n * (1 - wn / n) / n), 3), "n": n}
                       for p, (wn, n) in sorted(table.items()) if n},
           "by_deck": s["by_deck"]}
    path = os.path.join(HERE, "analysis", f"env_match_{args.tag}.json")
    json.dump(rep, open(path, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(rep["by_pair"], ensure_ascii=False))


if __name__ == "__main__":
    main()
