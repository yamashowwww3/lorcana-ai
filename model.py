"""A model = value nets for both sides + mulligan nets + which features they read.

Checkpoints saved by train.py / train_search.py use features version 1
(agent.Featurizer, 128-64 nets). Checkpoints saved here carry "fv" (feature
version) and the hidden sizes, so both kinds load through Model.load().
"""
import numpy as np

from agent import FEAT, MLP, MULL_DIM, SIDES
from features2 import FEAT2

FEATS = {1: FEAT, 2: FEAT2}


class Model:
    def __init__(self, fv, nets, mnets, meta=None):
        self.fv = fv
        self.feat = FEATS[fv]
        self.nets = nets          # side -> MLP (value)
        self.mnets = mnets        # side -> MLP (mulligan)
        self.meta = meta or {}
        self.n_evals = 0
        self.pnets = None         # side -> PolicyMLP (policy.py), if trained

    # ------------------------------------------------------------ values
    def values(self, side, pi, states):
        """P(win) for player pi (playing `side`) in each state."""
        out = np.zeros(len(states))
        idx, X = [], []
        fz = self.feat[side]
        for i, c in enumerate(states):
            if c.winner is not None:
                out[i] = 1.0 if c.winner == pi else 0.0
            else:
                idx.append(i)
                X.append(fz(c, pi))
        if X:
            out[idx] = self.nets[side].predict(X)
            self.n_evals += len(X)
        return out

    def values_logits(self, side, pi, states):
        """Value and policy logit of each state (the position after a move by
        pi), features computed once. Finished games get a logit of +-30."""
        v = np.zeros(len(states))
        z = np.zeros(len(states))
        idx, X = [], []
        fz = self.feat[side]
        for i, c in enumerate(states):
            if c.winner is not None:
                v[i] = 1.0 if c.winner == pi else 0.0
                z[i] = 30.0 if c.winner == pi else -30.0
            else:
                idx.append(i)
                X.append(fz(c, pi))
        if X:
            X = np.asarray(X, np.float32)
            v[idx] = self.nets[side].predict(X)
            z[idx] = self.pnets[side].logits(X)
            self.n_evals += len(X)
        return v, z

    # ------------------------------------------------------------ io
    @staticmethod
    def new(fv=2, h1=256, h2=128, seed=0):
        nets = {s: MLP(FEATS[fv][s].dim, h1, h2, seed=seed + i) for i, s in enumerate(SIDES)}
        mnets = {s: MLP(MULL_DIM[s], 32, 16, seed=seed + 10 + i) for i, s in enumerate(SIDES)}
        return Model(fv, nets, mnets, {"h": [h1, h2]})

    @staticmethod
    def load(path):
        z = np.load(path, allow_pickle=True)
        fv = int(z["fv"]) if "fv" in z.files else 1
        nets, mnets = {}, {}
        for s in SIDES:
            w = z[s].item()
            h1, h2 = w["W1"].shape[1], w["W2"].shape[1]
            m = MLP(FEATS[fv][s].dim, h1, h2)
            m.set(w)
            nets[s] = m
            mm = MLP(MULL_DIM[s], 32, 16)
            mm.set(z["mull_" + s].item())
            mnets[s] = mm
        meta = {}
        if "meta" in z.files:
            meta = z["meta"].item()
        meta.setdefault("path", path)
        m = Model(fv, nets, mnets, meta)
        if "pol_ES" in z.files:
            from policy import PolicyMLP
            m.pnets = {}
            for s in SIDES:
                w = z["pol_" + s].item()
                p = PolicyMLP(FEATS[fv][s].dim, w["W1"].shape[1], w["W2"].shape[1])
                p.set(w)
                m.pnets[s] = p
        return m

    def save(self, path, **meta):
        m = dict(self.meta)
        m.update(meta)
        m.pop("path", None)
        np.savez(path, fv=self.fv, meta=np.array(m, dtype=object),
                 played=m.get("played", 0), s_played=m.get("s_played", 0),
                 **{s: np.array(self.nets[s].get(), dtype=object) for s in SIDES},
                 **{"mull_" + s: np.array(self.mnets[s].get(), dtype=object) for s in SIDES},
                 **({"pol_" + s: np.array(self.pnets[s].get(), dtype=object) for s in SIDES} if self.pnets else {}))

    def copy(self):
        nets = {}
        for s in SIDES:
            w = self.nets[s].get()
            m = MLP(self.feat[s].dim, w["W1"].shape[1], w["W2"].shape[1])
            m.set(w)
            nets[s] = m
        mnets = {}
        for s in SIDES:
            mm = MLP(MULL_DIM[s], 32, 16)
            mm.set(self.mnets[s].get())
            mnets[s] = mm
        m = Model(self.fv, nets, mnets, dict(self.meta))
        if self.pnets:
            from policy import PolicyMLP
            m.pnets = {}
            for s in SIDES:
                w = self.pnets[s].get()
                p = PolicyMLP(self.feat[s].dim, w["W1"].shape[1], w["W2"].shape[1])
                p.set(w)
                m.pnets[s] = p
        return m
