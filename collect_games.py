"""Play logged search-vs-search games and save raw records for analysis.

Each record: winner/first/turn, events, end-of-turn rich snapshots
(lore, ink, hand, deck, board of both players), and the text log.
Saved in batches of 100 games per file so that a restart can resume.
"""
import gzip
import os
import pickle
import random
import sys
from multiprocessing import Pool

import engine
from engine import Game, DEFS
from evaluate import load
from search import SearchAgent, play_game_search

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "analysis", "raw")

_orig_end = Game.end_turn_finish
_orig_act = Game._activate


def _board(g, pi):
    p = g.P[pi]
    return {
        "lore": p.lore, "ink": p.ink, "hand": len(p.hand), "deck": len(p.deck),
        "chars": [(c.key, g.strength(pi, c), DEFS[c.key].W - c.damage, g.lore_of(pi, c)) for c in p.chars],
        "items": [c.key for c in p.items], "locs": [c.key for c in p.locs],
    }


def end_turn_finish(self):
    if self.log_on:
        self.rich.append((self.turn, self.active, _board(self, 0), _board(self, 1)))
    return _orig_end(self)


def _activate(self, pi, a):
    if self.log_on:
        _, iu, tgt = a
        it = self.find(iu)[2]
        if it is not None and it.key == "dime":
            c = self.find(tgt)[2]
            self.ev("dime_target", c.key, self.lore_of(pi, c))
    return _orig_act(self, pi, a)


Game.end_turn_finish = end_turn_finish
Game._activate = _activate
_orig_init = Game.__init__


def _init(self, *a, **k):
    _orig_init(self, *a, **k)
    self.rich = []


Game.__init__ = _init


def run(args):
    path, seed, nb, params = args
    out = os.path.join(RAW, f"games_{seed}_{nb}.pkl.gz")
    if os.path.exists(out):
        return out
    nets, mnets = load(path)
    rng = random.Random(seed * 1000 + nb)
    games = []
    for i in range(100):
        ag = {s: SearchAgent(nets, mnets, *params, rng=rng) for s in ("ES", "RS")}
        g, _ = play_game_search(ag, seed=rng.random(), first=i % 2, log=True)
        if g.winner is None:
            continue
        games.append({
            "winner": g.P[g.winner].side, "first": g.P[g.first].side, "turn": g.turn, "reason": g.win_reason,
            "events": g.events, "snaps": g.snaps, "rich": g.rich, "logs": g.logs,
            "lore_src": {p.side: p.stats for p in g.P}, "final_lore": {p.side: p.lore for p in g.P},
        })
    tmp = out + ".tmp"
    with gzip.open(tmp, "wb") as f:
        pickle.dump(games, f)
    os.replace(tmp, out)
    return out


def main():
    tag, n = sys.argv[1], int(sys.argv[2])
    params = tuple(int(x) for x in (sys.argv[3] if len(sys.argv) > 3 else "10,5,4").split(","))
    path = os.path.join(HERE, "checkpoints", f"model_{tag}.npz")
    jobs = [(path, 300 + (b % 4), b // 4, params) for b in range(n // 100)]
    with Pool(4) as pool:
        for r in pool.imap_unordered(run, jobs):
            print("done", r, flush=True)


if __name__ == "__main__":
    main()
