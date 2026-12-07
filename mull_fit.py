"""Analyse the randomised mulligan data and refit the mulligan model."""
import collections
import json
import math
import os
import random

import numpy as np

from agent import MLP, MULL_DIM, mull_feat, mull_candidates, SIDES
from engine import DEFS, DECK_KEYS

HERE = os.path.dirname(os.path.abspath(__file__))
_p = os.path.join(HERE, "analysis", "mull_rows.json")
if os.path.exists(_p):
    rows = json.load(open(_p))
else:  # the repository keeps the compressed copy
    import gzip
    rows = json.load(gzip.open(_p + ".gz", "rt"))
out = {}

for s in SIDES:
    R = [r for r in rows if r["side"] == s]
    res = {"n": len(R), "base_win": float(np.mean([r["win"] for r in R]))}
    cards = {}
    for k in DECK_KEYS[s]:
        d = {}
        for pos in ("first", "second", "all"):
            kept = [r["win"] for r in R if k in r["hand"] and (pos == "all" or r["first"] == (pos == "first"))
                    and r["hand"].count(k) > r["toss"].count(k)]
            tossed = [r["win"] for r in R if k in r["hand"] and (pos == "all" or r["first"] == (pos == "first"))
                      and r["hand"].count(k) == r["toss"].count(k)]
            if kept and tossed:
                a, b = np.mean(kept), np.mean(tossed)
                se = math.sqrt(a * (1 - a) / len(kept) + b * (1 - b) / len(tossed))
                d[pos] = {"keep_win": a, "toss_win": b, "effect": a - b, "se": se, "n": len(kept) + len(tossed)}
        cards[k] = {"jp": DEFS[k].jp, **d}
    res["cards"] = cards
    # final hand properties
    by_inkable = collections.defaultdict(list)
    by_toss = collections.defaultdict(list)
    for r in R:
        kept = list(r["hand"])
        for t in r["toss"]:
            kept.remove(t)
        by_inkable[sum(1 for k in kept if DEFS[k].inkable)].append(r["win"])
        by_toss[len(r["toss"])].append(r["win"])
    res["kept_inkable_win"] = {i: (len(v), float(np.mean(v))) for i, v in sorted(by_inkable.items())}
    res["toss_count_win"] = {i: (len(v), float(np.mean(v))) for i, v in sorted(by_toss.items())}

    # fit mulligan model
    X = np.array([mull_feat(s, r["hand"], r["toss"], r["first"]) for r in R], np.float32)
    y = np.array([float(r["win"]) for r in R], np.float32)
    idx = np.random.default_rng(0).permutation(len(y))
    va, tr = idx[:len(y) // 5], idx[len(y) // 5:]
    m = MLP(MULL_DIM[s], 32, 16, seed=3)
    base = y[tr].mean()
    ll0 = float(-(y[va] * np.log(base) + (1 - y[va]) * np.log(1 - base)).mean())
    best, best_w = 9, None
    for ep in range(60):
        perm = np.random.permutation(tr)
        for i in range(0, len(perm), 256):
            b = perm[i:i + 256]
            m.train_batch(X[b], y[b], lr=1e-3, l2=1e-4)
        p = np.clip(m.predict(X[va]), 1e-6, 1 - 1e-6)
        ll = float(-(y[va] * np.log(p) + (1 - y[va]) * np.log(1 - p)).mean())
        if ll < best:
            best, best_w = ll, m.get()
    m.set(best_w)
    res["model_val_logloss"] = best
    res["const_val_logloss"] = ll0
    out[s] = (res, m)

# save new checkpoint = play nets of 100000 + refitted mulligan nets
z = np.load(os.path.join(HERE, "checkpoints", "model_100000.npz"), allow_pickle=True)
save = {k: z[k] for k in z.files}
for s in SIDES:
    save["mull_" + s] = np.array(out[s][1].get(), dtype=object)
np.savez(os.path.join(HERE, "checkpoints", "model_final.npz"), **save)

# what the refitted policy does on random opening hands
from engine import DECKS
rng = random.Random(1)
for s in SIDES:
    res, m = out[s]
    pol = {}
    for first in (True, False):
        cnt = collections.Counter(); tossed = collections.Counter(); seen = collections.Counter()
        for _ in range(1500):
            d = list(DECKS[s]); rng.shuffle(d); hand = d[:7]
            c = mull_candidates(hand)
            q = m.predict([mull_feat(s, hand, x, first) for x in c])
            ch = c[int(np.argmax(q))]
            cnt[len(ch)] += 1
            for k in hand:
                seen[k] += 1
            for k in ch:
                tossed[k] += 1
        pol["first" if first else "second"] = {
            "toss_count": dict(sorted(cnt.items())),
            "toss_rate": {k: tossed[k] / max(1, seen[k]) for k in DECK_KEYS[s]},
        }
    res["policy"] = pol
    out[s] = res
json.dump(out, open(os.path.join(HERE, "analysis", "mulligan_study.json"), "w"), ensure_ascii=False, indent=1)
for s in SIDES:
    r = out[s]
    print("=====", s, "n", r["n"], "base", round(r["base_win"], 3), "val ll", round(r["model_val_logloss"], 4), "const", round(r["const_val_logloss"], 4))
    print(" toss count win", {k: (v[0], round(v[1], 3)) for k, v in r["toss_count_win"].items()})
    print(" kept inkable win", {k: (v[0], round(v[1], 3)) for k, v in r["kept_inkable_win"].items()})
    for pos in ("first", "second"):
        print(" policy", pos, r["policy"][pos]["toss_count"])
    for k, c in r["cards"].items():
        f = c.get("first", {}); sc = c.get("second", {})
        print(f"  {c['jp'][:14]:14s} 先 {f.get('effect',0):+.3f}±{f.get('se',0):.3f}  後 {sc.get('effect',0):+.3f}±{sc.get('se',0):.3f}  "
              f"policy toss 先{r['policy']['first']['toss_rate'][k]:.2f} 後{r['policy']['second']['toss_rate'][k]:.2f}")
