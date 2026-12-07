"""Refit the mulligan model from search-agent games.

Reads the mulligans recorded by play_lib (selfplay/**/<job>.json). In the
improvement loop a quarter of the mulligans are random (exploration); only
those are used for the per-card "keep vs put back" table, which then is a
fair comparison. The model (Q(kept cards, number put back, first) -> P(win))
is fitted on every recorded mulligan.

Usage: python3 mull_fit2.py MODEL_IN.npz MODEL_OUT.npz "selfplay/loop/g*/*.json" [--random-only]

Fitting on every row lost badly (0.450 against the same value nets with
the old mulligan net): the agent's own mulligans are confounded with the
hand it was dealt (bad hands get more cards put back). --random-only fits
on the random mulligans alone, which are a fair experiment.
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import glob
import json
import math
import os
import sys

import numpy as np

from agent import MLP, MULL_DIM, SIDES, mull_feat
from engine import DEFS, DECK_KEYS
from model import Model

HERE = os.path.dirname(os.path.abspath(__file__))


def load_rows(pattern):
    rows = []
    for f in sorted(glob.glob(os.path.join(HERE, pattern))):
        for m in json.load(open(f)).get("mulls", []):
            if len(m) >= 6:
                side, hand, put, first, win, rnd = m[:6]
            else:
                side, hand, put, first, win = m[:5]
                rnd = False
            rows.append({"side": side, "hand": hand, "toss": put, "first": bool(first), "win": float(win), "rnd": bool(rnd)})
    return rows


def card_table(R, s):
    out = {}
    for k in DECK_KEYS[s]:
        d = {}
        for pos in ("first", "second"):
            sel = [r for r in R if k in r["hand"] and r["first"] == (pos == "first")]
            kept = [r["win"] for r in sel if r["hand"].count(k) > r["toss"].count(k)]
            tossed = [r["win"] for r in sel if r["hand"].count(k) == r["toss"].count(k)]
            if len(kept) >= 20 and len(tossed) >= 20:
                a, b = np.mean(kept), np.mean(tossed)
                se = math.sqrt(a * (1 - a) / len(kept) + b * (1 - b) / len(tossed))
                d[pos] = {"effect": round(float(a - b), 3), "se": round(se, 3), "n": len(kept) + len(tossed)}
        out[DEFS[k].jp] = d
    return out


def fit(R, s, seed=3):
    X = np.array([mull_feat(s, r["hand"], r["toss"], r["first"]) for r in R], np.float32)
    y = np.array([r["win"] for r in R], np.float32)
    idx = np.random.default_rng(0).permutation(len(y))
    va, tr = idx[:len(y) // 5], idx[len(y) // 5:]
    m = MLP(MULL_DIM[s], 32, 16, seed=seed)
    best, best_w = 9.0, m.get()
    for ep in range(60):
        perm = np.random.default_rng(ep).permutation(tr)
        for i in range(0, len(perm), 256):
            b = perm[i:i + 256]
            m.train_batch(X[b], y[b], lr=1e-3, l2=1e-4)
        p = np.clip(m.predict(X[va]), 1e-6, 1 - 1e-6)
        ll = float(-(y[va] * np.log(p) + (1 - y[va]) * np.log(1 - p)).mean())
        if ll < best:
            best, best_w = ll, m.get()
    m.set(best_w)
    base = float(y[tr].mean())
    ll0 = float(-(y[va] * np.log(base) + (1 - y[va]) * np.log(1 - base)).mean())
    return m, best, ll0


def main():
    src, dst, pattern = sys.argv[1], sys.argv[2], sys.argv[3]
    random_only = "--random-only" in sys.argv[4:]
    rows = load_rows(pattern)
    model = Model.load(os.path.join(HERE, src))
    report = {}
    for s in SIDES:
        R = [r for r in rows if r["side"] == s]
        Rr = [r for r in R if r["rnd"]]
        m, ll, ll0 = fit(Rr if random_only else R, s)
        model.mnets[s] = m
        report[s] = {"n": len(R), "n_random": len(Rr), "fitted_on": "random" if random_only else "all",
                     "val_logloss": ll, "const_logloss": ll0,
                     "cards_random_only": card_table(Rr, s)}
        print(s, len(R), "rows,", len(Rr), "random; val", round(ll, 4), "vs const", round(ll0, 4))
    model.save(os.path.join(HERE, dst), mull_refit=pattern, mull_random_only=random_only)
    name = "mull_search_random.json" if random_only else "mull_search.json"
    json.dump(report, open(os.path.join(HERE, "analysis", name), "w"), ensure_ascii=False, indent=1)
    print("saved", dst)


if __name__ == "__main__":
    main()
