"""A/B test of a play-time change (no retraining): the same model with the
change on (A) against the change off (B), over all 16 deck pairings, and
optionally the ES/RS champion with and without it in ES vs RS.

  python ab_play.py --tag drawfirst --n 1600 --a '{"draw_first":1,"use_prune":1}' \
      --b '{"draw_first":0,"use_prune":0}' --champ 400

Writes analysis/ab_<tag>.json (resumable through selfplay/ab/<tag>/)."""
import argparse
import json
import os

from play4 import match_jobs, run_jobs, summarize

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--model", default="checkpoints/four/best_g05.npz")
    ap.add_argument("--a", default="{}")
    ap.add_argument("--b", default="{}")
    ap.add_argument("--n", type=int, default=1600)
    ap.add_argument("--champ", type=int, default=0, help="games of the ES/RS champion A vs B in ES vs RS")
    ap.add_argument("--champion", default="checkpoints/league1/best_g02.npz")
    ap.add_argument("--search", default="8,4,3,0")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=71, help="another seed: new deals, for a second batch of an A/B")
    ap.add_argument("--with-deck", default=None,
                    help="only the pairings with this deck on either side (ES-x and x-ES): a change that only touches one deck")
    ap.add_argument("--events", action="store_true", help="keep the move log of each game (<out>.ev.json.gz), to see how A played")
    ap.add_argument("--pairs", default=None,
                    help="only these pairings, e.g. ES-AE,AE-ES: a change that matters in one matchup")
    args = ap.parse_args()
    w, k, d, o = (int(x) for x in args.search.split(","))
    base = {"width": w, "topk": k, "dets": d, "opp_width": o}
    ea, eb = json.loads(args.a), json.loads(args.b)
    out = os.path.join(HERE, "selfplay", "ab", args.tag)
    os.makedirs(out, exist_ok=True)
    rep = {"a": ea, "b": eb, "model": args.model}
    if args.n:
        sa, sb = {**base, "path": args.model, **ea}, {**base, "path": args.model, **eb}
        pairs = None
        if args.with_deck:
            from play4 import pairings
            pairs = [p for p in pairings() if args.with_deck in p]
        if args.pairs:
            pairs = [tuple(x.split("-")) for x in args.pairs.split(",")]
        jobs = match_jobs(sa, sb, args.n, seed=args.seed, out_prefix=os.path.join(out, "four"), pairs=pairs)
        if args.events:
            for j in jobs:
                j["events"] = True
        res = run_jobs(jobs, args.workers, log=lambda r: print(r["deck_a"], r["deck_b"], r["wins_a"], "/", r["n"], flush=True))
        rep["four"] = summarize(res)
    if args.champ:
        sa = {**base, "kind": "v2", "path": args.champion, **ea}
        sb = {**base, "kind": "v2", "path": args.champion, **eb}
        jobs = match_jobs(sa, sb, args.champ, seed=72, out_prefix=os.path.join(out, "champ"),
                          pairs=[("ES", "RS"), ("RS", "ES")])
        res = run_jobs(jobs, args.workers, log=lambda r: print("champ", r["deck_a"], r["deck_b"], r["wins_a"], "/", r["n"], flush=True))
        rep["champ"] = summarize(res)
    path = os.path.join(HERE, "analysis", f"ab_{args.tag}.json")
    json.dump(rep, open(path, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: (v.get("win_a") if isinstance(v, dict) and "win_a" in v else v) for k, v in rep.items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
