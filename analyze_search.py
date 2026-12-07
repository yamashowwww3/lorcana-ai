"""Like analyze.py, but both decks are played by the search agent."""
import json
import os
import random
import sys
from multiprocessing import Pool

from analyze import aggregate, OUT
from evaluate import load
from search import SearchAgent, play_game_search

HERE = os.path.dirname(os.path.abspath(__file__))


def run(args):
    path, n, seed, params = args
    nets, mnets = load(path)
    rng = random.Random(seed)
    games = []
    for i in range(n):
        ag = {s: SearchAgent(nets, mnets, *params, rng=rng) for s in ("ES", "RS")}
        g, _ = play_game_search(ag, seed=rng.random(), first=i % 2, log=True)
        if g.winner is None:
            continue
        games.append({
            "winner": g.P[g.winner].side, "first": g.P[g.first].side, "turn": g.turn,
            "reason": g.win_reason, "events": g.events, "snaps": g.snaps,
            "lore_src": {p.side: p.stats for p in g.P}, "inked": {p.side: p.inked for p in g.P},
            "final_lore": {p.side: p.lore for p in g.P}, "logs": g.logs if i < 3 else None,
        })
    return games


def main():
    tag, n = sys.argv[1], int(sys.argv[2])
    params = tuple(int(x) for x in (sys.argv[3] if len(sys.argv) > 3 else "10,5,4").split(","))
    path = os.path.join(HERE, "checkpoints", f"model_{tag}.npz")
    with Pool(4) as pool:
        parts = pool.map(run, [(path, n // 4, 177 + k, params) for k in range(4)])
    games = [g for p in parts for g in p]
    A = aggregate(games)
    json.dump(A, open(os.path.join(OUT, f"summary_search_{tag}.json"), "w"), ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, f"sample_games_search_{tag}.txt"), "w") as f:
        for g in [g for g in games if g["logs"]][:6]:
            f.write(f"=== 先攻 {g['first']} / 勝者 {g['winner']} ({g['reason']}) 最終ロア {g['final_lore']}\n")
            f.write("\n".join(g["logs"]) + "\n\n")
    print(json.dumps({k: v for k, v in A.items() if k != "sides"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
