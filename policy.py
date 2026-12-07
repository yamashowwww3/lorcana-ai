"""Policy net: which of the legal moves would the search play?

The net scores the position AFTER each legal move (the same version-2
features as the value net, seen by the player who moves) and a softmax over
the legal moves gives the move probabilities. It is trained on the moves
the search agent actually played (AlphaZero distils its search into a policy
net the same way), starting from the value net's weights: before training,
the policy is "play the move whose next position the value net likes best".

Training data: play_lib jobs with "policy": True add to their .npz, per side,
  P_X_<side>   the children of every decision with more than one legal move
               (float16, one row per legal move)
  P_off_<side> where each decision's children start (int32, length G+1)
  P_y_<side>   index of the move played among that decision's children

Usage:
  python3 policy.py MODEL_IN.npz MODEL_OUT.npz GLOB [GLOB ...] [--epochs 4]
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import glob
import json
import os
import time
import zlib

import numpy as np

from agent import MLP, SIDES
from model import Model

HERE = os.path.dirname(os.path.abspath(__file__))


class PolicyMLP(MLP):
    """Same shape as the value MLP; the output is a logit, not a probability."""

    def logits(self, X):
        X = np.asarray(X, np.float32)
        h1 = np.maximum(0, X @ self.W1 + self.b1)
        h2 = np.maximum(0, h1 @ self.W2 + self.b2)
        return (h2 @ self.W3 + self.b3)[:, 0]

    def train_groups(self, X, starts, y, lr=3e-4, l2=1e-5):
        """X: children of a batch of decisions, stacked; starts: index of each
        decision's first child in X (ascending); y: chosen child per decision
        (relative to its start). Softmax cross-entropy over each decision."""
        X = np.asarray(X, np.float32)
        a1 = X @ self.W1 + self.b1; h1 = np.maximum(0, a1)
        a2 = h1 @ self.W2 + self.b2; h2 = np.maximum(0, a2)
        z = (h2 @ self.W3 + self.b3)[:, 0]
        p, lse = group_softmax(z, starts)
        G = len(starts)
        tgt = starts + y
        loss = float((lse - z[tgt]).mean())
        dz = p.copy()
        dz[tgt] -= 1.0
        dz = (dz / G)[:, None]
        g = {}
        g["W3"] = h2.T @ dz + l2 * self.W3; g["b3"] = dz.sum(0)
        dh2 = dz @ self.W3.T * (a2 > 0)
        g["W2"] = h1.T @ dh2 + l2 * self.W2; g["b2"] = dh2.sum(0)
        dh1 = dh2 @ self.W2.T * (a1 > 0)
        g["W1"] = X.T @ dh1 + l2 * self.W1; g["b1"] = dh1.sum(0)
        self.t += 1
        b1, b2, eps = 0.9, 0.999, 1e-8
        for k in self.params:
            self.m[k] = b1 * self.m[k] + (1 - b1) * g[k]
            self.v[k] = b2 * self.v[k] + (1 - b2) * g[k] ** 2
            mh = self.m[k] / (1 - b1 ** self.t); vh = self.v[k] / (1 - b2 ** self.t)
            setattr(self, k, getattr(self, k) - lr * mh / (np.sqrt(vh) + eps))
        return loss


def group_softmax(z, starts):
    """Softmax of z within groups that start at `starts` (and run to the
    next start / the end). Returns (p per row, logsumexp per group)."""
    mx = np.maximum.reduceat(z, starts)
    sizes = np.diff(np.append(starts, len(z)))
    e = np.exp(z - np.repeat(mx, sizes))
    s = np.add.reduceat(e, starts)
    p = e / np.repeat(s, sizes)
    return p, mx + np.log(s)


def from_value_net(net):
    p = PolicyMLP(net.W1.shape[0], net.W1.shape[1], net.W2.shape[1])
    p.set(net.get())
    return p


# ------------------------------------------------------------------ data
def load(files, side):
    Xs, offs, ys = [], [], []
    base = 0
    for f in files:
        z = np.load(f)
        if "P_X_" + side not in z.files:
            continue
        X, off, y = z["P_X_" + side], z["P_off_" + side], z["P_y_" + side]
        if len(y) == 0:
            continue
        Xs.append(X)
        offs.append(off[:-1] + base)
        ys.append(y.astype(np.int64))
        base += len(X)
    if not Xs:
        return None
    return np.concatenate(Xs), np.concatenate(offs), np.concatenate(ys)


def evaluate(net, data, bs=4096):
    """Mean cross-entropy and top-1 accuracy over the decisions in data."""
    X, starts, y = data
    ends = np.append(starts[1:], len(X))
    ce, hit, n = 0.0, 0, 0
    for i in range(0, len(starts), bs):
        s0, s1 = starts[i], ends[min(i + bs, len(starts)) - 1]
        z = net.logits(X[s0:s1].astype(np.float32))
        st = starts[i:i + bs] - s0
        p, lse = group_softmax(z, st)
        tgt = st + y[i:i + bs]
        ce += float((lse - z[tgt]).sum())
        mx = np.maximum.reduceat(z, st)
        hit += int((z[tgt] >= mx - 1e-9).sum())
        n += len(st)
    return ce / n, hit / n


def batches(data, rng, groups=256):
    X, starts, y = data
    ends = np.append(starts[1:], len(X))
    order = rng.permutation(len(starts))
    for i in range(0, len(order), groups):
        idx = np.sort(order[i:i + groups])
        rows = np.concatenate([np.arange(starts[j], ends[j]) for j in idx])
        sizes = ends[idx] - starts[idx]
        st = np.concatenate([[0], np.cumsum(sizes)[:-1]])
        yield X[rows], st, y[idx]


def split(files, k=10):
    v = [f for f in files if zlib.crc32(os.path.relpath(f, HERE).encode()) % k == 0]
    t = [f for f in files if zlib.crc32(os.path.relpath(f, HERE).encode()) % k != 0]
    return t, v


def train(model, files, epochs=4, lr=3e-4, l2=1e-5, log=print, seed=0):
    """Adds model.pnets (from the value nets, then trained). Returns a report."""
    tf, vf = split(sorted(files))
    rep = {}
    model.pnets = {}
    for s in SIDES:
        tr, va = load(tf, s), load(vf, s)
        if va is None:              # tiny runs: no validation file
            va = tr
        net = from_value_net(model.nets[s])
        r = {"train_decisions": int(len(tr[2])), "val_decisions": int(len(va[2])),
             "children_per_decision": round(len(tr[0]) / len(tr[2]), 2)}
        ce, acc = evaluate(net, va)
        r["value_greedy"] = {"ce": round(ce, 4), "acc": round(acc, 4)}
        log(f"{s}: {r['train_decisions']} decisions ({r['children_per_decision']} moves each), "
            f"val {r['val_decisions']}; value net as policy: ce {ce:.4f} top-1 {acc:.3f}")
        best = (ce, net.get(), acc)
        rng = np.random.default_rng(seed)
        nb = int(np.ceil(len(tr[2]) / 256))
        step = 0
        for ep in range(epochs):
            t0 = time.time()
            losses = []
            for Xb, st, yb in batches(tr, rng):
                cur = lr * 0.5 * (1 + np.cos(np.pi * step / (epochs * nb)))
                losses.append(net.train_groups(Xb, st, yb, lr=max(cur, lr / 20), l2=l2))
                step += 1
            ce, acc = evaluate(net, va)
            log(f"  epoch {ep + 1}: train {np.mean(losses):.4f} val ce {ce:.4f} top-1 {acc:.3f} ({time.time() - t0:.0f}s)")
            if ce < best[0]:
                best = (ce, net.get(), acc)
        net.set(best[1])
        r["policy"] = {"ce": round(best[0], 4), "acc": round(best[2], 4)}
        rep[s] = r
        model.pnets[s] = net
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model_in")
    ap.add_argument("model_out")
    ap.add_argument("globs", nargs="+")
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--lr", type=float, default=3e-4)
    args = ap.parse_args()
    files = sorted({f for g in args.globs for f in glob.glob(os.path.join(HERE, g))})
    print(len(files), "files")
    m = Model.load(os.path.join(HERE, args.model_in))
    rep = train(m, files, epochs=args.epochs, lr=args.lr)
    m.save(os.path.join(HERE, args.model_out), policy_report=rep)
    os.makedirs(os.path.join(HERE, "analysis"), exist_ok=True)
    json.dump(rep, open(os.path.join(HERE, "analysis", "policy_train.json"), "w"), indent=1)
    print(json.dumps(rep))


if __name__ == "__main__":
    main()
