"""Fine-tune the value nets from self-play of the search agent (both sides).

Starts from checkpoints/model_final.npz. Each generation: workers play games
in which both decks use SearchAgent (whole own turn + opponent reply), the
positions after each decision are labelled 0.8*win + 0.2*lore margin, and
the nets are trained on a replay buffer of recent search games.
Mulligan nets are kept as refitted from the randomised experiment.
Restart-safe: --resume checkpoints/model_s_latest.npz.
"""
import argparse
import json
import os
import random
import time
from multiprocessing import Pool

import numpy as np

from agent import MLP, FEAT, SIDES, MULL_DIM
from search import SearchAgent, play_game_search

CK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "checkpoints")


def build(weights, mweights):
    nets, mnets = {}, {}
    for s in SIDES:
        m = MLP(FEAT[s].dim); m.set(weights[s]); nets[s] = m
        mm = MLP(MULL_DIM[s], 32, 16); mm.set(mweights[s]); mnets[s] = mm
    return nets, mnets


def worker(args):
    weights, mweights, n, seed, eps, params = args
    nets, mnets = build(weights, mweights)
    rng = random.Random(seed)
    out = {s: ([], []) for s in SIDES}
    results = []
    for i in range(n):
        ag = {s: SearchAgent(nets, mnets, *params, eps=eps, rng=rng) for s in SIDES}
        g, samples = play_game_search(ag, seed=rng.random(), first=i % 2, record=True)
        if g.winner is None:
            continue
        for pi, p in enumerate(g.P):
            win = 1.0 if g.winner == pi else 0.0
            margin = (p.lore - g.P[1 - pi].lore + 20) / 40
            y = 0.8 * win + 0.2 * min(1.0, max(0.0, margin))
            X = samples[p.side]
            out[p.side][0].extend(X); out[p.side][1].extend([y] * len(X))
        results.append((g.P[g.winner].side, g.P[g.first].side, g.turn, g.win_reason))
    return out, results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=10000)
    ap.add_argument("--gen", type=int, default=200)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--buffer", type=int, default=3000)
    ap.add_argument("--params", default="8,4,3")
    ap.add_argument("--eps", type=float, default=0.03)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--start", default=os.path.join(CK, "model_final.npz"))
    ap.add_argument("--resume", default="")
    ap.add_argument("--ckpts", default="1000,2500,5000,7500,10000")
    args = ap.parse_args()
    params = tuple(int(x) for x in args.params.split(","))
    z = np.load(args.resume or args.start, allow_pickle=True)
    nets = {s: MLP(FEAT[s].dim) for s in SIDES}
    mnets = {s: MLP(MULL_DIM[s], 32, 16) for s in SIDES}
    for s in SIDES:
        nets[s].set(z[s].item()); mnets[s].set(z["mull_" + s].item())
    played = int(z["s_played"]) if args.resume else 0
    base_played = int(z["played"])
    buf = {s: [] for s in SIDES}
    log = open(os.path.join(CK, "train_search_log.jsonl"), "a")
    t0 = time.time()
    rng = random.Random(777 + played)
    ckpts = sorted(int(x) for x in args.ckpts.split(","))

    def save(tag):
        np.savez(os.path.join(CK, f"model_{tag}.npz"), played=base_played, s_played=played,
                 **{s: np.array(nets[s].get(), dtype=object) for s in SIDES},
                 **{"mull_" + s: np.array(mnets[s].get(), dtype=object) for s in SIDES})

    with Pool(args.workers) as pool:
        while played < args.games:
            w = {s: nets[s].get() for s in SIDES}
            mw = {s: mnets[s].get() for s in SIDES}
            per = args.gen // args.workers
            outs = pool.map(worker, [(w, mw, per, rng.random(), args.eps, params) for _ in range(args.workers)])
            wins = {"ES": 0, "RS": 0}; first_w = 0; turns = []; n = 0
            for out, res in outs:
                for s in SIDES:
                    if out[s][0]:
                        buf[s].append((np.asarray(out[s][0], np.float32), np.asarray(out[s][1], np.float32)))
                for (wside, fside, t, why) in res:
                    wins[wside] += 1; first_w += wside == fside; turns.append(t); n += 1
            played += n
            keep = max(1, args.buffer // args.gen)
            losses = {}
            for s in SIDES:
                buf[s] = buf[s][-keep:]
                X = np.concatenate([b[0] for b in buf[s]]); y = np.concatenate([b[1] for b in buf[s]])
                steps = max(50, len(y) // 512)
                ls = [nets[s].train_batch(X[i], y[i], lr=args.lr)
                      for i in (np.random.randint(0, len(y), 512) for _ in range(steps))]
                losses[s] = float(np.mean(ls[-20:]))
            rec = {"s_played": played, "ES_win": wins["ES"] / max(1, n), "first_win": first_w / max(1, n),
                   "turns": float(np.mean(turns)) if turns else 0, "loss": losses, "sec": round(time.time() - t0, 1)}
            log.write(json.dumps(rec) + "\n"); log.flush()
            print(rec, flush=True)
            for c in ckpts:
                if played - n < c <= played:
                    save(f"s{c}")
            save("s_latest")


if __name__ == "__main__":
    main()
