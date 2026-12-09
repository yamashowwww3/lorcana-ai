"""Round robin of four-deck models (and the heuristic search) over all 16
deck pairings, with a Bradley-Terry rating on the Elo scale; optionally the
ES/RS champion of the earlier loops against each model in ES vs RS.

  python rr4.py --tag r1 --players g01,g02,g03,g05,cand_g08,heuristic --per 6 --workers 2

A player is a checkpoint under checkpoints/four (best_gNN given as gNN) or
"heuristic". --per: games per deck pairing per player pair (even).
Resumable: game results are kept per job under selfplay/rr4/<tag>/.
Writes analysis/rr4_<tag>.json.
"""
import argparse
import itertools
import json
import math
import os

from play4 import match_jobs, run_jobs, summarize, pairings

HERE = os.path.dirname(os.path.abspath(__file__))


def path_of(p):
    if p == "heuristic":
        return "heuristic"
    name = f"best_{p}" if p.startswith("g") else p
    return f"checkpoints/four/{name}.npz"


def bradley_terry(names, wins, games, iters=500):
    """Ratings on the Elo scale (mean 0) from pairwise wins and games."""
    r = {n: 1.0 for n in names}
    for _ in range(iters):
        new = {}
        for i in names:
            w = sum(wins.get((i, j), 0) for j in names if j != i)
            d = sum(games.get((i, j), 0) / (r[i] + r[j]) for j in names if j != i and games.get((i, j)))
            new[i] = max(w, 0.5) / d if d else r[i]
        g = math.exp(sum(math.log(v) for v in new.values()) / len(new))
        r = {n: v / g for n, v in new.items()}
    return {n: round(400 * math.log10(v), 1) for n, v in r.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="r1")
    ap.add_argument("--players", default="g01,g02,g03,g05,cand_g08,heuristic")
    ap.add_argument("--per", type=int, default=6)
    ap.add_argument("--champion", default="checkpoints/league1/best_g02.npz")
    ap.add_argument("--champ-vs", default="", help="players that also play the ES/RS champion in ES vs RS")
    ap.add_argument("--champ-games", type=int, default=200)
    ap.add_argument("--search", default="8,4,3,0")
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    w, k, d, o = (int(x) for x in args.search.split(","))

    def spec(p, kind=None):
        s = {"path": path_of(p) if kind is None else p, "width": w, "topk": k, "dets": d, "opp_width": o}
        if kind:
            s["kind"] = kind
        return s

    out = os.path.join(HERE, "selfplay", "rr4", args.tag)
    players = [p for p in args.players.split(",") if p]
    jobs, owner = [], []
    for n, (a, b) in enumerate(itertools.combinations(players, 2)):
        js = match_jobs(spec(a), spec(b), args.per * len(pairings()), seed=7700 + n,
                        out_prefix=os.path.join(out, f"{a}__{b}"))
        jobs += js
        owner += [(a, b)] * len(js)
    champ = [p for p in args.champ_vs.split(",") if p]
    for n, a in enumerate(champ):
        js = match_jobs(spec(a), spec(args.champion, "v2"), args.champ_games, seed=7900 + n,
                        out_prefix=os.path.join(out, f"{a}__champion"), pairs=[("ES", "RS"), ("RS", "ES")])
        jobs += js
        owner += [(a, "champion")] * len(js)
    res = run_jobs(jobs, workers=args.workers)
    by = {}
    # run_jobs returns in completion order: match results back to pairs by the job's specs and decks
    key = {}
    for (a, b), job in zip(owner, jobs):
        key[(json.dumps(job["a"], sort_keys=True), json.dumps(job["b"], sort_keys=True))] = (a, b)
    for r in res:
        ab = key[(json.dumps(r["a"], sort_keys=True), json.dumps(r["b"], sort_keys=True))]
        by.setdefault(ab, []).append(r)
    wins, games, table = {}, {}, {}
    for (a, b), rs in by.items():
        s = summarize(rs)
        table[f"{a} vs {b}"] = s
        if b == "champion":
            continue
        n = s["n"]
        wa = round(s["win_a"] * n)
        wins[(a, b)], wins[(b, a)] = wa, n - wa
        games[(a, b)] = games[(b, a)] = n
    elo = bradley_terry(players, wins, games)
    rep = {"players": players, "elo": elo, "per_pairing": args.per, "table": table}
    os.makedirs(os.path.join(HERE, "analysis"), exist_ok=True)
    json.dump(rep, open(os.path.join(HERE, "analysis", f"rr4_{args.tag}.json"), "w"), indent=1, ensure_ascii=False)
    for p in sorted(players, key=lambda p: -elo[p]):
        print(f"{p:10s} {elo[p]:+7.1f}")
    for t, s in table.items():
        print(f"{t:28s} {s['win_a']:.3f} n={s['n']} edge {s.get('edge')}")


if __name__ == "__main__":
    main()
