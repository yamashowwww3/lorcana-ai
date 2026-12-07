"""Self-play training: both decks learn at the same time.

Each generation: workers play games with the current nets (small epsilon
exploration) and record the afterstates each side chose. After the game,
every recorded state gets the final result (win 1 / loss 0) as its label.
Nets are trained on a replay buffer of recent games. Checkpoints are kept
so old and new models can be compared against the same opponent.
"""
import argparse
import json
import os
import random
import time
from multiprocessing import Pool

import numpy as np

from agent import MLP, FEAT, SIDES, NetAgent, play_game, MULL_DIM

CK = os.path.join(os.path.dirname(__file__), "checkpoints")


def worker(args):
    weights, mweights, n, seed, eps = args
    nets, mnets = {}, {}
    for s in SIDES:
        m = MLP(FEAT[s].dim)
        m.set(weights[s])
        nets[s] = m
        mm = MLP(MULL_DIM[s], 32, 16)
        mm.set(mweights[s])
        mnets[s] = mm
    rng = random.Random(seed)
    out = {s: ([], []) for s in SIDES}
    mout = {s: ([], []) for s in SIDES}
    results = []
    for i in range(n):
        ag = NetAgent(nets, eps=eps, rng=rng, record=True, mull_nets=mnets, mull_eps=max(0.15, 2 * eps))
        g = play_game({"ES": ag, "RS": ag}, seed=rng.random(), first=i % 2)
        if g.winner is None:
            continue
        for pi, p in enumerate(g.P):
            win = 1.0 if g.winner == pi else 0.0
            margin = (p.lore - g.P[1 - pi].lore + 20) / 40
            y = 0.8 * win + 0.2 * min(1.0, max(0.0, margin))
            X = ag.samples[p.side]
            out[p.side][0].extend(X)
            out[p.side][1].extend([y] * len(X))
            mout[p.side][0].extend(ag.mull_samples[p.side])
            mout[p.side][1].extend([win] * len(ag.mull_samples[p.side]))
        results.append((g.P[g.winner].side, g.P[g.first].side, g.turn, g.win_reason))
    return out, mout, results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=20000)
    ap.add_argument("--gen", type=int, default=400)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--buffer", type=int, default=6000, help="games kept in replay buffer")
    ap.add_argument("--ckpts", default="0,1000,2000,5000,10000,20000,40000,80000")
    ap.add_argument("--resume", default="")
    args = ap.parse_args()
    os.makedirs(CK, exist_ok=True)
    nets = {s: MLP(FEAT[s].dim, seed=i) for i, s in enumerate(SIDES)}
    mnets = {s: MLP(MULL_DIM[s], 32, 16, seed=10 + i) for i, s in enumerate(SIDES)}
    mbuf = {s: [] for s in SIDES}
    played = 0
    if args.resume:
        z = np.load(args.resume, allow_pickle=True)
        for s in SIDES:
            nets[s].set(z[s].item())
            mnets[s].set(z["mull_" + s].item())
        played = int(z["played"])
    ckpts = sorted(int(x) for x in args.ckpts.split(","))
    buf = {s: [] for s in SIDES}   # list of (X, y) chunks per generation
    log = open(os.path.join(CK, "train_log.jsonl"), "a")
    t0 = time.time()
    rng = random.Random(12345)

    def save(tag):
        np.savez(os.path.join(CK, f"model_{tag}.npz"), played=played,
                 **{s: np.array(nets[s].get(), dtype=object) for s in SIDES},
                 **{"mull_" + s: np.array(mnets[s].get(), dtype=object) for s in SIDES})

    if played == 0:
        save(0)
    with Pool(args.workers) as pool:
        while played < args.games:
            eps = max(0.03, 0.15 * (1 - played / max(1, args.games * 0.5)))
            w = {s: nets[s].get() for s in SIDES}
            mw = {s: mnets[s].get() for s in SIDES}
            per = args.gen // args.workers
            jobs = [(w, mw, per, rng.random(), eps) for _ in range(args.workers)]
            outs = pool.map(worker, jobs)
            wins = {"ES": 0, "RS": 0}; first_w = 0; turns = []; n = 0
            for out, mout, res in outs:
                for s in SIDES:
                    if mout[s][0]:
                        mbuf[s].append((np.asarray(mout[s][0], np.float32), np.asarray(mout[s][1], np.float32)))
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
                ls = []
                for _ in range(steps):
                    idx = np.random.randint(0, len(y), 512)
                    ls.append(nets[s].train_batch(X[idx], y[idx], lr=5e-4))
                losses[s] = float(np.mean(ls[-20:]))
                mbuf[s] = mbuf[s][-max(1, 30000 // args.gen):]   # last ~30k games of mulligans
                MX = np.concatenate([b[0] for b in mbuf[s]]); My = np.concatenate([b[1] for b in mbuf[s]])
                for _ in range(30):
                    idx = np.random.randint(0, len(My), 256)
                    mnets[s].train_batch(MX[idx], My[idx], lr=1e-3)
            rec = {"played": played, "eps": round(eps, 3), "ES_win": wins["ES"] / max(1, n),
                   "first_win": first_w / max(1, n), "turns": float(np.mean(turns)) if turns else 0,
                   "loss": losses, "sec": round(time.time() - t0, 1)}
            log.write(json.dumps(rec) + "\n"); log.flush()
            print(rec, flush=True)
            for c in ckpts:
                if played - n < c <= played:
                    save(c)
            save("latest")


if __name__ == "__main__":
    main()
