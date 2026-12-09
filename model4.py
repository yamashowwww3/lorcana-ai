"""Models for the four-deck AI (engine4, features4).

Model4: ONE value net for every deck and matchup (features4 describe cards
by what they are and do), and one mulligan net. It has the interface the
search (search2.SearchAgent2) uses: values(side, pi, states).

HeuristicModel4: a hand-written judgement of a position (lore, lore per
turn, cards, ink, board), to play the first games before any net exists.
"""
import math

import numpy as np

from agent import MLP
from features4 import FEAT4, MULL4_DIM, mull_feat4


def featurizer(dim):
    """features4 or features4b, by the net's input size."""
    if dim == FEAT4.dim:
        return FEAT4
    from features4b import FEAT4B
    if dim == FEAT4B.dim:
        return FEAT4B
    raise ValueError(f"no featurizer with {dim} inputs")


class Model4:
    fv = 4

    def __init__(self, net, mnet, meta=None):
        self.net = net
        self.feat = featurizer(net.W1.shape[0])
        self.mnet = mnet
        self.meta = meta or {}
        self.n_evals = 0
        self.pnets = None

    def values(self, side, pi, states):
        """P(win) for player pi in each state (side is not needed: the
        features carry the deck lists)."""
        out = np.zeros(len(states))
        idx, X = [], []
        for i, c in enumerate(states):
            if c.winner is not None:
                out[i] = 1.0 if c.winner == pi else 0.0
            else:
                idx.append(i)
                X.append(self.feat(c, pi))
        if X:
            out[idx] = self.net.predict(np.asarray(X))
            self.n_evals += len(X)
        return out

    def mull_values(self, my_side, opp_side, hand, cands, first):
        return self.mnet.predict(np.asarray([mull_feat4(my_side, opp_side, hand, c, first) for c in cands]))

    # ------------------------------------------------------------ io
    @staticmethod
    def new(h1=256, h2=128, seed=0, feat=None):
        f = feat or FEAT4
        return Model4(MLP(f.dim, h1, h2, seed=seed), MLP(MULL4_DIM, 64, 32, seed=seed + 1),
                      {"h": [h1, h2], "feat": str(f.version)})

    def widen(self, feat):
        """The same model with the inputs of `feat` (features4 first, then new
        inputs): the new inputs' weights start at zero, so the values do not
        change until it is trained."""
        w = self.net.get()
        W1 = w["W1"]
        extra = feat.dim - W1.shape[0]
        assert extra >= 0
        w = dict(w)
        w["W1"] = np.vstack([W1, np.zeros((extra, W1.shape[1]), W1.dtype)])
        net = MLP(feat.dim, W1.shape[1], w["W2"].shape[1])
        net.set(w)
        m = Model4(net, self.mnet, dict(self.meta))
        m.meta["feat"] = str(feat.version)
        return m

    @staticmethod
    def load(path):
        z = np.load(path, allow_pickle=True)
        w = z["net"].item()
        net = MLP(w["W1"].shape[0], w["W1"].shape[1], w["W2"].shape[1])
        net.set(w)
        mw = z["mull"].item()
        mnet = MLP(MULL4_DIM, mw["W1"].shape[1], mw["W2"].shape[1])
        mnet.set(mw)
        meta = z["meta"].item() if "meta" in z.files else {}
        meta["path"] = path
        return Model4(net, mnet, meta)

    def save(self, path, **meta):
        m = dict(self.meta)
        m.update(meta)
        m.pop("path", None)
        np.savez(path, fv=4, meta=np.array(m, dtype=object),
                 net=np.array(self.net.get(), dtype=object), mull=np.array(self.mnet.get(), dtype=object))

    def copy(self):
        w = self.net.get()
        net = MLP(w["W1"].shape[0], w["W1"].shape[1], w["W2"].shape[1])
        net.set(w)
        mw = self.mnet.get()
        mnet = MLP(MULL4_DIM, mw["W1"].shape[1], mw["W2"].shape[1])
        mnet.set(mw)
        return Model4(net, mnet, dict(self.meta))


def heuristic_value(g, pi):
    """Hand-written P(win) for pi: lore and lore per turn count most, then
    cards in hand, ink and what is on the board; characters the opponent
    can banish next turn count less."""
    me, op = g.P[pi], g.P[1 - pi]
    oi = 1 - pi

    def side(p, i, o):
        rate = sum(g.lore_of(i, l) for l in p.locs)
        board = 0.0
        atk = [g.strength(o, c) - c.tmpS for c in g.P[o].chars]
        best_atk = max(atk) if atk else 0
        for c in p.chars:
            l = 0 if c.d.reckless else g.lore_of(i, c)
            rate += l
            v = 0.35 * c.d.cost + 0.1 * (c.d.W - c.damage) + 0.1 * max(0, g.strength(i, c))
            if c.exerted and best_atk >= c.d.W - c.damage:
                v *= 0.5                      # likely banished next turn
            board += v
        board += 0.3 * sum(it.d.cost for it in p.items) + 0.3 * sum(l.d.cost for l in p.locs)
        return rate, board

    my_rate, my_board = side(me, pi, oi)
    op_rate, op_board = side(op, oi, pi)
    s = ((me.lore - op.lore) + 1.5 * (my_rate - op_rate) + 0.6 * (len(me.hand) - len(op.hand))
         + 0.5 * (me.ink - op.ink) + 0.5 * (my_board - op_board))
    if me.lore + my_rate >= 20:
        s += 3.0
    if op.lore + op_rate >= 20:
        s -= 3.0
    return 1 / (1 + math.exp(-s / 5))


class HeuristicModel4:
    """Model4-like: heuristic values, and a simple mulligan (keep cheap
    cards and enough inkable ones)."""
    fv = 4
    pnets = None
    meta = {"path": "heuristic"}

    def __init__(self):
        self.n_evals = 0

    def values(self, side, pi, states):
        out = np.zeros(len(states))
        for i, c in enumerate(states):
            if c.winner is not None:
                out[i] = 1.0 if c.winner == pi else 0.0
            else:
                out[i] = heuristic_value(c, pi)
        self.n_evals += len(states)
        return out

    def mull_values(self, my_side, opp_side, hand, cands, first):
        from engine4 import DEFS
        res = []
        for put in cands:
            kept = list(hand)
            for k in put:
                kept.remove(k)
            ink = sum(1 for k in kept if DEFS[k].inkable)
            cheap = sum(1 for k in kept if DEFS[k].cost <= 3)
            big = sum(1 for k in kept if DEFS[k].cost >= 5)
            res.append(0.5 + 0.05 * min(ink, 4) + 0.04 * min(cheap, 4) - 0.04 * big - 0.02 * len(put))
        return np.asarray(res)
