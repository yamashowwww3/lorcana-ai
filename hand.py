"""Hand reading: what is the opponent probably holding?

The search re-deals the opponent's hidden hand before reading their reply.
Until now every unseen card was equally likely. This module estimates, from
public information only, how likely each card of the opponent's deck list
is to be among their hidden hand cards, and the search re-deals with those
weights.

Public information (seen by the observer pi):
 * unseen copies of each card of the opponent's deck list: the list minus
   the board, cards under shifted characters, the discard, the inkwell
   (a card is shown before it is inked) and the cards known to be in hand;
 * cards known to be in hand: returned there from play or the discard,
   revealed by a search, or the whole hand revealed (Ursula - Deceiver);
   these are kept as they are when re-dealing;
 * how many cards the opponent put back at the mulligan;
 * their last turns: ink, ink left unused, hand size, inked or not, cards
   played; and which cards they chose to ink;
 * the position as the observer sees it (version-2 features).

Model: an MLP gives one logit w_k per card of the opponent's deck list. A
hidden hand card is card k with probability q_k ~ unseen_k * exp(w_k); with
w = 0 this is the old uniform re-deal. It is trained on self-play, where the
true hand is known (loss: cross-entropy per hidden hand card).

Training data: play_lib jobs with "hand": True add to their .npz, per
observer side, H_X_<side> (features), H_u_<side> (unseen copies per card)
and H_y_<side> (true copies of each card among the hidden hand cards).

Usage:
  python3 hand.py OUT.npz GLOB [GLOB ...] [--epochs 12]
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import glob
import json
import os
import time
import zlib
from collections import Counter

import numpy as np

from engine import DECKS, DECK_KEYS
from features2 import FEAT2

SIDES = ("ES", "RS")
HERE = os.path.dirname(os.path.abspath(__file__))
N_HIST = 3


def opp(side):
    return "RS" if side == "ES" else "ES"


def unseen_public(g, pi):
    """Copies of each card of the opponent's deck list that pi cannot place:
    deck list - board - under - discard - inkwell - known in hand."""
    op = g.P[1 - pi]
    seen = Counter(op.discard)
    seen.update(op.inked)
    seen.update(op.known)
    for z in (op.chars, op.items, op.locs):
        for c in z:
            seen[c.key] += 1
            seen.update(c.under)
    tot = Counter(DECKS[op.side])
    return {k: tot[k] - seen[k] for k in DECK_KEYS[op.side]}


class HandFeat:
    """Features for observer side `side` (predicting the other side's hand)."""

    def __init__(self, side):
        self.side = side
        self.keys = DECK_KEYS[opp(side)]
        self.ki = {k: i for i, k in enumerate(self.keys)}
        self.n = len(self.keys)
        self.n_scalar = 14 + 6 * N_HIST
        self.dim = 3 * self.n + self.n_scalar + FEAT2[side].dim

    def unseen(self, g, pi):
        u = unseen_public(g, pi)
        return np.array([u[k] for k in self.keys], np.float32)

    def __call__(self, g, pi, u=None):
        me, op = g.P[pi], g.P[1 - pi]
        if u is None:
            u = self.unseen(g, pi)
        n = self.n
        f = np.zeros(self.dim, np.float32)
        f[:n] = u / 4
        for k in op.inked:
            f[n + self.ki[k]] += 0.25
        for k in op.known:
            f[2 * n + self.ki[k]] += 0.25
        o = 3 * n
        hidden = len(op.hand) - len(op.known)
        s = [hidden / 8, len(op.hand) / 8, len(op.deck) / 60, u.sum() / 60, op.turns_taken / 15, g.turn / 30,
             float(g.first == 1 - pi), op.mull_n / 7, float(op.mull_n == 0), op.ink / 10, op.ink_ready / 10,
             op.lore / 20, me.lore / 20, float(g.active == pi)]
        f[o:o + 14] = s
        o += 14
        for j, h in enumerate(op.hist[-N_HIST:][::-1]):     # most recent first
            ink, left, hs, inked, played = h
            f[o + 6 * j: o + 6 * j + 6] = [1.0, ink / 10, left / 10, hs / 8, float(inked > 0), played / 4]
        o += 6 * N_HIST
        f[o:] = FEAT2[self.side](g, pi)
        return f

    def target(self, g, pi):
        """True copies of each card among the opponent's hidden hand cards."""
        op = g.P[1 - pi]
        h = Counter(op.hand)
        h.subtract(op.known)
        return np.array([max(0, h[k]) for k in self.keys], np.float32)


HFEAT = {s: HandFeat(s) for s in SIDES}


class HandNet:
    """MLP: features -> one logit per card of the opponent's deck list."""

    def __init__(self, n_in, n_out, h1=128, h2=64, seed=0):
        r = np.random.default_rng(seed)
        self.W1 = r.normal(0, np.sqrt(2 / n_in), (n_in, h1)).astype(np.float32)
        self.b1 = np.zeros(h1, np.float32)
        self.W2 = r.normal(0, np.sqrt(2 / h1), (h1, h2)).astype(np.float32)
        self.b2 = np.zeros(h2, np.float32)
        self.W3 = np.zeros((h2, n_out), np.float32)      # starts as the uniform re-deal
        self.b3 = np.zeros(n_out, np.float32)
        self.params = ["W1", "b1", "W2", "b2", "W3", "b3"]
        self.m = {p: np.zeros_like(getattr(self, p)) for p in self.params}
        self.v = {p: np.zeros_like(getattr(self, p)) for p in self.params}
        self.t = 0

    def get(self):
        return {p: getattr(self, p).copy() for p in self.params}

    def set(self, w):
        for p in self.params:
            setattr(self, p, np.asarray(w[p], np.float32))

    def logits(self, X):
        X = np.asarray(X, np.float32)
        h1 = np.maximum(0, X @ self.W1 + self.b1)
        h2 = np.maximum(0, h1 @ self.W2 + self.b2)
        return h2 @ self.W3 + self.b3

    def train_batch(self, X, U, Y, lr=1e-3, l2=1e-5):
        X = np.asarray(X, np.float32)
        a1 = X @ self.W1 + self.b1; h1 = np.maximum(0, a1)
        a2 = h1 @ self.W2 + self.b2; h2 = np.maximum(0, a2)
        w = h2 @ self.W3 + self.b3
        q, logq = probs(w, U)
        H = Y.sum(1, keepdims=True)
        tot = max(1.0, float(H.sum()))
        loss = float(-(Y * logq).sum() / tot)
        dw = (H * q - Y) / tot
        g = {}
        g["W3"] = h2.T @ dw + l2 * self.W3; g["b3"] = dw.sum(0)
        dh2 = dw @ self.W3.T * (a2 > 0)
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


def probs(w, U):
    """q_k ~ U_k exp(w_k) (zero where no copy is unseen); returns (q, log q)."""
    z = np.where(U > 0, w + np.log(np.maximum(U, 1e-9)), -1e9)
    z = z - z.max(1, keepdims=True)
    lse = np.log(np.exp(z).sum(1, keepdims=True))
    logq = z - lse
    return np.exp(logq), np.where(U > 0, logq, 0.0)


class HandModel:
    def __init__(self, nets):
        self.nets = nets        # observer side -> HandNet

    def weights(self, g, pi):
        """{card: exp(w)} for the opponent's deck list, as pi reads their hand."""
        side = g.P[pi].side
        hf = HFEAT[side]
        w = self.nets[side].logits(hf(g, pi)[None])[0]
        w = np.exp(np.clip(w - w.max(), -20, 0))
        return dict(zip(hf.keys, w.tolist()))

    def save(self, path, **meta):
        np.savez(path, meta=np.array(meta, dtype=object),
                 **{s: np.array(self.nets[s].get(), dtype=object) for s in SIDES})

    @staticmethod
    def load(path):
        z = np.load(path, allow_pickle=True)
        nets = {}
        for s in SIDES:
            w = z[s].item()
            n = HandNet(w["W1"].shape[0], w["W3"].shape[1], w["W1"].shape[1], w["W2"].shape[1])
            n.set(w)
            nets[s] = n
        return HandModel(nets)


# ------------------------------------------------------------------ data
def record(g, pi):
    """(features, unseen, target) for pi reading the opponent's hand now."""
    hf = HFEAT[g.P[pi].side]
    u = hf.unseen(g, pi)
    return hf(g, pi, u), u, hf.target(g, pi)


def load(files, side):
    Xs, Us, Ys = [], [], []
    for f in files:
        z = np.load(f)
        if "H_X_" + side not in z.files or len(z["H_X_" + side]) == 0:
            continue
        Xs.append(z["H_X_" + side]); Us.append(z["H_u_" + side]); Ys.append(z["H_y_" + side])
    if not Xs:
        return None
    return (np.concatenate(Xs).astype(np.float32), np.concatenate(Us).astype(np.float32),
            np.concatenate(Ys).astype(np.float32))


def evaluate(net, data, bs=4096):
    """Cross-entropy per hidden hand card (nats), for the net and for the
    uniform re-deal, and the mean probability given to the true cards."""
    X, U, Y = data
    ce = ce0 = 0.0
    for i in range(0, len(X), bs):
        u, y = U[i:i + bs], Y[i:i + bs]
        _, lq = probs(net.logits(X[i:i + bs]), u)
        _, lq0 = probs(np.zeros_like(u), u)
        ce -= float((y * lq).sum()); ce0 -= float((y * lq0).sum())
    n = float(Y.sum())
    return ce / n, ce0 / n


def split(files, k=10):
    v = [f for f in files if zlib.crc32(os.path.relpath(f, HERE).encode()) % k == 0]
    t = [f for f in files if zlib.crc32(os.path.relpath(f, HERE).encode()) % k != 0]
    return t, v


def train(files, epochs=12, lr=1e-3, l2=1e-5, log=print, seed=0, bs=256):
    tf, vf = split(sorted(files))
    rep, nets = {}, {}
    for s in SIDES:
        tr, va = load(tf, s), load(vf, s)
        if va is None:
            va = tr
        net = HandNet(HFEAT[s].dim, HFEAT[s].n, seed=seed)
        ce, ce0 = evaluate(net, va)
        r = {"train_positions": int(len(tr[0])), "val_positions": int(len(va[0])),
             "hidden_cards_per_position": round(float(tr[2].sum() / len(tr[2])), 2),
             "uniform_ce": round(ce0, 4)}
        log(f"{s} reads {opp(s)}: {r['train_positions']} positions, val {r['val_positions']}; "
            f"uniform re-deal ce {ce0:.4f}")
        best = (ce, net.get(), 0)
        rng = np.random.default_rng(seed)
        nb = int(np.ceil(len(tr[0]) / bs))
        step = 0
        for ep in range(epochs):
            t0 = time.time()
            order = rng.permutation(len(tr[0]))
            losses = []
            for i in range(0, len(order), bs):
                idx = order[i:i + bs]
                cur = lr * 0.5 * (1 + np.cos(np.pi * step / (epochs * nb)))
                losses.append(net.train_batch(tr[0][idx], tr[1][idx], tr[2][idx], lr=max(cur, lr / 20), l2=l2))
                step += 1
            ce, _ = evaluate(net, va)
            log(f"  epoch {ep + 1}: train {np.mean(losses):.4f} val ce {ce:.4f} ({time.time() - t0:.0f}s)")
            if ce < best[0]:
                best = (ce, net.get(), ep + 1)
        net.set(best[1])
        r["model_ce"] = round(best[0], 4)
        r["best_epoch"] = best[2]
        # what the gain means: probability given to the true card, per hidden card
        r["true_card_prob_uniform"] = round(float(np.exp(-ce0)), 4)
        r["true_card_prob_model"] = round(float(np.exp(-best[0])), 4)
        rep[s] = r
        nets[s] = net
    return HandModel(nets), rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("globs", nargs="+")
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--lr", type=float, default=1e-3)
    args = ap.parse_args()
    files = sorted({f for g in args.globs for f in glob.glob(os.path.join(HERE, g))})
    print(len(files), "files", flush=True)
    hm, rep = train(files, epochs=args.epochs, lr=args.lr, log=lambda m: print(m, flush=True))
    hm.save(os.path.join(HERE, args.out), report=rep)
    os.makedirs(os.path.join(HERE, "analysis"), exist_ok=True)
    json.dump(rep, open(os.path.join(HERE, "analysis", "hand_train.json"), "w"), indent=1)
    print(json.dumps(rep))


if __name__ == "__main__":
    main()
