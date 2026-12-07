"""Value-network agent (afterstate evaluation) + features + baselines.

Each side (ES / RS) has its own network that estimates P(win) from that
side's point of view, using only information that side can see:
its own hand, both boards, both discards, counts of hidden zones.
The opponent's deck list (colours) is assumed known: it is baked into
the feature layout.
"""
import itertools
import random
import numpy as np

from engine import Game, DEFS, DECK_KEYS

SIDES = ("ES", "RS")


class Featurizer:
    def __init__(self, side):
        self.side = side
        self.opp = "RS" if side == "ES" else "ES"
        self.mk = DECK_KEYS[side]
        self.ok = DECK_KEYS[self.opp]
        self.mi = {k: i for i, k in enumerate(self.mk)}
        self.oi = {k: i for i, k in enumerate(self.ok)}
        self.n_scalar = 34
        nm, no = len(self.mk), len(self.ok)
        self.off_hand = self.n_scalar
        self.off_board = self.off_hand + nm
        self.off_mdisc = self.off_board + nm
        self.off_oboard = self.off_mdisc + nm
        self.off_odisc = self.off_oboard + no
        self.dim = self.off_odisc + no

    def __call__(self, g, pi):
        f = [0.0] * self.dim
        me, op = g.P[pi], g.P[1 - pi]
        my_l = sum(g.lore_of(pi, c) for c in me.chars if not c.d.reckless)
        op_l = sum(g.lore_of(1 - pi, c) for c in op.chars if not c.d.reckless)
        my_loc = sum(g.lore_of(pi, l) for l in me.locs)
        op_loc = sum(g.lore_of(1 - pi, l) for l in op.locs)
        my_S = sum(max(0, g.strength(pi, c)) for c in me.chars)
        op_S = sum(max(0, g.strength(1 - pi, c)) for c in op.chars)
        my_W = sum(c.d.W - c.damage for c in me.chars)
        op_W = sum(c.d.W - c.damage for c in op.chars)
        my_ex = sum(1 for c in me.chars if c.exerted)
        op_ex = sum(1 for c in op.chars if c.exerted)
        my_small = sum(1 for c in me.chars if g.strength(pi, c) - c.tmpS <= 2)
        op_small = sum(1 for c in op.chars if g.strength(1 - pi, c) - c.tmpS <= 2)
        my_turn = 1.0 if g.active == pi else 0.0
        s = [
            me.lore / 20, op.lore / 20, (me.lore - op.lore) / 20,
            max(0, 20 - me.lore - my_l - my_loc) / 20, max(0, 20 - op.lore - op_l - op_loc) / 20,
            me.ink / 8, op.ink / 8, me.ink_ready / 8 * my_turn,
            len(me.hand) / 8, len(op.hand) / 8, len(me.deck) / 60, len(op.deck) / 60,
            g.turn / 30, my_turn, 1.0 if g.first == pi else 0.0,
            max(0, 1 + me.ink_extra - me.ink_used) * my_turn,
            float(me.lock_actions), float(me.lock_items), float(op.lock_actions), float(op.lock_items),
            my_l / 10, op_l / 10, my_loc / 4, op_loc / 4,
            len(me.chars) / 6, len(op.chars) / 6, my_ex / 6, op_ex / 6,
            my_S / 20, op_S / 20, my_W / 20, op_W / 20,
            my_small / 6, op_small / 6,
        ]
        f[:len(s)] = s
        mi, oi = self.mi, self.oi
        for k in me.hand:
            f[self.off_hand + mi[k]] += 0.25
        for z in (me.chars, me.items, me.locs):
            for c in z:
                f[self.off_board + mi[c.key]] += 0.25
        for k in me.discard:
            f[self.off_mdisc + mi[k]] += 0.25
        for z in (op.chars, op.items, op.locs):
            for c in z:
                f[self.off_oboard + oi[c.key]] += 0.25
        for k in op.discard:
            f[self.off_odisc + oi[k]] += 0.25
        return f


FEAT = {s: Featurizer(s) for s in SIDES}


# ------------------------------------------------------------------ network
class MLP:
    def __init__(self, n_in, h1=128, h2=64, seed=0):
        r = np.random.default_rng(seed)
        self.W1 = r.normal(0, np.sqrt(2 / n_in), (n_in, h1)).astype(np.float32)
        self.b1 = np.zeros(h1, np.float32)
        self.W2 = r.normal(0, np.sqrt(2 / h1), (h1, h2)).astype(np.float32)
        self.b2 = np.zeros(h2, np.float32)
        self.W3 = r.normal(0, np.sqrt(1 / h2), (h2, 1)).astype(np.float32)
        self.b3 = np.zeros(1, np.float32)
        self.params = ["W1", "b1", "W2", "b2", "W3", "b3"]
        self.m = {p: np.zeros_like(getattr(self, p)) for p in self.params}
        self.v = {p: np.zeros_like(getattr(self, p)) for p in self.params}
        self.t = 0

    def get(self):
        return {p: getattr(self, p).copy() for p in self.params}

    def set(self, w):
        for p in self.params:
            setattr(self, p, w[p].astype(np.float32))

    def predict(self, X):
        X = np.asarray(X, np.float32)
        h1 = np.maximum(0, X @ self.W1 + self.b1)
        h2 = np.maximum(0, h1 @ self.W2 + self.b2)
        z = (h2 @ self.W3 + self.b3)[:, 0]
        return 1 / (1 + np.exp(-z))

    def train_batch(self, X, y, lr=1e-3, l2=1e-5):
        X = np.asarray(X, np.float32); y = np.asarray(y, np.float32)
        a1 = X @ self.W1 + self.b1; h1 = np.maximum(0, a1)
        a2 = h1 @ self.W2 + self.b2; h2 = np.maximum(0, a2)
        z = (h2 @ self.W3 + self.b3)[:, 0]
        p = 1 / (1 + np.exp(-z))
        n = len(y)
        dz = ((p - y) / n)[:, None]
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
        pc = np.clip(p, 1e-6, 1 - 1e-6)
        return float(-(y * np.log(pc) + (1 - y) * np.log(1 - pc)).mean())


# ------------------------------------------------------------------ agents
def hidden_clone(g, pi):
    """Clone where the decider cannot peek at deck order (both decks shuffled)."""
    c = g.clone()
    for p in c.P:
        c.rng.shuffle(p.deck)
    return c


def afterstates(g, pi, acts):
    feats, term = [], []
    fz = FEAT[g.P[pi].side]
    for a in acts:
        c = hidden_clone(g, pi)
        c.step(a)
        if c.winner is not None:
            term.append(1.0 if c.winner == pi else 0.0)
            feats.append(None)
        else:
            term.append(None)
            feats.append(fz(c, pi))
    return feats, term


def mull_candidates(hand):
    """Distinct multisets of cards to put back."""
    seen, res = set(), []
    for r in range(len(hand) + 1):
        for comb in itertools.combinations(range(len(hand)), r):
            key = tuple(sorted(hand[i] for i in comb))
            if key not in seen:
                seen.add(key)
                res.append(list(key))
    return res


class NetAgent:
    def __init__(self, nets, eps=0.0, rng=None, record=False, mull_nets=None, mull_eps=None):
        self.nets = nets          # dict side -> MLP
        self.mull_nets = mull_nets
        self.mull_eps = eps if mull_eps is None else mull_eps
        self.mull_samples = {s: [] for s in SIDES}
        self.eps = eps
        self.rng = rng or random.Random()
        self.record = record
        self.samples = {s: [] for s in SIDES}   # side -> list of features (chosen afterstates)

    def value(self, side, feats, term):
        idx = [i for i, f in enumerate(feats) if f is not None]
        v = np.array([t if t is not None else 0.0 for t in term], np.float64)
        if idx:
            pv = self.nets[side].predict([feats[i] for i in idx])
            v[idx] = pv
        return v

    def act(self, g):
        pi = g.decider()
        side = g.P[pi].side
        acts = g.legal_actions()
        if len(acts) == 1:
            a = acts[0]
            if self.record:
                c = hidden_clone(g, pi); c.step(a)
                if c.winner is None:
                    self.samples[side].append(FEAT[side](c, pi))
            return a
        feats, term = afterstates(g, pi, acts)
        if self.rng.random() < self.eps:
            i = self.rng.randrange(len(acts))
        else:
            v = self.value(side, feats, term)
            best = np.flatnonzero(v >= v.max() - 1e-9)
            i = int(self.rng.choice(list(best)))
        if self.record and feats[i] is not None:
            self.samples[side].append(feats[i])
        return acts[i]

    def mulligan(self, g):
        """Mulligan model: Q(kept cards, #tossed, first/second) -> P(win).
        Trained only on which cards were kept and the game result."""
        pi = g.decider()
        side = g.P[pi].side
        hand = list(g.P[pi].hand)
        cands = mull_candidates(hand)
        X = [mull_feat(side, hand, c, g.first == pi) for c in cands]
        if self.rng.random() < self.mull_eps:
            j = self.rng.randrange(len(cands))
        else:
            q = self.mull_nets[side].predict(X)
            j = int(np.argmax(q))
            self.last_mull = (cands, q)
        if self.record:
            self.mull_samples[side].append(X[j])
        return cands[j]


def mull_feat(side, hand, put_back, first):
    fz = FEAT[side]
    f = [0.0] * (len(fz.mk) + 3)
    kept = list(hand)
    for k in put_back:
        kept.remove(k)
    for k in kept:
        f[fz.mi[k]] += 0.25
    f[-3] = len(put_back) / 7
    f[-2] = 1.0 if first else 0.0
    f[-1] = sum(1 for k in kept if DEFS[k].inkable) / 7
    return f


MULL_DIM = {s: len(FEAT[s].mk) + 3 for s in SIDES}


class HeuristicAgent:
    """Hand-written greedy baseline: scores afterstates with a simple formula."""

    def __init__(self, rng=None):
        self.rng = rng or random.Random()

    def score(self, g, pi):
        if g.winner is not None:
            return 1e6 if g.winner == pi else -1e6
        me, op = g.P[pi], g.P[1 - pi]

        def board(p, i):
            s = 0
            for c in p.chars:
                s += 1.5 * g.lore_of(i, c) + 0.4 * max(0, g.strength(i, c)) + 0.3 * (c.d.W - c.damage) + 0.5
            for l in p.locs:
                s += 1.5 * g.lore_of(i, l)
            s += 0.6 * len(p.items)
            return s
        return (3 * (me.lore - op.lore) + board(me, pi) - board(op, 1 - pi)
                + 0.9 * me.ink + 0.4 * len(me.hand) - 0.2 * len(op.hand))

    def act(self, g):
        pi = g.decider()
        acts = g.legal_actions()
        best, bs = [], -1e18
        for a in acts:
            c = hidden_clone(g, pi); c.step(a)
            s = self.score(c, pi) + (-0.01 if a == ("end",) else 0)
            if s > bs + 1e-9:
                best, bs = [a], s
            elif abs(s - bs) <= 1e-9:
                best.append(a)
        return self.rng.choice(best)

    def mulligan(self, g):
        pi = g.decider()
        h = g.P[pi].hand
        # keep cheap cards, toss cost >= 5
        return [k for k in h if DEFS[k].cost >= 5]


class RandomAgent:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()

    def act(self, g):
        return self.rng.choice(g.legal_actions())

    def mulligan(self, g):
        return []


def play_game(agents, seed=None, first=None, log=False, max_steps=4000):
    """agents: dict side -> agent. Returns finished Game."""
    g = Game(seed=seed, first=first, log=log)
    for p in g.P:
        p.stats = {}
    for _ in range(2):
        ag = agents[g.P[g.decider()].side]
        g.do_mulligan(ag.mulligan(g))
    n = 0
    while g.winner is None and n < max_steps:
        ag = agents[g.P[g.decider()].side]
        a = ag.act(g)
        if log:
            g.logs.append(f"T{g.turn} {g.P[g.active].side} L{g.P[0].lore}-{g.P[1].lore}: {g.describe(a)}")
        g.step(a)
        n += 1
    return g
