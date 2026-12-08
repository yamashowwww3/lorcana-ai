"""Mulligan by paired experiment: which cards to put back, measured directly.

For an opening hand, several put-back choices are each played out R times
by the same AI. Rollout r of every choice uses the same random generator
seed (the opponent's hand, its mulligan and the AI's own randomness start
the same), so the choices are compared under the same luck as far as the
game allows. The choices tried are the AI's current favourites (its
mulligan net's top ones), keeping all seven, and one random choice.

Every rollout gives a row (side, hand, put back, first?, win), the same
form as the mulligan net's training data. Fitting the mulligan net on
these rows learns from a fair experiment with today's AI (the current
mulligan net comes from a 1-ply AI and a per-card randomisation).

  python3 mull_pair.py collect MODEL.npz OUTDIR --samples 2000 [--rollouts 8] [--cands 6]
  python3 mull_pair.py fit MODEL.npz OUTDIR OUT.npz     (model with new mulligan nets)
Collect is restartable (one file per job of 20 hands).
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import glob
import json
import os
import random
import time
import zlib
from multiprocessing import Pool

import numpy as np

from agent import MLP, MULL_DIM, SIDES, mull_candidates, mull_feat
from engine import Game
from play_lib import HERE, get_model, make_agent

PER_JOB = 20


def choices(model, side, hand, first, rng, k):
    cands = mull_candidates(hand)
    q = model.mnets[side].predict([mull_feat(side, hand, c, first) for c in cands])
    order = [int(i) for i in np.argsort(-q)]
    pick = []
    for i in order[: max(1, k - 2)]:
        pick.append(cands[i])
    if [] not in pick:
        pick.append([])
    rest = [c for c in cands if c not in pick]
    while len(pick) < k and rest:
        pick.append(rest.pop(rng.randrange(len(rest))))
    return pick


def rollout(g0, pi, put, seed, spec):
    g = g0.clone()
    g.sim = False
    g.rng = random.Random(seed)
    arng = random.Random(seed + 7)
    agents = {s: make_agent(spec, arng) for s in SIDES}
    for _ in range(2):
        d = g.decider()
        if d == pi:
            g.do_mulligan(list(put))
        else:
            g.do_mulligan(agents[g.P[d].side].mulligan(g))
    n = 0
    while g.winner is None and n < 4000:
        a = agents[g.P[g.decider()].side].act(g)
        g.step(a)
        n += 1
    return None if g.winner is None else float(g.winner == pi)


def run_job(job):
    out = job["out"]
    if os.path.exists(out):
        return json.load(open(out))["n"]
    spec = {"path": job["model"]}
    model = get_model(job["model"])
    rng = random.Random(job["seed"])
    rows = []
    for i in range(PER_JOB):
        base = job["seed"] * 1000 + i
        side = SIDES[(job["seed"] + i) % 2]
        first = rng.randrange(2)
        g0 = Game(seed=base, first=first)
        pi = 0 if g0.P[0].side == side else 1
        hand = list(g0.P[pi].hand)
        is_first = first == pi
        for put in choices(model, side, hand, is_first, rng, job["cands"]):
            for r in range(job["rollouts"]):
                w = rollout(g0, pi, put, base * 100 + r, spec)
                if w is not None:
                    rows.append([side, hand, put, is_first, w, i, r])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"n": len(rows), "rows": rows}, open(out + ".tmp", "w"))
    os.replace(out + ".tmp", out)
    return len(rows)


def collect(args):
    jobs = []
    for j in range(args.samples // PER_JOB):
        jobs.append({"seed": 40000 + j, "model": args.model, "rollouts": args.rollouts, "cands": args.cands,
                     "out": os.path.join(HERE, args.outdir, f"job{j:04d}.json")})
    t = time.time()
    with Pool(4) as pool:
        for k, n in enumerate(pool.imap_unordered(run_job, jobs)):
            if (k + 1) % 10 == 0:
                print(f"{k + 1}/{len(jobs)} jobs ({time.time() - t:.0f}s)", flush=True)


def load(outdir):
    rows = []
    for f in sorted(glob.glob(os.path.join(HERE, outdir, "job*.json"))):
        rows += [r + [os.path.basename(f)] for r in json.load(open(f))["rows"]]
    return rows


def fit(args):
    from model import Model
    rows = load(args.outdir)
    m = Model.load(os.path.join(HERE, args.model))
    report = {"rows": len(rows)}
    for side in SIDES:
        R = [r for r in rows if r[0] == side]
        # validation: whole hands (by job file and hand index), never split
        val = [zlib.crc32(f"{r[7]}:{r[5]}".encode()) % 8 == 0 for r in R]
        X = np.array([mull_feat(side, r[1], r[2], r[3]) for r in R], np.float32)
        y = np.array([r[4] for r in R], np.float32)
        v = np.array(val)
        Xt, yt, Xv, yv = X[~v], y[~v], X[v], y[v]

        def ll(net, X, y):
            p = np.clip(net.predict(X), 1e-6, 1 - 1e-6)
            return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())
        old = ll(m.mnets[side], Xv, yv)
        best = None
        for seed in range(3):
            net = MLP(MULL_DIM[side], 32, 16, seed=seed)
            rng = np.random.default_rng(seed)
            for ep in range(40):
                perm = rng.permutation(len(yt))
                for k in range(0, len(yt), 256):
                    idx = perm[k:k + 256]
                    net.train_batch(Xt[idx], yt[idx], lr=1e-3, l2=1e-4)
                cur = ll(net, Xv, yv)
                if best is None or cur < best[0]:
                    best = (cur, net.get())
        net = MLP(MULL_DIM[side], 32, 16)
        net.set(best[1])
        m.mnets[side] = net
        report[side] = {"rows": int(len(y)), "val_rows": int(v.sum()), "val_logloss_old": old,
                        "val_logloss_new": best[0], "win_rate": float(y.mean())}
        print(side, report[side], flush=True)
    m.save(os.path.join(HERE, args.out), mull_source=args.outdir)
    json.dump(report, open(os.path.join(HERE, "analysis", "mull_pair_fit.json"), "w"), indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["collect", "fit"])
    ap.add_argument("model")
    ap.add_argument("outdir")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--samples", type=int, default=2000)
    ap.add_argument("--rollouts", type=int, default=8)
    ap.add_argument("--cands", type=int, default=6)
    args = ap.parse_args()
    collect(args) if args.cmd == "collect" else fit(args)


if __name__ == "__main__":
    main()
