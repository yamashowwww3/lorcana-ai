"""What the hand model reads (report ch.5): model vs true share of each card in
the hidden hand, relative to a uniform re-deal, on the validation positions.
Writes analysis/hand_reading.json."""
import sys, glob, os, json
sys.path.insert(0, "/home/user/lorcana-ai")
os.chdir("/home/user/lorcana-ai")
import numpy as np
from hand import HandModel, HFEAT, load, split, probs, HERE
from engine import DEFS
files = sorted(glob.glob(os.path.join(HERE, "selfplay/hand/**/*.npz"), recursive=True))
tf, vf = split(files)
hm = HandModel.load("checkpoints/hand_model.npz")
out = {}
for s in ("ES", "RS"):
    X, U, Y = load(vf, s)
    hf = HFEAT[s]
    n = hf.n
    o = 3 * n + 14
    q, _ = probs(hm.nets[s].logits(X), U)
    q0, _ = probs(np.zeros_like(U), U)
    H = Y.sum(1, keepdims=True)
    has = X[:, o] > 0.5
    left = np.round(X[:, o + 2] * 10)
    inked = X[:, o + 4] > 0.5
    played = np.round(X[:, o + 5] * 4)
    cost = np.array([DEFS[k].cost for k in hf.keys])
    res = {}
    for name, m in [("all", has), ("used_all", has & (left == 0)), ("left2", has & (left >= 2)),
                    ("noink", has & ~inked), ("inked", has & inked)]:
        row = {"n": int(m.sum())}
        for lo, hi, lab in [(1, 2, "1-2"), (3, 4, "3-4"), (5, 6, "5-6"), (7, 10, "7+")]:
            c = (cost >= lo) & (cost <= hi)
            # expected hidden copies in band: H*q summed over band; truth: Y summed
            mdl = float((H[m] * q[m][:, c]).sum()); uni = float((H[m] * q0[m][:, c]).sum()); tru = float(Y[m][:, c].sum())
            if uni > 0: row[lab] = {"model": round(mdl / uni, 3), "truth": round(tru / uni, 3), "n_cards": int(c.sum())}
        res[name] = row
    # card-level: model/uniform overall ratio and truth/uniform
    cards = []
    for i, k in enumerate(hf.keys):
        mdl = float((H * q[:, i:i+1]).sum()); uni = float((H * q0[:, i:i+1]).sum()); tru = float(Y[:, i].sum())
        cards.append((k, DEFS[k].cost, round(mdl / uni, 3), round(tru / uni, 3)))
    res["cards"] = sorted(cards, key=lambda x: x[2])
    out[s] = res
print(json.dumps(out, ensure_ascii=False, indent=1))
json.dump(out, open("analysis/hand_reading.json", "w"), ensure_ascii=False, indent=1)
